"""拍摄位置补偿与每盘一个结果目录（2026-12-09）。

- Algorithm/scan_comp.py：平台方向标定 J、三相机折中目标点、由整盘记录求每孔补偿、保存 / 撤销（合成数据）
- 检测进程：每盘一个结果目录；换盘（扫描编号变化）时从第 1 片重新编号；补偿量写进相机质量记录
- 工厂 Debug_UI 在孪生上：自检自动标定平台方向；注入托盘偏移 → 扫描 → 生成补偿 → 再扫描，元件落到目标点
- 主界面：“补偿”按钮
"""
import csv
import json
import multiprocessing
import os
import queue
import sys
import threading
import time

import cv2
import numpy as np
import pytest

from conftest import ROOT, SCENE, WEIGHTS, mysql_up

from Algorithm import scan_comp as S
from Algorithm import self_check as SC
from window.control.getposxy import getposxy

HOLES = list(getposxy(0.0, 0.0))


# --------------------------------------------------------------------------- 纯算法

def _rot(deg, scale=727.0, mirror=False):
    a = np.radians(deg)
    R = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]]) * scale
    return R @ np.diag([1, -1]) if mirror else R


@pytest.mark.parametrize("J", [_rot(0), _rot(90), _rot(180, mirror=True), _rot(-3.0, 500)])
def test_jacobian_from_moves_recovers_direction(J):
    o0 = np.array([44.5, 19.5])
    d = S.CAL_STEP_MM
    Jm, msg = S.jacobian_from_moves(o0, o0 + J[:, 0] * d, o0 + J[:, 1] * d, d, d)
    assert Jm is not None, msg
    assert np.allclose(Jm, J, atol=1e-6)


@pytest.mark.scene
@pytest.mark.parametrize("d", [(15.0, 0.0), (0.0, -21.8), (22.4, -7.3)])
def test_image_shift_is_subpixel(d):
    """标定用整幅焦面图相位相关测平移：误差 < 0.3 px（拟合元件圆心约 1~2 px，15~22 px 的标定步长不够用）。"""
    a = cv2.imdecode(np.fromfile(str(SCENE / "pos66_surface1_焦面.jpg"), np.uint8), cv2.IMREAD_GRAYSCALE)
    b = cv2.warpAffine(a, np.float32([[1, 0, d[0]], [0, 1, d[1]]]), a.shape[::-1], borderValue=6)
    sx, sy, resp = S.image_shift(a, b)
    assert abs(sx - d[0]) < 0.3 and abs(sy - d[1]) < 0.3 and resp > 0.5


def test_jacobian_rejects_bad_moves():
    o0 = np.array([0.0, 0.0])
    assert S.jacobian_from_moves(o0, o0, o0 + [0, 20], 0.03, 0.03)[0] is None       # X 没动
    assert S.jacobian_from_moves(o0, o0 + [2, 0], o0 + [0, 2], 0.03, 0.03)[0] is None   # 倍率不对


def _qc_from_truth(raw, J, applied=None, drop=()):
    applied = np.zeros_like(raw) if applied is None else applied
    off = raw + applied @ np.asarray(J).T
    return {p + 1: {"off_x": off[p, 0], "off_y": off[p, 1], "comp_dx_mm": applied[p, 0], "comp_dy_mm": applied[p, 1]}
            for p in range(len(raw)) if p + 1 not in drop}


def _truth(seed=0):
    rng = np.random.default_rng(seed)
    xy = np.asarray(HOLES)
    raw = np.c_[44.5 + 0.48 * xy[:, 0] + 11 * (xy[:, 0] > 30), 19.5 - 0.5 * xy[:, 1]] + rng.normal(0, 8, (len(xy), 2))
    return raw


@pytest.mark.parametrize("J", [_rot(0), _rot(90, mirror=True), _rot(-21.6, 700)])
def test_build_hole_mode_puts_every_piece_on_target(J):
    raw = _truth()
    c = S.build(_qc_from_truth(raw, J), J, HOLES, Hs=None, target="focus")
    comp = np.array([c["holes"][str(p + 1)] for p in range(len(raw))])
    assert np.allclose(raw + comp @ J.T, 0, atol=0.1)
    assert c["mode"] == "hole" and c["n_measured"] == 144


