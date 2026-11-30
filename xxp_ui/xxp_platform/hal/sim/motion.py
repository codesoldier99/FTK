# -*- coding: utf-8 -*-
from __future__ import annotations

import time
from typing import Tuple

from xxp_platform.hal.interfaces import MotionDevice


class SimMotion(MotionDevice):
    def __init__(self, device_id: str = "sim_motion", settle_s: float = 0.0):
        self.device_id = device_id
        self.settle_s = settle_s
        self._connected = False
        self._x = 0.0
        self._y = 0.0
        self._z = 0.0

    def connect(self) -> bool:
        self._connected = True
        return True

    def disconnect(self) -> None:
        self._connected = False

    def is_connected(self) -> bool:
        return self._connected

    def home(self) -> bool:
        self._x = self._y = self._z = 0.0
        if self.settle_s:
            time.sleep(self.settle_s)
        return True

    def move_xy(self, x_mm: float, y_mm: float) -> bool:
        self._x, self._y = float(x_mm), float(y_mm)
        if self.settle_s:
            time.sleep(self.settle_s)
        return True

    def move_z(self, z_um: float) -> bool:
        self._z = float(z_um)
        if self.settle_s:
            time.sleep(self.settle_s)
        return True

    def get_xy(self) -> Tuple[float, float]:
        return self._x, self._y
