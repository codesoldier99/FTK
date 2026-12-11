# -*- coding: utf-8 -*-
"""良率报表 / 相机质量趋势用的数据读取（不依赖 Qt）。

两种来源：
  * 结果文件夹：每盘的 检测明细/*.json（2026-12-10 起），有分区、置信度、判定理由；
  * 数据库：tray / sample / defection 三张表，覆盖更早的历史，但只有缺陷类别（没有分区）。
"""
from __future__ import annotations

import json
import os
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from window import tool_common as C


@dataclass
class Piece:
    tray_key: str                   # 盘的唯一标识（目录路径或 db:<Tray_id>）
    tray_id: Optional[int]
    stamp: float
    pos: int
    verdict: int                    # 1 OK / 0 NG
    reasons: List[Tuple[str, str]] = field(default_factory=list)    # (类别, 分区)，NG 原因
    part_no: str = ""
    review: bool = False            # 待复核

    @property
    def day(self) -> str:
        return time.strftime("%Y-%m-%d", time.localtime(self.stamp))


def pieces_from_tray(t: "C.Tray") -> List[Piece]:
    det = C.load_details(t.path)
    out = []
    for pos, surfs in sorted(det.items()):
        v = C.piece_verdict(surfs)
        if v is None:
            continue
        rs = []
        for k in (1, 2):
            rs += C.ng_reasons(surfs[k])
        part = str(surfs[1].get("part_no") or surfs[2].get("part_no") or "")
        out.append(Piece(str(t.path), t.tray_id, t.stamp, pos, v, rs if v == 0 else [], part))
    return out


def pieces_from_folders(trays: Iterable["C.Tray"]) -> List[Piece]:
    out: List[Piece] = []
    for t in trays:
        if t.has_details:
            out += pieces_from_tray(t)
    return out


_TYPE_FROM_DB = {"splash": "splash", "scratch": "scratch", "chipping": "chipping",
                 "circle_fit_failed": "circle_fit_failed", "fov_cut": "fov_cut", "model_missing": "model_missing"}


def db_connect():
    import pymysql
    return pymysql.connect(host=os.environ.get("XXP_DB_HOST", "localhost"), port=int(os.environ.get("XXP_DB_PORT", "3306")),
                           user=os.environ.get("XXP_DB_USER", "root"), password=os.environ.get("XXP_DB_PASSWORD", "123456"),
                           database=os.environ.get("XXP_DB_NAME", "xxp"), connect_timeout=5)


def pieces_from_db(t0: float, t1: float) -> List[Piece]:
    """数据库里 [t0, t1) 时间段的样品。sample.quality：'1' OK、'0' NG。"""
    con = db_connect()
    try:
        cur = con.cursor()
        cur.execute("SELECT Tray_id, UNIX_TIMESTAMP(Detect_time) FROM tray WHERE Detect_time >= FROM_UNIXTIME(%s) "
                    "AND Detect_time < FROM_UNIXTIME(%s)", (int(t0), int(t1)))
        trays = {int(a): float(b or 0) for a, b in cur.fetchall()}
        if not trays:
            return []
        ids = ",".join(str(i) for i in trays)
        cur.execute(f"SELECT Sample_id, Tray_id, quality, pos FROM sample WHERE Tray_id IN ({ids})")
        samples = cur.fetchall()
        sids = [s[0] for s in samples]
        dmap: Dict[int, List[str]] = defaultdict(list)
        if sids:
            for i in range(0, len(sids), 2000):
                chunk = ",".join(str(x) for x in sids[i:i + 2000])
                cur.execute(f"SELECT Sample_id, defection_type FROM defection WHERE Sample_id IN ({chunk})")
                for sid, ty in cur.fetchall():
                    dmap[int(sid)].append(str(ty))
    finally:
        con.close()
    out = []
    for sid, tid, q, pos in samples:
        v = 1 if str(q) == "1" else 0
        rs = [(_TYPE_FROM_DB.get(ty, ty), "?") for ty in dmap.get(int(sid), [])] if v == 0 else []
        out.append(Piece(f"db:{tid}", int(tid), trays.get(int(tid), 0.0), int(pos or 0), v, rs))
    return out


# ---------------------------------------------------------------- 统计
def summary(pieces: List[Piece]) -> dict:
    n = len(pieces)
    ok = sum(p.verdict for p in pieces)
    trays = len({p.tray_key for p in pieces})
    return {"trays": trays, "pieces": n, "ok": ok, "ng": n - ok, "yield": (ok / n) if n else None}


def by_day(pieces: List[Piece]) -> List[Tuple[str, int, int, float]]:
    g: Dict[str, List[int]] = defaultdict(list)
    for p in pieces:
        g[p.day].append(p.verdict)
    return [(d, len(v), len(v) - sum(v), sum(v) / len(v)) for d, v in sorted(g.items())]


def by_tray(pieces: List[Piece]) -> List[dict]:
    g: Dict[str, List[Piece]] = defaultdict(list)
    for p in pieces:
        g[p.tray_key].append(p)
    rows = []
    for k, ps in g.items():
        n = len(ps)
        ok = sum(p.verdict for p in ps)
        top = Counter(r[0] for p in ps for r in set(p.reasons)).most_common(1)
        rows.append({"key": k, "tray_id": ps[0].tray_id, "stamp": ps[0].stamp, "pieces": n, "ok": ok, "ng": n - ok,
                     "yield": ok / n if n else None, "top": C.TYPE_CN.get(top[0][0], top[0][0]) if top else "",
                     "part_no": ps[0].part_no})
    rows.sort(key=lambda r: r["stamp"])
    return rows


def pareto(pieces: List[Piece], with_zone: bool = True) -> List[Tuple[str, int, float]]:
    """NG 原因帕累托：按“片”计（一片同一原因只计一次）。返回 (原因, 片数, 累计占比)。"""
    cnt: Counter = Counter()
    for p in pieces:
        if p.verdict:
            continue
        keys = set()
        for ty, zone in p.reasons:
            name = C.TYPE_CN.get(ty, ty)
            keys.add(f"{name}·{zone}区" if with_zone and zone in C.ZONES else name)
        if not keys:
            keys.add("（未记录原因）")
        cnt.update(keys)
    tot = sum(cnt.values())
    out, acc = [], 0
    for k, v in cnt.most_common():
        acc += v
        out.append((k, v, acc / tot if tot else 0.0))
    return out


def hole_stats(pieces: List[Piece]) -> Dict[int, Tuple[int, int]]:
    """孔位 → (检测片数, NG 片数)。"""
    g: Dict[int, List[int]] = defaultdict(lambda: [0, 0])
    for p in pieces:
        g[p.pos][0] += 1
        g[p.pos][1] += 1 - p.verdict
    return {k: (v[0], v[1]) for k, v in g.items()}


# ---------------------------------------------------------------- 相机质量趋势
def qc_series(trays: Iterable["C.Tray"]) -> List[dict]:
    """每盘的 相机质量/汇总.json → 一行。"""
    rows = []
    for t in trays:
        f = t.path / "相机质量" / "汇总.json"
        if not f.exists():
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        d["_tray"] = t
        rows.append(d)
    return rows
