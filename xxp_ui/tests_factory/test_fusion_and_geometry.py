"""融合（视场屏蔽、平边几何）测试：合成数据 + 第 7/8/9 轮真实数据回归。"""
import contextlib
import io
import os

import cv2
import numpy as np
import pytest

from Algorithm.Regis_Fusion import Regis_Fusion_lixian as RF
from conftest import pre_fusion


def _rd(p, flag=cv2.IMREAD_COLOR):
    return cv2.imdecode(np.fromfile(str(p), np.uint8), flag)


def _quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


# ------------------------------------------------------------ 合成：权重重分配

def test_apply_fov_masks_moves_weight_to_focus_and_keeps_sum():
    h, w = 64, 64
    wb = np.full((h, w), 0.3, np.float32)
    wf = np.full((h, w), 0.4, np.float32)
    wr = np.full((h, w), 0.3, np.float32)
    vb = np.ones((h, w), bool)
    vb[:, :20] = False
    vr = np.ones((h, w), bool)
    vr[40:, :] = False
    out = RF._apply_fov_masks([wb, wf, wr], [vb, None, vr], feather=5)
    total = out[0] + out[1] + out[2]
    assert np.allclose(total, 1.0, atol=1e-5)
    assert (out[0][:, :20] == 0).all() and (out[2][40:, :] == 0).all()
    assert out[1][50, 5] == pytest.approx(1.0, abs=1e-5)     # 两台侧相机都无效 → 全给焦面


def test_apply_fov_masks_none_is_noop():
    ws = [np.ones((4, 4), np.float32) / 3] * 3
    assert RF._apply_fov_masks(ws, None) is ws


def test_fov_valid_masks_identity_is_none_and_translation_is_cut():
    m = RF.fov_valid_masks([np.array([[1, 0, 30], [0, 1, 0], [0, 0, 1]], float), np.eye(3), None],
                           [(100, 100), (100, 100), (100, 100)], (100, 100), erode_px=0)
    assert m[1] is None and m[2] is None
    assert not m[0][:, :30].any() and m[0][:, 31:].all()


# ------------------------------------------------------------ 真实数据

@pytest.mark.realdata
def test_fov_mask_fills_out_of_view_region_with_focus_image(monkeypatch):
    """XXP_FUSION_FOV_MASK=1：侧相机视场外的区域，融合图应等于焦面图，而不是边缘拉伸出来的像素。"""
    monkeypatch.setenv("XXP_FUSION_FOV_MASK", "1")
    H1, H3 = RF.load_homography_matrices()
    Hs = [H1, np.eye(3), H3]
    found = 0
    for pos in range(1, 40):
        b, f, fr = [_rd(pre_fusion(7, pos, 1, k)) for k in ("焦后", "焦面", "焦前")]
        wb, wr = RF.warp_image(b, H1, f.shape), RF.warp_image(fr, H3, f.shape)
        vm = RF.fov_valid_masks(Hs, [b.shape, f.shape, fr.shape], f.shape)
        old = _quiet(RF.fuse_three_geometric, [wb, f, wr])
        if not RF.LAST_FUSION_GEOM.get("flat_ok"):
            continue
        new = _quiet(RF.fuse_three_geometric, [wb, f, wr], valid_masks=vm)
        bad = (~vm[0]) & (~vm[2])
        bad = cv2.erode(bad.astype(np.uint8), np.ones((61, 61), np.uint8)) > 0   # 离开羽化带
        if bad.sum() < 500:
            continue
        found += 1
        assert np.abs(new[bad].astype(int) - f[bad].astype(int)).max() <= 1
        changed = np.abs(new.astype(int) - old.astype(int)).max(2) > 3
        assert changed[vm[0] & vm[2]].mean() < 0.01          # 两台侧相机都有效的地方基本不变
        if found >= 3:
            break
    assert found >= 1, "前 40 个位置里没有找到侧相机视场外的区域"


