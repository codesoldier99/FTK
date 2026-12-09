"""三相机采图质量：纳入（切边）、曝光、托盘定位、焦面分配（参考）。

工厂检测流程（image_processor_updown）和离线工具（tools/camera_quality_check.py）共用。
只做测量和记录，不改变 OK/NG 判定（除非显式打开 XXP_FOV_CUT_NG）。

坐标约定：三张图都已配准到焦面相机坐标；顺序 [焦后, 焦面, 焦前]，单应矩阵 H 把原图坐标映射到焦面坐标。

测量可靠性（2026-12-06 第 7/8/9 轮 432 组实测）：
  - 纳入/切边：解析计算，可靠。元件外圆来自 detect_geometry_robust（托盘亮环内侧的细线）。
  - 托盘定位：可靠。
  - 焦面分配、配准：生产图测不出来。三台相机都能看到的亮点几乎没有（共视率 0–2%）：三台相机对焦在
    透明元件的不同深度，各自看到不同深度的颗粒。确认焦面需要 Z 向扫焦或磨砂楔形标定片。亮点统计只作参考。
  - 不用元件边缘评估配准：边缘和表面不在同一高度，有视差。
"""
import csv
import json
import os
import threading

import cv2
import numpy as np

CAMS = ("back", "focus", "front")
CAM_CN = {"back": "焦后", "focus": "焦面", "front": "焦前"}

MARGIN_WARN_PX = 15.0     # 元件到画面边框余量 < 15 px 预警，< 0 为切边
SAT_WARN = 0.01           # 元件内饱和像素 > 1% 预警
OFFSET_WARN_PX = 25.0     # 托盘整盘偏移 > 25 px 预警（居中余量只有约 44 px）
EARLY_N = 5               # 前 5 个位置做一次早期预警


def _env_on(name, default="1"):
    return os.environ.get(name, default).strip().lower() not in ("0", "false", "no", "off", "")


# ---------------------------------------------------------------- 单位置测量

def piece_coverage(center, radius, Hs, raw_shapes, n=720):
    """元件外圆（焦面坐标）映射回各相机原图，返回 {margin_c, cut_frac_c}。
    margin < 0 表示被画面边框切掉的深度（px）；cut_frac 为外圆落在画面外的比例。"""
    cx, cy = center
    th = np.linspace(0, 2 * np.pi, n, endpoint=False)
    circ = np.column_stack([cx + radius * np.cos(th), cy + radius * np.sin(th), np.ones_like(th)])
    out = {}
    for c, H, shp in zip(CAMS, Hs, raw_shapes):
        q = circ @ np.linalg.inv(np.asarray(H, np.float64)).T
        q = q[:, :2] / q[:, 2:3]
        hh, ww = shp[:2]
        m = np.minimum.reduce([q[:, 0], q[:, 1], ww - 1 - q[:, 0], hh - 1 - q[:, 1]])
        out[f"margin_{c}"] = round(float(m.min()), 1)
        out[f"cut_frac_{c}"] = round(float((m < 0).mean()), 4)
    return out


def side_valid_masks(Hs, raw_shapes, ref_shape, erode_px=3):
    """各相机原图视场在焦面坐标下的有效区域（bool）。焦面相机全图有效。"""
    h, w = ref_shape[:2]
    masks = []
    for H, shp in zip(Hs, raw_shapes):
        if np.allclose(H, np.eye(3)):
            masks.append(np.ones((h, w), bool))
            continue
        ones = np.full(shp[:2], 255, np.uint8)
        m = cv2.warpPerspective(ones, np.asarray(H, np.float64), (w, h), flags=cv2.INTER_NEAREST,
                                borderMode=cv2.BORDER_CONSTANT, borderValue=0)
        if erode_px > 0:
            m = cv2.erode(m, np.ones((2 * erode_px + 1, 2 * erode_px + 1), np.uint8))
        masks.append(m > 0)
    return masks


def exposure(grays, center, radius):
    cx, cy = center
    h, w = grays[1].shape[:2]
    yy, xx = np.ogrid[0:h, 0:w]
    inside = (xx - cx) ** 2 + (yy - cy) ** 2 < (0.97 * radius) ** 2
    out = {}
    for c, g in zip(CAMS, grays):
        v = g[inside]
        out[f"sat_{c}"] = round(float((v >= 250).mean()), 5)
        out[f"p99_{c}"] = int(np.percentile(v, 99))
    return out


