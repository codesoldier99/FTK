# -*- coding: utf-8 -*-
"""设备调试窗口（Debug_UI）的工业视觉风格界面（2026-12-09）。

参考 Cognex In-Sight / Keyence CV-X / Basler pylon Viewer 这类机器视觉软件的界面惯例：
  * 深色背景，图像是主角：三台相机大视图占据主区域，等比缩放、可叠加十字线，每个视图带标题栏
    （相机角色 + 序列号 + 帧率 + 曝光 + 存图）
  * 顶部状态条：设备连接灯 + 大号实时坐标（DRO，像数控机床那样一眼看清 X / Y / Z）
  * 右侧按作业分页（运动 / 对焦·光源 / 采集），每页分卡片，危险操作红色、主要操作蓝色
  * 底部状态栏：最近一次操作 + 相机帧数

实现方式：不改 debug.ui、不改任何槽函数——把 uic 加载出来的原控件（同一个对象，信号连接、
objectName、被 Debug_UI 代码读写的属性全部不变）重新放进新的布局；没有接任何功能的旧控件
（激光、拍10、第四相机曝光、重复的 Z± 按钮等）隐藏但不删除。
关掉新界面：XXP_DEBUG_SKIN=0（全部参数里「界面」组）。
"""
from __future__ import annotations

import os
import time
from typing import Dict, List, Optional

from PyQt5.QtCore import QEvent, QObject, QRectF, Qt, QTimer
from PyQt5.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PyQt5.QtWidgets import (
    QAbstractSpinBox, QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QMainWindow,
    QPushButton, QScrollArea, QSizePolicy, QSplitter, QStatusBar, QTabWidget, QVBoxLayout,
    QWidget,
)

# ---------------------------------------------------------------- 配色（深色工业风）
BG = "#14171c"
PANEL = "#1b1f26"
CARD = "#222730"
CARD_HEAD = "#2a303b"
BORDER = "#323947"
TEXT = "#dfe4ec"
MUTED = "#8a94a6"
ACCENT = "#2f81f7"
OK = "#3fb950"
WARN = "#d29922"
DANGER = "#f85149"

