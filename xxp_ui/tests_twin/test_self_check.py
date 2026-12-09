"""开盘前一键自检（2026-12-07）：

- 判定逻辑（Algorithm/self_check.py）：合成数据，无需硬件
- 工厂 Debug_UI 在孪生上真跑自检：正常 → 可以开始；光源不亮 / 相机掉线 / 托盘偏移 → 不通过
- 主界面：有“自检”按钮；自检不通过时“运行”不发扫描指令
"""
import csv
import multiprocessing
import os
import queue
import sys
import time

import numpy as np
import pytest

from conftest import CENTERED_SCENE, ROOT, SCENE, mysql_up

from Algorithm import self_check as SC


def _rec(off=(5, 41), margins=(-4, -10, -17), p99=(110, 68, 85), sat=(0.0, 0.0, 0.0)):
    r = {"missing": [], "mean": {}, "R": 980.0, "off_x": off[0], "off_y": off[1]}
    for c, m, p, s in zip(("back", "focus", "front"), margins, p99, sat):
        r[f"margin_{c}"], r[f"p99_{c}"], r[f"sat_{c}"] = m, p, s
    return r


EXP_OK = {SC.CAM_BACK: 3000.0, SC.CAM_FRONT: 3000.0, SC.CAM_FOCU: 3000.0}


def _names(rep, level):
    return {it["name"] for it in rep["items"] if it["level"] == level}


def test_typical_machine_state_is_warning_not_fail():
    """第 7–9 轮实测的典型状态（焦前切边约 17 px、托盘偏 41 px）：预警，允许开始检测。"""
    rep = SC.evaluate({h: _rec() for h in SC.SELF_CHECK_HOLES}, EXP_OK)
    assert rep["level"] == SC.WARN and rep["ok"]
    assert {"焦前切边", "托盘位置"} <= _names(rep, SC.WARN)


def test_clean_state_passes():
    rep = SC.evaluate({h: _rec(off=(2, 3), margins=(20, 25, 18)) for h in SC.SELF_CHECK_HOLES}, EXP_OK)
    assert rep["level"] == SC.PASS and rep["ok"]


@pytest.mark.parametrize("kw,name", [
    ({"p99": (8, 5, 6)}, "焦面亮度"),
    ({"sat": (0.0, 0.2, 0.0)}, "焦面亮度"),
    ({"margins": (-60, -70, -80)}, "焦前切边"),
    ({"off": (150, 20)}, "托盘位置"),
])
def test_gross_faults_fail(kw, name):
    rep = SC.evaluate({h: _rec(**kw) for h in SC.SELF_CHECK_HOLES}, EXP_OK)
    assert rep["level"] == SC.FAIL and not rep["ok"]
    assert name in _names(rep, SC.FAIL)


def test_missing_camera_and_no_piece_fail():
    recs = {h: _rec() for h in SC.SELF_CHECK_HOLES}
    recs[66] = {"missing": ["焦前"], "mean": {}}
    rep = SC.evaluate(recs, EXP_OK)
    assert "相机出图" in _names(rep, SC.FAIL)
    recs = {h: {"missing": [], "mean": {"焦面": 2.0}, "error": "未找到元件(no_disk)"} for h in SC.SELF_CHECK_HOLES}
    rep = SC.evaluate(recs, EXP_OK)
    assert "找到元件" in _names(rep, SC.FAIL) and "光源" in rep["text"] + str(rep["items"])


def test_exposure_mismatch_is_warning(monkeypatch):
    monkeypatch.setenv("XXP_SC_EXPOSURE_US", "40000,20000,7000")
    rep = SC.evaluate({h: _rec(off=(2, 3), margins=(20, 25, 18)) for h in SC.SELF_CHECK_HOLES}, EXP_OK)
    assert rep["level"] == SC.WARN and {"焦后曝光", "焦前曝光", "焦面曝光"} <= _names(rep, SC.WARN)


# --------------------------------------------------------------------------- 孪生上真跑