def test_build_is_incremental_over_applied_comp():
    """第二次生成时，记录里已有补偿：结果应与从原始偏移直接算的一样（不会叠加两次）。"""
    J = _rot(30)
    raw = _truth(1)
    c1 = S.build(_qc_from_truth(raw, J), J, HOLES, target="focus")
    applied = np.array([c1["holes"][str(p + 1)] for p in range(len(raw))])
    c2 = S.build(_qc_from_truth(raw, J, applied), J, HOLES, target="focus")
    assert all(np.allclose(c1["holes"][k], c2["holes"][k], atol=2e-4) for k in c1["holes"])


def test_missing_holes_filled_by_model_and_model_mode():
    J = _rot(0)
    raw = _truth(2)
    c = S.build(_qc_from_truth(raw, J, drop={5, 77}), J, HOLES, target="focus")
    assert c["n_measured"] == 142 and set(c["holes"]) == {str(i) for i in range(1, 145)}
    cm = S.build(_qc_from_truth(raw, J), J, HOLES, target="focus", mode="model")
    comp = np.array([cm["holes"][str(p + 1)] for p in range(len(raw))])
    assert np.std(raw + comp @ J.T, 0).max() < 10           # 只剩逐孔噪声（σ=8）


def test_holes_with_bad_radius_fit_use_model():
    """轮廓拟合失败（半径偏离中位 > 30 px）的孔中心不可信：不用它的测量值，按整盘模型补。"""
    J = _rot(0)
    raw = _truth(3)
    qc = _qc_from_truth(raw, J)
    for p, r in qc.items():
        r["R"] = 979.0 + (p % 7)
    qc[13]["off_x"] += 70
    qc[13]["R"] = 932.0
    c = S.build(qc, J, HOLES, target="focus")
    assert c["suspect_holes"] == [13] and c["n_measured"] == 143
    comp13 = np.array(c["holes"]["13"])
    assert np.abs(raw[12] + comp13 @ J.T).max() < 30          # 模型补的：只差该孔自身的随机偏差
    assert "孔 13" in S.summary_text(c)


def test_build_refuses_absurd_compensation():
    J = _rot(0)
    with pytest.raises(ValueError, match="超过上限"):
        S.build(_qc_from_truth(_truth() + 400, J), J, HOLES, target="focus")


def test_minimax_target_balances_three_cameras():
    """焦前相机视场中心偏 (−30, +55) px：对准焦面中心时焦前余量为负；折中点让三台相机余量相同且为正。"""
    H3 = np.array([[1, 0, -30.0], [0, 1, 55.0], [0, 0, 1]])
    H1 = np.array([[1, 0, 12.0], [0, 1, 19.0], [0, 0, 1]])
    Hs = [H1, np.eye(3), H3]
    t, m = S.minimax_target(Hs)
    _, m0, _ = S.target_point(Hs, "focus")
    assert m0["front"] < 0 < min(m.values())
    assert max(m.values()) - min(m.values()) < 3


def test_save_undo_cycle(tmp_path):
    root = str(tmp_path)
    J = _rot(0)
    c1 = S.build(_qc_from_truth(_truth(), J), J, HOLES, target="focus")
    S.save_comp(root, c1)
    assert S.load_comp(root)["time"] == c1["time"]
    c2 = dict(c1, time="second")
    S.save_comp(root, c2)
    assert S.load_comp(root)["time"] == "second"
    assert "恢复上一版" in S.undo_comp(root)
    assert S.load_comp(root)["time"] == c1["time"]
    assert "不再加" in S.undo_comp(root)
    assert S.load_comp(root) is None
    assert S.apply(HOLES[:3], None) == HOLES[:3]


def test_apply_does_not_round_to_01mm():
    comp = {"holes": {"1": [0.0613, -0.0275]}}
    (x, y), = S.apply([(-12.3, -27.3)], comp)
    assert (x, y) == (-12.2387, -27.3275)


# --------------------------------------------------------------------------- 检测进程：每盘一个目录

class _NoStartThread(threading.Thread):
    def start(self):
        pass


def _scene(pos, surf, kind):
    return cv2.imdecode(np.fromfile(str(SCENE / f"pos{pos}_surface{surf}_{kind}.jpg"), np.uint8), cv2.IMREAD_GRAYSCALE)


