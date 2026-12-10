# -*- coding: utf-8 -*-
"""工厂主界面（window/ui.py + ui/ftk.ui）的外观与自适应。

只改外观和尺寸，不动任何信号、对象名和业务逻辑：
  1. 自适应：中央控件加布局，主框架随窗口缩放；初始大小按屏幕可用区；右下角可拖动改大小；最大化后内容铺满。
  2. 工具栏与各页按钮换成 Tabler 矢量图标，尺寸按窗口自动调整。
  3. 字体统一为 Microsoft YaHei UI（替换 .ui 里的楷体 / 黑体 / Arial），字号整体收紧。
  4. 托盘 144 孔按托盘区域大小自动调整孔径。

入口 apply(win)；XXP_UI_THEME=0 关闭。每一步单独 try，失败只打日志。
"""
from __future__ import annotations

import re
from typing import Iterable, Optional, Tuple

from PyQt5.QtCore import QEvent, QObject, QSize, Qt, QTimer
from PyQt5.QtWidgets import (QApplication, QFrame, QLabel, QPushButton, QSizeGrip, QSizePolicy,
                             QVBoxLayout, QWidget)

from . import theme as T

DESIGN = (1200, 900)        # 初始窗口按此宽高比铺到屏幕可用区的 90%
MIN_SIZE = (760, 600)       # 最小窗口（1366×768 笔记本 100% 缩放可完整显示）
MAX_SCALE = 1.6             # 超大屏不再继续放大

# 工具栏：按钮对象名 → (标签对象名, 图标, 颜色)
TOOLBAR = (
    ("runBtn", "label_2", "player-play", T.SUCCESS),
    ("allStopBtn", "label_8", "player-stop", T.DANGER),
    ("recipeBtn", "label_recipe", "tag", T.PRIMARY),
    ("selfCheckBtn", "label_selfCheck", "clipboard-check", T.PRIMARY),
    ("adminBtn", "label_admin", "tool", T.PRIMARY),
    ("historyBtn", "label_9", "history", T.PRIMARY),
    ("setBtn_3", "label_13", "settings", T.PRIMARY),
    ("setBtn", "label_10", "camera-cog", T.PRIMARY),
    ("setBtn_4", "label_11", "apps", T.PRIMARY),
)
# 页面内按钮：对象名 → 图标
PAGE_ICONS = {
    "pushButton_174": "activity",       # 检测状态
    "backBtn_2": "arrow-left",
    "backBtn_3": "arrow-left",
    "backBtn_4": "arrow-left",
    "ConfigBtn": "chart-pie",           # 全盘统计
    "ConfigBtn_2": "chart-pie",
    "pushButton_10": "bell",            # 通知
    "LoginBtn": "login",
    "UnloginBtn": "logout",
}

_FONT_RE = re.compile(r'font\s*:\s*(\d+(?:\.\d+)?)pt\s*"([^"]*)"\s*;?')
_PT_MAP = {20: 15, 16: 12, 14: 12, 12: 11, 11: 10.5, 10: 10, 8: 9}

TOOL_BTN_QSS = f"""
QPushButton {{ border: none; border-radius: 8px; background: transparent; padding: 4px; }}
QPushButton:hover {{ background: {T.PRIMARY_SOFT}; }}
QPushButton:pressed {{ background: #CDE7E9; padding-top: 5px; }}
QPushButton:disabled {{ background: transparent; }}
"""
FLAT_BTN_QSS = f"""
QPushButton {{ border: none; border-radius: 6px; background: transparent; }}
QPushButton:hover {{ background: {T.PRIMARY_SOFT}; }}
QPushButton:pressed {{ background: #CDE7E9; }}
"""


def _log(msg: str) -> None:
    print(f"[UI 主题] {msg}")


def _step(name):
    def deco(fn):
        def run(*a, **k):
            try:
                return fn(*a, **k)
            except Exception as e:  # noqa: BLE001
                _log(f"{name} 跳过：{e}")
                return None
        return run
    return deco


def _fix_font_css(css: str, family: str) -> str:
    def rep(m):
        pt = float(m.group(1))
        new = _PT_MAP.get(int(pt), pt)
        return f'font: {new:g}pt "{family}";'
    return _FONT_RE.sub(rep, css)


