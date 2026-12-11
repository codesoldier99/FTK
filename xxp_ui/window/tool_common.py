# -*- coding: utf-8 -*-
"""工具箱里各个小工具共用的东西（2026-12-10）：找检测结果、读检测明细、图表画布、窗口外观、导出。

检测结果目录结构（image_processor_updown 每盘建一个）：
    <结果根>/<运行时间>/tray<盘号>_<时分秒>/
        检测结果/   <盘号>_pos<N>_surface上.jpg、..._surface下.jpg、pos<N>_surface<k>_detect.jpg
        检测明细/   pos<N>_surface<k>.json      （2026-12-10 起；全部检测框 + 判定）
        相机质量/   汇总.json、逐位置.csv
        融合结果/   pre_fusion_images/pos<N>_surface<k>_{焦后,焦面,焦前}.jpg
"""
from __future__ import annotations

import csv
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt5.QtCore import QSettings, Qt  # noqa: E402
from PyQt5.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox,  # noqa: E402
                             QPushButton, QSizePolicy, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from window import theme as T  # noqa: E402

CAMS = ("焦后", "焦面", "焦前")
TYPE_CN = {"splash": "点子", "scratch": "划痕", "chipping": "崩边", "circle_fit_failed": "拟圆失败",
           "fov_cut": "视场切边", "model_missing": "模型未加载"}
ZONES = ("A", "B", "C", "D")
SURF_CN = {1: "上表面", 2: "下表面"}


# ---------------------------------------------------------------- 设置（记住上次用的目录）
def settings() -> QSettings:
    return QSettings("FOCtek", "AOI-tools")


def remember(key: str, value=None, default=""):
    s = settings()
    if value is None:
        return s.value(key, default)
    s.setValue(key, value)
    return value


def default_results_root() -> Path:
    """检测结果根目录：参数 XXP_RESULT_ROOT → 学习版的孪生结果 → 程序目录 results/。"""
    for v in (os.environ.get("XXP_RESULT_ROOT"), _param_value("XXP_RESULT_ROOT")):
        if v and Path(v).is_dir():
            return Path(v)
    for p in (ROOT / "sil_data" / "twin" / "results", ROOT / "results"):
        if p.is_dir():
            return p
    return ROOT


def _param_value(key: str):
    try:
        from xxp_platform import params as P
        vals, _ = P.read_file(P.params_file())        # 管理员在“全部参数”里保存的值
        return vals.get(key) or P.current_values().get(key)
    except Exception:
        return None


# ---------------------------------------------------------------- 结果目录
_RUN_RE = re.compile(r"(20\d{6})_(\d{6})")
_TRAY_RE = re.compile(r"^tray(\d+)_")


@dataclass
class Tray:
    path: Path
    name: str
    tray_id: Optional[int]
    stamp: float                    # 时间戳（秒）
    has_details: bool
    has_qc: bool

    @property
    def time_text(self) -> str:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(self.stamp))

    @property
    def day(self) -> str:
        return time.strftime("%Y-%m-%d", time.localtime(self.stamp))

    @property
    def label(self) -> str:
        return f"{self.time_text}  盘{self.tray_id if self.tray_id is not None else '?'}  ({self.path.parent.name}/{self.name})"


