# -*- coding: utf-8 -*-
"""孪生的物理世界：载物台 XY、Z 轴、托盘、焦面、光源、三相机成像。

所有驱动模拟（gclib / ZAUXDLL / MVS 相机 / 光源）共享同一个 SimWorld（每个进程一个，get_world()）。

时间：time_scale=1 为真实时间；<1 时所有物理时长（运动、曝光、读出）按比例缩短，工厂代码里自己的 sleep 不受影响。

成像模型（默认参数下，正好停在孔位、Z 在焦面表高度、曝光等于参考曝光时，输出帧与录制图逐像素一致）：
    场景图 pos{孔号}_surface{1|2}_{焦后|焦面|焦前}.jpg
    → XY 偏离孔中心：按 px_per_mm 平移（移出视野的部分填暗场背景）
    → 曝光期间载物台/Z 在动：运动模糊
    → Z 偏离该面真实焦面超过半个景深：高斯离焦模糊
    → 曝光增益 = 当前曝光 / 参考曝光；光源全关 → 暗场
    → 焦前相机：文件里是翻转后的图，相机原始帧要翻回去
"""
from __future__ import annotations

import collections
import csv
import math
import os
import queue
import random
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

ROOT = Path(__file__).resolve().parents[2]  # xxp_ui

CAM_BACK = "DA3827093"   # 焦后
CAM_FRONT = "DA3562117"  # 焦前
CAM_FOCU = "DA3562103"   # 焦面
CAM_KIND = {CAM_BACK: "焦后", CAM_FRONT: "焦前", CAM_FOCU: "焦面"}

DEFAULT_CONFIG: Dict[str, Any] = {
    "time_scale": 1.0,
    "scene": {"dir": "", "front_flipped": True, "image_size": 2048},
    "tray": {
        "origin_mm": [-12.3, -27.3],
        "offset_mm": [0.0, 0.0],
        "hole_jitter_mm": 0.0,
        "jitter_seed": 1,
        "capture_radius_mm": 2.25,
    },
    "optics": {
        "px_per_mm": 500.0,
        "image_sign": [-1.0, -1.0],
        "dof_mm": 0.01,
        "blur_px_per_mm": 200.0,
        "ref_exposure_us": "settled",
        "ref_settle_s": 2.0,
        "noise_std": 0.0,
        "background_level": 6,
        "dark_gain": 0.03,
    },
    "focus_table": {
        "csv": "auto",
        "upper_mm": 6.018,
        "lower_mm": 6.444,
        "tilt_mm_per_mm": [0.0, 0.0],
        "true_offset_mm": 0.0,
    },
    "stage": {
        "counts_per_mm": 6400,
        "speed_mm_s": 20.0,
        "accel_mm_s2": 200.0,
        "home_speed_mm_s": 10.0,
        "limits_mm": {"x": [-55.0, 55.0], "y": [-60.0, 60.0]},
        "initial_mm": "last_hole",
        "xq_latency_ms": 0.0,
        "cmd_latency_ms": 1.0,
        "address": "10.0.0.100",
    },
    "zaxis": {
        "units_per_mm": 1000.0,
        "pulses_per_unit": 40,
        "accel_units_s2": 20000.0,
        "limits_mm": [0.0, 30.0],
        "initial_mm": 6.0,
        "address": "192.168.0.11",
        "trigger_output": 0,
        "cmd_latency_ms": 0.3,
    },
    "camera": {
        "serials": [CAM_BACK, CAM_FRONT, CAM_FOCU],
        "open_delay_ms": 200.0,
        "readout_ms": 30.0,
        "free_run_fps": 5.0,
        "offline": [],
        "drop_prob": 0.0,
        "faults": [],          # 定点故障注入：[{serial, hole, surface, kind: delay|drop, ms, count}]
        "exposure_range_us": [15.0, 9999500.0],
    },
    "light": {"initial_on": True, "port": "COM3"},
    "log_dir": "auto",
}


def _deep_update(base: dict, upd: dict) -> dict:
    for k, v in (upd or {}).items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_update(base[k], v)
        else:
            base[k] = v
    return base