def toolbar_label_qss(family: str, pt: float) -> str:
    return f'font: {pt:g}pt "{family}"; color: {T.TEXT};'


# ---------------------------------------------------------------- 1. 自适应布局
@_step("自适应布局")
def make_responsive(ui: QWidget) -> None:
    cw = ui.centralWidget()
    frame = getattr(ui, "frame", None)
    if cw is None or frame is None:
        return
    if cw.layout() is None:
        lay = QVBoxLayout(cw)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(frame)
    frame.setMinimumSize(*MIN_SIZE)
    frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
    ui.setMinimumSize(*MIN_SIZE)
    ui.setMaximumSize(16777215, 16777215)
    # 无边框窗口：右下角放一个拖动改大小的手柄
    if getattr(ui, "_xxp_grip", None) is None:
        grip = QSizeGrip(frame)
        grip.setToolTip("拖动改变窗口大小")
        grip.setFixedSize(16, 16)
        ui._xxp_grip = grip
        _GripKeeper(frame, grip)


class _GripKeeper(QObject):
    def __init__(self, host: QWidget, grip: QSizeGrip):
        super().__init__(host)
        self.host, self.grip = host, grip
        host.installEventFilter(self)
        self._place()

    def _place(self):
        self.grip.move(self.host.width() - self.grip.width() - 4, self.host.height() - self.grip.height() - 4)
        self.grip.raise_()

    def eventFilter(self, obj, ev):
        if obj is self.host and ev.type() == QEvent.Resize:
            self._place()
        return False


def initial_geometry(screen_rect) -> Tuple[int, int, int, int]:
    w, h = T.fit_window_size(DESIGN, MIN_SIZE, screen_rect, fill=0.9)
    w = min(w, int(DESIGN[0] * MAX_SCALE))
    h = min(h, int(DESIGN[1] * MAX_SCALE))
    x = screen_rect.x() + (screen_rect.width() - w) // 2
    y = screen_rect.y() + (screen_rect.height() - h) // 2
    return x, y, w, h


@_step("初始窗口大小")
def place_window(ui: QWidget) -> None:
    scr = ui.screen() if hasattr(ui, "screen") and ui.screen() else QApplication.primaryScreen()
    if scr is None:
        return
    ui.setGeometry(*initial_geometry(scr.availableGeometry()))


def _col(widgets, stretch_at=None, align=Qt.AlignHCenter, spacing=10) -> QVBoxLayout:
    v = QVBoxLayout()
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(spacing)
    for i, w in enumerate(widgets):
        if w is None:
            v.addStretch(1)
        else:
            v.addWidget(w, 0, align)
    return v


def _hbox(host: QWidget, margins=(8, 6, 8, 6), spacing=12):
    from PyQt5.QtWidgets import QHBoxLayout
    h = QHBoxLayout(host)
    h.setContentsMargins(*margins)
    h.setSpacing(spacing)
    return h


