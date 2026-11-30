# -*- coding: utf-8 -*-
"""Compare all variants on 9.29 (orig / v2_reviewed) + in-dist v3 val/test; tune gates on v3 val ONLY."""
import itertools, json, os
from collections import Counter
from pathlib import Path
from aoi_lib import read_yolo, evaluate, area, match, iou, NAMES

if os.name == "nt":
    W = Path(r"D:\foctek_aoi_work\next_20261030"); C = W / "pred_cache"
    L = {"929orig": Path(r"D:\foctek_aoi_work\eval_929\labels\val"),
         "929v2": Path(r"D:\foctek_aoi_work\eval_929_v2_reviewed\labels\val"),
         "v3val": Path(r"D:\光学表面瑕疵检测数据集_v3\labels\val"),
         "v3test": Path(r"D:\光学表面瑕疵检测数据集_v3\labels\test")}
else:
    W = Path("/workspace/aoi/out"); C = Path("/workspace/aoi/st")
    L = {"929orig": C / "l929", "929v2": W / "eval_929_v2_reviewed/labels/val", "v3val": C / "v3val", "v3test": C / "v3test"}

VARIANTS = {  # name: {set: cache file}
    "v30_full": {"929": "full_929.json", "v3val": "full_v3val.json", "v3test": "full_v3test.json"},
    "v30_tile(未训tile)": {"929": "tile_929.json"},
    "v31_tile": {"929": "v31_tile_929.json", "v3val": "v31_tile_v3val.json", "v3test": "v31_tile_v3test.json"},
    "v31_full": {"929": "v31_full_929.json", "v3val": "v31_full_v3val.json", "v3test": "v31_full_v3test.json"},
    # v32: 4-class model, class 3 = spot(脏污) is dropped; "+spotsupp" also drops defect boxes overlapping a more-confident spot box
    "v32_tile": {"929": "v32_tile_929.json", "v3val": "v32_tile_v3val.json", "v3test": "v32_tile_v3test.json"},
    "v32_tile+spotsupp": {"929": "v32_tile_929.json", "v3val": "v32_tile_v3val.json", "v3test": "v32_tile_v3test.json", "post": "spotsupp"},
    "v32_full": {"929": "v32_full_929.json", "v3val": "v32_full_v3val.json", "v3test": "v32_full_v3test.json"},
}
CONFS = [0.05, 0.08, 0.1, 0.12, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.5, 0.6]


def spotsupp(P, thr=0.3):
    S = [p for p in P if p["cls"] == 3]
    return [p for p in P if p["cls"] < 3 and not any(iou(p["xyxy"], q["xyxy"]) > thr and q["conf"] > p["conf"] for q in S)]


def load(fn, lbl, post=None):
    p = C / fn
    if not p.exists():
        return None
    d = json.loads(p.read_text(encoding="utf-8"))
    gt = {s: read_yolo(lbl / f"{s}.txt", *d[s]["wh"]) for s in d}
    f = spotsupp if post == "spotsupp" else (lambda P: [q for q in P if q["cls"] < 3])
    return gt, {s: f(d[s]["preds"]) for s in d}


def wafer_fast(gt, pr, tc):
    tp = fn = tn = fp = 0
    for s, g in gt.items():
        ng = any(p["conf"] >= tc[p["cls"]] and area(p["xyxy"]) >= 9 for p in pr[s])
        if g: tp += ng; fn += not ng
        else: fp += ng; tn += not ng
    return tp / max(tp + fn, 1), tn / max(tn + fp, 1)


def tune(gt, pr, target=0.99):
    best = None
    for tc in itertools.product(CONFS, repeat=3):
        se, sp = wafer_fast(gt, pr, dict(enumerate(tc)))
        key = (se >= target, sp if se >= target else se, se)
        if best is None or key > best[0]:
            best = (key, tc, se, sp)
    return dict(enumerate(best[1])), best[2], best[3]


def short(r):
    b, w = r["box"], r["wafer"]
    return {"P": round(b["P"], 3), "R": round(b["R"], 3), "mAP50_own": round(b["mAP50"], 3), "TP": b["tp"], "FP": b["fp"], "FN": b["fn"],
            "sens": round(w["sens"], 4), "spec": round(w["spec"], 4), "FN_wafers": w["fn_stems"], "FP_wafers": w["fp_stems"],
            "n_ng": w["n_ng"], "n_ok": w["n_ok"], "AP50": {k: round(v, 3) for k, v in b["AP50"].items()}}