@pytest.fixture(scope="module")
def debug(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("selfcheck")
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["XXP_FTKPIC_ROOT"] = str(tmp / "ftkpic")
    from xxp_platform.sim_factory import world as W
    from xxp_platform.sim_factory.install import install_sim_hardware
    cfg = W.load_twin_config()
    cfg["time_scale"] = 1.0
    cfg["log_dir"] = str(tmp / "simlog")
    cfg["scene"]["dir"] = str(CENTERED_SCENE)      # 元件居中的场景（见 conftest）
    cfg["focus_table"]["csv"] = str(tmp / "工装盘焦面2.csv")
    if W._WORLD is not None:
        W._WORLD.close()
    W._WORLD = None
    world = install_sim_hardware(cfg=cfg)
    from PyQt5.QtWidgets import QApplication
    import window.debug_liubo_all as DL
    DL.FTKPIC_ROOT = str(tmp / "ftkpic")
    app = QApplication.instance() or QApplication(sys.argv)
    dq, uq, iq = queue.Queue(), queue.Queue(), queue.Queue()
    cwd = os.getcwd()
    os.chdir(tmp)
    d = DL.Debug_UI(dq, uq, iq, queue.Queue(), mode="mainUICall")
    t0 = time.time()
    while time.time() - t0 < 1.0:
        app.processEvents(); time.sleep(0.01)

    def run():
        while not dq.empty():
            dq.get()
        tid0 = world.trigger_count
        uq.put({"type": "Control", "func": "SelfCheck"})
        t0, progress = time.time(), []
        while time.time() - t0 < 120:
            app.processEvents()
            while not dq.empty():
                m = dq.get()
                if m.get("type") == "self_check_progress":
                    progress.append(m["data"])
                if m.get("type") == "self_check":
                    return m["data"], tid0, progress
            time.sleep(0.005)
        raise AssertionError("120 秒内没有收到自检结果")

    yield {"world": world, "run": run, "debug": d, "app": app}
    os.chdir(cwd)
    try:
        d.timer.stop(); d.cam.stop_all()
    except Exception:
        pass


@pytest.mark.debugui
@pytest.mark.scene
def test_self_check_on_twin_normal(debug):
    rep, tid0, progress = debug["run"]()
    assert rep["ok"], rep["text"]
    assert rep["level"] in (SC.PASS, SC.WARN)
    assert "找到元件" in _names(rep, SC.PASS) and "相机出图" in _names(rep, SC.PASS)
    assert len(progress) >= 4
    assert os.path.exists(os.path.join(rep["report_dir"], "自检报告.md"))
    assert len([f for f in os.listdir(rep["report_dir"]) if f.endswith(".jpg")]) == 15
    w = debug["world"]
    rows = [r for r in csv.DictReader(open(w.log_dir / "triggers.csv", encoding="utf-8-sig"))
            if int(r["tid"]) > tid0 and r["hole"]]
    assert sorted({int(r["hole"]) for r in rows}) == list(SC.SELF_CHECK_HOLES)
    assert {r["surface"] for r in rows} == {"1"}                       # 上表面焦面高度
    # 除中心孔的两次平台方向标定（X、Y 各 +0.03 mm）外，都拍在孔中心
    cal = [r for r in rows if abs(float(r["dx_mm"])) + abs(float(r["dy_mm"])) > 1e-6]
    assert sorted((r["hole"], round(float(r["dx_mm"]), 4), round(float(r["dy_mm"]), 4)) for r in cal) ==         [("66", 0.0, 0.03), ("66", 0.03, 0.0)]
    names = _names(rep, SC.PASS) | _names(rep, SC.WARN)
    assert "平台方向标定" in names and "焦前相机对中" in names and "焦后相机配准" in names
    assert debug["debug"].timestatus is True                            # 空闲预览已恢复


@pytest.mark.debugui
@pytest.mark.scene
@pytest.mark.parametrize("fault,expect", [
    ("light", {"找到元件", "焦后亮度", "焦面亮度", "焦前亮度"}),
    ("offline", {"相机出图"}),
    ("offset", {"托盘位置", "找到元件", "焦面切边", "焦后切边", "焦前切边"}),
])
def test_self_check_on_twin_faults(debug, fault, expect):
    w = debug["world"]
    try:
        if fault == "light":
            w.cfg["light"]["fault"] = True
        elif fault == "offline":
            w.cfg["camera"]["offline"] = [SC.CAM_FOCU]
        else:
            w.cfg["tray"]["offset_mm"] = [0.0, 0.5]            # 0.5 mm ≈ 250 px
        rep, _, _ = debug["run"]()
    finally:
        w.cfg["light"]["fault"] = False
        w.cfg["camera"]["offline"] = []
        w.cfg["tray"]["offset_mm"] = [0.0, 0.0]
    assert rep["level"] == SC.FAIL and not rep["ok"], rep["text"]
    assert _names(rep, SC.FAIL) & expect, rep["items"]


# --------------------------------------------------------------------------- 主界面

@pytest.mark.mysql
def test_main_window_self_check_button_and_gate():
    if not mysql_up():
        pytest.skip("本机没有 MySQL")
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["XXP_SELF_CHECK_DIALOG"] = "0"
    from PyQt5.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv)
    cwd = os.getcwd()
    os.chdir(ROOT)                                   # 工厂界面按相对路径加载 ui/
    try:
        from window.login import Login
        qs = [queue.Queue() for _ in range(4)]
        login = Login(qs[0], qs[1], qs[2], qs[3], multiprocessing.Event())
        login.UserLogin()
    finally:
        os.chdir(cwd)
    mw = login.main_window
    assert mw.ui.selfCheckBtn.isVisible() or mw.ui.selfCheckBtn.parentWidget() is not None
    assert mw.ui.label_selfCheck.text() == "自检"

    mw.ui.selfCheckBtn.click()
    assert qs[0].get_nowait() == {"type": "Control", "func": "SelfCheck"}
    assert not mw.ui.runBtn.isEnabled()

    fail = SC.evaluate({h: _rec(off=(150, 20)) for h in SC.SELF_CHECK_HOLES}, EXP_OK)
    mw.getInfoFromDebug({"type": "self_check", "data": fail})
    assert mw.ui.runBtn.isEnabled()
    mw.runBtnClicked()
    assert qs[0].empty(), "自检不通过时不应发扫描指令"

    ok = SC.evaluate({h: _rec() for h in SC.SELF_CHECK_HOLES}, EXP_OK)     # 预警也允许开始
    mw.getInfoFromDebug({"type": "self_check", "data": ok})
    mw.runBtnClicked()
    assert qs[0].get_nowait() == {"type": "Control", "func": "Scan"}