@_step("页面布局")
def layout_pages(ui: QWidget) -> None:
    """ftk.ui 里几页是绝对坐标摆放，这里加布局（只重新摆放，控件对象不变）。"""
    g = lambda n: getattr(ui, n, None)  # noqa: E731
    # 首页：左（检测状态） | 托盘（伸展） | 右（全盘统计 … 盘编号）
    f20 = g("frame_20")
    if f20 is not None and f20.layout() is None:
        if g("frame_31") is not None and not g("frame_31").children():
            g("frame_31").hide()                   # 空的装饰框，绝对定位时会压住托盘
        h = _hbox(f20)
        h.addLayout(_col([g("frame_33"), None]))
        h.addWidget(g("frame_30"), 1)
        g("plateNum").setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        g("plateNum").setWordWrap(True)
        h.addLayout(_col([g("frame_86"), None, g("plateNum")]))
    # 单片结果页：结果图区原为固定 480×480，改为随窗口伸展（ImageViewer 在 resizeEvent 里自动 fitInView）
    f45, f43, f36 = g("frame_45"), g("frame_43"), g("frame_36")
    if f45 is not None and f43 is not None and f36 is not None:
        f45.setMinimumSize(360, 360)
        f45.setMaximumSize(16777215, 16777215)
        f45.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        f43.setMaximumHeight(56)
        lay = f36.layout()
        if lay is not None:
            lay.setStretch(0, 0)
            lay.setStretch(1, 1)
    # 单片结果页右下的缺陷图例（绝对坐标，小窗口时被裁掉）：加布局
    f82 = g("frame_82")
    if f82 is not None and f82.layout() is None and g("frame_85") is not None and g("frame_83") is not None:
        h = _hbox(f82, margins=(4, 4, 4, 4))
        h.addWidget(g("frame_85"), 0, Qt.AlignTop)
        g("frame_83").setFixedSize(g("frame_83").size())     # 内部圆形示意图是绝对坐标，保持原尺寸
        h.addWidget(g("frame_83"), 0, Qt.AlignTop)
        h.addStretch(1)
    # 全盘统计页：左（返回 + 信息） | 两张统计图（伸展）
    f35 = g("frame_35")
    if f35 is not None and f35.layout() is None:
        h = _hbox(f35)
        h.addLayout(_col([g("backBtn_3"), g("frame_87"), None], align=Qt.AlignLeft))
        h.addWidget(g("frame_145"), 1)
    # 历史托盘页：左（返回 + 历史记录） | 托盘（伸展） | 右（日期信息、全盘统计）
    p7 = g("page_7")
    if p7 is not None and p7.layout() is None:
        h = _hbox(p7)
        h.addLayout(_col([g("frame_143"), None]))
        h.addWidget(g("frame_38"), 1)
        h.addLayout(_col([g("frame_14"), g("frame_144"), None]))
    # 管理员登录页：登录框居中
    pg = g("page")
    sw4 = g("stackedWidget_4")
    if pg is not None and pg.layout() is None and sw4 is not None:
        from PyQt5.QtWidgets import QGridLayout
        gl = QGridLayout(pg)
        sw4.setFixedSize(sw4.size())
        gl.addWidget(sw4, 0, 0, Qt.AlignCenter)


@_step("工具栏对齐")
def align_toolbar(ui: QWidget, icon_side: int) -> None:
    """每个工具栏块：图标在上、文字在下，各块高度一致。"""
    for btn_name, lab_name, *_ in TOOLBAR:
        btn, lab = getattr(ui, btn_name, None), getattr(ui, lab_name, None)
        if btn is None or lab is None:
            continue
        fr = btn.parentWidget()
        lay = fr.layout() if fr is not None else None
        if lay is None:
            continue
        lay.setContentsMargins(2, 6, 2, 4)
        lay.setSpacing(2)
        btn.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        btn.setFixedHeight(icon_side + 12)
        lab.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        lab.setFixedHeight(lab.fontMetrics().height() + 6)
        lay.setAlignment(btn, Qt.AlignHCenter | Qt.AlignBottom)
        lay.setAlignment(lab, Qt.AlignHCenter | Qt.AlignTop)
        fr.setMinimumHeight(0)
        fr.setFixedHeight(icon_side + 12 + lab.height() + 14)
        fr.setSizePolicy(fr.sizePolicy().horizontalPolicy(), QSizePolicy.Fixed)
    bar = getattr(ui, "frame_3", None)
    if bar is not None:
        h = icon_side + 12 + 28 + 18
        bar.setMinimumHeight(h)
        bar.setMaximumHeight(h)
        for n in ("frame_4", "frame_5"):
            f = getattr(ui, n, None)
            if f is not None:
                f.setMinimumHeight(0)
                f.setMaximumHeight(h)


# ---------------------------------------------------------------- 2. 图标
TOOL_ICON = 30              # 工具栏图标边长（逻辑像素，Qt 高 DPI 缩放会按屏幕换算成物理像素）


def _tool_icon_size(ui: QWidget) -> int:
    return TOOL_ICON


@_step("工具栏")
def style_toolbar(ui: QWidget, family: str) -> None:
    sz = _tool_icon_size(ui)
    for btn_name, lab_name, ic, color in TOOLBAR:
        btn = getattr(ui, btn_name, None)
        if btn is None:
            continue
        if T.has_icon(ic):
            btn.setIcon(T.icon(ic, color))
        btn.setIconSize(QSize(sz, sz))
        btn.setStyleSheet(TOOL_BTN_QSS)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setMinimumSize(sz + 14, sz + 10)
        lab = getattr(ui, lab_name, None)
        if lab is not None:
            lab.setStyleSheet(toolbar_label_qss(family, 10.5))
            lab.setAlignment(Qt.AlignHCenter | Qt.AlignTop)


