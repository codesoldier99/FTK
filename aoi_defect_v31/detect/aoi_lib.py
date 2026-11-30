# -*- coding: utf-8 -*-
"""Shared eval helpers (EVAL_PROTOCOL_v1 compatible): class-aware greedy IoU>=0.5 matching,
wafer NG = any kept pred with area>=9px^2. Pure numpy; works on cached predictions."""
import json
from pathlib import Path
import numpy as np

NAMES = {0: "splash", 1: "chipping", 2: "scratch"}
IOU_MATCH = 0.5
AREA_GATE = 9.0
_trap = getattr(np, "trapezoid", None) or getattr(np, "trapz")


def read_yolo(path, W, H):
    out = []
    p = Path(path)
    if not p.exists():
        return out
    for l in p.read_text(encoding="utf-8").splitlines():
        q = l.split()
        if len(q) < 5:
            continue
        c = int(float(q[0])); cx, cy, w, h = map(float, q[1:5])
        out.append({"cls": c, "xyxy": [(cx - w / 2) * W, (cy - h / 2) * H, (cx + w / 2) * W, (cy + h / 2) * H]})
    return out


def area(b):
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def iou(a, b):
    x1, y1, x2, y2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    if inter <= 0:
        return 0.0
    u = area(a) + area(b) - inter
    return inter / u if u > 0 else 0.0


def match(gts, preds, thr=IOU_MATCH):
    used_g, pairs = set(), []
    order = sorted(range(len(preds)), key=lambda i: -preds[i]["conf"])
    tp_flags = [False] * len(preds)
    for pi in order:
        p = preds[pi]; best, bg = 0.0, -1
        for gi, g in enumerate(gts):
            if gi in used_g or g["cls"] != p["cls"]:
                continue
            v = iou(g["xyxy"], p["xyxy"])
            if v >= thr and v > best:
                best, bg = v, gi
        if bg >= 0:
            used_g.add(bg); tp_flags[pi] = True; pairs.append((bg, pi))
    fn = [i for i in range(len(gts)) if i not in used_g]
    return pairs, fn, tp_flags


def ap101(tp, conf, npos):
    if npos == 0:
        return float("nan")
    if len(tp) == 0:
        return 0.0
    o = np.argsort(-np.asarray(conf)); tp = np.asarray(tp, float)[o]
    ctp = np.cumsum(tp); cfp = np.cumsum(1 - tp)
    rec = ctp / npos; prec = ctp / np.maximum(ctp + cfp, 1e-9)
    mrec = np.concatenate([[0.0], rec, [1.0]]); mpre = np.concatenate([[1.0], prec, [0.0]])
    mpre = np.flip(np.maximum.accumulate(np.flip(mpre)))
    x = np.linspace(0, 1, 101)
    return float(_trap(np.interp(x, mrec, mpre), x))


def default_keep(p):
    return True


def evaluate(gt, preds, conf_thr=0.25, cls_conf=None, min_area=AREA_GATE, cls_area=None, keep=default_keep):
    """gt: stem->list{cls,xyxy}; preds: stem->list{cls,conf,xyxy,...}.
    cls_conf / cls_area: per-class overrides. keep: extra filter (e.g. brightness)."""
    cls_conf = cls_conf or {}; cls_area = cls_area or {}
    TP = FP = FN = 0
    per = {c: {"tp": 0, "fp": 0, "fn": 0} for c in NAMES}
    ap_tp = {c: [] for c in NAMES}; ap_cf = {c: [] for c in NAMES}; npos = {c: 0 for c in NAMES}
    w_tp = w_fn = w_tn = w_fp = 0; w_loc = 0
    fn_w, fp_w = [], []
    for s in sorted(gt):
        g = gt[s]; P = [p for p in preds.get(s, []) if keep(p)]
        for x in g:
            npos[x["cls"]] += 1
        # mAP: all cached preds (conf>=0.05) passing keep filter
        _, _, fl = match(g, P)
        for p, f in zip(P, fl):
            ap_tp[p["cls"]].append(1 if f else 0); ap_cf[p["cls"]].append(p["conf"])
        K = [p for p in P if p["conf"] >= cls_conf.get(p["cls"], conf_thr)]
        pairs, fn, fl = match(g, K)
        TP += len(pairs); FN += len(fn); FP += sum(1 for f in fl if not f)
        for gi, pi in pairs:
            per[g[gi]["cls"]]["tp"] += 1
        for gi in fn:
            per[g[gi]["cls"]]["fn"] += 1
        for p, f in zip(K, fl):
            if not f:
                per[p["cls"]]["fp"] += 1
        Kw = [p for p in K if area(p["xyxy"]) >= cls_area.get(p["cls"], min_area)]
        ng_pred = len(Kw) > 0
        if g:
            if ng_pred:
                w_tp += 1
                if any(iou(x["xyxy"], p["xyxy"]) > 0.1 for x in g for p in Kw):
                    w_loc += 1
            else:
                w_fn += 1; fn_w.append(s)
        else:
            if ng_pred:
                w_fp += 1; fp_w.append(s)
            else:
                w_tn += 1
    aps = {NAMES[c]: ap101(ap_tp[c], ap_cf[c], npos[c]) for c in NAMES}
    valid = [v for v in aps.values() if v == v]
    return {
        "box": {"tp": TP, "fp": FP, "fn": FN, "P": TP / max(TP + FP, 1), "R": TP / max(TP + FN, 1),
                "mAP50": float(np.mean(valid)) if valid else None, "AP50": aps,
                "per_class": {NAMES[c]: per[c] for c in NAMES}},
        "wafer": {"n_ng": w_tp + w_fn, "n_ok": w_tn + w_fp, "tp": w_tp, "fn": w_fn, "tn": w_tn, "fp": w_fp,
                  "sens": w_tp / max(w_tp + w_fn, 1), "spec": w_tn / max(w_tn + w_fp, 1),
                  "tp_localized": w_loc, "fn_stems": fn_w, "fp_stems": fp_w},
    }


def load_preds(path):
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    return d
