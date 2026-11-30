# -*- coding: utf-8 -*-
"""Lightweight SIL debug process: no gclib/pandas/camera imports.

Listens to the same ui_debug_queue Control messages as debug_liubo_lixian
(OfflineScan / Stop) and feeds images via HAL + sil_feeder.
"""
from __future__ import annotations

import os
import queue
import threading
import time
from pathlib import Path

from xxp_platform.hal.factory import create_hardware
from xxp_platform.services.sil_feeder import feed_from_directory


class SilDebugBridge:
    def __init__(self, debug_ui_queue, ui_debug_queue, debug_image_queue, image_debug_queue):
        self.debug_ui_queue = debug_ui_queue
        self.ui_debug_queue = ui_debug_queue
        self.debug_image_queue = debug_image_queue
        self.image_debug_queue = image_debug_queue
        self.stop_flag = False
        self.hw = create_hardware("sil")
        self.hw.connect_all()
        if self.debug_ui_queue:
            self.debug_ui_queue.put({"type": "hardware_info", "data": "SIL HAL ready (no real hardware)"})
        print("[SilDebugBridge] ready")
        self._loop()

    def _loop(self):
        while True:
            try:
                msg = self.ui_debug_queue.get(timeout=1)
            except queue.Empty:
                continue
            if not msg or msg.get("type") != "Control":
                continue
            func = msg.get("func")
            if func in ("OfflineScan", "Scan"):
                self.stop_flag = False
                root = msg.get("image_root") or os.environ.get("XXP_OFFLINE_IMAGE_ROOT")
                threading.Thread(target=self._run_feed, args=(root,), daemon=True).start()
            elif func == "Stop":
                self.stop_flag = True
                print("[SilDebugBridge] stop requested")

    def _run_feed(self, image_root):
        try:
            from xxp_platform.services.sil_logger import get_logger

            log = get_logger("feeder")
        except Exception:
            log = None
        try:
            if not image_root:
                print("[SilDebugBridge] no image_root")
                if self.debug_ui_queue:
                    self.debug_ui_queue.put({"type": "error", "data": "未指定离线图像目录"})
                return
            root = Path(image_root)
            if not root.exists():
                print(f"[SilDebugBridge] missing: {root}")
                if self.debug_ui_queue:
                    self.debug_ui_queue.put({"type": "error", "data": f"目录不存在: {root}"})
                return
            if self.debug_ui_queue:
                self.debug_ui_queue.put({"type": "info", "data": {"start_time": time.time()}})
            if log:
                log.info("feed start root=%s", root)
            sent = feed_from_directory(
                root,
                self.debug_image_queue.put,
                hw=self.hw,
                stop_flag=lambda: self.stop_flag,
            )
            print(f"[SilDebugBridge] feed done, bundles={sent}")
            if log:
                log.info("feed done bundles=%s", sent)
            if sent <= 0:
                if self.debug_ui_queue:
                    self.debug_ui_queue.put(
                        {"type": "error", "data": f"目录中未找到完整 pos*_surface*_* 图像: {root}"}
                    )
            # 演示集通常 <<144：投喂结束后发 EOF，让 Mock/算法进程通知 UI 检测完成
            time.sleep(0.5)
            self.debug_image_queue.put({"__sil_eof__": True})
        except Exception as e:
            import traceback

            print(f"[SilDebugBridge] feed error: {e}")
            traceback.print_exc()
            if log:
                log.exception("feed error")
            if self.debug_ui_queue:
                self.debug_ui_queue.put({"type": "error", "data": f"喂图失败: {e}"})
            try:
                self.debug_image_queue.put({"__sil_eof__": True})
            except Exception:
                pass