@pytest.mark.scene
def test_processor_one_result_dir_per_tray(tmp_path, monkeypatch):
    if not WEIGHTS.exists():
        pytest.skip("没有模型权重")
    monkeypatch.setenv("XXP_RESULT_ROOT", str(tmp_path / "results"))
    monkeypatch.setenv("XXP_MODEL_KEY", "old")
    monkeypatch.setenv("XXP_MODEL_PATH", str(WEIGHTS))
    import image_processor_updown as IPU
    qs = [queue.Queue() for _ in range(4)]
    orig = threading.Thread
    IPU.threading.Thread = _NoStartThread
    try:
        P = IPU.ImageProcessor(*qs)
    finally:
        IPU.threading.Thread = orig
    orig(target=P.getInfoFromDebug, daemon=True).start()
    if P._camera_qc_pool is not None:                 # 构造时线程被替换成不启动的，这里补上相机质量后台线程
        orig(target=P._camera_qc_pool._run, daemon=True).start()

    def feed(scan_id, pos, comp=None):
        for surf in (1, 2):
            m = {"DA3562103": {"frame": _scene(pos, surf, "焦面"), "pic_path": str(tmp_path / f"{scan_id}_{pos}_{surf}_f.bmp")},
                 "DA3562117": {"frame": cv2.flip(_scene(pos, surf, "焦前"), 1), "pic_path": str(tmp_path / f"{scan_id}_{pos}_{surf}_r.bmp")},
                 "DA3827093": {"frame": _scene(pos, surf, "焦后"), "pic_path": str(tmp_path / f"{scan_id}_{pos}_{surf}_b.bmp")},
                 "scan_id": scan_id}
            if comp:
                m["scan_comp_mm"] = comp
            qs[0].put(m)
        t0 = time.time()
        while time.time() - t0 < 300:
            r = qs[3].get(timeout=300)
            if isinstance(r, dict) and r.get("type") == "Sample_detection_result":
                return r["sample_data"]
        raise AssertionError("没有收到检测结果")

    P.Tray_id = 21
    a1 = feed("scanA", 1, comp=(0.0123, -0.0456))
    a2 = feed("scanA", 2)
    dir_a = P.tray_result_dir
    P.Tray_id = 22                      # 主界面点“运行”时发来新盘号
    b1 = feed("scanB", 1)              # 上一盘只扫了 2 片就开始新的一盘（例如中途停止）
    dir_b = P.tray_result_dir
    assert (a1["pos"], a2["pos"], b1["pos"]) == (1, 2, 1), "新的一盘应从第 1 片重新编号"
    assert dir_a != dir_b
    assert os.path.basename(dir_a).startswith("tray21_") and os.path.basename(dir_b).startswith("tray22_")
    assert a1["result_pic_path"]["surface_1"].startswith(dir_a) and b1["result_pic_path"]["surface_1"].startswith(dir_b)
    assert os.path.exists(a1["result_pic_path"]["surface_1"]) and os.path.exists(b1["result_pic_path"]["surface_1"])
    for d in (dir_a, dir_b):
        assert os.path.exists(os.path.join(d, "融合结果", "pre_fusion_images", "pos1_surface1_焦面.jpg"))
    P._camera_qc_pool.submit(lambda: None).result(timeout=60)
    rows = list(csv.DictReader(open(os.path.join(dir_a, "相机质量", "逐位置.csv"), encoding="utf-8-sig")))
    by = {int(r["pos"]): r for r in rows}
    assert float(by[1]["comp_dx_mm"]) == 0.0123 and float(by[1]["comp_dy_mm"]) == -0.0456
    assert by[2]["comp_dx_mm"] == ""
    assert os.path.exists(os.path.join(dir_a, "相机质量", "汇总.md")), "换盘时上一盘的相机质量汇总应写出"


# --------------------------------------------------------------------------- 工厂 Debug_UI 在孪生上

N_SCAN = 14            # 第 1 行 12 孔 + 第 2 行 2 孔：含左右区块间隔和换行


