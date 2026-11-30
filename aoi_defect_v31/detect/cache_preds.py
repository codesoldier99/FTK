# -*- coding: utf-8 -*-
"""Cache v30 predictions (full-image 1024 and tiled 1024@20% overlap) at low conf.
Outputs JSON under D:\\foctek_aoi_work\\next_20261030\\pred_cache\\
Eval-only on 9.29 holdout; also in-dist val/test of dataset v3 for gate tuning."""
import json, sys, time
from pathlib import Path
import cv2, numpy as np, torch
from ultralytics import YOLO
from torchvision.ops import nms, batched_nms

BEST = r"D:\光学表面瑕疵检测_runs\yolo11m_defect_v30\weights\best.pt"
OUT = Path(r"D:\foctek_aoi_work\next_20261030\pred_cache")
OUT.mkdir(parents=True, exist_ok=True)
SETS = {
    "929": Path(r"D:\foctek_aoi_work\eval_929\images\val"),
    "v3val": Path(r"D:\光学表面瑕疵检测数据集_v3\images\val"),
    "v3test": Path(r"D:\光学表面瑕疵检测数据集_v3\images\test"),
}
CONF = 0.05
TILE = 1024
OVL = 0.2

def feats(gray, x1, y1, x2, y2):
    h, w = gray.shape
    xi1, yi1, xi2, yi2 = int(max(0, np.floor(x1))), int(max(0, np.floor(y1))), int(min(w, np.ceil(x2))), int(min(h, np.ceil(y2)))
    if xi2 <= xi1 or yi2 <= yi1:
        return [None]*4
    inner = gray[yi1:yi2, xi1:xi2].astype(np.float32)
    bw, bh = xi2 - xi1, yi2 - yi1
    pad = max(6, int(0.75 * max(bw, bh)))
    X1, Y1, X2, Y2 = max(0, xi1 - pad), max(0, yi1 - pad), min(w, xi2 + pad), min(h, yi2 + pad)
    ring = gray[Y1:Y2, X1:X2].astype(np.float32).copy()
    m = np.ones_like(ring, bool); m[yi1-Y1:yi2-Y1, xi1-X1:xi2-X1] = False
    bg = ring[m]
    bgm = float(np.median(bg)) if bg.size else float(inner.mean())
    return [float(inner.mean()), float(inner.max()), float(inner.min()), bgm]

def to_list(xyxy, conf, cls, gray):
    out = []
    for b, c, k in zip(xyxy, conf, cls):
        x1, y1, x2, y2 = [float(v) for v in b]
        f = feats(gray, x1, y1, x2, y2)
        out.append({"xyxy": [x1, y1, x2, y2], "conf": float(c), "cls": int(k),
                    "mean": f[0], "max": f[1], "min": f[2], "bg": f[3]})
    return out

def tiles_for(L):
    if L <= TILE:
        return [0]
    step = int(TILE * (1 - OVL))
    xs = list(range(0, L - TILE + 1, step))
    if xs[-1] != L - TILE:
        xs.append(L - TILE)
    return xs

def main():
    which = sys.argv[1:] or list(SETS)
    model = YOLO(BEST)
    for name in which:
        d = SETS[name]
        files = sorted([p for p in d.iterdir() if p.suffix.lower() in (".jpg", ".bmp", ".png")])
        res_full, res_tile = {}, {}
        t0 = time.time()
        do_tile = name == "929" or "--tile" in sys.argv
        for i, p in enumerate(files):
            img = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            H, W = gray.shape
            r = model.predict(img, imgsz=1024, conf=CONF, iou=0.7, verbose=False)[0]
            bx = r.boxes
            res_full[p.stem] = {"wh": [W, H], "preds": to_list(bx.xyxy.cpu().numpy(), bx.conf.cpu().numpy(), bx.cls.cpu().numpy(), gray)}
            if do_tile:
                crops, offs = [], []
                for yy in tiles_for(H):
                    for xx in tiles_for(W):
                        crops.append(img[yy:yy+TILE, xx:xx+TILE]); offs.append((xx, yy))
                rs = model.predict(crops, imgsz=1024, conf=CONF, iou=0.7, verbose=False, batch=len(crops))
                B, C, K = [], [], []
                for rr, (xx, yy) in zip(rs, offs):
                    b = rr.boxes.xyxy.cpu().clone()
                    if len(b) == 0:
                        continue
                    b[:, [0, 2]] += xx; b[:, [1, 3]] += yy
                    B.append(b); C.append(rr.boxes.conf.cpu()); K.append(rr.boxes.cls.cpu())
                if B:
                    B = torch.cat(B); C = torch.cat(C); K = torch.cat(K)
                    keep = batched_nms(B, C, K.long(), 0.5)
                    B, C, K = B[keep].numpy(), C[keep].numpy(), K[keep].numpy()
                else:
                    B, C, K = np.zeros((0, 4)), np.zeros(0), np.zeros(0)
                res_tile[p.stem] = {"wh": [W, H], "preds": to_list(B, C, K, gray)}
            if i % 100 == 0:
                print(name, i, len(files), round(time.time() - t0, 1), flush=True)
        (OUT / f"full_{name}.json").write_text(json.dumps(res_full), encoding="utf-8")
        if do_tile:
            (OUT / f"tile_{name}.json").write_text(json.dumps(res_tile), encoding="utf-8")
        print("DONE", name, len(files), round(time.time() - t0, 1), flush=True)

if __name__ == "__main__":
    main()
