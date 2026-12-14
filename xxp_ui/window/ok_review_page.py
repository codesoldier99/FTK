# -*- coding: utf-8 -*-
"""OK 片复核 / 外测真值审图页。

功能：选文件夹或任务 → v31 低置信度预筛 → 看图（缩放、拖动、三焦面自动对齐切换、辅助视图）
→ 真值框 / 模型框 / 算法候选框叠加 → 逐框结论 + 确认等级 → 片级结论（工厂分区规则实时判定）
→ 背靠背标注后在「仲裁」模式逐条裁定分歧。

两种用法：
  1) 嵌入 SIL 主界面：顶栏「OK片复核」按钮（window/ui_lixian.py 调用 install_ok_review）
  2) 单独运行：python -m window.ok_review_page   （或 04_OK片复核.bat）

快捷键（看图区有焦点时）：
  1–9 框结论 · Ctrl+1/2/3 物理确认/图像确定/存疑 · 空格 下一个框 · Enter 确认并下一张 · →/N ←/P 翻页
  B 其余未标框一键标注 · A 补画漏检框 · M 测量 · Delete 删除人工框
  Q/W/E 焦前/焦面/焦后 · V 切换显示（原图/增强/背景扣除/亮脊） · C 原图↔增强 · Z 分区/平边 · F 适应 · 0 原始大小
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
from PyQt5.QtCore import QLineF, QPointF, QRectF, QSettings, Qt, QThread, pyqtSignal
from PyQt5.QtGui import QBrush, QColor, QFont, QImage, QKeySequence, QPainter, QPen, QPixmap
from PyQt5.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog,
    QFrame, QGraphicsEllipseItem, QGraphicsLineItem, QGraphicsPixmapItem, QGraphicsRectItem, QGraphicsScene,
    QGraphicsSimpleTextItem, QGraphicsView, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QRadioButton, QScrollArea, QShortcut,
    QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

try:  # 包内导入（SIL）与直接运行都支持
    from . import ok_review_engine as E
    from . import ok_review_geom as G
except ImportError:  # pragma: no cover
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import ok_review_engine as E  # type: ignore
    import ok_review_geom as G  # type: ignore

ACCENT = "#0d9488"
CLS_COLOR = {0: QColor("#f59e0b"), 1: QColor("#ef4444"), 2: QColor("#a855f7")}
SRC_COLOR = {"gt": QColor("#22c55e"), "cand": QColor("#94a3b8"), "manual": QColor("#facc15")}
BLIND_COLOR = QColor("#f97316")
LABEL_COLOR = {
    "defect_pit": QColor("#ef4444"), "defect_chip": QColor("#ef4444"), "defect_scratch": QColor("#ef4444"),
    "dust": QColor("#38bdf8"), "fiber": QColor("#38bdf8"), "blur": QColor("#60a5fa"),
    "edge": QColor("#94a3b8"), "fp_other": QColor("#22c55e"), "unsure": QColor("#facc15"),
}
STATUS_TEXT = {"clean": "合格", "defect": "有缺陷", "recheck": "需复核", "bad_image": "图像异常"}
VIEW_MODES = [("raw", "原图"), ("contrast", "对比度增强"), ("bgsub", "背景扣除"), ("ridge", "亮脊响应")]
REQUIRED_SRCS = {"gt", "model", "manual"}   # 必须下结论的框；算法候选只作提示
ARBITER = "仲裁"
FILTERS = ["待审队列（有框 + 抽检）", "全部", "未审", "已审", "有真缺陷", "需物理复核", "重叠（两人都审）",
           "分歧（仲裁队列）"]

STYLE = f"""
QWidget#OkReviewPage {{ background: #0f172a; }}
QWidget#OkReviewPage QLabel {{ color: #e2e8f0; font: 10pt "Microsoft YaHei UI"; }}
QWidget#OkReviewPage QLabel[role="muted"] {{ color: #94a3b8; font-size: 9pt; }}
QWidget#OkReviewPage QLabel[role="title"] {{ color: #f8fafc; font: bold 13pt "Microsoft YaHei UI"; }}
QWidget#OkReviewPage QLabel[role="info"] {{ color: #cbd5e1; font-size: 9pt; background: #0b1222;
    border: 1px solid #1f2937; border-radius: 4px; padding: 4px; }}
QWidget#OkReviewPage QPushButton {{ background: #1e293b; color: #e2e8f0; border: 1px solid #334155;
    border-radius: 6px; padding: 4px 9px; font: 10pt "Microsoft YaHei UI"; }}
QWidget#OkReviewPage QPushButton:hover {{ border-color: {ACCENT}; }}
QWidget#OkReviewPage QPushButton:checked {{ background: {ACCENT}; color: white; border-color: {ACCENT}; }}
QWidget#OkReviewPage QPushButton[role="primary"] {{ background: {ACCENT}; color: white; border-color: {ACCENT}; }}
QWidget#OkReviewPage QPushButton:disabled {{ color: #64748b; }}
QWidget#OkReviewPage QTableWidget {{ background: #111827; color: #e2e8f0; gridline-color: #1f2937;
    selection-background-color: #134e4a; font: 9pt "Microsoft YaHei UI"; border: 1px solid #334155; }}
QWidget#OkReviewPage QHeaderView::section {{ background: #1e293b; color: #cbd5e1; border: 0; padding: 4px; }}
QWidget#OkReviewPage QLineEdit, QWidget#OkReviewPage QPlainTextEdit, QWidget#OkReviewPage QComboBox,
QWidget#OkReviewPage QDoubleSpinBox {{ background: #111827; color: #e2e8f0; border: 1px solid #334155;
    border-radius: 4px; padding: 3px; font: 10pt "Microsoft YaHei UI"; }}
QWidget#OkReviewPage QRadioButton, QWidget#OkReviewPage QCheckBox {{ color: #e2e8f0; font: 10pt "Microsoft YaHei UI"; }}
QWidget#OkReviewPage QProgressBar {{ background: #111827; color: #e2e8f0; border: 1px solid #334155;
    border-radius: 4px; text-align: center; }}
QWidget#OkReviewPage QProgressBar::chunk {{ background: {ACCENT}; }}
QWidget#OkReviewPage QFrame[role="card"] {{ background: #111827; border: 1px solid #1f2937; border-radius: 8px; }}
"""


def _short_name(rel: str) -> str:
    """2026-10-28-19-51-12/焦面/4153.bmp → 10-28 19:51 #4153；pos3_surface1_焦面.jpg → pos3 面1"""
    parts = rel.split("/")
    m = re.match(r"\d{4}-(\d{2})-(\d{2})-(\d{2})-(\d{2})", parts[0]) if parts else None
    stem = Path(parts[-1]).stem
    if m:
        return f"{m.group(1)}-{m.group(2)} {m.group(3)}:{m.group(4)} #{stem}"
    m2 = re.match(r"pos(\d+)_surface(\d)", stem)
    if m2:
        return f"pos{m2.group(1)} 面{m2.group(2)}"
    return "/".join(parts[-2:])


def _short_role(role: str) -> str:
    for k, v in (("OK174", "OK174外测"), ("train_neg", "复判训练"), ("val_neg", "复判验证"),
                 ("重拍", "v3重拍"), ("v3已注入", "v3训练")):
        if k in role:
            return v
    return role


def _srcs(b) -> List[str]:
    return list(b.get("srcs") or [b.get("src")])


def _required(b) -> bool:
    return bool(set(_srcs(b)) & REQUIRED_SRCS)


def _iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0])); iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def _same_spot(a, b) -> bool:
    """同一目标：IoU > 0.2，或一方中心落在另一方（外扩 3 px）内且尺寸相近。"""
    if _iou(a, b) > 0.2:
        return True
    for p, q in ((a, b), (b, a)):
        cx, cy = (p[0] + p[2]) / 2, (p[1] + p[3]) / 2
        if q[0] - 3 <= cx <= q[2] + 3 and q[1] - 3 <= cy <= q[3] + 3:
            sp = max(p[2] - p[0], p[3] - p[1]); sq = max(q[2] - q[0], q[3] - q[1])
            if min(sp, sq) / max(sp, sq, 1e-6) > 0.25:
                return True
    return False


def merge_boxes(boxes: List[dict], new: List[dict]) -> List[dict]:
    """把新来源的框并进现有列表：同 id 跳过；与已有框是同一目标则只追加来源，否则新增。"""
    ids = {i for b in boxes for i in (b.get("ids") or [b.get("id")])}
    for nb in new:
        if nb["id"] in ids:
            continue
        hit = next((b for b in boxes if _same_spot(b["xyxy"], nb["xyxy"])), None)
        if hit is not None:
            s = _srcs(hit)
            if nb["src"] not in s:
                s.append(nb["src"])
            hit["srcs"] = s
            hit["ids"] = list(hit.get("ids") or [hit.get("id")]) + [nb["id"]]
            if nb["src"] == "model" and hit.get("conf") is None:
                hit["conf"], hit["cls"], hit["cls_name"] = nb.get("conf"), nb.get("cls"), nb.get("cls_name")
            if nb["src"] == "gt":
                hit["gt_cls"] = nb.get("gt_cls")
            if nb["src"] == "cand" and not hit.get("kind"):
                hit["kind"] = nb.get("kind")
        else:
            b = dict(nb); b["srcs"] = [nb["src"]]; b["ids"] = [nb["id"]]
            boxes.append(b)
        ids.add(nb["id"])
    return boxes


