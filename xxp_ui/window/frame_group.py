# -*- coding: utf-8 -*-
"""扫描时把三台相机的帧凑成“一面”（2026-12-09）。

原来 Debug 按“到了 3 帧”就发一组：某台相机第一帧晚到（>1.5 s）时补拍，晚到的旧帧和补拍的新帧都算数，
这一组就成了“同一台相机两帧、另一台缺帧”，检测进程 KeyError 丢掉这一面；之后检测进程按顺序两面配一片，
整盘余下的片全部错位，最后卡在 144。

现在：
  * 按相机身份凑组：三台各到一帧才算一面齐；同一台在同一面里重复到帧（补拍前的旧帧 + 补拍的新帧）取最新一帧，
    同一面内平台没动，两帧内容一样；
  * 一面结束时，补拍多触发、还没到的帧记为“欠帧”。它们之后才到时属于上一面，直接丢掉，不会混进下一面；
    欠帧有时限（stale_ttl_s，按最后一次触发算起），真丢了的帧不会让后面的面一直被误丢；
  * 补拍后仍不齐：fail() 关掉这一面并返回缺的相机，由调用方把这一面报成“采图失败”。

纯 Python，无 Qt / 硬件依赖，可单测。线程安全（相机回调与扫描线程可能不在同一线程）。
"""
from __future__ import annotations

import threading
import time
from typing import Callable, Dict, Iterable, List, Optional


class FrameGrouper:
    def __init__(self, cams: Iterable[str], stale_ttl_s: float = 3.0, clock: Callable[[], float] = time.monotonic):
        self.cams = tuple(cams)
        self.stale_ttl_s = float(stale_ttl_s)
        self._clock = clock
        self._lock = threading.Lock()
        self._open = False
        self._group: Dict[str, object] = {}
        self._issued: Dict[str, int] = {c: 0 for c in self.cams}
        self._got: Dict[str, int] = {c: 0 for c in self.cams}
        self._stale: Dict[str, List[float]] = {c: [] for c in self.cams}   # 每台相机欠帧的截止时刻
        self._last_arm = 0.0
        self.meta: dict = {}
        self.stats = {"groups": 0, "failed": 0, "stale_dropped": 0, "dup_replaced": 0, "ignored": 0}

    # ------------------------------------------------------------------ 扫描线程
    def begin(self, meta: Optional[dict] = None) -> None:
        """开始新的一面（还没触发）。"""
        with self._lock:
            self._open = True
            self._group = {}
            self._issued = {c: 0 for c in self.cams}
            self._got = {c: 0 for c in self.cams}
            self.meta = dict(meta or {})

    def arm(self) -> None:
        """即将触发一次（首拍或补拍）：每台相机应再到一帧。"""
        with self._lock:
            for c in self.cams:
                self._issued[c] += 1
            self._last_arm = self._clock()

    def fail(self) -> List[str]:
        """补拍后仍不齐：关掉这一面，返回缺帧的相机。"""
        with self._lock:
            missing = [c for c in self.cams if c not in self._group]
            self._close_locked()
            self.stats["failed"] += 1
            return missing

    def reset(self) -> None:
        with self._lock:
            self._open = False
            self._group = {}
            self._stale = {c: [] for c in self.cams}

    @property
    def is_open(self) -> bool:
        return self._open

    def present(self) -> List[str]:
        with self._lock:
            return [c for c in self.cams if c in self._group]

    # ------------------------------------------------------------------ 相机回调
    def take_stale(self, cam: str) -> bool:
        """cam 刚到一帧：若它是上一面欠下的旧帧，消掉并返回 True（调用方丢弃这一帧）。"""
        with self._lock:
            return self._take_stale_locked(cam)

    def offer(self, cam: str, item) -> Optional[Dict[str, object]]:
        """放入一帧。凑齐三台时返回这一组 {相机: item} 并关掉这一面；否则返回 None。
        调用方应先用 take_stale 过滤旧帧。"""
        with self._lock:
            if cam not in self._got:
                self.stats["ignored"] += 1
                return None
            if not self._open:
                self.stats["ignored"] += 1
                return None
            self._got[cam] += 1
            if cam in self._group:
                self.stats["dup_replaced"] += 1
            self._group[cam] = item
            if all(c in self._group for c in self.cams):
                group = self._group
                self._close_locked()
                self.stats["groups"] += 1
                return group
            return None

    # ------------------------------------------------------------------ 内部
    def _take_stale_locked(self, cam: str) -> bool:
        lst = self._stale.get(cam)
        if not lst:
            return False
        now = self._clock()
        while lst and lst[0] < now:          # 过期：那一帧大概真丢了，不再等
            lst.pop(0)
        if lst:
            lst.pop(0)
            self.stats["stale_dropped"] += 1
            return True
        return False

    def _close_locked(self) -> None:
        deadline = self._last_arm + self.stale_ttl_s
        for c in self.cams:
            owe = self._issued[c] - self._got[c]
            self._stale[c].extend([deadline] * max(owe, 0))
        self._open = False
        self._group = {}