@pytest.mark.realdata
def test_fov_mask_default_off_keeps_validated_fusion(monkeypatch):
    """默认（未设 XXP_FUSION_FOV_MASK）与旧融合逐像素一致；fusion_with_known_matrices 传了 valid_masks 也不改变结果。"""
    monkeypatch.delenv("XXP_FUSION_FOV_MASK", raising=False)
    H1, H3 = RF.load_homography_matrices()
    b, f, fr = [_rd(pre_fusion(7, 13, 1, k)) for k in ("焦后", "焦面", "焦前")]
    wb, wr = RF.warp_image(b, H1, f.shape), RF.warp_image(fr, H3, f.shape)
    vm = RF.fov_valid_masks([H1, np.eye(3), H3], [b.shape, f.shape, fr.shape], f.shape)
    old = _quiet(RF.fuse_three_geometric, [wb, f, wr])
    default = _quiet(RF.fuse_three_geometric, [wb, f, wr], valid_masks=vm)
    assert np.array_equal(old, default)
    monkeypatch.setenv("XXP_FUSION_FOV_MASK", "1")
    on = _quiet(RF.fuse_three_geometric, [wb, f, wr], valid_masks=vm)
    assert not np.array_equal(old, on)


@pytest.mark.realdata
def test_fusion_with_known_matrices_end_to_end(tmp_path):
    b, f, fr = [_rd(pre_fusion(8, 20, 1, k)) for k in ("焦后", "焦面", "焦前")]
    H1, H3 = RF.load_homography_matrices()
    fused, warped = _quiet(RF.fusion_with_known_matrices, [b, f, fr], homographies=[H1, np.eye(3), H3],
                           result_dir=str(tmp_path), verbose=False, use_downscale=False)
    assert fused.shape == f.shape and fused.dtype == np.uint8 and len(warped) == 3
    assert RF.LAST_FUSION_GEOM is not None and "center" in RF.LAST_FUSION_GEOM


@pytest.mark.realdata
def test_flat_direction_repeatable_across_rounds():
    """同一片在第 7/8/9 轮：三轮都检出平边的位置，方向差中位 < 2°，> 30° 的不超过 10%。"""
    def phi(rnd, pos):
        f = _rd(pre_fusion(rnd, pos, 1, "焦面"), cv2.IMREAD_GRAYSCALE)
        fr = _rd(pre_fusion(rnd, pos, 1, "焦前"), cv2.IMREAD_GRAYSCALE)
        H3 = RF.load_homography_matrices()[1]
        g = RF.detect_geometry_robust(f, [RF.warp_image(fr, H3, f.shape)])
        return g["phi_deg"] if g.get("flat_ok") else None

    diffs = []
    for pos in range(1, 145, 6):
        p = [_quiet(phi, r, pos) for r in (7, 8, 9)]
        if None in p:
            continue
        for a, b in ((0, 1), (1, 2), (0, 2)):
            diffs.append(abs((p[a] - p[b] + 180) % 360 - 180))
    diffs = np.array(diffs)
    assert len(diffs) >= 30
    assert np.median(diffs) < 2.0
    assert (diffs > 30).mean() <= 0.10


@pytest.mark.realdata
def test_geometry_never_returns_image_border_as_flat():
    """平边法向不应恰好是 0/90/180/270°（旧算法把画面边框当平边的典型症状）的比例异常偏高。"""
    H3 = RF.load_homography_matrices()[1]
    axis = 0
    n = 0
    for pos in range(1, 145, 4):
        f = _rd(pre_fusion(9, pos, 1, "焦面"), cv2.IMREAD_GRAYSCALE)
        fr = _rd(pre_fusion(9, pos, 1, "焦前"), cv2.IMREAD_GRAYSCALE)
        g = _quiet(RF.detect_geometry_robust, f, [RF.warp_image(fr, H3, f.shape)])
        if not g.get("flat_ok"):
            continue
        n += 1
        if min(abs((g["phi_deg"] - a + 180) % 360 - 180) for a in (0, 90, 180, 270)) < 1.0:
            axis += 1
    assert n >= 15
    assert axis / n < 0.15          # 均匀分布时约 4/360 × 2 ≈ 2%；旧算法约 46%
