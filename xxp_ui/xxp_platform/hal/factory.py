# -*- coding: utf-8 -*-
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List

from xxp_platform.hal.interfaces import CameraDevice, LightDevice, MotionDevice
from xxp_platform.hal.sim.camera import SimCamera
from xxp_platform.hal.sim.light import SimLight
from xxp_platform.hal.sim.motion import SimMotion

# Factory camera serials used by offline/online message contract
CAM_BACK = "DA3827093"  # 焦后
CAM_FRONT = "DA3562117"  # 焦前
CAM_FOCU = "DA3562103"  # 焦面


@dataclass
class HardwareBundle:
    cameras: Dict[str, CameraDevice]
    motion: MotionDevice
    light: LightDevice
    mode: str

    def connect_all(self) -> bool:
        ok = True
        ok = self.motion.connect() and ok
        ok = self.light.connect() and ok
        for cam in self.cameras.values():
            ok = cam.connect() and ok
        return ok

    def disconnect_all(self) -> None:
        for cam in self.cameras.values():
            cam.disconnect()
        self.light.disconnect()
        self.motion.disconnect()


def create_hardware(mode: str = "sil", image_size: int = 640) -> HardwareBundle:
    mode = (mode or "sil").lower()
    if mode in ("sil", "sim", "offline"):
        cameras = {
            CAM_BACK: SimCamera(CAM_BACK, image_size, image_size),
            CAM_FRONT: SimCamera(CAM_FRONT, image_size, image_size),
            CAM_FOCU: SimCamera(CAM_FOCU, image_size, image_size),
        }
        return HardwareBundle(
            cameras=cameras,
            motion=SimMotion(),
            light=SimLight(),
            mode="sil",
        )
    if mode in ("real", "factory"):
        raise NotImplementedError(
            "REAL mode uses legacy window.control drivers via main.py / debug_liubo_all. "
            "Do not call create_hardware('real') from SIL entry."
        )
    raise ValueError(f"Unknown hardware mode: {mode}")


def camera_ids() -> List[str]:
    return [CAM_BACK, CAM_FRONT, CAM_FOCU]
