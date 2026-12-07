"""Algorithm/camera_quality.py 单元测试（合成数据，秒级）。"""
import csv
import json
import os
import threading

import cv2
import numpy as np
import pytest

from Algorithm import camera_quality as CQ

I3 = np.eye(3)


def T(dx, dy):
    return np.array([[1, 0, dx], [0, 1, dy], [0, 0, 1]], np.float64)


def R(deg, c=(1024, 1024)):
    a = np.radians(deg)
    M = cv2.getRotationMatrix2D(c, -deg, 1.0)          # 与 np.arctan2(A[1,0],A[0,0]) 同号
    return np.vstack([M, [0, 0, 1]])


SH = [(2048, 2048)] * 3


# ------------------------------------------------------------ 纳入（切边）

def test_coverage_centered_margin_equals_half_minus_radius():
    out = CQ.piece_coverage((1023.5, 1023.5), 980.0, [I3, I3, I3], SH)
    for c in CQ.CAMS:
        assert out[f"margin_{c}"] == pytest.approx(1023.5 - 980.0, abs=0.6)
        assert out[f"cut_frac_{c}"] == 0


def test_coverage_offset_piece_is_cut_by_offset_minus_margin():
    # 元件中心下移 60 px：下边被切 60 - 43.5 = 16.5 px
    out = CQ.piece_coverage((1023.5, 1083.5), 980.0, [I3, I3, I3], SH)
    assert out["margin_focus"] == pytest.approx(-16.5, abs=0.6)
    assert 0 < out["cut_frac_focus"] < 0.2


def test_coverage_side_camera_uses_inverse_homography():
    # 侧相机原图 → 焦面坐标 = 平移 (+50, 0)；焦面坐标里居中的元件，在侧相机原图里偏左 50 px
    out = CQ.piece_coverage((1023.5, 1023.5), 980.0, [T(50, 0), I3, I3], SH)
    assert out["margin_back"] == pytest.approx(43.5 - 50, abs=0.6)
    assert out["margin_focus"] == pytest.approx(43.5, abs=0.6)


def test_fov_alignment_reports_offset_scale_rotation():
    fa = CQ.fov_alignment([T(-45, 30), I3, R(-21.3) @ T(0, 0)])
    assert fa["back"]["dx"] == pytest.approx(-45, abs=0.1) and fa["back"]["dy"] == pytest.approx(30, abs=0.1)
    assert fa["back"]["scale"] == pytest.approx(1.0, abs=1e-4)
    assert fa["front"]["rot_deg"] == pytest.approx(-21.3, abs=0.05)
    assert fa["front"]["dist"] == pytest.approx(0, abs=0.5)


def test_side_valid_masks_area_matches_translation():
    m = CQ.side_valid_masks([T(100, 0), I3, I3], SH, (2048, 2048), erode_px=0)
    assert m[1].all()
    # 平移 100 px 后左边 100 列无效
    assert not m[0][:, :100].any() and m[0][:, 101:].all()


# ------------------------------------------------------------ 判定

def test_status_levels():
    ok = {f"margin_{c}": 30 for c in CQ.CAMS}
    assert CQ.status_of(ok)[0] == "通过"
    assert CQ.status_of(dict(ok, margin_front=5))[0] == "预警"
    lv, msg = CQ.status_of(dict(ok, margin_focus=-12))
    assert lv == "切边" and "焦面切边12px" in msg
    assert CQ.status_of(dict(ok, sat_back=0.05))[0] == "预警"
    assert CQ.status_of({"error": "未找到元件"})[0] == "失败"


# ------------------------------------------------------------ 亮点

def _blob_img(points, sigma, amp=120, shape=(600, 600), noise=2.0, seed=0):
    rng = np.random.default_rng(seed)
    im = np.full(shape, 20, np.float32) + rng.normal(0, noise, shape)
    yy, xx = np.mgrid[0:shape[0], 0:shape[1]]
    for x, y in points:
        im += amp * np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2 * sigma ** 2))
    return np.clip(im, 0, 255).astype(np.uint8)


PTS = [(150 + 60 * i, 150 + 50 * j) for i in range(5) for j in range(5)]


def test_spot_focus_covisible_picks_sharpest_camera():
    g = [_blob_img(PTS, 3.0, seed=1), _blob_img(PTS, 1.2, seed=2), _blob_img(PTS, 2.2, seed=3)]
    out = CQ.spot_focus(g, (300, 300), 280)
    assert out["n_spots"] >= 20
    assert out["covis_back"] > 0.9 and out["covis_front"] > 0.9
    assert out["best_focus"] > 0.9                      # 焦面相机最锐
    assert -0.6 < out["z_med"] < 0.6


