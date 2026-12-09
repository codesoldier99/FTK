"""拍摄位置补偿（2026-12-09）

画面 2048 px = 2.816 mm，元件 Ø2.7 mm，元件居中时每边只有约 45 px 余量。工厂实测（2026-12-08，三盘同一次装盘）：
- 整盘平均偏 x +44.5 / y +19.5 px，逐孔还有 18/24 px 的固定偏差（孔距、区块间隔与程序常数不符），三次扫描重复到 1 px；
- 焦前相机视场中心偏 63 px，不修机械时，元件对准焦面中心焦前仍然切边。

做法：
1. 平台方向标定（自检时自动做）：在一个孔上让 X、Y 各走 +δ，看元件在焦面画面里移动多少 → 2×2 矩阵 J（px/mm），
   包含方向、倍率和平台与相机的夹角。不用人工判断“往哪边补”。
2. 由一整盘的相机质量记录（逐位置.csv：每孔元件中心偏移 off，以及当时已加的补偿 comp）求每孔补偿：
       元件偏移 = 原始偏移 + J · 补偿        → 新补偿 = 旧补偿 + J⁻¹ (目标 − 实测偏移)
   目标默认是“三相机折中点”：使三台相机里最小的切边余量最大（焦前相机修好后会自动回到焦面中心附近）。
3. 扫描和自检时在每个孔的名义坐标上叠加补偿（mm，不取整）。

文件都放在 FTKPIC_ROOT/calib/（现场数据盘），程序升级不会覆盖：
  stage_to_image.json        平台方向标定 J
  scan_compensation.json     每孔补偿（scan_compensation_prev.json 是上一版，用于撤销）

环境变量：
  XXP_SCAN_COMP=0            扫描和自检都不加补偿
  XXP_SCAN_COMP_MODE         hole（默认，逐孔）/ model（仿射 + 区块间隔模型，装盘差异大时更稳）/ mean（整盘平均）
  XXP_SCAN_COMP_TARGET       minimax（默认，三相机折中）/ focus（对准焦面中心）
  XXP_SCAN_COMP_MAX_MM       单孔补偿上限，默认 0.4 mm（超过说明数据或标定有误，拒绝生成）
  XXP_SCAN_COMP_MIN_ROWS     用来生成补偿的整盘记录至少要有多少个有效孔位，默认 140
"""
from __future__ import annotations

import csv
import glob
import json
import os
import shutil
from datetime import datetime
from typing import Dict, Optional, Tuple

import numpy as np

from Algorithm import camera_quality as CQ

J_FILE = "stage_to_image.json"
COMP_FILE = "scan_compensation.json"
PREV_FILE = "scan_compensation_prev.json"
CAL_STEP_MM = 0.03            # 方向标定步长（≈ 22 px）
IMAGE_SHAPE = (2048, 2048)
PIECE_R_PX = 979.0            # 实测元件半径中位


def calib_dir(root: str) -> str:
    return os.path.join(root, "calib")


def _read(path: str) -> Optional[dict]:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _write(path: str, data: dict):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def enabled() -> bool:
    return os.environ.get("XXP_SCAN_COMP", "1").strip().lower() not in ("0", "false", "no", "off")


# ------------------------------------------------------------------ 平台方向标定

def image_shift(a, b, ds: int = 2) -> Tuple[float, float, float]:
    """焦面相机两帧之间的整体平移 (dx, dy, 相关峰值)，b 相对 a，单位原图像素。
    用整幅图相位相关（亚像素，约 0.1 px），比拟合元件圆心（约 1~2 px，还受切边影响）准得多。"""
    import cv2
    def prep(g):
        g = g if g.ndim == 2 else cv2.cvtColor(g, cv2.COLOR_BGR2GRAY)
        return cv2.resize(g, None, fx=1.0 / ds, fy=1.0 / ds, interpolation=cv2.INTER_AREA).astype(np.float32)
    A, B = prep(np.asarray(a)), prep(np.asarray(b))
    win = cv2.createHanningWindow(A.shape[::-1], cv2.CV_32F)
    (dx, dy), resp = cv2.phaseCorrelate(A, B, win)
    return dx * ds, dy * ds, float(resp)