QSS = f"""
QMainWindow, QWidget#dbgRoot {{ background:{BG}; }}
QWidget {{ color:{TEXT}; font-family:'Microsoft YaHei','Segoe UI'; font-size:10pt; }}
QToolTip {{ background:{CARD_HEAD}; color:{TEXT}; border:1px solid {BORDER}; padding:4px; }}

QFrame#dbgHeader {{ background:{PANEL}; border-bottom:1px solid {BORDER}; }}
QLabel#dbgTitle {{ font-size:14pt; font-weight:bold; }}
QLabel#dbgSub {{ color:{MUTED}; font-size:9pt; }}
QLabel[chip="true"] {{ background:{CARD}; border:1px solid {BORDER}; border-radius:11px;
                       padding:2px 10px; font-size:9pt; }}
QLabel[badge="twin"] {{ background:#3b2f0b; color:{WARN}; border:1px solid {WARN}; border-radius:4px;
                        padding:1px 8px; font-size:9pt; font-weight:bold; }}
QFrame#dro {{ background:#0e1116; border:1px solid {BORDER}; border-radius:6px; }}
QLabel[droAxis="true"] {{ color:{MUTED}; font-size:10pt; font-weight:bold; }}
QLabel[droVal="true"] {{ color:#7ee787; font-family:'Consolas','Cascadia Mono',monospace;
                         font-size:17pt; font-weight:bold; }}
QLabel[droUnit="true"] {{ color:{MUTED}; font-size:9pt; }}

QFrame[camView="true"] {{ background:#0b0d10; border:1px solid {BORDER}; border-radius:6px; }}
QFrame[camHead="true"] {{ background:{CARD_HEAD}; border-top-left-radius:6px; border-top-right-radius:6px;
                          border-bottom:1px solid {BORDER}; }}
QLabel[camName="true"] {{ font-weight:bold; font-size:10.5pt; }}
QLabel[camMeta="true"] {{ color:{MUTED}; font-size:9pt; }}
QLabel[camImage="true"] {{ background:#0b0d10; color:{MUTED}; }}

QSplitter::handle {{ background:{BG}; width:6px; }}
QScrollArea {{ background:transparent; border:none; }}
QScrollArea > QWidget > QWidget {{ background:transparent; }}

QTabWidget::pane {{ border:none; background:{PANEL}; }}
QTabBar::tab {{ background:{CARD}; color:{MUTED}; padding:7px 16px; border:1px solid {BORDER};
                border-bottom:none; margin-right:2px; border-top-left-radius:5px; border-top-right-radius:5px; }}
QTabBar::tab:selected {{ background:{PANEL}; color:{TEXT}; border-top:2px solid {ACCENT}; }}
QTabBar::tab:hover {{ color:{TEXT}; }}

QFrame[card="true"] {{ background:{CARD}; border:1px solid {BORDER}; border-radius:6px; }}
QLabel[cardTitle="true"] {{ color:{TEXT}; font-weight:bold; font-size:10pt; padding-bottom:2px; }}
QLabel[field="true"] {{ color:{MUTED}; }}
QLabel[hint="true"] {{ color:{MUTED}; font-size:8.5pt; }}

QPushButton {{ background:#2d3440; border:1px solid #3b4352; border-radius:5px; padding:6px 10px; min-height:20px; }}
QPushButton:hover {{ background:#363e4c; border-color:#4a5466; }}
QPushButton:pressed {{ background:#232933; }}
QPushButton:disabled {{ color:#5b6474; background:#242931; border-color:#2c323d; }}
QPushButton:checked {{ background:#12361f; border-color:{OK}; color:#aff5b4; }}
QPushButton[role="primary"] {{ background:#1f5fbf; border-color:{ACCENT}; color:white; font-weight:bold; }}
QPushButton[role="primary"]:hover {{ background:#2a6fd6; }}
QPushButton[role="danger"] {{ background:#5a1d1d; border-color:{DANGER}; color:#ffd7d5; font-weight:bold; }}
QPushButton[role="danger"]:hover {{ background:#6e2424; }}
QPushButton[role="jog"] {{ font-size:12pt; font-weight:bold; min-height:34px; }}
QPushButton[role="small"] {{ padding:3px 8px; min-height:16px; font-size:9pt; }}

QAbstractSpinBox {{ background:#151920; border:1px solid {BORDER}; border-radius:4px; padding:3px 6px;
                    selection-background-color:{ACCENT}; font-family:'Consolas','Microsoft YaHei'; }}
QAbstractSpinBox:focus {{ border-color:{ACCENT}; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ width:16px; background:#262c36; border:none; }}
QCheckBox {{ color:{MUTED}; spacing:5px; }}
QCheckBox::indicator {{ width:14px; height:14px; border:1px solid {BORDER}; border-radius:3px; background:#151920; }}
QCheckBox::indicator:checked {{ background:{ACCENT}; border-color:{ACCENT}; }}

QStatusBar {{ background:{PANEL}; color:{MUTED}; border-top:1px solid {BORDER}; }}
QStatusBar QLabel {{ color:{MUTED}; padding:0 8px; }}
"""


def _prop(w: QWidget, name: str, value="true") -> QWidget:
    w.setProperty(name, value)
    return w


def _label(text: str, prop: Optional[str] = None, value="true") -> QLabel:
    lb = QLabel(text)
    if prop:
        _prop(lb, prop, value)
    return lb


def _role(btn: QPushButton, role: str, text: Optional[str] = None, tip: Optional[str] = None) -> QPushButton:
    btn.setProperty("role", role)
    if text is not None:
        btn.setText(text)
    if tip:
        btn.setToolTip(tip)
    _free(btn)
    return btn