@_step("窗口按钮")
def style_window_controls(ui: QWidget) -> None:
    for name, ic, color in (("pushButton_8", "minus", T.TEXT_MUTED), ("maxBtn", "square", T.TEXT_MUTED),
                            ("pushButton", "x", T.DANGER)):
        b = getattr(ui, name, None)
        if b is not None and T.has_icon(ic):
            b.setIcon(T.icon(ic, color))
            b.setIconSize(QSize(16, 16))


@_step("页面图标")
def style_page_icons(ui: QWidget) -> None:
    for name, ic in PAGE_ICONS.items():
        b = getattr(ui, name, None)
        if b is None or not T.has_icon(ic):
            continue
        b.setIcon(T.icon(ic, T.PRIMARY))
        cur = b.iconSize()
        side = max(20, min(40, cur.height() if cur.height() > 0 else 28))
        if name in ("LoginBtn", "UnloginBtn"):
            side = 26
        elif name.startswith("backBtn"):
            side = 26
        b.setIconSize(QSize(side, side))
        if name not in ("LoginBtn", "UnloginBtn"):
            css = b.styleSheet()
            if "border:none" in css.replace(" ", "") and "hover" not in css:
                b.setStyleSheet(css + FLAT_BTN_QSS)


# ---------------------------------------------------------------- 3. 字体
@_step("字体")
def unify_fonts(root: QWidget, family: str, skip: Iterable[QWidget] = ()) -> int:
    """把 .ui 里写死的楷体 / 黑体 / Arial 换成统一字体，字号收紧。返回改动的控件数。"""
    skip_ids = {id(w) for w in skip}
    n = 0
    for w in [root] + root.findChildren(QWidget):
        if id(w) in skip_ids:
            continue
        css = w.styleSheet()
        if css and "pt" in css and "font" in css:
            new = _fix_font_css(css, family)
            if new != css:
                w.setStyleSheet(new)
                n += 1
    return n


# ---------------------------------------------------------------- 4. 托盘孔径
class TrayFitter(QObject):
    """托盘区域尺寸变化时按 12×12 格子重算孔径（Buttons.apply_fit_size）。"""

    def __init__(self, host: QWidget, buttons_obj):
        super().__init__(host)
        self.host, self.buttons = host, buttons_obj
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self.fit)
        host.installEventFilter(self)
        self.fit()

    def fit(self):
        w, h = self.host.width(), self.host.height()
        if w < 50 or h < 50:
            return
        cell = min(w / 12.0, h / 12.0)
        size = int(cell * 0.80)
        if size != getattr(self.buttons, "size", None):
            self.buttons.apply_fit_size(size)

    def eventFilter(self, obj, ev):
        if obj is self.host and ev.type() == QEvent.Resize:
            self._timer.start()
        return False


def _buttons_obj(frame: Optional[QWidget]):
    if frame is None:
        return None
    from .Button import Buttons
    found = frame.findChildren(Buttons)
    return found[0] if found else None


@_step("托盘孔径")
def fit_trays(win) -> None:
    ui = win.ui
    for host_name in ("frame_30", "frame_38"):
        host = getattr(ui, host_name, None)
        b = _buttons_obj(host)
        if b is not None and hasattr(b, "apply_fit_size") and not hasattr(host, "_xxp_fitter"):
            host._xxp_fitter = TrayFitter(host, b)


# ---------------------------------------------------------------- 登录窗
def _btn_qss(name: str, family: str, primary: bool) -> str:
    if primary:
        bg, fg, hov, bd = T.PRIMARY, "white", T.PRIMARY_DARK, T.PRIMARY
    else:
        bg, fg, hov, bd = T.SURFACE, T.PRIMARY, T.PRIMARY_SOFT, T.PRIMARY
    hover_fg = "white" if primary else T.PRIMARY_DARK
    return (f'#{name} {{ border: 1px solid {bd}; border-radius: 10px; background: {bg}; color: {fg};'
            f' font: 13pt "{family}"; padding: 6px 12px; }}'
            f'#{name}:hover {{ background: {hov}; color: {hover_fg}; }}'
            f'#{name}:pressed {{ padding-top: 8px; }}')