def jacobian_from_moves(o0, ox, oy, dx_mm: float, dy_mm: float) -> Tuple[Optional[np.ndarray], str]:
    """o0 / ox / oy：基准、X 走 dx_mm、Y 走 dy_mm 后的元件中心偏移 (px)。返回 (J 或 None, 说明)。"""
    o0, ox, oy = (np.asarray(v, float) for v in (o0, ox, oy))
    J = np.column_stack([(ox - o0) / dx_mm, (oy - o0) / dy_mm])
    if not np.all(np.isfinite(J)):
        return None, "测量值无效"
    s = np.linalg.svd(J, compute_uv=False)
    scale = float(np.sqrt(abs(np.linalg.det(J))))
    if not 200 <= scale <= 3000:
        return None, f"倍率 {scale:.0f} px/mm 不合理（应约 727），可能元件没找到或平台没动"
    if s[0] / max(s[1], 1e-9) > 1.3:
        return None, f"X、Y 两个方向的倍率差太大（{s[0]:.0f} / {s[1]:.0f} px/mm），可能有一个轴没动或测量出错"
    return J, f"{scale:.0f} px/mm，{describe_jacobian(J)}"


def describe_jacobian(J) -> str:
    J = np.asarray(J, float)
    def d(v):
        ax = "x" if abs(v[0]) >= abs(v[1]) else "y"
        sg = "+" if v[0 if ax == "x" else 1] > 0 else "−"
        return f"画面 {sg}{ax}"
    ang = np.degrees(np.arctan2(J[1, 0], J[0, 0]))
    return f"平台 +X → {d(J[:, 0])}，平台 +Y → {d(J[:, 1])}（夹角 {ang:+.1f}°）"


def save_jacobian(root: str, J, meta: Optional[dict] = None) -> str:
    path = os.path.join(calib_dir(root), J_FILE)
    _write(path, {"J_px_per_mm": np.asarray(J, float).round(3).tolist(), "time": datetime.now().isoformat(timespec="seconds"),
                  **(meta or {})})
    return path


def load_jacobian(root: str) -> Optional[np.ndarray]:
    d = _read(os.path.join(calib_dir(root), J_FILE))
    if not d:
        return None
    try:
        J = np.asarray(d["J_px_per_mm"], float)
        return J if J.shape == (2, 2) and abs(np.linalg.det(J)) > 1 else None
    except (KeyError, ValueError, TypeError):
        return None


# ------------------------------------------------------------------ 目标点

def minimax_target(Hs, R: float = PIECE_R_PX, shape=IMAGE_SHAPE) -> Tuple[Tuple[float, float], Dict[str, float]]:
    """元件中心放在焦面坐标哪里（相对画面中心，px），三台相机的最小切边余量最大。用与相机质量监测相同的 piece_coverage。"""
    h, w = shape
    shapes = [shape] * 3

    def worst(t):
        m = CQ.piece_coverage((w / 2 + t[0], h / 2 + t[1]), R, Hs, shapes, n=180)
        return min(m[f"margin_{c}"] for c in CQ.CAMS), m

    best = None
    for step, span, c0 in ((4.0, 100.0, (0.0, 0.0)), (1.0, 6.0, None)):
        c0 = c0 if c0 is not None else best[1]
        for tx in np.arange(c0[0] - span, c0[0] + span + 1e-9, step):
            for ty in np.arange(c0[1] - span, c0[1] + span + 1e-9, step):
                v, m = worst((tx, ty))
                if best is None or v > best[0]:
                    best = (v, (float(tx), float(ty)), m)
    margins = {c: best[2][f"margin_{c}"] for c in CQ.CAMS}
    return best[1], margins


def target_point(Hs, mode: Optional[str] = None) -> Tuple[Tuple[float, float], Dict[str, float], str]:
    mode = (mode or os.environ.get("XXP_SCAN_COMP_TARGET", "minimax")).strip().lower()
    if mode == "focus" or Hs is None:
        t = (0.0, 0.0)
        m = CQ.piece_coverage((IMAGE_SHAPE[1] / 2, IMAGE_SHAPE[0] / 2), PIECE_R_PX, Hs or [np.eye(3)] * 3, [IMAGE_SHAPE] * 3)
        return t, {c: m[f"margin_{c}"] for c in CQ.CAMS}, "焦面中心"
    t, m = minimax_target(Hs)
    return t, m, "三相机折中点"


# ------------------------------------------------------------------ 由整盘记录求补偿

