# -*- coding: utf-8 -*-
"""Prepare SIL-compatible demo batches from 9.21 / 9.29 focus-only scans."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMO_ROOT = ROOT / "sil_data" / "demo_batches"
SRC_921 = Path(r"D:\foctek_aoi_work\9.21焦面标注\焦面")
SRC_929_VAL = Path(r"D:\foctek_aoi_work\eval_929_v2_reviewed\images\val")
SRC_929_VAL_FB = Path(r"D:\foctek_aoi_work\eval_929\images\val")

_POS = re.compile(r"pos\D*?(\d+)", re.I)
_NUM = re.compile(r"^(\d+)$")
IMG_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}


def _link_or_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        try:
            dst.unlink()
        except Exception:
            return
    try:
        os.link(src, dst)
        return
    except Exception:
        pass
    try:
        os.symlink(src, dst)
        return
    except Exception:
        pass
    shutil.copy2(src, dst)


def collect_focus_map(src: Path) -> dict:
    m = {}
    if not src.exists():
        return m
    for p in sorted(src.iterdir()):
        if not p.is_file() or p.suffix.lower() not in IMG_EXTS:
            continue
        stem = p.stem
        if "surface2" in stem.lower():
            continue
        mm = _POS.search(stem)
        if mm:
            low = stem.lower()
            if (("焦前" in stem) or ("焦后" in stem) or ("front" in low) or ("back" in low)) and (
                "焦面" not in stem and "focus" not in low
            ):
                continue
            pos = int(mm.group(1))
            if pos in m and ("焦面" not in stem and "focus" not in low):
                continue
            m[pos] = p
            continue
        nn = _NUM.match(stem)
        if nn:
            m[int(nn.group(1))] = p
    return m


def expand_batch(name, focus_map, out: Path, max_pos):
    out.mkdir(parents=True, exist_ok=True)
    for old in list(out.iterdir()):
        if old.is_file() and old.suffix.lower() in IMG_EXTS:
            old.unlink()
    positions = sorted(focus_map.keys())
    if max_pos is not None:
        positions = positions[:max_pos]
    n_files = 0
    for pos in positions:
        src = focus_map[pos]
        suf = src.suffix.lower()
        for surface in (1, 2):
            for kind in ("焦前", "焦面", "焦后"):
                dst = out / f"pos{pos}_surface{surface}_{kind}{suf}"
                _link_or_copy(src, dst)
                n_files += 1
    meta = {
        "batch": name,
        "source_focus_images": len(focus_map),
        "demo_positions": positions,
        "n_files": n_files,
        "note": "焦前/焦后/surface2 duplicated from 焦面 for SIL feeder; factory-like naming only.",
        "out": str(out),
    }
    (out / "BATCH_META.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--max", type=int, default=12)
    args = ap.parse_args()
    max_pos = None if args.full else max(1, args.max)
    src929 = SRC_929_VAL if SRC_929_VAL.exists() else SRC_929_VAL_FB
    jobs = [
        ("batch_921_20260921", collect_focus_map(SRC_921)),
        ("batch_929_20260929", collect_focus_map(src929)),
    ]
    summary = []
    DEMO_ROOT.mkdir(parents=True, exist_ok=True)
    for name, fmap in jobs:
        if not fmap:
            print(f"[WARN] no focus images for {name} src check needed")
            continue
        meta = expand_batch(name, fmap, DEMO_ROOT / name, max_pos)
        summary.append(meta)
        print(f"[OK] {name}: positions={len(meta['demo_positions'])} files={meta['n_files']} -> {meta['out']}")
    (DEMO_ROOT / "INDEX.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[OK] index -> {DEMO_ROOT / 'INDEX.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
