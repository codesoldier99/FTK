# -*- coding: utf-8 -*-
"""AOI stage-2 crop classifier pipeline (2026-11-03).
Never trains on 9.29 holdout. Work only on D:.
Stages: prep_ok -> build_crops -> mine_fp -> train -> eval_929 -> eval_newok
"""
from __future__ import annotations
import csv, json, random, time, sys, traceback
from pathlib import Path
# --- aoi_defect_v31 package bootstrap (prefer local detect/) ---
_PKG = Path(__file__).resolve().parents[1]
_DET = _PKG / "detect"
_ROI = _PKG / "roi"
for _p in (_DET, _ROI, _PKG):
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
# --- end bootstrap ---
from collections import Counter, defaultdict

import cv2
import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import Dataset, DataLoader
from torchvision import models, transforms
from ultralytics import YOLO
from torchvision.ops import batched_nms

# ---------------- paths ----------------
WORK = Path(r"D:\foctek_aoi_work\stage2_review_20261103")
OK_SRC = Path(r"D:\光学表面瑕疵检测数据集_ok")
OK_POOL = Path(r"D:\foctek_aoi_work\ok_pool_20261103")
V3 = Path(r"D:\光学表面瑕疵检测数据集_v3")
SPOT = Path(r"D:\foctek_aoi_work\datasets\foctek_det_spot_okneg")
HOLD = Path(r"D:\foctek_aoi_work\eval_929_v2_reviewed")
PRED_929 = Path(r"D:\foctek_aoi_work\next_20261030\pred_cache\v31_tile_929.json")
PRED_V3VAL = Path(r"D:\foctek_aoi_work\next_20261030\pred_cache\v31_tile_v3val.json")
WEIGHTS = Path(r"D:\光学表面瑕疵检测_runs\yolo11m_defect_v31_tile\weights\best.pt")
ROI = Path(r"D:\foctek_aoi_work\roi_lens_20261103\roi_params.json")
AOI_LIB = Path(r"D:\foctek_aoi_work\next_20261030")

sys.path.insert(0, str(AOI_LIB))
import aoi_lib

SEED = 20261103
CROP = 160
PAD = 1.35
CLASSES = ["defect", "dirt", "other"]  # 0,1,2
CLASS2ID = {n: i for i, n in enumerate(CLASSES)}
MIN_SIDE = 4.0

WORK.mkdir(parents=True, exist_ok=True)
(OK_POOL).mkdir(parents=True, exist_ok=True)
PROGRESS = WORK / "PROGRESS.md"


def log(msg: str):
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    with PROGRESS.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def imread(path):
    img = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    return img


def imwrite(path, img, quality=95):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() in (".jpg", ".jpeg"):
        ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    else:
        ok, buf = cv2.imencode(path.suffix, img)
    if not ok:
        raise RuntimeError(f"encode fail {path}")
    buf.tofile(str(path))


def yolo_to_xyxy(line, W, H):
    q = line.split()
    c = int(float(q[0]))
    cx, cy, w, h = map(float, q[1:5])
    return c, [(cx - w / 2) * W, (cy - h / 2) * H, (cx + w / 2) * W, (cy + h / 2) * H]


def crop_box(img, xyxy, pad=PAD, out=CROP):
    H, W = img.shape[:2]
    x1, y1, x2, y2 = xyxy
    bw, bh = max(1.0, x2 - x1), max(1.0, y2 - y1)
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    side = max(bw, bh) * pad
    side = max(side, MIN_SIDE * 2)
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


def in_roi(xyxy, cx=1024.0, cy=1024.0, r=1024.0):
    bx = (xyxy[0] + xyxy[2]) / 2
    by = (xyxy[1] + xyxy[3]) / 2
    return (bx - cx) ** 2 + (by - cy) ** 2 <= r * r


def tiles_for(L, TILE=1024, OVL=0.2):
    if L <= TILE:
        return [0]
    step = int(TILE * (1 - OVL))
    xs = list(range(0, L - TILE + 1, step))
    if xs[-1] != L - TILE:
        xs.append(L - TILE)
    return xs


