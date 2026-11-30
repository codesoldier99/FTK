# -*- coding: utf-8 -*-
"""FOCTEK optical AOI production inference: v31 tile YOLO -> circular ROI -> stage2 ResNet18.

Pipeline (do NOT train on 9.29 holdout):
  1) Tile detect (1024, ~20% overlap) with YOLO11m v31, merge with class-aware NMS
  2) Safe circular ROI filter: keep boxes whose center is inside (cx,cy,r)=(1024,1024,1024)
  3) Stage-2 ResNet18 crop classifier: keep only class "defect" with P(defect) >= defect_prob_thr

Example:
  python infer_pipeline.py --image D:\\path\\wafer.bmp
  python infer_pipeline.py --image_dir D:\\foctek_aoi_work\\eval_929_v2_reviewed\\images\\val --out_json out.json

Weights (not in git; copy from RitchiePC paths listed in weights/README.md):
  detector: env AOI_DET_WEIGHTS or ./weights/yolo11m_defect_v31_tile_best.pt
  stage2:   env AOI_S2_WEIGHTS or ./weights/stage2_resnet18_best.pt
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import torch
import torch.nn as nn
from torchvision import models, transforms
from torchvision.ops import batched_nms
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "detect"))
sys.path.insert(0, str(ROOT / "roi"))

from roi_filter import load_params, filter_preds  # noqa: E402

DEFAULT_DET = Path(r"D:\光学表面瑕疵检测_runs\yolo11m_defect_v31_tile\weights\best.pt")
DEFAULT_S2 = Path(r"D:\foctek_aoi_work\stage2_review_20261103\weights\best.pt")
LOCAL_DET = ROOT / "weights" / "yolo11m_defect_v31_tile_best.pt"
LOCAL_S2 = ROOT / "weights" / "stage2_resnet18_best.pt"
ROI_JSON = ROOT / "configs" / "roi_params.json"
THR_JSON = ROOT / "configs" / "threshold.json"

TILE = 1024
OVL = 0.2
CROP = 160
PAD = 1.35
MIN_SIDE = 4.0
AREA_GATE = 9.0
CLASS_NAMES = ["defect", "dirt", "other"]


def imread(path: Path):
    img = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise FileNotFoundError(f"cannot read image: {path}")
    return img


def tiles_for(L: int, tile: int = TILE, ovl: float = OVL):
    if L <= tile:
        return [0]
    step = int(tile * (1 - ovl))
    xs = list(range(0, L - tile + 1, step))
    if xs[-1] != L - tile:
        xs.append(L - tile)
    return xs


def predict_tile(model: YOLO, img: np.ndarray, conf: float = 0.25, batch: int = 3):
    """Run tiled YOLO at native 1024, map boxes back to full image, class-aware NMS."""
    H, W = img.shape[:2]
    crops, offs = [], []
    for yy in tiles_for(H):
        for xx in tiles_for(W):
            crops.append(img[yy : yy + TILE, xx : xx + TILE])
            offs.append((xx, yy))
    rs = []
    for k in range(0, len(crops), batch):
        rs += model.predict(crops[k : k + batch], imgsz=1024, conf=conf, iou=0.7, verbose=False)
    B, C, K = [], [], []
    for rr, (xx, yy) in zip(rs, offs):
        b = rr.boxes.xyxy.cpu().clone()
        if len(b) == 0:
            continue
        b[:, [0, 2]] += xx
        b[:, [1, 3]] += yy
        B.append(b)
        C.append(rr.boxes.conf.cpu())
        K.append(rr.boxes.cls.cpu())
    if B:
        B = torch.cat(B)
        C = torch.cat(C)
        K = torch.cat(K)
        keep = batched_nms(B, C, K.long(), 0.5)
        B, C, K = B[keep].numpy(), C[keep].numpy(), K[keep].numpy()
    else:
        B, C, K = np.zeros((0, 4)), np.zeros(0), np.zeros(0)
    return [
        {"xyxy": [float(x) for x in b], "conf": float(c), "cls": int(k)}
        for b, c, k in zip(B, C, K)
    ]


def crop_box(img, xyxy, pad=PAD, out=CROP):
    H, W = img.shape[:2]
    x1, y1, x2, y2 = xyxy
    bw, bh = max(1.0, x2 - x1), max(1.0, y2 - y1)
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    side = max(max(bw, bh) * pad, MIN_SIDE * 2)
    nx1 = int(max(0, np.floor(cx - side / 2)))
    ny1 = int(max(0, np.floor(cy - side / 2)))
    nx2 = int(min(W, np.ceil(cx + side / 2)))
    ny2 = int(min(H, np.ceil(cy + side / 2)))
    if nx2 - nx1 < 2 or ny2 - ny1 < 2:
        return None
    crop = img[ny1:ny2, nx1:nx2]
    if crop.size == 0:
        return None
    return cv2.resize(crop, (out, out), interpolation=cv2.INTER_AREA)


class Stage2Clf:
    def __init__(self, ckpt: Path, device: torch.device):
        ck = torch.load(ckpt, map_location=device, weights_only=False)
        self.model = models.resnet18(weights=None)
        self.model.fc = nn.Linear(self.model.fc.in_features, 3)
        self.model.load_state_dict(ck["model"])
        self.model.to(device).eval()
        self.device = device
        self.tf = transforms.Compose(
            [
                transforms.ToPILImage(),
                transforms.ToTensor(),
                transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
            ]
        )

    @torch.no_grad()
    def predict_batch(self, crops_bgr):
        if not crops_bgr:
            return np.zeros((0, 3), np.float32)
        xs = [self.tf(cv2.cvtColor(im, cv2.COLOR_BGR2RGB)) for im in crops_bgr]
        x = torch.stack(xs).to(self.device)
        return torch.softmax(self.model(x), dim=1).cpu().numpy()


def resolve_weight(env_key: str, local: Path, default: Path) -> Path:
    import os

    env = os.environ.get(env_key)
    if env and Path(env).exists():
        return Path(env)
    if local.exists():
        return local
    if default.exists():
        return default
    raise FileNotFoundError(
        f"missing weights for {env_key}. Tried env, {local}, {default}. See weights/README.md"
    )


def box_area(xyxy):
    return max(0.0, xyxy[2] - xyxy[0]) * max(0.0, xyxy[3] - xyxy[1])


def run_ndarray(img: np.ndarray, det: YOLO, clf: Stage2Clf, roi: dict, defect_thr: float, det_conf: float, stem: str = "frame"):
    """In-memory BGR/gray frame -> same dict schema as run_one (minus path-only fields)."""
    if img is None:
        raise ValueError("img is None")
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    elif img.ndim == 3 and img.shape[2] == 4:
        img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    H, W = img.shape[:2]
    raw = predict_tile(det, img, conf=min(0.05, det_conf))
    raw = [p for p in raw if p["conf"] >= det_conf]
    after_roi = filter_preds(raw, **{k: roi[k] for k in ("cx", "cy", "r", "rule")})
    kept = []
    crops, base = [], []
    for p in after_roi:
        c = crop_box(img, p["xyxy"])
        if c is None:
            continue
        crops.append(c)
        base.append(p)
    probs = clf.predict_batch(crops)
    scored_after_roi = []
    for p, pr in zip(base, probs):
        defect_p = float(pr[0])
        pred_cls = int(pr.argmax())
        item = {
            **p,
            "stage2_probs": {CLASS_NAMES[i]: float(pr[i]) for i in range(3)},
            "stage2_cls": CLASS_NAMES[pred_cls],
            "defect_prob": defect_p,
            "kept_as_defect": bool(defect_p >= defect_thr),
        }
        scored_after_roi.append(item)
        if item["kept_as_defect"] and box_area(p["xyxy"]) >= AREA_GATE:
            kept.append(item)
    scored_xy = {tuple(x["xyxy"]) for x in scored_after_roi}
    for p in after_roi:
        if tuple(p["xyxy"]) not in scored_xy:
            scored_after_roi.append({**p, "kept_as_defect": False, "defect_prob": None})
    wafer_ng = len(kept) > 0
    return {
        "stem": stem,
        "wh": [W, H],
        "n_raw": len(raw),
        "n_after_roi": len(after_roi),
        "n_kept_defect": len(kept),
        "wafer_label": "NG" if wafer_ng else "OK",
        "boxes_kept": kept,
        "boxes_after_roi": scored_after_roi,
        "image_bgr": img,
    }


def run_one(img_path: Path, det: YOLO, clf: Stage2Clf, roi: dict, defect_thr: float, det_conf: float):
    img = imread(img_path)
    out = run_ndarray(img, det, clf, roi, defect_thr, det_conf, stem=img_path.stem)
    out.pop("image_bgr", None)
    return out


class AoiV31Pipeline:
    """Load-once production helper for SIL / factory hooks."""

    def __init__(
        self,
        det_weights=None,
        s2_weights=None,
        roi_json=None,
        thr_json=None,
        det_conf: float = 0.25,
        defect_prob_thr=None,
        device=None,
    ):
        import os

        self.det_w = Path(det_weights) if det_weights else resolve_weight("AOI_DET_WEIGHTS", LOCAL_DET, DEFAULT_DET)
        self.s2_w = Path(s2_weights) if s2_weights else resolve_weight("AOI_S2_WEIGHTS", LOCAL_S2, DEFAULT_S2)
        roi_path = Path(roi_json) if roi_json else ROI_JSON
        thr_path = Path(thr_json) if thr_json else THR_JSON
        self.roi = load_params(str(roi_path))
        thr = json.loads(thr_path.read_text(encoding="utf-8"))
        self.defect_thr = float(defect_prob_thr if defect_prob_thr is not None else thr.get("defect_prob_thr", 0.8))
        env_thr = os.environ.get("AOI_S2_THR") or os.environ.get("XXP_STAGE2_THR")
        if env_thr:
            self.defect_thr = float(env_thr)
        self.det_conf = float(os.environ.get("AOI_DET_CONF", det_conf))
        self.device = device or torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.det = YOLO(str(self.det_w))
        self.clf = Stage2Clf(self.s2_w, self.device)

    def infer_ndarray(self, img: np.ndarray, stem: str = "frame"):
        return run_ndarray(img, self.det, self.clf, self.roi, self.defect_thr, self.det_conf, stem=stem)

    def infer_path(self, img_path: Path):
        return run_one(Path(img_path), self.det, self.clf, self.roi, self.defect_thr, self.det_conf)


def main():
    ap = argparse.ArgumentParser(description="FOCTEK AOI v31 + ROI + stage2 inference")
    ap.add_argument("--image", type=str, help="single image path")
    ap.add_argument("--image_dir", type=str, help="directory of images")
    ap.add_argument("--det_weights", type=str, default=None)
    ap.add_argument("--s2_weights", type=str, default=None)
    ap.add_argument("--roi_json", type=str, default=str(ROI_JSON))
    ap.add_argument("--thr_json", type=str, default=str(THR_JSON))
    ap.add_argument("--det_conf", type=float, default=0.25, help="detector conf after tile merge")
    ap.add_argument("--out_json", type=str, default="")
    args = ap.parse_args()

    if not args.image and not args.image_dir:
        ap.error("provide --image or --image_dir")

    det_w = Path(args.det_weights) if args.det_weights else resolve_weight("AOI_DET_WEIGHTS", LOCAL_DET, DEFAULT_DET)
    s2_w = Path(args.s2_weights) if args.s2_weights else resolve_weight("AOI_S2_WEIGHTS", LOCAL_S2, DEFAULT_S2)
    roi = load_params(args.roi_json)
    thr = json.loads(Path(args.thr_json).read_text(encoding="utf-8"))
    defect_thr = float(thr.get("defect_prob_thr", 0.8))

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    det = YOLO(str(det_w))
    clf = Stage2Clf(s2_w, device)

    paths = []
    if args.image:
        paths.append(Path(args.image))
    if args.image_dir:
        d = Path(args.image_dir)
        for ext in ("*.bmp", "*.jpg", "*.jpeg", "*.png"):
            paths.extend(sorted(d.glob(ext)))

    results = []
    for i, p in enumerate(paths):
        r = run_one(p, det, clf, roi, defect_thr, args.det_conf)
        results.append(r)
        print(f"[{i+1}/{len(paths)}] {p.name}: {r['wafer_label']} raw={r['n_raw']} roi={r['n_after_roi']} kept={r['n_kept_defect']}", flush=True)

    out = {
        "pipeline": "v31_tile -> ROI(1024,1024,1024) -> stage2 defect_prob_thr",
        "det_weights": str(det_w),
        "s2_weights": str(s2_w),
        "roi": roi,
        "defect_prob_thr": defect_thr,
        "det_conf": args.det_conf,
        "n_images": len(results),
        "n_ng": sum(1 for r in results if r["wafer_label"] == "NG"),
        "n_ok": sum(1 for r in results if r["wafer_label"] == "OK"),
        "results": results,
    }
    text = json.dumps(out, ensure_ascii=False, indent=2)
    if args.out_json:
        Path(args.out_json).write_text(text, encoding="utf-8")
        print("wrote", args.out_json)
    else:
        # single-image pretty print without dumping huge boxes twice
        if len(results) == 1:
            print(json.dumps({k: results[0][k] for k in ("stem", "wafer_label", "n_raw", "n_after_roi", "n_kept_defect", "boxes_kept")}, ensure_ascii=False, indent=2))
        else:
            print(json.dumps({"n_images": out["n_images"], "n_ng": out["n_ng"], "n_ok": out["n_ok"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()