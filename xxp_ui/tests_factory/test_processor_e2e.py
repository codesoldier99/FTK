"""端到端：工厂检测进程 image_processor_updown.ImageProcessor 的真实入口 getInfoFromDebug。

和工厂一样：真实 __init__（加载模型、建结果目录、初始化相机质量监测），由相机消息队列送入三相机灰度原图
（上表面 + 下表面），从 UI 队列收结果。焦前相机原图在工厂里是未翻转的，流程内部会翻转，所以这里先翻回去。
"""
import csv
import os
import queue
import threading
import time

import cv2
import numpy as np
import pytest

from conftest import WEIGHTS, pre_fusion

CAM_FOCUS, CAM_FRONT, CAM_BACK = "DA3562103", "DA3562117", "DA3827093"


def _rd(p):
    return cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_GRAYSCALE)


def _camera_msg(rnd, pos, surf, raw_dir):
    b, f, fr = [_rd(pre_fusion(rnd, pos, surf, k)) for k in ("焦后", "焦面", "焦前")]
    fr_raw = cv2.flip(fr, 1)        # 保存的是翻转后的焦前图；相机原始帧是未翻转的
    d = {}
    for key, im, name in ((CAM_FOCUS, f, "焦面"), (CAM_FRONT, fr_raw, "焦前"), (CAM_BACK, b, "焦后")):
        d[key] = {"frame": im, "pic_path": os.path.join(raw_dir, f"{name}_pos{pos}_s{surf}.bmp")}
    return d


class _NoStartThread(threading.Thread):  # noqa: D101
    def start(self):        # 构造时不启动处理线程，测试里手动以 daemon 方式启动
        pass


def _make_processor(tmp_path, monkeypatch, **env):
    monkeypatch.setenv("XXP_RESULT_ROOT", str(tmp_path / "results"))
    monkeypatch.setenv("XXP_MODEL_KEY", "old")
    monkeypatch.setenv("XXP_MODEL_PATH", str(WEIGHTS))
    monkeypatch.setenv("XXP_STAGE2", "0")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    import image_processor_updown as IPU
    qs = [queue.Queue() for _ in range(4)]
    IPU.threading.Thread = _NoStartThread
    try:
        P = IPU.ImageProcessor(*qs)
    finally:
        IPU.threading.Thread = _ORIG_THREAD
    assert P.model_loaded, "模型未加载"
    _ORIG_THREAD(target=P.getInfoFromDebug, daemon=True).start()
    if P._camera_qc_pool is not None:                 # _SerialWorker 的线程也在构造时创建，同样要手动启动
        _ORIG_THREAD(target=P._camera_qc_pool._run, daemon=True).start()
    return P, qs


_ORIG_THREAD = threading.Thread


def _run(P, qs, rnd, positions, tmp_path, timeout=600):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir(exist_ok=True)
    debug_q, _, _, ui_q = qs
    for pos in positions:
        P.final_sample_position = pos - 1          # 与扫描顺序一致：本片的孔位号
        debug_q.put(_camera_msg(rnd, pos, 1, str(raw_dir)))
        debug_q.put(_camera_msg(rnd, pos, 2, str(raw_dir)))
        res = _wait(ui_q, "Sample_detection_result", timeout)
        yield pos, res


def _wait(q, mtype, timeout):
    t0 = time.time()
    others = []
    while time.time() - t0 < timeout:
        try:
            m = q.get(timeout=1)
        except queue.Empty:
            continue
        if isinstance(m, dict) and m.get("type") == mtype:
            for o in others:
                q.put(o)
            return m
        others.append(m)
    for o in others:
        q.put(o)
    raise TimeoutError(f"{timeout}s 内没有收到 {mtype}")


def _drain(q):
    out = []
    while True:
        try:
            out.append(q.get_nowait())
        except queue.Empty:
            return out


POSITIONS = [1, 13, 60, 100, 144]


