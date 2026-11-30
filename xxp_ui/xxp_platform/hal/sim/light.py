# -*- coding: utf-8 -*-
from __future__ import annotations

from xxp_platform.hal.interfaces import LightDevice


class SimLight(LightDevice):
    def __init__(self, device_id: str = "sim_light"):
        self.device_id = device_id
        self._connected = False
        self.channels = {0: 0, 1: 0, 2: 0}

    def connect(self) -> bool:
        self._connected = True
        return True

    def disconnect(self) -> None:
        self._connected = False
        self.off()

    def is_connected(self) -> bool:
        return self._connected

    def set_channel(self, channel: int, value: int) -> None:
        self.channels[int(channel)] = int(value)

    def off(self) -> None:
        for k in list(self.channels.keys()):
            self.channels[k] = 0
