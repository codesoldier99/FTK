# -*- coding: utf-8 -*-
from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Union

import cv2
import numpy as np

from xxp_platform.hal.interfaces import CameraDevice, FramePacket


def _imread(path: Path) -> Optional[np.ndarray]:
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
        if data.size:
            img = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
            if img is not None:
                return img
    except Exception:
        pass
    return cv2.imread(str(path), cv2.IMREAD_UNCHANGED)


class SimCamera(CameraDevice):
    """Replay frames from disk (or synthetic noise) — no SDK needed."""

    def __init__(
        self,
        device_id: str,
        width: int = 640,
        height: int = 640,
        image_paths: Optional[List[Union[str, Path]]] = None,
    ):
        self.device_id = device_id
        self.width = width
        self.height = height
        self.image_paths = [Path(p) for p in (image_paths or [])]
        self._idx = 0
        self._connected = False
        self._exposure_us = 10000.0

    def connect(self) -> bool:
        self._connected = True
        return True

    def disconnect(self) -> None:
        self._connected = False

    def is_connected(self) -> bool:
        return self._connected

    def set_exposure_us(self, exposure_us: float) -> None:
        self._exposure_us = float(exposure_us)

    def grab(self) -> FramePacket:
        if not self._connected:
            raise RuntimeError(f"SimCamera {self.device_id} not connected")
        pic_path = ""
        if self.image_paths:
            path = self.image_paths[self._idx % len(self.image_paths)]
            self._idx += 1
            frame = _imread(path)
            pic_path = str(path)
            if frame is None:
                frame = self._synthetic()
        else:
            frame = self._synthetic()
        return FramePacket(camera_id=self.device_id, frame=frame, pic_path=pic_path)

    def _synthetic(self) -> np.ndarray:
        rng = np.random.default_rng(abs(hash(self.device_id)) % (2**32))
        img = rng.integers(20, 60, size=(self.height, self.width), dtype=np.uint8)
        # dark-field-like bright spots
        for _ in range(5):
            y, x = int(rng.integers(20, self.height - 20)), int(rng.integers(20, self.width - 20))
            cv2.circle(img, (x, y), int(rng.integers(1, 4)), int(rng.integers(180, 255)), -1)
        # circular FOV
        mask = np.zeros_like(img)
        cv2.circle(mask, (self.width // 2, self.height // 2), min(self.width, self.height) // 2 - 8, 255, -1)
        return cv2.bitwise_and(img, mask)
