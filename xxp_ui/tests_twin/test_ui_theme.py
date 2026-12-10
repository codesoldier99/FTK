"""界面主题：矢量图标、初始窗口大小、主窗口在不同尺寸下不被截断、关闭开关可回退旧界面。"""
import multiprocessing
import os
import queue
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QPoint, QRect, QSize  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

_APP = []


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication(sys.argv)
    _APP.append(a)
    return a


def test_all_referenced_icons_exist_and_render(app):
    from window import theme as T, main_theme as M
    names = {ic for _, _, ic, _ in M.TOOLBAR} | set(M.PAGE_ICONS.values()) | {"minus", "square", "x"}
    missing = [n for n in names if not T.has_icon(n)]
    assert not missing, missing
    assert (T.ICON_DIR / "LICENSE").exists()
    for n in names:
        ic = T.icon(n, "#0E7C86")
        for side in (16, 48, 160):                       # 任意尺寸都由 SVG 实时渲染
            img = ic.pixmap(QSize(side, side)).toImage()
            assert img.width() == side
            painted = sum(img.pixelColor(x, y).alpha() > 0 for x in range(0, side, max(1, side // 16))
                          for y in range(0, side, max(1, side // 16)))
            assert painted > 0, (n, side)


def test_disabled_icon_is_grey_and_missing_icon_is_empty(app):
    from window import theme as T
    from PyQt5.QtGui import QIcon
    ic = T.icon("player-play", "#16A34A")
    on = ic.pixmap(QSize(64, 64), QIcon.Normal).toImage()
    off = ic.pixmap(QSize(64, 64), QIcon.Disabled).toImage()

    def colour(img):
        for y in range(64):
            for x in range(64):
                c = img.pixelColor(x, y)
                if c.alpha() > 200:
                    return c.name()
    assert colour(on) == "#16a34a" and colour(off) == T.DISABLED.lower()
    assert T.icon("no-such-icon").isNull()


@pytest.mark.parametrize("avail", [(1366, 728), (1280, 690), (1536, 912), (1920, 1040), (2560, 1400), (3840, 2120)])
def test_initial_geometry_fits_every_screen(avail):
    from window import main_theme as M
    r = QRect(0, 0, *avail)
    x, y, w, h = M.initial_geometry(r)
    assert 0 <= x and 0 <= y and x + w <= avail[0] and y + h <= avail[1]
    assert w >= min(M.MIN_SIZE[0], avail[0]) and h >= min(M.MIN_SIZE[1], avail[1])
    assert w <= M.DESIGN[0] * M.MAX_SCALE and h <= M.DESIGN[1] * M.MAX_SCALE


def _mysql_up():
    try:
        sys.path.insert(0, "tools")
        import sil_mysql
        return sil_mysql.port_open()
    except Exception:
        return False


def _visible_inside(w, top):
    """控件可见部分完全落在顶层窗口内。"""
    p = w.mapTo(top, QPoint(0, 0))
    return p.x() >= 0 and p.y() >= 0 and p.x() + w.width() <= top.width() + 1 and p.y() + w.height() <= top.height() + 1


@pytest.fixture(scope="module")
def main_window(app):
    if not _mysql_up():
        pytest.skip("本机没有 MySQL")
    from window.login import Login
    qs = [queue.Queue() for _ in range(4)]
    login = Login(qs[0], qs[1], qs[2], qs[3], multiprocessing.Event())
    login.UserLogin()
    app.processEvents()
    return login.main_window


@pytest.mark.parametrize("size", [(760, 600), (1000, 760), (1440, 1000)])
def test_main_window_scales_without_clipping(app, main_window, size):
    ui = main_window.ui
    ui.resize(*size)
    for _ in range(5):
        app.processEvents()
    assert (ui.width(), ui.height()) == size
    assert ui.frame.width() == size[0] and ui.frame.height() == size[1], "主框架应铺满窗口"
    for name in ("runBtn", "allStopBtn", "recipeBtn", "historyBtn", "label_2", "label_8", "info", "label_5"):
        w = getattr(ui, name)
        if w.isVisibleTo(ui):
            assert _visible_inside(w, ui), (name, size)
    holes = main_window.detect_button.buttons if hasattr(main_window.detect_button, "buttons") else []
    if holes:
        side = holes[0].width()
        tray = ui.frame_30
        assert side >= 12 and side * 12 <= max(tray.width(), tray.height()) + 1
        assert all(_visible_inside(b, ui) for b in holes[:: 13])


def test_debug2_removed_and_toolbar_uses_svg_icons(app, main_window):
    ui = main_window.ui
    assert ui.frame_15.isVisibleTo(ui) and ui.label_11.text() == "工具", "原调试2位置改为工具箱"
    from window.theme import SvgIconEngine  # noqa: F401
    assert not ui.runBtn.icon().isNull() and ui.runBtn.iconSize().width() <= 40
    assert "楷体" not in ui.label_2.styleSheet() and "楷体" not in ui.pushButton_3.styleSheet()


def test_theme_switch_off_keeps_classic(monkeypatch):
    monkeypatch.setenv("XXP_UI_THEME", "0")
    from window import main_theme as M

    class _W:
        ui = None
    assert M.apply(_W()) is False
