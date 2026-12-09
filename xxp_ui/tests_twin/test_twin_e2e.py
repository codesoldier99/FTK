"""整机孪生：main_twin.py 三进程（工厂界面 + 工厂 Debug_UI + 工厂检测进程）自动跑一整盘 144 片，结果写进真实 MySQL。

检查：
  1. MySQL：新增一盘、144 个样本（孔位 1..144）、缺陷条数 = 各样本 defection_num 之和、检测用时已回写
  2. 仿真触发日志：288 次三相机触发，孔位 / 面 / Z 都等于焦面表，XY 偏差为 0
  3. 检测进程的相机质量 CSV 有 144 行
  4. 孪生判定 == 把同样的图直接喂给工厂检测进程的判定（抽 4 片）
"""
import csv
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from conftest import ROOT, SCENE, WEIGHTS

pytestmark = pytest.mark.twin_e2e

TWIN_PY = ROOT / ".venv_twin" / "Scripts" / "python.exe"


def _db():
    import pymysql
    return pymysql.connect(host="localhost", port=3306, user="root", password="123456", database="xxp",
                           autocommit=True, cursorclass=pymysql.cursors.DictCursor)


def _q(sql, *a):
    c = _db()
    try:
        with c.cursor() as cur:
            cur.execute(sql, a)
            return cur.fetchall()
    finally:
        c.close()


def _kill_tree(pid):
    import psutil
    try:
        p = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return
    for ch in p.children(recursive=True):
        try:
            ch.kill()
        except psutil.NoSuchProcess:
            pass
    p.kill()


@pytest.fixture(scope="module")
def twin_run(tmp_path_factory):
    if not TWIN_PY.exists():
        pytest.skip("没有 .venv_twin（Python 3.12）")
    tmp = tmp_path_factory.mktemp("twin_e2e")
    # 结果目录要短：工厂表 sample.pic_path 是 varchar(255)，存“上表面结果图路径*下表面结果图路径”。
    # 工厂默认 E:\ftkpic\results\<运行>\tray<盘号>_<时分秒>\… 两段合计约 167 字符；本仓库路径本身就长，
    # 结果根目录用最短的 …\e2e\<时分秒>\r（约 251 字符），否则超限（MySQL 1406），样本写不进库。
    res_root = ROOT / "sil_data" / "e2e" / time.strftime("%H%M%S")
    last = _q("SELECT COALESCE(MAX(Tray_id),0) AS m FROM tray")[0]["m"]
    env = dict(os.environ)
    env.update({
        "XXP_TWIN_AUTORUN": "1", "XXP_TWIN_TIME_SCALE": "1.0", "QT_QPA_PLATFORM": "offscreen",
        "XXP_RESULT_ROOT": str(res_root / "r"), "XXP_FTKPIC_ROOT": str(res_root / "ftkpic"),
        "XXP_TWIN_LOG_DIR": str(tmp / "simlog"), "XXP_TWIN_SCENE": str(SCENE),
        "PYTHONPYCACHEPREFIX": str(ROOT / "sil_data" / "twin" / "pycache"), "PYTHONIOENCODING": "utf-8",
        "XXP_MODEL_KEY": "old", "XXP_MODEL_PATH": str(WEIGHTS),
    })
    log = open(tmp / "twin_stdout.log", "w", encoding="utf-8", errors="replace")
    proc = subprocess.Popen([str(TWIN_PY), "-u", str(ROOT / "main_twin.py")], cwd=str(ROOT), env=env,
                            stdout=log, stderr=subprocess.STDOUT)
    tray, t0, done = last + 1, time.time(), False
    try:
        while time.time() - t0 < 40 * 60:
            if proc.poll() is not None:
                break
            r = _q("SELECT Detect_duration FROM tray WHERE Tray_id=%s", tray)
            n = _q("SELECT COUNT(*) AS n FROM sample WHERE Tray_id=%s", tray)[0]["n"]
            if r and r[0]["Detect_duration"] is not None and n >= 144:
                done = True
                time.sleep(3)                         # 缺陷由后台线程写库
                break
            time.sleep(5)
    finally:
        _kill_tree(proc.pid)
        log.close()
    out = (tmp / "twin_stdout.log").read_text(encoding="utf-8", errors="replace")
    assert done, f"40 分钟内没有跑完一盘（进程退出码 {proc.returncode}）。日志末尾：\n{out[-4000:]}"
    assert "[未捕获异常" not in out, "孪生运行中有未捕获异常（见 twin_stdout.log）"
    return {"tray": tray, "tmp": tmp, "results": res_root / "r", "elapsed": time.time() - t0, "log": out}