def _free(w: QWidget) -> QWidget:
    """清掉 Designer 里写死的几何约束，交给布局管理。"""
    w.setStyleSheet("")               # debug.ui 里每个按钮单独写的样式（绿色圆角 / 粉色）会盖住主题
    w.setMinimumSize(0, 0)
    w.setMaximumSize(16777215, 16777215)
    w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    w.show()
    return w


def _spin(sb: QAbstractSpinBox, suffix: str, tip: str = "") -> QAbstractSpinBox:
    """去掉写在数值框里的中文前缀（改由左侧字段名显示），只留单位。值不变。"""
    if hasattr(sb, "setPrefix"):
        sb.setPrefix("")
    if hasattr(sb, "setSuffix"):
        sb.setSuffix(suffix)
    if tip:
        sb.setToolTip(tip)
    sb.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    sb.setButtonSymbols(QAbstractSpinBox.NoButtons)   # 直接输入 / 滚轮调整
    _free(sb)
    return sb


class Card(QFrame):
    def __init__(self, title: str, hint: str = ""):
        super().__init__()
        _prop(self, "card")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(12, 10, 12, 12)
        self.lay.setSpacing(8)
        self.lay.addWidget(_label(title, "cardTitle"))
        if hint:
            h = _label(hint, "hint")
            h.setWordWrap(True)
            self.lay.addWidget(h)

    def row(self, *widgets, stretch: Optional[List[int]] = None) -> QHBoxLayout:
        h = QHBoxLayout()
        h.setSpacing(6)
        for i, w in enumerate(widgets):
            h.addWidget(w, (stretch[i] if stretch else 1))
        self.lay.addLayout(h)
        return h

    def form(self, rows) -> QGridLayout:
        g = QGridLayout()
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(6)
        for r, items in enumerate(rows):
            g.addWidget(_label(items[0], "field"), r, 0)
            for c, w in enumerate(items[1:], start=1):
                g.addWidget(w, r, c)
        g.setColumnStretch(1, 1)
        self.lay.addLayout(g)
        return g


# ---------------------------------------------------------------- 相机视图
class CamImage(QObject):
    """接管原 QLabel 的 setPixmap：等比缩放到视图大小、叠加十字线、统计帧率。"""

    def __init__(self, label: QLabel, name: str):
        super().__init__(label)
        self.label = label
        self.name = name
        self.src: Optional[QPixmap] = None
        self.cross = False
        self.frames = 0
        self._stamps: List[float] = []
        _prop(label, "camImage")
        label.setStyleSheet("")
        label.setFrameShape(QFrame.NoFrame)
        label.setAlignment(Qt.AlignCenter)
        label.setMinimumSize(1, 1)
        label.setMaximumSize(16777215, 16777215)
        label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        label.setScaledContents(False)
        label.setText("等待图像…")
        self._orig_set = label.setPixmap
        label.setPixmap = self.set_pixmap          # Debug_UI.camera_get_img 调的就是这个
        label.installEventFilter(self)

    def fps(self) -> float:
        now = time.monotonic()
        self._stamps = [t for t in self._stamps if now - t <= 2.0]
        return len(self._stamps) / 2.0

    def set_pixmap(self, pm: QPixmap) -> None:
        self.src = pm
        self.frames += 1
        self._stamps.append(time.monotonic())
        self.render()

    def render(self) -> None:
        if self.src is None or self.src.isNull():
            return
        size = self.label.size()
        if size.width() < 4 or size.height() < 4:
            return
        dpr = self.label.devicePixelRatioF()
        pm = self.src.scaled(int(size.width() * dpr), int(size.height() * dpr),
                             Qt.KeepAspectRatio, Qt.SmoothTransformation)
        pm.setDevicePixelRatio(dpr)
        if self.cross:
            p = QPainter(pm)
            w, h = pm.width() / dpr, pm.height() / dpr
            p.setPen(QPen(QColor(255, 70, 70, 200), 1))
            p.drawLine(int(w / 2), 0, int(w / 2), int(h))
            p.drawLine(0, int(h / 2), int(w), int(h / 2))
            r = min(w, h) * 0.08
            p.drawEllipse(QRectF(w / 2 - r, h / 2 - r, 2 * r, 2 * r))
            p.end()
        self._orig_set(pm)

    def eventFilter(self, obj, ev):
        if obj is self.label and ev.type() == QEvent.Resize:
            self.render()
        return False


