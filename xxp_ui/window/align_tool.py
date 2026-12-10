# -*- coding: utf-8 -*-
"""三相机对中助手（2026-12-10）：调相机转接口时实时看焦后 / 焦前相机视场中心偏焦面相机多少像素。

画面：每台相机一个“靶盘”——中心是焦面相机视场中心，绿圈是容许范围（默认 20 px，参数
XXP_ALIGN_CENTER_TOL_PX），红点是当前位置并带拖尾；旁边大字显示 X / Y 偏差、该往哪个方向调、
最近 60 次的偏差曲线。两台相机都在绿圈内并且连续 5 次稳定，顶部变绿“合格，可以锁紧”。

两种数据来源：
  * 实时（在检测软件里打开）：主界面把 Debug 进程的实时对中结果（Control/AlignLive → align 消息）喂进来；
  * 练习 / 离线（单独运行，或没有设备时）：用一盘已保存的原始图（pre_fusion_images）轮流计算。
    滑块代替拧转接口：把相机画面平移若干像素（滑块 +s → 视场中心移动约 −s），把红点调进绿圈。
算法：Algorithm/camera_align.py（梯度相位相关测残余平移，配准矩阵换算视场中心），与自检一致。

单独运行：python -m window.align_tool [--folder 原始图目录]
"""
from __future__ import annotations

import csv
import math
import os
import sys
import time
from collections import deque
from pathlib import Path
from typing import Deque, Dict, List, Optional, Tuple

from PyQt5.QtCore import QPointF, QRectF, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDoubleSpinBox, QFileDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout,
    QLabel, QPushButton, QSizePolicy, QSlider, QSpinBox, QVBoxLayout, QWidget,
)

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from . import theme as T
except ImportError:  # pragma: no cover
    from window import theme as T  # type: ignore

CAMS = ("焦后", "焦前")
STABLE_N = 5
PX_UM_SENSOR = 5.5


def default_tol() -> float:
    try:
        return float(os.environ.get("XXP_ALIGN_CENTER_TOL_PX") or 20.0)
    except ValueError:
        return 20.0


def direction_text(cx: float, cy: float, tol: float) -> str:
    """视场中心偏差 → 白话提示。图像坐标：x 向右为正，y 向下为正。"""
    if math.hypot(cx, cy) <= tol:
        return "在合格范围内"
    parts = []
    if abs(cx) > tol * 0.35:
        parts.append(f"画面偏{'右' if cx > 0 else '左'} {abs(cx):.0f} px")
    if abs(cy) > tol * 0.35:
        parts.append(f"偏{'下' if cy > 0 else '上'} {abs(cy):.0f} px")
    move = []
    if abs(cx) > tol * 0.35:
        move.append("← 向左" if cx > 0 else "→ 向右")
    if abs(cy) > tol * 0.35:
        move.append("↑ 向上" if cy > 0 else "↓ 向下")
    return "，".join(parts) + "；把视场往 " + " ".join(move) + " 调"


