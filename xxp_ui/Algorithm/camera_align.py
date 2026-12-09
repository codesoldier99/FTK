"""三相机对中检查（2026-12-09）。

两个量，都换算到焦面相机坐标（px，1 px = 1.375 µm 物方 = 5.5 µm 传感器）：

1. 视场中心偏差：焦后 / 焦前相机画面中心落在焦面画面的哪里。理想是 (0, 0)——三台相机看同一块区域，
   元件居中时三台相机四周余量都约 45 px。偏差大了，不管托盘怎么放总有一台切边，只能机械调相机。
2. 相对配准标定的移动：配准矩阵（Regis_Fusion/homography_config.json）是某一天标定的。之后相机在转接口里
   走位（转接口松），融合就错位、切边预测也不准。用当前画面与焦面画面做相位相关测出来：
   > 15 px 应紧固后重新做配准标定。

测量：把相机原图按配准矩阵变到焦面坐标，与焦面图做梯度相位相关，得到残余平移 s；
当前视场中心 = 配准矩阵给出的中心 − s。焦前是离焦层，单帧噪声较大（几 px ~ 十几 px），取多孔 / 多帧中位。
"""
from typing import Dict, List, Optional, Sequence

import cv2
import numpy as np

PX_UM_SENSOR = 5.5            # MV-CS040-A0UM 像元
CAMS = ("焦后", "焦前")
MIN_RESP = 0.08               # 相位相关峰值低于此值视为无效帧
CENTER_TOL_PX = 20.0          # 视场中心偏差容许（每边余量约 45 px；焦前离焦层测量本身有几 px 误差）
DRIFT_TOL_PX = 15.0           # 相对配准标定的移动容许（焦前单帧噪声约 10 px，取中位后约 3~5 px）


def _tol(key, default):
    """容许值可在全部参数表里改（XXP_ALIGN_CENTER_TOL_PX / XXP_ALIGN_DRIFT_TOL_PX）。"""
    import os
    try:
        return float(os.environ.get(key) or default)
    except ValueError:
        return float(default)


def center_tol() -> float:
    return _tol("XXP_ALIGN_CENTER_TOL_PX", CENTER_TOL_PX)


def drift_tol() -> float:
    return _tol("XXP_ALIGN_DRIFT_TOL_PX", DRIFT_TOL_PX)


def fov_center(H, shape=(2048, 2048)) -> np.ndarray:
    """配准矩阵 H（相机原图 → 焦面坐标）下，相机画面中心在焦面画面中相对中心的位置 (px)。"""
    h, w = shape[:2]
    c = np.asarray(H, float) @ np.array([w / 2.0, h / 2.0, 1.0])
    return c[:2] / c[2] - np.array([w / 2.0, h / 2.0])


def _grad(g, sigma=3.0):
    a = cv2.GaussianBlur(np.asarray(g, np.float32), (0, 0), sigma)
    return cv2.magnitude(cv2.Sobel(a, cv2.CV_32F, 1, 0), cv2.Sobel(a, cv2.CV_32F, 0, 1))


def residual_shift(focus_gray, cam_gray_raw, H, ds: int = 4):
    """相机原图按 H 变到焦面坐标后，相对焦面图的残余平移 (sx, sy, 峰值)。焦前图须已左右翻转（与检测进程一致）。"""
    h, w = focus_gray.shape[:2]
    warped = cv2.warpPerspective(cam_gray_raw, np.asarray(H, float), (w, h), flags=cv2.INTER_LINEAR,
                                 borderMode=cv2.BORDER_REPLICATE)
    A = cv2.resize(_grad(focus_gray), None, fx=1.0 / ds, fy=1.0 / ds, interpolation=cv2.INTER_AREA)
    B = cv2.resize(_grad(warped), None, fx=1.0 / ds, fy=1.0 / ds, interpolation=cv2.INTER_AREA)
    win = cv2.createHanningWindow(A.shape[::-1], cv2.CV_32F)
    (sx, sy), resp = cv2.phaseCorrelate(A, B, win)
    return sx * ds, sy * ds, float(resp)


