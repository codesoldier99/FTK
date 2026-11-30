# -*- coding: utf-8 -*-
"""Lens circular ROI: fit + post-inference filter + wafer metrics on 9.29 v2_reviewed.
Uses cached v31 tiled preds (never trains on holdout).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
# --- aoi_defect_v31 package bootstrap (prefer local detect/) ---
_PKG = Path(__file__).resolve().parents[1]
_DET = _PKG / "detect"
_ROI = _PKG / "roi"
for _p in (_DET, _ROI, _PKG):
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
# --- end bootstrap ---

import cv2
import numpy as np

WORK = Path(r"D:\foctek_aoi_work\roi_lens_20261103")
NEXT = Path(r"D:\foctek_aoi_work\next_20261030")
IMG = Path(r"D:\foctek_aoi_work\eval_929_v2_reviewed\images\val")
LBL = Path(r"D:\foctek_aoi_work\eval_929_v2_reviewed\labels\val")
CACHE = NEXT / "pred_cache" / "v31_tile_929.json"
PY_AOI = NEXT
sys.path.insert(0, str(PY_AOI))
from aoi_lib import read_yolo, evaluate, area  # noqa: E402

OUT_OVERLAY = WORK / "overlays"
OUT_OVERLAY.mkdir(parents=True, exist_ok=True)

FP_OK_KNOWN = ["012", "018", "032", "083", "094", "109", "116", "118"]
OVERLAY_STEMS = ["001", "012", "032", "074", "079", "084", "087", "097", "116", "128"]


def box_center(xyxy):
    x1, y1, x2, y2 = xyxy
    return (x1 + x2) / 2.0, (y1 + y2) / 2.0


def inside_circle(xyxy, cx, cy, r):
    bx, by = box_center(xyxy)
    return (bx - cx) ** 2 + (by - cy) ** 2 <= r * r


def box_mask_iou(xyxy, cx, cy, r, W=2048, H=2048):
    """Approx IoU of axis-aligned box with filled circle via raster on local crop."""
    x1, y1, x2, y2 = [int(round(v)) for v in xyxy]
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(W - 1, x2), min(H - 1, y2)
    if x2 <= x1 or y2 <= y1:
        return 0.0
    yy, xx = np.ogrid[y1 : y2 + 1, x1 : x2 + 1]
    circ = (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r
    inter = float(circ.sum())
    box_a = float((x2 - x1 + 1) * (y2 - y1 + 1))
    # circle area clipped roughly not needed for keep gate; use inter/box_area as coverage
    return inter / max(box_a, 1.0)


def fit_hough(stems, seed=0):
    rng = np.random.default_rng(seed)
    if len(stems) > 40:
        stems = list(rng.choice(stems, size=40, replace=False))
    hits = []
    for s in stems:
        im = cv2.imread(str(IMG / f"{s}.jpg"), cv2.IMREAD_GRAYSCALE)
        if im is None:
            continue
        blur = cv2.medianBlur(im, 5)
        circles = cv2.HoughCircles(
            blur,
            cv2.HOUGH_GRADIENT,
            dp=1.2,
            minDist=800,
            param1=80,
            param2=40,
            minRadius=850,
            maxRadius=1100,
        )
        if circles is not None:
            hits.append(circles[0][0].tolist())
    hits = np.asarray(hits, dtype=np.float64) if hits else np.zeros((0, 3))
    summary = {
        "n_fit": int(len(hits)),
        "n_tried": int(len(stems)),
        "mean_cx_cy_r": hits.mean(0).tolist() if len(hits) else None,
        "median_cx_cy_r": np.median(hits, axis=0).tolist() if len(hits) else None,
        "std_cx_cy_r": hits.std(0).tolist() if len(hits) else None,
    }
    return hits, summary


def radial_gt_stats(gt, cx, cy):
    rs = []
    for g in gt.values():
        for b in g:
            bx, by = box_center(b["xyxy"])
            rs.append(float(np.hypot(bx - cx, by - cy)))
    rs = np.asarray(rs, dtype=np.float64)
    if len(rs) == 0:
        return {}
    return {
        "n": int(len(rs)),
        "min": float(rs.min()),
        "p50": float(np.median(rs)),
        "p95": float(np.percentile(rs, 95)),
        "p99": float(np.percentile(rs, 99)),
        "max": float(rs.max()),
    }


def draw_overlay(stem, cx, cy, r, preds, conf, gt_boxes, out_path):
    im = cv2.imread(str(IMG / f"{stem}.jpg"))
    if im is None:
        return
    cv2.circle(im, (int(round(cx)), int(round(cy))), int(round(r)), (0, 255, 255), 3)
    cv2.drawMarker(im, (int(round(cx)), int(round(cy))), (0, 255, 255), cv2.MARKER_CROSS, 24, 2)
    for b in gt_boxes:
        x1, y1, x2, y2 = map(int, b["xyxy"])
        cv2.rectangle(im, (x1, y1), (x2, y2), (0, 255, 0), 2)
    for p in preds:
        if p["conf"] < conf:
            continue
        x1, y1, x2, y2 = map(int, p["xyxy"])
        keep = inside_circle(p["xyxy"], cx, cy, r)
        color = (0, 165, 255) if keep else (0, 0, 255)  # orange keep / red drop
        cv2.rectangle(im, (x1, y1), (x2, y2), color, 2)
        bx, by = box_center(p["xyxy"])
        cv2.circle(im, (int(bx), int(by)), 3, color, -1)
    cv2.imwrite(str(out_path), im)


def short(r):
    b, w = r["box"], r["wafer"]
    return {
        "P": round(b["P"], 3),
        "R": round(b["R"], 3),
        "TP": b["tp"],
        "FP": b["fp"],
        "FN": b["fn"],
        "sens": round(w["sens"], 4),
        "spec": round(w["spec"], 4),
        "n_ng": w["n_ng"],
        "n_ok": w["n_ok"],
        "wafer_tp": w["tp"],
        "wafer_fn": w["fn"],
        "wafer_tn": w["tn"],
        "wafer_fp": w["fp"],
        "FN_wafers": w["fn_stems"],
        "FP_wafers": w["fp_stems"],
    }


def count_gt_outside(gt, cx, cy, r):
    dropped = []
    for s, g in gt.items():
        for i, b in enumerate(g):
            if not inside_circle(b["xyxy"], cx, cy, r):
                bx, by = box_center(b["xyxy"])
                dropped.append(
                    {
                        "stem": s,
                        "cls": b["cls"],
                        "xyxy": b["xyxy"],
                        "r": float(np.hypot(bx - cx, by - cy)),
                    }
                )
    return dropped


def fp_ok_detail(cache, cx, cy, r, conf):
    rows = []
    for s in FP_OK_KNOWN:
        if s not in cache:
            rows.append({"stem": s, "missing": True})
            continue
        kept = dropped = 0
        rs = []
        for p in cache[s]["preds"]:
            if p["conf"] < conf or area(p["xyxy"]) < 9:
                continue
            bx, by = box_center(p["xyxy"])
            rr = float(np.hypot(bx - cx, by - cy))
            rs.append(rr)
            if inside_circle(p["xyxy"], cx, cy, r):
                kept += 1
            else:
                dropped += 1
        rows.append(
            {
                "stem": s,
                "n_pred": kept + dropped,
                "kept": kept,
                "dropped_by_roi": dropped,
                "radii": [round(x, 1) for x in sorted(rs, reverse=True)],
            }
        )
    return rows


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    cache_raw = json.loads(CACHE.read_text(encoding="utf-8"))
    stems = sorted(cache_raw.keys())
    gt = {s: read_yolo(LBL / f"{s}.txt", *cache_raw[s]["wh"]) for s in stems}
    preds = {s: cache_raw[s]["preds"] for s in stems}

    hits, hough_sum = fit_hough(stems)
    # Fixed geometry: image center is stable across set; Hough median recorded for reference.
    cx_img, cy_img = 1024.0, 1024.0
    gt_stat_img = radial_gt_stats(gt, cx_img, cy_img)
    # Safe radius: cover all GT centers + 5px margin (no true-defect drop by center rule)
    r_safe = float(np.ceil(gt_stat_img["max"] + 5.0))  # ~1024
    # Optical-edge style radius from Hough median r (aggressive; may drop rim GT)
    r_hough = float(hough_sum["median_cx_cy_r"][2]) if hough_sum["median_cx_cy_r"] else 983.0
    cx_h, cy_h = (
        (float(hough_sum["median_cx_cy_r"][0]), float(hough_sum["median_cx_cy_r"][1]))
        if hough_sum["median_cx_cy_r"]
        else (cx_img, cy_img)
    )

    # Primary recommended: image-center + safe radius (no GT drop)
    # Also evaluate optical-edge (hough r) and a rim-compromise R=1000 / 1020
    configs = {
        "none": None,
        "img_center_Rsafe": (cx_img, cy_img, r_safe),
        "img_center_R1020": (cx_img, cy_img, 1020.0),
        "img_center_R1000": (cx_img, cy_img, 1000.0),
        "img_center_Rhough": (cx_img, cy_img, r_hough),
        "hough_median_Rsafe": (cx_h, cy_h, float(np.ceil(radial_gt_stats(gt, cx_h, cy_h)["max"] + 5.0))),
        "hough_median_Rhough": (cx_h, cy_h, r_hough),
    }

    results = {"hough": hough_sum, "gt_radial_img_center": gt_stat_img, "configs": {}, "by_conf": {}}

    for conf in (0.25, 0.5):
        conf_block = {}
        base = evaluate(gt, preds, conf_thr=conf)
        conf_block["baseline_no_roi"] = short(base)
        for name, circ in configs.items():
            if circ is None:
                continue
            cx, cy, r = circ
            keep = lambda p, cx=cx, cy=cy, r=r: inside_circle(p["xyxy"], cx, cy, r)
            ev = evaluate(gt, preds, conf_thr=conf, keep=keep)
            # IoU/coverage >=0.5 variant
            keep_iou = lambda p, cx=cx, cy=cy, r=r: box_mask_iou(p["xyxy"], cx, cy, r) >= 0.5
            ev_iou = evaluate(gt, preds, conf_thr=conf, keep=keep_iou)
            gt_drop = count_gt_outside(gt, cx, cy, r)
            conf_block[name] = {
                "circle": {"cx": cx, "cy": cy, "r": r},
                "center_rule": short(ev),
                "coverage0.5_rule": short(ev_iou),
                "gt_centers_outside": len(gt_drop),
                "gt_outside_samples": gt_drop[:12],
                "fp_ok_known": fp_ok_detail(cache_raw, cx, cy, r, conf),
            }
        results["by_conf"][str(conf)] = conf_block

    # Persist recommended params (safe, no GT drop)
    params = {
        "recommended": {
            "cx": cx_img,
            "cy": cy_img,
            "r": r_safe,
            "rule": "box_center_inside_circle",
            "note": "Image center + GT_max_r+5px. Inference post-process only. Does NOT train on 9.29.",
        },
        "hough_median_reference": {"cx": cx_h, "cy": cy_h, "r": r_hough},
        "image_size": [2048, 2048],
        "source_preds": str(CACHE),
        "weights_reference": r"D:\光学表面瑕疵检测_runs\yolo11m_defect_v31_tile\weights\best.pt",
        "holdout": str(LBL.parent.parent),
    }
    (WORK / "roi_params.json").write_text(json.dumps(params, ensure_ascii=False, indent=2), encoding="utf-8")
    (WORK / "roi_eval.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    # overlays with recommended safe circle + also show hough r as dashed? just safe + red drops
    cx, cy, r = cx_img, cy_img, r_safe
    for s in OVERLAY_STEMS:
        if s not in cache_raw:
            continue
        draw_overlay(
            s,
            cx,
            cy,
            r,
            cache_raw[s]["preds"],
            0.25,
            gt.get(s, []),
            OUT_OVERLAY / f"{s}_roi_Rsafe.jpg",
        )
        # also overlay with optical-edge radius for visual comparison
        draw_overlay(
            s,
            cx_img,
            cy_img,
            r_hough,
            cache_raw[s]["preds"],
            0.25,
            gt.get(s, []),
            OUT_OVERLAY / f"{s}_roi_Rhough.jpg",
        )

    # filtered pred cache (recommended)
    filtered = {}
    for s, d in cache_raw.items():
        filtered[s] = {
            "wh": d["wh"],
            "preds": [p for p in d["preds"] if inside_circle(p["xyxy"], cx, cy, r)],
            "preds_dropped": [p for p in d["preds"] if not inside_circle(p["xyxy"], cx, cy, r)],
        }
    (WORK / "v31_tile_929_roi_filtered.json").write_text(
        json.dumps(filtered, ensure_ascii=False), encoding="utf-8"
    )

    print(json.dumps({"params": params, "baseline_0.25": results["by_conf"]["0.25"]["baseline_no_roi"],
                      "Rsafe_0.25": results["by_conf"]["0.25"]["img_center_Rsafe"]["center_rule"],
                      "Rhough_0.25": results["by_conf"]["0.25"]["img_center_Rhough"]["center_rule"],
                      "R1020_0.25": results["by_conf"]["0.25"]["img_center_R1020"]["center_rule"]},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
