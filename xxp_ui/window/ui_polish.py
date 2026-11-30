# -*- coding: utf-8 -*-
"""SIL commercial UI polish — Cognex / Keyence / Omron / MERLIC / Basler / ISRA inspired.

Patterns applied (see docs/REF_UI.md):
  1. Dark industrial low-glare shell
  2. Left icon rail (compact)
  3. Tray map as hero canvas
  4. Top KPI strip: OK / NG / Progress / Batch
  5. One-click Run emphasis
  6. OK green / NG red + text (not color-only)
  7. Defect preview as same-page split panel
  8. Dense-but-airy spacing, high-contrast type
"""
from __future__ import annotations

from typing import Optional, Dict, Any

from PyQt5.QtCore import Qt, QSize, QRectF
from PyQt5.QtGui import (
    QIcon, QPixmap, QPainter, QColor, QPen, QBrush, QFont,
)
from PyQt5.QtWidgets import (
    QPushButton, QLabel, QWidget, QApplication, QFrame, QHBoxLayout,
    QVBoxLayout, QSizePolicy, QProgressBar,
)


# ── Palette (dark industrial AOI) ─────────────────────────────────────
BG_APP = "#0B1220"          # deep navy shell (SmartQuality / Cognex HMI floor)
BG_PANEL = "#121A2A"        # side rail / KPI strip
BG_CARD = "#182235"         # cards / tray well
BG_HERO = "#0F1726"         # tray map background
BORDER = "#2A3648"
BORDER_SOFT = "#1E2A3C"
ACCENT = "#0EA5A0"          # teal accent (Keyence/Cognex-like operator CTA)
ACCENT_HOVER = "#0D8F8A"
ACCENT_PRESS = "#0A6F6B"
OK = "#22C55E"              # pass green
OK_DIM = "#166534"
NG = "#EF4444"              # fail red
NG_DIM = "#7F1D1D"
WARN = "#F59E0B"
TEXT = "#E8EEF5"
TEXT_MUTED = "#8B9BB0"
TITLE_FG = "#E8EEF5"
SIDEBAR_HOVER = "rgba(14, 165, 160, 0.14)"

# Legacy aliases kept for settings_page / older imports
ACCENT_LEGACY = ACCENT


def _pm(size: int = 64) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    return pm


def icon_gear(size: int = 64, color: str = ACCENT) -> QIcon:
    import math
    pm = _pm(size)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    c = QColor(color)
    cx = cy = size / 2.0
    r_out = size * 0.36
    r_in = size * 0.16
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(c))
    for i in range(8):
        ang = i * math.pi / 4
        x = cx + (r_out * 0.85) * math.cos(ang)
        y = cy + (r_out * 0.85) * math.sin(ang)
        p.drawEllipse(QRectF(x - size * 0.08, y - size * 0.08, size * 0.16, size * 0.16))
    p.drawEllipse(QRectF(cx - r_out * 0.72, cy - r_out * 0.72, r_out * 1.44, r_out * 1.44))
    p.setBrush(QBrush(QColor(BG_PANEL)))
    p.drawEllipse(QRectF(cx - r_in, cy - r_in, r_in * 2, r_in * 2))
    p.end()
    return QIcon(pm)


