"""停止按钮（2026-12-07 修复）：主界面点“停止”不再闪退；Debug 进程的扫描线程在下一个孔前停下。"""
import multiprocessing
import os
import queue
import sys
import time

import pytest

from conftest import ROOT, SCENE, mysql_up

pytestmark = [pytest.mark.debugui, pytest.mark.scene]


def test_scan_stops_after_stop_message(tmp_path):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["XXP_FTKPIC_ROOT"] = str(tmp_path / "ftkpic")
    from xxp_platform.sim_factory import world as W
    from xxp_platform.sim_factory.install import install_sim_hardware

    cfg = W.load_twin_config()
    cfg["time_scale"] = 1.0
    cfg["log_dir"] = str(tmp_path / "simlog")
    cfg["scene"]["dir"] = str(SCENE)
    cfg["focus_table"]["csv"] = str(tmp_path / "工装盘焦面2.csv")
    if W._WORLD is not None:
        W._WORLD.close()
    W._WORLD = None
    world = install_sim_hardware(cfg=cfg)

    from PyQt5.QtWidgets import QApplication
    import window.debug_liubo_all as DL
    DL.FTKPIC_ROOT = os.environ["XXP_FTKPIC_ROOT"]   # 模块可能已被别的测试先导入（导入时读一次）
    app = QApplication.instance() or QApplication(sys.argv)
    dq, uq, iq, _ = (queue.Queue() for _ in range(4))
    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        d = DL.Debug_UI(dq, uq, iq, queue.Queue(), mode="mainUICall")
        t0 = time.time()
        while time.time() - t0 < 1.0:
            app.processEvents(); time.sleep(0.01)
        uq.put({"type": "Control", "func": "Scan"})
        faces, stopped, t0 = 0, None, time.time()
        while time.time() - t0 < 60 and stopped is None:
            app.processEvents()
            while not iq.empty():
                iq.get(); faces += 1
                if faces == 2:
                    uq.put({"type": "Control", "func": "Stop"})     # 与主界面 stop() 发的消息相同
            while not dq.empty():
                m = dq.get()
                if m.get("type") == "error" and "扫描已停止" in str(m.get("data")):
                    stopped = m["data"]
            time.sleep(0.005)
        assert stopped, "60 秒内扫描没有停下"
        trig = world.trigger_count
        t1 = time.time()
        while time.time() - t1 < 1.0:
            app.processEvents(); time.sleep(0.01)
        assert d.thread_xy_scan1.is_alive() is False
        assert faces <= 6 and world.trigger_count - trig <= 3      # 停下后不再继续扫（空闲预览触发不计）
    finally:
        os.chdir(cwd)
        try:
            d.timer.stop(); d.cam.stop_all()
        except Exception:
            pass


def test_main_window_stop_button_does_not_crash():
    if not mysql_up():
        pytest.skip("本机没有 MySQL")
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PyQt5.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv)
    from window.login import Login
    qs = [queue.Queue() for _ in range(4)]
    errors = []
    old = sys.excepthook
    sys.excepthook = lambda *a: errors.append(a)
    try:
        login = Login(qs[0], qs[1], qs[2], qs[3], multiprocessing.Event())
        login.UserLogin()
        login.main_window.ui.allStopBtn.click()
        app.processEvents()
    finally:
        sys.excepthook = old
    assert not errors, errors
    assert qs[0].get_nowait() == {"type": "Control", "func": "Stop"}
