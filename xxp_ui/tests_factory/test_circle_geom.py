"""检测外圆与融合稳健几何（XXP_CIRCLE_GEOM）：合成图覆盖各分支 + 第 7/8/9 轮真实失败案例。"""
import contextlib
import io

import cv2
import numpy as np
import pytest

import image_processor_updown as IPU
from Algorithm.Regis_Fusion import Regis_Fusion_lixian as RF
from Algorithm.Regis_Fusion.homography_loader import load_homography_matrices
from conftest import RAW_RUNS, pre_fusion

R_OUT = 985          # 合成样品：亮边外沿半径


def _synthetic(cx=1024, cy=1030, r_out=R_OUT, rim=45):
    img = np.full((2048, 2048), 70, np.uint8)
    cv2.circle(img, (cx, cy), r_out, 200, -1)          # 亮边
    cv2.circle(img, (cx, cy), r_out - rim, 15, -1)     # 黑色内部
    return cv2.GaussianBlur(img, (0, 0), 2)


def _geom(cx, cy, r):
    return {"center": (cx, cy), "radius": r, "r_in": 0.85 * r, "flat_ok": True}


def _run(img, geom, mode, monkeypatch, **env):
    monkeypatch.setenv("XXP_CIRCLE_GEOM", mode)
    for k, v in env.items():
        monkeypatch.setenv(k, str(v))
    with contextlib.redirect_stdout(io.StringIO()):
        return IPU.detect_and_mask_circle(img, geom=geom)


def test_fit_without_geom_matches_old_behaviour(monkeypatch):
    img = _synthetic()
    m0, c0 = _run(img, None, "constrain", monkeypatch)
    m1, c1 = _run(img, _geom(1024, 1030, R_OUT - 15), "off", monkeypatch)
    assert c0["source"] == c1["source"] == "fit"
    assert c0["center"] == pytest.approx(c1["center"]) and c0["radius"] == pytest.approx(c1["radius"])
    assert abs(c0["radius"] - R_OUT) < 4 and np.hypot(c0["center"][0] - 1024, c0["center"][1] - 1030) < 3
    assert (m0 > 0).any() and m0[0, 0].sum() == 0            # 圆外置黑


def test_constrain_keeps_fit_when_consistent(monkeypatch):
    _, ci = _run(_synthetic(), _geom(1030, 1022, R_OUT - 12), "constrain", monkeypatch)
    assert ci["source"] == "fit" and abs(ci["radius"] - R_OUT) < 4
    assert ci["extended_radius"] == ci["radius"]


def test_constrain_falls_back_to_geom_when_inconsistent(monkeypatch):
    g = _geom(1024, 1030, 900)                              # 半径差约 70 px > RTOL
    _, ci = _run(_synthetic(), g, "constrain", monkeypatch, XXP_CIRCLE_GEOM_DR=15)
    assert ci["source"] == "geom_fallback"
    assert ci["center"] == pytest.approx((1024, 1030)) and ci["radius"] == pytest.approx(915)


def test_constrain_falls_back_when_fit_fails(monkeypatch):
    blank = np.full((2048, 2048), 40, np.uint8)
    _, c_off = _run(blank, None, "constrain", monkeypatch)
    assert c_off is None                                    # 没有几何：仍是拟圆失败
    _, ci = _run(blank, _geom(1000, 1010, 970), "constrain", monkeypatch, XXP_CIRCLE_GEOM_DR=15)
    assert ci["source"] == "geom_fallback" and ci["radius"] == pytest.approx(985)


def test_direct_uses_geom_and_offset(monkeypatch):
    _, ci = _run(_synthetic(), _geom(1020, 1025, 970), "direct", monkeypatch, XXP_CIRCLE_GEOM_DR=-5)
    assert ci["source"] == "geom" and ci["center"] == pytest.approx((1020, 1025)) and ci["radius"] == pytest.approx(965)


@pytest.mark.parametrize("bad", [None, {"center": (1, 1), "radius": 900, "reason": "no_dark_disk", "r_in": 1},
                                 {"center": (1024, 1030), "radius": 970},          # legacy 几何（无 r_in）
                                 {"center": (np.nan, 1030), "radius": 970, "r_in": 800}])
def test_unusable_geom_is_ignored(monkeypatch, bad):
    _, ci = _run(_synthetic(), bad, "direct", monkeypatch)
    assert ci["source"] == "fit"


def test_bad_env_values_use_defaults(monkeypatch):
    _, ci = _run(_synthetic(), _geom(1024, 1030, 900), "nonsense", monkeypatch, XXP_CIRCLE_GEOM_DR="abc")
    assert ci["source"] == "geom_fallback" and ci["radius"] == pytest.approx(915)


# ------------------------------------------------------------ 真实数据：两类已知失败
def _real(rnd, pos):
    rd = lambda p, f: cv2.imdecode(np.fromfile(str(p), np.uint8), f)
    fused = rd(RAW_RUNS[rnd] / "融合结果" / f"fused_image_pos{pos}_surface1.jpg", cv2.IMREAD_COLOR)
    f = rd(pre_fusion(rnd, pos, 1, "焦面"), cv2.IMREAD_GRAYSCALE)
    fr = rd(pre_fusion(rnd, pos, 1, "焦前"), cv2.IMREAD_GRAYSCALE)
    _, H3 = load_homography_matrices()
    with contextlib.redirect_stdout(io.StringIO()):
        g = RF.detect_geometry_robust(f, [RF.warp_image(fr, H3, f.shape)])
    return fused, g


@pytest.mark.realdata
@pytest.mark.parametrize("rnd,pos", [(8, 3), (9, 108)])     # 拟到亮边内圈 / 跳到工装盘
def test_real_failure_cases_are_corrected(monkeypatch, rnd, pos):
    fused, g = _real(rnd, pos)
    _, old = _run(fused, g, "off", monkeypatch)
    _, new = _run(fused, g, "constrain", monkeypatch)
    target = float(g["radius"]) + 15
    assert abs(old["radius"] - target) > 30
    assert abs(new["radius"] - target) <= 20
