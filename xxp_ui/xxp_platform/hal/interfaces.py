# -*- coding: utf-8 -*-
"""Hardware Abstraction Layer interfaces (dac-3d style)."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

import numpy as np


@dataclass
class FramePacket:
    """One camera frame with metadata."""

    camera_id: str
    frame: np.ndarray
    pic_path: str = ""
    meta: Optional[Dict[str, Any]] = None


class HardwareDevice(ABC):
    @abstractmethod
    def connect(self) -> bool:
        ...

    @abstractmethod
    def disconnect(self) -> None:
        ...

    @abstractmethod
    def is_connected(self) -> bool:
        ...


class CameraDevice(HardwareDevice):
    @abstractmethod
    def grab(self) -> FramePacket:
        ...

    @abstractmethod
    def set_exposure_us(self, exposure_us: float) -> None:
        ...


class MotionDevice(HardwareDevice):
    @abstractmethod
    def home(self) -> bool:
        ...

    @abstractmethod
    def move_xy(self, x_mm: float, y_mm: float) -> bool:
        ...

    @abstractmethod
    def move_z(self, z_um: float) -> bool:
        ...

    @abstractmethod
    def get_xy(self) -> Tuple[float, float]:
        ...


class LightDevice(HardwareDevice):
    @abstractmethod
    def set_channel(self, channel: int, value: int) -> None:
        ...

    @abstractmethod
    def off(self) -> None:
        ...
