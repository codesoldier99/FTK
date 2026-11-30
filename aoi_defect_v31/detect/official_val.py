# -*- coding: utf-8 -*-
"""Ultralytics model.val (conf=0.001, iou=0.7, imgsz) on 9.29 orig vs v2_reviewed — eval only."""
import json, sys
from pathlib import Path
from ultralytics import YOLO
W = Path(r"D:\foctek_aoi_work\next_20261030")
weights = sys.argv[1]; tag = sys.argv[2]; device = sys.argv[3] if len(sys.argv) > 3 else "cpu"
out = {}
for name, data in [("orig", r"D:\foctek_aoi_work\eval_929\data.yaml"), ("v2_reviewed", r"D:\foctek_aoi_work\eval_929_v2_reviewed\data.yaml")]:
    m = YOLO(weights)
    r = m.val(data=data, imgsz=1024, batch=2, split="val", conf=0.001, iou=0.7, device=device, workers=0,
              project=str(W / "runs_val"), name=f"{tag}_{name}", exist_ok=True, plots=False, verbose=False)
    b = r.box
    out[name] = {"P": float(b.mp), "R": float(b.mr), "mAP50": float(b.map50), "mAP50-95": float(b.map),
                 "per_class_mAP50": {r.names[i]: float(b.ap50[j]) for j, i in enumerate(b.ap_class_index)}}
    print(name, out[name], flush=True)
(W / f"official_val_{tag}.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
