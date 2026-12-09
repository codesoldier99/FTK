# -*- coding: utf-8 -*-
"""海康 MVS 三相机模拟：替换 window.control.camera（CameraFactory / CameraWorker 接口与工厂一致）。

工厂流程（window/control/camera.py + debug_liubo_all.Init_hardware）：
    CameraFactory() 枚举 USB 相机 → setFunc(callback) 连接 image_signal 并启动每台相机的 QThread
    CameraWorker.run：CreateHandle → OpenDevice → TriggerMode=1、TriggerSource=0(Line0)、ExposureTime=3000 → StartGrabbing
                     → 循环 GetImageBuffer，取到帧就 image_signal.emit(frame, 序列号)
    Init_hardware 紧接着给三台相机设曝光 40000/20000/7000 us
这里同样实现：句柄打开前设置参数返回 MV_E_HANDLE 且不生效（真 SDK 也是如此），所以工厂代码里的
“启动线程后立即设曝光”和“run() 里再设 3000 us”之间的先后，孪生会如实记录到 仿真日志/events.csv。

硬触发：ZMC 输出口 OP0 上升沿 → 每台相机（触发模式开、源 Line0、正在取流、不忙）在
曝光 + 读出时间后送出一帧，帧内容由 SimWorld.render 按触发时刻的位姿生成。相机忙时再来触发 → 丢弃（overrun）。
"""
from __future__ import annotations

import queue
import random
import time

import numpy as np
from PyQt5.QtCore import QObject, QThread, pyqtSignal

from xxp_platform.sim_factory.world import get_world

MV_OK = 0
MV_E_HANDLE = 0x80000000
MV_E_CALLORDER = 0x80000003
MV_E_PARAMETER = 0x80000004
MV_E_NODATA = 0x80000007


class SimMvCamera:
    """MvCamera 的模拟：参数直接写入 SimWorld 的相机状态。"""

    def __init__(self, serial: str):
        self.serial = serial
        self.world = get_world()
        self.st = self.world.cameras[serial]
        self._handle = False

    def _delay(self):
        d = float(self.world.cfg["camera"].get("open_delay_ms", 200.0)) / 2000.0 * max(self.world.time_scale, 1e-6)
        if d > 0:
            time.sleep(d)

    def _reject(self, what: str):
        self.st.rejected_sets += 1
        self.world.log_event(self.serial, "set_rejected", f"{what}：句柄未打开，返回 MV_E_HANDLE，设置不生效")
        return MV_E_HANDLE

    # ---------------------------------------------------------- 句柄
    def MV_CC_CreateHandle(self, dev_info=None):
        self._delay()
        self._handle = True
        return MV_OK

    def MV_CC_OpenDevice(self, access=1, key=0):
        if not self._handle:
            return MV_E_CALLORDER
        self._delay()
        self.st.opened = True
        self.world.log_event(self.serial, "OpenDevice", "")
        return MV_OK

    def MV_CC_CloseDevice(self):
        self.st.opened = False
        self.st.grabbing = False
        return MV_OK

    def MV_CC_DestroyHandle(self):
        self._handle = False
        return MV_OK

    # ---------------------------------------------------------- 参数
    def MV_CC_SetFloatValue(self, key, value):
        if not self.st.opened:
            return self._reject(f"SetFloatValue({key}={value})")
        v = float(value)
        if key == "ExposureTime":
            lo, hi = self.world.cfg["camera"].get("exposure_range_us", [15.0, 9999500.0])
            if not lo <= v <= hi:
                self.world.log_event(self.serial, "param_error", f"ExposureTime={v} 超出 [{lo},{hi}]")
                return MV_E_PARAMETER
            old = self.st.exposure_us
            self.st.exposure_us = v
            if old != v:
                self.world.log_event(self.serial, "ExposureTime", f"{old:.0f} → {v:.0f} us")
        elif key == "Gain":
            self.st.gain_db = v
        return MV_OK

    def MV_CC_GetFloatValue(self, key, st=None):
        val = {"ExposureTime": self.st.exposure_us, "Gain": self.st.gain_db}.get(key, 0.0)
        if st is not None and hasattr(st, "fCurValue"):
            st.fCurValue = val
        return MV_OK

    def MV_CC_SetEnumValue(self, key, value):
        if not self.st.opened:
            return self._reject(f"SetEnumValue({key}={value})")
        if key == "TriggerMode":
            self.st.trigger_mode = int(value)
        elif key == "TriggerSource":
            self.st.trigger_source = int(value)
        return MV_OK

    def MV_CC_GetEnumValue(self, key, st=None):
        val = {"TriggerMode": self.st.trigger_mode, "TriggerSource": self.st.trigger_source}.get(key, 0)
        if st is not None and hasattr(st, "nCurValue"):
            st.nCurValue = val
        return MV_OK

    def MV_CC_SetIntValue(self, key, value):
        return MV_OK if self.st.opened else self._reject(f"SetIntValue({key}={value})")

    def MV_CC_SetBoolValue(self, key, value):
        return MV_OK if self.st.opened else self._reject(f"SetBoolValue({key}={value})")

    # ---------------------------------------------------------- 取流
    def MV_CC_StartGrabbing(self, *a):
        if not self.st.opened:
            return MV_E_CALLORDER
        self.st.grabbing = True
        if self.st.grab_started_at is None:
            self.st.grab_started_at = time.perf_counter()
        return MV_OK

    def MV_CC_StopGrabbing(self):
        self.st.grabbing = False
        return MV_OK

    def __getattr__(self, name):
        if name.startswith("MV_CC_"):
            return lambda *a, **k: MV_OK
        raise AttributeError(name)