def load_twin_config(path: Optional[str | os.PathLike] = None) -> dict:
    import copy

    cfg = copy.deepcopy(DEFAULT_CONFIG)
    p = Path(path) if path else ROOT / "configs" / "twin.yaml"
    if p.exists() and yaml is not None:
        _deep_update(cfg, yaml.safe_load(p.read_text(encoding="utf-8")) or {})
    if os.environ.get("XXP_TWIN_TIME_SCALE"):
        cfg["time_scale"] = float(os.environ["XXP_TWIN_TIME_SCALE"])
    if os.environ.get("XXP_TWIN_SCENE"):
        cfg["scene"]["dir"] = os.environ["XXP_TWIN_SCENE"]
    if os.environ.get("XXP_TWIN_LOG_DIR"):
        cfg["log_dir"] = os.environ["XXP_TWIN_LOG_DIR"]
    return cfg


def hole_grid(x_start: float, y_start: float) -> List[Tuple[float, float]]:
    """工厂 window/control/getposxy.py 的孔位顺序（扫描顺序 = 孔号 1..144）。"""
    from window.control.getposxy import getposxy

    return list(getposxy(x_start, y_start))


# ----------------------------------------------------------------------------- 轴

@dataclass
class _Seg:
    t0: float      # 墙钟开始时间
    p0: float
    p1: float
    v: float       # 墙钟速度（单位/秒）
    a: float       # 墙钟加速度
    dur: float = 0.0
    t_acc: float = 0.0
    v_pk: float = 0.0

    def plan(self):
        d = abs(self.p1 - self.p0)
        if d <= 0 or self.v <= 0 or self.a <= 0:
            self.dur, self.t_acc, self.v_pk = 0.0, 0.0, 0.0
            return self
        t_acc = self.v / self.a
        d_acc = 0.5 * self.a * t_acc * t_acc
        if 2 * d_acc >= d:
            t_acc = math.sqrt(d / self.a)
            self.v_pk = self.a * t_acc
            self.t_acc = t_acc
            self.dur = 2 * t_acc
        else:
            self.v_pk = self.v
            self.t_acc = t_acc
            self.dur = 2 * t_acc + (d - 2 * d_acc) / self.v
        return self

    def at(self, t: float) -> float:
        tau = t - self.t0
        if tau <= 0:
            return self.p0
        if tau >= self.dur:
            return self.p1
        d = abs(self.p1 - self.p0)
        s = 1.0 if self.p1 >= self.p0 else -1.0
        ta, a, vp = self.t_acc, self.a, self.v_pk
        if tau < ta:
            x = 0.5 * a * tau * tau
        elif tau < self.dur - ta:
            x = 0.5 * a * ta * ta + vp * (tau - ta)
        else:
            r = self.dur - tau
            x = d - 0.5 * a * r * r
        return self.p0 + s * min(max(x, 0.0), d)


