# -*- coding: utf-8 -*-
"""Build 1024 tile dataset (train=infer geometry, native 2048 res, ~20% overlap) from dataset v3 TRAIN/VAL only.
9.29 holdout is NOT touched."""
import json, random, sys
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import cv2, numpy as np

SRC = Path(r"D:\光学表面瑕疵检测数据集_v3")
DST = Path(r"D:\foctek_aoi_work\datasets\tiles_v3_1024_v31")
TILE, OVL = 1024, 0.2
SEED = 31
CAP = {"train": (9000, 2600), "val": (900, 250)}   # (pos tiles, bg tiles)


def tiles_for(L):
    if L <= TILE:
        return [0]
    step = int(TILE * (1 - OVL))
    xs = list(range(0, L - TILE + 1, step))
    if xs[-1] != L - TILE:
        xs.append(L - TILE)
    return xs


def plan_one(args):
    split, img_path = args
    lbl = SRC / "labels" / split / (img_path.stem + ".txt")
    im = cv2.imdecode(np.fromfile(str(img_path), np.uint8), cv2.IMREAD_UNCHANGED)
    H, W = im.shape[:2]
    boxes = []
    if lbl.exists():
        for l in lbl.read_text(encoding="utf-8").splitlines():
            q = l.split()
            if len(q) >= 5:
                c = int(float(q[0])); cx, cy, w, h = map(float, q[1:5])
                boxes.append((c, (cx - w / 2) * W, (cy - h / 2) * H, (cx + w / 2) * W, (cy + h / 2) * H))
    out = []
    for yy in tiles_for(H):
        for xx in tiles_for(W):
            tw, th = min(TILE, W), min(TILE, H)
            kept, cut = [], False
            for c, x1, y1, x2, y2 in boxes:
                a = max(0, x2 - x1) * max(0, y2 - y1)
                X1, Y1, X2, Y2 = max(x1, xx), max(y1, yy), min(x2, xx + tw), min(y2, yy + th)
                if X2 <= X1 or Y2 <= Y1:
                    continue
                ca = (X2 - X1) * (Y2 - Y1)
                if a > 0 and ca / a >= 0.4 and (X2 - X1) >= 1.5 and (Y2 - Y1) >= 1.5:
                    kept.append((c, (X1 + X2) / 2 - xx, (Y1 + Y2) / 2 - yy, X2 - X1, Y2 - Y1))
                else:
                    cut = True
            out.append({"split": split, "img": str(img_path), "x": xx, "y": yy, "tw": tw, "th": th,
                        "boxes": kept, "cut": cut, "src_has_boxes": len(boxes) > 0})
    return out


def write_one(args):
    i, t = args
    im = cv2.imdecode(np.fromfile(t["img"], np.uint8), cv2.IMREAD_UNCHANGED)
    if im.ndim == 2:
        im = cv2.cvtColor(im, cv2.COLOR_GRAY2BGR)
    crop = im[t["y"]:t["y"] + t["th"], t["x"]:t["x"] + t["tw"]]
    name = f"{Path(t['img']).stem}_x{t['x']}_y{t['y']}"
    d = DST / "images" / t["split"]; d.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(d / f"{name}.jpg"), crop, [int(cv2.IMWRITE_JPEG_QUALITY), 97])
    ld = DST / "labels" / t["split"]; ld.mkdir(parents=True, exist_ok=True)
    tw, th = t["tw"], t["th"]
    (ld / f"{name}.txt").write_text("".join(f"{c} {cx/tw:.6f} {cy/th:.6f} {w/tw:.6f} {h/th:.6f}\n" for c, cx, cy, w, h in t["boxes"]), encoding="utf-8")
    return name


def main():
    random.seed(SEED)
    jobs = []
    for split in ("train", "val"):
        for p in sorted((SRC / "images" / split).iterdir()):
            if p.suffix.lower() in (".bmp", ".jpg", ".png"):
                jobs.append((split, p))
    with ProcessPoolExecutor(12) as ex:
        plans = [t for r in ex.map(plan_one, jobs, chunksize=16) for t in r]
    stats = {}
    chosen = []
    for split in ("train", "val"):
        P = [t for t in plans if t["split"] == split and t["boxes"]]
        # bg: tiles with no boxes and no cut boxes (avoid unlabeled partial defects)
        B = [t for t in plans if t["split"] == split and not t["boxes"] and not t["cut"]]
        Bok = [t for t in B if not t["src_has_boxes"]]; Bdef = [t for t in B if t["src_has_boxes"]]
        npos, nbg = CAP[split]
        random.shuffle(P); random.shuffle(Bok); random.shuffle(Bdef)
        Ps = P[:npos]; Bs = Bok[: nbg // 2] + Bdef[: nbg - nbg // 2]
        chosen += Ps + Bs
        stats[split] = {"pos_avail": len(P), "bg_avail_okimg": len(Bok), "bg_avail_defimg": len(Bdef),
                        "pos_used": len(Ps), "bg_used": len(Bs),
                        "boxes": sum(len(t["boxes"]) for t in Ps)}
    with ProcessPoolExecutor(12) as ex:
        list(ex.map(write_one, list(enumerate(chosen)), chunksize=32))
    (DST / "data.yaml").write_text(
        f"# v31 tile dataset from dataset v3 train/val ONLY (9.29 holdout excluded)\npath: {DST.as_posix()}\n"
        "train: images/train\nval: images/val\nnc: 3\nnames:\n  0: splash\n  1: chipping\n  2: scratch\n", encoding="utf-8")
    (DST / "BUILD_STATS.json").write_text(json.dumps({"tile": TILE, "overlap": OVL, "seed": SEED, "stats": stats,
        "rule": "box kept if >=40% area inside tile; bg tiles exclude any partially-cut box"}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
