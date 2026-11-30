# -*- coding: utf-8 -*-
"""Headless SIL pipeline test (no PyQt login): HAL → feeder → Mock/YOLO processor → results."""
from __future__ import annotations

import multiprocessing
import os
import queue
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from xxp_platform.hal.factory import create_hardware
from xxp_platform.runtime.bootstrap import bootstrap
from xxp_platform.services.sil_feeder import feed_from_directory, write_synthetic_fixture


def _processor_proc(debug_image_queue, image_debug_queue, ui_image_queue, image_ui_queue):
    from xxp_platform.services.mock_image_processor import MockImageProcessor

    MockImageProcessor(debug_image_queue, image_debug_queue, ui_image_queue, image_ui_queue)
    while True:
        time.sleep(1)


def main():
    cfg = bootstrap(ROOT / "configs" / "system.sil.yaml")
    os.environ["XXP_ALGO"] = "mock"
    write_synthetic_fixture(cfg.offline_image_root, n_samples=2)

    debug_image_queue = multiprocessing.Queue()
    image_debug_queue = multiprocessing.Queue()
    ui_image_queue = multiprocessing.Queue()
    image_ui_queue = multiprocessing.Queue()

    p = multiprocessing.Process(
        target=_processor_proc,
        args=(debug_image_queue, image_debug_queue, ui_image_queue, image_ui_queue),
    )
    p.start()

    # notify tray id
    ui_image_queue.put({"type": "info", "data": {"tray_id": 1}})
    time.sleep(0.5)

    hw = create_hardware("sil")
    hw.connect_all()
    sent = feed_from_directory(cfg.offline_image_root, debug_image_queue.put, hw=hw)
    print(f"[headless] bundles sent: {sent}")

    results = []
    deadline = time.time() + 30
    while time.time() < deadline and len(results) < sent // 2:
        try:
            msg = image_ui_queue.get(timeout=1)
        except queue.Empty:
            continue
        if msg.get("type") == "Sample_detection_result":
            results.append(msg["sample_data"])
            print(
                f"  pos={msg['sample_data']['pos']} quality={msg['sample_data']['quality']} "
                f"defects={len(msg['sample_data']['defections'])}"
            )

    p.terminate()
    hw.disconnect_all()
    ok = len(results) >= 1
    print(f"[headless] PASS={ok} samples={len(results)}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