def test_mysql_tray_samples_and_defects(twin_run):
    tray = twin_run["tray"]
    rows = _q("SELECT * FROM sample WHERE Tray_id=%s", tray)
    assert sorted(r["pos"] for r in rows) == list(range(1, 145))
    assert {str(r["quality"]) for r in rows} <= {"0", "1"}
    nd = _q("SELECT COUNT(*) AS n FROM defection d JOIN sample s ON d.Sample_id=s.Sample_id WHERE s.Tray_id=%s", tray)[0]["n"]
    assert nd == sum(int(r["defection_num"]) for r in rows)
    for r in rows:
        for p in r["pic_path"].split("*"):
            assert os.path.exists(p), p
    dur = _q("SELECT Detect_duration FROM tray WHERE Tray_id=%s", tray)[0]["Detect_duration"]
    assert 0 < dur < twin_run["elapsed"] + 60


def test_trigger_log_full_tray(twin_run):
    rows = list(csv.DictReader(open(twin_run["tmp"] / "simlog" / "triggers.csv", encoding="utf-8-sig")))
    # 扫描从第 1 孔开始；之前的是开机空闲实时预览触发（起始位姿可能恰好落在某孔的拍摄半径内，如 144 孔、Z=6.0）
    first = next(i for i, r in enumerate(rows) if r["hole"] == "1" and r["cams"] == "3")
    scan = [r for r in rows[first:] if r["hole"] and r["cams"] == "3"]
    got = {(int(r["hole"]), int(r["surface"])) for r in scan}
    assert got == {(h, s) for h in range(1, 145) for s in (1, 2)}
    assert max(abs(float(r["dx_mm"])) + abs(float(r["dy_mm"])) + abs(float(r["dz_mm"])) for r in scan) < 1e-6


def test_camera_qc_csv(twin_run):
    csvs = list(twin_run["results"].rglob("逐位置.csv"))
    assert csvs, "检测进程没有写相机质量 CSV"
    rows = list(csv.DictReader(open(max(csvs, key=lambda p: p.stat().st_size), encoding="utf-8-sig")))
    assert len(rows) == 144


# --------------------------------------------------------------------------- 与直接喂图对照

def _direct_results(tmp, positions):
    """不经过孪生，把同样的三相机图直接喂给工厂检测进程（与 tests_factory 的端到端测试相同的方式）。"""
    sys.path.insert(0, str(ROOT))
    os.environ.update({"XXP_RESULT_ROOT": str(tmp / "direct"), "XXP_MODEL_KEY": "old", "XXP_MODEL_PATH": str(WEIGHTS)})
    import image_processor_updown as IPU

    qs = [queue.Queue() for _ in range(4)]
    orig = threading.Thread

    class _NoStart(threading.Thread):
        def start(self):
            pass

    IPU.threading.Thread = _NoStart
    try:
        P = IPU.ImageProcessor(*qs)
    finally:
        IPU.threading.Thread = orig
    orig(target=P.getInfoFromDebug, daemon=True).start()
    rd = lambda p: cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_GRAYSCALE)
    out = {}
    for pos in positions:
        P.final_sample_position = pos - 1
        for surf in (1, 2):
            f = {k: rd(SCENE / f"pos{pos}_surface{surf}_{k}.jpg") for k in ("焦后", "焦面", "焦前")}
            qs[0].put({"DA3562103": {"frame": f["焦面"], "pic_path": str(tmp / f"d{pos}_{surf}_f.bmp")},
                       "DA3562117": {"frame": cv2.flip(f["焦前"], 1), "pic_path": str(tmp / f"d{pos}_{surf}_r.bmp")},
                       "DA3827093": {"frame": f["焦后"], "pic_path": str(tmp / f"d{pos}_{surf}_b.bmp")}})
        t0 = time.time()
        while time.time() - t0 < 300:
            m = qs[3].get(timeout=300)
            if isinstance(m, dict) and m.get("type") == "Sample_detection_result":
                sd = m["sample_data"]
                out[pos] = (int(sd["quality"]), sorted(d["defection_type"] for d in sd["defections"]))
                break
    return out


def test_twin_decisions_equal_direct_feed(twin_run):
    tray = twin_run["tray"]
    positions = [1, 2, 77, 144]
    twin = {}
    for pos in positions:
        s = _q("SELECT Sample_id, quality FROM sample WHERE Tray_id=%s AND pos=%s", tray, pos)[0]
        types = sorted(r["defection_type"] for r in _q("SELECT defection_type FROM defection WHERE Sample_id=%s", s["Sample_id"]))
        twin[pos] = (int(s["quality"]), types)
    direct = _direct_results(twin_run["tmp"], positions)
    assert twin == direct