# ---------------- A. OK prep ----------------
def stage_prep_ok():
    log("=== A. prep OK pool (焦面, prefer new stems not already in v3) ===")
    # stems already in v3 from Oct27: 1..1728 (string)
    v3_ok_stems = set()
    with open(V3 / "manifest.csv", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            if row.get("ok_stem"):
                v3_ok_stems.add(str(int(row["ok_stem"])) if row["ok_stem"].isdigit() else row["ok_stem"])

    rows = []
    by_stem = {}
    for sess in sorted(OK_SRC.iterdir()):
        if not sess.is_dir():
            continue
        face = sess / "焦面"
        if not face.exists():
            continue
        for p in sorted(face.glob("*.bmp")):
            stem = p.stem
            stem_n = str(int(stem)) if stem.isdigit() else stem
            in_v3 = stem_n in v3_ok_stems
            # keep newest session path per stem
            rec = {
                "stem": stem_n,
                "session": sess.name,
                "focus": "焦面",
                "path": str(p),
                "already_in_v3": int(in_v3),
            }
            rows.append(rec)
            prev = by_stem.get(stem_n)
            if prev is None or sess.name > prev["session"]:
                by_stem[stem_n] = rec

    dedup = list(by_stem.values())
    new_only = [r for r in dedup if not r["already_in_v3"]]
    log(f"焦面 files={len(rows)} unique_stems={len(dedup)} already_in_v3={sum(1 for r in dedup if r['already_in_v3'])} new_unique={len(new_only)}")

    # primary pool = new unique stems (matches user ~1000 OK)
    pool = sorted(new_only, key=lambda r: int(r["stem"]) if r["stem"].isdigit() else r["stem"])
    rng = random.Random(SEED)
    stems = [r["stem"] for r in pool]
    rng.shuffle(stems)
    n = len(stems)
    n_tr = int(0.70 * n)
    n_va = int(0.15 * n)
    split_map = {}
    for i, s in enumerate(stems):
        if i < n_tr:
            split_map[s] = "train_neg"
        elif i < n_tr + n_va:
            split_map[s] = "val_neg"
        else:
            split_map[s] = "heldout_ok_eval"

    # write manifest: all 焦面 unique + split for new ones; mark re-shoots of v3 separately
    man_path = OK_POOL / "manifest.csv"
    with man_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["stem", "session", "focus", "path", "already_in_v3", "split", "role"],
        )
        w.writeheader()
        for r in sorted(dedup, key=lambda x: int(x["stem"]) if x["stem"].isdigit() else x["stem"]):
            if r["already_in_v3"]:
                # Oct28 re-shoot of v3 OK: usable as extra mine-only, not heldout
                role = "v3_overlap_reshot_mine_only"
                sp = "mine_extra"
            else:
                sp = split_map[r["stem"]]
                role = "new_ok"
            w.writerow({**r, "split": sp, "role": role})

    # symlink/copy list only (keep bmp in place; no mass copy)
    summary = {
        "focus": "焦面",
        "reason": "matches prior v3/AOI focus-plane convention in build_v3_and_train.py",
        "焦面_files_all_sessions": len(rows),
        "unique_stems_all": len(dedup),
        "already_in_v3_unique": sum(1 for r in dedup if r["already_in_v3"]),
        "new_unique_stems": len(new_only),
        "split_new": dict(Counter(split_map.values())),
        "note_user_1000": "new unique 焦面 stems after excluding Oct27 stems already injected into v3; ~1152",
        "manifest": str(man_path),
    }
    (OK_POOL / "OK_POOL_SUMMARY.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (WORK / "ok_pool_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"OK pool summary: {summary}")
    return summary


