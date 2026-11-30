# -*- coding: utf-8 -*-
"""Lightweight ImageProcessor stand-in for SIL algorithm iteration without YOLO/GPU.

Speaks the same queue contract as `image_processor_updown.ImageProcessor`:
  - consume debug_image_queue bundles (3 cameras)
  - emit Sample_detection_result after two surfaces
"""
from __future__ import annotations

import os
import queue
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

import cv2
import numpy as np

from xxp_platform.hal.factory import CAM_BACK, CAM_FOCU, CAM_FRONT


class MockImageProcessor:
    def __init__(self, debug_image_queue, image_debug_queue, ui_image_queue, image_ui_queue):
        self.debug_image_queue = debug_image_queue
        self.image_debug_queue = image_debug_queue
        self.ui_image_queue = ui_image_queue
        self.image_ui_queue = image_ui_queue
        self.Tray_id = None
        self.scan_part_counter = 0
        self.final_sample_position = 0
        self.pending: Dict[str, Any] = {}
        result_root = Path(os.environ.get("XXP_RESULT_ROOT", "sil_data/results"))
        self.result_dir = result_root / datetime.now().strftime("%Y%m%d_%H%M%S") / "检测结果"
        self.result_dir.mkdir(parents=True, exist_ok=True)
        self._stop = False
        threading.Thread(target=self._loop_debug, daemon=True).start()
        threading.Thread(target=self._loop_ui, daemon=True).start()
        print("[MockImageProcessor] ready (XXP_ALGO=mock)")

    def _loop_ui(self):
        while not self._stop:
            try:
                data = self.ui_image_queue.get(timeout=1)
            except queue.Empty:
                continue
            if data and data.get("type") == "info" and isinstance(data.get("data"), dict):
                self.Tray_id = data["data"].get("tray_id", self.Tray_id)

    def _detect_simple(self, frame: np.ndarray) -> Dict[str, Any]:
        """Tiny classical detector for SIL: bright blob count as defect proxy."""
        gray = frame if frame.ndim == 2 else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        blur = cv2.GaussianBlur(gray, (5, 5), 0)
        _, th = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        # bright defects on dark field → invert if needed
        if np.mean(gray) > 127:
            th = cv2.bitwise_not(th)
        cnts, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        defections = []
        vis = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR) if gray.ndim == 2 else frame.copy()
        for c in cnts:
            area = cv2.contourArea(c)
            if area < 8 or area > gray.size * 0.05:
                continue
            x, y, w, h = cv2.boundingRect(c)
            defections.append(
                {
                    "defection_type": "point_defect",
                    "defection_pos": (x + w / 2, y + h / 2),
                    "defection_size": float(max(w, h)),
                    "reason": "mock_blob",
                }
            )
            cv2.rectangle(vis, (x, y), (x + w, y + h), (0, 0, 255), 1)
        # SIL mock rule: any blob → NG (quality 0)
        quality = 0 if defections else 1
        return {"quality": quality, "defections": defections, "result_img": vis}

    def _loop_debug(self):
        while not self._stop:
            try:
                bundle = self.debug_image_queue.get(timeout=1)
            except queue.Empty:
                continue
            if not isinstance(bundle, dict):
                continue
            if bundle.get("__sil_eof__"):
                self.image_ui_queue.put({"type": "info", "data": "finish"})
                print("[MockImageProcessor] SIL EOF → finish")
                continue
            focus = bundle.get(CAM_FOCU) or bundle.get("focus")
            if not focus:
                continue
            frame = focus["frame"]
            det = self._detect_simple(frame)
            part = self.scan_part_counter + 1
            pic_path = focus.get("pic_path", "")
            result_pic = str(self.result_dir / f"tmp_s{part}.jpg")
            cv2.imwrite(result_pic, det["result_img"])

            if self.scan_part_counter == 0:
                self.pending = {
                    "quality": det["quality"],
                    "pic_path": pic_path,
                    "defections": det["defections"],
                    "result_pic_path": result_pic,
                    "result_img": det["result_img"],
                }
                self.scan_part_counter = 1
            else:
                self.final_sample_position += 1
                final_res = 1 if self.pending["quality"] == 1 and det["quality"] == 1 else 0
                final_def = self.pending["defections"] + det["defections"]
                s1 = str(self.result_dir / f"{self.Tray_id}_pos{self.final_sample_position}_surface上.jpg")
                s2 = str(self.result_dir / f"{self.Tray_id}_pos{self.final_sample_position}_surface下.jpg")
                cv2.imwrite(s1, self.pending["result_img"])
                cv2.imwrite(s2, det["result_img"])
                sample = {
                    "Tray_id": self.Tray_id,
                    "quality": final_res,
                    "pic_path": {"surface_1": self.pending["pic_path"], "surface_2": pic_path},
                    "pos": self.final_sample_position,
                    "defections": final_def,
                    "result_pic_path": {"surface_1": s1, "surface_2": s2},
                    "result_img": [self.pending["result_img"], det["result_img"]],
                }
                self.image_ui_queue.put({"type": "Sample_detection_result", "sample_data": sample})
                self.pending = {}
                self.scan_part_counter = 0
                if self.final_sample_position >= 144:
                    self.final_sample_position = 0
                    self.image_ui_queue.put({"type": "info", "data": "finish"})
            # keep CAM_BACK/FRONT referenced for protocol clarity
            _ = bundle.get(CAM_BACK), bundle.get(CAM_FRONT)
            time.sleep(0.01)