def read_qc_csv(path: str) -> Dict[int, dict]:
    out = {}
    with open(path, encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            try:
                pos = int(r["pos"])
                rec = {"off_x": float(r["off_x"]), "off_y": float(r["off_y"])}
            except (KeyError, ValueError, TypeError):
                continue
            if r.get("error") or not np.isfinite(rec["off_x"]) or not np.isfinite(rec["off_y"]):
                continue
            try:
                rec["R"] = float(r.get("R") or "nan")
            except ValueError:
                rec["R"] = float("nan")
            rec["comp_dx_mm"] = float(r.get("comp_dx_mm") or 0.0)
            rec["comp_dy_mm"] = float(r.get("comp_dy_mm") or 0.0)
            out[pos] = rec
    return out


def find_latest_tray_csv(result_root: str, min_rows: Optional[int] = None) -> Optional[str]:
    """结果目录下最新的一盘完整相机质量记录（有效孔位 ≥ min_rows，默认 140，XXP_SCAN_COMP_MIN_ROWS 可改）。"""
    if min_rows is None:
        min_rows = int(os.environ.get("XXP_SCAN_COMP_MIN_ROWS", 140))
    cands = glob.glob(os.path.join(result_root, "**", "相机质量", "**", "逐位置.csv"), recursive=True)
    cands.sort(key=os.path.getmtime, reverse=True)
    for p in cands:
        try:
            if len(read_qc_csv(p)) >= min_rows:
                return p
        except OSError:
            continue
    return None


def _design(xy: np.ndarray) -> np.ndarray:
    """仿射 + 左右 / 上下区块常数（工厂托盘 12×12 分四块，区块间隔与程序常数不符时整块一起偏）。"""
    cx = np.median(xy[:, 0]); cy = np.median(xy[:, 1])
    return np.c_[np.ones(len(xy)), xy, (xy[:, 0] > cx).astype(float), (xy[:, 1] > cy).astype(float)]


def build(qc: Dict[int, dict], J, holes_xy, Hs=None, mode: Optional[str] = None, target: Optional[str] = None,
          max_mm: Optional[float] = None) -> dict:
    """qc：read_qc_csv 的结果；holes_xy：按孔号顺序的名义坐标（getposxy，起点任意，只用相对位置）。"""
    mode = (mode or os.environ.get("XXP_SCAN_COMP_MODE", "hole")).strip().lower()
    max_mm = float(max_mm if max_mm is not None else os.environ.get("XXP_SCAN_COMP_MAX_MM", 0.4))
    J = np.asarray(J, float)
    Ji = np.linalg.inv(J)
    n = len(holes_xy)
    pos = sorted(p for p in qc if 1 <= p <= n)
    # 半径明显偏离的孔：元件轮廓拟合失败（切边很深、翻片、杂物），中心不可信，按模型补（2026-12-09）
    r_tol = float(os.environ.get("XXP_SCAN_COMP_R_TOL", 30))
    Rs = np.array([qc[p].get("R", np.nan) for p in pos], float)
    suspect = []
    if np.isfinite(Rs).sum() >= 10:
        Rm = float(np.nanmedian(Rs))
        suspect = [p for p, r in zip(pos, Rs) if np.isfinite(r) and abs(r - Rm) > r_tol]
        pos = [p for p in pos if p not in suspect]
    if len(pos) < 10:
        raise ValueError(f"有效孔位只有 {len(pos)} 个，至少要 10 个")
    off = np.array([[qc[p]["off_x"], qc[p]["off_y"]] for p in pos])
    applied = np.array([[qc[p]["comp_dx_mm"], qc[p]["comp_dy_mm"]] for p in pos])
    raw = off - applied @ J.T                     # 不加补偿时的偏移
    t, margins, tname = target_point(Hs, target)
    xy_all = np.asarray(holes_xy, float)
    xy = xy_all[np.array(pos) - 1]
    Dm = _design(xy)
    coef = np.linalg.lstsq(Dm, raw, rcond=None)[0]
    # 模型预测（缺测孔用它补）。测到的孔太少或只覆盖局部（秩不足）时外推不可靠，缺测孔改用整盘平均
    model_ok = len(pos) >= 60 and np.linalg.matrix_rank(Dm) == Dm.shape[1]
    pred_all = _design(xy_all) @ coef if model_ok else np.tile(raw.mean(0), (n, 1))
    if mode == "mean":
        raw_all = np.tile(raw.mean(0), (n, 1))
    elif mode == "model":
        if not model_ok:
            raise ValueError(f"几何模型需要至少 60 个有效孔位且覆盖整盘（现有 {len(pos)} 个）")
        raw_all = pred_all
    else:
        mode = "hole"
        raw_all = pred_all.copy()
        raw_all[np.array(pos) - 1] = raw
    comp = (np.array(t)[None, :] - raw_all) @ Ji.T
    worst = float(np.abs(comp).max())
    if worst > max_mm:
        raise ValueError(f"补偿量最大 {worst:.3f} mm，超过上限 {max_mm} mm：请检查平台方向标定和托盘是否放好")
    resid = raw - Dm @ coef
    return {
        "version": 1, "time": datetime.now().isoformat(timespec="seconds"), "mode": mode,
        "target_px": [round(t[0], 1), round(t[1], 1)], "target_name": tname,
        "target_margins_px": {CQ.CAM_CN[c]: round(margins[c], 1) for c in CQ.CAMS},
        "J_px_per_mm": J.round(3).tolist(), "n_measured": len(pos), "suspect_holes": suspect,
        "holes": {str(i + 1): [round(float(comp[i, 0]), 4), round(float(comp[i, 1]), 4)] for i in range(n)},
        "stats": {
            "raw_mean_px": raw.mean(0).round(1).tolist(), "raw_std_px": raw.std(0).round(1).tolist(),
            "model_resid_std_px": resid.std(0).round(1).tolist(),
            "comp_mean_um": (comp.mean(0) * 1000).round(1).tolist(),
            "comp_range_um": [(comp.min(0) * 1000).round(1).tolist(), (comp.max(0) * 1000).round(1).tolist()],
        },
    }


def summary_text(c: dict) -> str:
    s = c["stats"]
    mode_cn = {"hole": "逐孔", "model": "几何模型", "mean": "整盘平均"}.get(c["mode"], c["mode"])
    m = c["target_margins_px"]
    return (f"拍摄位置补偿已生成（{mode_cn}，{c['n_measured']} 孔）：整盘平均补偿 x {s['comp_mean_um'][0]:+.0f} µm、"
            f"y {s['comp_mean_um'][1]:+.0f} µm；元件目标位置 = {c['target_name']}（焦面坐标 {c['target_px'][0]:+.0f}/"
            f"{c['target_px'][1]:+.0f} px），该点余量 焦后 {m['焦后']:.0f}、焦面 {m['焦面']:.0f}、焦前 {m['焦前']:.0f} px。"
            + (f"孔 {', '.join(map(str, c['suspect_holes']))} 轮廓拟合异常，按整盘模型补。" if c.get("suspect_holes") else "")
            + "请再点“自检”确认")


def save_comp(root: str, comp: dict, source: str = "") -> str:
    d = calib_dir(root)
    path = os.path.join(d, COMP_FILE)
    if os.path.exists(path):
        shutil.copy2(path, os.path.join(d, PREV_FILE))
    elif os.path.exists(os.path.join(d, PREV_FILE)):
        os.remove(os.path.join(d, PREV_FILE))          # 上一版是“无补偿”
    comp = dict(comp, source=source)
    _write(path, comp)
    return path


def undo_comp(root: str) -> str:
    d = calib_dir(root)
    cur, prev = os.path.join(d, COMP_FILE), os.path.join(d, PREV_FILE)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    if os.path.exists(cur):
        os.replace(cur, os.path.join(d, f"scan_compensation_undone_{stamp}.json"))
    if os.path.exists(prev):
        os.replace(prev, cur)
        return "已恢复上一版拍摄位置补偿"
    return "已撤销，扫描不再加拍摄位置补偿"


def load_comp(root: str) -> Optional[dict]:
    if not enabled():
        return None
    c = _read(os.path.join(calib_dir(root), COMP_FILE))
    if not c or "holes" not in c:
        return None
    return c


def offset_for(comp: Optional[dict], hole: int) -> Tuple[float, float]:
    if not comp:
        return 0.0, 0.0
    v = comp["holes"].get(str(int(hole)))
    return (float(v[0]), float(v[1])) if v else (0.0, 0.0)


def apply(xy_list, comp: Optional[dict]):
    """名义坐标（getposxy，已取整到 0.1 mm）+ 每孔补偿（mm，不取整）。"""
    if not comp:
        return list(xy_list)
    return [(round(x + offset_for(comp, i + 1)[0], 4), round(y + offset_for(comp, i + 1)[1], 4))
            for i, (x, y) in enumerate(xy_list)]