# ====================================================================== 看图控件
class ImageView(QGraphicsView):
    boxDrawn = pyqtSignal(list)      # [x1,y1,x2,y2]（焦面坐标）
    boxClicked = pyqtSignal(int)     # 当前图内框的序号
    measured = pyqtSignal(list)      # [x1,y1,x2,y2] 测量线端点

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QBrush(QColor("#020617")))
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setFocusPolicy(Qt.StrongFocus)
        self.pix_item: Optional[QGraphicsPixmapItem] = None
        self.box_items: list = []
        self.tool = None            # None | "draw" | "measure"
        self._drag_start: Optional[QPointF] = None
        self._rubber = None
        self._auto_rect = "fit"
        self._img_ref = None
        self.size_hw = (2048, 2048)

    # ---- 图像
    def set_gray(self, arr: np.ndarray, keep_view: bool = False, offset=(0.0, 0.0)):
        arr = np.ascontiguousarray(arr)
        self._img_ref = arr
        h, w = arr.shape[:2]; self.size_hw = (h, w)
        qimg = QImage(arr.data, w, h, w, QImage.Format_Grayscale8)
        old = self.transform() if keep_view else None
        center = self.mapToScene(self.viewport().rect().center()) if keep_view else None
        self.scene().clear(); self.box_items = []
        self.pix_item = self.scene().addPixmap(QPixmap.fromImage(qimg))
        self.pix_item.setOffset(-offset[0], -offset[1])   # 焦前/焦后按外圆对齐到焦面坐标
        self.scene().setSceneRect(QRectF(0, 0, w, h))
        if keep_view and old is not None:
            self.setTransform(old); self.centerOn(center)
        else:
            self.fit()

    def fit(self):
        self._auto_rect = "fit"
        if self.pix_item is not None:
            self.fitInView(self.scene().sceneRect(), Qt.KeepAspectRatio)

    def actual(self):
        self._auto_rect = None
        self.resetTransform()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._auto_rect == "fit":
            self.fit()
        elif isinstance(self._auto_rect, QRectF):
            self.fitInView(self._auto_rect, Qt.KeepAspectRatio)

    def zoom_to(self, xyxy, ctx: float = 6.0):
        x1, y1, x2, y2 = xyxy
        s = max(x2 - x1, y2 - y1, 24) * ctx
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        self._auto_rect = QRectF(cx - s / 2, cy - s / 2, s, s)
        self.fitInView(self._auto_rect, Qt.KeepAspectRatio)

    def wheelEvent(self, e):
        self._auto_rect = None
        f = 1.25 if e.angleDelta().y() > 0 else 0.8
        self.scale(f, f)

    # ---- 叠加
    def _add(self, it, z=1):
        it.setZValue(z); self.scene().addItem(it); self.box_items.append(it)

    def _text(self, s, x, y, col, z=3, size=9):
        t = QGraphicsSimpleTextItem(s); t.setFont(QFont("Microsoft YaHei UI", size)); t.setBrush(QBrush(col))
        t.setFlag(QGraphicsSimpleTextItem.ItemIgnoresTransformations, True)
        t.setPos(x, y); self._add(t, z)

    def draw_overlays(self, boxes: List[dict], selected: int, opt: dict):
        for it in self.box_items:
            self.scene().removeItem(it)
        self.box_items = []
        if self.pix_item is None:
            return
        geo = opt.get("geo")
        if opt.get("roi"):
            r = E.ROI
            el = QGraphicsEllipseItem(r[0] - r[2], r[1] - r[2], 2 * r[2], 2 * r[2])
            pen = QPen(QColor(13, 148, 136, 110), 2, Qt.DashLine); pen.setCosmetic(True); el.setPen(pen); self._add(el)
        if opt.get("zones") and geo and geo.get("ok"):
            cx, cy = geo["center"]; R = geo["radius"]
            prev = 0.0
            for ratio, name in G.ZONE_EDGES:
                rr = ratio * R
                el = QGraphicsEllipseItem(cx - rr, cy - rr, 2 * rr, 2 * rr)
                pen = QPen(QColor(56, 189, 248, 150), 1.2, Qt.DashLine if ratio < 1 else Qt.SolidLine)
                pen.setCosmetic(True); el.setPen(pen); self._add(el)
                mid = (prev + ratio) / 2 * R
                self._text(name, cx + mid * 0.7071 - 6, cy - mid * 0.7071 - 8, QColor(125, 211, 252), size=11)
                prev = ratio
            fl = geo.get("flat")
            if fl:
                (ax, ay), (bx, by) = fl["corners"]
                ln = QGraphicsLineItem(ax, ay, bx, by)
                pen = QPen(QColor("#e879f9"), 1.6); pen.setCosmetic(True); ln.setPen(pen); self._add(ln)
                for px, py in fl["corners"]:
                    el = QGraphicsEllipseItem(px - 14, py - 14, 28, 28)
                    pen = QPen(QColor("#e879f9"), 2); pen.setCosmetic(True); el.setPen(pen); self._add(el)
                    # 拐角 ±5° 的径向界线（口径待定区）
                    a0 = np.arctan2(py - cy, px - cx)
                    for da in (-5, 5):
                        a = a0 + np.radians(da)
                        l2 = QGraphicsLineItem(cx + 0.85 * R * np.cos(a), cy + 0.85 * R * np.sin(a),
                                               cx + 1.03 * R * np.cos(a), cy + 1.03 * R * np.sin(a))
                        pen = QPen(QColor(232, 121, 249, 140), 1, Qt.DotLine); pen.setCosmetic(True); l2.setPen(pen); self._add(l2)
                    self._text("拐角", px + 16, py - 10, QColor("#e879f9"))
        vis = opt.get("visible", set())
        blind = opt.get("blind", False)
        for i, b in enumerate(boxes):
            s = _srcs(b)
            if i != selected and not (set(s) & vis):
                continue
            x1, y1, x2, y2 = b["xyxy"]
            lab = b.get("label")
            if lab:
                col = LABEL_COLOR.get(lab, QColor("#e2e8f0"))
            elif blind:
                col = SRC_COLOR["cand"] if s == ["cand"] else BLIND_COLOR
            elif "gt" in s:
                col = SRC_COLOR["gt"]
            elif "model" in s:
                col = CLS_COLOR.get(b.get("cls"), QColor("#f97316"))
            elif "manual" in s:
                col = SRC_COLOR["manual"]
            else:
                col = SRC_COLOR["cand"]
            pad = 4
            it = QGraphicsRectItem(x1 - pad, y1 - pad, x2 - x1 + 2 * pad, y2 - y1 + 2 * pad)
            style = Qt.SolidLine
            if s == ["cand"]:
                style = Qt.DotLine
            elif "manual" in s:
                style = Qt.DashLine
            pen = QPen(col, 3 if i == selected else (1.0 if s == ["cand"] else 1.6), style); pen.setCosmetic(True)
            it.setPen(pen); it.setData(0, i); self._add(it, 2 if i == selected else 1)
            if s == ["cand"] and i != selected and not lab:
                continue  # 候选框不写字，免得满屏
            tag = f"{i + 1}"
            if not blind:
                if "gt" in s and b.get("gt_cls") is not None:
                    tag += f" 真值:{E.CLS_NAMES.get(b['gt_cls'], '')}"
                if "model" in s and b.get("conf") is not None:
                    tag += f" {b.get('cls_name', '')} {b.get('conf', 0):.2f}"
            if s == ["manual"]:
                tag += " 人工"
            if lab:
                tag += f" → {E.BOX_LABEL_CN.get(lab, '')}"
            self._text(tag, x1 - pad, y1 - pad - 2, col)
        m = opt.get("measure")
        if m:
            x1, y1, x2, y2 = m
            ln = QGraphicsLineItem(x1, y1, x2, y2)
            pen = QPen(QColor("#fde047"), 2); pen.setCosmetic(True); ln.setPen(pen); self._add(ln, 4)
            L = float(np.hypot(x2 - x1, y2 - y1)) * G.PX_UM
            self._text(f"{L:.1f} µm（Δx {abs(x2 - x1) * G.PX_UM:.1f} · Δy {abs(y2 - y1) * G.PX_UM:.1f}）",
                       x2 + 6, y2 + 6, QColor("#fde047"), z=5, size=10)

    # ---- 鼠标：补框 / 测量 / 点选
    def mousePressEvent(self, e):
        if self.tool and e.button() == Qt.LeftButton and self.pix_item is not None:
            self._drag_start = self.mapToScene(e.pos())
            if self.tool == "draw":
                self._rubber = self.scene().addRect(QRectF(self._drag_start, self._drag_start),
                                                    QPen(QColor("#facc15"), 0, Qt.DashLine))
            else:
                self._rubber = self.scene().addLine(QLineF(self._drag_start, self._drag_start), QPen(QColor("#fde047"), 0))
            return
        if e.button() == Qt.LeftButton and not self.tool:
            for it in self.items(e.pos()):
                if isinstance(it, QGraphicsRectItem) and it.data(0) is not None:
                    self.boxClicked.emit(int(it.data(0)))
                    break
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag_start is not None and self._rubber is not None:
            p = self.mapToScene(e.pos())
            if self.tool == "draw":
                self._rubber.setRect(QRectF(self._drag_start, p).normalized())
            else:
                self._rubber.setLine(QLineF(self._drag_start, p))
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._drag_start is not None and self._rubber is not None:
            p0, p1 = self._drag_start, self.mapToScene(e.pos())
            self.scene().removeItem(self._rubber); self._rubber = None; self._drag_start = None
            if self.tool == "draw":
                r = QRectF(p0, p1).normalized()
                if r.width() >= 3 and r.height() >= 3:
                    self.boxDrawn.emit([round(r.left(), 1), round(r.top(), 1), round(r.right(), 1), round(r.bottom(), 1)])
            else:
                self.measured.emit([round(p0.x(), 1), round(p0.y(), 1), round(p1.x(), 1), round(p1.y(), 1)])
            return
        super().mouseReleaseEvent(e)

    def set_tool(self, tool):
        self.tool = tool
        self.setDragMode(QGraphicsView.NoDrag if tool else QGraphicsView.ScrollHandDrag)
        self.viewport().setCursor(Qt.CrossCursor if tool else Qt.OpenHandCursor)


# ====================================================================== 三焦面清晰度小图
class FocusBars(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.prof: Dict[str, dict] = {}
        self.setMinimumHeight(64)

    def set_profile(self, prof):
        self.prof = prof or {}
        self.update()

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#0b1222"))
        names = ["焦前", "焦面", "焦后"]
        vals = [self.prof.get(n, {}).get("sharp") for n in names]
        mx = max([v for v in vals if v is not None] + [1e-6])
        w = self.width(); h = self.height(); bw = (w - 40) / 3
        p.setFont(QFont("Microsoft YaHei UI", 8))
        for i, (n, v) in enumerate(zip(names, vals)):
            x = 20 + i * bw
            if v is not None:
                bh = (h - 30) * v / mx
                p.fillRect(QRectF(x + bw * 0.25, h - 18 - bh, bw * 0.5, bh), QColor(ACCENT if n == "焦面" else "#64748b"))
                ty = max(h - 30 - bh - 12, 0.0) if bh < h - 44 else h - 18 - bh + 2
                p.setPen(QColor("#e2e8f0")); p.drawText(QRectF(x, ty, bw, 12), Qt.AlignCenter, f"{v:.1f}")
            p.setPen(QColor("#94a3b8")); p.drawText(QRectF(x, h - 16, bw, 14), Qt.AlignCenter, n)
        p.end()


def home_userdata() -> Optional[Path]:
    """学习版的用户数据目录（home_launch 设置 XXP_USERDATA；旧版本只有 XXP_ADDON_DIR = userdata/addons）。"""
    if os.environ.get("XXP_EDITION") != "home":
        return None
    if os.environ.get("XXP_USERDATA"):
        return Path(os.environ["XXP_USERDATA"])
    if os.environ.get("XXP_ADDON_DIR"):
        return Path(os.environ["XXP_ADDON_DIR"]).parent
    return None


def seed_home_cache(work: Path) -> None:
    """安装包自带示例整盘的预筛 / 算法结果（data/示例整盘_复核缓存）：第一次用时拷到用户数据目录，打开就有框。"""
    src = Path(__file__).resolve().parents[2] / "data" / "示例整盘_复核缓存"
    if not src.is_dir():
        return
    import shutil
    for sub in ("prescreen_v31_c010", "algo_cache"):
        s, d = src / sub, work / sub
        if not s.is_dir():
            continue
        for f in s.rglob("*.json"):
            t = d / f.relative_to(s)
            if not t.exists():
                t.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, t)


