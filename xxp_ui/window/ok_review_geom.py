# -*- coding: utf-8 -*-
"""外测真值审图的算法助手（界面无关，只依赖 OpenCV + numpy）。

- 拟圆、分区（A/B/C/D）、工厂规格判定：与工厂 image_processor_updown.py 同一套代码（见 ok_review_vendor.py）
- 平边与两个拐角：edge_geometry.analyze_edge 的 D 形模型
- 辅助视图：局部背景扣除、亮脊响应（σ=1.5 Hessian，与划痕校验同一实现）
- 算法候选框：背景扣除亮斑 + 亮脊线状目标 + 外缘几何崩口（灵敏度优先，误报多，只作提示）
- 三焦面：按外圆圆心粗对齐，再在框附近做局部匹配精调；给出每个焦面的清晰度与峰值亮度

结果按图缓存成 JSON（<缓存目录>/<键>.json），同一张图只算一次。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import cv2
import numpy as np

try:
    from . import ok_review_vendor as V
except ImportError:  # pragma: no cover
    import ok_review_vendor as V  # type: ignore

PX_UM = 1.375
ZONE_EDGES = [(0.333, "A"), (0.519, "B"), (0.815, "C"), (1.0, "D")]
CLS_EN = {0: "splash", 1: "chipping", 2: "scratch"}
LABEL_CLS = {"defect_pit": 0, "defect_chip": 1, "defect_scratch": 2}
GEOM_VERSION = 2


# ---------------------------------------------------------------- 几何：拟圆 + 平边 + 拐角
def geometry(gray: np.ndarray) -> dict:
    """返回 {'ok', 'center', 'radius', 'flat': {theta_deg, dist_px, corners, height_um, length_um} | None}"""
    try:
        _, ci = V.detect_and_mask_circle(gray)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
    if ci is None:
        return {"ok": False, "error": "拟圆失败（工厂规则此时默认该面 OK）"}
    cx, cy = (float(v) for v in ci["center"]); R = float(ci["radius"])
    out = {"ok": True, "center": [cx, cy], "radius": R, "flat": None}
    try:
        e = V.analyze_edge(gray.astype(np.float32), (cx, cy), R)
        if e.flat:
            th = np.radians(e.flat["theta_deg"]); d = float(e.flat["dist_um"]) / PX_UM
            n = np.array([np.cos(th), np.sin(th)]); t = np.array([-n[1], n[0]])
            h = np.sqrt(max(R * R - d * d, 0.0))
            c = np.array([cx, cy]) + d * n
            out["flat"] = {"theta_deg": float(e.flat["theta_deg"]), "dist_px": d,
                           "corners": [(c + h * t).tolist(), (c - h * t).tolist()],
                           "height_um": float(e.flat["height_um"]), "length_um": float(2 * h * PX_UM)}
        out["edge_chips"] = [{"bbox": [float(v) for v in c["bbox"]], "depth_um": float(c["depth_um"]),
                              "arc_um": float(c["arc_um"]), "spec_ng": bool(c["spec_ng"])} for c in e.chips]
        out["turning"] = float(e.turning)
    except Exception as ex:  # noqa: BLE001
        out["edge_error"] = str(ex)
    return out


def zone_of(cls: Optional[int], xyxy: Sequence[float], geo: Optional[dict]):
    """(分区字母, r/R)。与工厂 get_defect_region_ratio 一致：崩边按与 D 环带的面积重叠判定。"""
    if not geo or not geo.get("ok"):
        return "?", None
    ci = {"center": geo["center"], "radius": geo["radius"]}
    ratio = V.get_defect_region_ratio(CLS_EN.get(cls, "splash"), list(xyxy), ci)
    return V.get_region_label(ratio), float(ratio)


def size_um(xyxy: Sequence[float]):
    x1, y1, x2, y2 = xyxy
    return abs(x2 - x1) * PX_UM, abs(y2 - y1) * PX_UM


def corner_dist_deg(xyxy, geo) -> Optional[float]:
    """框中心到最近拐角的圆心角（度）；用于标出「拐角 ±5°」口径待定的缺口。"""
    if not geo or not geo.get("flat"):
        return None
    cx, cy = geo["center"]; bx = (xyxy[0] + xyxy[2]) / 2 - cx; by = (xyxy[1] + xyxy[3]) / 2 - cy
    a = np.degrees(np.arctan2(by, bx))
    ds = []
    for px, py in geo["flat"]["corners"]:
        ac = np.degrees(np.arctan2(py - cy, px - cx))
        ds.append(abs((a - ac + 180) % 360 - 180))
    return float(min(ds))


def spec_check(defects: List[dict], geo: Optional[dict]) -> dict:
    """按工厂分区微米规则判一面。defects: [{'cls':0/1/2, 'xyxy':[...]}]。
    返回 {'ng': bool, 'reasons': [..]}；拟圆失败时按 NG（2026-12-04 起与工厂代码一致，fail-closed）。"""
    if not geo or not geo.get("ok"):
        return {"ng": True, "reasons": ["外圆拟合失败，按 NG 处理"]}
    ci = {"center": geo["center"], "radius": geo["radius"]}
    all_d = []
    for d in defects:
        t = CLS_EN.get(d["cls"], "splash"); x1, y1, x2, y2 = d["xyxy"]
        all_d.append({"type": t, "size": (abs(x2 - x1), abs(y2 - y1)),
                      "region_ratio": V.get_defect_region_ratio(t, [x1, y1, x2, y2], ci), "xyxy": d["xyxy"]})
    reasons = []
    for d in all_d:
        ok, why = V.check_defect_in_region(d["type"], d["size"], d, all_d, d["region_ratio"], geo["radius"])
        if not ok and why not in reasons:
            reasons.append(why)
    return {"ng": bool(reasons), "reasons": reasons}


# ---------------------------------------------------------------- 辅助视图
def _robust_stretch(a: np.ndarray, mask: Optional[np.ndarray] = None, lo_z=-2.0, hi_z=12.0) -> np.ndarray:
    v = a[mask] if mask is not None and mask.any() else a.ravel()
    med = float(np.median(v)); mad = 1.4826 * float(np.median(np.abs(v - med))) + 1e-3
    z = (a - med) / mad
    return np.clip((z - lo_z) * (255.0 / (hi_z - lo_z)), 0, 255).astype(np.uint8)


def view_bgsub(gray: np.ndarray, sigma: float = 10.0) -> np.ndarray:
    """局部背景扣除：原图 − 大尺度高斯背景，按稳健噪声拉伸。暗弱小目标会更明显。"""
    f = gray.astype(np.float32)
    return _robust_stretch(f - cv2.GaussianBlur(f, (0, 0), sigma))


def view_ridge(gray: np.ndarray) -> np.ndarray:
    """亮脊响应（Hessian 最小特征值，σ=1.5）：线状亮目标（划痕、纤维）突出，点状和平坦区域被压下。"""
    return _robust_stretch(V.bright_ridge(gray.astype(np.float32)).astype(np.float32), lo_z=0.0, hi_z=25.0)


# ---------------------------------------------------------------- 算法候选
def _components(mask, score, minside=1, minarea=3):
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    out = []
    for i in range(1, n):
        x, y, w, h, a = (int(v) for v in st[i])
        if a >= minarea and max(w, h) >= minside:
            sub = score[y:y + h, x:x + w][lab[y:y + h, x:x + w] == i]
            out.append(([float(x), float(y), float(x + w), float(y + h)], float(sub.max())))
    return out


def candidates(gray: np.ndarray, geo: dict, cap: int = 30) -> List[dict]:
    """灵敏度优先的候选框。在 9.21 真值上：与 v31(conf≥0.10) 取并集后，
    麻点 199/199、崩边 146/168（v31 单独 122）、划痕 5/5 被覆盖；代价是每图约 50 个候选。"""
    if not geo or not geo.get("ok"):
        return []
    H, W = gray.shape
    cx, cy = geo["center"]; R = geo["radius"]
    yy, xx = np.mgrid[:H, :W]; rr = np.hypot(xx - cx, yy - cy)
    inner = rr < 0.95 * R; band = (rr >= 0.95 * R) & (rr < 1.02 * R)
    f = gray.astype(np.float32)
    d = f - cv2.GaussianBlur(f, (0, 0), 10)

    def z(img, m):
        v = img[m]; me = float(np.median(v)); s = 1.4826 * float(np.median(np.abs(v - me))) + 1e-3
        return (img - me) / s

    zi = z(d, inner); zb = z(d, band)
    blobs = sorted(_components((zi > 10) & inner, zi), key=lambda t: -t[1])[:cap]
    bblobs = sorted(_components((zb > 8) & band, zb, minside=6, minarea=12), key=lambda t: -t[1])[:max(1, cap // 3)]
    zr = z(V.bright_ridge(f).astype(np.float32), inner)
    ridges = sorted(_components((zr > 14) & inner, zr, minside=14, minarea=8), key=lambda t: -t[1])[:cap]
    out = [{"xyxy": b, "kind": "亮斑", "score": round(s, 1)} for b, s in blobs]
    out += [{"xyxy": b, "kind": "外缘亮斑", "score": round(s, 1)} for b, s in bblobs]
    out += [{"xyxy": b, "kind": "线状", "score": round(s, 1)} for b, s in ridges]
    for c in geo.get("edge_chips", []):
        if c["spec_ng"] or c["depth_um"] >= 8:
            out.append({"xyxy": c["bbox"], "kind": "外缘缺口", "score": round(c["depth_um"], 1)})
    return out


# ---------------------------------------------------------------- 三焦面
def plane_shift(geo_ref: Optional[dict], geo_other: Optional[dict]):
    """other 相对 ref 的平移 (dx, dy)：other 上的点 = ref 上的点 + (dx, dy)。按外圆圆心估计。"""
    if not geo_ref or not geo_other or not geo_ref.get("ok") or not geo_other.get("ok"):
        return None
    return [geo_other["center"][0] - geo_ref["center"][0], geo_other["center"][1] - geo_ref["center"][1]]


def _sharp(p: np.ndarray, inner: np.ndarray) -> float:
    """框内拉普拉斯能量（RMS）减去周围背景圈的能量。三个焦面曝光相同，直接比绝对值。"""
    lap = cv2.Laplacian(cv2.GaussianBlur(p, (0, 0), 0.8), cv2.CV_32F, ksize=3)
    a = float(np.sqrt(np.mean(lap[inner] ** 2))) if inner.any() else 0.0
    b = float(np.sqrt(np.mean(lap[~inner] ** 2))) if (~inner).any() else 0.0
    return max(a - b, 0.0)


def focus_profile(planes: Dict[str, np.ndarray], xyxy: Sequence[float], shifts: Dict[str, Optional[list]],
                  search: int = 20) -> Dict[str, dict]:
    """框在三个焦面上的清晰度（拉普拉斯能量 / 局部亮度幅度）与峰值亮度。
    焦前/焦后先按外圆平移，再在 ±search px 内用归一化互相关精调。"""
    ref = planes.get("焦面")
    if ref is None:
        return {}
    x1, y1, x2, y2 = xyxy
    s = max(x2 - x1, y2 - y1)
    pad = int(max(12, 0.6 * s))
    X1, Y1, X2, Y2 = int(x1) - pad, int(y1) - pad, int(np.ceil(x2)) + pad, int(np.ceil(y2)) + pad
    H, W = ref.shape
    X1, Y1, X2, Y2 = max(X1, 0), max(Y1, 0), min(X2, W), min(Y2, H)
    if X2 - X1 < 8 or Y2 - Y1 < 8:
        return {}
    tpl = cv2.GaussianBlur(ref[Y1:Y2, X1:X2].astype(np.float32), (0, 0), 2)
    out = {}
    for name, img in planes.items():
        if img is None:
            continue
        if name == "焦面":
            dx = dy = 0.0; score = 1.0
        else:
            sh = shifts.get(name) or [0.0, 0.0]
            ox, oy = int(round(sh[0])), int(round(sh[1]))
            sx1, sy1 = X1 + ox - search, Y1 + oy - search
            sx2, sy2 = X2 + ox + search, Y2 + oy + search
            if sx1 < 0 or sy1 < 0 or sx2 > img.shape[1] or sy2 > img.shape[0]:
                dx, dy, score = float(ox), float(oy), None
            else:
                srch = cv2.GaussianBlur(img[sy1:sy2, sx1:sx2].astype(np.float32), (0, 0), 2)
                res = cv2.matchTemplate(srch, tpl, cv2.TM_CCOEFF_NORMED)
                _, score, _, loc = cv2.minMaxLoc(res)
                dx, dy = float(ox - search + loc[0]), float(oy - search + loc[1])
        ix, iy = int(round(dx)), int(round(dy))
        a1, b1, a2, b2 = X1 + ix, Y1 + iy, X2 + ix, Y2 + iy
        if a1 < 0 or b1 < 0 or a2 > img.shape[1] or b2 > img.shape[0]:
            continue
        p = img[b1:b2, a1:a2].astype(np.float32)
        inner = np.zeros(p.shape, bool)
        g = 2  # 框外扩 2 px 算作目标区域
        inner[max(int(y1) - Y1 - g, 0):int(np.ceil(y2)) - Y1 + g + 1, max(int(x1) - X1 - g, 0):int(np.ceil(x2)) - X1 + g + 1] = True
        peak = float(p[inner].max() - np.median(p[~inner])) if inner.any() and (~inner).any() else 0.0
        out[name] = {"sharp": round(_sharp(p, inner), 2), "peak": round(peak, 1), "dx": dx, "dy": dy,
                     "match": None if score is None else round(float(score), 3)}
    return out


def focus_verdict(prof: Dict[str, dict]) -> str:
    if len(prof) < 2 or "焦面" not in prof:
        return ""
    best = max(prof, key=lambda k: prof[k]["sharp"])
    f = prof["焦面"]["sharp"]
    others = [v["sharp"] for k, v in prof.items() if k != "焦面"]
    if max(prof[k]["sharp"] for k in prof) < 1.0:
        return "目标太弱，三个焦面都几乎没有细节 → 无法据此判断"
    if best == "焦面" and f > 1.3 * max(others):
        return "焦面最清晰 → 位于被检表面"
    if best != "焦面" and prof[best]["sharp"] > 1.3 * f:
        return f"{best}最清晰 → 可能不在被检表面（另一面、托盘或离焦光斑）"
    return "三个焦面清晰度接近 → 无法据此判断"


# ---------------------------------------------------------------- 缓存
class AlgoCache:
    """每张图一个 JSON：几何、候选、焦前/焦后相对焦面的平移。"""

    def __init__(self, cache_dir):
        self.dir = Path(cache_dir)

    def _path(self, key: str) -> Path:
        return self.dir / (key + ".json")

    def load(self, key: str) -> dict:
        p = self._path(key)
        if p.exists():
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                if d.get("version") == GEOM_VERSION:
                    return d
            except Exception:
                pass
        return {}

    def save(self, key: str, d: dict):
        d["version"] = GEOM_VERSION; d["time"] = time.strftime("%Y-%m-%d %H:%M:%S")
        p = self._path(key); p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp"); tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)

    def compute(self, key: str, planes_paths: Dict[str, Path], reader, want_cands=True) -> dict:
        """planes_paths: {'焦面': path, '焦前': path, '焦后': path}；reader(path) -> gray。"""
        d = self.load(key)
        changed = False
        g = None
        if "geo" not in d:
            g = reader(planes_paths["焦面"]); d["geo"] = geometry(g); changed = True
        if want_cands and "cands" not in d:
            g = g if g is not None else reader(planes_paths["焦面"])
            d["cands"] = candidates(g, d["geo"]); changed = True
        if "shifts" not in d:
            d["shifts"] = {}
            for pl in ("焦前", "焦后"):
                if pl in planes_paths:
                    d["shifts"][pl] = plane_shift(d["geo"], geometry(reader(planes_paths[pl])))
            changed = True
        if changed:
            self.save(key, d)
        return d