out = {}
for vn, files in VARIANTS.items():
    R = {}
    post = files.get("post")
    d929o = load(files["929"], L["929orig"], post) if "929" in files else None
    if d929o is None:
        continue
    d929 = load(files["929"], L["929v2"], post)
    for c in (0.25, 0.5):
        R[f"929orig@{c}"] = short(evaluate(*d929o, conf_thr=c))
        R[f"929v2@{c}"] = short(evaluate(*d929, conf_thr=c))
    dval = load(files["v3val"], L["v3val"], post) if "v3val" in files else None
    dtest = load(files["v3test"], L["v3test"], post) if "v3test" in files else None
    if dval and dtest:
        for c in (0.25, 0.5):
            R[f"v3val@{c}"] = short(evaluate(*dval, conf_thr=c)); R[f"v3test@{c}"] = short(evaluate(*dtest, conf_thr=c))
        tc, se, sp = tune(*dval)
        R["gate_tuned_on_v3val"] = {"cls_conf": {NAMES[k]: v for k, v in tc.items()}, "val_sens": round(se, 4), "val_spec": round(sp, 4)}
        R["gate@v3test"] = short(evaluate(*dtest, cls_conf=tc))
        R["gate@929v2"] = short(evaluate(*d929, cls_conf=tc))
    # optimistic (tuned on 9.29 itself!) global conf maximizing sens+spec, and best spec with sens>=0.95
    sweep = []
    for c in CONFS:
        se, sp = wafer_fast(d929[0], d929[1], {0: c, 1: c, 2: c}); sweep.append((c, round(se, 4), round(sp, 4)))
    R["929v2_conf_sweep(仅观察,勿据此调参)"] = sweep
    out[vn] = R
    print(vn, json.dumps({k: (v if not isinstance(v, dict) else {kk: v[kk] for kk in v if kk in ("P", "R", "mAP50_own", "sens", "spec", "cls_conf", "val_sens", "val_spec")}) for k, v in R.items()}, ensure_ascii=False))

# hybrid: v30 tile splash + v30 full others; v31 tile + v30 full chipping/scratch
def hybrid(a, b, cls_from_a=(0,)):
    return {s: [p for p in a[s] if p["cls"] in cls_from_a] + [p for p in b[s] if p["cls"] not in cls_from_a] for s in a}
H = {}
f = load("full_929.json", L["929v2"]); t = load("tile_929.json", L["929v2"]); t31 = load("v31_tile_929.json", L["929v2"])
if t:
    for c in (0.25, 0.5):
        H[f"v30tile_splash+v30full_other@{c}"] = short(evaluate(f[0], hybrid(t[1], f[1]), conf_thr=c))
if t31:
    for c in (0.25, 0.5):
        H[f"v31tile_splash+v30full_other@{c}"] = short(evaluate(f[0], hybrid(t31[1], f[1]), conf_thr=c))
        # union ensemble: wafer NG if either flags
        H[f"union(v31tile,v30full)@{c}"] = short(evaluate(f[0], {s: t31[1][s] + f[1][s] for s in f[1]}, conf_thr=c))
out["hybrids_929v2"] = H
for k, v in H.items():
    print(k, {kk: v[kk] for kk in ("P", "R", "sens", "spec")})

# ---------- error analysis (v30 full, v2 @0.25) ----------
gt, pr = f
buckets = [(0, 3), (3, 8), (8, 16), (16, 32), (32, 64), (64, 1e9)]
def bname(m):
    for lo, hi in buckets:
        if lo <= m < hi: return f"{lo}-{'inf' if hi > 1e8 else hi}px"
EA = {}
t32 = load("v32_tile_929.json", L["929v2"])
for vn, P in [("v30_full", pr)] + ([("v31_tile", t31[1])] if t31 else []) + ([("v32_tile", t32[1])] if t32 else []):
    fnb = {n: Counter() for n in NAMES.values()}; totb = {n: Counter() for n in NAMES.values()}
    for s in gt:
        K = [p for p in P[s] if p["conf"] >= 0.25]
        _, fn, _ = match(gt[s], K)
        for i, g in enumerate(gt[s]):
            x1, y1, x2, y2 = g["xyxy"]; b = bname(max(x2 - x1, y2 - y1))
            totb[NAMES[g["cls"]]][b] += 1
            if i in fn: fnb[NAMES[g["cls"]]][b] += 1
    EA[vn] = {"FN_by_class_size(max side, 2048原图px) missed/total @0.25": {k: {b: f"{fnb[k][b]}/{totb[k][b]}" for b in sorted(totb[k], key=lambda x: float(x.split('-')[0]))} for k in totb}}
out["error_analysis_929v2"] = EA
(W / "COMPARE_ALL.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(EA, ensure_ascii=False, indent=1))