def _tray_stamp(p: Path) -> float:
    m = _RUN_RE.search(p.parent.name) or _RUN_RE.search(p.name)
    if m:
        try:
            t = time.mktime(time.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S"))
            mm = re.search(r"_(\d{6})$", p.name)            # tray 目录自己的时分秒更准
            if mm:
                t = time.mktime(time.strptime(m.group(1) + mm.group(1), "%Y%m%d%H%M%S"))
            return t
        except ValueError:
            pass
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def is_tray_dir(p: Path) -> bool:
    return any((p / d).is_dir() for d in ("检测明细", "检测结果", "相机质量"))


def find_trays(root, max_depth: int = 4) -> List[Tray]:
    """在 root 下找每盘的结果目录（含 检测明细 / 检测结果 / 相机质量 之一），按时间排序。"""
    root = Path(root)
    out: List[Tray] = []
    if not root.is_dir():
        return out

    def walk(d: Path, depth: int):
        if is_tray_dir(d):
            m = _TRAY_RE.match(d.name)
            out.append(Tray(d, d.name, int(m.group(1)) if m else None, _tray_stamp(d),
                            (d / "检测明细").is_dir(), (d / "相机质量" / "汇总.json").exists()))
            return
        if depth >= max_depth:
            return
        try:
            subs = sorted(x for x in d.iterdir() if x.is_dir() and not x.name.startswith(("_", ".")))
        except OSError:
            return
        for x in subs:
            walk(x, depth + 1)

    walk(root, 0)
    out.sort(key=lambda t: t.stamp)
    return out


def load_details(tray_path) -> Dict[int, Dict[int, dict]]:
    """读一盘的检测明细：{孔位: {面: 记录}}。"""
    d = Path(tray_path) / "检测明细"
    out: Dict[int, Dict[int, dict]] = {}
    if not d.is_dir():
        return out
    for f in d.glob("pos*_surface*.json"):
        m = re.match(r"pos(\d+)_surface(\d)\.json$", f.name)
        if not m:
            continue
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        out.setdefault(int(m.group(1)), {})[int(m.group(2))] = rec
    return out


def piece_verdict(surfs: Dict[int, dict]) -> Optional[int]:
    """整片结论：两面都 OK 才 OK；缺面返回 None。"""
    if 1 not in surfs or 2 not in surfs:
        return None
    return 1 if surfs[1].get("verdict") == 1 and surfs[2].get("verdict") == 1 else 0


def ng_reasons(rec: dict) -> List[Tuple[str, str]]:
    """一面里导致 NG 的 (类别, 分区)。拟圆失败 / 视场切边也算。"""
    out = []
    for dd in rec.get("defects", []):
        if not dd.get("is_qualified", True) and not dd.get("is_ignored", False):
            out.append((dd.get("category", "?"), dd.get("region", "?")))
    for r in rec.get("reasons", []):
        if "外圆拟合失败" in r or r == "circle_fit_failed":
            out.append(("circle_fit_failed", "-"))
        elif "视场切边" in r:
            out.append(("fov_cut", "-"))
        elif r == "model_not_loaded":
            out.append(("model_missing", "-"))
    return out


def result_image(tray_path, pos: int, surface: int) -> Optional[Path]:
    d = Path(tray_path) / "检测结果"
    for name in (f"pos{pos}_surface{surface}_detect.jpg",):
        if (d / name).exists():
            return d / name
    cn = "上" if surface == 1 else "下"
    hits = list(d.glob(f"*_pos{pos}_surface{cn}.jpg"))
    return hits[0] if hits else None


def raw_images(tray_path, pos: int, surface: int = 1) -> Dict[str, Path]:
    d = Path(tray_path) / "融合结果" / "pre_fusion_images"
    return {c: d / f"pos{pos}_surface{surface}_{c}.jpg" for c in CAMS if (d / f"pos{pos}_surface{surface}_{c}.jpg").exists()}


# ---------------------------------------------------------------- 托盘孔位（与主界面一致：两块 6×12，蛇形编号）
def hole_grid() -> Dict[int, Tuple[int, int]]:
    """孔位号 → (行, 列)，12 行 × 12 列，和主界面托盘图摆放一致。"""
    pos = {}
    n = 1
    # 主界面：左半 6 列（1-72），右半 6 列（73-144）；每列 12 个，奇数列向下、偶数列向上
    for half in range(2):
        for c in range(6):
            col = half * 6 + c
            rows = range(12) if c % 2 == 0 else range(11, -1, -1)
            for r in rows:
                pos[n] = (r, col)
                n += 1
    return pos


# ---------------------------------------------------------------- 图表
def mpl_canvas(w_in: float = 6.0, h_in: float = 3.6):
    """matplotlib 画布（中文字体），返回 (canvas, figure)。"""
    import matplotlib
    matplotlib.use("Qt5Agg")
    from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg
    from matplotlib.figure import Figure
    matplotlib.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    matplotlib.rcParams["axes.unicode_minus"] = False
    fig = Figure(figsize=(w_in, h_in), dpi=100, tight_layout=True)
    cv = FigureCanvasQTAgg(fig)
    cv.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
    cv.setMinimumSize(320, 220)
    return cv, fig


# ---------------------------------------------------------------- 窗口
class ToolWindow(QWidget):
    """工具窗口：标题 + 一句话说明 + 内容区。"""

    def __init__(self, title: str, subtitle: str, design=(1280, 820), min_size=(820, 560), parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlags(self.windowFlags() | Qt.Window)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(8)
        h = QLabel(title)
        h.setObjectName("tool_title")
        h.setStyleSheet(f"font-size: 15pt; font-weight: bold; color: {T.TEXT};")
        v.addWidget(h)
        s = QLabel(subtitle)
        s.setWordWrap(True)
        s.setStyleSheet(f"color: {T.TEXT_MUTED};")
        v.addWidget(s)
        self.body = QVBoxLayout()
        self.body.setSpacing(8)
        v.addLayout(self.body, 1)
        self.status = QLabel("")
        self.status.setStyleSheet(f"color: {T.TEXT_MUTED};")
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        try:
            T.style_dialog(self, design=design, min_size=min_size)
        except Exception:
            self.resize(*design)

    def say(self, text: str, level: str = "info"):
        col = {"info": T.TEXT_MUTED, "ok": T.SUCCESS, "warn": T.WARNING, "err": T.DANGER}.get(level, T.TEXT_MUTED)
        self.status.setStyleSheet(f"color: {col};")
        self.status.setText(text)
        QApplication.processEvents()


def button(text: str, slot=None, icon: str = "", primary: bool = False) -> QPushButton:
    b = QPushButton(text)
    if icon and T.has_icon(icon):
        b.setIcon(T.icon(icon, "#FFFFFF" if primary else T.PRIMARY))
    if primary:
        b.setProperty("role", "primary")
        b.setStyleSheet(f"QPushButton {{ background: {T.PRIMARY}; color: white; border: none; border-radius: 6px;"
                        f" padding: 6px 14px; }} QPushButton:hover {{ background: {T.PRIMARY_DARK}; }}"
                        f" QPushButton:disabled {{ background: {T.DISABLED}; }}")
    if slot is not None:
        b.clicked.connect(slot)
    return b


def card(title: str = "") -> Tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("tool_card")
    f.setStyleSheet(f"QFrame#tool_card {{ background: {T.SURFACE}; border: 1px solid {T.BORDER}; border-radius: 8px; }}")
    v = QVBoxLayout(f)
    v.setContentsMargins(12, 10, 12, 10)
    if title:
        lb = QLabel(title)
        lb.setStyleSheet(f"font-weight: bold; color: {T.PRIMARY_DARK}; border: none;")
        v.addWidget(lb)
    return f, v


def fill_table(tbl: QTableWidget, headers: List[str], rows: Iterable[Iterable], colors: Optional[List[Optional[str]]] = None):
    rows = [list(r) for r in rows]
    tbl.clear()
    tbl.setColumnCount(len(headers))
    tbl.setRowCount(len(rows))
    tbl.setHorizontalHeaderLabels(headers)
    from PyQt5.QtGui import QColor
    for i, r in enumerate(rows):
        for j, v in enumerate(r):
            it = QTableWidgetItem("" if v is None else (f"{v:.3g}" if isinstance(v, float) else str(v)))
            if isinstance(v, (int, float)):
                it.setData(Qt.UserRole, v)
                it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if colors and i < len(colors) and colors[i]:
                it.setForeground(QColor(colors[i]))
            tbl.setItem(i, j, it)
    tbl.resizeColumnsToContents()
    tbl.horizontalHeader().setStretchLastSection(True)


def new_table() -> QTableWidget:
    t = QTableWidget()
    t.setEditTriggers(QTableWidget.NoEditTriggers)
    t.setSelectionBehavior(QTableWidget.SelectRows)
    t.setAlternatingRowColors(True)
    t.verticalHeader().setVisible(False)
    t.setSortingEnabled(False)
    return t


def write_csv(path, headers: List[str], rows: Iterable[Iterable]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:        # utf-8-sig：Excel 直接打开不乱码
        w = csv.writer(f)
        w.writerow(headers)
        for r in rows:
            w.writerow(r)
    return path


def ask_dir(parent, title: str, key: str, default: Optional[Path] = None) -> Optional[Path]:
    start = remember(key, default=str(default or default_results_root()))
    d = QFileDialog.getExistingDirectory(parent, title, str(start))
    if not d:
        return None
    remember(key, d)
    return Path(d)


def ask_save(parent, title: str, key: str, name: str, filt: str = "CSV 表格 (*.csv)") -> Optional[Path]:
    start = Path(remember(key, default=str(Path.home() / "Desktop"))) / name
    f, _ = QFileDialog.getSaveFileName(parent, title, str(start), filt)
    if not f:
        return None
    remember(key, str(Path(f).parent))
    return Path(f)


def open_path(p) -> None:
    try:
        os.startfile(str(p))  # type: ignore[attr-defined]
    except Exception as e:  # noqa: BLE001
        QMessageBox.warning(None, "打开失败", f"{p}\n{e}")


def run_tool(factory, argv=None) -> None:
    """独立运行一个工具窗口：python -m window.tool_xxx"""
    os.chdir(ROOT)
    try:
        from xxp_platform.runtime.qt_env import enable_high_dpi
        enable_high_dpi()
    except Exception:
        pass
    app = QApplication.instance() or QApplication(sys.argv if argv is None else argv)
    try:
        T.apply_app_theme(app)
    except Exception:
        pass
    w = factory()
    w.show()
    sys.exit(app.exec_())