# ---------------------------------------------------------------- 靶盘
class Bullseye(QWidget):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.title = title
        self.tol = default_tol()
        self.span = 60.0
        self.trail: Deque[Tuple[float, float]] = deque(maxlen=25)
        self.cur: Optional[Tuple[float, float]] = None
        self.setMinimumSize(220, 220)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_point(self, p: Optional[Tuple[float, float]]):
        self.cur = p
        if p is not None:
            self.trail.append(p)
            self.span = max(60.0, self.tol * 3, min(400.0, max(abs(p[0]), abs(p[1])) * 1.25))
        self.update()

    def clear(self):
        self.trail.clear()
        self.cur = None
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        side = min(w, h) - 16
        c = QPointF(w / 2, h / 2)
        k = side / 2 / self.span                      # 像素 → 屏幕
        p.fillRect(self.rect(), QColor(T.SURFACE))
        # 网格
        p.setPen(QPen(QColor("#E5E9ED"), 1))
        step = 10 if self.span <= 80 else (20 if self.span <= 160 else 50)
        v = step
        while v < self.span:
            for s in (-1, 1):
                p.drawLine(QPointF(c.x() + s * v * k, c.y() - side / 2), QPointF(c.x() + s * v * k, c.y() + side / 2))
                p.drawLine(QPointF(c.x() - side / 2, c.y() + s * v * k), QPointF(c.x() + side / 2, c.y() + s * v * k))
            v += step
        p.setPen(QPen(QColor("#9AA4AF"), 1))
        p.drawLine(QPointF(c.x() - side / 2, c.y()), QPointF(c.x() + side / 2, c.y()))
        p.drawLine(QPointF(c.x(), c.y() - side / 2), QPointF(c.x(), c.y() + side / 2))
        # 合格圈
        r = self.tol * k
        ok = self.cur is not None and math.hypot(*self.cur) <= self.tol
        p.setPen(QPen(QColor(T.SUCCESS), 2))
        p.setBrush(QColor(22, 163, 74, 40 if ok else 22))
        p.drawEllipse(c, r, r)
        p.setPen(QColor(T.TEXT_MUTED))
        f = QFont(self.font()); f.setPointSizeF(8.5); p.setFont(f)
        p.drawText(QPointF(c.x() + r + 3, c.y() - 3), f"{self.tol:.0f} px")
        p.drawText(QPointF(c.x() + side / 2 - 46, c.y() + 14), f"±{self.span:.0f}")
        # 拖尾
        if len(self.trail) > 1:
            path = QPainterPath()
            for i, (x, y) in enumerate(self.trail):
                q = QPointF(c.x() + max(-self.span, min(self.span, x)) * k, c.y() + max(-self.span, min(self.span, y)) * k)
                path.moveTo(q) if i == 0 else path.lineTo(q)
            p.setPen(QPen(QColor(T.TEXT_MUTED), 1, Qt.DotLine))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
        # 当前点
        if self.cur is not None:
            x, y = self.cur
            q = QPointF(c.x() + max(-self.span, min(self.span, x)) * k, c.y() + max(-self.span, min(self.span, y)) * k)
            col = QColor(T.SUCCESS if ok else T.DANGER)
            p.setPen(QPen(col.darker(130), 2))
            p.setBrush(col)
            p.drawEllipse(q, 8, 8)
            p.setPen(QPen(col, 1.5, Qt.DashLine))
            p.drawLine(c, q)
        # 标题
        f.setPointSizeF(10.5); f.setBold(True); p.setFont(f)
        p.setPen(QColor(T.TEXT))
        p.drawText(QRectF(8, 4, w - 16, 20), Qt.AlignLeft, f"{self.title}相机")
        p.end()


