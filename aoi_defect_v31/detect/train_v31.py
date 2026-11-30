# -*- coding: utf-8 -*-
"""v31: fine-tune v30 on 1024 native-res tiles (train=infer). Time-capped. 9.29 never used."""
import json, time
from pathlib import Path
from ultralytics import YOLO

BASE = r"D:\光学表面瑕疵检测_runs\yolo11m_defect_v30\weights\best.pt"
DATA = r"D:\foctek_aoi_work\datasets\tiles_v3_1024_v31\data.yaml"
PROJECT = r"D:\光学表面瑕疵检测_runs"

if __name__ == "__main__":
    t0 = time.time()
    m = YOLO(BASE)
    m.train(data=DATA, imgsz=1024, batch=4, epochs=8, time=2.5, project=PROJECT, name="yolo11m_defect_v31_tile",
            exist_ok=False, optimizer="AdamW", lr0=0.0005, lrf=0.1, warmup_epochs=0.5, cos_lr=True,
            mosaic=0.0, close_mosaic=0, scale=0.2, translate=0.1, degrees=5.0, fliplr=0.5, flipud=0.5,
            hsv_h=0.0, hsv_s=0.0, hsv_v=0.4, workers=4, amp=True, cache=False, patience=100, plots=True, seed=31)
    Path(PROJECT, "yolo11m_defect_v31_tile", "V31_DONE.json").write_text(json.dumps({"elapsed_s": time.time() - t0}), encoding="utf-8")