@pytest.mark.e2e
def test_factory_pipeline_results_quality_flags_and_qc_files(tmp_path, monkeypatch):
    P, qs = _make_processor(tmp_path, monkeypatch)
    got = {}
    for pos, m in _run(P, qs, 7, POSITIONS[:-1], tmp_path):
        sd = m["sample_data"]
        assert sd["pos"] == pos and sd["quality"] in (0, 1)
        assert isinstance(sd["quality_flags"], list)
        for k in ("surface_1", "surface_2"):
            assert os.path.exists(sd["result_pic_path"][k])
        got[pos] = sd
    # 相机质量逐位置 CSV（后台线程写，稍等）
    P._camera_qc_pool.submit(lambda: None).result(timeout=60)
    rows = list(csv.DictReader(open(P.camera_qc.csv_path, encoding="utf-8-sig")))
    assert sorted(int(r["pos"]) for r in rows) == sorted(POSITIONS[:-1])
    by = {int(r["pos"]): r for r in rows}
    for pos, sd in got.items():
        cut = float(by[pos]["margin_focus"]) < 0
        assert cut == any("焦面相机视场切边" in f for f in sd["quality_flags"])
    # 前 5 个位置后的早期预警：本测试只送了 4 片，不应已触发
    assert not [m for m in _drain(qs[3]) if isinstance(m, dict) and m.get("type") == "camera_quality"]


@pytest.mark.e2e
def test_factory_pipeline_tray_finish_writes_summary_and_notifies(tmp_path, monkeypatch):
    P, qs = _make_processor(tmp_path, monkeypatch)
    msgs = []
    qc_dir = None
    for pos in (140, 141, 142, 143, 144):        # 第 5 片触发早期预警，第 144 片触发整盘汇总
        list(_run(P, qs, 8, [pos], tmp_path))
        if qc_dir is None:                       # 12-09 起相机质量记录在每盘开始时才建（_begin_tray）
            qc_dir = P.camera_qc.out_dir
    msgs.append(_wait(qs[3], "info", 120))       # finish 在样本结果之后才发
    P._camera_qc_pool.submit(lambda: None).result(timeout=60)   # 此时整盘汇总任务已在队列里
    msgs += _drain(qs[3])
    types = [m.get("type") for m in msgs if isinstance(m, dict)]
    assert "info" in types                                         # finish
    cq = [m for m in msgs if isinstance(m, dict) and m.get("type") == "camera_quality"]
    assert any("相机质量预警" in m["data"] for m in cq)            # 第 7/8 轮整盘偏移约 50 px
    summ = [m for m in cq if m.get("summary_dir")]
    assert summ and summ[0]["summary_dir"] == qc_dir
    assert os.path.exists(os.path.join(qc_dir, "汇总.md"))
    assert P.camera_qc is None or P.camera_qc.out_dir != qc_dir    # 本盘记录已收尾；下一盘开始时新建
    assert P.final_sample_position == 0


@pytest.mark.e2e
def test_camera_qc_switch_off_gives_same_decisions(tmp_path, monkeypatch):
    """相机质量监测只记录，不改变判定：开/关两次的 OK/NG 和缺陷列表一致。"""
    on, off = {}, {}
    P, qs = _make_processor(tmp_path / "on", monkeypatch)
    for pos, m in _run(P, qs, 9, [5, 77], tmp_path / "on"):
        on[pos] = (m["sample_data"]["quality"], [d["defection_type"] for d in m["sample_data"]["defections"]])
    P2, qs2 = _make_processor(tmp_path / "off", monkeypatch, XXP_CAMERA_QC="0")
    assert P2.camera_qc is None
    for pos, m in _run(P2, qs2, 9, [5, 77], tmp_path / "off"):
        off[pos] = (m["sample_data"]["quality"], [d["defection_type"] for d in m["sample_data"]["defections"]])
        assert m["sample_data"]["quality_flags"] == []
    assert on == off


@pytest.mark.e2e
def test_fov_cut_ng_option(tmp_path, monkeypatch):
    """XXP_FOV_CUT_NG=1：焦面相机切边 > 1 px 的片判 NG，并带 fov_cut 缺陷。"""
    P, qs = _make_processor(tmp_path, monkeypatch, XXP_FOV_CUT_NG="1")
    hit = 0
    for pos, m in _run(P, qs, 7, [1, 2, 3], tmp_path):
        sd = m["sample_data"]
        if any("焦面相机视场切边" in f for f in sd["quality_flags"]):
            cut = float([f for f in sd["quality_flags"] if "焦面相机视场切边" in f][0].split("切边")[1].rstrip("px"))
            if cut > 1:
                hit += 1
                assert sd["quality"] == 0
                assert "fov_cut" in [d["defection_type"] for d in sd["defections"]]
    assert hit >= 1, "第 7 轮前 3 片里应至少有一片焦面相机切边"