class Spark(QWidget):
    """最近 60 次偏差距离曲线，虚线为容许值。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.vals: Deque[float] = deque(maxlen=60)
        self.tol = default_tol()
        self.setMinimumHeight(54)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def add(self, v: float):
        self.vals.append(v)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor("#F8FAFC"))
        top = max([self.tol * 2] + list(self.vals))
        y_of = lambda v: h - 4 - (h - 8) * min(v, top) / top  # noqa: E731
        p.setPen(QPen(QColor(T.SUCCESS), 1, Qt.DashLine))
        p.drawLine(0, int(y_of(self.tol)), w, int(y_of(self.tol)))
        if len(self.vals) > 1:
            path = QPainterPath()
            n = self.vals.maxlen
            for i, v in enumerate(self.vals):
                q = QPointF(w * (i + n - len(self.vals)) / (n - 1), y_of(v))
                path.moveTo(q) if i == 0 else path.lineTo(q)
            p.setPen(QPen(QColor(T.PRIMARY), 2))
            p.drawPath(path)
        p.end()


class CamPanel(QFrame):
    def __init__(self, cam: str, parent=None):
        super().__init__(parent)
        self.cam = cam
        self.setObjectName("campanel")
        self.eye = Bullseye(cam)
        self.lb_xy = QLabel("X —　Y —")
        self.lb_xy.setObjectName("bignum")
        self.lb_dist = QLabel("偏差 — px")
        self.lb_hint = QLabel("等待数据…")
        self.lb_hint.setWordWrap(True)
        self.lb_hint.setObjectName("hint")
        self.lb_drift = QLabel("")
        self.lb_drift.setObjectName("muted")
        self.lb_drift.setWordWrap(True)
        self.spark = Spark()
        v = QVBoxLayout(self)
        v.addWidget(self.eye, 1)
        v.addWidget(self.lb_xy)
        v.addWidget(self.lb_dist)
        v.addWidget(self.lb_hint)
        v.addWidget(QLabel("最近 60 次偏差（虚线 = 容许）"))
        v.addWidget(self.spark)
        v.addWidget(self.lb_drift)

    def set_tol(self, tol: float):
        self.eye.tol = self.spark.tol = tol
        self.eye.update(); self.spark.update()

    def show_rec(self, r: dict, tol: float) -> Optional[bool]:
        if not r or "center_px" not in r:
            self.eye.set_point(None)
            self.lb_xy.setText("X —　Y —")
            self.lb_dist.setText("测不出（画面相关性太低：检查光源、对焦、孔里有没有元件）")
            self.lb_hint.setText("")
            return None
        cx, cy = r["center_px"]
        d = math.hypot(cx, cy)
        ok = d <= tol
        self.eye.set_point((cx, cy))
        self.spark.add(d)
        col = T.SUCCESS if ok else T.DANGER
        self.lb_xy.setText(f"<span style='color:{col}'>X {cx:+.0f}　Y {cy:+.0f}</span> <small>px</small>")
        self.lb_dist.setText(f"偏差 <b style='color:{col}'>{d:.0f} px</b>（容许 {tol:.0f} px，≈ 传感器上 {d * PX_UM_SENSOR:.0f} µm）")
        self.lb_hint.setText(direction_text(cx, cy, tol))
        dx, dy = r.get("drift_px", (0, 0))
        mv = math.hypot(dx, dy)
        self.lb_drift.setText(f"相对上次配准标定移动 {mv:.0f} px（{r.get('n', 0)} 帧）"
                              + ("　→ 调完后要重新做配准标定" if mv > 15 else ""))
        return ok


# ---------------------------------------------------------------- 练习 / 离线数据源
class OfflineWorker(QThread):
    measured = pyqtSignal(dict)
    status = pyqtSignal(str)

    def __init__(self, folder: Path, parent=None):
        super().__init__(parent)
        self.folder = Path(folder)
        self.shift = {"焦后": [0.0, 0.0], "焦前": [0.0, 0.0]}
        self.pos = 0                 # 练习孔位（0 = 轮流）；和实时模式一样固定在一个孔上测，否则各孔摆放差异会让读数来回跳
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        import cv2
        import numpy as np
        from Algorithm import camera_align as CA
        try:
            from Algorithm.Regis_Fusion.homography_loader import load_homography_matrices
            H1, H3 = load_homography_matrices()
        except Exception as e:  # noqa: BLE001
            self.status.emit(f"读不到配准矩阵：{e}")
            return
        Hs = [H1, np.eye(3), H3]
        rd = lambda p: cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_GRAYSCALE)  # noqa: E731
        poss = sorted({int(p.name.split("_")[0][3:]) for p in self.folder.glob("pos*_surface1_焦面.jpg")})
        if not poss:
            self.status.emit(f"文件夹里没有 pos*_surface1_焦面.jpg：{self.folder}")
            return
        buf: Deque[Dict] = deque(maxlen=5)
        i = 0
        while not self._stop:
            pos = self.pos if self.pos in poss else poss[i % len(poss)]
            i += 1
            fr = {}
            for cam in ("焦后", "焦面", "焦前"):
                p = self.folder / f"pos{pos}_surface1_{cam}.jpg"
                g = rd(p) if p.exists() else None
                if g is not None and cam in self.shift and any(self.shift[cam]):
                    sx, sy = self.shift[cam]
                    if cam == "焦前":
                        sx, sy = -sx, -sy   # 焦前图经配准后 X、Y 都反向；取反后两台相机的滑块手感一致（+s → 读数约 −s）
                    M = np.float32([[1, 0, -sx], [0, 1, -sy]])
                    g = cv2.warpAffine(g, M, (g.shape[1], g.shape[0]), borderMode=cv2.BORDER_REPLICATE)
                fr[cam] = g
            if fr.get("焦面") is None:
                continue
            buf.append(fr)
            m = CA.measure(list(buf), Hs)
            self.status.emit(f"练习模式：第 {pos} 孔（示例整盘图片）")
            self.measured.emit(m)
            for _ in range(5):
                if self._stop:
                    break
                time.sleep(0.1)


# ---------------------------------------------------------------- 主窗口
class AlignTool(QDialog):
    def __init__(self, host=None, folder: Optional[str] = None, parent=None):
        super().__init__(parent)
        self.host = host
        self.folder = Path(folder) if folder else None
        self.worker: Optional[OfflineWorker] = None
        self.running = False
        self.ok_streak = 0
        self.log_rows: List[list] = []
        self.setWindowTitle("三相机对中助手")
        self.setObjectName("aligntool")
        self.setWindowFlags(self.windowFlags() | Qt.WindowMaximizeButtonHint | Qt.WindowMinimizeButtonHint)
        fam = T.ui_font_family()
        self.setStyleSheet(T.dialog_qss(fam) + f"""