def _spot_sharp(im, x, y, search=24, half=10):
    h, w = im.shape
    x0, y0 = int(round(x)), int(round(y))
    if x0 - search - half < 0 or y0 - search - half < 0 or x0 + search + half >= w or y0 + search + half >= h:
        return None
    win = im[y0 - search - half:y0 + search + half + 1, x0 - search - half:x0 + search + half + 1].astype(np.float32)
    dog = cv2.GaussianBlur(win, (0, 0), 1.2) - cv2.GaussianBlur(win, (0, 0), 5)
    c = dog[half:-half, half:-half]
    j = np.unravel_index(int(c.argmax()), c.shape)
    py, px = j[0] + half, j[1] + half
    pat = win[py - half:py + half + 1, px - half:px + half + 1]
    q = np.clip(pat - np.percentile(pat, 30), 0, None)
    pk = float(q[half - 1:half + 2, half - 1:half + 2].max())
    if pk < 6:
        return None
    return pk / (float(q.sum()) + 1e-6), float(px - search - half), float(py - search - half), pk


def z_from_three(s):
    """三点 ln s 抛物线顶点：焦后 -1，焦面 0，焦前 +1；截断到 [-1.5, 1.5]。"""
    L = np.log(np.maximum(np.asarray(s, np.float64), 1e-9))
    a = (L[0] + L[2] - 2 * L[1]) / 2
    b = (L[2] - L[0]) / 2
    if a < -1e-3:
        return float(np.clip(-b / (2 * a), -1.5, 1.5))
    return float(np.sign(b) * 1.5)


def _spot_peaks(g, center, radius, max_spots=150, thr=12.0):
    """一张图里元件内的点状亮点（DoG 局部极大），返回 (xs, ys, dog)。"""
    cx, cy = center
    h, w = g.shape[:2]
    f = g.astype(np.float32)
    dog = cv2.GaussianBlur(f, (0, 0), 1.5) - cv2.GaussianBlur(f, (0, 0), 6)
    yy, xx = np.ogrid[0:h, 0:w]
    inside = (xx - cx) ** 2 + (yy - cy) ** 2 < (0.92 * radius) ** 2
    loc = (dog == cv2.dilate(dog, np.ones((15, 15), np.uint8))) & inside & (dog > thr)
    ys, xs = np.nonzero(loc)
    order = np.argsort(-dog[ys, xs])[:max_spots]
    return xs[order], ys[order], dog


