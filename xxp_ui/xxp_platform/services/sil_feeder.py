# -*- coding: utf-8 -*-
"""HAL-driven offline feeder — same bundle format as debug_liubo_lixian."""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

import cv2
import numpy as np

from xxp_platform.hal.factory import CAM_BACK, CAM_FOCU, CAM_FRONT, HardwareBundle


def imread_unicode(path: Path) -> Optional[np.ndarray]:
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
        if data.size:
            img = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
            if img is not None:
                return img
    except Exception:
        pass
    return cv2.imread(str(path), cv2.IMREAD_UNCHANGED)


def parse_flat_offline_images(root: Path) -> Dict[int, Dict[int, Dict[str, Path]]]:
    exts = {".bmp", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}
    pattern = re.compile(
        r"pos\D*?(\d+).*?surface\D*?(\d+).*?(焦后|焦面|焦前|back|focus|front)",
        re.IGNORECASE,
    )
    mapping: Dict[int, Dict[int, Dict[str, Path]]] = {}
    for p in root.iterdir():
        if not p.is_file() or p.suffix.lower() not in exts:
            continue
        m = pattern.search(p.stem.strip())
        if not m:
            continue
        pos, surface = int(m.group(1)), int(m.group(2))
        raw = m.group(3).lower()
        focus_type = {"back": "焦后", "front": "焦前", "focus": "焦面"}.get(raw, m.group(3))
        mapping.setdefault(pos, {}).setdefault(surface, {})[focus_type] = p
    required = {"焦后", "焦面", "焦前"}
    return {
        pos: surfaces
        for pos, surfaces in mapping.items()
        if 1 in surfaces
        and 2 in surfaces
        and required.issubset(surfaces[1])
        and required.issubset(surfaces[2])
    }


def build_bundle(back, front, focus, pos: int, surface: int, save_root: Path) -> dict:
    tag = f"pos{pos}_surface{surface}"
    save_root.mkdir(parents=True, exist_ok=True)
    return {
        "pos": int(pos),
        "surface": int(surface),
        CAM_FOCU: {"frame": focus, "pic_path": str(save_root / "焦面" / f"{tag}.bmp")},
        CAM_FRONT: {"frame": front, "pic_path": str(save_root / "焦前" / f"{tag}.bmp")},
        CAM_BACK: {"frame": back, "pic_path": str(save_root / "焦后" / f"{tag}.bmp")},
    }


def feed_from_directory(
    image_root: Path,
    put_fn: Callable[[dict], None],
    hw: Optional[HardwareBundle] = None,
    stop_flag: Optional[Callable[[], bool]] = None,
) -> int:
    """Feed all complete samples. Returns number of bundles sent."""
    root = Path(image_root)
    mapping = parse_flat_offline_images(root)
    runtime = root / "offline_runtime" / time.strftime("%Y-%m-%d-%H-%M-%S")
    for sub in ("焦后", "焦面", "焦前"):
        (runtime / sub).mkdir(parents=True, exist_ok=True)

    if hw:
        hw.motion.home()
        hw.light.set_channel(0, 128)

    sent = 0
    if mapping:
        for pos in sorted(mapping.keys()):
            if stop_flag and stop_flag():
                break
            if hw:
                hw.motion.move_xy(float(pos % 12), float(pos // 12))
            for surface_idx in (1, 2):
                files = mapping[pos][surface_idx]
                back = imread_unicode(files["焦后"])
                front = imread_unicode(files["焦前"])
                focus = imread_unicode(files["焦面"])
                if back is None or front is None or focus is None:
                    continue
                put_fn(build_bundle(back, front, focus, pos, surface_idx, runtime))
                sent += 1
        return sent

    # synthetic fallback via HAL cameras
    if hw is None:
        return 0
    for pos in range(1, 3):
        for surface_idx in (1, 2):
            hw.motion.move_xy(float(pos), float(surface_idx))
            back = hw.cameras[CAM_BACK].grab().frame
            front = hw.cameras[CAM_FRONT].grab().frame
            focus = hw.cameras[CAM_FOCU].grab().frame
            put_fn(build_bundle(back, front, focus, pos, surface_idx, runtime))
            sent += 1
    return sent


def write_synthetic_fixture(out_dir: Path, n_samples: int = 2, size: int = 512) -> Path:
    """Generate flat-named synthetic dark-field stacks for SIL."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(42)
    for pos in range(1, n_samples + 1):
        for surface in (1, 2):
            for kind in ("焦后", "焦面", "焦前"):
                img = rng.integers(15, 45, size=(size, size), dtype=np.uint8)
                # add a few splash-like points
                margin = max(4, size // 8)
                for _ in range(3 if pos % 2 else 0):
                    x = int(rng.integers(margin, size - margin))
                    y = int(rng.integers(margin, size - margin))
                    cv2.circle(img, (x, y), max(1, size // 128), 220, -1)
                mask = np.zeros_like(img)
                cv2.circle(mask, (size // 2, size // 2), size // 2 - 10, 255, -1)
                img = cv2.bitwise_and(img, mask)
                name = f"pos{pos}_surface{surface}_{kind}.png"
                ok, buf = cv2.imencode(".png", img)
                if ok:
                    buf.tofile(str(out_dir / name))
    return out_dir