def measure(frames: Sequence[Dict[str, np.ndarray]], Hs) -> dict:
    """frames：若干组 {'焦后','焦面','焦前'} 灰度图（焦前已翻转），Hs = [H焦后, I, H焦前]。
    返回 {'焦后': {...}, '焦前': {...}}，每台相机：center_px（当前视场中心）、cal_center_px（标定时）、
    drift_px（相对标定的移动）、n（有效帧数）、spread_px（帧间离散度）。"""
    Hmap = {"焦后": Hs[0], "焦前": Hs[2]}
    out = {}
    for cam in CAMS:
        H = Hmap[cam]
        shifts = []
        for fr in frames:
            f, g = fr.get("焦面"), fr.get(cam)
            if f is None or g is None:
                continue
            sx, sy, r = residual_shift(f, g, H)
            if r >= MIN_RESP:
                shifts.append((sx, sy))
        cal = fov_center(H, frames[0]["焦面"].shape if frames else (2048, 2048))
        rec = {"cal_center_px": cal.round(1).tolist(), "n": len(shifts)}
        if shifts:
            s = np.median(np.array(shifts), 0)
            spread = np.median(np.abs(np.array(shifts) - s), 0) * 1.4826
            cur = cal - s
            rec.update(drift_px=(-s).round(1).tolist(), center_px=cur.round(1).tolist(),
                       spread_px=spread.round(1).tolist(),
                       sensor_um=(np.linalg.norm(cur) * PX_UM_SENSOR).round(0).item())
        out[cam] = rec
    return out


def verdict(m: dict, center_tol=None, drift_tol=None) -> List[dict]:
    """自检报告条目：每台相机两条（视场对中、配准是否还有效）。"""
    center_tol = globals()["center_tol"]() if center_tol is None else center_tol
    drift_tol = globals()["drift_tol"]() if drift_tol is None else drift_tol
    items = []
    for cam in CAMS:
        r = m.get(cam, {})
        if "center_px" not in r:
            items.append({"level": "预警", "name": f"{cam}相机对中", "detail": "画面相关性太低，本次没测出来"})
            continue
        cx, cy = r["center_px"]
        dx, dy = r["drift_px"]
        off = float(np.hypot(cx, cy))
        mv = float(np.hypot(dx, dy))
        lvl = "通过" if off <= center_tol else "预警"
        items.append({"level": lvl, "name": f"{cam}相机对中",
                      "detail": f"视场中心偏焦面 x{cx:+.0f}/y{cy:+.0f} px（{off:.0f} px ≈ 传感器上 {off * PX_UM_SENSOR / 1000:.2f} mm，"
                                f"容许 {center_tol:.0f} px）" + ("" if lvl == "通过" else "：调相机位置后重做配准标定")})
        lvl2 = "通过" if mv <= drift_tol else "预警"
        items.append({"level": lvl2, "name": f"{cam}相机配准",
                      "detail": f"相对配准标定移动 x{dx:+.0f}/y{dy:+.0f} px（{r['n']} 帧，离散 {max(r['spread_px']):.0f} px）"
                                + ("" if lvl2 == "通过" else "：相机在转接口里走位了，紧固后重做配准标定，否则融合错位、D 区缺陷会漏")})
    return items


def live_text(m: dict) -> str:
    parts = []
    for cam in CAMS:
        r = m.get(cam, {})
        if "center_px" not in r:
            parts.append(f"{cam} 测不出")
            continue
        cx, cy = r["center_px"]
        ok = np.hypot(cx, cy) <= center_tol()
        parts.append(f"{cam} 中心 x{cx:+.0f} y{cy:+.0f} px {'✓' if ok else '✗'}（较标定移动 {np.hypot(*r['drift_px']):.0f}）")
    return "对中：" + "；".join(parts)


def load_run_frames(pre_fusion_dir: str, positions: Optional[Sequence[int]] = None, surface: int = 1,
                    limit: int = 24) -> List[Dict[str, np.ndarray]]:
    """读检测进程保存的 pre_fusion_images（焦前已翻转）。"""
    import glob
    import os
    import re
    rd = lambda p: cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_GRAYSCALE)
    if positions is None:
        fs = glob.glob(os.path.join(pre_fusion_dir, f"pos*_surface{surface}_焦面.jpg"))
        positions = sorted(int(re.search(r"pos(\d+)_", os.path.basename(f)).group(1)) for f in fs)
        if len(positions) > limit:
            positions = [positions[int(i)] for i in np.linspace(0, len(positions) - 1, limit)]
    out = []
    for p in positions:
        fr = {}
        for k in ("焦后", "焦面", "焦前"):
            path = os.path.join(pre_fusion_dir, f"pos{p}_surface{surface}_{k}.jpg")
            if os.path.exists(path):
                fr[k] = rd(path)
        if "焦面" in fr:
            out.append(fr)
    return out