# ====================================================================== 后台线程
class PrescreenThread(QThread):
    progress = pyqtSignal(int, int, str)
    failed = pyqtSignal(str)

    def __init__(self, jobs, conf, weights, parent=None):
        super().__init__(parent)
        self.jobs, self.conf, self.weights = jobs, conf, weights
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        try:
            ps = E.Prescreener(conf=self.conf, weights=self.weights)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"无法加载 v31 模型：{e}\n（需要 torch + ultralytics；没有 GPU 也能跑，只是慢）")
            return
        n = len(self.jobs)
        for i, (img, out) in enumerate(self.jobs, 1):
            if self._stop:
                break
            try:
                ps.run_file(img, out)
            except Exception as e:  # noqa: BLE001
                self.progress.emit(i, n, f"失败 {Path(img).name}: {e}")
                continue
            self.progress.emit(i, n, Path(img).name)


class AlgoThread(QThread):
    """预计算拟圆、平边、候选框、焦面平移（每图约 1.5 s）。"""
    progress = pyqtSignal(int, int, str)

    def __init__(self, cache: G.AlgoCache, jobs, parent=None):
        super().__init__(parent)
        self.cache, self.jobs = cache, jobs
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        n = len(self.jobs)
        for i, (key, planes) in enumerate(self.jobs, 1):
            if self._stop:
                break
            try:
                self.cache.compute(key, planes, lambda p: E.imread_any(p, gray=True))
                self.progress.emit(i, n, Path(planes["焦面"]).name)
            except Exception as e:  # noqa: BLE001
                self.progress.emit(i, n, f"失败 {key}: {e}")


