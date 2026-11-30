# -*- coding: utf-8 -*-
"""Reusable lens ROI post-filter for FOCTEK AOI detections.

Usage after NMS / tile-merge (full-image xyxy boxes):
    from roi_filter import load_params, filter_preds
    params = load_params()
    kept = filter_preds(preds, **params)
"""
from __future__ import annotations
import json
from pathlib import Path

DEFAULT_PARAMS = Path(__file__).with_name("roi_params.json")


def load_params(path=None):
    p = Path(path) if path else DEFAULT_PARAMS
    d = json.loads(p.read_text(encoding="utf-8-sig"))
    r = d["recommended"]
    return {"cx": float(r["cx"]), "cy": float(r["cy"]), "r": float(r["r"]), "rule": r.get("rule", "box_center_inside_circle")}


def box_center(xyxy):
    x1, y1, x2, y2 = xyxy
    return (x1 + x2) / 2.0, (y1 + y2) / 2.0


def keep_box(xyxy, cx, cy, r, rule="box_center_inside_circle"):
    if rule == "box_center_inside_circle":
        bx, by = box_center(xyxy)
        return (bx - cx) ** 2 + (by - cy) ** 2 <= r * r
    raise ValueError(f"unknown rule: {rule}")


def filter_preds(preds, cx, cy, r, rule="box_center_inside_circle"):
    """preds: list of dicts with key xyxy=[x1,y1,x2,y2]. Returns kept list."""
    return [p for p in preds if keep_box(p["xyxy"], cx, cy, r, rule=rule)]