class CamView(QFrame):
    def __init__(self, title: str, serial: str, label: QLabel, exposure: QAbstractSpinBox,
                 save_btn: QPushButton):
        super().__init__()
        _prop(self, "camView")
        self.title = title
        lay = QVBoxLayout(self)
        lay.setContentsMargins(1, 1, 1, 1)
        lay.setSpacing(0)

        head = _prop(QFrame(), "camHead")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(10, 4, 6, 4)
        hl.setSpacing(8)
        self.dot = QLabel("●")
        self.dot.setStyleSheet(f"color:{MUTED};")
        hl.addWidget(self.dot)
        hl.addWidget(_label(title, "camName"))
        hl.addWidget(_label(serial, "camMeta"))
        self.meta = _label("— fps", "camMeta")
        hl.addWidget(self.meta)
        hl.addStretch(1)
        self.cross = QCheckBox("十字线")
        self.cross.setToolTip("在画面中心叠加十字线和圆，对中 / 找边时用")
        hl.addWidget(self.cross)
        hl.addWidget(_label("曝光", "camMeta"))
        _spin(exposure, " µs", f"{title}相机曝光时间，改完立即生效")
        exposure.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        exposure.setFixedWidth(150)
        hl.addWidget(exposure)
        _role(save_btn, "small", "存图", f"保存{title}相机的下一帧到 trigger 目录")
        save_btn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        hl.addWidget(save_btn)
        lay.addWidget(head)

        self.img = CamImage(label, title)
        label.setParent(self)
        label.show()
        lay.addWidget(label, 1)
        self.cross.toggled.connect(self._toggle_cross)

    def _toggle_cross(self, on: bool) -> None:
        self.img.cross = on
        self.img.render()

    def tick(self) -> None:
        fps = self.img.fps()
        live = fps > 0
        self.dot.setStyleSheet(f"color:{OK if live else (WARN if self.img.frames else MUTED)};")
        self.meta.setText(f"{fps:4.1f} fps · {self.img.frames} 帧")


