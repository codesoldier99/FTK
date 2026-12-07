# -*- coding: utf-8 -*-
"""串口光源控制器模拟：替换 window.control.light（lightControllor，COM3 9600）。

工厂协议（window/control/light.py）：
    light15control(1) → "$10100024" 开 / (0) → "$20100027" 关
    light60control(1) → "$10300026" 开 / (0) → "$20300025" 关
光源全关时相机帧变成暗场（SimWorld.render 里乘 dark_gain）。
"""
from __future__ import annotations

from xxp_platform.sim_factory.world import get_world

_CMDS = {
    "$10100024": ("light15", True), "$20100027": ("light15", False),
    "$10300026": ("light60", True), "$20300025": ("light60", False),
}


class _SimSerial:
    def __init__(self, port, world):
        self.port = port
        self.world = world
        self.written = []

    def write(self, data: bytes):
        self.written.append(bytes(data))
        cmd = bytes(data).decode("utf-8", "replace")
        if cmd in _CMDS:
            ch, on = _CMDS[cmd]
            self.world.lights[ch] = on
            self.world.log_event("light", ch, ("开" if on else "关") + f" ({cmd})")
        else:
            self.world.log_event("light", "raw", cmd)
        return len(data)

    def close(self):
        pass


class lightControllor:  # noqa: N801  与工厂类名一致
    def __init__(self):
        self.world = get_world()
        self.light = None
        self.laser = None
        self.initSerialPort()

    def initSerialPort(self):
        self.light = _SimSerial(self.world.cfg["light"].get("port", "COM3"), self.world)
        self.world.log_event("light", "open", self.light.port)

    def light15control(self, mode):
        self.light.write(("$20100027" if mode == 0 else "$10100024").encode("utf-8"))

    def light60control(self, mode):
        self.light.write(("$20300025" if mode == 0 else "$10300026").encode("utf-8"))

    def calculate_checksum(self, command):
        return sum(command) & 0xFF

    def generate_command(self, spinbox_value):
        base = [0x53, 0x0A, 0x02, 0x01, 0x00, 0x00, 0x00, spinbox_value & 0xFF]
        return base + [self.calculate_checksum(base), 0x0D]

    def laserpower(self, mode):
        self.world.log_event("laser", "power", "开" if mode == 0 else "关")

    def laserpower1(self, spinbox_value):
        self.world.log_event("laser", "power_level", str(self.generate_command(spinbox_value)))