def test_spot_focus_z_sign_follows_sharpest_side():
    g = [_blob_img(PTS, 3.5, seed=1), _blob_img(PTS, 2.0, seed=2), _blob_img(PTS, 1.2, seed=3)]
    out = CQ.spot_focus(g, (300, 300), 280)
    assert out["best_front"] > 0.8 and out["z_med"] > 0.3


def test_spot_focus_spots_seen_by_one_camera_only_are_not_compared():
    g = [_blob_img(PTS, 1.2, seed=1), _blob_img([], 1.2, seed=2), _blob_img([], 1.2, seed=3)]
    out = CQ.spot_focus(g, (300, 300), 280)
    assert out["spots_back"] >= 20 and out["spots_focus"] == 0
    assert out["covis_back"] == 0
    assert out["n_spots"] == 0 and "best_back" not in out


def test_z_from_three_vertex():
    s = np.exp(-np.array([-1.0, 0.0, 1.0]) ** 2 + 0.5 * np.array([-1.0, 0.0, 1.0]))  # 顶点 z=0.25
    assert CQ.z_from_three(s) == pytest.approx(0.25, abs=1e-6)
    assert CQ.z_from_three([1.0, 1.0, 1.0]) == 0.0
    assert CQ.z_from_three([1.0, 2.0, 4.0]) == 1.5        # 单调：截断到边界


# ------------------------------------------------------------ 汇总与监测器

def _rec(pos, dx, dy, margin=20.0, err=None):
    r = {"pos": pos, "off_x": dx, "off_y": dy, "R": 980.0, "cx": 1024 + dx, "cy": 1024 + dy}
    r.update({f"margin_{c}": margin for c in CQ.CAMS})
    r.update({f"sat_{c}": 0.0 for c in CQ.CAMS})
    if err:
        r = {"pos": pos, "error": err}
    return r


def test_summarize_offset_and_levels():
    recs = [_rec(p, 10 + (p % 3), 55 + (p % 5), margin=(-5 if p < 4 else 20)) for p in range(1, 21)]
    recs.append(_rec(21, 0, 0, err="未找到元件"))
    md, s = CQ.summarize(recs, Hs=[T(-45, 30), I3, I3])
    assert s["n"] == 21 and s["n_ok"] == 20
    assert s["levels"]["切边"] == 3 and s["levels"]["失败"] == 1
    assert s["offset_px"][1] == pytest.approx(57, abs=1)
    assert s["cut_focus"] == 3
    assert "托盘整盘偏移" in md and "视场中心偏" in md


def test_monitor_early_warning_csv_and_finalize(tmp_path):
    m = CQ.CameraQualityMonitor(str(tmp_path / "qc"), Hs=[I3, I3, I3], early_n=5)
    warns = [m.add(p, _rec(p, 5, 60, margin=-10)) for p in range(1, 9)]
    assert warns[:4] == [None] * 4
    assert warns[4] is not None and "整盘偏移" in warns[4] and "切边" in warns[4]
    assert all(w is None for w in warns[5:])             # 只预警一次
    md, s = m.finalize()
    rows = list(csv.DictReader(open(m.csv_path, encoding="utf-8-sig")))
    assert len(rows) == 8 and rows[0]["结论"] == "切边"
    assert json.load(open(tmp_path / "qc" / "汇总.json", encoding="utf-8"))["levels"]["切边"] == 8
    assert (tmp_path / "qc" / "汇总.md").exists()
    assert "切边 8" in m.short_text(s)


def test_monitor_no_warning_when_all_good(tmp_path):
    m = CQ.CameraQualityMonitor(str(tmp_path / "qc"), early_n=5)
    assert all(m.add(p, _rec(p, 2, -3, margin=30)) is None for p in range(1, 7))


def test_monitor_thread_safe(tmp_path):
    m = CQ.CameraQualityMonitor(str(tmp_path / "qc"), early_n=1000)
    ths = [threading.Thread(target=lambda k=k: [m.add(k * 100 + i, _rec(k * 100 + i, 0, 0)) for i in range(50)]) for k in range(6)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    assert len(m.records) == 300
    assert len(list(csv.DictReader(open(m.csv_path, encoding="utf-8-sig")))) == 300
