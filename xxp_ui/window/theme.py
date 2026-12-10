# -*- coding: utf-8 -*-
"""界面主题：矢量图标、统一字体、主窗口自适应。

- 图标：Tabler Icons（MIT，ui/icons/tabler/*.svg，随程序分发，不需要另装依赖）。
  用 QIconEngine 按实际显示尺寸实时渲染 SVG，任何分辨率 / 缩放比例下都清晰。
- 字体：Microsoft YaHei UI（Windows 自带），没有时退回 Segoe UI / 系统默认。
- 主窗口：ftk.ui 是固定 800×720 设计，这里给中央控件加布局、按屏幕可用区设初始大小、允许缩放，
  托盘 144 孔按格子大小自动调整。

XXP_UI_THEME=0 时全部跳过（回到旧界面）。任何一步出错只打印日志，不影响程序运行。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, Optional, Tuple

from PyQt5.QtCore import QRectF, QSize, Qt, QByteArray
from PyQt5.QtGui import QColor, QFont, QFontDatabase, QIcon, QIconEngine, QPainter, QPixmap
from PyQt5.QtWidgets import QApplication

try:
    from PyQt5.QtSvg import QSvgRenderer
except Exception:  # pragma: no cover - QtSvg 随 PyQt5 安装，缺失时图标退回空
    QSvgRenderer = None

ICON_DIR = Path(__file__).resolve().parents[1] / "ui" / "icons" / "tabler"

# ---------------------------------------------------------------- 配色（浅色工业风，与 Debug 窗口一致）
PRIMARY = "#0E7C86"        # 主色：深青
PRIMARY_DARK = "#0A5F67"
PRIMARY_SOFT = "#E3F2F3"
TEXT = "#1F2937"
TEXT_MUTED = "#6B7280"
BORDER = "#D5DBE1"
BG = "#F5F7FA"
SURFACE = "#FFFFFF"
DANGER = "#DC2626"
SUCCESS = "#16A34A"
WARNING = "#D97706"
DISABLED = "#B6BEC8"

FONT_FAMILY_CANDIDATES = ("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI")


def enabled() -> bool:
    return os.environ.get("XXP_UI_THEME", "1").strip().lower() not in ("0", "false", "no", "off")


def ui_font_family() -> str:
    try:
        fams = set(QFontDatabase().families())
    except Exception:
        fams = set()
    for f in FONT_FAMILY_CANDIDATES:
        if f in fams:
            return f
    return QApplication.font().family() if QApplication.instance() else "Sans Serif"


# ---------------------------------------------------------------- 矢量图标
_SVG_CACHE: Dict[Tuple[str, str], bytes] = {}


def _svg_bytes(name: str, color: str) -> Optional[bytes]:
    key = (name, color)
    if key not in _SVG_CACHE:
        p = ICON_DIR / f"{name}.svg"
        if not p.exists():
            return None
        data = p.read_text(encoding="utf-8").replace("currentColor", color)
        _SVG_CACHE[key] = data.encode("utf-8")
    return _SVG_CACHE[key]


class SvgIconEngine(QIconEngine):
    """按请求尺寸渲染 SVG；禁用态用灰色，按下 / 选中态可指定另一种颜色。"""

    def __init__(self, name: str, color: str, active: Optional[str] = None, disabled: str = DISABLED):
        super().__init__()
        self.name, self.color, self.active, self.disabled_color = name, color, active or color, disabled

    def _color(self, mode) -> str:
        if mode == QIcon.Disabled:
            return self.disabled_color
        if mode in (QIcon.Active, QIcon.Selected):
            return self.active
        return self.color

    def paint(self, painter: QPainter, rect, mode, state) -> None:
        data = _svg_bytes(self.name, self._color(mode))
        if data is None or QSvgRenderer is None:
            return
        r = QSvgRenderer(QByteArray(data))
        side = min(rect.width(), rect.height())
        target = QRectF(rect.x() + (rect.width() - side) / 2.0, rect.y() + (rect.height() - side) / 2.0, side, side)
        r.render(painter, target)

    def pixmap(self, size: QSize, mode, state) -> QPixmap:
        pm = QPixmap(size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        self.paint(p, pm.rect(), mode, state)
        p.end()
        return pm

    def clone(self) -> "SvgIconEngine":
        return SvgIconEngine(self.name, self.color, self.active, self.disabled_color)


def icon(name: str, color: str = PRIMARY, active: Optional[str] = None) -> QIcon:
    """Tabler 图标；文件不存在时返回空图标（不报错）。"""
    if _svg_bytes(name, color) is None or QSvgRenderer is None:
        return QIcon()
    return QIcon(SvgIconEngine(name, color, active))


def has_icon(name: str) -> bool:
    return (ICON_DIR / f"{name}.svg").exists()


# ---------------------------------------------------------------- 全局字体与基础样式
def base_qss(family: str) -> str:
    return f"""
