# -*- coding: utf-8 -*-
"""Galil gclib 模拟（工厂载物台 XY，IP 10.0.0.100）。

按工厂上位机 window/debug_liubo_all.py 实际用到的命令实现：
    GOpen('10.0.0.100 --direct -s ALL')
    pPOSX=<mm> / pPOSY=<mm>            赋值控制器变量
    XQ #MOVEX,1 / XQ #MOVEY,2          在线程 1/2 执行控制器程序：pMOVEX=1；PA pPOSX*6400；BG；AM；pMOVEX=0
    XQ#HOMEX / XQ#HOMEY                回零
    pMOVEX= / pMOVEY=                  查询运动标志（运动中 1.0000，停止 0.0000）
    TPA / TPB                          读位置（脉冲，6400 / mm）
控制器里 #MOVEX/#MOVEY 程序的内容在上位机代码里看不到，这里按变量名推断，需要和工厂 Galil 程序核对。
未知命令：和真控制器一样返回 '?'，gclib 抛 GclibError。
"""
from __future__ import annotations

import re
import threading
import time

from xxp_platform.sim_factory.world import get_world


class GclibError(Exception):
    pass


_ASSIGN = re.compile(r"^\s*([A-Za-z_]\w*)\s*=\s*([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*$")
_QUERY = re.compile(r"^\s*(?:MG\s+)?([A-Za-z_]\w*)\s*=?\s*$")
_XQ = re.compile(r"^\s*XQ\s*#\s*(\w+)\s*(?:,\s*(\d+))?\s*$", re.I)
_TP = re.compile(r"^\s*TP\s*([A-H]?)\s*$", re.I)


class py:  # noqa: N801  名字与真 gclib 一致：gclib.py()
    def __init__(self):
        self.world = get_world()
        self._open = False
        self._addr = ""

    # -------------------------------------------------------------- 连接
    def GVersion(self):
        return "gclib SIM 1.0 (xxp twin)"

    def GOpen(self, address: str):
        exp = str(self.world.cfg["stage"].get("address", "10.0.0.100"))
        if exp and exp not in address:
            raise GclibError(f"GOpen: 地址 {address} 无设备（仿真控制器在 {exp}）")
        self._open = True
        self._addr = address
        self.world.galil_connected = True
        self.world.log_event("galil", "GOpen", address)

    def GClose(self):
        self._open = False
        self.world.galil_connected = False
        self.world.log_event("galil", "GClose")

    def GInfo(self):
        return f"{self._addr}, DMC SIM, Rev 1.0"

    # -------------------------------------------------------------- 命令
    def GCommand(self, command: str) -> str:
        if not self._open:
            raise GclibError("GCommand: 未连接（先 GOpen）")
        cmd = str(command).strip()
        w = self.world
        w.comm_delay("stage")
        cpm = float(w.cfg["stage"]["counts_per_mm"])

        m = _XQ.match(cmd)
        if m:
            label = m.group(1).upper()
            if label == "MOVEX":
                self._run_move(w.x, "pMOVEX", w.galil_vars.get("pPOSX", 0.0), cpm)
            elif label == "MOVEY":
                self._run_move(w.y, "pMOVEY", w.galil_vars.get("pPOSY", 0.0), cpm)
            elif label in ("HOMEX", "HOMEY"):
                ax = w.x if label == "HOMEX" else w.y
                ax.move_to(0.0, speed=float(w.cfg["stage"]["home_speed_mm_s"]))
                w.log_event("galil", label, "回零")
            else:
                w.log_event("galil", "unknown_label", cmd)
                raise GclibError(f"question mark returned by controller: {cmd}")
            return ""

        m = _TP.match(cmd)
        if m:
            axis = (m.group(1) or "A").upper()
            ax = {"A": w.x, "B": w.y}.get(axis)
            if ax is None:
                return " 0"
            return f" {int(round(ax.pos() * cpm))}"

        m = _ASSIGN.match(cmd)
        if m:
            w.galil_vars[m.group(1)] = float(m.group(2))
            return ""

        m = _QUERY.match(cmd)
        if m:
            name = m.group(1)
            if name == "pMOVEX":
                return " 1.0000" if self._flag(w.x) else " 0.0000"
            if name == "pMOVEY":
                return " 1.0000" if self._flag(w.y) else " 0.0000"
            if name in w.galil_vars:
                return f" {w.galil_vars[name]:.4f}"
        w.log_event("galil", "unknown_command", cmd)
        raise GclibError(f"question mark returned by controller: {cmd}")

    # -------------------------------------------------------------- 内部
    def _flag(self, ax) -> bool:
        lat_until = getattr(ax, "_xq_pending_until", 0.0)
        if time.perf_counter() < lat_until:
            return False          # 程序线程还没执行到 pMOVE=1（xq_latency_ms 故障注入）
        return ax.moving()

    def _run_move(self, ax, flag: str, target_mm: float, cpm: float):
        w = self.world
        tgt = round(target_mm * cpm) / cpm          # 控制器按整脉冲定位
        lat = float(w.cfg["stage"].get("xq_latency_ms", 0.0) or 0.0) / 1000.0 * max(w.time_scale, 1e-6)
        if lat > 0:
            ax._xq_pending_until = time.perf_counter() + lat

            def _later():
                time.sleep(lat)
                ax.move_to(tgt)
            threading.Thread(target=_later, daemon=True).start()
        else:
            ax.move_to(tgt)
        w.galil_vars[flag] = 1.0