QFrame#campanel {{ background: {T.SURFACE}; border: 1px solid {T.BORDER}; border-radius: 10px; }}
QLabel#bignum {{ font-size: 22pt; font-weight: 600; }}
QLabel#hint {{ font-size: 12pt; color: {T.PRIMARY_DARK}; }}
QLabel#muted {{ color: {T.TEXT_MUTED}; font-size: 9.5pt; }}
QLabel#banner {{ font-size: 16pt; font-weight: 700; border-radius: 8px; padding: 10px 14px; }}
QPushButton#primary {{ background: {T.PRIMARY}; color: white; border-color: {T.PRIMARY}; font-size: 11pt; padding: 7px 20px; }}
QPushButton#primary:hover {{ background: {T.PRIMARY_DARK}; color: white; }}
""")
        root = QVBoxLayout(self)
        self.banner = QLabel()
        self.banner.setObjectName("banner")
        root.addWidget(self.banner)

        bar = QHBoxLayout()
        self.btn_start = QPushButton("开始对中")
        self.btn_start.setObjectName("primary")
        self.btn_start.setIcon(T.icon("player-play", "#FFFFFF"))
        self.btn_start.clicked.connect(self.toggle)
        bar.addWidget(self.btn_start)
        bar.addWidget(QLabel("容许偏差"))
        self.sp_tol = QDoubleSpinBox()
        self.sp_tol.setRange(5, 100); self.sp_tol.setDecimals(0); self.sp_tol.setSuffix(" px")
        self.sp_tol.setValue(default_tol())
        self.sp_tol.valueChanged.connect(self._tol_changed)
        bar.addWidget(self.sp_tol)
        self.btn_folder = QPushButton("选择图片文件夹…")
        self.btn_folder.clicked.connect(self.pick_folder)
        bar.addWidget(self.btn_folder)
        self.btn_save = QPushButton("保存记录")
        self.btn_save.setIcon(T.icon("device-floppy"))
        self.btn_save.clicked.connect(self.save_log)
        bar.addWidget(self.btn_save)
        bar.addStretch(1)
        self.lb_src = QLabel()
        self.lb_src.setObjectName("muted")
        bar.addWidget(self.lb_src)
        root.addLayout(bar)

        mid = QHBoxLayout()
        self.panels = {c: CamPanel(c) for c in CAMS}
        for c in CAMS:
            mid.addWidget(self.panels[c], 1)
        root.addLayout(mid, 1)

        # 练习：模拟相机偏移
        self.practice = QGroupBox("练习：用滑块代替拧转接口（单位 px）。示例图片里的相机本来就有偏差，拖动滑块把红点调进绿圈")
        g = QGridLayout(self.practice)
        self.sliders = {}
        for row, cam in enumerate(CAMS):
            g.addWidget(QLabel(f"{cam} X"), row, 0)
            sx = QSlider(Qt.Horizontal); sx.setRange(-80, 80)
            g.addWidget(sx, row, 1)
            g.addWidget(QLabel(f"{cam} Y"), row, 2)
            sy = QSlider(Qt.Horizontal); sy.setRange(-80, 80)
            g.addWidget(sy, row, 3)
            lb = QLabel("0, 0"); lb.setMinimumWidth(70)
            g.addWidget(lb, row, 4)
            for s in (sx, sy):
                s.valueChanged.connect(self._shift_changed)
            self.sliders[cam] = (sx, sy, lb)
        g.addWidget(QLabel("练习孔位"), 2, 0)
        self.sp_pos = QSpinBox(); self.sp_pos.setRange(0, 144); self.sp_pos.setValue(66)
        self.sp_pos.setSpecialValueText("轮流")
        self.sp_pos.setToolTip("固定在一个孔上反复测（和实时模式在中心孔测一样）；选“轮流”可看各孔之间的差异")
        self.sp_pos.valueChanged.connect(lambda v: setattr(self.worker, "pos", v) if self.worker is not None else None)
        g.addWidget(self.sp_pos, 2, 1)
        b0 = QPushButton("全部归零")
        b0.clicked.connect(lambda: [s.setValue(0) for sx, sy, _ in self.sliders.values() for s in (sx, sy)])
        g.addWidget(b0, 0, 5, 2, 1)
        root.addWidget(self.practice)

        help_ = QLabel("用法：① 点“开始对中”，载物台会移到中心孔并连续拍照；② 看靶盘上的红点，按提示拧转接口调整焦后 / 焦前相机，"
                       "红点进入绿圈变绿；③ 两台相机都连续 5 次在圈内，顶部提示“合格，可以锁紧”；④ 锁紧后点“停止”，"
                       "再做配准标定和“自检”确认。")
        help_.setWordWrap(True)
        help_.setObjectName("muted")
        root.addWidget(help_)

        self._set_banner("idle")
        self._update_source_label()
        try:
            T.style_dialog(self, design=(1180, 820), min_size=(860, 620))
            self.setStyleSheet(self.styleSheet())
        except Exception:
            pass

    # ------------------------------------------------------------ 状态
    @property
    def live(self) -> bool:
        return self.host is not None and hasattr(self.host, "alignClicked")

    def _update_source_label(self):
        if self.live:
            self.lb_src.setText("数据来源：设备实时拍照（中心孔）")
            self.practice.hide()
            self.btn_folder.hide()
        else:
            self.lb_src.setText(f"数据来源：练习模式（{self.folder or '未选择文件夹'}）")
            self.practice.show()
            self.btn_folder.show()

    def _set_banner(self, state: str, text: str = ""):
        styles = {
            "idle": (T.PRIMARY_SOFT, T.PRIMARY_DARK, text or "点“开始对中”。调相机时看靶盘：红点进入绿圈即合格。"),
            "adjust": ("#FEE2E2", "#991B1B", text or "调整中：按下面的箭头提示调相机"),
            "almost": ("#FEF3C7", "#92400E", text or "已进入合格范围，保持不动确认中…"),
            "ok": ("#DCFCE7", "#166534", text or "✓ 合格，可以锁紧转接口"),
            "err": ("#FEF3C7", "#92400E", text),
        }
        bg, fg, t = styles.get(state, styles["idle"])
        self.banner.setStyleSheet(f"QLabel#banner{{background:{bg};color:{fg};}}")
        self.banner.setText(t)

    def _tol_changed(self, v):
        for p in self.panels.values():
            p.set_tol(v)
        self.ok_streak = 0

    def _shift_changed(self, *_):
        for cam, (sx, sy, lb) in self.sliders.items():
            lb.setText(f"{sx.value()}, {sy.value()}")
            if self.worker is not None:
                self.worker.shift[cam] = [float(sx.value()), float(sy.value())]

    # ------------------------------------------------------------ 开始 / 停止
    def toggle(self):
        if self.running:
            self.stop()
        else:
            self.start()

    def start(self):
        for p in self.panels.values():
            p.eye.clear()
        self.ok_streak = 0
        if self.live:
            busy = self.host.is_busy() if hasattr(self.host, "is_busy") else ""
            if busy and not getattr(self.host, "align_running", False):
                self._set_banner("err", f"现在不能对中：{busy}")
                return
            if not getattr(self.host, "align_running", False):
                self.host.alignClicked()
        else:
            if self.folder is None or not self.folder.is_dir():
                self.pick_folder()
                if self.folder is None:
                    return
            self.worker = OfflineWorker(self.folder, self)
            self.worker.pos = self.sp_pos.value()
            self._shift_changed()
            self.worker.measured.connect(self.on_measure)
            self.worker.status.connect(lambda s: self.lb_src.setText(s))
            self.worker.start()
        self.running = True
        self.btn_start.setText("停止")
        self.btn_start.setIcon(T.icon("player-stop", "#FFFFFF"))
        self._set_banner("adjust", "正在测量…（第一次结果约 2 秒后出来）")

    def stop(self):
        if self.live and getattr(self.host, "align_running", False):
            self.host.alignClicked()            # 再发一次 AlignLive = 停止
        if self.worker is not None:
            self.worker.stop()
            self.worker.wait(3000)
            self.worker = None
        self.running = False
        self.btn_start.setText("开始对中")
        self.btn_start.setIcon(T.icon("player-play", "#FFFFFF"))
        if self.ok_streak >= STABLE_N:
            self._set_banner("ok", "✓ 已合格。锁紧后请重新做配准标定，再点主界面“自检”确认。")
        else:
            self._set_banner("idle")

    def pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "选择原始图文件夹（pre_fusion_images）", str(self.folder or ""))
        if d:
            self.folder = Path(d)
            self._update_source_label()

    # ------------------------------------------------------------ 数据
    def on_align_msg(self, d: dict):
        """主界面收到 Debug 进程的 align 消息时调用。"""
        if not d.get("running"):
            if self.running:
                self.running = False
                self.btn_start.setText("开始对中")
                self.btn_start.setIcon(T.icon("player-play", "#FFFFFF"))
                if "出错" in str(d.get("text", "")) or "稍后" in str(d.get("text", "")):
                    self._set_banner("err", str(d.get("text", "")))
            return
        if not self.running:
            self.running = True
            self.btn_start.setText("停止")
            self.btn_start.setIcon(T.icon("player-stop", "#FFFFFF"))
        if "m" in d:
            self.on_measure(d["m"])
        else:
            self._set_banner("adjust", str(d.get("text", "")))

    def on_measure(self, m: dict):
        tol = self.sp_tol.value()
        res = [self.panels[c].show_rec(m.get(c, {}), tol) for c in CAMS]
        row = [time.strftime("%H:%M:%S")]
        for c in CAMS:
            r = m.get(c, {})
            row += list(r.get("center_px", ["", ""])) + list(r.get("drift_px", ["", ""]))
        self.log_rows.append(row)
        if any(x is None for x in res):
            self.ok_streak = 0
            self._set_banner("err", "有相机测不出：检查光源是否亮、孔里有没有元件、是否对上焦")
        elif all(res):
            self.ok_streak += 1
            if self.ok_streak >= STABLE_N:
                if self.ok_streak == STABLE_N:
                    QApplication.beep()
                self._set_banner("ok")
            else:
                self._set_banner("almost", f"已进入合格范围，保持不动确认中（{self.ok_streak}/{STABLE_N}）…")
        else:
            self.ok_streak = 0
            bad = [c for c, x in zip(CAMS, res) if not x]
            self._set_banner("adjust", "调整中：" + "、".join(bad) + "相机还没进绿圈，按箭头提示调")

    def save_log(self):
        if not self.log_rows:
            return
        d = ROOT / "logs" / "align"
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"对中记录_{time.strftime('%Y%m%d_%H%M%S')}.csv"
        with open(f, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(["时间", "焦后中心X", "焦后中心Y", "焦后移动X", "焦后移动Y", "焦前中心X", "焦前中心Y", "焦前移动X", "焦前移动Y"])
            w.writerows(self.log_rows)
        self.lb_src.setText(f"已保存：{f}")

    def closeEvent(self, e):
        if self.running:
            self.stop()
        super().closeEvent(e)


def main():
    import argparse
    ap = argparse.ArgumentParser(description="三相机对中助手（练习 / 离线模式）")
    ap.add_argument("--folder", help="原始图文件夹（pos*_surface1_焦面.jpg 等）")
    args, _ = ap.parse_known_args()
    os.chdir(ROOT)
    try:
        from xxp_platform.runtime.qt_env import enable_high_dpi
        enable_high_dpi()
    except Exception:
        pass
    app = QApplication.instance() or QApplication(sys.argv)
    T.apply_app_theme(app)
    folder = args.folder
    if not folder:
        try:
            from window.toolbox import scene_dir
            sd = scene_dir()
            folder = str(sd) if sd else None
        except Exception:
            folder = None
    w = AlignTool(folder=folder)
    w.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