QToolTip {{
    font-family: "{family}"; font-size: 10pt; color: {TEXT};
    background: {SURFACE}; border: 1px solid {BORDER}; padding: 4px 6px;
}}
QMessageBox QLabel {{ font-family: "{family}"; font-size: 10.5pt; color: {TEXT}; }}
QMessageBox QPushButton {{
    font-family: "{family}"; font-size: 10pt; min-width: 72px; min-height: 26px;
    border: 1px solid {BORDER}; border-radius: 4px; background: {SURFACE}; padding: 2px 12px;
}}
QMessageBox QPushButton:hover {{ border-color: {PRIMARY}; color: {PRIMARY}; }}
QMessageBox QPushButton:default {{ background: {PRIMARY}; color: white; border-color: {PRIMARY}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #C3CAD2; border-radius: 4px; min-height: 28px; margin: 1px; }}
QScrollBar::handle:vertical:hover {{ background: #9AA4AF; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: #C3CAD2; border-radius: 4px; min-width: 28px; margin: 1px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
"""


def apply_app_theme(app: Optional[QApplication] = None) -> None:
    """全局字体 + 提示框 / 消息框 / 滚动条样式。只追加样式，不覆盖已有的应用级样式表。"""
    if not enabled():
        return
    app = app or QApplication.instance()
    if app is None or app.property("xxp_theme_applied"):
        return
    try:
        fam = ui_font_family()
        f = QFont(fam)
        f.setPointSizeF(10.0)
        f.setStyleStrategy(QFont.PreferAntialias)
        app.setFont(f)
        app.setStyleSheet((app.styleSheet() or "") + base_qss(fam))
        app.setProperty("xxp_theme_applied", True)
    except Exception as e:  # noqa: BLE001
        print(f"[UI] 主题初始化失败（继续使用默认外观）: {e}")


# ---------------------------------------------------------------- 代码搭建的对话框（管理员工具、料号、参数表、工具箱）
def dialog_qss(family: str) -> str:
    """只作用于设置了它的窗口及其子控件。表格、输入框保持系统外观的可读性，按钮 / 分组 / 导航统一。"""
    return f"""
QWidget {{ font-family: "{family}"; font-size: 10pt; color: {TEXT}; }}
QDialog, QStackedWidget > QWidget {{ background: {BG}; }}
QGroupBox {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px;
    margin-top: 14px; padding: 12px 10px 10px 10px; font-weight: 600;
}}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 4px; color: {PRIMARY_DARK}; }}
QPushButton {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 5px;
    padding: 5px 14px; min-height: 22px;
}}
QPushButton:hover {{ border-color: {PRIMARY}; color: {PRIMARY}; }}
QPushButton:pressed {{ background: {PRIMARY_SOFT}; }}
QPushButton:disabled {{ color: {DISABLED}; border-color: #E5E9ED; }}
QPushButton:default {{ background: {PRIMARY}; border-color: {PRIMARY}; color: white; }}
QListWidget#xxp_nav {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; padding: 6px 4px; outline: 0;
}}
QListWidget#xxp_nav::item {{ padding: 9px 8px; border-radius: 6px; margin: 1px 2px; }}
QListWidget#xxp_nav::item:hover {{ background: #EEF2F5; }}
QListWidget#xxp_nav::item:selected {{ background: {PRIMARY_SOFT}; color: {PRIMARY_DARK}; font-weight: 600; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 4px; padding: 3px 6px;
    selection-background-color: {PRIMARY};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {{ border-color: {PRIMARY}; }}
QTableView, QTreeView, QListView {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 4px;
    gridline-color: #E5E9ED; selection-background-color: {PRIMARY_SOFT}; selection-color: {TEXT};
}}
QHeaderView::section {{
    background: #EEF2F5; border: none; border-right: 1px solid {BORDER}; border-bottom: 1px solid {BORDER};
    padding: 4px 6px; font-weight: 600;
}}
QTabBar::tab {{ padding: 6px 14px; }}
QTabBar::tab:selected {{ color: {PRIMARY_DARK}; border-bottom: 2px solid {PRIMARY}; }}
"""


def style_dialog(w, design=(1280, 820), min_size=(760, 520), fill: float = 0.85) -> None:
    """代码搭建的窗口：统一样式 + 按屏幕给初始大小。XXP_UI_THEME=0 时什么都不做。"""
    if not enabled():
        return
    try:
        w.setStyleSheet(dialog_qss(ui_font_family()))
        scr = None
        try:
            scr = w.screen()
        except Exception:
            pass
        scr = scr or QApplication.primaryScreen()
        if scr is not None:
            ww, hh = fit_window_size(design, min_size, scr.availableGeometry(), fill)
            w.resize(ww, hh)
    except Exception as e:  # noqa: BLE001
        print(f"[UI] 对话框样式跳过: {e}")


# ---------------------------------------------------------------- 尺寸
def fit_window_size(design: Tuple[int, int], min_size: Tuple[int, int], screen_rect, fill: float = 0.9) -> Tuple[int, int]:
    """按屏幕可用区给出初始窗口大小：保持设计宽高比，不超过可用区的 fill 倍，不小于 min_size（可用区更小则贴合可用区）。"""
    aw, ah = max(1, screen_rect.width()), max(1, screen_rect.height())
    dw, dh = design
    s = min(aw * fill / dw, ah * fill / dh)
    w, h = int(dw * s), int(dh * s)
    w = max(min(min_size[0], aw), min(w, aw))
    h = max(min(min_size[1], ah), min(h, ah))
    return w, h
