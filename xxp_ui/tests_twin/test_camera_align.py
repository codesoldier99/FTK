"""三相机对中检查（Algorithm/camera_align.py）：视场中心偏差 + 相对配准标定的移动。

用录制场景（12-04 实拍）做差分验证：把某台相机的原图人为平移，测得的“移动”应等于该平移换算到焦面坐标；
视场中心与用哪一版配准矩阵无关（它描述的是相机的物理位置）。
"""
import cv2
import numpy as np
import pytest

from conftest import SCENE

from Algorithm import camera_align as CA

pytestmark = pytest.mark.scene

POS = [1, 7, 13, 30, 55, 66, 80, 100, 120, 140]


def _frames():
    rd = lambda p: cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_GRAYSCALE)
    out = []
    for p in POS:
        fr = {k: rd(SCENE / f"pos{p}_surface1_{k}.jpg") for k in ("焦后", "焦面", "焦前")}
        if all(v is not None for v in fr.values()):
            out.append(fr)
    if len(out) < 6:
        pytest.skip("场景图不足")
    return out


@pytest.fixture(scope="module")
def frames():
    return _frames()


@pytest.fixture(scope="module")
def Hs():
    from Algorithm.Regis_Fusion.homography_loader import load_homography_matrices
    H1, H3 = load_homography_matrices()
    return [H1, np.eye(3), H3]


def _shift(frames, cam, d):
    M = np.float32([[1, 0, d[0]], [0, 1, d[1]]])
    return [dict(f, **{cam: cv2.warpAffine(f[cam], M, f[cam].shape[::-1], borderMode=cv2.BORDER_REPLICATE)})
            for f in frames]


def test_fov_center_from_homography():
    H = np.array([[1, 0, -30.0], [0, 1, 55.0], [0, 0, 1]])
    assert np.allclose(CA.fov_center(H), [-30, 55])


@pytest.mark.parametrize("cam,tol", [("焦后", 4.0), ("焦前", 12.0)])
def test_camera_moved_in_adapter_is_detected(frames, Hs, cam, tol):
    """相机原图内容平移 v（相机原始方向）→ 视场中心移动 −A·v（焦面坐标）。焦前是离焦层，容差放宽。"""
    base = CA.measure(frames, Hs)[cam]
    v = np.array([40.0, -25.0])
    moved = CA.measure(_shift(frames, cam, v), Hs)[cam]
    A = np.asarray(Hs[0 if cam == "焦后" else 2], float)[:2, :2]
    expect = -(A @ v)
    got = np.subtract(moved["center_px"], base["center_px"])
    assert np.linalg.norm(got - expect) < tol, (got, expect)
    assert moved["n"] >= len(frames) - 2


def test_center_independent_of_calibration_version(frames, Hs):
    """用一个“过期”的配准矩阵（平移差 30 px）：测得的移动 ≈ 30 px，但视场中心不变。"""
    T = np.array([[1, 0, 18.0], [0, 1, -24.0], [0, 0, 1]])
    old = [T @ Hs[0], Hs[1], T @ Hs[2]]
    a = CA.measure(frames, Hs)
    b = CA.measure(frames, old)
    for cam, tol in (("焦后", 3.0), ("焦前", 10.0)):
        assert np.linalg.norm(np.subtract(a[cam]["center_px"], b[cam]["center_px"])) < tol
        assert np.linalg.norm(np.subtract(b[cam]["drift_px"], a[cam]["drift_px"]) - [-18, 24]) < tol


def test_verdict_and_live_text():
    m = {"焦后": {"center_px": [3.0, -4.0], "drift_px": [1.0, 0.0], "n": 5, "spread_px": [1.0, 2.0]},
         "焦前": {"center_px": [-30.0, 55.0], "drift_px": [0.0, 52.0], "n": 5, "spread_px": [6.0, 8.0]}}
    items = {it["name"]: it for it in CA.verdict(m)}
    assert items["焦后相机对中"]["level"] == "通过" and items["焦后相机配准"]["level"] == "通过"
    assert items["焦前相机对中"]["level"] == "预警" and "0.34 mm" in items["焦前相机对中"]["detail"]
    assert items["焦前相机配准"]["level"] == "预警" and "重做配准标定" in items["焦前相机配准"]["detail"]
    t = CA.live_text(m)
    assert t.startswith("对中：") and "焦前 中心 x-30 y+55 px ✗" in t and "焦后 中心 x+3 y-4 px ✓" in t
    bad = CA.verdict({"焦后": {}, "焦前": {}})
    assert all(it["level"] == "预警" for it in bad)
