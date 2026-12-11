# -*- coding: utf-8 -*-
"""光源 / 曝光助手（2026-12-10）。

    python -m window.tool_exposure [--folder 图片目录]

1) 单张 / 实时：选一个孔位的三相机原图（或“盯住文件夹”：Debug 窗口每拍一张就自动刷新），
   显示每台相机的灰度直方图、元件内饱和像素比例、99% 亮度，给出“过曝 / 偏暗 / 合适”和建议曝光。
   练习模式：拖“模拟曝光倍数”看直方图怎么变、什么时候开始过曝。
2) 整盘光照均匀性：读一盘的“相机质量/逐位置.csv”，画 144 孔的亮度（p99）和饱和比例热图，看环形光是否均匀。
判定标准与检测程序的相机质量监测一致（Algorithm/camera_quality.py：元件内饱和像素 > 1% 预警）。
"""
from __future__ import annotations

import csv
import os
import re
import time
from pathlib import Path
from typing import Dict, List, Optional

import cv2
import numpy as np
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                             QSlider, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from window import theme as T
from window import tool_common as C

SAT_WARN = 0.01          # 与 camera_quality.SAT_WARN 一致
DARK_P99 = 60            # 元件内 99% 亮度低于此值：偏暗，缺陷对比度不够
CAM_EXPO_KEY = {"焦后": "XXP_EXPOSURE_BACK", "焦面": "XXP_EXPOSURE_FOCU", "焦前": "XXP_EXPOSURE_FRONT"}


def read_gray(p) -> Optional[np.ndarray]:
    try:
        return cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_GRAYSCALE)
    except Exception:
        return None


def element_mask(g: np.ndarray) -> np.ndarray:
    """元件区域（粗略）：用检测程序的稳健几何找外圆；找不到就用画面中央 80% 的圆。"""
    h, w = g.shape
    cx, cy, r = w / 2, h / 2, 0.4 * min(h, w)
    try:
        import sys
        from window.tool_common import ROOT
        sys.path.insert(0, str(ROOT / "Algorithm" / "Regis_Fusion"))
        import Regis_Fusion_lixian as RF
        geo = RF.detect_geometry_robust(g)
        if geo and geo.get("center") is not None and geo.get("radius"):
            (cx, cy), r = geo["center"], float(geo["radius"])
    except Exception:
        pass
    yy, xx = np.ogrid[0:h, 0:w]
    return (xx - cx) ** 2 + (yy - cy) ** 2 < (0.97 * r) ** 2


def metrics(g: np.ndarray, mask: Optional[np.ndarray] = None) -> dict:
    v = g[mask] if mask is not None and mask.shape == g.shape and mask.any() else g.ravel()
    return {"mean": float(v.mean()), "p1": float(np.percentile(v, 1)), "p99": float(np.percentile(v, 99)),
            "sat": float((v >= 250).mean()), "dark": float((v <= 5).mean()), "hist": np.bincount(v, minlength=256)}


def verdict(m: dict) -> tuple:
    """(等级, 文字, 建议曝光倍数)"""
    if m["sat"] > SAT_WARN:
        return "err", f"过曝：元件内 {m['sat'] * 100:.1f}% 像素饱和（>1%），亮处的划痕 / 崩边会看不见。降低曝光或光源亮度", 0.7
    if m["p99"] < DARK_P99:
        k = min(4.0, 120.0 / max(m["p99"], 1))
        return "warn", f"偏暗：99% 亮度只有 {m['p99']:.0f}，缺陷对比度不够。提高曝光", k
    if m["sat"] > SAT_WARN / 4:
        return "warn", f"接近过曝：饱和 {m['sat'] * 100:.2f}%，可略降曝光留余量", 0.85
    return "ok", f"合适：99% 亮度 {m['p99']:.0f}，饱和 {m['sat'] * 100:.2f}%", 1.0


def cam_of(name: str) -> Optional[str]:
    for c in C.CAMS:
        if c in name:
            return c
    return None