def icon_debug(size: int = 64, color: str = ACCENT) -> QIcon:
    pm = _pm(size)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    c = QColor(color)
    p.setPen(QPen(c, max(3, size // 14), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    m = size * 0.22
    p.drawEllipse(QRectF(m, m, size - 2 * m, size - 2 * m))
    mid = size / 2
    gap = size * 0.12
    p.drawLine(int(mid), int(m - 2), int(mid), int(mid - gap))
    p.drawLine(int(mid), int(mid + gap), int(mid), int(size - m + 2))
    p.drawLine(int(m - 2), int(mid), int(mid - gap), int(mid))
    p.drawLine(int(mid + gap), int(mid), int(size - m + 2), int(mid))
    p.end()
    return QIcon(pm)



def icon_history(size: int = 64, color: str = ACCENT) -> QIcon:
    """Clock / history — same stroke weight as gear/debug."""
    pm = _pm(size)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    c = QColor(color)
    pen_w = max(2, size // 14)
    p.setPen(QPen(c, pen_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    m = size * 0.18
    p.drawEllipse(QRectF(m, m, size - 2 * m, size - 2 * m))
    cx = cy = size / 2.0
    # hands
    p.drawLine(int(cx), int(cy), int(cx), int(cy - size * 0.22))
    p.drawLine(int(cx), int(cy), int(cx + size * 0.16), int(cy + size * 0.08))
    p.end()
    return QIcon(pm)


def icon_play(size: int = 64, color: str = "#FFFFFF") -> QIcon:
    pm = _pm(size)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(QColor(color)))
    from PyQt5.QtGui import QPolygonF
    from PyQt5.QtCore import QPointF
    tri = QPolygonF([
        QPointF(size * 0.34, size * 0.22),
        QPointF(size * 0.34, size * 0.78),
        QPointF(size * 0.78, size * 0.50),
    ])
    p.drawPolygon(tri)
    p.end()
    return QIcon(pm)


def icon_minimize(size: int = 48, color: str = TITLE_FG) -> QIcon:
    pm = _pm(size)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(color), max(2, size // 12), Qt.SolidLine, Qt.RoundCap))
    y = int(size * 0.62)
    p.drawLine(int(size * 0.28), y, int(size * 0.72), y)
    p.end()
    return QIcon(pm)


def icon_maximize(size: int = 48, color: str = TITLE_FG, restore: bool = False) -> QIcon:
    pm = _pm(size)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), max(2, size // 14), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    if not restore:
        m = size * 0.28
        p.drawRect(QRectF(m, m, size - 2 * m, size - 2 * m))
    else:
        p.drawRect(QRectF(size * 0.34, size * 0.22, size * 0.40, size * 0.40))
        p.drawRect(QRectF(size * 0.22, size * 0.34, size * 0.40, size * 0.40))
    p.end()
    return QIcon(pm)


def icon_close(size: int = 48, color: str = "#F87171") -> QIcon:
    pm = _pm(size)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(color), max(2, size // 12), Qt.SolidLine, Qt.RoundCap))
    m = size * 0.30
    p.drawLine(int(m), int(m), int(size - m), int(size - m))
    p.drawLine(int(size - m), int(m), int(m), int(size - m))
    p.end()
    return QIcon(pm)


_WIN_BTN_SS = f"""
QPushButton {{
    border: none;
    background: transparent;
    border-radius: 8px;
    padding: 4px;
}}
QPushButton:hover {{
    background: rgba(232, 238, 245, 0.08);
}}
QPushButton:pressed {{
    background: rgba(232, 238, 245, 0.16);
}}
"""

_CLOSE_BTN_SS = """
QPushButton {
    border: none;
    background: transparent;
    border-radius: 8px;
    padding: 4px;
}
QPushButton:hover {
    background: #EF4444;
}
QPushButton:pressed {
    background: #B91C1C;
}
"""

_SIDE_BTN_SS = f"""
QPushButton {{
    border: none;
    background: transparent;
    border-radius: 12px;
}}
QPushButton:hover {{
    background: {SIDEBAR_HOVER};
}}
QPushButton:pressed {{
    background: rgba(14, 165, 160, 0.26);
}}
"""


def style_sidebar_button(btn: QPushButton, icon: QIcon, icon_size: int = 48) -> None:
    btn.setIcon(icon)
    btn.setIconSize(QSize(icon_size, icon_size))
    btn.setStyleSheet(_SIDE_BTN_SS)
    btn.setCursor(Qt.PointingHandCursor)
    btn.setFlat(True)



def normalize_sidebar_item(btn: QPushButton, lab: QLabel, icon: QIcon, caption: str, icon_size: int = 28) -> None:
    """Force identical icon/label metrics for 历史 / 设置 / 调试 / 参数配置.

    Fixes Designer Expanding stretch that made icons unequal and Chinese
    captions look vertically squashed / flipped after maximize.
    """
    # Draw icons at the display size so stroke weight matches across items
    style_sidebar_button(btn, icon, icon_size=icon_size)
    try:
        side = max(40, icon_size + 12)
        btn.setFixedSize(side, side)
        btn.setMinimumSize(side, side)
        btn.setMaximumSize(side, side)
        btn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        btn.setIconSize(QSize(icon_size, icon_size))
    except Exception:
        pass
    style_caption_label(lab, caption)
    try:
        lab.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        lab.setFixedHeight(20)
        lab.setMinimumWidth(56)
        lab.setMaximumWidth(120)
        lab.setWordWrap(False)
        lab.setAlignment(Qt.AlignHCenter | Qt.AlignVCenter)
        # Kill any Designer transform / scale leftovers
        try:
            lab.setGraphicsEffect(None)
        except Exception:
            pass
    except Exception:
        pass


def style_caption_label(lab: QLabel, text: str) -> None:
    lab.setText(text)
    lab.setStyleSheet(
        f'font: 9pt "Microsoft YaHei UI"; color: {TEXT_MUTED};'
        f' background: transparent; letter-spacing: 0px;'
            )
    lab.setAlignment(Qt.AlignHCenter | Qt.AlignVCenter)


def polish_top_nav_icons(window: QWidget, icon_size: int = 28) -> None:
    """Unify 历史 / 设置 / 调试 / 参数配置 to same pixel size & teal outline style."""
    items = [
        ("historyBtn", "label_9", icon_history(icon_size), "历史"),
        ("setBtn_3", "label_13", icon_gear(icon_size), "设置"),
        ("setBtn", "label_10", icon_debug(icon_size), "调试"),
        ("setBtn_4", "label_11", icon_gear(icon_size), "参数配置"),
    ]
    for btn_name, lab_name, icon, caption in items:
        btn = getattr(window, btn_name, None)
        lab = getattr(window, lab_name, None)
        if btn is None or lab is None:
            continue
        try:
            normalize_sidebar_item(btn, lab, icon, caption, icon_size=icon_size)
        except Exception as e:
            print(f"[UI] polish_top_nav {caption}: {e}")
    # Cap title-bar height so nav + chrome stay on one row (top)
    try:
        fix_title_bar_height(window)
    except Exception as e:
        print(f"[UI] fix_title_bar_height: {e}")


def fix_title_bar_height(window: QWidget, height: int = 104) -> None:
    """frame_3 is the top chrome row (Run + nav icons + captions + window controls).

    Designer gave it Expanding+verstretch=3 so after maximize it became a tall
    band and -[]x sank. Lock a *compact but tall enough* title bar so 28px icons
    + Chinese captions + the Run CTA are fully visible (64px was too short and
    crushed the toolbar).
    """
    # Icon(28) + caption(~20) + margins/padding ~= 64 content; Run CTA needs ~48–52.
    # Use 104 so icon+label stack and 开始检测 are never clipped.
    height = max(96, int(height))
    frame3 = getattr(window, "frame_3", None)
    if frame3 is None:
        return
    try:
        frame3.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        frame3.setMinimumHeight(height)
        frame3.setMaximumHeight(height)
        frame3.setFixedHeight(height)
    except Exception:
        pass
    # Nav item frames: stop vertical Expanding crush inside the title row
    for fname in ("frame_24", "frame_26", "frame_27", "frame_39", "frame_34", "frame_15"):
        fr = getattr(window, fname, None)
        if fr is None:
            continue
        try:
            fr.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
            fr.setMinimumHeight(height - 8)
            fr.setMaximumHeight(height)
        except Exception:
            pass
    # Chrome cluster top-right, vertically centered in title bar (not overlapping nav)
    frame5 = getattr(window, "frame_5", None)
    if frame5 is not None:
        try:
            frame5.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
            frame5.setFixedHeight(height)
            lay = getattr(window, "horizontalLayout_5", None)
            if lay is not None:
                lay.setContentsMargins(4, 8, 10, 8)
                lay.setSpacing(4)
                lay.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        except Exception:
            pass
    # Ensure Run / Stop buttons can show full height inside title row
    for bname in ("runBtn", "allStopBtn"):
        btn = getattr(window, bname, None)
        if btn is None:
            continue
        try:
            btn.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
            btn.setMinimumHeight(44)
            btn.setMaximumHeight(52)
        except Exception:
            pass



def apply_main_shadow(frame: QWidget) -> None:
    return


def main_shell_stylesheet() -> str:
    """Dark industrial shell for the loaded ftk.ui root."""
    return f"""
    QWidget#MainWindow, QMainWindow, QWidget#frame {{
        background: {BG_APP};
        color: {TEXT};
        font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    }}
    QFrame#frame {{
        background: {BG_APP};
        border: none;
    }}
    QFrame#frame_2, QFrame#frame_5, QFrame#frame_17, QFrame#frame_18 {{
        background: {BG_PANEL};
        border: none;
        border-right: 1px solid {BORDER_SOFT};
    }}
    QFrame#frame_20 {{
        background: {BG_HERO};
        border: 1px solid {BORDER};
        border-radius: 14px;
    }}
    QFrame#frame_30 {{
        background: {BG_CARD};
        border: 1px solid {BORDER};
        border-radius: 12px;
    }}
    QFrame#frame_33 {{
        background: transparent;
        border: none;
    }}
    QLabel {{
        color: {TEXT_MUTED};
        background: transparent;
    }}
    QPushButton#runBtn {{
        background: {ACCENT};
        color: #041016;
        border: none;
        border-radius: 12px;
        font: 600 13pt "Microsoft YaHei UI";
        padding: 10px 18px;
        min-height: 42px;
    }}
    QPushButton#runBtn:hover {{ background: {ACCENT_HOVER}; }}
    QPushButton#runBtn:pressed {{ background: {ACCENT_PRESS}; }}
    QPushButton#runBtn:disabled {{
        background: #334155;
        color: #94A3B8;
    }}
    QPushButton#allStopBtn {{
        background: rgba(239, 68, 68, 0.16);
        color: {NG};
        border: 1px solid rgba(239, 68, 68, 0.45);
        border-radius: 10px;
        font: 600 11pt "Microsoft YaHei UI";
        padding: 8px 14px;
    }}
    QPushButton#allStopBtn:hover {{
        background: rgba(239, 68, 68, 0.28);
    }}
    QStackedWidget#stackedWidget_2 {{
        background: {BG_APP};
        border: none;
    }}
    QProgressBar#xxpKpiProgress {{
        background: {BORDER_SOFT};
        border: 1px solid {BORDER};
        border-radius: 6px;
        text-align: center;
        color: {TEXT};
        font: 9pt "Microsoft YaHei UI";
        max-height: 14px;
    }}
    QProgressBar#xxpKpiProgress::chunk {{
        background: {ACCENT};
        border-radius: 5px;
    }}
    """


def preview_overlay_stylesheet() -> str:
    return f"""
    QFrame#xxpPreviewOverlay {{
        background: rgba(11, 18, 32, 0.97);
        border: 1px solid {BORDER};
        border-radius: 14px;
    }}
    QFrame#xxpPreviewSplit {{
        background: {BG_CARD};
        border: 1px solid {BORDER};
        border-radius: 12px;
    }}
    QLabel#xxpPreviewTitle {{
        color: {TEXT};
        font: 600 13pt "Microsoft YaHei UI";
    }}
    QLabel#xxpPreviewHint {{
        color: {TEXT_MUTED};
        font: 9pt "Microsoft YaHei UI";
    }}
    QLabel#xxpPreviewStatusOK {{
        color: {OK};
        font: 700 12pt "Microsoft YaHei UI";
        padding: 4px 10px;
        background: rgba(34, 197, 94, 0.12);
        border-radius: 8px;
    }}
    QLabel#xxpPreviewStatusNG {{
        color: {NG};
        font: 700 12pt "Microsoft YaHei UI";
        padding: 4px 10px;
        background: rgba(239, 68, 68, 0.14);
        border-radius: 8px;
    }}
    QPushButton#xxpBackTrayBtn {{
        background: {ACCENT};
        color: #041016;
        border: none;
        border-radius: 10px;
        padding: 10px 20px;
        font: 600 11pt "Microsoft YaHei UI";
    }}
    QPushButton#xxpBackTrayBtn:hover {{ background: {ACCENT_HOVER}; }}
    QPushButton#xxpBackTrayBtn:pressed {{ background: {ACCENT_PRESS}; }}
    """


def install_window_controls(window: QWidget) -> Optional[QPushButton]:
    """Wire minimize / maximize / close; keep them in the top-right title bar."""
    min_btn = getattr(window, "pushButton_8", None)
    close_btn = getattr(window, "pushButton", None)
    layout = getattr(window, "horizontalLayout_5", None)
    if min_btn is None or close_btn is None:
        return None

    max_btn = getattr(window, "maxBtn", None)
    if max_btn is None:
        max_btn = QPushButton(window)
        max_btn.setObjectName("maxBtn")
        window.maxBtn = max_btn
        if layout is not None:
            idx = layout.indexOf(close_btn)
            if idx < 0:
                layout.addWidget(max_btn)
            else:
                layout.insertWidget(idx, max_btn)
        else:
            max_btn.setParent(window)
            max_btn.show()

    btn_side = 36
    icon_sz = 18
    for b, ic, tip, ss in (
        (min_btn, icon_minimize(32), "最小化", _WIN_BTN_SS),
        (max_btn, icon_maximize(32), "最大化", _WIN_BTN_SS),
        (close_btn, icon_close(32), "关闭", _CLOSE_BTN_SS),
    ):
        b.setIcon(ic)
        b.setIconSize(QSize(icon_sz, icon_sz))
        b.setStyleSheet(ss)
        b.setToolTip(tip)
        b.setCursor(Qt.PointingHandCursor)
        b.setFlat(True)
        b.setFixedSize(btn_side, btn_side)
        b.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        b.setText("")

    for b in (min_btn, max_btn, close_btn):
        try:
            b.clicked.disconnect()
        except TypeError:
            pass

    host = window

    def _minimize():
        host.showMinimized()

    def _toggle_max():
        app = QApplication.instance()
        screen = app.primaryScreen().availableGeometry() if app else None
        was_max = bool(getattr(host, "_xxp_is_max", False)) or host.isMaximized()
        if was_max:
            geo = getattr(host, "_xxp_normal_geo", None)
            host.showNormal()
            if geo is not None:
                host.setGeometry(geo)
            host._xxp_is_max = False
            max_btn.setIcon(icon_maximize(32, restore=False))
            max_btn.setIconSize(QSize(icon_sz, icon_sz))
            max_btn.setToolTip("最大化")
        else:
            host._xxp_normal_geo = host.geometry()
            if screen is not None:
                host.setGeometry(screen)
            try:
                host.showMaximized()
            except Exception:
                pass
            if screen is not None:
                host.setGeometry(screen)
            host._xxp_is_max = True
            max_btn.setIcon(icon_maximize(32, restore=True))
            max_btn.setIconSize(QSize(icon_sz, icon_sz))
            max_btn.setToolTip("还原")
        try:
            layout_window_chrome(host)
        except Exception:
            pass
        try:
            host.resize(host.width(), host.height())
        except Exception:
            pass

    def _close():
        host.close()

    min_btn.clicked.connect(_minimize)
    max_btn.clicked.connect(_toggle_max)
    close_btn.clicked.connect(_close)

    try:
        fix_title_bar_height(window)
        layout_window_chrome(window)
    except Exception as e:
        print(f"[UI] chrome layout: {e}")
    return max_btn


def layout_window_chrome(window: QWidget) -> None:
    """Re-assert title-bar height and raise −□✕ to the top-right after resize/max."""
    fix_title_bar_height(window, height=104)
    frame5 = getattr(window, "frame_5", None)
    min_btn = getattr(window, "pushButton_8", None)
    max_btn = getattr(window, "maxBtn", None)
    close_btn = getattr(window, "pushButton", None)
    for b in (min_btn, max_btn, close_btn):
        if b is None:
            continue
        try:
            b.show()
            b.raise_()
        except Exception:
            pass
    if frame5 is not None:
        try:
            frame5.show()
            frame5.raise_()
        except Exception:
            pass




def settings_page_stylesheet() -> str:
    return f"""
    QWidget {{
        background: {BG_APP};
        color: {TEXT};
        font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    }}
    QGroupBox {{
        background: {BG_CARD};
        border: 1px solid {BORDER};
        border-radius: 12px;
        margin-top: 14px;
        padding: 14px 12px 12px 12px;
        font: 11pt "Microsoft YaHei UI";
        font-weight: 600;
        color: {TEXT};
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        left: 12px;
        padding: 0 8px;
        color: {ACCENT};
    }}
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
        background: {BG_PANEL};
        color: {TEXT};
        border: 1px solid {BORDER};
        border-radius: 8px;
        padding: 6px 10px;
        min-height: 28px;
    }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
        border: 1px solid {ACCENT};
    }}
    QPushButton {{
        background: {BG_PANEL};
        color: {TEXT};
        border: 1px solid {BORDER};
        border-radius: 8px;
        padding: 7px 16px;
        min-height: 30px;
    }}
    QPushButton:hover {{
        background: {BORDER_SOFT};
        border-color: {ACCENT};
    }}
    QScrollArea {{
        border: none;
        background: transparent;
    }}
    QLabel {{
        color: {TEXT_MUTED};
    }}
    """


def force_maximize_frameless(window) -> None:
    app = QApplication.instance()
    if app is None:
        return
    screen = app.primaryScreen().availableGeometry()
    window._xxp_normal_geo = window.geometry()
    window.setMaximumSize(16777215, 16777215)
    try:
        window.setMinimumSize(960, 640)
    except Exception:
        pass
    window.show()
    window.setGeometry(screen)
    try:
        window.showMaximized()
    except Exception:
        pass
    window.setGeometry(screen)
    window._xxp_is_max = True
    max_btn = getattr(window, "maxBtn", None)
    if max_btn is not None:
        try:
            max_btn.setIcon(icon_maximize(32, restore=True))
            max_btn.setIconSize(QSize(18, 18))
            max_btn.setToolTip("还原")
        except Exception:
            pass
    try:
        layout_window_chrome(window)
    except Exception:
        pass


def _kpi_chip(title: str, value: str, color: str, parent: QWidget) -> QFrame:
    chip = QFrame(parent)
    chip.setObjectName("xxpKpiChip")
    chip.setStyleSheet(
        f"""
        QFrame#xxpKpiChip {{
            background: {BG_CARD};
            border: 1px solid {BORDER};
            border-radius: 8px;
            min-height: 44px;
            max-height: 48px;
        }}
        """
    )
    lay = QHBoxLayout(chip)
    lay.setContentsMargins(10, 6, 12, 6)
    lay.setSpacing(6)
    t = QLabel(title, chip)
    t.setStyleSheet(
        f'color: {TEXT_MUTED}; font: 8pt "Microsoft YaHei UI"; background: transparent;'
    )
    t.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
    t.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
    v = QLabel(value, chip)
    v.setObjectName("xxpKpiValue")
    v.setStyleSheet(
        f'color: {color}; font: 700 12pt "Microsoft YaHei UI"; background: transparent;'
    )
    v.setAlignment(Qt.AlignVCenter | Qt.AlignRight)
    v.setMinimumWidth(52)
    v.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
    lay.addWidget(t, 0)
    lay.addWidget(v, 0)
    chip.setFixedHeight(46)
    chip.setMinimumWidth(118)
    chip.setMaximumWidth(200)
    chip.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
    chip._value_label = v  # type: ignore[attr-defined]
    chip._title_label = t  # type: ignore[attr-defined]
    return chip


def install_kpi_strip(window: QWidget, host: Optional[QWidget] = None) -> QFrame:
    """Install Cognex/Omron-style KPI strip above the tray hero.

    Shows OK / NG / Progress / Batch. Stored on window as `_xxp_kpi`.
    """
    existing = getattr(window, "_xxp_kpi", None)
    if existing is not None:
        return existing

    host = host or getattr(window, "frame_20", None) or getattr(window, "frame", None) or window
    strip = QFrame(host)
    strip.setObjectName("xxpKpiStrip")
    strip.setStyleSheet(
        f"""
        QFrame#xxpKpiStrip {{
            background: {BG_PANEL};
            border: 1px solid {BORDER};
            border-radius: 12px;
        }}
        """
    )
    lay = QHBoxLayout(strip)
    lay.setContentsMargins(10, 8, 10, 8)
    lay.setSpacing(10)

    brand = QLabel("FOCtek AOI | SIL", strip)
    brand.setStyleSheet(
        f'color: {TEXT}; font: 600 11pt "Microsoft YaHei UI"; padding-right: 8px;'
    )
    lay.addWidget(brand, 0)

    chip_ok = _kpi_chip("OK", "0", OK, strip)
    chip_ng = _kpi_chip("NG", "0", NG, strip)
    chip_prog = _kpi_chip("进度", "0/0", ACCENT, strip)
    chip_batch = _kpi_chip("批次", "—", WARN, strip)
    chip_prog.setMinimumWidth(120)
    chip_batch.setMinimumWidth(110)
    for c in (chip_ok, chip_ng, chip_prog, chip_batch):
        lay.addWidget(c, 0)

    prog = QProgressBar(strip)
    prog.setObjectName("xxpKpiProgress")
    prog.setRange(0, 100)
    prog.setValue(0)
    prog.setTextVisible(True)
    prog.setFormat("%p%")
    prog.setMinimumWidth(100)
    prog.setMaximumHeight(16)
    lay.addWidget(prog, 1)

    hint = QLabel("点孔位同屏预览", strip)
    hint.setObjectName("xxpKpiHint")
    hint.setStyleSheet(f'color: {TEXT_MUTED}; font: 8pt "Microsoft YaHei UI"; background: transparent;')
    hint.setMinimumWidth(0)
    lay.addWidget(hint, 0)
    strip._hint = hint  # type: ignore[attr-defined]

    strip._chip_ok = chip_ok  # type: ignore[attr-defined]
    strip._chip_ng = chip_ng  # type: ignore[attr-defined]
    strip._chip_prog = chip_prog  # type: ignore[attr-defined]
    strip._chip_batch = chip_batch  # type: ignore[attr-defined]
    strip._progress = prog  # type: ignore[attr-defined]
    strip._host = host  # type: ignore[attr-defined]

    window._xxp_kpi = strip
    strip.show()
    strip.raise_()
    layout_kpi_strip(window)
    return strip


def layout_kpi_strip(window: QWidget) -> None:
    strip = getattr(window, "_xxp_kpi", None)
    if strip is None:
        return
    host = getattr(strip, "_host", None) or getattr(window, "frame_20", None)
    if host is None:
        return
    margin = 10
    h = 56
    w = max(240, host.width() - 2 * margin)
    strip.setFixedHeight(h)
    strip.setGeometry(margin, margin, w, h)
    # hide trailing hint when strip is narrow to avoid chip crush
    hint = getattr(strip, "_hint", None)
    if hint is not None:
        hint.setVisible(w >= 920)
    # batch chip can shrink text
    try:
        strip._chip_batch.setMaximumWidth(120 if w < 900 else (150 if w < 1200 else 180))
        strip._chip_prog.setMaximumWidth(130 if w < 900 else (160 if w < 1200 else 190))
    except Exception:
        pass
    strip.raise_()
    strip.updateGeometry()


def update_kpi_strip(
    window: QWidget,
    *,
    ok: Optional[int] = None,
    ng: Optional[int] = None,
    done: Optional[int] = None,
    total: Optional[int] = None,
    batch: Optional[str] = None,
) -> None:
    strip = getattr(window, "_xxp_kpi", None)
    if strip is None:
        return
    if ok is not None:
        strip._chip_ok._value_label.setText(str(ok))
    if ng is not None:
        strip._chip_ng._value_label.setText(str(ng))
    if done is not None and total is not None:
        strip._chip_prog._value_label.setText(f"{done}/{total}")
        pct = int(round(100.0 * done / total)) if total > 0 else 0
        strip._progress.setValue(max(0, min(100, pct)))
    elif done is not None:
        strip._chip_prog._value_label.setText(str(done))
    if batch is not None:
        strip._chip_batch._value_label.setText(str(batch)[:12]); strip._chip_batch._value_label.setToolTip(str(batch))


def polish_run_button(window: QWidget) -> None:
    btn = getattr(window, "runBtn", None)
    if btn is None:
        return
    try:
        btn.setIcon(icon_play(48))
        btn.setIconSize(QSize(22, 22))
        btn.setText("  开始检测")
        btn.setCursor(Qt.PointingHandCursor)
        btn.setToolTip("一键启动本盘检测（Cognex / Keyence 式主操作）")
    except Exception:
        pass


def apply_commercial_shell(window: QWidget, batch_name: str = "9.29") -> None:
    """One-shot: dark shell + KPI strip + run CTA. Safe to call after InitUI chrome."""
    try:
        window.setStyleSheet(main_shell_stylesheet())
    except Exception as e:
        print(f"[UI] main_shell_stylesheet: {e}")
    try:
        # Prefer applying on the outer frame so children inherit
        frame = getattr(window, "frame", None)
        if frame is not None:
            frame.setStyleSheet(main_shell_stylesheet())
    except Exception:
        pass
    try:
        polish_run_button(window)
    except Exception as e:
        print(f"[UI] polish_run_button: {e}")
    try:
        install_kpi_strip(window)
        total0 = 0
        try:
            import os as _os_t
            from pathlib import Path as _P
            root = _os_t.environ.get("XXP_OFFLINE_IMAGE_ROOT") or ""
            if root and _P(root).exists():
                import re as _re
                pos = set()
                for f in _P(root).glob("pos*_surface*_焦面.*"):
                    mm = _re.search(r"pos(\d+)", f.name, _re.I)
                    if mm:
                        pos.add(int(mm.group(1)))
                total0 = len(pos)
        except Exception:
            total0 = 0
        update_kpi_strip(window, ok=0, ng=0, done=0, total=total0, batch=batch_name)
    except Exception as e:
        print(f"[UI] install_kpi_strip: {e}")


def tray_well_stylesheet() -> str:
    return (
        f"QFrame#frame_30{{background: {BG_CARD}; border: 1px solid {BORDER}; "
        f"border-radius: 12px;}}"
    )


def polish_login_form(window: QWidget) -> None:
    """SIL login: dark industrial shell for chooser + admin form pages."""
    try:
        # Whole window backdrop
        try:
            window.setStyleSheet(
                f"QMainWindow, QWidget {{ background: {BG_APP}; color: {TEXT}; "
                f'font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif; }}'
            )
        except Exception:
            pass

        frame = getattr(window, "frame", None)
        if frame is not None:
            frame.setStyleSheet(
                f"""
                QFrame#frame {{
                    background: {BG_PANEL};
                    border: 1px solid {BORDER};
                    border-radius: 16px;
                }}
                """
            )

        # Flatten Designer white cards inside
        for fr in window.findChildren(QFrame):
            name = fr.objectName() or ""
            if name in ("frame",):
                continue
            ss = fr.styleSheet() or ""
            if "255, 255, 255" in ss or "rgb(255, 255, 255)" in ss or not ss:
                fr.setStyleSheet(
                    f"QFrame#{name} {{ background: {BG_CARD}; border: none; border-radius: 12px; }}"
                    if name else
                    f"background: {BG_CARD}; border: none; border-radius: 12px;"
                )

        # Titles / captions
        for lab in window.findChildren(QLabel):
            t = (lab.text() or "").strip()
            if not t:
                continue
            if "瑕疵检测" in t or "检测系统" in t:
                lab.setStyleSheet(
                    f'color: {TEXT}; font: 600 14pt "Microsoft YaHei UI"; background: transparent;'
                )
            elif "管理员登录" in t:
                lab.setStyleSheet(
                    'color: #E8EEF5; font: 600 16pt "Microsoft YaHei UI"; background: transparent; padding: 8px 4px;'
                )
                lab.setAutoFillBackground(False)
            elif ("账号" in t) or ("密码" in t) or ("用户" in t):
                lab.setStyleSheet(
                    f'color: {TEXT_MUTED}; font: 10pt "Microsoft YaHei UI"; background: transparent;'
                )
            elif ("错误" in t) or ("失败" in t):
                lab.setStyleSheet(
                    f'color: {NG}; font: 10pt "Microsoft YaHei UI"; background: transparent;'
                )
            else:
                # bump contrast for leftover Designer gray text
                lab.setStyleSheet(
                    f'color: {TEXT_MUTED}; font: 10pt "Microsoft YaHei UI"; background: transparent;'
                )

        # Chooser page buttons: pushButton_2 = user, pushButton_3 = go admin?
        # login.py: pushButton=AdminLogin submit, pushButton_2=UserLogin, pushButton_3=goto admin page
        for name, caption, primary in (
            ("pushButton_3", None, True),   # enter admin form
            ("pushButton_2", None, False),  # user login
            ("pushButton", "  登录", True),
        ):
            btn = getattr(window, name, None)
            if btn is None:
                continue
            if primary:
                btn.setStyleSheet(
                    f"""
                    QPushButton {{
                        background: {ACCENT};
                        color: #041016;
                        border: none;
                        border-radius: 12px;
                        font: 600 13pt "Microsoft YaHei UI";
                        padding: 12px 18px;
                        min-height: 44px;
                        text-align: center;
                    }}
                    QPushButton:hover {{ background: {ACCENT_HOVER}; }}
                    QPushButton:pressed {{ background: {ACCENT_PRESS}; }}
                    """
                )
            else:
                btn.setStyleSheet(
                    f"""
                    QPushButton {{
                        background: {BG_CARD};
                        color: {TEXT};
                        border: 1px solid {BORDER};
                        border-radius: 12px;
                        font: 600 12pt "Microsoft YaHei UI";
                        padding: 12px 18px;
                        min-height: 44px;
                    }}
                    QPushButton:hover {{
                        border: 1px solid {ACCENT};
                        background: rgba(14, 165, 160, 0.12);
                    }}
                    """
                )
            btn.setCursor(Qt.PointingHandCursor)
            try:
                btn.setFixedHeight(48)
            except Exception:
                pass
            if caption is not None:
                btn.setIcon(icon_play(40, "#041016"))
                btn.setIconSize(QSize(18, 18))
                btn.setText(caption)

        # Admin form fields
        for name in ("lineEdit", "lineEdit_2"):
            edit = getattr(window, name, None)
            if edit is None:
                continue
            edit.setStyleSheet(
                f"""
                QLineEdit {{
                    background: {BG_APP};
                    color: {TEXT};
                    border: 1px solid {BORDER};
                    border-radius: 10px;
                    padding: 8px 14px;
                    font: 12pt "Microsoft YaHei UI";
                    min-height: 36px;
                    max-height: 44px;
                    selection-background-color: {ACCENT};
                }}
                QLineEdit:focus {{
                    border: 1px solid {ACCENT};
                }}
                """
            )
            try:
                edit.setFixedHeight(42)
                edit.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
            except Exception:
                pass
            if name == "lineEdit":
                edit.setPlaceholderText("账号 admin")
            elif name == "lineEdit_2":
                edit.setPlaceholderText("密码")

        # Explicitly kill Designer white on stackedWidget + pages
        try:
            sw = getattr(window, 'stackedWidget', None)
            if sw is not None:
                sw.setStyleSheet(
                    f'QStackedWidget {{ background: {BG_PANEL}; border: none; '
                    f'border-top-right-radius: 16px; border-bottom-right-radius: 16px; }}'
                )
            for pname in ('page', 'page_2', 'page_3'):
                pg = getattr(window, pname, None)
                if pg is not None:
                    pg.setStyleSheet(f'background: {BG_PANEL};')
            f3 = getattr(window, 'frame_3', None)
            if f3 is not None:
                f3.setStyleSheet(f'QFrame#frame_3 {{ background: {BG_PANEL}; border: none; border-radius: 16px; }}')
        except Exception as _e_sw:
            print(f'[UI] login stacked dark: {_e_sw}')

        # SIL: land on admin form page for faster demo login
        try:
            sw = getattr(window, "stackedWidget", None)
            if sw is not None and sw.count() >= 2:
                sw.setCurrentIndex(1)
        except Exception:
            pass
        try:
            for w in window.findChildren(QWidget):
                ss = (w.styleSheet() or "").lower()
                if ("255, 255, 255" in ss) or ("#ffffff" in ss):
                    on = w.objectName() or ""
                    if isinstance(w, QLabel):
                        continue
                    if on in ("lineEdit", "lineEdit_2", "pushButton", "pushButton_2", "pushButton_3"):
                        continue
                    w.setStyleSheet(f"background: {BG_CARD}; border: none;")
        except Exception as _e_nuke:
            print(f"[UI] login white-nuke: {_e_nuke}")
    except Exception as e:
        print(f"[UI] polish_login_form: {e}")