class Axis:
    """单轴：梯形速度曲线。buffered=True 时新运动排在当前运动之后（ZMC 运动缓冲），否则立即改目标（Galil PA）。"""

    def __init__(self, name: str, pos: float, speed: float, accel: float, lo: float, hi: float, world: "SimWorld"):
        self.name = name
        self._pos = float(pos)
        self.speed = float(speed)
        self.accel = float(accel)
        self.lo, self.hi = float(lo), float(hi)
        self.world = world
        self._segs: List[_Seg] = []
        self._lock = threading.RLock()
        self.limit_hits = 0

    def _ts(self) -> float:
        return max(float(self.world.time_scale), 1e-6)

    def _settle(self, t: float):
        while self._segs and t >= self._segs[0].t0 + self._segs[0].dur:
            self._pos = self._segs.pop(0).p1

    def pos(self, t: Optional[float] = None) -> float:
        t = time.perf_counter() if t is None else t
        with self._lock:
            self._settle(min(t, time.perf_counter()))
            p = self._pos
            for s in self._segs:
                if t < s.t0:
                    return p
                p = s.at(t)
                if t < s.t0 + s.dur:
                    return p
            return p

    def moving(self, t: Optional[float] = None) -> bool:
        t = time.perf_counter() if t is None else t
        with self._lock:
            self._settle(t)
            return any(s.t0 <= t < s.t0 + s.dur for s in self._segs) or (
                bool(self._segs) and self._segs[0].t0 > t)

    def end_time(self) -> float:
        with self._lock:
            return self._segs[-1].t0 + self._segs[-1].dur if self._segs else time.perf_counter()

    def move_to(self, target: float, buffered: bool = False, speed: Optional[float] = None) -> float:
        """返回实际目标（软限位截断后）。"""
        tgt = float(target)
        if tgt < self.lo or tgt > self.hi:
            self.limit_hits += 1
            self.world.log_event(self.name, "soft_limit", f"目标 {tgt:.4f} 超出软限位 [{self.lo}, {self.hi}]，截断")
            tgt = min(max(tgt, self.lo), self.hi)
        ts = self._ts()
        v = (speed or self.speed) / ts
        a = self.accel / (ts * ts)
        now = time.perf_counter()
        with self._lock:
            self._settle(now)
            if buffered and self._segs:
                start = self._segs[-1].t0 + self._segs[-1].dur
                p0 = self._segs[-1].p1
            else:
                p0 = self.pos(now)
                self._segs = []
                self._pos = p0
                start = now
            seg = _Seg(start, p0, tgt, v, a).plan()
            self._segs.append(seg)
        self.world.log_motion(self.name, p0, tgt, seg.dur / ts, buffered)
        return tgt

    def stop(self):
        now = time.perf_counter()
        with self._lock:
            p = self.pos(now)
            self._segs = []
            self._pos = p
        self.world.log_event(self.name, "stop", f"停在 {p:.4f}")

    def set_position(self, p: float):
        with self._lock:
            self._segs = []
            self._pos = float(p)


# ----------------------------------------------------------------------------- 相机状态

@dataclass
class CameraState:
    serial: str
    exposure_us: float = 3000.0
    gain_db: float = 0.0
    trigger_mode: int = 1
    trigger_source: int = 0
    opened: bool = False
    grabbing: bool = False
    jobs: "queue.Queue" = field(default_factory=queue.Queue)
    busy_until: float = 0.0
    frames: int = 0
    overruns: int = 0
    dropped: int = 0
    ref_exposure_us: Optional[float] = None
    grab_started_at: Optional[float] = None
    last_mean: float = 0.0
    rejected_sets: int = 0


@dataclass
class TriggerEvent:
    tid: int
    t: float
    source: str
    x0: float
    y0: float
    z0_units: float
    lights_on: bool
    window: Dict[str, Tuple[float, float, float, float, float, float]] = field(default_factory=dict)


# ----------------------------------------------------------------------------- 世界

