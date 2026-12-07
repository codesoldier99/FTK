"""相机质量测量在真实数据上的回归（第 7/8/9 轮）。数值来自 2026-12-06 全盘实测，允许小幅波动。"""
import contextlib
import io
import subprocess
import sys

import cv2
import numpy as np
import pytest

from Algorithm import camera_quality as CQ
from Algorithm.Regis_Fusion import Regis_Fusion_lixian as RF
from conftest import ROOT, RAW_RUNS, pre_fusion


def _rd(p):
    return cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_GRAYSCALE)


def _analyze(rnd, pos, spots=False):
    raw = [_rd(pre_fusion(rnd, pos, 1, k)) for k in ("焦后", "焦面", "焦前")]
    with contextlib.redirect_stdout(io.StringIO()):
        H1, H3 = RF.load_homography_matrices()
    F = raw[1]
    grays = [RF.warp_image(raw[0], H1, F.shape), F, RF.warp_image(raw[2], H3, F.shape)]
    return CQ.analyze_position(grays, [H1, np.eye(3), H3], [r.shape for r in raw], spots=spots)


@pytest.mark.realdata
def test_piece_found_and_radius_plausible():
    for rnd in (7, 8, 9):
        for pos in (1, 50, 100):
            r = _analyze(rnd, pos)
            assert "error" not in r, r
            assert 950 < r["R"] < 1010


@pytest.mark.realdata
def test_tray_offset_rounds_7_8_vs_9():
    """第 7、8 轮元件中心整体偏下约 50 px；第 9 轮重新上盘后偏移不同。"""
    off = {}
    for rnd in (7, 8, 9):
        o = np.array([[(r := _analyze(rnd, p))["off_x"], r["off_y"]] for p in range(1, 145, 12)])
        off[rnd] = np.median(o, 0)
    assert 30 < off[7][1] < 80 and 30 < off[8][1] < 80
    assert np.hypot(*(off[7] - off[8])) < 20               # 同一次上盘
    assert np.hypot(*(off[8] - off[9])) > 40               # 重新上盘


@pytest.mark.realdata
def test_cut_detection_consistent_with_offset():
    """切边深度应与「中心偏移 − 居中余量」一致（焦面相机，单应为单位阵）。"""
    for pos in (1, 13, 70, 130):
        r = _analyze(7, pos)
        expect = (1024 - r["R"]) - max(abs(r["off_x"]), abs(r["off_y"]))
        assert r["margin_focus"] == pytest.approx(expect, abs=3.0)


@pytest.mark.realdata
def test_spots_are_rarely_covisible():
    """记录 2026-12-06 的发现：三台相机几乎没有共视亮点（若将来换了相机/调焦后变化，此测试提示复核结论）。"""
    cov = [_analyze(8, p, spots=True).get("covis_back") for p in range(1, 145, 15)]
    cov = [c for c in cov if c is not None]
    assert len(cov) >= 5 and np.median(cov) < 0.2


@pytest.mark.realdata
def test_cli_tool_runs_and_writes_outputs(tmp_path):
    out = tmp_path / "qc"
    p = subprocess.run([sys.executable, str(ROOT / "tools" / "camera_quality_check.py"), str(RAW_RUNS[7]),
                        "--positions", "1,12,66,133,144", "--workers", "1", "--out", str(out)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(ROOT), timeout=600)
    assert p.returncode == 0, p.stderr[-2000:]
    for f in ("汇总.md", "汇总.json", "逐位置.csv"):
        assert (out / f).exists()
    assert "元件是否完整在画面内" in (out / "汇总.md").read_text(encoding="utf-8")
