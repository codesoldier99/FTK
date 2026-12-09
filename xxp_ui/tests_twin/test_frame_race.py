"""三相机分组 / 两面配对的竞态（2026-12-09 修复）。

原问题（孪生全套测试时偶发）：某台相机第一帧 > 1.5 s 才到，Debug 补拍；Debug 按“到了 3 帧”分组，
旧帧 + 补拍帧凑成“同一台两帧、另一台缺帧”的一组，检测进程 KeyError 丢掉这一面，之后按到达顺序“两面配一片”，
整盘余下的片全部错位，最后卡在 144。

修复后：
  * Debug（window/frame_group.py）按相机身份凑组，补拍欠下的旧帧晚到时丢掉，仍不齐时发“采图失败”组；
  * 每组带 hole / surface，检测进程按它配对：重复的丢弃、缺的面判“采图失败”NG，后面的片照常对齐。

本文件：FrameGrouper 单测 + 孪生上定点注入“帧晚到 / 丢帧”跑工厂 Debug_UI 扫描 + 检测进程乱序输入。
"""
import os
import queue
import sys
import threading
import time

import cv2
import numpy as np
import pytest

from conftest import SCENE, WEIGHTS
from window.frame_group import FrameGrouper

CAM_BACK, CAM_FRONT, CAM_FOCU = "DA3827093", "DA3562117", "DA3562103"
CAMS = (CAM_BACK, CAM_FRONT, CAM_FOCU)


# --------------------------------------------------------------------------- FrameGrouper 单测

class _Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_grouper_needs_three_distinct_cameras():
    g = FrameGrouper(CAMS)
    g.begin()
    g.arm()
    assert g.offer(CAM_BACK, "b1") is None
    assert g.offer(CAM_BACK, "b2") is None          # 同一台重复到帧：不算凑齐（原来按计数会在这里发出残缺的一组）
    assert g.offer(CAM_FOCU, "f1") is None
    grp = g.offer(CAM_FRONT, "r1")
    assert grp == {CAM_BACK: "b2", CAM_FOCU: "f1", CAM_FRONT: "r1"}     # 重复的取最新
    assert not g.is_open


def test_grouper_drops_late_frame_owed_by_retake():
    clk = _Clock()
    g = FrameGrouper(CAMS, stale_ttl_s=3.0, clock=clk)
    g.begin({"hole": 2, "surface": 0})
    g.arm()                                          # 首拍：焦前帧迟迟不到
    g.offer(CAM_BACK, "b1"); g.offer(CAM_FOCU, "f1")
    clk.t = 1.5
    g.arm()                                          # 补拍
    g.offer(CAM_BACK, "b2"); g.offer(CAM_FOCU, "f2")
    clk.t = 2.0
    grp = g.offer(CAM_FRONT, "r_late")               # 首拍的焦前帧终于到了：同一位置，内容可用，这一面凑齐
    assert grp == {CAM_BACK: "b2", CAM_FOCU: "f2", CAM_FRONT: "r_late"}
    # 补拍触发的焦前帧随后才到：属于上一面，必须丢掉，不能混进下一面
    assert g.take_stale(CAM_FRONT) is True
    assert g.take_stale(CAM_FRONT) is False
    assert g.take_stale(CAM_BACK) is False
    g.begin({"hole": 2, "surface": 1})
    g.arm()
    for c in CAMS:
        assert not g.take_stale(c)
    assert g.offer(CAM_BACK, "b") is None and g.offer(CAM_FOCU, "f") is None
    assert g.offer(CAM_FRONT, "r") == {CAM_BACK: "b", CAM_FOCU: "f", CAM_FRONT: "r"}
    assert g.stats["stale_dropped"] == 1


def test_grouper_stale_expires_so_a_truly_lost_frame_does_not_poison_later_surfaces():
    clk = _Clock()
    g = FrameGrouper(CAMS, stale_ttl_s=3.0, clock=clk)
    g.begin()
    g.arm(); clk.t = 1.5; g.arm()
    g.offer(CAM_BACK, "b"); g.offer(CAM_FOCU, "f")
    assert g.fail() == [CAM_FRONT]                    # 两次都没到：缺焦前
    clk.t = 1.5 + 3.01                               # 欠的两帧过期（真丢了）
    g.begin(); g.arm()
    assert not g.take_stale(CAM_FRONT)
    assert g.offer(CAM_BACK, 1) is None and g.offer(CAM_FOCU, 2) is None
    assert g.offer(CAM_FRONT, 3) is not None