def spot_focus(grays, center, radius, max_spots=150, match_px=3.0, peak_min=6.0):
    """点状亮点（参考）。每台相机各自找亮点，再看同一个点在焦面相机里是否也有峰（≤ match_px）。
    只有三台相机都能看到的点（共视点）才能比较清晰度、做三点测焦。
    2026-12-06 实测：共视点几乎没有（焦后/焦前与焦面的共视率 0–2%）。三台相机对焦在透明元件的不同深度，
    各自看到的是不同深度的颗粒，所以生产图测不出焦面分配，需要标定片或 Z 向扫焦。"""
    peaks = [_spot_peaks(g, center, radius, max_spots) for g in grays]
    r = int(np.ceil(match_px))
    out = {}
    cand = []
    for i, c in enumerate(CAMS):
        xs, ys, _ = peaks[i]
        out[f"spots_{c}"] = int(len(xs))
        if c == "focus":
            cand += list(zip(xs, ys))
            continue
        dg = peaks[1][2]
        hit = 0
        for x, y in zip(xs, ys):
            win = dg[max(y - r, 0):y + r + 1, max(x - r, 0):x + r + 1]
            if win.size and win.max() > peak_min:
                hit += 1
                cand.append((x, y))
        out[f"covis_{c}"] = round(hit / len(xs), 3) if len(xs) else None
    S, seen = [], set()
    for x, y in cand:
        key = (int(x) // 4, int(y) // 4)
        if key in seen:
            continue
        seen.add(key)
        m = [_spot_sharp(g, x, y, search=r + 1) for g in grays]
        if any(t is None for t in m):
            continue
        if max(np.hypot(t[1] - m[1][1], t[2] - m[1][2]) for t in m) > match_px:
            continue
        S.append([t[0] for t in m])
    out["n_spots"] = len(S)            # 三台相机都看得到的点
    if len(S) >= 5:
        S = np.array(S)
        best = np.bincount(S.argmax(1), minlength=3) / len(S)
        z = np.array([z_from_three(s) for s in S])
        for i, c in enumerate(CAMS):
            out[f"sharp_{c}"] = round(float(np.median(S[:, i])), 5)
            out[f"best_{c}"] = round(float(best[i]), 3)
        out["z_med"] = round(float(np.median(z)), 2)
    return out


def analyze_position(grays, Hs, raw_shapes, geom=None, spots=True):
    """grays：[焦后, 焦面, 焦前]，已配准到焦面坐标的灰度图；geom：detect_geometry_robust 的结果（可复用融合时的）。"""
    if geom is None:
        from Algorithm.Regis_Fusion import Regis_Fusion_lixian as RF
        geom = RF.detect_geometry_robust(grays[1], [grays[2]])
    h, w = grays[1].shape[:2]
    rec = {"flat_ok": bool(geom.get("flat_ok", False)), "flat_phi": round(float(geom.get("phi_deg", -1) or -1), 1)}
    if geom.get("reason"):
        rec["error"] = "未找到元件(" + str(geom["reason"]) + ")"
        return rec
    cx, cy = geom["center"]
    R = float(geom["radius"])
    rec.update(cx=round(cx, 1), cy=round(cy, 1), R=round(R, 1), off_x=round(cx - w / 2.0, 1), off_y=round(cy - h / 2.0, 1))
    rec.update(piece_coverage((cx, cy), R, Hs, raw_shapes))
    rec.update(exposure(grays, (cx, cy), R))
    if spots:
        rec.update(spot_focus(grays, (cx, cy), R))
    return rec


def status_of(rec):
    """(结论, 说明)：通过 / 预警 / 切边 / 失败。"""
    if rec.get("error"):
        return "失败", rec["error"]
    msgs = []
    for c in CAMS:
        mg = rec.get(f"margin_{c}")
        if mg is not None and mg < 0:
            msgs.append(f"{CAM_CN[c]}切边{-mg:.0f}px")
        elif mg is not None and mg < MARGIN_WARN_PX:
            msgs.append(f"{CAM_CN[c]}余量{mg:.0f}px")
        if rec.get(f"sat_{c}", 0) > SAT_WARN:
            msgs.append(f"{CAM_CN[c]}饱和{rec[f'sat_{c}'] * 100:.1f}%")
    level = "切边" if any("切边" in m for m in msgs) else ("预警" if msgs else "通过")
    return level, "；".join(msgs)


def fov_alignment(Hs, shape=(2048, 2048)):
    """侧相机原图中心映射到焦面坐标后的偏移、倍率、旋转。"""
    h, w = shape[:2]
    out = {}
    for c, H in zip(CAMS, Hs):
        if c == "focus":
            continue
        H = np.asarray(H, np.float64)
        p = H @ np.array([w / 2.0, h / 2.0, 1.0])
        p = p[:2] / p[2] - np.array([w / 2.0, h / 2.0])
        A = H[:2, :2] / H[2, 2]
        out[c] = {"dx": round(float(p[0]), 1), "dy": round(float(p[1]), 1), "dist": round(float(np.hypot(*p)), 1),
                  "scale": round(float(np.sqrt(abs(np.linalg.det(A)))), 4),
                  "rot_deg": round(float(np.degrees(np.arctan2(A[1, 0], A[0, 0]))), 2)}
    return out


# ---------------------------------------------------------------- 整盘汇总

CSV_KEYS = (["pos", "结论", "说明", "off_x", "off_y", "R", "flat_ok", "flat_phi"]
            + [f"{k}_{c}" for k in ("margin", "cut_frac", "sat", "p99") for c in CAMS]
            + [f"spots_{c}" for c in CAMS] + ["covis_back", "covis_front", "n_spots"]
            + [f"{k}_{c}" for k in ("sharp", "best") for c in CAMS] + ["z_med", "error"]
            + ["comp_dx_mm", "comp_dy_mm"])     # 扫描时叠加的拍摄位置补偿（mm），见 Algorithm/scan_comp.py


def summarize(records, Hs=None, image_shape=(2048, 2048), title="三相机采图质量汇总"):
    """records：每位置一个 dict（含 pos）。返回 (markdown, summary_dict)。"""
    ok = [r for r in records if not r.get("error")]
    L = [f"# {title}\n", f"位置数 {len(records)}，成功 {len(ok)}，失败 {len(records) - len(ok)}\n"]
    summ = {"n": len(records), "n_ok": len(ok)}
    levels = [status_of(r)[0] for r in records]
    summ["levels"] = {k: levels.count(k) for k in ("通过", "预警", "切边", "失败")}
    if not ok:
        return "\n".join(L), summ
    half = min(image_shape[:2]) / 2.0
    Rm = float(np.median([r["R"] for r in ok]))
    summ["R_med"] = round(Rm, 1)
    summ["margin_centered"] = round(half - Rm, 1)

    L.append("## 1. 元件是否完整在画面内\n")
    L.append(f"| 相机 | 切边位置数 | 余量 < {MARGIN_WARN_PX:.0f} px | 余量 p5 / 中位 / p95 (px) |")
    L.append("|---|---|---|---|")
    for c in CAMS:
        m = np.array([r[f"margin_{c}"] for r in ok])
        L.append(f"| {CAM_CN[c]} | {(m < 0).sum()} / {len(m)} | {(m < MARGIN_WARN_PX).sum()} | "
                 f"{np.percentile(m, 5):.0f} / {np.median(m):.0f} / {np.percentile(m, 95):.0f} |")
        summ[f"cut_{c}"] = int((m < 0).sum())
    L.append(f"\n元件半径中位 {Rm:.0f} px，元件居中时每边余量约 {half - Rm:.0f} px。\n")
    if Hs is not None:
        fa = fov_alignment(Hs, image_shape)
        summ["fov"] = fa
        L.append("三台相机视场是否对中（侧相机画面中心映射到焦面坐标后的偏移）：\n")
        L.append("| 相机 | 偏移 x / y (px) | 合计 (px) | 倍率 | 旋转 |")
        L.append("|---|---|---|---|---|")
        warns = []
        for c, v in fa.items():
            L.append(f"| {CAM_CN[c]} | {v['dx']:+.0f} / {v['dy']:+.0f} | {v['dist']:.0f} | {v['scale']:.4f} | {v['rot_deg']:.1f}° |")
            if v["dist"] > 0.5 * (half - Rm):
                warns.append(f"\n**预警：{CAM_CN[c]}相机视场中心偏 {v['dist']:.0f} px，占去一半以上的余量，建议机械调整。**")
        L += warns + [""]

    L.append("## 2. 托盘定位（元件中心 − 画面中心，焦面相机坐标）\n")
    off = np.array([[r["off_x"], r["off_y"]] for r in ok])
    med = np.median(off, 0)
    res = off - med
    radii = np.array([r["R"] for r in ok])
    cut_now = int(((half - radii) - np.abs(off).max(1) < 0).sum())
    cut_after = int(((half - radii) - np.abs(res).max(1) < 0).sum())
    summ.update(offset_px=med.round(1).tolist(), resid_std_px=res.std(0).round(1).tolist(),
                cut_by_offset_now=cut_now, cut_after_comp=cut_after)
    L.append(f"- 整盘平均偏移：x {med[0]:+.0f} px，y {med[1]:+.0f} px（建议的拍摄位置补偿量，换算到运动轴需乘像元尺寸并注意方向）")
    L.append(f"- 去掉整盘偏移后，各孔位的残余偏差 std：x {res[:, 0].std():.0f} px，y {res[:, 1].std():.0f} px")
    L.append(f"- 焦面相机按中心偏移估算的切边位置数：现在 {cut_now}，补偿整盘偏移后 {cut_after}\n")
    if np.hypot(*med) > OFFSET_WARN_PX:
        L.append(f"**预警：托盘整盘偏移 {np.hypot(*med):.0f} px，建议补偿拍摄位置。**\n")

    L.append("## 3. 点状亮点（参考）\n")
    have = [r for r in ok if "spots_focus" in r]
    if have:
        def med(k):
            v = [r[k] for r in have if r.get(k) is not None]
            return float(np.median(v)) if v else float("nan")
        L.append("| | 焦后 | 焦面 | 焦前 |")
        L.append("|---|---|---|---|")
        L.append("| 每位置亮点数（中位） | " + " | ".join(f"{med('spots_' + c):.0f}" for c in CAMS) + " |")
        L.append(f"| 在焦面相机里也能看到的比例 | {med('covis_back'):.0%} | — | {med('covis_front'):.0%} |")
        sp = [r for r in have if r.get("n_spots", 0) >= 5]
        summ.update(covis_back=med("covis_back"), covis_front=med("covis_front"), n_pos_covis=len(sp))
        if len(sp) >= 10:
            best = np.median([[r[f"best_{c}"] for c in CAMS] for r in sp], 0)
            summ["best_share"] = best.round(3).tolist()
            L.append("| 三台都能看到的点里，最清晰的占比 | " + " | ".join(f"{v:.0%}" for v in best) + " |")
            L.append(f"\n有 {len(sp)} 个位置有 ≥ 5 个三台相机都能看到的亮点。\n")
        else:
            L.append(f"\n三台相机都能看到的亮点不足（只有 {len(sp)} 个位置有 ≥ 5 个），**生产图无法评估焦面分配和配准**。"
                     "三台相机对焦在透明元件的不同深度，各自看到的是不同深度的颗粒，属正常现象。"
                     "要确认三台相机的焦面高度和间隔，需要用磨砂楔形标定片或做 Z 向扫焦。\n")
    else:
        L.append("未做亮点测量（XXP_CAMERA_QC_SPOTS=0 或 --no-spots）。\n")

    L.append("## 4. 结论\n")
    L.append(f"通过 {levels.count('通过')}，预警 {levels.count('预警')}，切边 {levels.count('切边')}，失败 {levels.count('失败')}。\n")
    return "\n".join(L), summ


class CameraQualityMonitor:
    """检测过程中逐位置记录，前 EARLY_N 个位置后做一次早期预警，整盘结束写汇总。线程安全。"""

    def __init__(self, out_dir, Hs=None, image_shape=(2048, 2048), early_n=EARLY_N):
        self.out_dir = out_dir
        self.Hs = Hs
        self.image_shape = image_shape
        self.early_n = early_n
        self.records = []
        self._early_done = False
        self._lock = threading.Lock()
        os.makedirs(out_dir, exist_ok=True)
        self.csv_path = os.path.join(out_dir, "逐位置.csv")
        with open(self.csv_path, "w", encoding="utf-8-sig", newline="") as fh:
            csv.DictWriter(fh, CSV_KEYS, extrasaction="ignore").writeheader()

    def add(self, pos, rec):
        """记录一个位置；需要早期预警时返回预警文字，否则返回 None。"""
        rec = dict(rec, pos=pos)
        lv, msg = status_of(rec)
        with self._lock:
            self.records.append(rec)
            with open(self.csv_path, "a", encoding="utf-8-sig", newline="") as fh:
                csv.DictWriter(fh, CSV_KEYS, extrasaction="ignore").writerow(dict(rec, 结论=lv, 说明=msg))
            if self._early_done or len(self.records) < self.early_n:
                return None
            self._early_done = True
            return self.early_warning()

    def early_warning(self):
        ok = [r for r in self.records if not r.get("error")]
        if not ok:
            return "相机质量：前几个位置都没有找到元件，请检查相机和托盘"
        msgs = []
        off = np.median([[r["off_x"], r["off_y"]] for r in ok], 0)
        if np.hypot(*off) > OFFSET_WARN_PX:
            msgs.append(f"托盘整盘偏移 x{off[0]:+.0f}/y{off[1]:+.0f} px")
        cut = sum(1 for r in ok if any(r.get(f"margin_{c}", 1) < 0 for c in CAMS))
        if cut:
            msgs.append(f"前 {len(ok)} 个位置中 {cut} 个有相机切边")
        sat = [c for c in CAMS if np.median([r.get(f"sat_{c}", 0) for r in ok]) > SAT_WARN]
        if sat:
            msgs.append("过曝：" + "、".join(CAM_CN[c] for c in sat))
        return ("相机质量预警：" + "；".join(msgs)) if msgs else None

    def finalize(self, title="三相机采图质量汇总"):
        with self._lock:
            recs = sorted(self.records, key=lambda r: r.get("pos", 0))
        md, summ = summarize(recs, self.Hs, self.image_shape, title)
        with open(os.path.join(self.out_dir, "汇总.md"), "w", encoding="utf-8") as fh:
            fh.write(md)
        with open(os.path.join(self.out_dir, "汇总.json"), "w", encoding="utf-8") as fh:
            json.dump(summ, fh, ensure_ascii=False, indent=2)
        return md, summ

    def short_text(self, summ):
        lv = summ.get("levels", {})
        s = f"相机质量：切边 {lv.get('切边', 0)}、预警 {lv.get('预警', 0)}、通过 {lv.get('通过', 0)}"
        if "offset_px" in summ:
            s += f"；整盘偏移 x{summ['offset_px'][0]:+.0f}/y{summ['offset_px'][1]:+.0f} px"
        return s