# ---------------------------------------------------------------- 主体
class DebugSkin(QObject):
    def __init__(self, dbg: QMainWindow):
        super().__init__(dbg)
        self.dbg = dbg
        self.light_state = {"15": None, "60": None}
        self._build()

    # 原控件
    def w(self, name: str):
        return getattr(self.dbg, name)

    def _build(self) -> None:
        d = self.dbg
        old = d.takeCentralWidget()          # 原界面整体留着（隐藏），里面的控件被 Debug_UI 代码引用，不能删
        root = _prop(QWidget(), "dbgRoot")
        root.setObjectName("dbgRoot")
        if old is not None:
            old.setParent(root)
            old.hide()
            self._classic = old
        d.setCentralWidget(root)
        d.setStyleSheet(QSS)
        d.setWindowTitle("设备调试 · 相机 / 运动 / 对焦 / 光源")

        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(self._header())

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        split.addWidget(self._views())
        split.addWidget(self._side())
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(10, 10, 10, 10)
        bl.addWidget(split)
        v.addWidget(body, 1)

        sb = QStatusBar()
        d.setStatusBar(sb)
        self.status_msg = QLabel("就绪")
        sb.addWidget(self.status_msg, 1)
        self.status_right = QLabel("")
        sb.addPermanentWidget(self.status_right)

        self._hide_unused()
        self._wire_feedback()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(500)

        scr = d.screen() if hasattr(d, "screen") else None
        try:
            from PyQt5.QtWidgets import QApplication
            ag = (scr or QApplication.primaryScreen()).availableGeometry()
            d.resize(int(ag.width() * 0.86), int(ag.height() * 0.88))
            d.move(ag.x() + (ag.width() - d.width()) // 2, ag.y() + (ag.height() - d.height()) // 2)
        except Exception:
            d.resize(1500, 900)
        d.setMinimumSize(1100, 700)
        split.setSizes([max(600, d.width() - 420), 400])

    # ---- 顶部：标题 + 设备灯 + DRO
    def _header(self) -> QWidget:
        head = QFrame()
        head.setObjectName("dbgHeader")
        h = QHBoxLayout(head)
        h.setContentsMargins(16, 8, 16, 8)
        h.setSpacing(14)
        tl = QVBoxLayout()
        tl.setSpacing(0)
        t = QLabel("设备调试")
        t.setObjectName("dbgTitle")
        s = QLabel("三相机 · XY 载物台 · Z 轴 · 环形光源")
        s.setObjectName("dbgSub")
        tl.addWidget(t)
        tl.addWidget(s)
        h.addLayout(tl)
        if os.environ.get("XXP_MODE") == "twin":
            h.addWidget(_label("孪生仿真", "badge", "twin"))

        self.chips: Dict[str, QLabel] = {}
        for key, text in (("stage", "XY 载物台"), ("z", "Z 轴"), ("cam", "相机"), ("light", "光源")):
            c = _label(text, "chip")
            self.chips[key] = c
            h.addWidget(c)
        h.addStretch(1)

        dro = QFrame()
        dro.setObjectName("dro")
        dl = QHBoxLayout(dro)
        dl.setContentsMargins(14, 4, 14, 4)
        dl.setSpacing(6)
        self.dro: Dict[str, QLabel] = {}
        for ax in ("X", "Y", "Z"):
            dl.addWidget(_label(ax, "droAxis"))
            val = _label("—", "droVal")
            val.setMinimumWidth(118)
            val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.dro[ax] = val
            dl.addWidget(val)
            dl.addWidget(_label("mm", "droUnit"))
            if ax != "Z":
                dl.addSpacing(14)
        dro.setToolTip("实时坐标（来自控制器，每 0.1 s 刷新）")
        h.addWidget(dro)

        src = {"X": "doubleSpinBox_100", "Y": "doubleSpinBox_101", "Z": "doubleSpinBox_102"}
        for ax, name in src.items():
            sb = self.w(name)
            sb.valueChanged.connect(lambda val, a=ax: self._set_dro(a, val))
            self._set_dro(ax, sb.value())
        return head

    def _set_dro(self, ax: str, val: float) -> None:
        self.dro[ax].setText(f"{val:+.4f}")

    # ---- 左：三相机视图 + 概览
    def _views(self) -> QWidget:
        try:
            from window.debug_liubo_all import CAM_BACK, CAM_FRONT, CAM_FOCU
        except Exception:
            CAM_BACK, CAM_FRONT, CAM_FOCU = "", "", ""
        self.views = [
            CamView("焦后", CAM_BACK, self.w("label_9"), self.w("spinBox"), self.w("pushButton_20")),
            CamView("焦前", CAM_FRONT, self.w("label_10"), self.w("spinBox_3"), self.w("pushButton_18")),
            CamView("焦面", CAM_FOCU, self.w("label_8"), self.w("spinBox_2"), self.w("pushButton_19")),
        ]
        area = QWidget()
        g = QGridLayout(area)
        g.setContentsMargins(0, 0, 0, 0)
        g.setSpacing(8)
        g.addWidget(self.views[0], 0, 0)
        g.addWidget(self.views[1], 0, 1)
        g.addWidget(self.views[2], 1, 0)
        g.addWidget(self._overview(), 1, 1)
        g.setRowStretch(0, 1)
        g.setRowStretch(1, 1)
        g.setColumnStretch(0, 1)
        g.setColumnStretch(1, 1)
        return area

    def _overview(self) -> QWidget:
        card = Card("运行概览", "三台相机由 Z 轴控制卡 OUT0 硬触发；实时预览打开时约每 0.1 s 触发一次。")
        self.ov = QLabel("")
        self.ov.setTextFormat(Qt.RichText)
        self.ov.setWordWrap(True)
        self.ov.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        card.lay.addWidget(self.ov, 1)
        tips = _label("操作提示：Z+ / Z− 按住点动、松开即停；任何时候可按「Z 轴停止」。"
                      "调完曝光记得在「全部参数」里同步保存默认值。", "hint")
        tips.setWordWrap(True)
        card.lay.addWidget(tips)
        return card

    # ---- 右：分页操作
    def _side(self) -> QWidget:
        tabs = QTabWidget()
        tabs.setMinimumWidth(340)
        tabs.addTab(self._scroll(self._page_motion()), "运动")
        tabs.addTab(self._scroll(self._page_focus()), "对焦 · 光源")
        tabs.addTab(self._scroll(self._page_acq()), "采集 · 扫描")
        self.tabs = tabs
        return tabs

    @staticmethod
    def _scroll(page: QWidget) -> QScrollArea:
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sa.setWidget(page)
        return sa

    @staticmethod
    def _page(*cards) -> QWidget:
        p = QWidget()
        lay = QVBoxLayout(p)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(10)
        for c in cards:
            lay.addWidget(c)
        lay.addStretch(1)
        return p

    def _page_motion(self) -> QWidget:
        w = self.w
        z = Card("Z 轴点动", "按住 Z+ / Z− 连续移动，松开停止。")
        z.row(_role(w("btn_save_73"), "jog", "Z ＋", "按住上升"),
              _role(w("btn_save_72"), "jog", "Z －", "按住下降"))
        z.row(_role(w("btn_save_77"), "", "＋10 µm"), _role(w("btn_save_78"), "", "－10 µm"),
              _role(w("btn_save_76"), "", "Z 回零", "Z 轴以 1 mm/s 回原点"))
        z.lay.addWidget(_role(w("pushButton_21"), "danger", "■  Z 轴停止"))

        xy = Card("XY 载物台")
        xy.row(_role(w("btn_save_61"), "", "X 复位", "X 轴回原点"),
               _role(w("btn_save_66"), "", "Y 复位", "Y 轴回原点"))

        mv = Card("绝对定位", "输入目标坐标后点「移动」。")
        mv.form([
            ("X", _spin(w("doubleSpinBox_10"), " mm"), _role(w("btn_save_105"), "primary", "移动")),
            ("Y", _spin(w("doubleSpinBox_11"), " mm"), _role(w("btn_save_106"), "primary", "移动")),
            ("Z", _spin(w("doubleSpinBox_12"), " mm"), _role(w("btn_save_107"), "primary", "移动")),
        ])
        for n in ("btn_save_105", "btn_save_106", "btn_save_107"):
            w(n).setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            w(n).setMinimumWidth(64)

        sp = Card("速度")
        sp.form([("Z 速度", _spin(w("spinBox_15"), " µm/s", "Z 轴点动 / 定位速度"))])
        return self._page(z, xy, mv, sp)

    def _page_focus(self) -> QWidget:
        w = self.w
        f = Card("对焦", "在上下限之间搜索清晰度最高的位置。")
        f.form([("搜索上限", _spin(w("doubleSpinBox"), " mm")),
                ("搜索下限", _spin(w("doubleSpinBox_2"), " mm"))])
        f.lay.addWidget(_role(w("pushButton_25"), "primary", "自动对焦"))
        dp = _role(w("pushButton_26"), "", "深度学习对焦", "用 SwinFusion 模型一次预测离焦量")
        if getattr(self.dbg, "model", None) is None:
            dp.setEnabled(False)
            dp.setToolTip("本机没有深度对焦模型（bestxinxinxin.pth），此功能不可用")
        f.lay.addWidget(dp)

        lt = Card("环形光源")
        self.light_lbl = {}
        for ang, on_name, off_name in (("15", "pushButton", "pushButton_16"), ("60", "pushButton_17", "pushButton_31")):
            st = _label("—", "field")
            st.setMinimumWidth(36)
            self.light_lbl[ang] = st
            lt.row(_label(f"{ang}° 环光", "field"), st,
                   _role(w(on_name), "", "开"), _role(w(off_name), "", "关"), stretch=[2, 1, 2, 2])
        return self._page(f, lt)

    def _page_acq(self) -> QWidget:
        w = self.w
        live = Card("实时预览", "打开时定时触发三台相机拍照并刷新坐标；做整盘扫描时会自动接管。")
        t = _role(w("pushButton_2"), "", "实时预览（定时触发）")
        t.setCheckable(True)
        t.setChecked(bool(getattr(self.dbg, "timestatus", True)))
        live.lay.addWidget(t)

        sc = Card("整盘扫描", "从起点开始：底面对焦后按蛇形路线拍完 144 孔，结果送检测进程。")
        sc.form([("起点 X", _spin(w("doubleSpinBox_16"), " mm")),
                 ("起点 Y", _spin(w("doubleSpinBox_17"), " mm"))])
        sc.lay.addWidget(_role(w("pushButton_27"), "primary", "▶  底面对焦 + 整盘扫描"))
        sc.lay.addWidget(_role(w("pushButton_24"), "", "XY 扫图（只拍不检）"))

        ls = Card("层扫", "Z 方向分层拍照，用于看景深 / 找焦面。")
        ls.form([("上限", _spin(w("doubleSpinBox_9"), " mm")),
                 ("步进", _spin(w("doubleSpinBox_13"), " mm")),
                 ("下限", _spin(w("doubleSpinBox_14"), " mm"))])
        ls.lay.addWidget(_role(w("pushButton_12"), "", "开始层扫"))

        ds = Card("对焦数据集")
        ds.form([("焦面位置", _spin(w("doubleSpinBox_15"), " mm"))])
        ds.lay.addWidget(_role(w("pushButton_4"), "", "对焦数据集取图"))

        fl = Card("文件")
        fl.lay.addWidget(_role(w("pushButton_13"), "danger", "清空图片文件夹…", "选择文件夹后确认删除其中所有内容"))
        return self._page(live, sc, ls, ds, fl)

    def _hide_unused(self) -> None:
        # 没接功能 / 与新布局重复的旧控件：隐藏（对象保留，代码里对它们的读写照常）
        for n in ("pushButton_3", "pushButton_5", "pushButton_6", "pushButton_7", "pushButton_8", "pushButton_9",
                  "pushButton_11", "pushButton_22", "btn_save_74", "btn_save_75", "btn_save_80", "btn_save_81",
                  "doubleSpinBox_18", "doubleSpinBox_103", "doubleSpinBox_104", "spinBox_4", "label_13", "label_14"):
            o = getattr(self.dbg, n, None)
            if isinstance(o, QWidget):
                o.hide()

    # ---- 操作反馈
    def _wire_feedback(self) -> None:
        w = self.w
        for n in ("btn_save_105", "btn_save_106", "btn_save_107", "btn_save_61", "btn_save_66", "btn_save_76",
                  "btn_save_77", "btn_save_78", "pushButton_21", "pushButton_25", "pushButton_26", "pushButton_27",
                  "pushButton_24", "pushButton_12", "pushButton_4", "pushButton_20", "pushButton_18",
                  "pushButton_19", "pushButton_2"):
            b = w(n)
            b.clicked.connect(lambda _=False, b=b: self.say(f"已执行：{b.text().strip(' ▶■')}"))
        for ang, on_name, off_name in (("15", "pushButton", "pushButton_16"), ("60", "pushButton_17", "pushButton_31")):
            w(on_name).clicked.connect(lambda _=False, a=ang: self._light(a, True))
            w(off_name).clicked.connect(lambda _=False, a=ang: self._light(a, False))

    def _light(self, ang: str, on: bool) -> None:
        self.light_state[ang] = on
        lb = self.light_lbl[ang]
        lb.setText("开" if on else "关")
        lb.setStyleSheet(f"color:{OK if on else MUTED}; font-weight:bold;")
        self.say(f"{ang}° 环光已{'打开' if on else '关闭'}")

    def say(self, msg: str) -> None:
        self.status_msg.setText(f"{time.strftime('%H:%M:%S')}  {msg}")

    def _chip(self, key: str, text: str, color: str) -> None:
        c = self.chips[key]
        c.setText(f"<span style='color:{color}'>●</span> {text}")

    def _tick(self) -> None:
        d = self.dbg
        for v in self.views:
            v.tick()
        cams = len(getattr(d, "camList", []) or [])
        live = sum(1 for v in self.views if v.img.fps() > 0)
        self._chip("cam", f"相机 {cams}/3", OK if cams >= 3 else (WARN if cams else DANGER))
        timed = bool(getattr(d, "timestatus", False))
        has_g = getattr(d, "g", None) is not None
        self._chip("stage", "XY 载物台", OK if has_g else DANGER)
        self._chip("z", "Z 轴", OK if getattr(d, "Zmc", None) is not None else DANGER)
        ls = self.light_state
        lt = " / ".join(f"{a}°{'开' if ls[a] else '关'}" for a in ("15", "60") if ls[a] is not None) or "光源"
        self._chip("light", lt, OK if any(ls.values()) else MUTED)
        btn = getattr(d, "pushButton_2", None)
        if btn is not None and btn.isCheckable() and btn.isChecked() != timed:
            btn.setChecked(timed)
        rows = "".join(
            f"<tr><td style='color:{MUTED};padding-right:12px'>{v.title}</td>"
            f"<td>{v.img.fps():.1f} fps</td><td style='padding-left:12px'>{v.img.frames} 帧</td></tr>"
            for v in self.views)
        state = getattr(d, "thread_run_status", "") or ("实时预览" if timed else "空闲")
        self.ov.setText(
            f"<table cellspacing=4>"
            f"<tr><td style='color:{MUTED};padding-right:12px'>状态</td><td colspan=2><b>{state}</b></td></tr>"
            f"<tr><td style='color:{MUTED};padding-right:12px'>实时预览</td>"
            f"<td colspan=2 style='color:{OK if timed else MUTED}'>{'开' if timed else '关'}</td></tr>"
            f"{rows}</table>")
        self.status_right.setText(f"相机在线 {cams}/3 · 出图 {live}/3")


def apply_debug_skin(dbg: QMainWindow) -> Optional[DebugSkin]:
    """把工业风界面套到已经 loadUi 并接好信号的 Debug_UI 上。失败时保留原界面。"""
    old = dbg.centralWidget()
    style, title = dbg.styleSheet(), dbg.windowTitle()
    try:
        skin = DebugSkin(dbg)
        dbg._skin = skin
        dbg._preview_div = 2          # 预览图分辨率：原来 1/5，视图放大后用 1/2 才清楚
        return skin
    except Exception as e:            # 新界面出问题绝不能影响设备调试：退回原界面
        print(f"设备调试新界面加载失败，使用原界面：{e!r}")
        try:
            if old is not None and dbg.centralWidget() is not old:
                old.setParent(None)
                dbg.setCentralWidget(old)
                old.show()
            dbg.setStyleSheet(style)
            dbg.setWindowTitle(title)
        except Exception:
            pass
        return None