# ====================================================================== 主页面
class OkReviewPage(QWidget):
    def __init__(self, on_back=None, parent=None, default_model: Optional[str] = None):
        super().__init__(parent)
        self.setObjectName("OkReviewPage")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(STYLE)
        self.on_back = on_back
        self.settings = QSettings("FOCtek", "xxp_ok_review")
        self.default_model = default_model
        self.root: Optional[Path] = None
        self.task: dict = {}
        self.key_prefix = ""
        self.items: List[dict] = []      # {rel, role, overlap, owner, gt, gt_verdict}
        self.view_rows: List[int] = []
        self.cur: int = -1
        self.boxes: List[dict] = []
        self.sel_box = -1
        self.plane = "焦面"
        self.store: Optional[E.ReviewStore] = None
        self.thread: Optional[PrescreenThread] = None
        self.algo_thread: Optional[AlgoThread] = None
        self.mode = "annotate"
        self.arb = None                  # {"A": name, "B": name, "a": items, "b": items}
        self._pre_cache: Dict[str, Optional[dict]] = {}
        self._planes: Dict[str, np.ndarray] = {}
        self._algo: dict = {}
        self._view_cache: Dict[tuple, np.ndarray] = {}
        self._measure = None
        self._build()
        self._restore()

    # ------------------------------------------------------------ 布局
    def _btn(self, text, slot=None, checkable=False, role=None, tip=None):
        b = QPushButton(text)
        b.setCheckable(checkable)
        if role:
            b.setProperty("role", role)
        if tip:
            b.setToolTip(tip)
        if slot:
            b.clicked.connect(slot)
        b.setFocusPolicy(Qt.NoFocus)
        return b

    def _label(self, text, role=None):
        l = QLabel(text)
        if role:
            l.setProperty("role", role)
        return l

    def _check(self, text, on=True, slot=None, tip=None):
        c = QCheckBox(text); c.setChecked(on); c.setFocusPolicy(Qt.NoFocus)
        if tip:
            c.setToolTip(tip)
        c.toggled.connect(slot or (lambda _: self.redraw()))
        return c

    def _build(self):
        root = QVBoxLayout(self); root.setContentsMargins(10, 8, 10, 8); root.setSpacing(6)

        # 第一行：标题、模式、复核人、数据
        r1 = QHBoxLayout(); r1.setSpacing(8)
        r1.addWidget(self._label("OK 片复核 / 外测真值", "title"))
        r1.addSpacing(8)
        r1.addWidget(self._label("模式"))
        self.modeBox = QComboBox(); self.modeBox.addItems(["标注", "仲裁"])
        self.modeBox.setToolTip("标注：每人独立标注（背靠背）。仲裁：合并两人的记录，逐条裁定分歧。")
        self.modeBox.currentIndexChanged.connect(self._mode_changed)
        r1.addWidget(self.modeBox)
        r1.addWidget(self._label("复核人"))
        self.reviewerBox = QComboBox(); self.reviewerBox.setEditable(True)
        self.reviewerBox.addItems(["学生A", "学生B", "老师"]); self.reviewerBox.setMinimumWidth(90)
        self.reviewerBox.currentTextChanged.connect(self._reviewer_changed)
        r1.addWidget(self.reviewerBox)
        r1.addWidget(self._btn("打开任务文件", self.open_task, tip="assignment_*.json（OK 片复核）或 gold_*.json（外测真值）"))
        r1.addWidget(self._btn("打开文件夹", self.open_folder, tip="复核任意文件夹（含子目录）里的图"))
        self.planeOnly = QCheckBox("只看焦面图"); self.planeOnly.setChecked(True)
        r1.addWidget(self.planeOnly)
        self.rootLabel = self._label("未选择图像", "muted"); r1.addWidget(self.rootLabel, 1)
        r1.addWidget(self._btn("导出 CSV", self.export_csv))
        r1.addWidget(self._btn("打开记录文件夹", self.open_review_dir))
        if self.on_back:
            r1.addWidget(self._btn("返回", self.on_back))
        root.addLayout(r1)

        # 第二行：预筛 / 预计算 / 仲裁来源
        r2 = QHBoxLayout(); r2.setSpacing(8)
        r2.addWidget(self._label("v31 预筛  置信度 ≥"))
        self.confSpin = QDoubleSpinBox(); self.confSpin.setRange(0.01, 0.9); self.confSpin.setSingleStep(0.05)
        self.confSpin.setValue(0.10); self.confSpin.setDecimals(2); r2.addWidget(self.confSpin)
        self.runBtn = self._btn("运行预筛", self.run_prescreen, role="primary", tip="已有结果自动跳过")
        r2.addWidget(self.runBtn)
        self.algoBtn = self._btn("预计算辅助", self.run_algo,
                                 tip="后台计算拟圆、分区、平边、算法候选框和三焦面对齐（每张约 1.5 秒，已有结果跳过）")
        r2.addWidget(self.algoBtn)
        self.stopBtn = self._btn("停止", self.stop_threads); self.stopBtn.setEnabled(False); r2.addWidget(self.stopBtn)
        self.prog = QProgressBar(); self.prog.setMaximumHeight(20); self.prog.setFormat("%v / %m"); r2.addWidget(self.prog, 1)
        self.arbBtn = self._btn("选择两份记录…", self.choose_arb_files, tip="仲裁模式：选择两名复核人的 review_*.json")
        self.arbBtn.setVisible(False); r2.addWidget(self.arbBtn)
        r2.addWidget(self._btn("目录…", self.choose_dirs, tip="预筛结果、复核记录、算法缓存的位置"))
        r2.addWidget(self._btn("模型…", self.choose_model, tip="v31 权重 best.pt"))
        root.addLayout(r2)
        self.pathInfo = self._label("", "muted"); root.addWidget(self.pathInfo)

        split = QSplitter(Qt.Horizontal); split.setChildrenCollapsible(False)

        # 左：图像清单
        left = QFrame(); left.setProperty("role", "card"); lv = QVBoxLayout(left); lv.setContentsMargins(6, 6, 6, 6)
        fl = QHBoxLayout()
        self.filterBox = QComboBox(); self.filterBox.addItems(FILTERS)
        self.filterBox.currentIndexChanged.connect(self.refresh_table)
        self.sortBox = QComboBox(); self.sortBox.addItems(["按最高置信度", "按文件顺序"])
        self.sortBox.currentIndexChanged.connect(self.refresh_table)
        fl.addWidget(self.filterBox, 1); fl.addWidget(self.sortBox)
        lv.addLayout(fl)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["图像", "用途", "框", "最高", "结论", "备注"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        hh = self.table.horizontalHeader(); hh.setSectionResizeMode(0, QHeaderView.Stretch)
        for c in range(1, 6):
            hh.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._table_selected)
        lv.addWidget(self.table, 1)
        self.statLabel = self._label("", "muted"); self.statLabel.setWordWrap(True); lv.addWidget(self.statLabel)
        left.setMinimumWidth(320)
        split.addWidget(left)

        # 中：看图
        mid = QWidget(); mv = QVBoxLayout(mid); mv.setContentsMargins(0, 0, 0, 0); mv.setSpacing(4)
        tb = QHBoxLayout(); tb.setSpacing(5)
        self.planeBtns = {}
        grp = QButtonGroup(self); grp.setExclusive(True)
        for key, pl in (("Q", "焦前"), ("W", "焦面"), ("E", "焦后")):
            b = self._btn(f"{pl} ({key})", lambda _=False, p=pl: self.set_plane(p), checkable=True)
            grp.addButton(b); self.planeBtns[pl] = b; tb.addWidget(b)
        self.planeBtns["焦面"].setChecked(True)
        self.otherSideBtn = self._btn("另一面", self.toggle_side, tip="surface1 ↔ surface2（整盘图）")
        tb.addWidget(self.otherSideBtn)
        tb.addSpacing(6)
        self.viewBox = QComboBox()
        for k, cn in VIEW_MODES:
            self.viewBox.addItem(cn, k)
        self.viewBox.setCurrentIndex(1); self.viewBox.setToolTip("V 循环切换")
        self.viewBox.currentIndexChanged.connect(lambda _: self.load_image(keep_view=True))
        tb.addWidget(self.viewBox)
        tb.addWidget(self._btn("适应 (F)", lambda: self.view.fit()))
        tb.addWidget(self._btn("1:1 (0)", lambda: self.view.actual()))
        self.drawBtn = self._btn("补画框 (A)", lambda: self.set_tool("draw"), checkable=True,
                                 tip="在图上左键拖出一个框，标记模型没检出的目标")
        self.measBtn = self._btn("测量 (M)", lambda: self.set_tool("measure"), checkable=True,
                                 tip="在图上左键拖一条线，显示长度（µm）；选中框时记为该框的测量值")
        tb.addWidget(self.drawBtn); tb.addWidget(self.measBtn)
        tb.addStretch(1)
        mv.addLayout(tb)
        tb2 = QHBoxLayout(); tb2.setSpacing(10)
        tb2.addWidget(self._label("显示：", "muted"))
        self.showGt = self._check("真值框", tip="任务文件中的现有真值（绿色）")
        self.showModel = self._check("模型框", tip="v31 预筛框（按类别着色）")
        self.showCand = self._check("算法候选", on=False, slot=self._cand_toggled,
                                    tip="亮斑 / 线状 / 外缘缺口（灰色点线，只作提示，不强制下结论）")
        self.showManual = self._check("人工框")
        self.showZones = self._check("分区/平边 (Z)", tip="A/B/C/D 分区圈、平边、两个拐角（±5° 为口径待定区）")
        self.showRoi = self._check("ROI 圆", on=False)
        self.blindBox = self._check("盲审", on=False, slot=lambda _: (self.fill_box_table(), self.redraw()),
                                    tip="隐藏真值与模型的类别、置信度，避免先入为主")
        for w in (self.showGt, self.showModel, self.showCand, self.showManual, self.showZones, self.showRoi, self.blindBox):
            tb2.addWidget(w)
        tb2.addStretch(1)
        self.imgTitle = self._label("", "muted"); tb2.addWidget(self.imgTitle)
        mv.addLayout(tb2)
        self.view = ImageView(); mv.addWidget(self.view, 1)
        self.view.boxDrawn.connect(self.add_manual_box)
        self.view.boxClicked.connect(self.select_box)
        self.view.measured.connect(self._on_measured)
        self.hint = self._label("滚轮缩放 · 左键拖动平移 · 1–9 框结论 · Ctrl+1/2/3 确认等级 · 空格 下一个框 · "
                                "Enter 确认并下一张 · ←/→ 翻页 · V 显示方式 · M 测量", "muted")
        mv.addWidget(self.hint)
        split.addWidget(mid)

        # 右：框与结论（内容多，放进滚动区，避免小屏幕上被挤扁）
        right = QFrame(); right.setProperty("role", "card"); rv = QVBoxLayout(right); rv.setContentsMargins(8, 8, 8, 8)
        rv.setSpacing(5)
        rv.addWidget(self._label("本图框（点击定位）"))
        self.boxTable = QTableWidget(0, 9)
        self.boxTable.setHorizontalHeaderLabels(["#", "来源", "类别/置信度", "分区", "尺寸µm", "结论", "确认", "A", "B"])
        self.boxTable.verticalHeader().setVisible(False)
        self.boxTable.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.boxTable.setSelectionMode(QAbstractItemView.SingleSelection)
        self.boxTable.setEditTriggers(QAbstractItemView.NoEditTriggers)
        bh = self.boxTable.horizontalHeader()
        for c in range(9):
            bh.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        bh.setSectionResizeMode(5, QHeaderView.Stretch)
        self.boxTable.setColumnHidden(7, True); self.boxTable.setColumnHidden(8, True)
        self.boxTable.itemSelectionChanged.connect(lambda: self.select_box(self.boxTable.currentRow(), from_table=True))
        self.boxTable.setMinimumHeight(190)
        rv.addWidget(self.boxTable, 3)
        self.boxInfo = self._label("", "info"); self.boxInfo.setWordWrap(True); rv.addWidget(self.boxInfo)
        rv.addWidget(self._label("三焦面清晰度（框内拉普拉斯能量，已对齐）", "muted"))
        self.focusBars = FocusBars(); rv.addWidget(self.focusBars)
        self.focusText = self._label("", "muted"); self.focusText.setWordWrap(True); rv.addWidget(self.focusText)

        rv.addWidget(self._label("当前框结论（1–9）"))
        g = QGridLayout(); g.setSpacing(3)
        self.labelBtns = {}
        for i, (key, cn) in enumerate(E.BOX_LABELS):
            b = self._btn(f"{i + 1} {cn}", lambda _=False, k=key: self.set_box_label(k), checkable=True)
            self.labelBtns[key] = b; g.addWidget(b, i // 2, i % 2)
        rv.addLayout(g)
        cl = QHBoxLayout(); cl.addWidget(self._label("确认等级"))
        self.certBtns = {}
        for i, (key, cn) in enumerate(E.CERTS):
            b = self._btn(f"{cn}", lambda _=False, k=key: self.set_box_cert(k), checkable=True, tip=f"Ctrl+{i + 1}")
            self.certBtns[key] = b; cl.addWidget(b)
        rv.addLayout(cl)
        bl = QHBoxLayout()
        bl.addWidget(self._label("其余未标框 →"))
        self.batchBox = QComboBox()
        for key, cn in E.BOX_LABELS:
            if key not in E.DEFECT_KEYS:
                self.batchBox.addItem(cn, key)
        bl.addWidget(self.batchBox, 1)
        self.batchBtn = self._btn("一键标注 (B)", self.batch_label,
                                  tip="先把真缺陷挑出来，其余没标的框（不含算法候选）一次性标成所选结论")
        bl.addWidget(self.batchBtn)
        rv.addLayout(bl)
        self.boxNote = QLineEdit(); self.boxNote.setPlaceholderText("框备注 / 仲裁理由")
        self.boxNote.editingFinished.connect(self._box_note_changed)
        rv.addWidget(self.boxNote)
        self.delBtn = self._btn("删除人工补框 (Delete)", self.delete_manual_box); rv.addWidget(self.delBtn)

        line = QFrame(); line.setFrameShape(QFrame.HLine); line.setStyleSheet("color:#334155"); rv.addWidget(line)
        self.specLabel = self._label("", "info"); self.specLabel.setWordWrap(True); rv.addWidget(self.specLabel)
        rv.addWidget(self._label("片级结论"))
        self.verdictGrp = QButtonGroup(self)
        self.verdictBtns = {}
        vg = QGridLayout(); vg.setSpacing(2)
        for i, (key, cn) in enumerate(E.VERDICTS):
            rb = QRadioButton(cn); rb.setFocusPolicy(Qt.NoFocus)
            rb.clicked.connect(self._verdict_clicked)
            self.verdictGrp.addButton(rb); self.verdictBtns[key] = rb; vg.addWidget(rb, i // 2, i % 2)
        rv.addLayout(vg)
        self.imgNote = QPlainTextEdit(); self.imgNote.setPlaceholderText("整片备注 / 片级仲裁理由")
        self.imgNote.setMaximumHeight(60); rv.addWidget(self.imgNote)
        self.saveBtn = self._btn("确认并下一张 (Enter)", self.confirm_and_next, role="primary"); rv.addWidget(self.saveBtn)
        nav = QHBoxLayout()
        nav.addWidget(self._btn("← 上一张", lambda: self.step(-1)))
        nav.addWidget(self._btn("下一张 →", lambda: self.step(1)))
        rv.addLayout(nav)
        self.roleLabel = self._label("", "muted"); self.roleLabel.setWordWrap(True); rv.addWidget(self.roleLabel)
        right.setMinimumWidth(380)
        scroll = QScrollArea(); scroll.setWidget(right); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); scroll.setMinimumWidth(400)
        scroll.setStyleSheet("QScrollArea { background: transparent; }")
        split.addWidget(scroll)
        split.setStretchFactor(0, 0); split.setStretchFactor(1, 1); split.setStretchFactor(2, 0)
        split.setSizes([330, 880, 420])
        root.addWidget(split, 1)

        # 快捷键（页面内有效）
        def sc(key, fn):
            s = QShortcut(QKeySequence(key), self); s.setContext(Qt.WidgetWithChildrenShortcut); s.activated.connect(fn)
        for i, (key, _) in enumerate(E.BOX_LABELS):
            sc(str(i + 1), lambda k=key: self._shortcut(lambda: self.set_box_label(k)))
        for i, (key, _) in enumerate(E.CERTS):
            sc(f"Ctrl+{i + 1}", lambda k=key: self._shortcut(lambda: self.set_box_cert(k)))
        sc("Space", lambda: self._shortcut(self.next_box))
        sc("Return", lambda: self._shortcut(self.confirm_and_next))
        sc("Enter", lambda: self._shortcut(self.confirm_and_next))
        sc("Right", lambda: self._shortcut(lambda: self.step(1)))
        sc("N", lambda: self._shortcut(lambda: self.step(1)))
        sc("Left", lambda: self._shortcut(lambda: self.step(-1)))
        sc("P", lambda: self._shortcut(lambda: self.step(-1)))
        sc("F", lambda: self._shortcut(self.view.fit))
        sc("0", lambda: self._shortcut(self.view.actual))
        sc("C", lambda: self._shortcut(lambda: self.viewBox.setCurrentIndex(0 if self.viewBox.currentIndex() else 1)))
        sc("V", lambda: self._shortcut(lambda: self.viewBox.setCurrentIndex((self.viewBox.currentIndex() + 1) % len(VIEW_MODES))))
        sc("Z", lambda: self._shortcut(self.showZones.toggle))
        sc("Q", lambda: self._shortcut(lambda: self.set_plane("焦前")))
        sc("W", lambda: self._shortcut(lambda: self.set_plane("焦面")))
        sc("E", lambda: self._shortcut(lambda: self.set_plane("焦后")))
        sc("A", lambda: self._shortcut(lambda: self.set_tool("draw", toggle=True)))
        sc("M", lambda: self._shortcut(lambda: self.set_tool("measure", toggle=True)))
        sc("Escape", lambda: self.set_tool(None))
        sc("Delete", lambda: self._shortcut(self.delete_manual_box))
        sc("B", lambda: self._shortcut(self.batch_label))

    def _shortcut(self, fn):
        """输入框有焦点时不抢键。"""
        w = QApplication.focusWidget()
        if isinstance(w, (QLineEdit, QPlainTextEdit)) or (isinstance(w, QComboBox) and w.isEditable()):
            return
        fn()

    # ------------------------------------------------------------ 设置与路径
    def _ftk_dir(self) -> Path:
        ps = Path(__file__).resolve().parents
        return ps[4] if len(ps) > 4 else Path(__file__).resolve().parents[1]

    def _default_dirs(self):
        base = Path(__file__).resolve().parents[1]
        if (base / "prescreen_v31_c010").is_dir():  # 便携包：预筛结果与程序放在一起
            return (base / "prescreen_v31_c010", base / "reviews", base.parent / "光学表面瑕疵检测数据集_ok",
                    base / "algo_cache")
        ud = home_userdata()
        if ud is not None:                          # 学习版：记录放用户数据目录（升级、重装都不会丢）
            w = ud / "OK片复核"
            seed_home_cache(w)
            return (w / "prescreen_v31_c010", w / "reviews", base.parent / "data", w / "algo_cache")
        ftk = self._ftk_dir()
        return (ftk / "OK片复核" / "prescreen_v31_c010", ftk / "OK片复核" / "reviews",
                ftk / "光学表面瑕疵检测数据集_ok", ftk / "OK片复核" / "algo_cache")

    def _restore(self):
        pre, rev, okroot, algo = self._default_dirs()
        self.pre_dir = Path(self.settings.value("pre_dir", str(pre)))
        self.review_dir = Path(self.settings.value("review_dir", str(rev)))
        self.algo_dir = Path(self.settings.value("algo_dir", str(algo)))
        self.algo_cache = G.AlgoCache(self.algo_dir)
        self.model_path = self.settings.value("model", "") or self.default_model or ""
        self.default_okroot = okroot
        rv = self.settings.value("reviewer", "学生A")
        self.reviewerBox.setCurrentText(rv)
        self._reviewer_changed(rv)
        self._update_path_info()
        last_task = self.settings.value("last_task", "")
        if last_task and Path(last_task).exists():
            try:
                self._load_task(Path(last_task), quiet=True)
            except Exception:
                pass

    def open_review_dir(self):
        """复核完把这里的 review_<复核人>.json 交给老师。"""
        from PyQt5.QtCore import QUrl
        from PyQt5.QtGui import QDesktopServices
        self.review_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.review_dir)))

    def _update_path_info(self):
        self.pathInfo.setText(f"预筛：{self.pre_dir}　｜　复核记录：{self.review_dir}　｜　算法缓存：{self.algo_dir}"
                              f"　｜　模型：{self.model_path or '自动查找 v31'}")

    def choose_dirs(self):
        for key, title in (("pre_dir", "预筛结果目录"), ("review_dir", "复核记录目录"), ("algo_dir", "算法缓存目录")):
            d = QFileDialog.getExistingDirectory(self, title + "（取消 = 不改）", str(getattr(self, key)))
            if d:
                setattr(self, key, Path(d)); self.settings.setValue(key, d)
        self.algo_cache = G.AlgoCache(self.algo_dir)
        self._pre_cache = {}
        self._reviewer_changed(self.reviewerBox.currentText()); self._update_path_info()

    def choose_model(self):
        f, _ = QFileDialog.getOpenFileName(self, "选择 v31 权重", str(self.model_path or ""), "PyTorch 权重 (*.pt)")
        if f:
            self.model_path = f; self.settings.setValue("model", f); self._update_path_info()

    def _reviewer_changed(self, name):
        name = (name or "").strip()
        if not name or self.mode == "arbitrate":
            return
        self.settings.setValue("reviewer", name)
        self.store = E.ReviewStore(self.review_dir, name)
        if self.items:
            self.refresh_table()
            if self.cur >= 0:
                self.show_item(self.cur)

    # ------------------------------------------------------------ 模式
    def _mode_changed(self, idx):
        self.mode = "arbitrate" if idx == 1 else "annotate"
        arb = self.mode == "arbitrate"
        self.arbBtn.setVisible(arb); self.reviewerBox.setEnabled(not arb)
        self.boxTable.setColumnHidden(7, not arb); self.boxTable.setColumnHidden(8, not arb)
        if arb:
            self.store = E.ReviewStore(self.review_dir, ARBITER)
            if self.arb is None:
                self.choose_arb_files()
            self.filterBox.setCurrentIndex(FILTERS.index("分歧（仲裁队列）"))
        else:
            self.arb = None
            self.filterBox.setCurrentIndex(0)
            self._reviewer_changed(self.reviewerBox.currentText())
        self.refresh_table()
        if self.cur >= 0:
            self.show_item(self.cur)

    def choose_arb_files(self):
        fs, _ = QFileDialog.getOpenFileNames(self, "选择两份复核记录（review_*.json）", str(self.review_dir),
                                             "复核记录 (review_*.json)")
        fs = [f for f in fs if not Path(f).stem.endswith(ARBITER)]
        if len(fs) != 2:
            if fs:
                QMessageBox.warning(self, "仲裁", "请正好选择两份复核记录。")
            return
        recs = [json.loads(Path(f).read_text(encoding="utf-8")) for f in fs]
        self.arb = {"A": recs[0].get("reviewer", Path(fs[0]).stem[7:]), "B": recs[1].get("reviewer", Path(fs[1]).stem[7:]),
                    "a": recs[0].get("items", {}), "b": recs[1].get("items", {})}
        self.boxTable.setHorizontalHeaderItem(7, QTableWidgetItem(self.arb["A"]))
        self.boxTable.setHorizontalHeaderItem(8, QTableWidgetItem(self.arb["B"]))
        self.refresh_table()

    # ------------------------------------------------------------ 打开数据
    def open_task(self):
        start = str(Path(__file__).resolve().parents[1] / "configs" / "ok_review")
        f, _ = QFileDialog.getOpenFileName(self, "打开任务文件", start, "任务文件 (*.json)")
        if f:
            self._load_task(Path(f))

    def _guess_root(self, task) -> Path:
        ds = task.get("dataset", "")
        saved = self.settings.value(f"root/{ds}", "")
        if saved:
            return Path(saved)
        if task.get("mode") == "gold":
            base = Path(__file__).resolve().parents[1]
            for c in (base.parent / ds, self._ftk_dir() / "源数据" / "整盘三焦面原图" / ds):
                if c.exists():
                    return c
            return self._ftk_dir() / "源数据" / "整盘三焦面原图" / ds
        return Path(self.settings.value("ok_root", str(self.default_okroot)))

    def _load_task(self, f: Path, quiet=False):
        task = json.loads(f.read_text(encoding="utf-8"))
        root = self._guess_root(task)
        first = task["items"][0]["rel"]
        if not (root / first).exists():
            if quiet:
                return
            d = QFileDialog.getExistingDirectory(self, f"选择图像目录（{task.get('dataset', '')}）", str(root))
            if not d:
                return
            root = Path(d)
            if not (root / first).exists():
                QMessageBox.warning(self, "路径不对", f"在 {root} 下找不到 {first}")
                return
        self.settings.setValue(f"root/{task.get('dataset', '')}", str(root)); self.settings.setValue("last_task", str(f))
        if task.get("mode") != "gold":
            self.settings.setValue("ok_root", str(root))
        if task.get("reviewer") and self.mode == "annotate":
            self.reviewerBox.setCurrentText(task["reviewer"])
        self.task = task
        self.key_prefix = task.get("key_prefix", "")
        self.root = root
        self.items = [{"rel": it["rel"], "role": it.get("role", ""), "overlap": it.get("overlap", False),
                       "owner": it.get("owner", ""), "gt": it.get("gt"), "gt_verdict": it.get("gt_verdict")}
                      for it in task["items"]]
        if self.task.get("mode") == "gold":
            self.showCand.setChecked(True)
        self.rootLabel.setText(f"任务：{f.name}　图像目录：{root}　共 {len(self.items)} 张")
        self.table.setColumnHidden(1, task.get("mode") == "gold")
        self._after_load()

    def open_folder(self):
        d = QFileDialog.getExistingDirectory(self, "选择图像文件夹", self.settings.value("last_folder", str(self.default_okroot)))
        if not d:
            return
        self.load_folder(d)

    def load_folder(self, d):
        """打开一个图像文件夹（含子目录）。工具箱「判图（示例整盘）」直接调用。"""
        self.settings.setValue("last_folder", str(d))
        self.root = Path(d); self.task = {}; self.key_prefix = ""
        self.table.setColumnHidden(1, False)
        imgs = E.list_images(self.root, "焦面" if self.planeOnly.isChecked() else None)
        if not imgs and self.planeOnly.isChecked():
            imgs = E.list_images(self.root, None)
        self.items = [{"rel": E.rel_of(self.root, p), "role": "", "overlap": False, "owner": ""} for p in imgs]
        self.rootLabel.setText(f"文件夹：{self.root}　共 {len(self.items)} 张")
        self._after_load()
        self._offer_prescreen()

    def _offer_prescreen(self):
        """打开的图一张预筛结果都没有时，提示先跑模型预筛（否则看图时没有模型框）。"""
        if not self.items or getattr(self, "_no_prompt", False):
            return
        if any(E.cache_path(self.pre_dir, self._key(it["rel"])).exists() for it in self.items[:50]):
            return
        n = len(self.items)
        r = QMessageBox.question(
            self, "还没有模型预筛结果",
            f"这个文件夹的 {n} 张图还没有跑过模型预筛，看图时不会显示模型框。\n\n"
            f"现在预筛吗？有 NVIDIA 显卡每张约 1 秒，只用 CPU 每张约 5–10 秒；可随时点“停止”，已完成的会保存。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if r == QMessageBox.Yes:
            self.run_prescreen()

    def _after_load(self):
        self._pre_cache = {}
        self.cur = -1
        self.refresh_table()
        if self.view_rows:
            self.table.selectRow(0)

    def _key(self, rel) -> str:
        """记录、预筛、算法缓存共用的键。任务指定 key_prefix 时用它（整盘：9.21/9.29 不会撞名）；
        否则相对 OK 根目录；都不是时用「文件夹名/相对路径」。"""
        if self.key_prefix:
            return f"{self.key_prefix}/{rel}"
        if self.root is None:
            return rel
        try:
            okroot = Path(self.settings.value("ok_root", str(self.default_okroot))).resolve()
            return (self.root / rel).resolve().relative_to(okroot).as_posix()
        except Exception:
            return f"{self.root.name}/{rel}"

    def _pre(self, rel) -> Optional[dict]:
        k = self._key(rel)
        if k not in self._pre_cache:
            self._pre_cache[k] = E.load_prescreen(self.pre_dir, k)
        return self._pre_cache[k]

    def _rec(self, it) -> dict:
        return self.store.get(self._key(it["rel"])) if self.store else {}

    # ------------------------------------------------------------ 仲裁辅助
    def _arb_recs(self, it):
        if not self.arb:
            return {}, {}
        k = self._key(it["rel"])
        return self.arb["a"].get(k, {}), self.arb["b"].get(k, {})

    def _arb_merge(self, ra, rb) -> List[dict]:
        boxes = []
        for b in ra.get("boxes", []):
            nb = dict(b); nb["a_label"], nb["a_cert"], nb["a_note"] = b.get("label"), b.get("cert"), b.get("note", "")
            nb["b_label"] = nb["b_cert"] = None; nb["b_note"] = ""; nb["label"] = nb["cert"] = None; nb["note"] = ""
            boxes.append(nb)
        for b in rb.get("boxes", []):
            hit = next((x for x in boxes if x.get("id") == b.get("id") and x.get("b_label") is None and "b_seen" not in x), None)
            if hit is None:
                hit = next((x for x in boxes if "b_seen" not in x and _iou(x["xyxy"], b["xyxy"]) > 0.3), None)
            if hit is None:
                hit = dict(b); hit["a_label"] = hit["a_cert"] = None; hit["a_note"] = ""
                hit["label"] = hit["cert"] = None; hit["note"] = ""
                boxes.append(hit)
            hit["b_label"], hit["b_cert"], hit["b_note"], hit["b_seen"] = b.get("label"), b.get("cert"), b.get("note", ""), True
        for x in boxes:
            x.pop("b_seen", None)
            if x["a_label"] == x["b_label"]:
                x["label"] = x["a_label"]
                if x["a_cert"] == x["b_cert"]:
                    x["cert"] = x["a_cert"]
        return boxes

    def _disputed(self, it) -> bool:
        ra, rb = self._arb_recs(it)
        if not ra and not rb:
            return False
        if ra.get("verdict") != rb.get("verdict"):
            return True
        return any(b["a_label"] != b["b_label"] for b in self._arb_merge(ra, rb))

    # ------------------------------------------------------------ 清单表格
    def _in_queue(self, it) -> bool:
        if self.task.get("mode") == "gold":
            return True
        pre = self._pre(it["rel"])
        if pre is None:
            return True
        return bool(pre["boxes"]) or E.in_spot_check(it["rel"]) or it.get("overlap")

    def refresh_table(self):
        if not self.items or self.store is None:
            self.table.setRowCount(0); return
        mode = self.filterBox.currentIndex()
        rows = []
        for i, it in enumerate(self.items):
            rec = self._rec(it); v = rec.get("verdict")
            if mode == 7:
                ok = self.mode == "arbitrate" and self._disputed(it)
            else:
                ok = {0: self._in_queue(it), 1: True, 2: not v, 3: bool(v), 4: v == "defect",
                      5: v == "recheck", 6: it.get("overlap")}[mode]
            if ok:
                rows.append(i)
        if self.sortBox.currentIndex() == 0:
            rows.sort(key=lambda i: -((self._pre(self.items[i]["rel"]) or {}).get("max_conf", -1)))
        self.view_rows = rows
        self.table.blockSignals(True)
        self.table.setRowCount(len(rows))
        for r, i in enumerate(rows):
            it = self.items[i]; pre = self._pre(it["rel"]); rec = self._rec(it)
            nb = "—" if pre is None else str(len(pre["boxes"]))
            mc = "" if pre is None or not pre["boxes"] else f"{pre['max_conf']:.2f}"
            extra = []
            if it.get("overlap"):
                extra.append("重叠")
            if it.get("gt_verdict"):
                extra.append(f"原{it['gt_verdict']}")
            vals = [_short_name(it["rel"]), _short_role(it.get("role", "")), nb, mc,
                    STATUS_TEXT.get(rec.get("verdict"), ""), " ".join(extra)]
            for c, v in enumerate(vals):
                cell = QTableWidgetItem(v)
                cell.setToolTip(it["rel"] + "\n" + it.get("role", ""))
                if c == 4 and rec.get("verdict"):
                    cell.setForeground(QBrush(QColor({"clean": "#22c55e", "defect": "#ef4444",
                                                      "recheck": "#facc15"}.get(rec["verdict"], "#94a3b8"))))
                self.table.setItem(r, c, cell)
        self.table.blockSignals(False)
        if self.cur in rows:
            self.table.selectRow(rows.index(self.cur))
        self._update_stats()

    def _update_stats(self):
        if not self.items or self.store is None:
            return
        done = sum(1 for it in self.items if self._rec(it).get("verdict"))
        q = [it for it in self.items if self._in_queue(it)]
        qdone = sum(1 for it in q if self._rec(it).get("verdict"))
        npre = sum(1 for it in self.items if self._pre(it["rel"]) is not None)
        s = f"共 {len(self.items)} 张，已预筛 {npre}；待审 {qdone}/{len(q)}；已下结论 {done}"
        if self.mode == "arbitrate" and self.arb:
            nd = sum(1 for it in self.items if self._disputed(it))
            s += f"；{self.arb['A']} vs {self.arb['B']} 分歧 {nd} 张"
        self.statLabel.setText(s)

    def _table_selected(self):
        r = self.table.currentRow()
        if 0 <= r < len(self.view_rows):
            self.show_item(self.view_rows[r])

    def step(self, d):
        if not self.view_rows:
            return
        r = self.view_rows.index(self.cur) if self.cur in self.view_rows else -1
        r = min(max(r + d, 0), len(self.view_rows) - 1)
        self.table.selectRow(r)

    # ------------------------------------------------------------ 单张图
    def _planes_paths(self, it) -> Dict[str, Path]:
        return E.sibling_planes(self.root / it["rel"])

    def _load_algo(self, it):
        """拟圆/分区/平边/候选/焦面平移：有缓存直接读，没有就当场算（约 1.5 s）。"""
        key = self._key(it["rel"])
        d = self.algo_cache.load(key)
        want_cands = self.task.get("mode") == "gold" or self.showCand.isChecked()
        if "geo" not in d or "shifts" not in d or (want_cands and "cands" not in d):
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                d = self.algo_cache.compute(key, self._planes_paths(it), lambda p: E.imread_any(p, gray=True),
                                            want_cands=want_cands)
            except Exception as e:  # noqa: BLE001
                d = {"geo": {"ok": False, "error": str(e)}, "cands": [], "shifts": {}}
            finally:
                QApplication.restoreOverrideCursor()
        return d

    def show_item(self, idx):
        self.cur = idx
        it = self.items[idx]
        key = self._key(it["rel"])
        rec = self._rec(it)
        pre = self._pre(it["rel"])
        self._algo = self._load_algo(it)
        self._planes = {}
        self._view_cache = {}
        self._measure = None
        ra = rb = {}
        if rec.get("boxes") is not None:
            boxes = [dict(b) for b in rec["boxes"]]
        elif self.mode == "arbitrate":
            ra, rb = self._arb_recs(it)
            boxes = self._arb_merge(ra, rb)
        else:
            boxes = []
        if self.mode == "arbitrate" and rec.get("boxes") is not None:
            ra, rb = self._arb_recs(it)
        # 依次并入：真值 → 模型 → 算法候选（已有的同 id 框不会重复）
        boxes = merge_boxes(boxes, [{"id": f"g{i}", "src": "gt", "xyxy": g["xyxy"], "gt_cls": g.get("cls"), "cls": g.get("cls"),
                                     "conf": None, "cls_name": E.CLS_NAMES.get(g.get("cls"), ""), "label": None, "note": ""}
                                    for i, g in enumerate(it.get("gt") or [])])
        if pre:
            boxes = merge_boxes(boxes, [{"id": f"m{i}", "src": "model", "xyxy": b["xyxy"], "conf": b["conf"], "cls": b["cls"],
                                         "cls_name": b.get("cls_name", ""), "label": None, "note": ""}
                                        for i, b in enumerate(pre["boxes"])])
        boxes = merge_boxes(boxes, [{"id": f"c{i}", "src": "cand", "xyxy": c["xyxy"], "kind": c["kind"], "score": c["score"],
                                     "conf": None, "cls": None, "cls_name": "", "label": None, "note": ""}
                                    for i, c in enumerate(self._algo.get("cands", []))])
        geo = self._algo.get("geo")
        for b in boxes:
            cls = G.LABEL_CLS.get(b.get("label"), b.get("cls"))
            b["zone"], _ = G.zone_of(cls, b["xyxy"], geo)
            w, h = G.size_um(b["xyxy"]); b["w_um"], b["h_um"] = round(w, 1), round(h, 1)
        self.boxes = boxes
        self.verdictGrp.setExclusive(False)
        for b in self.verdictBtns.values():
            b.setChecked(False)
        self.verdictGrp.setExclusive(True)
        v0 = rec.get("verdict")
        if v0 is None and self.mode == "arbitrate" and ra.get("verdict") and ra.get("verdict") == rb.get("verdict"):
            v0 = ra["verdict"]
        if v0 in self.verdictBtns:
            self.verdictBtns[v0].setChecked(True)
        self._verdict_user = bool(rec.get("verdict_by_user"))
        self.imgNote.setPlainText(rec.get("note", ""))
        extra = []
        if it.get("role"):
            extra.append(f"用途：{it['role']}")
        if it.get("overlap"):
            extra.append("重叠样本：两人都要审，用于一致性统计")
        if it.get("gt_verdict"):
            extra.append(f"原外测真值：{it['gt_verdict']}（有框即 NG 口径）")
        if pre is None and self.task.get("mode") != "gold":
            extra.append("尚未预筛")
        elif pre is not None and not pre["boxes"] and self.task.get("mode") != "gold":
            extra.append("预筛无框（抽检样本）：请整图看一遍，有漏检就补画框")
        if self.mode == "arbitrate" and self.arb:
            extra.append(f"{self.arb['A']}：{E.VERDICT_CN.get(ra.get('verdict'), '未审')}  {ra.get('note', '')}")
            extra.append(f"{self.arb['B']}：{E.VERDICT_CN.get(rb.get('verdict'), '未审')}  {rb.get('note', '')}")
        if geo and not geo.get("ok"):
            extra.append(f"⚠ {geo.get('error', '拟圆失败')}")
        self.roleLabel.setText("\n".join(extra))
        self.plane = "焦面"
        pp = self._planes_paths(it)
        for pl, b in self.planeBtns.items():
            b.setChecked(pl == "焦面"); b.setEnabled(pl in pp)
        self.otherSideBtn.setEnabled(self._other_side_rel(it["rel"]) is not None)
        self.load_image()
        self.fill_box_table()
        first = next((i for i, b in enumerate(self.boxes) if _required(b) and not b.get("label")), None)
        if first is None:
            first = next((i for i, b in enumerate(self.boxes) if _required(b)), -1)
        self.select_box(first if first is not None else -1)
        if first == -1:
            self.view.fit()
        self._update_spec()

    def _other_side_rel(self, rel):
        m = re.search(r"surface(\d)", rel)
        if not m:
            return None
        o = rel.replace(f"surface{m.group(1)}", f"surface{2 if m.group(1) == '1' else 1}")
        return o if (self.root / o).exists() else None

    def toggle_side(self):
        """在列表里跳到同一片的另一面（不在任务里时只读查看）。"""
        if self.cur < 0:
            return
        o = self._other_side_rel(self.items[self.cur]["rel"])
        if o is None:
            return
        j = next((i for i, it in enumerate(self.items) if it["rel"] == o), None)
        if j is not None:
            if j in self.view_rows:
                self.table.selectRow(self.view_rows.index(j))
            else:
                self.show_item(j)
            return
        # 不在任务里：临时加入（只看，不强制标注）
        self.items.append({"rel": o, "role": "另一面（任务外，仅查看）", "overlap": False, "owner": ""})
        self.show_item(len(self.items) - 1)

    def _plane_img(self, pl) -> Optional[np.ndarray]:
        if pl not in self._planes:
            p = self._planes_paths(self.items[self.cur]).get(pl)
            self._planes[pl] = E.imread_any(p, gray=True) if p else None
        return self._planes[pl]

    def _display(self, g: np.ndarray, mode: str) -> np.ndarray:
        if mode == "contrast":
            lo, hi = np.percentile(g, (1, 99.8))
            return np.clip((g.astype(np.float32) - lo) * (255.0 / max(hi - lo, 1)), 0, 255).astype(np.uint8)
        if mode == "bgsub":
            return G.view_bgsub(g)
        if mode == "ridge":
            return G.view_ridge(g)
        return g

    def load_image(self, keep_view=False):
        if self.cur < 0:
            return
        try:
            g = self._plane_img(self.plane)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "读图失败", str(e)); return
        if g is None:
            return
        mode = self.viewBox.currentData()
        ck = (self.plane, mode)
        if ck not in self._view_cache:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                self._view_cache[ck] = self._display(g, mode)
            finally:
                QApplication.restoreOverrideCursor()
        off = (0.0, 0.0)
        sh = (self._algo.get("shifts") or {}).get(self.plane) if self.plane != "焦面" else None
        if sh:
            off = (sh[0], sh[1])
        self.view.set_gray(self._view_cache[ck], keep_view=keep_view, offset=off)
        t = f"{self.items[self.cur]['rel']}　[{self.plane} · {self.viewBox.currentText()}]"
        if sh:
            t += f"　已按外圆对齐 Δ({sh[0]:+.0f},{sh[1]:+.0f})px"
        elif self.plane != "焦面":
            t += "　（外圆对齐失败，未对齐）"
        self.imgTitle.setText(t)
        self.redraw()

    def set_plane(self, pl):
        if self.cur < 0 or not self.planeBtns[pl].isEnabled():
            return
        self.plane = pl
        for p, b in self.planeBtns.items():
            b.setChecked(p == pl)
        self.load_image(keep_view=True)

    def _cand_toggled(self, on):
        if on and self.cur >= 0 and "cands" not in self._algo:
            self.show_item(self.cur)   # 第一次打开候选：当场计算并并入
        else:
            self.redraw()

    def _visible_srcs(self):
        s = set()
        for k, w in (("gt", self.showGt), ("model", self.showModel), ("cand", self.showCand), ("manual", self.showManual)):
            if w.isChecked():
                s.add(k)
        return s

    def redraw(self):
        self.view.draw_overlays(self.boxes, self.sel_box, {
            "visible": self._visible_srcs(), "blind": self.blindBox.isChecked(), "geo": self._algo.get("geo"),
            "zones": self.showZones.isChecked(), "roi": self.showRoi.isChecked(), "measure": self._measure})

    def _src_text(self, b):
        return "+".join(E.SRC_CN.get(s, s) for s in _srcs(b)) + (f"·{b['kind']}" if _srcs(b) == ["cand"] and b.get("kind") else "")

    def fill_box_table(self):
        blind = self.blindBox.isChecked()
        self.boxTable.blockSignals(True)
        self.boxTable.setRowCount(len(self.boxes))
        for r, b in enumerate(self.boxes):
            s = _srcs(b)
            info = ""
            if not blind:
                if "gt" in s and b.get("gt_cls") is not None:
                    info = f"真值:{E.CLS_NAMES.get(b['gt_cls'], '')}"
                if "model" in s and b.get("conf") is not None:
                    info += (" " if info else "") + f"{b.get('cls_name', '')} {b['conf']:.2f}"
            vals = [str(r + 1), self._src_text(b), info, b.get("zone", ""),
                    f"{b.get('w_um', 0):.0f}×{b.get('h_um', 0):.0f}", E.BOX_LABEL_CN.get(b.get("label"), ""),
                    E.CERT_CN.get(b.get("cert"), ""), E.BOX_LABEL_CN.get(b.get("a_label"), "—" if self.mode == "arbitrate" else ""),
                    E.BOX_LABEL_CN.get(b.get("b_label"), "—" if self.mode == "arbitrate" else "")]
            for c, v in enumerate(vals):
                cell = QTableWidgetItem(v)
                if c == 5 and b.get("label"):
                    cell.setForeground(QBrush(LABEL_COLOR.get(b["label"], QColor("#e2e8f0"))))
                if not _required(b) and not b.get("label"):
                    cell.setForeground(QBrush(QColor("#64748b")))
                if self.mode == "arbitrate" and c in (7, 8) and b.get("a_label") != b.get("b_label"):
                    cell.setBackground(QBrush(QColor("#7c2d12")))
                self.boxTable.setItem(r, c, cell)
        self.boxTable.blockSignals(False)

    def select_box(self, i, from_table=False):
        self.sel_box = i if 0 <= i < len(self.boxes) else -1
        b = self.boxes[self.sel_box] if self.sel_box >= 0 else None
        for k, btn in self.labelBtns.items():
            btn.setChecked(bool(b) and b.get("label") == k); btn.setEnabled(b is not None)
        for k, btn in self.certBtns.items():
            btn.setChecked(bool(b) and b.get("cert") == k); btn.setEnabled(b is not None)
        self.boxNote.setEnabled(b is not None)
        self.boxNote.setText(b.get("note", "") if b else "")
        self.delBtn.setEnabled(bool(b) and _srcs(b) == ["manual"])
        if not from_table and self.sel_box >= 0:
            self.boxTable.blockSignals(True); self.boxTable.selectRow(self.sel_box); self.boxTable.blockSignals(False)
        if b is not None:
            self.view.zoom_to(b["xyxy"])
        self._update_box_info()
        self.redraw()
        self.view.setFocus()

    def _update_box_info(self):
        b = self.boxes[self.sel_box] if self.sel_box >= 0 else None
        if b is None:
            self.boxInfo.setText("未选中框"); self.focusBars.set_profile({}); self.focusText.setText(""); return
        geo = self._algo.get("geo")
        lines = [f"#{self.sel_box + 1}  来源：{self._src_text(b)}　分区：{b.get('zone', '?')}　"
                 f"外接框 {b.get('w_um', 0):.1f} × {b.get('h_um', 0):.1f} µm"]
        cd = G.corner_dist_deg(b["xyxy"], geo)
        if cd is not None and cd <= 5 and b.get("zone") == "D":
            lines.append(f"⚠ 距拐角 {cd:.1f}°（拐角 ±5° 内的缺口是否算崩边，口径待专家确认）")
        if b.get("meas"):
            lines.append(f"测量：{b['meas']['um']:.1f} µm")
        if _srcs(b) == ["cand"]:
            lines.append(f"算法候选（{b.get('kind', '')}，强度 {b.get('score', '')}）：只作提示，可不下结论")
        if self.mode == "arbitrate":
            for who, lk, ck, nk in (("A", "a_label", "a_cert", "a_note"), ("B", "b_label", "b_cert", "b_note")):
                if self.arb:
                    lines.append(f"{self.arb[who]}：{E.BOX_LABEL_CN.get(b.get(lk), '未标')} "
                                 f"{E.CERT_CN.get(b.get(ck), '')} {b.get(nk, '')}")
        self.boxInfo.setText("\n".join(lines))
        planes = {}
        for pl in ("焦面", "焦前", "焦后"):
            try:
                planes[pl] = self._plane_img(pl)
            except Exception:
                planes[pl] = None
        prof = G.focus_profile(planes, b["xyxy"], (self._algo.get("shifts") or {}))
        self.focusBars.set_profile(prof)
        txt = G.focus_verdict(prof)
        if prof:
            txt += "　峰值亮度 " + " / ".join(f"{k}{v['peak']:.0f}" for k, v in prof.items())
        self.focusText.setText(txt)

    def _update_spec(self):
        geo = self._algo.get("geo")
        defects = [{"cls": G.LABEL_CLS[b["label"]], "xyxy": b["xyxy"]} for b in self.boxes if b.get("label") in G.LABEL_CLS]
        r = G.spec_check(defects, geo)
        if r["ng"] is None:
            s = "规格判定：— " + "；".join(r["reasons"])
        elif r["ng"]:
            s = "规格判定（按已标真缺陷框）：<b style='color:#f87171'>NG</b>　" + "；".join(r["reasons"][:3])
        else:
            s = f"规格判定（按已标真缺陷框）：<b style='color:#4ade80'>OK</b>　（真缺陷框 {len(defects)} 个，均未超规格）"
        it = self.items[self.cur] if self.cur >= 0 else {}
        if it.get("gt_verdict"):
            s += f"<br>原外测真值：{it['gt_verdict']}（有框即 NG 口径）"
        self.specLabel.setText(s)
        self._spec = r

    # ------------------------------------------------------------ 标注
    def next_box(self):
        if not self.boxes:
            return
        vis = self._visible_srcs()
        n = len(self.boxes)
        for k in range(1, n + 1):
            j = (self.sel_box + k) % n
            if set(_srcs(self.boxes[j])) & vis:
                self.select_box(j); return

    def set_box_label(self, key):
        if self.sel_box < 0:
            return
        b = self.boxes[self.sel_box]
        b["label"] = key
        b["zone"], _ = G.zone_of(G.LABEL_CLS.get(key, b.get("cls")), b["xyxy"], self._algo.get("geo"))
        if not b.get("cert"):
            b["cert"] = "doubt" if key == "unsure" else "image"
        self._autosave()
        self.fill_box_table()
        nxt = next((j for j in range(self.sel_box + 1, len(self.boxes))
                    if _required(self.boxes[j]) and not self.boxes[j].get("label")), None)
        self.select_box(nxt if nxt is not None else self.sel_box)
        self._apply_suggestion(); self._update_spec()

    def set_box_cert(self, key):
        if self.sel_box < 0:
            return
        self.boxes[self.sel_box]["cert"] = key
        self._autosave(); self.fill_box_table(); self.select_box(self.sel_box)

    def _suggest(self):
        return E.suggest_verdict([b for b in self.boxes if _required(b) or b.get("label")])

    def _apply_suggestion(self):
        if getattr(self, "_verdict_user", False):
            return
        sug = self._suggest()
        self.verdictGrp.setExclusive(False)
        for k, b in self.verdictBtns.items():
            b.setChecked(k == sug)
        self.verdictGrp.setExclusive(True)

    def _verdict_clicked(self):
        self._verdict_user = True
        self._autosave()

    def batch_label(self):
        key = self.batchBox.currentData()
        n = 0
        for b in self.boxes:
            if _required(b) and not b.get("label"):
                b["label"] = key; b["cert"] = b.get("cert") or "image"; n += 1
        if n:
            self._autosave(); self.fill_box_table(); self.select_box(self.sel_box); self._apply_suggestion(); self._update_spec()

    def _box_note_changed(self):
        if self.sel_box >= 0:
            self.boxes[self.sel_box]["note"] = self.boxNote.text().strip()
            self._autosave(); self._update_box_info()

    def set_tool(self, tool, toggle=False):
        if toggle and self.view.tool == tool:
            tool = None
        self.view.set_tool(tool)
        self.drawBtn.setChecked(tool == "draw"); self.measBtn.setChecked(tool == "measure")

    def _on_measured(self, line):
        self._measure = line
        L = float(np.hypot(line[2] - line[0], line[3] - line[1])) * G.PX_UM
        if self.sel_box >= 0:
            self.boxes[self.sel_box]["meas"] = {"um": round(L, 1), "line": line}
            self._autosave(); self._update_box_info()
        self.redraw()

    def add_manual_box(self, xyxy):
        n = 1 + max([int(i[1:]) for b in self.boxes for i in (b.get("ids") or [b.get("id")]) if str(i).startswith("u")
                     and str(i)[1:].isdigit()] + [-1])
        b = {"id": f"u{n}", "ids": [f"u{n}"], "src": "manual", "srcs": ["manual"], "xyxy": xyxy, "conf": None, "cls": None,
             "cls_name": "", "label": None, "note": ""}
        b["zone"], _ = G.zone_of(None, xyxy, self._algo.get("geo"))
        w, h = G.size_um(xyxy); b["w_um"], b["h_um"] = round(w, 1), round(h, 1)
        self.boxes.append(b)
        self.set_tool(None)
        self.fill_box_table(); self.select_box(len(self.boxes) - 1); self._apply_suggestion(); self._autosave()

    def delete_manual_box(self):
        if self.sel_box >= 0 and _srcs(self.boxes[self.sel_box]) == ["manual"]:
            del self.boxes[self.sel_box]
            self.fill_box_table(); self.select_box(min(self.sel_box, len(self.boxes) - 1)); self._autosave(); self._update_spec()

    def _current_verdict(self):
        for k, b in self.verdictBtns.items():
            if b.isChecked():
                return k
        return None

    def _autosave(self, verdict=None):
        if self.cur < 0 or self.store is None:
            return
        it = self.items[self.cur]
        rel = it["rel"]
        # 未下结论的纯候选框不存（下次打开会从缓存重新并入），记录文件保持精简
        boxes = [b for b in self.boxes if _required(b) or b.get("label") or b.get("note") or b.get("meas")]
        rec = {"verdict": verdict or self._current_verdict(), "note": self.imgNote.toPlainText().strip(),
               "boxes": boxes, "role": it.get("role", ""), "overlap": bool(it.get("overlap")),
               "prescreen_conf": (self._pre(rel) or {}).get("conf_thr"),
               "verdict_by_user": bool(getattr(self, "_verdict_user", False)),
               "spec": getattr(self, "_spec", None), "gt_verdict": it.get("gt_verdict"),
               "mode": self.mode}
        self.store.put(self._key(rel), rec)

    def confirm_and_next(self):
        if self.cur < 0:
            return
        unl = [i for i, b in enumerate(self.boxes) if _required(b) and not b.get("label")]
        if unl:
            QMessageBox.information(self, "还有框没下结论", f"本图还有 {len(unl)} 个框没有选结论（快捷键 1–9）。\n"
                                                         "算法候选框（灰色点线）可以不下结论。")
            self.select_box(unl[0]); return
        if self.mode == "arbitrate":
            need = [i for i, b in enumerate(self.boxes) if b.get("a_label") != b.get("b_label") and not b.get("note")]
            if need:
                QMessageBox.information(self, "请写仲裁理由", f"有 {len(need)} 个分歧框还没写理由（框备注栏）。")
                self.select_box(need[0]); return
            ra, rb = self._arb_recs(self.items[self.cur])
            if ra.get("verdict") != rb.get("verdict") and not self.imgNote.toPlainText().strip():
                QMessageBox.information(self, "请写仲裁理由", "两人的片级结论不同，请在整片备注里写明裁定理由。"); return
        v = self._current_verdict() or self._suggest()
        if v is None:
            QMessageBox.information(self, "请选片级结论", "请在右侧选择片级结论。"); return
        self.verdictBtns[v].setChecked(True)
        self._autosave(v)
        cur = self.cur
        self.refresh_table()
        rows = self.view_rows
        if cur in rows:
            r = rows.index(cur) + 1
        else:
            r = next((k for k, i in enumerate(rows) if i > cur), len(rows) - 1)
        if rows:
            self.table.selectRow(min(r, len(rows) - 1))

    def export_csv(self):
        if self.store is None:
            return
        ps = self.store.export_csv(self.review_dir / "exports")
        QMessageBox.information(self, "已导出", "\n".join(str(p) for p in ps))

    # ------------------------------------------------------------ 后台任务
    def _start_thread(self, th, total):
        self.prog.setRange(0, total); self.prog.setValue(0)
        th.progress.connect(self._progress)
        th.finished.connect(self._thread_done)
        self.runBtn.setEnabled(False); self.algoBtn.setEnabled(False); self.stopBtn.setEnabled(True)
        th.start()

    def run_prescreen(self):
        if not self.items:
            QMessageBox.information(self, "没有图像", "请先打开任务文件或文件夹。"); return
        jobs = []
        for it in self.items:
            out = E.cache_path(self.pre_dir, self._key(it["rel"]))
            if not out.exists():
                jobs.append((self.root / it["rel"], out))
        if not jobs:
            QMessageBox.information(self, "预筛", "这些图都已经有预筛结果了。"); return
        self.thread = PrescreenThread(jobs, self.confSpin.value(), self.model_path or None, self)
        self.thread.failed.connect(lambda m: QMessageBox.warning(self, "预筛失败", m))
        self._start_thread(self.thread, len(jobs))

    def run_algo(self):
        if not self.items:
            return
        jobs = []
        for it in self.items:
            k = self._key(it["rel"]); d = self.algo_cache.load(k)
            if not all(x in d for x in ("geo", "cands", "shifts")):
                jobs.append((k, self._planes_paths(it)))
        if not jobs:
            QMessageBox.information(self, "预计算", "这些图都已经算好了。"); return
        self.algo_thread = AlgoThread(self.algo_cache, jobs, self)
        self._start_thread(self.algo_thread, len(jobs))

    def stop_threads(self):
        for th in (self.thread, self.algo_thread):
            if th is not None:
                th.stop()

    def _progress(self, i, n, msg):
        self.prog.setValue(i)
        self.prog.setFormat(f"%v / %m　{msg}")

    def _thread_done(self):
        self.runBtn.setEnabled(True); self.algoBtn.setEnabled(True); self.stopBtn.setEnabled(False)
        self._pre_cache = {}
        self.refresh_table()
        if self.cur >= 0:
            self.show_item(self.cur)