class CameraWorker(QThread):
    image_signal = pyqtSignal(np.ndarray, str)
    set_trigger_mode_signal = pyqtSignal(int)

    def __init__(self, cam_info, camera_id, parent=None):
        super().__init__(parent)
        self.cam = SimMvCamera(camera_id)
        self.st_device_info = cam_info
        self.camera_id = camera_id
        self.running = True
        self.world = get_world()
        self.set_trigger_mode_signal.connect(self.set_trigger_mode)

    def set_trigger_mode(self, mode):
        """与工厂相同：0 = 连续取流，1 = 硬触发（Line0）。"""
        self.cam.MV_CC_StopGrabbing()
        if not mode:
            self.cam.MV_CC_SetEnumValue("TriggerMode", mode)
        else:
            self.cam.MV_CC_SetEnumValue("TriggerMode", 1)
            self.cam.MV_CC_SetEnumValue("TriggerSource", 0)
        self.cam.MV_CC_StartGrabbing()

    def run(self):
        # —— 与工厂 CameraWorker.run 相同的初始化顺序 ——
        if self.cam.MV_CC_CreateHandle(self.st_device_info) != 0:
            print("创建句柄失败")
            return
        if self.cam.MV_CC_OpenDevice(1, 0) != 0:
            print("打开设备失败")
            return
        if self.camera_id != "00E75147863":
            self.cam.MV_CC_SetEnumValue("TriggerMode", 1)
            self.cam.MV_CC_SetEnumValue("TriggerSource", 0)
            self.cam.MV_CC_SetFloatValue("ExposureTime", 3000)
        else:
            self.cam.MV_CC_SetEnumValue("TriggerMode", 0)
            self.cam.MV_CC_SetFloatValue("ExposureTime", 1000)
        if self.cam.MV_CC_StartGrabbing() != 0:
            print("开始取流失败")
            return

        st = self.cam.st
        ccfg = self.world.cfg["camera"]
        last_free = 0.0
        while self.running:
            if self.camera_id in (ccfg.get("offline") or []):
                time.sleep(0.1)          # 相机掉线：不出帧
                continue
            if st.trigger_mode == 0 and st.grabbing:
                period = 1.0 / max(float(ccfg.get("free_run_fps", 5.0)), 0.1)
                now = time.perf_counter()
                if now - last_free >= period:
                    last_free = now
                    self._emit(None)
                else:
                    time.sleep(min(period - (now - last_free), 0.05))
                continue
            try:
                due, ev = st.jobs.get(timeout=0.1)
            except queue.Empty:
                continue
            wait = due - time.perf_counter()
            if wait > 0:
                time.sleep(wait)
            self._emit(ev)

    def _emit(self, ev):
        st = self.cam.st
        p = float(self.world.cfg["camera"].get("drop_prob", 0.0) or 0.0)
        if p > 0 and random.random() < p:
            st.dropped += 1
            self.world.log_event(self.camera_id, "frame_dropped", "故障注入：丢帧")
            return
        fault = self.world.take_fault(self.camera_id, ev) if ev is not None else None
        if fault is not None:
            if fault.get("kind") == "drop":
                st.dropped += 1
                return
            if fault.get("kind") == "delay":      # 帧晚到：这台相机的取流线程一起被拖住（与 USB 卡顿一致）
                time.sleep(float(fault.get("ms", 0)) / 1000.0 * max(self.world.time_scale, 1e-6))
        try:
            frame = self.world.render(self.camera_id, ev)
        except Exception as e:  # 渲染出错不能让取流线程退出
            self.world.log_event(self.camera_id, "render_error", repr(e))
            return
        self.image_signal.emit(np.ascontiguousarray(frame), self.camera_id)

    def stop(self):
        self.running = False


class CameraFactory:
    """与工厂一致：枚举相机、按序列号建 worker；setFunc 连接回调并启动线程，返回 [{'cam','number'}]。"""

    def __init__(self):
        self.cams = []
        self.workers = []
        world = get_world()
        serials = [s for s in world.cfg["camera"]["serials"] if s not in (world.cfg["camera"].get("offline") or [])]
        if not serials:
            print("没有找到设备")
            return
        print("Find %d camera devices!" % len(serials))
        for sn in serials:
            print("user serial number: %s" % sn)
            worker = CameraWorker(None, sn)
            self.cams.append({"cam": worker.cam, "number": sn})
            self.workers.append(worker)

    def setFunc(self, func):
        for worker in self.workers:
            worker.image_signal.connect(func)
            worker.start()
        return self.cams

    def setMode(self, mode):
        for worker in self.workers:
            worker.set_trigger_mode_signal.emit(mode)

    def stop_all(self):
        for w in self.workers:
            w.stop()
        for w in self.workers:
            w.wait(2000)


class BSLCameraWorker(QObject):
    """工厂模块里还有 Basler 相机类（检测流程未使用）；保留名字以免导入失败。"""

    frame_ready = pyqtSignal(np.ndarray, int)

    def __init__(self, serial_number, camera_id):
        super().__init__()
        self.serial_number = serial_number
        self.camera_id = camera_id
