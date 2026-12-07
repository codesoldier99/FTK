# -*- coding: utf-8 -*-
"""正运动 ZMC 控制卡模拟：替换 zmcdll.zauxdllPython（类名 ZAUXDLL，返回值格式与原封装一致）。

工厂用法（window/debug_liubo_all.py）：
    ZAux_OpenEth('192.168.0.11') → 0
    轴 0 = Z：SetAtype/SetUnits(0,40)/SetSpeed/SetCreep/SetDatumIn；Single_MoveAbs(0, mm*1000)（单位 um）
    GetMpos(0) → (ret, c_float)，上位机 value*40/40000 换成 mm；GetIfIdle(0) → (ret, c_int)，-1 停止 / 0 运动中
    SetOp(0,1)…SetOp(0,0)：输出口 OP0 的上升沿硬触发三台相机
ZMC 的运动默认进缓冲：轴还在动时再发运动指令，会排在当前运动之后执行（这里同样处理）。
没有实现的 ZAux_* 函数返回 0 并记录日志（真卡有几百个函数，工厂只用到其中十几个）。
"""
from __future__ import annotations

import ctypes

from xxp_platform.sim_factory.world import get_world

ERR_OK = 0
ERR_NOT_CONNECTED = 20008     # 未连接时操作返回错误码（与真卡一样非 0）


class ZAUXDLL:
    def __init__(self):
        self.handle = ctypes.c_void_p()
        self.world = get_world()
        self._connected = False
        self._warned = set()

    # -------------------------------------------------------------- 连接
    def ZAux_OpenEth(self, ipaddr):
        exp = str(self.world.cfg["zaxis"].get("address", "192.168.0.11"))
        if exp and str(ipaddr) != exp:
            self.world.log_event("zmc", "OpenEth_fail", f"{ipaddr}（仿真控制卡在 {exp}）")
            return ERR_NOT_CONNECTED
        self._connected = True
        self.world.zmc_connected = True
        self.handle = ctypes.c_void_p(1)
        self.world.log_event("zmc", "OpenEth", str(ipaddr))
        return ERR_OK

    def ZAux_Close(self):
        self._connected = False
        self.world.zmc_connected = False
        return ERR_OK

    def _ok(self) -> bool:
        self.world.comm_delay("zaxis")
        return self._connected

    def _axis(self, iaxis):
        return self.world.z if int(iaxis) == 0 else None

    # -------------------------------------------------------------- 参数
    def ZAux_Direct_SetAtype(self, iaxis, iValue):
        return ERR_OK if self._ok() else ERR_NOT_CONNECTED

    def ZAux_Direct_SetUnits(self, iaxis, fValue):
        if not self._ok():
            return ERR_NOT_CONNECTED
        self.world.cfg["zaxis"]["pulses_per_unit"] = float(fValue)
        return ERR_OK

    def ZAux_Direct_SetSpeed(self, iaxis, fValue):
        if not self._ok():
            return ERR_NOT_CONNECTED
        ax = self._axis(iaxis)
        if ax is not None:
            ax.speed = max(float(fValue), 1e-3)
            self.world.log_event("zmc", "SetSpeed", f"轴{iaxis} {fValue} units/s")
        return ERR_OK

    def ZAux_Direct_SetAccel(self, iaxis, fValue):
        ax = self._axis(iaxis)
        if ax is not None:
            ax.accel = max(float(fValue), 1e-3)
        return ERR_OK if self._ok() else ERR_NOT_CONNECTED

    ZAux_Direct_SetDecel = ZAux_Direct_SetAccel

    def ZAux_Direct_SetCreep(self, iaxis, fValue):
        return ERR_OK if self._ok() else ERR_NOT_CONNECTED

    def ZAux_Direct_SetDatumIn(self, iaxis, iValue):
        return ERR_OK if self._ok() else ERR_NOT_CONNECTED

    def ZAux_Direct_GetSpeed(self, iaxis):
        ax = self._axis(iaxis)
        return ERR_OK, ctypes.c_float(ax.speed if ax else 0.0)

    def ZAux_Direct_GetUnits(self, iaxis):
        return ERR_OK, ctypes.c_float(float(self.world.cfg["zaxis"].get("pulses_per_unit", 40)))

    # -------------------------------------------------------------- 运动
    def ZAux_Direct_Single_MoveAbs(self, iaxis, fdistance):
        if not self._ok():
            return ERR_NOT_CONNECTED
        ax = self._axis(iaxis)
        if ax is not None:
            ax.move_to(float(fdistance), buffered=True)
        return ERR_OK

    def ZAux_Direct_Single_Move(self, iaxis, fdistance):
        if not self._ok():
            return ERR_NOT_CONNECTED
        ax = self._axis(iaxis)
        if ax is not None:
            with ax._lock:
                base = ax._segs[-1].p1 if ax._segs else ax.pos()
            ax.move_to(base + float(fdistance), buffered=True)
        return ERR_OK

    def ZAux_Direct_Single_Vmove(self, iaxis, idir):
        if not self._ok():
            return ERR_NOT_CONNECTED
        ax = self._axis(iaxis)
        if ax is not None:
            ax.move_to(ax.hi if int(idir) > 0 else ax.lo)
        return ERR_OK

    def ZAux_Direct_Single_Cancel(self, iaxis, imode):
        ax = self._axis(iaxis)
        if ax is not None:
            ax.stop()
        return ERR_OK if self._ok() else ERR_NOT_CONNECTED

    def ZAux_Direct_Rapidstop(self, imode):
        self.world.z.stop()
        return ERR_OK if self._ok() else ERR_NOT_CONNECTED

    def ZAux_Direct_Single_Datum(self, iaxis, imode):
        if not self._ok():
            return ERR_NOT_CONNECTED
        ax = self._axis(iaxis)
        if ax is not None:
            ax.move_to(0.0)
            self.world.log_event("zmc", "Datum", f"轴{iaxis} 回零 mode={imode}")
        return ERR_OK

    # -------------------------------------------------------------- 状态
    def ZAux_Direct_GetMpos(self, iaxis):
        ax = self._axis(iaxis)
        if not self._ok():
            return ERR_NOT_CONNECTED, ctypes.c_float(0.0)
        return ERR_OK, ctypes.c_float(ax.pos() if ax else 0.0)

    ZAux_Direct_GetDpos = ZAux_Direct_GetMpos

    def ZAux_Direct_GetEndMove(self, iaxis):
        ax = self._axis(iaxis)
        with ax._lock:
            end = ax._segs[-1].p1 if ax._segs else ax.pos()
        return ERR_OK, ctypes.c_float(end)

    def ZAux_Direct_GetIfIdle(self, iaxis):
        ax = self._axis(iaxis)
        if not self._ok():
            return ERR_NOT_CONNECTED, ctypes.c_int(0)
        return ERR_OK, ctypes.c_int(0 if (ax and ax.moving()) else -1)

    # -------------------------------------------------------------- IO
    def ZAux_Direct_SetOp(self, ionum, iValue):
        if not self._ok():
            return ERR_NOT_CONNECTED
        self.world.set_output(int(ionum), int(iValue))
        return ERR_OK

    def ZAux_Direct_GetOp(self, ionum):
        return ERR_OK, ctypes.c_uint32(self.world.outputs[int(ionum)])

    # -------------------------------------------------------------- 其余
    def __getattr__(self, name):
        if name.startswith("ZAux_"):
            def _stub(*a, **k):
                if name not in self._warned:
                    self._warned.add(name)
                    self.world.log_event("zmc", "unimplemented", f"{name}{a} → 返回 0")
                return ERR_OK
            return _stub
        raise AttributeError(name)
