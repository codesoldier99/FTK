"""工厂原版 window.debug_liubo_all.Debug_UI 在仿真硬件上跑扫描（UI 发 Control/Scan → botton_focus → xy_scan1_thread）。

为了快，只扫前 N 个孔：把 Debug_UI 用的 getposxy 截短（扫描代码本身不改）。

必须用真实时间（time_scale=1）：工厂 Debug_UI 按“到了几帧”分组（camera_save_index >= 3），拍完 A 面不等帧到齐就
换 Z 拍 B 面。若 A 面某帧在 B 面 camera_save=4 之后才被 GUI 线程处理，它会把 camera_save 清零，B 面的帧被丢掉，
之后整盘错组。时间压缩到 0.05 时 Z 换面只要 ~20 ms，必然触发；工厂真实 Z 换面 ~0.43 s，余量靠 GUI 线程处理速度。
"""
import csv
import os
import queue
import sys
import time

import cv2
import numpy as np
import pytest

from conftest import ROOT, SCENE

pytestmark = [pytest.mark.debugui, pytest.mark.scene]

N_HOLES = 3


def _scene(pos, surf, kind):
    return cv2.imdecode(np.fromfile(str(SCENE / f"pos{pos}_surface{surf}_{kind}.jpg"), np.uint8), cv2.IMREAD_GRAYSCALE)


@pytest.fixture(scope="module")
def scan(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("twin_scan")
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["XXP_FTKPIC_ROOT"] = str(tmp / "ftkpic")
    from xxp_platform.sim_factory import world as W
    from xxp_platform.sim_factory.install import install_sim_hardware

    cfg = W.load_twin_config()
    cfg["time_scale"] = 1.0
    cfg["log_dir"] = str(tmp / "simlog")
    cfg["scene"]["dir"] = str(SCENE)
    cfg["focus_table"]["csv"] = str(tmp / "工装盘焦面2.csv")
    if W._WORLD is not None:
        W._WORLD.close()
    W._WORLD = None
    world = install_sim_hardware(cfg=cfg)

    from PyQt5.QtWidgets import QApplication
    import window.debug_liubo_all as DL
    DL.FTKPIC_ROOT = os.environ["XXP_FTKPIC_ROOT"]   # 模块可能已被别的测试先导入（导入时读一次）

    full = DL.getposxy
    DL.getposxy = lambda x, y: full(x, y)[:N_HOLES]
    app = QApplication.instance() or QApplication(sys.argv)
    debug_ui_q, ui_debug_q, debug_image_q, image_debug_q = (queue.Queue() for _ in range(4))
    cwd = os.getcwd()
    os.chdir(tmp)                                   # 工厂代码往当前目录写 frame.jpg
    try:
        d = DL.Debug_UI(debug_ui_q, ui_debug_q, debug_image_q, image_debug_q, mode="mainUICall")
        t0 = time.time()
        while time.time() - t0 < 1.0:               # 定时器跑起来、相机打开、参考曝光稳定
            app.processEvents()
            time.sleep(0.01)
        hw = []
        while not debug_ui_q.empty():
            hw.append(debug_ui_q.get())
        tid0 = world.trigger_count                  # 之前的是空闲实时预览触发（update_status 定时器）
        ui_debug_q.put({"type": "Control", "func": "Scan"})    # 与工厂界面 runBtnClicked 发的消息相同
        msgs = []
        t0 = time.time()
        while time.time() - t0 < 120 and len(msgs) < 2 * N_HOLES:
            app.processEvents()
            try:
                msgs.append(debug_image_q.get_nowait())
            except queue.Empty:
                time.sleep(0.005)
        t_end = time.time() + 0.5
        while time.time() < t_end:
            app.processEvents()
            time.sleep(0.01)
        yield {"world": world, "debug": d, "msgs": msgs, "hw": hw, "tmp": tmp, "tid0": tid0}
    finally:
        os.chdir(cwd)
        try:
            d.timer.stop()
            d.cam.stop_all()
        except Exception:
            pass
        DL.getposxy = full


def test_scan_sends_two_surfaces_per_hole_with_three_cameras(scan):
    msgs = scan["msgs"]
    assert any(m.get("type") == "hardware_info" for m in scan["hw"]), "工厂 Init_hardware 应报告硬件初始化完成"
    assert len(msgs) == 2 * N_HOLES
    for k, m in enumerate(msgs):
        assert {"DA3827093", "DA3562117", "DA3562103", "result_pic_path", "pos"} <= set(m)
        assert m["pos"] == k + 1                     # 工厂 Debug_UI 的 pos 按“面”计数
        for sn in ("DA3827093", "DA3562117", "DA3562103"):
            assert m[sn]["frame"].shape == (2048, 2048) and os.path.exists(m[sn]["pic_path"])


def test_frames_equal_recorded_scene_at_nominal_pose(scan):
    for k, m in enumerate(scan["msgs"]):
        hole, surf = k // 2 + 1, k % 2 + 1          # 工厂顺序：每孔先上表面(A 列)再下表面(B 列)
        assert np.array_equal(m["DA3562103"]["frame"], _scene(hole, surf, "焦面")), (hole, surf)
        assert np.array_equal(m["DA3827093"]["frame"], _scene(hole, surf, "焦后")), (hole, surf)
        # Debug_UI 送给检测进程的焦前帧是相机原始方向（检测进程再翻转）
        assert np.array_equal(cv2.flip(m["DA3562117"]["frame"], 1), _scene(hole, surf, "焦前")), (hole, surf)


def test_trigger_log_has_exact_poses(scan):
    w = scan["world"]
    rows = list(csv.DictReader(open(w.log_dir / "triggers.csv", encoding="utf-8-sig")))
    scan_rows = [r for r in rows if r["hole"] and r["cams"] == "3" and int(r["tid"]) > scan["tid0"]]
    got = sorted({(int(r["hole"]), int(r["surface"])) for r in scan_rows})
    assert got == [(h, s) for h in range(1, N_HOLES + 1) for s in (1, 2)]
    fh = w.focus_heights()
    for r in scan_rows:
        h, s = int(r["hole"]), int(r["surface"])
        assert abs(float(r["dx_mm"])) < 1e-6 and abs(float(r["dy_mm"])) < 1e-6
        assert float(r["z_mm"]) == pytest.approx(fh[h - 1][s - 1], abs=1e-6)
        assert float(r["motion_blur_px"]) == 0.0      # 工厂流程等轴停稳才触发


def test_exposure_race_is_recorded(scan):
    """工厂 Init_hardware 在相机线程打开句柄前就设曝光 → MV_E_HANDLE 不生效；之后 CameraWorker.run 设 3000 us。"""
    w = scan["world"]
    ev = list(csv.DictReader(open(w.log_dir / "events.csv", encoding="utf-8-sig")))
    rejected = [e for e in ev if e["event"] == "set_rejected" and "ExposureTime" in e["detail"]]
    exps = {sn: c.exposure_us for sn, c in w.cameras.items()}
    if rejected:
        assert set(exps.values()) == {3000.0}
    else:                                            # 句柄先打开了：Init_hardware 的设置生效
        assert exps == {"DA3827093": 40000.0, "DA3562117": 20000.0, "DA3562103": 7000.0}


def test_snake_scan_files_saved_like_factory(scan):
    root = scan["tmp"] / "ftkpic" / "snakescan"
    runs = list(root.iterdir())
    assert len(runs) == 1
    for sub in ("焦后", "焦前", "焦面"):
        assert len(list((runs[0] / sub).glob("*.bmp"))) == 2 * N_HOLES
