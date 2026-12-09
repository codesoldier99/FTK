"""设备调试窗口新界面（window/debug_skin.py，2026-12-09）在孪生硬件上的检查。

新界面只是把 debug.ui 的原控件重新布局：同一个对象、信号照旧。这里确认
  - 原控件被放进新布局并可见，未接功能的旧控件隐藏；
  - 顶部实时坐标（DRO）跟随控制器坐标；
  - 通过新布局里的按钮真的能让设备动作（绝对定位 X、Z +10 µm、光源）；
  - 三个相机视图在出图，图像等比缩放进视图；
  - 新界面加载失败时退回原界面。
"""
import os
import queue
import sys
import time

import pytest

from conftest import SCENE


@pytest.fixture(scope="module")
def dbg(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("dbgskin")
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from xxp_platform.sim_factory import world as W
    from xxp_platform.sim_factory.install import install_sim_hardware
    cfg = W.load_twin_config()
    cfg["time_scale"] = 0.1
    cfg["log_dir"] = str(tmp / "simlog")
    cfg["scene"]["dir"] = str(SCENE)
    if W._WORLD is not None:
        W._WORLD.close()
    W._WORLD = None
    install_sim_hardware(cfg=cfg)
    from PyQt5.QtWidgets import QApplication
    import window.debug_liubo_all as DL
    app = QApplication.instance() or QApplication(sys.argv)
    cwd = os.getcwd()
    os.chdir(tmp)
    d = DL.Debug_UI(queue.Queue(), queue.Queue(), queue.Queue(), queue.Queue(), mode="mainUICall")
    d.show()

    def pump(sec, until=None):
        t0 = time.time()
        while time.time() - t0 < sec:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(0.01)
        return until() if until else True

    d._pump = pump
    pump(1.5)
    yield d
    # Debug_UI.timer 是类属性（所有实例共用）：断开本实例，免得后面模块的计时器还在驱动这个窗口去触发相机
    try:
        d.timer.timeout.disconnect(d.update_status)
    except Exception:
        pass
    d.timer.stop()
    d._skin.timer.stop()
    try:
        d.cam.stop_all()
    except Exception:
        pass
    d.hide()
    os.chdir(cwd)


def test_skin_reuses_original_widgets(dbg):
    skin = getattr(dbg, "_skin", None)
    assert skin is not None, "新界面没有加载"
    root = dbg.centralWidget()
    assert root.objectName() == "dbgRoot"
    for n in ("btn_save_105", "btn_save_73", "pushButton_21", "pushButton_25", "pushButton_27",
              "doubleSpinBox_16", "spinBox", "pushButton_20", "label_9", "label_10", "label_8"):
        w = getattr(dbg, n)
        assert root.isAncestorOf(w) and not w.isHidden(), f"{n} 应在新界面里（未隐藏）"
        assert not skin._classic.isAncestorOf(w), f"{n} 还留在旧界面里"
    for n in ("pushButton_6", "pushButton_9", "btn_save_80", "spinBox_4", "label_14"):
        assert getattr(dbg, n).isHidden(), f"{n} 未接功能，应隐藏"
    assert dbg.doubleSpinBox_10.prefix() == "" and dbg.doubleSpinBox_10.suffix() == " mm"
    assert dbg._preview_div == 2


def test_dro_and_motion_through_new_layout(dbg):
    skin = dbg._skin
    assert skin.dro["X"].text() == f"{dbg.doubleSpinBox_100.value():+.4f}"
    target = dbg.doubleSpinBox_100.value() + 2.0
    dbg.doubleSpinBox_10.setValue(target)
    dbg.btn_save_105.click()
    ok = dbg._pump(20, lambda: abs(dbg.doubleSpinBox_100.value() - target) < 1e-3)
    assert ok, f"X 没有移动到 {target}（现在 {dbg.doubleSpinBox_100.value()}）"
    assert skin.dro["X"].text() == f"{target:+.4f}"
    assert "已执行" in skin.status_msg.text()

    z0 = dbg.doubleSpinBox_102.value()
    dbg.btn_save_77.click()
    assert dbg._pump(10, lambda: abs(dbg.doubleSpinBox_102.value() - (z0 + 0.01)) < 1e-4)
    assert skin.dro["Z"].text() == f"{z0 + 0.01:+.4f}"

    dbg.pushButton.click()                      # 15° 环光 开
    assert skin.light_lbl["15"].text() == "开"
    dbg._pump(1.0)                              # 设备灯每 0.5 s 刷新
    assert "15°开" in skin.chips["light"].text()


def test_camera_views_show_frames_fit_to_view(dbg):
    skin = dbg._skin
    assert dbg._pump(10, lambda: all(v.img.frames > 0 for v in skin.views)), "三个相机视图都应出图"
    for v in skin.views:
        pm = v.img.label.pixmap()
        assert pm is not None and not pm.isNull()
        dpr = pm.devicePixelRatio()
        lw, lh = v.img.label.width(), v.img.label.height()
        w, h = pm.width() / dpr, pm.height() / dpr
        assert w <= lw + 1 and h <= lh + 1, "图像应缩放进视图"
        assert w >= lw - 2 or h >= lh - 2, "图像应撑满视图的一边（等比缩放）"
    skin.views[2].cross.setChecked(True)
    assert skin.views[2].img.cross


def test_fallback_to_classic_when_skin_fails():
    from PyQt5.QtWidgets import QApplication, QLabel, QMainWindow
    from window.debug_skin import apply_debug_skin
    QApplication.instance() or QApplication(sys.argv)
    win = QMainWindow()
    old = QLabel("原界面")
    win.setCentralWidget(old)
    assert apply_debug_skin(win) is None          # 缺原控件 → 构建失败
    assert win.centralWidget() is old and old.text() == "原界面"