# ====================================================================== 嵌入 SIL 主界面
def _icon_review(size=28, color=ACCENT):
    from PyQt5.QtGui import QIcon
    pm = QPixmap(size, size); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), max(2, size // 14), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    m = size * 0.16; d = size * 0.52
    p.drawEllipse(QRectF(m, m, d, d))
    p.drawLine(QPointF(m + d * 0.86, m + d * 0.86), QPointF(size - m * 0.7, size - m * 0.7))
    p.drawLine(QPointF(m + d * 0.25, m + d * 0.52), QPointF(m + d * 0.45, m + d * 0.70))
    p.drawLine(QPointF(m + d * 0.45, m + d * 0.70), QPointF(m + d * 0.78, m + d * 0.30))
    p.end()
    return QIcon(pm)


def install_ok_review(win) -> None:
    """在 SIL 主窗口顶栏「参数配置」右侧加「OK片复核」，页面放进 stackedWidget_2。"""
    ui = win.ui
    page = OkReviewPage(on_back=lambda: win.go_to_page(0), default_model=getattr(win, "model_path", None))
    idx = ui.stackedWidget_2.addWidget(page)
    win.ok_review_page = page
    win._ok_review_idx = idx

    anchor = getattr(ui, "frame_15", None)          # 「参数配置」所在的导航块
    host_lay = getattr(ui, "horizontalLayout_7", None)
    frame = QFrame(anchor.parentWidget() if anchor is not None else None)
    frame.setObjectName("frame_okreview")
    lay = QVBoxLayout(frame); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(2)
    btn = QPushButton(frame); btn.setObjectName("okReviewBtn"); btn.setToolTip("OK 片复核 / 外测真值审图")
    lab = QLabel(frame); lab.setObjectName("label_okreview")
    lay.addWidget(btn, 0, Qt.AlignHCenter); lay.addWidget(lab, 0, Qt.AlignHCenter)
    try:
        from .ui_polish import normalize_sidebar_item
        normalize_sidebar_item(btn, lab, _icon_review(28), "OK片复核", icon_size=28)
    except Exception:
        btn.setIcon(_icon_review(28)); lab.setText("OK片复核")
    if anchor is not None:
        try:
            frame.setSizePolicy(anchor.sizePolicy())
            frame.setMinimumHeight(anchor.minimumHeight()); frame.setMaximumHeight(anchor.maximumHeight())
        except Exception:
            pass
    ref_btn, ref_lab = getattr(ui, "setBtn_4", None), getattr(ui, "label_11", None)
    try:
        if ref_btn is not None:
            btn.setStyleSheet(ref_btn.styleSheet()); btn.setFlat(ref_btn.isFlat())
            btn.setMinimumSize(ref_btn.minimumSize()); btn.setMaximumSize(ref_btn.maximumSize())
            btn.setSizePolicy(ref_btn.sizePolicy())
            isz = ref_btn.iconSize()
            btn.setIcon(_icon_review(max(isz.width(), 28))); btn.setIconSize(isz)
        if ref_lab is not None:
            lab.setStyleSheet(ref_lab.styleSheet()); lab.setFont(ref_lab.font())
            lab.setAlignment(ref_lab.alignment())
    except Exception:
        pass
    if host_lay is not None and anchor is not None:
        host_lay.insertWidget(host_lay.indexOf(anchor) + 1, frame)
    btn.clicked.connect(lambda: win.go_to_page(idx))
    ui.okReviewBtn = btn
    ui.label_okreview = lab


# ====================================================================== 单独运行
def main():
    try:
        from xxp_platform.runtime.qt_env import fix_qt_plugin_path  # type: ignore
        fix_qt_plugin_path(force=True)
    except Exception:
        # 便携包里没有 xxp_platform：直接指向当前 PyQt5 的插件目录（中文路径下不设会崩溃）
        try:
            import PyQt5
            for sub in ("Qt5", "Qt"):
                plat = Path(PyQt5.__file__).resolve().parent / sub / "plugins" / "platforms"
                if plat.is_dir():
                    os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = str(plat)
                    os.environ["QT_PLUGIN_PATH"] = str(plat.parent)
                    break
        except Exception:
            pass
    import argparse
    ap = argparse.ArgumentParser(description="OK 片复核 / 标注 / 判图 / 仲裁")
    ap.add_argument("--folder", help="启动后直接打开的图像文件夹")
    ap.add_argument("--mode", choices=["annotate", "arbitrate"], default="annotate", help="标注（默认）/ 仲裁")
    args, _ = ap.parse_known_args()
    try:
        from xxp_platform.runtime.qt_env import enable_high_dpi  # type: ignore
        enable_high_dpi()
    except Exception:
        pass
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("OK 片复核")
    try:
        from window.theme import apply_app_theme  # type: ignore
        apply_app_theme(app)
    except Exception:
        pass
    w = QMainWindow(); w.setWindowTitle("FOCtek AOI · OK 片复核 / 标注 / 判图")
    page = OkReviewPage()
    w.setCentralWidget(page); w.resize(1700, 980); w.showMaximized()
    if args.mode == "arbitrate":
        page.modeBox.setCurrentIndex(1)
    if args.folder and Path(args.folder).is_dir():
        from PyQt5.QtCore import QTimer
        QTimer.singleShot(300, lambda: page.load_folder(args.folder))   # 窗口先显示，再弹“要不要预筛”
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