class CamCard(QWidget):
    def __init__(self, cam: str):
        super().__init__()
        self.cam = cam
        v = QVBoxLayout(self); v.setContentsMargins(4, 4, 4, 4)
        self.title = QLabel(f"<b>{cam}相机</b>")
        v.addWidget(self.title)
        self.img = QLabel(); self.img.setAlignment(Qt.AlignCenter); self.img.setMinimumSize(200, 160)
        self.img.setStyleSheet(f"background: #111; border-radius: 6px;")
        v.addWidget(self.img, 2)
        self.cv, self.fig = C.mpl_canvas(3.2, 2.0)
        self.cv.setMinimumHeight(150)
        v.addWidget(self.cv, 2)
        self.lb = QLabel("—"); self.lb.setWordWrap(True)
        v.addWidget(self.lb)

    def show(self, g: Optional[np.ndarray], m: Optional[dict], expo: Optional[float]):
        from PyQt5.QtGui import QImage, QPixmap
        if g is None or m is None:
            self.img.setText("没有图片"); self.lb.setText("—")
            self.fig.clear(); self.cv.draw()
            return
        sm = cv2.resize(g, (int(g.shape[1] * 300 / g.shape[0]), 300))
        rgb = cv2.cvtColor(sm, cv2.COLOR_GRAY2RGB)
        rgb[sm >= 250] = (255, 40, 40)                 # 饱和像素标红
        qi = QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format_RGB888).copy()
        self.img.setPixmap(QPixmap.fromImage(qi).scaled(self.img.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.fig.clear(); ax = self.fig.add_subplot(111)
        h = m["hist"].astype(float)
        ax.fill_between(range(256), h, color=T.PRIMARY, alpha=0.6, step="mid")
        ax.set_yscale("log"); ax.set_xlim(0, 255)
        ax.axvline(250, color=T.DANGER, lw=1); ax.axvline(m["p99"], color=T.WARNING, lw=1, ls="--")
        ax.set_xlabel("灰度（红线 = 饱和 250，虚线 = 99% 亮度）", fontsize=8); ax.tick_params(labelsize=7)
        self.cv.draw()
        lv, txt, k = verdict(m)
        col = {"ok": T.SUCCESS, "warn": T.WARNING, "err": T.DANGER}[lv]
        sug = ""
        if expo and k != 1.0:
            sug = f"<br>建议曝光 ≈ <b>{expo * k:.0f} us</b>（当前 {expo:.0f} us × {k:.2f}，改完再拍一张看）"
        self.lb.setText(f"<span style='color:{col}; font-weight:bold'>{txt}</span><br>"
                        f"平均 {m['mean']:.0f}　1% {m['p1']:.0f}　99% {m['p99']:.0f}　饱和 {m['sat'] * 100:.2f}%{sug}")


class ExposureTool(C.ToolWindow):
    def __init__(self, folder: Optional[str] = None, parent=None):
        super().__init__("光源 / 曝光助手", "看每台相机的亮度分布：元件内饱和像素超过 1% 算过曝（亮处缺陷会看不见），"
                         "99% 亮度低于 60 算偏暗。调光源或曝光时打开“盯住文件夹”，每拍一张自动刷新。饱和像素在缩略图里标红。",
                         design=(1300, 860))
        self.tabs = QTabWidget()
        self.body.addWidget(self.tabs, 1)
        # ---- 单张 / 实时
        w = QWidget(); v = QVBoxLayout(w)
        h = QHBoxLayout()
        self.ed = QLineEdit(str(folder or C.remember("expo/folder", default=str(self._default_folder()))))
        h.addWidget(QLabel("图片文件夹")); h.addWidget(self.ed, 1)
        h.addWidget(C.button("选择…", self._pick, "folder-open"))
        h.addWidget(QLabel("孔位"))
        self.sp_pos = QSpinBox(); self.sp_pos.setRange(1, 144); self.sp_pos.setValue(66)
        self.sp_pos.valueChanged.connect(self.load_pos)
        h.addWidget(self.sp_pos)
        self.cb_watch = QCheckBox("盯住文件夹（显示最新拍的图）")
        self.cb_watch.toggled.connect(self._watch)
        h.addWidget(self.cb_watch)
        v.addLayout(h)
        h = QHBoxLayout()
        h.addWidget(QLabel("练习：模拟曝光倍数"))
        self.sl = QSlider(Qt.Horizontal); self.sl.setRange(20, 400); self.sl.setValue(100)
        self.sl.valueChanged.connect(self._sim)
        h.addWidget(self.sl, 1)
        self.lb_k = QLabel("×1.00"); h.addWidget(self.lb_k)
        v.addLayout(h)
        g = QHBoxLayout()
        self.cards = {c: CamCard(c) for c in C.CAMS}
        for c in C.CAMS:
            g.addWidget(self.cards[c])
        v.addLayout(g, 1)
        self.tabs.addTab(w, "单张 / 实时")
        # ---- 整盘
        w2 = QWidget(); v2 = QVBoxLayout(w2)
        h = QHBoxLayout()
        self.ed_tray = QLineEdit(str(C.remember("expo/tray", default="")))
        h.addWidget(QLabel("一盘的结果目录")); h.addWidget(self.ed_tray, 1)
        h.addWidget(C.button("选择…", self._pick_tray, "folder-open"))
        h.addWidget(C.button("最近一盘", self._latest_tray, "history"))
        h.addWidget(C.button("分析", self.tray_view, "chart-bar", primary=True))
        v2.addLayout(h)
        self.lb_tray = QLabel(""); self.lb_tray.setWordWrap(True); v2.addWidget(self.lb_tray)
        self.cv_t, self.fig_t = C.mpl_canvas(10, 6)
        v2.addWidget(self.cv_t, 1)
        self.tabs.addTab(w2, "整盘光照均匀性")

        self.raw: Dict[str, np.ndarray] = {}
        self.masks: Dict[str, np.ndarray] = {}
        self.timer = QTimer(self); self.timer.timeout.connect(self._poll)
        self._last_seen = 0.0
        self.load_pos()

    @staticmethod
    def _default_folder() -> Path:
        try:
            from window.toolbox import scene_dir
            sd = scene_dir()
            if sd:
                return sd
        except Exception:
            pass
        return C.default_results_root()

    def _pick(self):
        d = C.ask_dir(self, "选择图片文件夹", "expo/folder", Path(self.ed.text()))
        if d:
            self.ed.setText(str(d)); self.load_pos()

    def _files_for_pos(self, d: Path, pos: int) -> Dict[str, Path]:
        out = {}
        for c in C.CAMS:
            for pat in (f"pos{pos}_surface1_{c}.jpg", f"pos{pos}_surface1_{c}.bmp", f"{c}_pos{pos}_s1.bmp"):
                if (d / pat).exists():
                    out[c] = d / pat
                    break
        return out

    def load_pos(self):
        d = Path(self.ed.text())
        C.remember("expo/folder", str(d))
        files = self._files_for_pos(d, self.sp_pos.value())
        if not files:
            self.say("这个文件夹里没有 pos<孔位>_surface1_<焦后/焦面/焦前>.jpg 这样的图片；可以勾选“盯住文件夹”看最新的图。", "warn")
        self.set_images({c: read_gray(p) for c, p in files.items()})

    def set_images(self, imgs: Dict[str, Optional[np.ndarray]]):
        self.raw = {c: g for c, g in imgs.items() if g is not None}
        self.masks = {}
        if "焦面" in self.raw:
            m = element_mask(self.raw["焦面"])
            for c, g in self.raw.items():
                self.masks[c] = m if g.shape == m.shape else None
        self._sim()

    def _sim(self):
        k = self.sl.value() / 100
        self.lb_k.setText(f"×{k:.2f}")
        for c in C.CAMS:
            g = self.raw.get(c)
            if g is None:
                self.cards[c].show(None, None, None)
                continue
            gs = np.clip(g.astype(np.float32) * k, 0, 255).astype(np.uint8) if k != 1 else g
            m = metrics(gs, self.masks.get(c))
            expo = None
            try:
                v = C._param_value(CAM_EXPO_KEY[c])
                expo = float(v) * k if v else None
            except Exception:
                pass
            self.cards[c].show(gs, m, expo)

    # ---- 盯住文件夹
    def _watch(self, on: bool):
        if on:
            self._last_seen = 0.0
            self.timer.start(1000)
            self.say("盯住文件夹中：每拍一张新图就自动刷新（文件名里带 焦后 / 焦面 / 焦前 的按相机分开显示）。")
        else:
            self.timer.stop()

    def _poll(self):
        d = Path(self.ed.text())
        if not d.is_dir():
            return
        newest: Dict[str, Path] = {}
        try:
            files = [p for p in d.rglob("*") if p.suffix.lower() in (".jpg", ".bmp", ".png") and p.is_file()]
        except OSError:
            return
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        for p in files[:60]:
            c = cam_of(p.name) or "焦面"
            newest.setdefault(c, p)
        t = max((p.stat().st_mtime for p in newest.values()), default=0)
        if t <= self._last_seen:
            return
        self._last_seen = t
        time.sleep(0.2)                          # 等相机写完
        self.set_images({c: read_gray(p) for c, p in newest.items()})
        self.say(f"最新图片 {time.strftime('%H:%M:%S', time.localtime(t))}：" + "，".join(p.name for p in newest.values()))

    # ---- 整盘
    def _pick_tray(self):
        d = C.ask_dir(self, "选择一盘的结果目录（含 相机质量 文件夹）", "expo/tray", Path(self.ed_tray.text() or C.default_results_root()))
        if d:
            self.ed_tray.setText(str(d)); self.tray_view()

    def _latest_tray(self):
        ts = [t for t in C.find_trays(C.default_results_root()) if t.has_qc]
        if not ts:
            self.say("没有找到带相机质量记录的盘。", "warn")
            return
        self.ed_tray.setText(str(ts[-1].path)); self.tray_view()

    def tray_view(self):
        p = Path(self.ed_tray.text()) / "相机质量" / "逐位置.csv"
        if not p.exists():
            self.lb_tray.setText(f"没有 {p}")
            return
        C.remember("expo/tray", self.ed_tray.text())
        rows = list(csv.DictReader(open(p, encoding="utf-8-sig")))
        grid = C.hole_grid()
        f = self.fig_t; f.clear()
        msgs = []
        for i, (cam, cn) in enumerate((("back", "焦后"), ("focus", "焦面"), ("front", "焦前"))):
            for j, (key, title, vmax) in enumerate((("p99", "99% 亮度", 255), ("sat", "饱和比例 %", None))):
                a = np.full((12, 12), np.nan)
                vals = []
                for r in rows:
                    try:
                        pos, v = int(r["pos"]), float(r.get(f"{key}_{cam}") or "nan")
                    except ValueError:
                        continue
                    if pos in grid and v == v:
                        if key == "sat":
                            v *= 100
                        a[grid[pos]] = v
                        vals.append(v)
                ax = f.add_subplot(2, 3, j * 3 + i + 1)
                im = ax.imshow(a, cmap="viridis" if key == "p99" else "Reds", vmin=0,
                               vmax=vmax if vmax else max(2.0, np.nanmax(a) if vals else 2.0))
                ax.set_title(f"{cn} {title}", fontsize=9); ax.set_xticks([]); ax.set_yticks([])
                ax.axvline(5.5, color="white", lw=3)
                f.colorbar(im, ax=ax, fraction=0.046)
                if vals and key == "p99":
                    arr = np.array(vals)
                    cvp = arr.std() / max(arr.mean(), 1) * 100
                    msgs.append(f"{cn}：99% 亮度 平均 {arr.mean():.0f}，各孔差异 {cvp:.0f}%" + ("（不均匀，检查环形光 / 托盘是否倾斜）" if cvp > 15 else ""))
                if vals and key == "sat":
                    nb = sum(1 for x in vals if x > SAT_WARN * 100)
                    if nb:
                        msgs.append(f"{cn}：{nb} 个孔过曝（饱和 >1%）")
        self.cv_t.draw()
        self.lb_tray.setText("<br>".join(msgs) or "—")


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--folder")
    a, _ = ap.parse_known_args()
    C.run_tool(lambda: ExposureTool(a.folder))


if __name__ == "__main__":
    main()
