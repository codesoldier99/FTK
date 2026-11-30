# -*- coding: utf-8 -*-
"""Headless smoke: AOI v31 + stage2 on a few demo images from 9.21 / 9.29."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(ROOT))

os.environ.setdefault("AOI_DET_WEIGHTS", r"D:\光学表面瑕疵检测_runs\yolo11m_defect_v31_tile\weights\best.pt")
os.environ.setdefault("AOI_S2_WEIGHTS", r"D:\foctek_aoi_work\stage2_review_20261103\weights\best.pt")
os.environ.setdefault("AOI_DET_CONF", "0.25")
os.environ.setdefault("AOI_S2_THR", "0.8")
os.environ.setdefault("AOI_S2_AUTO_NG", "0.95")
os.environ.setdefault("AOI_S2_REVIEW_LO", "0.7")

import cv2
import numpy as np
from aoi_defect_v31.infer_pipeline import AoiV31Pipeline


def imread(path: Path):
    data = np.fromfile(str(path), dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def overlay(img, out, auto_ng=0.95, review_lo=0.7, keep_thr=0.8):
    vis = img.copy()
    try:
        roi = out.get("roi")  # may be absent
    except Exception:
        roi = None
    # draw from boxes_after_roi
    for b in out.get("boxes_after_roi") or []:
        dp = b.get("defect_prob")
        if dp is None:
            continue
        dp = float(dp)
        c = float(b.get("conf", 0))
        x1, y1, x2, y2 = [int(v) for v in b["xyxy"]]
        if dp >= auto_ng:
            color, thick = (0, 0, 255), 3
        elif dp >= keep_thr:
            color, thick = (0, 128, 255), 2
        elif dp >= review_lo:
            color, thick = (0, 165, 255), 2
        else:
            color, thick = (0, 255, 255), 1
        cv2.rectangle(vis, (x1, y1), (x2, y2), color, thick)
        tag = f"c={c:.2f} d={dp:.2f}"
        cv2.putText(vis, tag, (x1, max(18, y1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2)
    cv2.putText(vis, f"{out.get('wafer_label')} kept={out.get('n_kept_defect')}", (12, 28),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2)
    return vis


def pick_focus(batch_dir: Path, n=2):
    files = sorted(batch_dir.glob("pos*_surface1_焦面.*"))
    return files[:n]


def main():
    out_dir = ROOT / "sil_data" / "results" / "smoke_demo_20261109"
    out_dir.mkdir(parents=True, exist_ok=True)
    print("loading pipeline...", flush=True)
    t0 = time.perf_counter()
    pipe = AoiV31Pipeline()
    print(f"loaded in {time.perf_counter()-t0:.1f}s det={pipe.det_w} s2={pipe.s2_w}", flush=True)

    summary = []
    for batch in ("batch_921_20260921", "batch_929_20260929"):
        bdir = ROOT / "sil_data" / "demo_batches" / batch
        imgs = pick_focus(bdir, 2)
        print(f"== {batch} n_pick={len(imgs)}", flush=True)
        for p in imgs:
            img = imread(p)
            if img is None:
                print("  FAIL read", p)
                continue
            t1 = time.perf_counter()
            r = pipe.infer_ndarray(img, stem=p.stem)
            dt = time.perf_counter() - t1
            vis = overlay(img, r)
            # also draw ROI from pipeline
            try:
                cx, cy, rr = int(pipe.roi["cx"]), int(pipe.roi["cy"]), int(pipe.roi["r"])
                cv2.circle(vis, (cx, cy), rr, (255, 255, 0), 2)
            except Exception:
                pass
            op = out_dir / f"{batch}_{p.stem}.jpg"
            cv2.imencode(".jpg", vis)[1].tofile(str(op))
            item = {
                "batch": batch,
                "image": str(p),
                "overlay": str(op),
                "wafer": r["wafer_label"],
                "n_raw": r["n_raw"],
                "n_roi": r["n_after_roi"],
                "n_kept": r["n_kept_defect"],
                "sec": round(dt, 3),
            }
            summary.append(item)
            print(f"  {p.name}: {r['wafer_label']} raw={r['n_raw']} roi={r['n_after_roi']} kept={r['n_kept_defect']} {dt:.2f}s", flush=True)

    (out_dir / "SMOKE_SUMMARY.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote", out_dir / "SMOKE_SUMMARY.json")
    ok = len(summary) >= 2 and all("wafer" in s for s in summary)
    print("SMOKE_PASS" if ok else "SMOKE_FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