class SimWorld:
    def __init__(self, cfg: Optional[dict] = None):
        self.cfg = cfg or load_twin_config()
        self.time_scale = float(self.cfg.get("time_scale", 1.0))
        self._lock = threading.RLock()
        st, zc = self.cfg["stage"], self.cfg["zaxis"]
        self.galil_vars: Dict[str, float] = {"pPOSX": 0.0, "pPOSY": 0.0}
        x0, y0 = self._initial_xy()
        self.x = Axis("X", x0, st["speed_mm_s"], st["accel_mm_s2"], *st["limits_mm"]["x"], world=self)
        self.y = Axis("Y", y0, st["speed_mm_s"], st["accel_mm_s2"], *st["limits_mm"]["y"], world=self)
        upm = float(zc["units_per_mm"])
        self.z = Axis("Z", zc["initial_mm"] * upm, 1000.0, zc["accel_units_s2"],
                      zc["limits_mm"][0] * upm, zc["limits_mm"][1] * upm, world=self)
        on = bool(self.cfg["light"].get("initial_on", True))
        self.lights: Dict[str, bool] = {"light15": on, "light60": on}
        self.outputs: Dict[int, int] = collections.defaultdict(int)
        self.cameras: Dict[str, CameraState] = {s: CameraState(s) for s in self.cfg["camera"]["serials"]}
        self.galil_connected = False
        self.zmc_connected = False
        self.trigger_count = 0
        self.last_trigger: Optional[dict] = None
        self.captured_holes: Dict[int, set] = collections.defaultdict(set)
        self._scene_cache: "collections.OrderedDict" = collections.OrderedDict()
        self._bg_cache: Dict[Tuple[int, int], np.ndarray] = {}
        self._rng = random.Random(1234)
        self._listeners: List[Callable[[str, dict], None]] = []
        self._log_dir = self._resolve_log_dir()
        self._log_files: Dict[str, Any] = {}
        self._last_logged_pose = None
        self._last_logged_t = 0.0
        self.focus_csv = self._write_focus_table()
        self.log_event("world", "init", f"time_scale={self.time_scale} scene={self.cfg['scene']['dir']} "
                                        f"initial XY=({x0:.3f},{y0:.3f}) Z={zc['initial_mm']}mm")

    # ------------------------------------------------------------------ 配置派生量
    def _initial_xy(self) -> Tuple[float, float]:
        ini = self.cfg["stage"].get("initial_mm", "last_hole")
        if isinstance(ini, (list, tuple)):
            return float(ini[0]), float(ini[1])
        holes = self.hole_centers()
        return holes[-1] if ini == "last_hole" else holes[0]

    def hole_centers(self) -> List[Tuple[float, float]]:
        t = self.cfg["tray"]
        ox, oy = t["origin_mm"]
        dx, dy = t.get("offset_mm", [0.0, 0.0])
        holes = hole_grid(ox, oy)
        jit = float(t.get("hole_jitter_mm", 0.0) or 0.0)
        rng = np.random.default_rng(int(t.get("jitter_seed", 1)))
        out = []
        for hx, hy in holes:
            jx, jy = (rng.normal(0, jit, 2) if jit > 0 else (0.0, 0.0))
            out.append((hx + dx + jx, hy + dy + jy))
        return out

    def focus_heights(self) -> np.ndarray:
        """焦面表（工厂 CSV 的内容）：shape (144, 2)，列 = [上表面, 下表面]，单位 mm。"""
        f = self.cfg["focus_table"]
        holes = hole_grid(*self.cfg["tray"]["origin_mm"])
        tx, ty = f.get("tilt_mm_per_mm", [0.0, 0.0])
        cx = np.mean([h[0] for h in holes])
        cy = np.mean([h[1] for h in holes])
        out = np.zeros((len(holes), 2))
        for i, (hx, hy) in enumerate(holes):
            dz = tx * (hx - cx) + ty * (hy - cy)
            out[i] = (f["upper_mm"] + dz, f["lower_mm"] + dz)
        return out

    def true_focus(self, hole: int) -> Tuple[float, float]:
        up, lo = self.focus_heights()[hole]
        off = float(self.cfg["focus_table"].get("true_offset_mm", 0.0) or 0.0)
        return up + off, lo + off

    def _resolve_log_dir(self) -> Path:
        d = self.cfg.get("log_dir", "auto")
        if not d or d == "auto":
            d = ROOT / "sil_data" / "twin" / "仿真日志" / time.strftime("%Y%m%d_%H%M%S")
        p = Path(d)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def log_dir(self) -> Path:
        return self._log_dir

    def _write_focus_table(self) -> str:
        f = self.cfg["focus_table"]
        path = f.get("csv", "auto")
        if not path or path == "auto":
            path = str(ROOT / "sil_data" / "twin" / "工装盘焦面2.csv")
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        if f.get("csv", "auto") == "auto" or not p.exists():
            with open(p, "w", newline="", encoding="utf-8") as fp:
                w = csv.writer(fp)
                for i, (u, l) in enumerate(self.focus_heights(), 1):
                    w.writerow([i, f"{u:.4f}", f"{l:.4f}"])
        return str(p)

    # ------------------------------------------------------------------ 日志
    def _writer(self, name: str, header: List[str]):
        if name not in self._log_files:
            fp = open(self._log_dir / f"{name}.csv", "w", newline="", encoding="utf-8-sig")
            w = csv.writer(fp)
            w.writerow(header)
            self._log_files[name] = (fp, w)
        return self._log_files[name]

    def _row(self, name: str, header: List[str], row: list):
        with self._lock:
            fp, w = self._writer(name, header)
            w.writerow(row)
            fp.flush()

    def log_event(self, device: str, event: str, detail: str = ""):
        self._row("events", ["time", "device", "event", "detail"],
                  [time.strftime("%H:%M:%S") + f".{int(time.time() * 1000) % 1000:03d}", device, event, detail])
        for cb in list(self._listeners):
            try:
                cb("event", {"device": device, "event": event, "detail": detail})
            except Exception:
                pass

    def log_motion(self, axis: str, p0: float, p1: float, dur_phys: float, buffered: bool):
        self._row("motion", ["time", "axis", "from", "to", "duration_s(物理)", "buffered"],
                  [f"{time.time():.3f}", axis, f"{p0:.4f}", f"{p1:.4f}", f"{dur_phys:.4f}", int(buffered)])

    def add_listener(self, cb: Callable[[str, dict], None]):
        self._listeners.append(cb)

    def close(self):
        with self._lock:
            for fp, _ in self._log_files.values():
                try:
                    fp.close()
                except Exception:
                    pass
            self._log_files = {}

    # ------------------------------------------------------------------ 位置
    def z_mm(self, t: Optional[float] = None) -> float:
        return self.z.pos(t) / float(self.cfg["zaxis"]["units_per_mm"])

    def nearest_hole(self, x: float, y: float) -> Tuple[int, float, float, float]:
        holes = self.hole_centers()
        arr = np.asarray(holes)
        d = np.hypot(arr[:, 0] - x, arr[:, 1] - y)
        i = int(np.argmin(d))
        return i, x - holes[i][0], y - holes[i][1], float(d[i])

    def comm_delay(self, section: str):
        """一次控制器通信的往返时间（真驱动是 DLL 里的网络调用，期间释放 GIL；纯 Python 忙等会饿死 GUI 线程）。"""
        ms = float(self.cfg[section].get("cmd_latency_ms", 0.0) or 0.0)
        if ms > 0:
            time.sleep(ms / 1000.0)

    def lights_on(self) -> bool:
        if self.cfg["light"].get("fault"):
            return False          # 故障注入：光源控制器/灯坏了，命令照收但不亮
        return any(self.lights.values())

    # ------------------------------------------------------------------ 触发
    def set_output(self, io: int, value: int):
        prev = self.outputs[int(io)]
        self.outputs[int(io)] = int(bool(value))
        if int(io) == int(self.cfg["zaxis"].get("trigger_output", 0)) and not prev and value:
            self.trigger("OP%d" % io)

    def trigger(self, source: str = "OP0") -> TriggerEvent:
        now = time.perf_counter()
        with self._lock:
            self.trigger_count += 1
            tid = self.trigger_count
        ev = TriggerEvent(tid, now, source, self.x.pos(now), self.y.pos(now), self.z.pos(now), self.lights_on())
        ts = max(self.time_scale, 1e-6)
        ccfg = self.cfg["camera"]
        for sn, cam in self.cameras.items():
            if sn in (ccfg.get("offline") or []):
                continue
            if not (cam.grabbing and cam.trigger_mode == 1 and cam.trigger_source == 0):
                continue
            if now < cam.busy_until:
                cam.overruns += 1
                self.log_event(sn, "trigger_overrun", f"触发 #{tid} 时相机仍在曝光/读出，丢弃（工厂相机同样会丢帧）")
                continue
            exp_s = cam.exposure_us * 1e-6 * ts
            t1 = now + exp_s
            ev.window[sn] = (self.x.pos(now), self.y.pos(now), self.z.pos(now), self.x.pos(t1), self.y.pos(t1), self.z.pos(t1))
            cam.busy_until = t1 + float(ccfg["readout_ms"]) * 1e-3 * ts
            cam.jobs.put((cam.busy_until, ev))
        self._log_trigger(ev)
        return ev

    def take_fault(self, serial: str, ev) -> Optional[dict]:
        """定点故障注入（camera.faults）：这一帧（某相机、某孔、某面）要不要晚到 / 丢掉。
        每条规则 {serial, hole(1..144), surface(1 上 / 2 下), kind: delay|drop, ms, count(默认 1)}；
        serial / surface 省略表示任意。用完 count 次后失效。返回命中的规则或 None。"""
        faults = self.cfg["camera"].get("faults") or []
        if not faults or ev is None:
            return None
        hole, _, _, dist = self.nearest_hole(ev.x0, ev.y0)
        z = ev.z0_units / float(self.cfg["zaxis"]["units_per_mm"])
        up, lo = self.true_focus(hole)
        surf = 1 if abs(z - up) <= abs(z - lo) else 2
        with self._lock:
            for f in faults:
                if f.get("serial", serial) != serial or int(f.get("hole", -1)) != hole + 1:
                    continue
                if int(f.get("surface", surf)) != surf:
                    continue
                if int(f.get("_used", 0)) >= int(f.get("count", 1)):
                    continue
                f["_used"] = int(f.get("_used", 0)) + 1
                hit = dict(f)
                break
            else:
                return None
        self.log_event(serial, "fault_" + str(hit.get("kind")),
                       f"故障注入：触发 #{ev.tid} 第 {hole + 1} 孔第 {surf} 面 {hit.get('kind')} {hit.get('ms', '')}")
        return hit

    def _log_trigger(self, ev: TriggerEvent):
        hole, dx, dy, dist = self.nearest_hole(ev.x0, ev.y0)
        z = ev.z0_units / float(self.cfg["zaxis"]["units_per_mm"])
        up, lo = self.true_focus(hole)
        surf = 1 if abs(z - up) <= abs(z - lo) else 2
        dz = z - (up if surf == 1 else lo)
        in_view = dist <= float(self.cfg["tray"]["capture_radius_mm"])
        info = {
            "tid": ev.tid, "x_mm": ev.x0, "y_mm": ev.y0, "z_mm": z, "hole": hole + 1 if in_view else None,
            "surface": surf if in_view else None, "dx_mm": dx, "dy_mm": dy, "dz_mm": dz,
            "lights": ev.lights_on,
            "exposure_us": {sn: c.exposure_us for sn, c in self.cameras.items()},
            "cameras": sorted(ev.window.keys()),
        }
        self.last_trigger = info
        if in_view and ev.window:
            self.captured_holes[hole + 1].add(surf)
        pose = (round(ev.x0, 5), round(ev.y0, 5), round(z, 5))
        if pose == self._last_logged_pose and time.perf_counter() - self._last_logged_t < 5.0:
            return
        self._last_logged_pose, self._last_logged_t = pose, time.perf_counter()
        blur = {}
        for sn, w in ev.window.items():
            px = float(self.cfg["optics"]["px_per_mm"])
            blur[sn] = round(math.hypot(w[3] - w[0], w[4] - w[1]) * px, 2)
        self._row("triggers",
                  ["tid", "time", "x_mm", "y_mm", "z_mm", "hole", "surface", "dx_mm", "dy_mm", "dz_mm",
                   "lights", "cams", "exp_焦后", "exp_焦前", "exp_焦面", "motion_blur_px"],
                  [ev.tid, f"{time.time():.3f}", f"{ev.x0:.4f}", f"{ev.y0:.4f}", f"{z:.4f}", info["hole"] or "",
                   info["surface"] or "", f"{dx:.4f}", f"{dy:.4f}", f"{dz:.4f}", int(ev.lights_on),
                   len(ev.window), *(self.cameras[s].exposure_us if s in self.cameras else "" for s in (CAM_BACK, CAM_FRONT, CAM_FOCU)),
                   max(blur.values()) if blur else 0])
        for cb in list(self._listeners):
            try:
                cb("trigger", info)
            except Exception:
                pass

    # ------------------------------------------------------------------ 成像
    def _scene(self, pos: int, surf: int, serial: str) -> Optional[np.ndarray]:
        key = (pos, surf, serial)
        with self._lock:
            if key in self._scene_cache:
                self._scene_cache.move_to_end(key)
                return self._scene_cache[key]
        d = Path(self.cfg["scene"]["dir"] or "")
        p = d / f"pos{pos}_surface{surf}_{CAM_KIND.get(serial, '焦面')}.jpg"
        img = None
        for cand in (p, p.with_suffix(".png"), p.with_suffix(".bmp")):
            if cand.exists():
                img = cv2.imdecode(np.fromfile(str(cand), np.uint8), cv2.IMREAD_GRAYSCALE)
                break
        with self._lock:
            self._scene_cache[key] = img
            while len(self._scene_cache) > 30:
                self._scene_cache.popitem(last=False)
        if img is None:
            self.log_event(serial, "scene_missing", str(p))
        return img

    def _background(self, h: int, w: int) -> np.ndarray:
        key = (h, w)
        if key not in self._bg_cache:
            self._bg_cache[key] = np.full((h, w), int(self.cfg["optics"]["background_level"]), np.uint8)
        return self._bg_cache[key]

    def reference_exposure(self, cam: CameraState) -> float:
        ref = self.cfg["optics"].get("ref_exposure_us", "settled")
        if isinstance(ref, dict) and cam.serial in ref:
            return float(ref[cam.serial])
        if isinstance(ref, (int, float)):
            return float(ref)
        # settled：相机开始取流 ref_settle_s 秒后的曝光 = 录制场景图时的曝光
        if cam.ref_exposure_us is None:
            if cam.grab_started_at is not None and time.perf_counter() - cam.grab_started_at >= \
                    float(self.cfg["optics"].get("ref_settle_s", 2.0)) * max(self.time_scale, 1e-6):
                cam.ref_exposure_us = cam.exposure_us
                self.log_event(cam.serial, "ref_exposure",
                               f"参考曝光取启动稳定后的值 {cam.exposure_us:.0f} us（此曝光下输出 = 录制图）")
            else:
                return cam.exposure_us
        return cam.ref_exposure_us

    def render(self, serial: str, ev: Optional[TriggerEvent]) -> np.ndarray:
        """按触发时刻的位姿渲染一帧相机原始图（uint8，H×W）。"""
        opt, sc = self.cfg["optics"], self.cfg["scene"]
        cam = self.cameras[serial]
        n = int(sc.get("image_size", 2048))
        if ev is None or serial not in ev.window:
            now = time.perf_counter()
            x0 = x1 = self.x.pos(now)
            y0 = y1 = self.y.pos(now)
            z0 = z1 = self.z.pos(now)
            lights = self.lights_on()
        else:
            x0, y0, z0, x1, y1, z1 = ev.window[serial]
            lights = ev.lights_on
        xm, ym = (x0 + x1) / 2, (y0 + y1) / 2
        upm = float(self.cfg["zaxis"]["units_per_mm"])
        zm = (z0 + z1) / 2 / upm
        hole, dx, dy, dist = self.nearest_hole(xm, ym)
        img = base = None
        if dist <= float(self.cfg["tray"]["capture_radius_mm"]):
            up, lo = self.true_focus(hole)
            surf = 1 if abs(zm - up) <= abs(zm - lo) else 2
            dz = zm - (up if surf == 1 else lo)
            base = self._scene(hole + 1, surf, serial)
            if base is not None:
                img = base
                n = img.shape[0]
                h, w = img.shape[:2]
                px = float(opt["px_per_mm"])
                sx, sy = opt.get("image_sign", [-1, -1])
                tx, ty = sx * dx * px, sy * dy * px
                # 故障注入“相机安装偏移”（监视窗口，练习对中）：这台相机的画面整体平移 (px，焦面坐标)
                ms = (self.cfg["camera"].get("mount_shift_px") or {}).get(serial)
                if ms:
                    tx += float(ms[0]) * (-1 if serial == CAM_FRONT and sc.get("front_flipped", True) else 1)
                    ty += float(ms[1])
                if abs(tx) > 0.05 or abs(ty) > 0.05:
                    M = np.float32([[1, 0, tx], [0, 1, ty]])
                    img = cv2.warpAffine(img, M, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                                         borderValue=int(opt["background_level"]))
                mx, my = sx * (x1 - x0) * px, sy * (y1 - y0) * px
                L = math.hypot(mx, my)
                if L > 0.5:
                    k = int(math.ceil(L)) | 1
                    ker = np.zeros((k, k), np.float32)
                    c = k // 2
                    cv2.line(ker, (int(round(c - mx / 2)), int(round(c - my / 2))),
                             (int(round(c + mx / 2)), int(round(c + my / 2))), 1.0, 1)
                    ker /= max(ker.sum(), 1e-6)
                    img = cv2.filter2D(img, -1, ker)
                over = abs(dz) + abs(z1 - z0) / upm / 2 - float(opt["dof_mm"]) / 2
                if over > 0:
                    sigma = over * float(opt["blur_px_per_mm"])
                    if sigma > 0.3:
                        img = cv2.GaussianBlur(img, (0, 0), sigma)
        if img is None:
            img = self._background(n, n)
        gain = cam.exposure_us / max(self.reference_exposure(cam), 1e-6) * (10 ** (cam.gain_db / 20.0))
        if not lights:
            gain *= float(opt.get("dark_gain", 0.03))
        if abs(gain - 1.0) > 1e-6:
            img = np.clip(img.astype(np.float32) * gain, 0, 255).astype(np.uint8)
        ns = float(opt.get("noise_std", 0.0) or 0.0)
        if ns > 0:
            img = np.clip(img.astype(np.float32) + np.random.normal(0, ns, img.shape), 0, 255).astype(np.uint8)
        if serial == CAM_FRONT and sc.get("front_flipped", True):
            img = cv2.flip(img, 1)
        if img is base or img is self._bg_cache.get((n, n)):
            img = img.copy()          # 没做任何处理时 img 就是缓存，复制一份，避免下游改写缓存
        cam.frames += 1
        cam.last_mean = float(img[::64, ::64].mean())
        return img

    # ------------------------------------------------------------------ 监视
    def snapshot(self) -> dict:
        now = time.perf_counter()
        cpm = float(self.cfg["stage"]["counts_per_mm"])
        x, y = self.x.pos(now), self.y.pos(now)
        hole, dx, dy, dist = self.nearest_hole(x, y)
        return {
            "x_mm": x, "y_mm": y, "z_mm": self.z_mm(now),
            "x_counts": int(round(x * cpm)), "y_counts": int(round(y * cpm)),
            "x_moving": self.x.moving(now), "y_moving": self.y.moving(now), "z_moving": self.z.moving(now),
            "z_speed_units_s": self.z.speed,
            "hole": hole + 1 if dist <= float(self.cfg["tray"]["capture_radius_mm"]) else None,
            "hole_dx_mm": dx, "hole_dy_mm": dy,
            "galil_vars": dict(self.galil_vars), "galil_connected": self.galil_connected,
            "zmc_connected": self.zmc_connected, "outputs": dict(self.outputs),
            "lights": dict(self.lights), "trigger_count": self.trigger_count,
            "last_trigger": self.last_trigger,
            "cameras": {sn: {"exposure_us": c.exposure_us, "trigger_mode": c.trigger_mode, "grabbing": c.grabbing,
                             "frames": c.frames, "overruns": c.overruns, "dropped": c.dropped,
                             "last_mean": c.last_mean, "ref_exposure_us": c.ref_exposure_us,
                             "rejected_sets": c.rejected_sets}
                        for sn, c in self.cameras.items()},
            "captured": {k: sorted(v) for k, v in self.captured_holes.items()},
        }


_WORLD: Optional[SimWorld] = None
_WORLD_LOCK = threading.Lock()


def get_world(cfg: Optional[dict] = None) -> SimWorld:
    global _WORLD
    with _WORLD_LOCK:
        if _WORLD is None:
            _WORLD = SimWorld(cfg)
        return _WORLD


def reset_world(cfg: Optional[dict] = None) -> SimWorld:
    global _WORLD
    with _WORLD_LOCK:
        if _WORLD is not None:
            _WORLD.close()
        _WORLD = SimWorld(cfg)
        return _WORLD
