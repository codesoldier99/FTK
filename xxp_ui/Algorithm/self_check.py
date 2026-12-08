# -*- coding: utf-8 -*-
"""开盘前一键自检：拍 5 个孔（四角 + 中心）的上表面，判断机器状态能否开始检测。

测量复用 Algorithm/camera_quality.py（与检测流程里的逐片相机质量监测相同的算法）。
本模块只做“测量 → 判定 → 报告”，不碰硬件；取图在 window/debug_liubo_all.py 的 Debug_UI.self_check_thread。

判定分三级：
  通过    —— 可以开始检测
  预警    —— 可以开始检测，但有需要关注的问题（例如托盘偏移、轻微切边、曝光值与预期不同）
  不通过  —— 不允许开始检测（相机无图、过暗/过曝、找不到元件、严重切边、托盘严重偏移）

阈值都可以用环境变量覆盖（见 THRESHOLDS）。默认值按第 7–9 轮 432 片实测设定：
现在这台机器的正常状态应判“预警”（焦前相机切边、托盘偏移约 41 px），不会被误判成“不通过”。
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Dict, List, Optional

import cv2
import numpy as np

from Algorithm import camera_quality as CQ

CAM_BACK, CAM_FRONT, CAM_FOCU = "DA3827093", "DA3562117", "DA3562103"
SERIAL_CN = {CAM_BACK: "焦后", CAM_FRONT: "焦前", CAM_FOCU: "焦面"}
SELF_CHECK_HOLES = (1, 12, 66, 133, 144)       # 扫描顺序里的孔号：四角 + 中心

PASS, WARN, FAIL = "通过", "预警", "不通过"
_RANK = {PASS: 0, WARN: 1, FAIL: 2}


def _f(name, default):
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return float(default)


def thresholds() -> Dict[str, float]:
    return {
        # 元件内 99 分位灰度（正常：焦后中位 110、焦面 68、焦前 85，最低 37）
        "dark_fail_p99": _f("XXP_SC_DARK_P99", 20),
        # 元件内饱和像素比例（正常 p95 < 0.2%）
        "sat_warn": _f("XXP_SC_SAT_WARN", 0.01),
        "sat_fail": _f("XXP_SC_SAT_FAIL", 0.05),
        # 5 个孔里至少几个要找到元件
        "min_found": _f("XXP_SC_MIN_FOUND", 3),
        # 切边：某台相机 5 孔余量中位 < -cut_fail 判不通过；任一孔 < 0 预警（正常：焦前中位 -17）
        "cut_fail_px": _f("XXP_SC_CUT_FAIL", 45),
        # 托盘整盘偏移（5 孔中位，px）：> warn 预警，> fail 不通过（正常约 41 px）
        "offset_warn_px": _f("XXP_SC_OFFSET_WARN", CQ.OFFSET_WARN_PX),
        "offset_fail_px": _f("XXP_SC_OFFSET_FAIL", 100),
        # 曝光值与预期相差超过这个比例预警
        "exposure_tol": _f("XXP_SC_EXPOSURE_TOL", 0.05),
    }


def expected_exposures() -> Dict[str, float]:
    """预期曝光（us）。现场实际一直是 3000 us（Init_hardware 的 40000/20000/7000 没生效），以此为默认预期。
    XXP_SC_EXPOSURE_US 可设一个值（三台相同）或 '焦后,焦前,焦面' 三个值。"""
    raw = os.environ.get("XXP_SC_EXPOSURE_US", "3000")
    vals = [float(v) for v in raw.replace("，", ",").split(",") if v.strip()]
    if len(vals) == 1:
        vals = vals * 3
    return dict(zip((CAM_BACK, CAM_FRONT, CAM_FOCU), vals[:3]))


# ------------------------------------------------------------------ 测量

def to_gray(im):
    return cv2.cvtColor(im, cv2.COLOR_BGR2GRAY) if im.ndim == 3 else im


def measure_hole(frames: Dict[str, np.ndarray], Hs) -> dict:
    """frames：序列号 → 相机原始帧（焦前为相机原始方向，这里翻转，与检测进程一致）。"""
    rec = {"missing": [SERIAL_CN[s] for s in (CAM_BACK, CAM_FRONT, CAM_FOCU) if frames.get(s) is None]}
    rec["mean"] = {SERIAL_CN[s]: round(float(to_gray(f).mean()), 1) for s, f in frames.items() if f is not None}
    if rec["missing"]:
        return rec
    from Algorithm.Regis_Fusion import Regis_Fusion_lixian as RF
    gb = to_gray(frames[CAM_BACK])
    gf = to_gray(frames[CAM_FOCU])
    gr = to_gray(cv2.flip(frames[CAM_FRONT], 1))
    grays = [RF.warp_image(gb, Hs[0], gf.shape), gf, RF.warp_image(gr, Hs[2], gf.shape)]
    try:
        rec.update(CQ.analyze_position(grays, Hs, [gb.shape, gf.shape, gr.shape], spots=False))
    except Exception as e:  # noqa: BLE001
        rec["error"] = f"测量失败：{e}"
    return rec


# ------------------------------------------------------------------ 判定

def _item(items, level, name, detail):
    items.append({"level": level, "name": name, "detail": detail})


def evaluate(records: Dict[int, dict], exposures: Optional[Dict[str, Optional[float]]] = None,
             Hs=None, image_shape=(2048, 2048)) -> dict:
    """records：孔号 → measure_hole 的结果。返回报告 dict（可直接 pickle 发给主界面）。"""
    th = thresholds()
    items: List[dict] = []
    holes = sorted(records)

    # 1. 三台相机都出图
    miss = {h: r["missing"] for h, r in records.items() if r.get("missing")}
    if miss:
        cams = sorted({c for v in miss.values() for c in v})
        _item(items, FAIL, "相机出图", f"{'、'.join(cams)}相机没有出图（孔 {', '.join(map(str, sorted(miss)))}）："
                                    "检查相机连接、触发线和相机是否被其他程序占用")
    else:
        _item(items, PASS, "相机出图", f"三台相机在 {len(holes)} 个孔都出图")

    ok = {h: r for h, r in records.items() if not r.get("missing") and not r.get("error")}

    # 2. 找到元件
    if len(ok) < th["min_found"]:
        dark = [h for h, r in records.items() if r.get("mean") and max(r["mean"].values()) < 10]
        why = "画面几乎全黑，检查光源" if dark and len(dark) >= len(records) / 2 else "检查托盘是否放好、拍摄起点是否正确"
        errs = "；".join(f"孔{h}：{r.get('error', '缺图')}" for h, r in records.items() if h not in ok)
        _item(items, FAIL, "找到元件", f"{len(holes)} 个孔只在 {len(ok)} 个孔找到元件（{why}）。{errs}")
    elif len(ok) < len(records):
        bad = [h for h in holes if h not in ok]
        _item(items, WARN, "找到元件", f"孔 {', '.join(map(str, bad))} 没找到元件（空孔或偏得太远）")
    else:
        _item(items, PASS, "找到元件", f"{len(ok)} 个孔都找到元件")

    if ok:
        # 3. 亮度 / 饱和
        for c in CQ.CAMS:
            cn = CQ.CAM_CN[c]
            p99 = float(np.median([r[f"p99_{c}"] for r in ok.values()]))
            sat = float(np.median([r[f"sat_{c}"] for r in ok.values()]))
            if p99 < th["dark_fail_p99"]:
                _item(items, FAIL, f"{cn}亮度", f"元件内 99 分位灰度 {p99:.0f}，过暗（光源不亮或曝光过低）")
            elif sat > th["sat_fail"]:
                _item(items, FAIL, f"{cn}亮度", f"元件内饱和像素 {sat * 100:.1f}%，过曝")
            elif sat > th["sat_warn"]:
                _item(items, WARN, f"{cn}亮度", f"元件内饱和像素 {sat * 100:.1f}%，偏亮")
            else:
                _item(items, PASS, f"{cn}亮度", f"99 分位灰度 {p99:.0f}，饱和 {sat * 100:.2f}%")

        # 4. 切边
        for c in CQ.CAMS:
            cn = CQ.CAM_CN[c]
            m = np.array([r[f"margin_{c}"] for r in ok.values()])
            med = float(np.median(m))
            ncut = int((m < 0).sum())
            if med < -th["cut_fail_px"]:
                _item(items, FAIL, f"{cn}切边", f"{ncut}/{len(m)} 个孔被切边，余量中位 {med:.0f} px（严重切边，D 区缺陷会漏检）")
            elif ncut:
                _item(items, WARN, f"{cn}切边", f"{ncut}/{len(m)} 个孔被切边，最深 {-m.min():.0f} px，余量中位 {med:.0f} px")
            else:
                _item(items, PASS, f"{cn}切边", f"余量最小 {m.min():.0f} px")

        # 5. 托盘整盘偏移
        off = np.median(np.array([[r["off_x"], r["off_y"]] for r in ok.values()]), 0)
        d = float(np.hypot(*off))
        txt = f"整盘偏移 x {off[0]:+.0f} px、y {off[1]:+.0f} px（合计 {d:.0f} px；元件居中时每边余量约 44 px）"
        if d > th["offset_fail_px"]:
            _item(items, FAIL, "托盘位置", txt + "：托盘没放到位或拍摄起点错误")
        elif d > th["offset_warn_px"]:
            _item(items, WARN, "托盘位置", txt + "：建议补偿拍摄位置")
        else:
            _item(items, PASS, "托盘位置", txt)

    # 6. 视场对中（由配准矩阵算，静态）
    if Hs is not None:
        half = min(image_shape[:2]) / 2.0
        Rm = float(np.median([r["R"] for r in ok.values()])) if ok else 980.0
        for c, v in CQ.fov_alignment(Hs, image_shape).items():
            lvl = WARN if v["dist"] > 0.5 * (half - Rm) else PASS
            _item(items, lvl, f"{CQ.CAM_CN[c]}视场对中",
                  f"视场中心偏 {v['dist']:.0f} px" + ("，占去一半以上余量，建议机械调整" if lvl == WARN else ""))

    # 7. 曝光值
    if exposures:
        exp = expected_exposures()
        for s, v in exposures.items():
            cn = SERIAL_CN.get(s, s)
            want = exp.get(s)
            if v is None:
                _item(items, WARN, f"{cn}曝光", "读不到曝光值")
            elif want and abs(v - want) > th["exposure_tol"] * want:
                _item(items, WARN, f"{cn}曝光", f"当前 {v:.0f} us，预期 {want:.0f} us")
            else:
                _item(items, PASS, f"{cn}曝光", f"{v:.0f} us")

    level = max((it["level"] for it in items), key=_RANK.get, default=FAIL)
    probs = [f"{it['name']}：{it['detail']}" for it in items if it["level"] != PASS]
    head = {PASS: "自检通过，可以开始检测", WARN: "自检预警，可以开始检测", FAIL: "自检不通过，不能开始检测"}[level]
    return {"level": level, "ok": level != FAIL, "items": items, "holes": holes,
            "text": head + ("：" + "；".join(probs[:3]) if probs else ""),
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}


def _means(r):
    m = r.get("mean") or {}
    return " / ".join(f"{m[c]:.0f}" if c in m else "-" for c in ("焦后", "焦面", "焦前"))


def to_markdown(report: dict, records: Dict[int, dict]) -> str:
    L = [f"# 开盘前自检报告  {report['time']}\n", f"**结论：{report['level']}**  —— {report['text']}\n",
         "| 结论 | 项目 | 说明 |", "|---|---|---|"]
    L += [f"| {it['level']} | {it['name']} | {it['detail']} |" for it in report["items"]]
    L.append("\n## 各孔测量\n")
    L.append("| 孔 | 偏移 x / y (px) | 余量 焦后 / 焦面 / 焦前 (px) | 平均灰度 焦后 / 焦面 / 焦前 | 说明 |")
    L.append("|---|---|---|---|---|")
    for h in sorted(records):
        r = records[h]
        if r.get("missing") or r.get("error"):
            L.append(f"| {h} | | | {_means(r)} | {r.get('error') or '缺图：' + '、'.join(r['missing'])} |")
            continue
        L.append(f"| {h} | {r['off_x']:+.0f} / {r['off_y']:+.0f} | "
                 f"{r['margin_back']:.0f} / {r['margin_focus']:.0f} / {r['margin_front']:.0f} | {_means(r)} | "
                 f"{CQ.status_of(r)[1]} |")
    return "\n".join(L) + "\n"


def save_report(out_dir: str, report: dict, records: Dict[int, dict]) -> str:
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "自检报告.md"), "w", encoding="utf-8") as f:
        f.write(to_markdown(report, records))
    with open(os.path.join(out_dir, "自检报告.json"), "w", encoding="utf-8") as f:
        json.dump({"report": report, "records": {str(k): v for k, v in records.items()}}, f,
                  ensure_ascii=False, indent=1, default=str)
    return out_dir