def load_ok_manifest():
    rows = []
    with open(OK_POOL / "manifest.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return rows


# ---------------- B. build crops ----------------
def stage_build_crops():
    log("=== B. build stage-2 crops (no 9.29) ===")
    rng = random.Random(SEED)
    crop_root = WORK / "crops"
    for sp in ("train", "val"):
        for c in CLASSES:
            (crop_root / sp / c).mkdir(parents=True, exist_ok=True)

    meta = []

    # --- defect from v3 train/val GT ---
    def add_defect(split_src, split_dst, cap_per_class):
        counts = Counter()
        imgs = sorted((V3 / "images" / split_src).glob("*.*"))
        # shuffle for splash subsample
        items = []
        for ip in imgs:
            lp = V3 / "labels" / split_src / (ip.stem + ".txt")
            if not lp.exists():
                continue
            lines = [l for l in lp.read_text(encoding="utf-8").splitlines() if l.strip()]
            if not lines:
                continue
            items.append((ip, lines))
        rng.shuffle(items)
        for ip, lines in items:
            img = None
            for l in lines:
                c, xyxy = yolo_to_xyxy(l, 2048, 2048)  # will fix with real size
                if c not in (0, 1, 2):
                    continue
                if counts[c] >= cap_per_class[c]:
                    continue
                if img is None:
                    img = imread(ip)
                    if img is None:
                        break
                    H, W = img.shape[:2]
                    # reparse with real size
                c, xyxy = yolo_to_xyxy(l, img.shape[1], img.shape[0])
                if c not in (0, 1, 2) or counts[c] >= cap_per_class[c]:
                    continue
                if (xyxy[2] - xyxy[0]) < MIN_SIDE or (xyxy[3] - xyxy[1]) < MIN_SIDE:
                    continue
                crop = crop_box(img, xyxy)
                if crop is None:
                    continue
                name = f"def_{split_src}_{ip.stem}_{counts[c]}_c{c}.jpg"
                outp = crop_root / split_dst / "defect" / name
                imwrite(outp, crop)
                meta.append({"split": split_dst, "cls": "defect", "src": str(ip), "box": xyxy, "det_cls": c, "path": str(outp)})
                counts[c] += 1
            if all(counts[c] >= cap_per_class[c] for c in (0, 1, 2)):
                break
        return counts

    # caps: balance somewhat; splash abundant
    tr_counts = add_defect("train", "train", {0: 3500, 1: 2500, 2: 2000})
    va_counts = add_defect("val", "val", {0: 600, 1: 400, 2: 350})
    log(f"defect train by det-class {dict(tr_counts)} val {dict(va_counts)}")

    # --- dirt from spot_okneg class 3 (NOT 9.29; from E:\\datasets_spot copy) ---
    def add_dirt(split_src, split_dst, cap):
        n = 0
        labs = sorted((SPOT / "labels" / split_src).glob("*.txt"))
        rng.shuffle(labs)
        for lp in labs:
            lines = [l for l in lp.read_text(encoding="utf-8").splitlines() if l.strip()]
            spots = [l for l in lines if int(float(l.split()[0])) == 3]
            if not spots:
                continue
            img = None
            for ext in (".bmp", ".jpg", ".png"):
                ip = SPOT / "images" / split_src / (lp.stem + ext)
                if ip.exists():
                    img = imread(ip)
                    break
            if img is None:
                continue
            H, W = img.shape[:2]
            for l in spots:
                if n >= cap:
                    return n
                _, xyxy = yolo_to_xyxy(l, W, H)
                if (xyxy[2] - xyxy[0]) < MIN_SIDE or (xyxy[3] - xyxy[1]) < MIN_SIDE:
                    continue
                crop = crop_box(img, xyxy)
                if crop is None:
                    continue
                name = f"dirt_{split_src}_{lp.stem}_{n}.jpg"
                outp = crop_root / split_dst / "dirt" / name
                imwrite(outp, crop)
                meta.append({"split": split_dst, "cls": "dirt", "src": str(ip), "box": xyxy, "path": str(outp)})
                n += 1
        return n

    nd_tr = add_dirt("train", "train", 4000)
    nd_va = add_dirt("val", "val", 800)
    log(f"dirt crops train={nd_tr} val={nd_va}")

    # --- other: random lens crops from new OK train/val_neg ---
    def add_random_ok(split_name, split_dst, n_want):
        rows = [r for r in load_ok_manifest() if r["split"] == split_name]
        rng.shuffle(rows)
        n = 0
        for r in rows:
            if n >= n_want:
                break
            img = imread(r["path"])
            if img is None:
                continue
            H, W = img.shape[:2]
            # 3 random small/medium patches inside central lens disk
            for _ in range(4):
                if n >= n_want:
                    break
                side = rng.randint(24, 96)
                # sample center inside r=900
                ang = rng.random() * 2 * np.pi
                rad = (rng.random() ** 0.5) * 900
                cx = int(1024 + rad * np.cos(ang))
                cy = int(1024 + rad * np.sin(ang))
                x1, y1 = max(0, cx - side // 2), max(0, cy - side // 2)
                x2, y2 = min(W, x1 + side), min(H, y1 + side)
                crop = crop_box(img, [x1, y1, x2, y2], pad=1.0)
                if crop is None:
                    continue
                name = f"rnd_{split_name}_{r['stem']}_{n}.jpg"
                outp = crop_root / split_dst / "other" / name
                imwrite(outp, crop)
                meta.append({"split": split_dst, "cls": "other", "src": r["path"], "box": [x1, y1, x2, y2], "path": str(outp), "kind": "random_ok"})
                n += 1
        return n

    nr_tr = add_random_ok("train_neg", "train", 2500)
    nr_va = add_random_ok("val_neg", "val", 500)
    log(f"random other crops train={nr_tr} val={nr_va}")

    # also random from v3 confirmed_empty train (train-domain OK)
    def add_v3_empty(split_src, split_dst, n_want):
        empties = []
        for lp in (V3 / "labels" / split_src).glob("*.txt"):
            if not lp.read_text(encoding="utf-8").strip():
                empties.append(lp.stem)
        rng.shuffle(empties)
        n = 0
        for stem in empties:
            if n >= n_want:
                break
            ip = None
            for ext in (".bmp", ".jpg", ".png"):
                q = V3 / "images" / split_src / (stem + ext)
                if q.exists():
                    ip = q
                    break
            if ip is None:
                continue
            img = imread(ip)
            if img is None:
                continue
            H, W = img.shape[:2]
            for _ in range(2):
                if n >= n_want:
                    break
                side = rng.randint(24, 96)
                ang = rng.random() * 2 * np.pi
                rad = (rng.random() ** 0.5) * 900
                cx = int(W / 2 + rad * np.cos(ang))
                cy = int(H / 2 + rad * np.sin(ang))
                x1, y1 = max(0, cx - side // 2), max(0, cy - side // 2)
                x2, y2 = min(W, x1 + side), min(H, y1 + side)
                crop = crop_box(img, [x1, y1, x2, y2], pad=1.0)
                if crop is None:
                    continue
                name = f"v3empty_{split_src}_{stem}_{n}.jpg"
                outp = crop_root / split_dst / "other" / name
                imwrite(outp, crop)
                meta.append({"split": split_dst, "cls": "other", "src": str(ip), "path": str(outp), "kind": "v3_empty"})
                n += 1
        return n

    nv_tr = add_v3_empty("train", "train", 1500)
    nv_va = add_v3_empty("val", "val", 300)
    log(f"v3-empty other crops train={nv_tr} val={nv_va}")

    with (WORK / "crops_meta.csv").open("w", encoding="utf-8", newline="") as f:
        fields = ["split", "cls", "src", "path", "kind", "det_cls", "box"]
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for m in meta:
            m = dict(m)
            if "box" in m:
                m["box"] = json.dumps(m["box"])
            w.writerow(m)

    # counts
    counts = {}
    for sp in ("train", "val"):
        counts[sp] = {c: len(list((crop_root / sp / c).glob("*.jpg"))) for c in CLASSES}
    (WORK / "crop_counts_pre_mine.json").write_text(json.dumps(counts, indent=2), encoding="utf-8")
    log(f"crop counts before FP mine: {counts}")
    return counts


# ---------------- B2. mine detector FPs on new OK ----------------
def predict_tile(model, img, conf=0.15):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    H, W = gray.shape
    TILE = 1024
    crops, offs = [], []
    for yy in tiles_for(H):
        for xx in tiles_for(W):
            crops.append(img[yy : yy + TILE, xx : xx + TILE])
            offs.append((xx, yy))
    rs = []
    for k in range(0, len(crops), 3):
        rs += model.predict(crops[k : k + 3], imgsz=1024, conf=conf, iou=0.7, verbose=False)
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
    preds = []
    for b, c, k in zip(B, C, K):
        preds.append({"xyxy": [float(x) for x in b], "conf": float(c), "cls": int(k)})
    return preds


def stage_mine_fp(max_train_images=350, max_val_images=80, det_conf=0.20):
    log(f"=== B2. mine v31 FPs on new OK (max_train={max_train_images}) ===")
    model = YOLO(str(WEIGHTS))
    crop_root = WORK / "crops"
    rng = random.Random(SEED + 1)
    cache = {}

    def mine(split_name, split_dst, max_imgs, cap_crops):
        rows = [r for r in load_ok_manifest() if r["split"] == split_name]
        rng.shuffle(rows)
        rows = rows[:max_imgs]
        n = 0
        n_imgs_fp = 0
        for i, r in enumerate(rows):
            img = imread(r["path"])
            if img is None:
                continue
            preds = predict_tile(model, img, conf=det_conf)
            # all preds on OK are FP; keep those in ROI
            kept = [p for p in preds if p["conf"] >= det_conf and in_roi(p["xyxy"])]
            cache[r["stem"]] = {"path": r["path"], "preds": preds, "split": split_name}
            if kept:
                n_imgs_fp += 1
            for j, p in enumerate(kept):
                if n >= cap_crops:
                    break
                crop = crop_box(img, p["xyxy"])
                if crop is None:
                    continue
                name = f"fp_{split_name}_{r['stem']}_{j}_{p['cls']}.jpg"
                outp = crop_root / split_dst / "other" / name
                imwrite(outp, crop)
                n += 1
            if i % 25 == 0:
                log(f"  mine {split_name} {i}/{len(rows)} crops={n}")
            if n >= cap_crops:
                break
        log(f"  mine done {split_name}: imgs={len(rows)} imgs_with_fp={n_imgs_fp} crops={n}")
        return n

    nt = mine("train_neg", "train", max_train_images, 4000)
    nv = mine("val_neg", "val", max_val_images, 800)
    (WORK / "fp_mine_cache.json").write_text(json.dumps(cache), encoding="utf-8")
    counts = {}
    for sp in ("train", "val"):
        counts[sp] = {c: len(list((crop_root / sp / c).glob("*.jpg"))) for c in CLASSES}
    (WORK / "crop_counts.json").write_text(json.dumps(counts, indent=2), encoding="utf-8")
    log(f"crop counts after FP mine: {counts}")
    return counts


# ---------------- C. train ----------------
class CropDS(Dataset):
    def __init__(self, root, split, augment=False):
        self.samples = []
        for ci, cname in enumerate(CLASSES):
            for p in sorted((Path(root) / split / cname).glob("*.jpg")):
                self.samples.append((str(p), ci))
        self.augment = augment
        if augment:
            self.tf = transforms.Compose(
                [
                    transforms.ToPILImage(),
                    transforms.RandomHorizontalFlip(),
                    transforms.RandomVerticalFlip(),
                    transforms.ColorJitter(0.15, 0.15, 0.1, 0.05),
                    transforms.ToTensor(),
                    transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
                ]
            )
        else:
            self.tf = transforms.Compose(
                [
                    transforms.ToPILImage(),
                    transforms.ToTensor(),
                    transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
                ]
            )

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, i):
        path, y = self.samples[i]
        img = imread(path)
        if img is None:
            img = np.zeros((CROP, CROP, 3), np.uint8)
        img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        x = self.tf(img)
        return x, y


@torch.no_grad()
def eval_loader(model, loader, device):
    model.eval()
    cm = np.zeros((3, 3), dtype=np.int64)
    correct = 0
    total = 0
    probs_all = []
    ys_all = []
    for x, y in loader:
        x = x.to(device)
        logits = model(x)
        prob = torch.softmax(logits, dim=1).cpu().numpy()
        pred = prob.argmax(1)
        ynp = y.numpy()
        for t, p in zip(ynp, pred):
            cm[t, p] += 1
        correct += int((pred == ynp).sum())
        total += len(ynp)
        probs_all.append(prob)
        ys_all.append(ynp)
    acc = correct / max(total, 1)
    return acc, cm, (np.concatenate(probs_all) if probs_all else np.zeros((0, 3))), (np.concatenate(ys_all) if ys_all else np.zeros(0, dtype=int))


def stage_train(epochs=12, batch=96, lr=3e-4):
    log("=== C. train ResNet18 classifier ===")
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    ds_tr = CropDS(WORK / "crops", "train", augment=True)
    ds_va = CropDS(WORK / "crops", "val", augment=False)
    log(f"dataset sizes train={len(ds_tr)} val={len(ds_va)} class_train={Counter(y for _,y in ds_tr.samples)}")
    # class weights
    cnt = Counter(y for _, y in ds_tr.samples)
    w = torch.tensor([1.0 / max(cnt[i], 1) for i in range(3)], dtype=torch.float32)
    w = w / w.sum() * 3.0
    loader_tr = DataLoader(ds_tr, batch_size=batch, shuffle=True, num_workers=0, pin_memory=True)
    loader_va = DataLoader(ds_va, batch_size=batch, shuffle=False, num_workers=0, pin_memory=True)

    model = models.resnet18(weights=models.ResNet18_Weights.IMAGENET1K_V1)
    model.fc = nn.Linear(model.fc.in_features, 3)
    model = model.to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs)
    crit = nn.CrossEntropyLoss(weight=w.to(device))

    best_acc = -1
    history = []
    ckpt_dir = WORK / "weights"
    ckpt_dir.mkdir(exist_ok=True)
    for ep in range(1, epochs + 1):
        model.train()
        loss_sum = 0.0
        n = 0
        for x, y in loader_tr:
            x, y = x.to(device), y.to(device)
            opt.zero_grad()
            logits = model(x)
            loss = crit(logits, y)
            loss.backward()
            opt.step()
            loss_sum += float(loss.item()) * len(y)
            n += len(y)
        sched.step()
        tr_acc, _, _, _ = eval_loader(model, loader_tr, device) if ep % 2 == 0 or ep == 1 else (float("nan"), None, None, None)
        va_acc, cm, probs, ys = eval_loader(model, loader_va, device)
        history.append({"epoch": ep, "loss": loss_sum / max(n, 1), "train_acc": tr_acc, "val_acc": va_acc})
        log(f"epoch {ep}/{epochs} loss={loss_sum/max(n,1):.4f} val_acc={va_acc:.4f}")
        if va_acc > best_acc:
            best_acc = va_acc
            torch.save({"model": model.state_dict(), "classes": CLASSES, "crop": CROP, "pad": PAD, "val_acc": va_acc, "cm": cm.tolist()}, ckpt_dir / "best.pt")
            np.save(WORK / "val_confusion.npy", cm)
            (WORK / "val_confusion.json").write_text(json.dumps({"labels": CLASSES, "cm": cm.tolist(), "acc": va_acc}, indent=2), encoding="utf-8")

    # tune defect-probability threshold on val: treat as binary keep if P(defect)>=t
    ckpt = torch.load(ckpt_dir / "best.pt", map_location=device, weights_only=False)
    model.load_state_dict(ckpt["model"])
    _, cm, probs, ys = eval_loader(model, loader_va, device)
    # For binary: positive=defect(0). We want high recall on defect, high precision.
    best_t, best_f1 = 0.5, -1
    rows_t = []
    for t in np.linspace(0.2, 0.9, 29):
        pred_pos = probs[:, 0] >= t
        tp = int(((ys == 0) & pred_pos).sum())
        fp = int(((ys != 0) & pred_pos).sum())
        fn = int(((ys == 0) & ~pred_pos).sum())
        prec = tp / max(tp + fp, 1)
        rec = tp / max(tp + fn, 1)
        f1 = 2 * prec * rec / max(prec + rec, 1e-9)
        # also track dirt/other rejection
        rows_t.append({"t": float(t), "prec": prec, "rec": rec, "f1": f1, "tp": tp, "fp": fp, "fn": fn})
        if f1 > best_f1:
            best_f1, best_t = f1, float(t)
    # prefer slightly higher precision if close — also pick t with rec>=0.90 max prec
    cand = [r for r in rows_t if r["rec"] >= 0.90]
    if cand:
        best_t = max(cand, key=lambda r: r["prec"])["t"]
    thr = {"defect_prob_thr": best_t, "val_rows": rows_t, "chosen_from": "internal crop val only (not 9.29)"}
    (WORK / "threshold.json").write_text(json.dumps(thr, indent=2), encoding="utf-8")
    summary = {
        "arch": "resnet18",
        "epochs": epochs,
        "batch": batch,
        "best_val_acc": best_acc,
        "defect_prob_thr": best_t,
        "classes": CLASSES,
        "history": history,
        "class_map": CLASS2ID,
        "weights": str(ckpt_dir / "best.pt"),
    }
    (WORK / "TRAIN_SUMMARY.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    log(f"train done best_val_acc={best_acc:.4f} defect_thr={best_t}")
    return summary


# ---------------- D. eval ----------------
class Clf:
    def __init__(self, ckpt_path, device):
        ckpt = torch.load(ckpt_path, map_location=device, weights_only=False)
        self.classes = ckpt["classes"]
        self.model = models.resnet18(weights=None)
        self.model.fc = nn.Linear(self.model.fc.in_features, len(self.classes))
        self.model.load_state_dict(ckpt["model"])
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
        xs = []
        for im in crops_bgr:
            rgb = cv2.cvtColor(im, cv2.COLOR_BGR2RGB)
            xs.append(self.tf(rgb))
        x = torch.stack(xs).to(self.device)
        return torch.softmax(self.model(x), dim=1).cpu().numpy()


def load_holdout_gt():
    gt = {}
    img_dir = HOLD / "images" / "val"
    lab_dir = HOLD / "labels" / "val"
    for ip in sorted(img_dir.glob("*.*")):
        W = H = 2048
        img = imread(ip)
        if img is not None:
            H, W = img.shape[:2]
        gt[ip.stem] = aoi_lib.read_yolo(lab_dir / (ip.stem + ".txt"), W, H)
    return gt


def filter_preds(preds, use_roi=False, clf=None, thr=0.5, img=None, det_conf=0.25):
    out = []
    for p in preds:
        if p["conf"] < det_conf:
            continue
        if use_roi and not in_roi(p["xyxy"]):
            continue
        out.append(p)
    if clf is None or img is None:
        return out
    crops, kept = [], []
    for p in out:
        c = crop_box(img, p["xyxy"])
        if c is None:
            continue
        crops.append(c)
        kept.append(p)
    if not crops:
        return []
    # batch
    probs = []
    bs = 64
    for i in range(0, len(crops), bs):
        probs.append(clf.predict_batch(crops[i : i + bs]))
    probs = np.concatenate(probs, axis=0)
    final = []
    for p, pr in zip(kept, probs):
        if pr[0] >= thr:  # defect prob
            q = dict(p)
            q["stage2_defect_p"] = float(pr[0])
            q["stage2_cls"] = int(pr.argmax())
            final.append(q)
    return final


def stage_eval_929():
    log("=== D. eval on 9.29 holdout (pred cache + stage2) ===")
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    thr = json.loads((WORK / "threshold.json").read_text(encoding="utf-8"))["defect_prob_thr"]
    clf = Clf(WORK / "weights" / "best.pt", device)
    gt = load_holdout_gt()
    raw = json.loads(PRED_929.read_text(encoding="utf-8"))
    img_dir = HOLD / "images" / "val"

    configs = [
        ("v31_tile", False, False),
        ("v31_tile+ROI", True, False),
        ("v31_tile+stage2", False, True),
        ("v31_tile+ROI+stage2", True, True),
    ]
    results = {}
    for conf_thr in (0.25, 0.5):
        for name, use_roi, use_s2 in configs:
            preds_f = {}
            for stem, rec in raw.items():
                img = imread(img_dir / f"{stem}.jpg")
                if img is None:
                    # try bmp
                    for ext in (".bmp", ".png"):
                        img = imread(img_dir / f"{stem}{ext}")
                        if img is not None:
                            break
                preds = rec["preds"]
                if use_s2:
                    preds_f[stem] = filter_preds(preds, use_roi=use_roi, clf=clf, thr=thr, img=img, det_conf=0.05)
                    # filter_preds applies det_conf inside at 0.05 then stage2; then aoi evaluate applies conf_thr
                    # Actually filter_preds already filters det_conf - we need keep all above 0.05 for mAP but wafer uses conf_thr
                    # Simpler: stage2 filter on all preds>=0.05, then evaluate with conf_thr on remaining
                else:
                    preds_f[stem] = filter_preds(preds, use_roi=use_roi, clf=None, thr=thr, img=None, det_conf=0.05)
            # For stage2 we already may have dropped low defect-prob; evaluate at conf_thr
            metrics = aoi_lib.evaluate(gt, preds_f, conf_thr=conf_thr)
            key = f"{name}@conf{conf_thr}"
            results[key] = {
                "wafer": {k: metrics["wafer"][k] for k in ("n_ng", "n_ok", "tp", "fn", "tn", "fp", "sens", "spec") if k in metrics["wafer"]},
                "fp_stems": metrics["wafer"]["fp_stems"],
                "fn_stems": metrics["wafer"]["fn_stems"],
                "box": metrics["box"],
            }
            log(f"{key}: sens={metrics['wafer']['sens']:.3f} spec={metrics['wafer']['spec']:.3f} "
                f"fp={metrics['wafer']['fp']}/{metrics['wafer']['n_ok']} fn={metrics['wafer']['fn']}/{metrics['wafer']['n_ng']}")

    out = {"defect_prob_thr": thr, "results": results}
    (WORK / "EVAL_929.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def stage_eval_newok(max_images=None):
    log("=== D2. specificity on new OK heldout ===")
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    thr = json.loads((WORK / "threshold.json").read_text(encoding="utf-8"))["defect_prob_thr"]
    clf = Clf(WORK / "weights" / "best.pt", device)
    model = YOLO(str(WEIGHTS))
    rows = [r for r in load_ok_manifest() if r["split"] == "heldout_ok_eval"]
    rows = sorted(rows, key=lambda r: int(r["stem"]) if r["stem"].isdigit() else r["stem"])
    if max_images:
        rows = rows[:max_images]
    cache_path = WORK / "pred_cache_newok_heldout.json"
    if cache_path.exists():
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
        log(f"loaded existing newok pred cache {len(cache)}")
    else:
        cache = {}

    summary = {}
    for conf_thr in (0.25, 0.5):
        for name, use_roi, use_s2 in [
            ("v31_tile", False, False),
            ("v31_tile+ROI", True, False),
            ("v31_tile+stage2", False, True),
            ("v31_tile+ROI+stage2", True, True),
        ]:
            ok_tn = ok_fp = 0
            fp_stems = []
            for i, r in enumerate(rows):
                stem = r["stem"]
                if stem not in cache:
                    img = imread(r["path"])
                    preds = predict_tile(model, img, conf=0.05)
                    cache[stem] = {"path": r["path"], "preds": preds}
                    if i % 20 == 0:
                        log(f"  infer heldout {i}/{len(rows)}")
                        cache_path.write_text(json.dumps(cache), encoding="utf-8")
                else:
                    img = imread(r["path"]) if use_s2 else None
                    preds = cache[stem]["preds"]
                if use_s2 and img is None:
                    img = imread(r["path"])
                filt = filter_preds(preds, use_roi=use_roi, clf=clf if use_s2 else None, thr=thr, img=img if use_s2 else None, det_conf=conf_thr)
                # area gate
                filt = [p for p in filt if aoi_lib.area(p["xyxy"]) >= 9.0]
                if filt:
                    ok_fp += 1
                    fp_stems.append(stem)
                else:
                    ok_tn += 1
            spec = ok_tn / max(ok_tn + ok_fp, 1)
            key = f"{name}@conf{conf_thr}"
            summary[key] = {"n": ok_tn + ok_fp, "tn": ok_tn, "fp": ok_fp, "spec": spec, "fp_stems": fp_stems[:50], "n_fp_stems": len(fp_stems)}
            log(f"newOK {key}: spec={spec:.3f} ({ok_tn}/{ok_tn+ok_fp})")

    cache_path.write_text(json.dumps(cache), encoding="utf-8")
    (WORK / "EVAL_NEWOK.json").write_text(json.dumps({"defect_prob_thr": thr, "results": summary}, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def write_report():
    log("=== E. write STAGE2_REPORT.md ===")
    ok_sum = json.loads((WORK / "ok_pool_summary.json").read_text(encoding="utf-8"))
    crops = json.loads((WORK / "crop_counts.json").read_text(encoding="utf-8")) if (WORK / "crop_counts.json").exists() else {}
    train = json.loads((WORK / "TRAIN_SUMMARY.json").read_text(encoding="utf-8")) if (WORK / "TRAIN_SUMMARY.json").exists() else {}
    e929 = json.loads((WORK / "EVAL_929.json").read_text(encoding="utf-8")) if (WORK / "EVAL_929.json").exists() else {}
    enew = json.loads((WORK / "EVAL_NEWOK.json").read_text(encoding="utf-8")) if (WORK / "EVAL_NEWOK.json").exists() else {}
    cm = json.loads((WORK / "val_confusion.json").read_text(encoding="utf-8")) if (WORK / "val_confusion.json").exists() else {}

    def table_929():
        lines = ["| 配置 | conf | 灵敏度 | 特异性 | FP/OK | FN/NG |", "|---|---|---|---|---|---|"]
        res = e929.get("results", {})
        for conf in (0.25, 0.5):
            for name in ("v31_tile", "v31_tile+ROI", "v31_tile+stage2", "v31_tile+ROI+stage2"):
                k = f"{name}@conf{conf}"
                if k not in res:
                    continue
                w = res[k]["wafer"]
                lines.append(f"| {name} | {conf} | {w['sens']:.3f} | {w['spec']:.3f} | {w['fp']}/{w['n_ok']} | {w['fn']}/{w['n_ng']} |")
        return "\n".join(lines)

    def table_new():
        lines = ["| 配置 | conf | 特异性 | TN/N |", "|---|---|---|---|"]
        res = enew.get("results", {})
        for conf in (0.25, 0.5):
            for name in ("v31_tile", "v31_tile+ROI", "v31_tile+stage2", "v31_tile+ROI+stage2"):
                k = f"{name}@conf{conf}"
                if k not in res:
                    continue
                w = res[k]
                lines.append(f"| {name} | {conf} | {w['spec']:.3f} | {w['tn']}/{w['n']} |")
        return "\n".join(lines)

    md = f"""# Stage-2 复判分类器报告（2026-11-03，Asia/Taipei）

## 硬约束
- 9.29（`eval_929` / `eval_929_v2_reviewed`）**未参与** stage-2 训练或阈值调参；仅最终评测。
- 脏污不算瑕疵；stage-2 目标是压过检。
- 工作仅在 D:。

## 1. 新 OK 库存（焦面）
- 源：`D:\\光学表面瑕疵检测数据集_ok`（8 个 session × 焦前/焦后/焦面）
- 选择**焦面**：与 `build_v3_and_train.py` / v3 注入 OK 惯例一致。
- 全 session 焦面文件数：{ok_sum.get('焦面_files_all_sessions')}
- 去重 stem 数：{ok_sum.get('unique_stems_all')}（其中已在 v3 的 Oct27 stem：{ok_sum.get('already_in_v3_unique')}）
- **新 OK 唯一片（主池）**：{ok_sum.get('new_unique_stems')}（排除已进 v3 的 stem；与用户「约 1000」接近）
- 划分（仅新 OK）：{json.dumps(ok_sum.get('split_new'), ensure_ascii=False)}
- 清单：`D:\\foctek_aoi_work\\ok_pool_20261103\\manifest.csv`

## 2. Stage-2 数据集
- 三类：`defect` / `dirt` / `other`
- defect：来自 **v3 train/val GT** 框 crop（pad={PAD}，resize={CROP}）
- dirt：来自 `foctek_det_spot_okneg` 的 class3=spot（源自 E:\\datasets_spot 拷贝，**非** 9.29；哈希已核对）
- other：新 OK 随机镜片块 + v3 空标 OK 随机块 + **v31 在新 OK train/val_neg 上挖到的 FP 框**
- 数量：`{json.dumps(crops, ensure_ascii=False)}`

## 3. 训练
- 模型：ResNet18（ImageNet 初始化），加权 CE，AdamW
- best val acc：{train.get('best_val_acc')}
- 内部 val 上调的 defect 概率阈值：{train.get('defect_prob_thr')}（**不看 9.29**）
- 权重：`{train.get('weights')}`
- 混淆矩阵：`val_confusion.json` → {json.dumps(cm, ensure_ascii=False)}

## 4. 9.29 修正集片级结果（118 NG / 25 OK）
阈值 defect_p ≥ {e929.get('defect_prob_thr')}；安全 ROI (1024,1024,r=1024) 可选。

{table_929()}

## 5. 新 OK heldout 特异性（外部，不参与调阈）
{table_new()}

## 6. 脚本与产物
- 流水线：`D:\\foctek_aoi_work\\stage2_review_20261103\\run_stage2_pipeline.py`
- 进度：`PROGRESS.md`
- 评测 JSON：`EVAL_929.json`、`EVAL_NEWOK.json`
- OK 池：`D:\\foctek_aoi_work\\ok_pool_20261103\\`

## 7. 是否接近台账（灵敏≥0.99 / 特异≥0.90）
见上表。若 9.29 @0.25 灵敏仍高但特异未到 0.90：主缺口仍是片内脏污/纹理与 OK 域差；下一步可加大 dirt/FP 难例、提高 thr（在 v3val 复调）、或对 splash 单独更高 stage2 阈值。
"""
    (WORK / "STAGE2_REPORT.md").write_text(md, encoding="utf-8")
    log("wrote STAGE2_REPORT.md")


def main():
    (WORK / "PROGRESS.md").write_text("# Stage2 Progress\n\n", encoding="utf-8")
    stages = sys.argv[1:] or ["all"]
    try:
        if "all" in stages or "prep" in stages:
            stage_prep_ok()
        if "all" in stages or "crops" in stages:
            stage_build_crops()
        if "all" in stages or "mine" in stages:
            stage_mine_fp()
        if "all" in stages or "train" in stages:
            stage_train()
        if "all" in stages or "eval929" in stages:
            stage_eval_929()
        if "all" in stages or "evalok" in stages:
            stage_eval_newok()
        if "all" in stages or "report" in stages:
            write_report()
        log("PIPELINE_DONE")
    except Exception:
        log("PIPELINE_FAIL\n" + traceback.format_exc())
        raise


if __name__ == "__main__":
    main()