def apply_login(login) -> bool:
    """工厂登录窗（ui/login.ui）：统一字体、矢量图标、输入框样式，管理员页加“返回”。SIL 登录窗不调用。"""
    if not T.enabled():
        return False
    ui = login.ui
    T.apply_app_theme()
    family = T.ui_font_family()

    @_step("登录窗")
    def run():
        ui.label_2.setStyleSheet(f'font: bold 17pt "{family}"; color: {T.TEXT};')
        ui.label_2.setAlignment(Qt.AlignCenter)
        ui.label.setStyleSheet(f'font: 15pt "{family}"; color: {T.TEXT};')
        ui.label.setAlignment(Qt.AlignCenter)
        ui.label_3.setStyleSheet(f'font: 11pt "{family}"; color: {T.DANGER};')
        ui.label_3.setAlignment(Qt.AlignCenter)
        for name, ic, primary in (("pushButton_2", "user", True), ("pushButton_3", "user-shield", False),
                                  ("pushButton", "login", True)):
            b = getattr(ui, name)
            b.setStyleSheet(_btn_qss(name, family, primary))
            b.setIcon(T.icon(ic, "white" if primary else T.PRIMARY))
            b.setIconSize(QSize(26, 26))
            b.setCursor(Qt.PointingHandCursor)
            b.setText(b.text().strip())
        edit_qss = (f'QLineEdit {{ border: 1px solid {T.BORDER}; border-radius: 10px; padding: 0 14px;'
                    f' font: 13pt "{family}"; color: {T.TEXT}; background: {T.SURFACE}; }}'
                    f'QLineEdit:focus {{ border: 2px solid {T.PRIMARY}; }}')
        for e, ph in ((ui.lineEdit, "用户名"), (ui.lineEdit_2, "密码")):
            e.setStyleSheet(edit_qss)
            e.setPlaceholderText(ph)
        ui.hideSetBtn.setIcon(T.icon("x", T.TEXT_MUTED, active=T.DANGER))
        ui.hideSetBtn.setIconSize(QSize(20, 20))
        ui.hideSetBtn.setStyleSheet(FLAT_BTN_QSS)
        ui.hideSetBtn.setToolTip("关闭")
        ui.hideSetBtn.setCursor(Qt.PointingHandCursor)
        if getattr(ui, "loginBackBtn", None) is None:
            page = ui.stackedWidget.widget(1)
            back = QPushButton("返回", page)
            back.setObjectName("loginBackBtn")
            back.setIcon(T.icon("arrow-left", T.PRIMARY))
            back.setIconSize(QSize(18, 18))
            back.setStyleSheet(FLAT_BTN_QSS + f'QPushButton {{ font: 11pt "{family}"; color: {T.PRIMARY}; padding: 4px 8px; }}')
            back.setCursor(Qt.PointingHandCursor)
            back.setToolTip("回到登录方式选择")
            back.adjustSize()
            back.move(4, 8)
            back.clicked.connect(lambda: (ui.stackedWidget.setCurrentIndex(0), ui.label_3.hide()))
            back.show()
            ui.loginBackBtn = back
    run()
    return True


# ---------------------------------------------------------------- 入口
def apply(win) -> bool:
    """在 MyWindow.InitUI 末尾调用。返回是否应用了主题。"""
    if not T.enabled():
        return False
    ui = win.ui
    T.apply_app_theme()
    family = T.ui_font_family()
    make_responsive(ui)
    place_window(ui)
    unify_fonts(ui, family)
    style_toolbar(ui, family)
    style_window_controls(ui)
    style_page_icons(ui)
    fit_trays(win)
    layout_pages(ui)
    align_toolbar(ui, TOOL_ICON)
    # 料号标签：_refresh_recipe_label 会在旧样式上追加字号，这里换成新样式基准
    if getattr(ui, "label_recipe", None) is not None:
        win._recipe_lab_style = toolbar_label_qss(family, 10.5)
        try:
            win._refresh_recipe_label()
        except Exception as e:  # noqa: BLE001
            _log(f"料号标签刷新跳过：{e}")
    return True