@pytest.fixture(scope="module")
def twin(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("scancomp")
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
    if W._WORLD is not None:
        W._WORLD.close()
    W._WORLD = None
    world = install_sim_hardware(cfg=cfg)
    from PyQt5.QtWidgets import QApplication
    import window.debug_liubo_all as DL
    old_root = DL.FTKPIC_ROOT
    DL.FTKPIC_ROOT = str(tmp / "ftkpic")
    full = DL.getposxy
    app = QApplication.instance() or QApplication(sys.argv)
    dq, uq, iq = queue.Queue(), queue.Queue(), queue.Queue()
    cwd = os.getcwd()
    os.chdir(tmp)
    d = DL.Debug_UI(dq, uq, iq, queue.Queue(), mode="mainUICall")
    t0 = time.time()
    while time.time() - t0 < 1.0:
        app.processEvents(); time.sleep(0.01)

    def wait(mtype, timeout=180):
        t0 = time.time()
        while time.time() - t0 < timeout:
            app.processEvents()
            while not dq.empty():
                m = dq.get()
                if m.get("type") == mtype:
                    return m["data"]
            time.sleep(0.005)
        raise AssertionError(f"{timeout} 秒内没有收到 {mtype}")

    def scan(n=N_SCAN):
        DL.getposxy = lambda x, y: full(x, y)[:n]
        try:
            while not iq.empty():
                iq.get()
            uq.put({"type": "Control", "func": "Scan"})
            msgs, t0 = [], time.time()
            while time.time() - t0 < 300 and len(msgs) < 2 * n:
                app.processEvents()
                try:
                    msgs.append(iq.get_nowait())
                except queue.Empty:
                    time.sleep(0.005)
            t1 = time.time() + 0.5
            while time.time() < t1:
                app.processEvents(); time.sleep(0.01)
            assert len(msgs) == 2 * n
            return msgs
        finally:
            DL.getposxy = full

    def command(func, mtype):
        while not dq.empty():
            dq.get()
        uq.put({"type": "Control", "func": func})
        return wait(mtype)

    yield {"world": world, "debug": d, "scan": scan, "command": command, "tmp": tmp, "DL": DL, "dq": dq, "uq": uq, "app": app}
    os.chdir(cwd)
    DL.getposxy = full
    DL.FTKPIC_ROOT = old_root                  # 不影响后面的测试（补偿 / 标定文件只在本模块的临时目录里）
    if old_env is None:
        os.environ.pop("XXP_FTKPIC_ROOT", None)
    else:
        os.environ["XXP_FTKPIC_ROOT"] = old_env
    try:
        d._stop_align_live()
        d.timer.stop(); d.cam.stop_all()
    except Exception:
        pass


def _measure(msgs, Hs):
    out = {}
    for k in range(0, len(msgs), 2):                 # 每孔先上表面
        m = msgs[k]
        rec = SC.measure_hole({s: m[s]["frame"] for s in (SC.CAM_BACK, SC.CAM_FRONT, SC.CAM_FOCU)}, Hs)
        assert "off_x" in rec, rec
        out[k // 2 + 1] = (rec["off_x"], rec["off_y"], rec.get("R", 0), m.get("scan_comp_mm"))
    return out


def _write_qc(path, meas):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["pos", "off_x", "off_y", "R", "comp_dx_mm", "comp_dy_mm", "error"])
        for p, (ox, oy, R, c) in sorted(meas.items()):
            w.writerow([p, ox, oy, R, c[0] if c else "", c[1] if c else "", ""])


@pytest.mark.debugui
@pytest.mark.scene
def test_twin_self_check_calibrates_stage_direction(twin):
    rep = twin["command"]("SelfCheck", "self_check")
    item = [it for it in rep["items"] if it["name"] == "平台方向标定"]
    assert item and item[0]["level"] == "通过", rep["items"]
    J = S.load_jacobian(os.environ["XXP_FTKPIC_ROOT"])
    opt = twin["world"].cfg["optics"]
    expect = np.diag(np.asarray(opt["image_sign"], float) * float(opt["px_per_mm"]))
    assert np.allclose(J, expect, rtol=0.05, atol=15), J
    assert any(it["name"] == "拍摄位置补偿" and "未启用" in it["detail"] for it in rep["items"])


@pytest.mark.debugui
@pytest.mark.scene
def test_twin_scan_comp_moves_pieces_to_target(twin, monkeypatch):
    """注入托盘整体偏移 → 扫描 → 用记录生成补偿 → 再扫描：每孔元件都落在目标点附近。"""
    from Algorithm.Regis_Fusion.homography_loader import load_homography_matrices
    H1, H3 = load_homography_matrices()
    Hs = [H1, np.eye(3), H3]
    world = twin["world"]
    if S.load_jacobian(os.environ["XXP_FTKPIC_ROOT"]) is None:
        twin["command"]("SelfCheck", "self_check")
    res_root = twin["tmp"] / "results"
    monkeypatch.setenv("XXP_RESULT_ROOT", str(res_root))
    monkeypatch.setenv("XXP_SCAN_COMP_MIN_ROWS", str(N_SCAN))
    world.cfg["tray"]["offset_mm"] = [0.06, -0.04]
    try:
        m1 = twin["scan"]()
        before = _measure(m1, Hs)
        assert all("scan_comp_mm" not in m for m in m1)
        _write_qc(str(res_root / "run1" / "tray1_000000" / "相机质量" / "逐位置.csv"), before)

        rep = twin["command"]("ScanComp", "scan_comp")
        assert rep["ok"], rep["text"]
        comp = S.load_comp(os.environ["XXP_FTKPIC_ROOT"])
        t = np.array(comp["target_px"])

        m2 = twin["scan"]()
        after = _measure(m2, Hs)
    finally:
        world.cfg["tray"]["offset_mm"] = [0.0, 0.0]
    assert m1[0]["scan_id"] != m2[0]["scan_id"]
    assert all(m.get("scan_comp_mm") for m in m2)
    # 1) 平台确实走到 名义坐标 + 托盘偏移 + 本孔补偿（孪生 triggers.csv 记录的是相对孔中心的真实偏差）
    trig = [r for r in csv.DictReader(open(os.path.join(world.cfg["log_dir"], "triggers.csv"), encoding="utf-8-sig"))
            if r["surface"] == "1"][-N_SCAN:]
    for r in trig:
        c = comp["holes"][r["hole"]]
        assert abs(float(r["dx_mm"]) - (-0.06 + c[0])) < 2e-4 and abs(float(r["dy_mm"]) - (0.04 + c[1])) < 2e-4, r
    # 2) 按标定的 J 换算，补偿正好把（测得的）每孔偏移移到目标点
    sus = set(comp["suspect_holes"])
    for p, (ox, oy, _, _) in before.items():
        if p in sus:
            continue
        pred = np.array([ox, oy]) + np.asarray(comp["J_px_per_mm"]) @ comp["holes"][str(p)]
        assert np.allclose(pred, t, atol=1.0), (p, pred, t)
    # 3) 实拍复测：整体明显靠近目标点。孪生是把录制图整体平移，切边很深时生产用的轮廓检测偏差可达几十 px，
    #    所以这里只比中位误差；逐孔精度由 1)、2) 保证，现场靠“扫一盘 → 补偿”迭代收敛
    e0 = np.median([np.hypot(ox - t[0], oy - t[1]) for ox, oy, _, _ in before.values()])
    e1 = np.median([np.hypot(ox - t[0], oy - t[1]) for ox, oy, _, _ in after.values()])
    assert e0 > 50 and e1 < e0 / 3, (e0, e1)

    # 再次生成：记录里已带补偿量，不会重复叠加 —— 新补偿 = 旧补偿 + 剩余偏差/J（中位变化小）
    _write_qc(str(res_root / "run2" / "tray2_000000" / "相机质量" / "逐位置.csv"), after)
    time.sleep(0.05)
    rep2 = twin["command"]("ScanComp", "scan_comp")
    assert rep2["ok"], rep2["text"]
    c2 = S.load_comp(os.environ["XXP_FTKPIC_ROOT"])
    diff = np.median([np.hypot(*np.subtract(comp["holes"][k], c2["holes"][k])) for k in map(str, range(1, N_SCAN + 1))])
    assert diff < 0.03, diff                        # 若叠加两次，变化约等于第一次补偿量（~0.13 mm）

    rep3 = twin["command"]("ScanCompUndo", "scan_comp")
    assert rep3["ok"] and "恢复上一版" in rep3["text"]


@pytest.mark.debugui
@pytest.mark.scene
def test_twin_align_live_reports_and_stops(twin):
    """“对中”：移到中心孔连续拍，报三相机视场中心；再点一次停止；之后还能正常扫描。"""
    dq, uq, app = twin["dq"], twin["uq"], twin["app"]
    while not dq.empty():
        dq.get()
    uq.put({"type": "Control", "func": "AlignLive"})
    got, t0 = [], time.time()
    while time.time() - t0 < 120 and len([m for m in got if "m" in m]) < 3:
        app.processEvents()
        while not dq.empty():
            m = dq.get()
            if m.get("type") == "align":
                got.append(m["data"])
        time.sleep(0.01)
    live = [m for m in got if "m" in m]
    assert len(live) >= 3 and all(m["running"] for m in got), got[:3]
    trig = list(csv.DictReader(open(os.path.join(twin["world"].cfg["log_dir"], "triggers.csv"), encoding="utf-8-sig")))
    assert trig[-1]["hole"] == "66"
    m = live[-1]["m"]
    for cam in ("焦后", "焦前"):
        assert m[cam]["n"] >= 1 and len(m[cam]["center_px"]) == 2
    assert live[-1]["text"].startswith("对中：")
    uq.put({"type": "Control", "func": "AlignLive"})
    t0 = time.time()
    end = None
    while time.time() - t0 < 30 and end is None:
        app.processEvents()
        while not dq.empty():
            x = dq.get()
            if x.get("type") == "align" and not x["data"]["running"]:
                end = x["data"]
        time.sleep(0.01)
    assert end and "已停止" in end["text"] and "重新做配准标定" in end["text"]
    assert not twin["debug"].thread_align.is_alive()
    assert len(twin["scan"](n=2)) == 4


# --------------------------------------------------------------------------- 主界面

@pytest.mark.mysql
def test_main_window_admin_console_scan_comp_and_align():
    """补偿 / 对中在“管理员工具”里（2026-12-09 界面重排）：工具栏“自检”后面是“管理”，仅管理员可见。"""
    if not mysql_up():
        pytest.skip("本机没有 MySQL")
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PyQt5.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv)
    cwd = os.getcwd()
    os.chdir(ROOT)
    try:
        from window.login import Login
        qs = [queue.Queue() for _ in range(4)]
        login = Login(qs[0], qs[1], qs[2], qs[3], multiprocessing.Event())
        login.UserLogin()
    finally:
        os.chdir(cwd)
    mw = login.main_window
    bar = mw.ui.allStopBtn.parentWidget().parentWidget().layout()
    order = [bar.itemAt(i).widget().objectName() for i in range(bar.count()) if bar.itemAt(i).widget()]
    assert order.index("frame_admin") == order.index("frame_selfCheck") + 1
    assert "frame_scanComp" not in order and "frame_align" not in order, "补偿 / 对中不再放在操作员工具栏"
    assert mw.ui.frame_admin.isHidden(), "普通用户登录看不到“管理”"
    mw.ui.lineEdit_5.setText("admin")
    mw.ui.lineEdit_6.setText("123456")
    mw.AdminLogin()
    assert not mw.ui.frame_admin.isHidden()
    mw.ui.adminBtn.click()
    con = mw.admin_console
    assert con is not None and con.isVisible()
    con._ask = False
    # 补偿
    con.btn_comp.click()
    assert qs[0].get_nowait() == {"type": "Control", "func": "ScanComp"}
    assert mw.is_busy() == "正在生成补偿，请稍后"
    mw.self_check_result = {"ok": False, "level": "不通过"}
    mw.getInfoFromDebug({"type": "scan_comp", "data": {"ok": True, "text": "拍摄位置补偿已生成"}})
    assert mw.is_busy() == "" and "已生成" in con.lbl_comp.text()
    assert mw.self_check_result is None, "补偿后之前的自检结论作废，需要重新自检"
    con.btn_comp_undo.click()
    assert qs[0].get_nowait() == {"type": "Control", "func": "ScanCompUndo"}
    # 对中：运行中锁住运行 / 自检 / 补偿；再点一次 = 停止
    con.btn_align.click()
    assert qs[0].get_nowait() == {"type": "Control", "func": "AlignLive"}
    mw.getInfoFromDebug({"type": "align", "data": {"running": True, "text": "对中：焦后 中心 x+12 y+20 px ✗"}})
    assert con.btn_align.text() == "停止对中" and "x+12" in con.lbl_align.text()
    assert not mw.ui.runBtn.isEnabled() and not mw.ui.selfCheckBtn.isEnabled() and not con.btn_comp.isEnabled()
    con.btn_align.click()
    assert qs[0].get_nowait() == {"type": "Control", "func": "AlignLive"}
    mw.getInfoFromDebug({"type": "align", "data": {"running": False, "text": "对中检查已停止"}})
    assert con.btn_align.text() == "开始实时对中" and mw.ui.runBtn.isEnabled() and con.btn_comp.isEnabled()
    # 检测进行中：管理员工具里的补偿被拦下
    mw.ui.runBtn.setEnabled(False)
    con.btn_comp.click()
    assert qs[0].empty() and "检测进行中" in con.lbl_comp.text()
    mw.ui.runBtn.setEnabled(True)
    # 退出管理员登录：“管理”和管理员工具都隐藏
    mw.AdminUnlogin()
    assert mw.ui.frame_admin.isHidden() and not con.isVisible()