def test_grouper_ignores_frames_between_surfaces_and_unknown_cameras():
    g = FrameGrouper(CAMS)
    assert g.offer(CAM_BACK, "x") is None            # 没开面
    g.begin(); g.arm()
    assert g.offer("DA0000000", "x") is None
    assert g.stats["ignored"] == 2


# --------------------------------------------------------------------------- 孪生：工厂 Debug_UI 扫描 + 定点故障

N_HOLES = 3


def _scene(pos, surf, kind):
    return cv2.imdecode(np.fromfile(str(SCENE / f"pos{pos}_surface{surf}_{kind}.jpg"), np.uint8), cv2.IMREAD_GRAYSCALE)


@pytest.fixture(scope="module")
def faulty_scan(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("frame_race")
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    old_env = os.environ.get("XXP_FTKPIC_ROOT")
    os.environ["XXP_FTKPIC_ROOT"] = str(tmp / "ftkpic")
    from xxp_platform.sim_factory import world as W
    from xxp_platform.sim_factory.install import install_sim_hardware

    cfg = W.load_twin_config()
    cfg["time_scale"] = 1.0
    cfg["log_dir"] = str(tmp / "simlog")
    cfg["scene"]["dir"] = str(SCENE)
    cfg["focus_table"]["csv"] = str(tmp / "工装盘焦面2.csv")
    cfg["camera"]["faults"] = [
        # 第 2 孔上表面：焦前帧晚到 2 s（> 1.5 s 超时）→ Debug 补拍，晚到的旧帧和补拍帧都会到
        {"serial": CAM_FRONT, "hole": 2, "surface": 1, "kind": "delay", "ms": 2000, "count": 1},
        # 第 3 孔下表面：焦后连续两次丢帧（首拍 + 补拍）→ 这一面采图失败
        {"serial": CAM_BACK, "hole": 3, "surface": 2, "kind": "drop", "count": 2},
    ]
    if W._WORLD is not None:
        W._WORLD.close()
    W._WORLD = None
    world = install_sim_hardware(cfg=cfg)

    from PyQt5.QtWidgets import QApplication
    import window.debug_liubo_all as DL

    old_root = DL.FTKPIC_ROOT
    DL.FTKPIC_ROOT = str(tmp / "ftkpic")
    full = DL.getposxy
    DL.getposxy = lambda x, y: full(x, y)[:N_HOLES]
    app = QApplication.instance() or QApplication(sys.argv)
    dq, uq, iq = queue.Queue(), queue.Queue(), queue.Queue()
    cwd = os.getcwd()
    os.chdir(tmp)
    d = None
    try:
        d = DL.Debug_UI(dq, uq, iq, queue.Queue(), mode="mainUICall")
        t0 = time.time()
        while time.time() - t0 < 1.0:
            app.processEvents(); time.sleep(0.01)
        uq.put({"type": "Control", "func": "Scan"})
        msgs, t0 = [], time.time()
        while time.time() - t0 < 180 and len(msgs) < 2 * N_HOLES:
            app.processEvents()
            try:
                msgs.append(iq.get_nowait())
            except queue.Empty:
                time.sleep(0.005)
        t1 = time.time() + 3.0                       # 再等一会：晚到的旧帧不能再产生多余的组
        while time.time() < t1:
            app.processEvents()
            try:
                msgs.append(iq.get_nowait())
            except queue.Empty:
                time.sleep(0.01)
        yield {"msgs": msgs, "debug": d, "world": world}
    finally:
        os.chdir(cwd)
        DL.getposxy = full
        DL.FTKPIC_ROOT = old_root
        if old_env is None:
            os.environ.pop("XXP_FTKPIC_ROOT", None)
        else:
            os.environ["XXP_FTKPIC_ROOT"] = old_env
        world.cfg["camera"]["faults"] = []
        try:
            d.timer.stop(); d.cam.stop_all()
        except Exception:
            pass


@pytest.mark.debugui
@pytest.mark.scene
def test_scan_with_late_and_lost_frames_keeps_every_surface_aligned(faulty_scan):
    msgs = faulty_scan["msgs"]
    assert [(m["hole"], m["surface"]) for m in msgs] == [(h, s) for h in range(1, N_HOLES + 1) for s in (0, 1)], \
        "每孔两面各一组，不多不少（晚到的旧帧不能多出一组）"
    for m in msgs[:-1]:
        assert not m.get("capture_failed")
        h, s = m["hole"], m["surface"] + 1
        assert set(CAMS) <= set(m), (h, s)
        # 帧内容就是这一孔这一面（晚到的旧帧没有混进下一面）
        assert np.array_equal(m[CAM_FOCU]["frame"], _scene(h, s, "焦面")), (h, s)
        assert np.array_equal(m[CAM_BACK]["frame"], _scene(h, s, "焦后")), (h, s)
        assert np.array_equal(cv2.flip(m[CAM_FRONT]["frame"], 1), _scene(h, s, "焦前")), (h, s)
    last = msgs[-1]
    assert last["capture_failed"] and last["missing"] == [CAM_BACK]
    assert last["scan_id"] == msgs[0]["scan_id"]
    st = faulty_scan["debug"]._grouper.stats
    assert st["stale_dropped"] >= 1 and st["failed"] == 1


# --------------------------------------------------------------------------- 检测进程：按孔号 / 面号配对

class _NoStartThread(threading.Thread):
    def start(self):
        pass


@pytest.mark.scene
def test_processor_pairs_by_hole_and_reports_capture_failures(tmp_path, monkeypatch):
    if not WEIGHTS.exists():
        pytest.skip("没有模型权重")
    monkeypatch.setenv("XXP_RESULT_ROOT", str(tmp_path / "results"))
    monkeypatch.setenv("XXP_MODEL_KEY", "old")
    monkeypatch.setenv("XXP_MODEL_PATH", str(WEIGHTS))
    monkeypatch.setenv("XXP_CAMERA_QC", "0")
    import image_processor_updown as IPU
    qs = [queue.Queue() for _ in range(4)]
    orig = threading.Thread
    IPU.threading.Thread = _NoStartThread
    try:
        P = IPU.ImageProcessor(*qs)
    finally:
        IPU.threading.Thread = orig
    orig(target=P.getInfoFromDebug, daemon=True).start()

    def surf(hole, s, **extra):
        m = {"hole": hole, "surface": s, "scan_id": "scanX", "pos": 0}
        if not extra.get("capture_failed"):
            p = hole
            m.update({CAM_FOCU: {"frame": _scene(p, s + 1, "焦面"), "pic_path": str(tmp_path / f"{p}_{s}_f.bmp")},
                      CAM_FRONT: {"frame": cv2.flip(_scene(p, s + 1, "焦前"), 1), "pic_path": str(tmp_path / f"{p}_{s}_r.bmp")},
                      CAM_BACK: {"frame": _scene(p, s + 1, "焦后"), "pic_path": str(tmp_path / f"{p}_{s}_b.bmp")}})
        m.update(extra)
        return m

    P.Tray_id = 31
    seq = [surf(1, 0), surf(1, 1),
           surf(2, 0), surf(2, 1, capture_failed=True, missing=[CAM_BACK]),    # Debug 报采图失败
           surf(3, 1),                                                          # 第 3 孔第一面整组没来
           surf(3, 1),                                                          # 重复的一组
           surf(4, 0), surf(4, 1)]
    for m in seq:
        qs[0].put(m)
    res, t0 = [], time.time()
    while time.time() - t0 < 600 and len(res) < 4:
        try:
            r = qs[3].get(timeout=5)
        except queue.Empty:
            continue
        if isinstance(r, dict) and r.get("type") == "Sample_detection_result":
            res.append(r["sample_data"])
    assert [r["pos"] for r in res] == [1, 2, 3, 4], "片号按孔号对齐，缺面 / 重复都不让后面的片错位"
    fails = {r["pos"]: [f for f in r["quality_flags"] if "采图失败" in f] for r in res}
    assert not fails[1] and not fails[4]
    assert fails[2] == ["下表面采图失败（缺焦后，补拍后三台相机仍未到齐），需复检"]
    assert fails[3] and fails[3][0].startswith("上表面采图失败")
    assert res[1]["quality"] == 0 and res[2]["quality"] == 0
    for r in res:
        for k in ("surface_1", "surface_2"):
            assert os.path.exists(r["result_pic_path"][k])
    assert any(d["defection_type"] == "capture_failed" for d in res[1]["defections"])
    time.sleep(1.0)
    extra = []
    while not qs[3].empty():
        x = qs[3].get()
        if isinstance(x, dict) and x.get("type") == "Sample_detection_result":
            extra.append(x)
    assert not extra, "重复的一组不能多出一片"
