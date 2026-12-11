# -*- coding: utf-8 -*-
"""对焦助手（2026-12-10）。

    python -m window.tool_focus [--folder 图片目录]

1) 实时对焦：盯住一个文件夹（Debug 窗口拍图保存的位置），每来一张新图就算清晰度，大字显示当前值、
   历史最高值和“比最高值低多少 %”，边拧边看，数字最大时就是最清楚。
2) Z 扫焦曲线：一组不同 Z 高度拍的图（文件名里带 z 值，如 z_1.250.bmp、pos66_z-0.05.jpg），
   画“清晰度—Z”曲线，抛物线拟合峰值，给出最佳 Z。
3) 整盘清晰度：一盘的原图（融合结果/pre_fusion_images），每孔三台相机的清晰度热图，
   看托盘是否倾斜、哪几个孔离焦。
练习模式：没有相机时用示例图模拟离焦（拖动“模拟 Z”滑块），体会清晰度曲线。
清晰度 = 元件内 Tenengrad（Sobel 梯度平方均值），只和同一台相机、同一个样品比较才有意义。
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from PyQt5.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QSlider, QSpinBox, QTabWidget,
                             QVBoxLayout, QWidget)

from window import theme as T
from window import tool_common as C
from window.tool_exposure import element_mask, read_gray

_Z_RE = re.compile(r"(?:^|[_\-\s])z[_=]?([+-]?\d+(?:\.\d+)?)", re.I)
IMG_EXT = (".jpg", ".jpeg", ".bmp", ".png", ".tif", ".tiff")


def sharpness(g: np.ndarray, mask: Optional[np.ndarray] = None) -> float:
    f = g.astype(np.float32)
    gx = cv2.Sobel(f, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(f, cv2.CV_32F, 0, 1, ksize=3)
    t = gx * gx + gy * gy
    if mask is not None and mask.shape == g.shape and mask.any():
        return float(t[mask].mean())
    return float(t.mean())


def z_of(name: str) -> Optional[float]:
    m = _Z_RE.search(Path(name).stem)
    return float(m.group(1)) if m else None


def fit_peak(z: List[float], s: List[float]) -> Tuple[Optional[float], str]:
    """在最高点附近（左右各 2 点）拟合抛物线，返回 (最佳 Z, 说明)。"""
    if len(z) < 3:
        return None, "至少需要 3 个 Z 高度"
    o = np.argsort(z)
    z, s = np.asarray(z, float)[o], np.asarray(s, float)[o]
    i = int(np.argmax(s))
    if i == 0 or i == len(z) - 1:
        return float(z[i]), "最清楚的在扫描范围的边上：扩大扫描范围再扫一次"
    lo, hi = max(0, i - 2), min(len(z), i + 3)
    a, b, _ = np.polyfit(z[lo:hi], s[lo:hi], 2)
    if a >= 0:
        return float(z[i]), "曲线没有明显的峰（图里可能没有纹理）：取最高点"
    zp = float(-b / (2 * a))
    if not (z[lo] <= zp <= z[hi - 1]):
        return float(z[i]), "拟合峰在范围外：取最高点"
    return zp, f"抛物线拟合（用了 {hi - lo} 个点）"


def blur_sim(g: np.ndarray, dz: float) -> np.ndarray:
    """练习模式：离焦 dz（任意单位）→ 高斯模糊。"""
    s = abs(dz) * 3.0
    return g if s < 0.05 else cv2.GaussianBlur(g, (0, 0), s)


class BigNum(QLabel):
    def __init__(self):
        super().__init__("—")
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumHeight(90)

    def set(self, val: Optional[float], best: Optional[float]):
        if val is None:
            self.setText("—")
            return
        rel = val / best if best else 1.0
        col = T.SUCCESS if rel >= 0.95 else (T.WARNING if rel >= 0.8 else T.DANGER)
        hint = "已接近最清楚" if rel >= 0.95 else ("还差一点" if rel >= 0.8 else "离焦明显")
        self.setText(f"<div style='font-size:40pt; font-weight:bold; color:{col}'>{val:.0f}</div>"
                     f"<div style='font-size:12pt'>历史最高 {best:.0f}　当前是最高的 {rel * 100:.0f}%　{hint}</div>")


class TrayWorker(QThread):
    prog = pyqtSignal(int, int)
    done = pyqtSignal(dict)

    def __init__(self, folder: Path, surface: int):
        super().__init__()
        self.folder, self.surface = folder, surface

    def run(self):
        out: Dict[int, Dict[str, float]] = {}
        for pos in range(1, 145):
            self.prog.emit(pos, 144)
            files = {c: self.folder / f"pos{pos}_surface{self.surface}_{c}.jpg" for c in C.CAMS}
            if not all(p.exists() for p in files.values()):
                continue
            gs = {c: read_gray(p) for c, p in files.items()}
            if any(g is None for g in gs.values()):
                continue
            h, w = gs["焦面"].shape
            yy, xx = np.ogrid[0:h, 0:w]
            m = (xx - w / 2) ** 2 + (yy - h / 2) ** 2 < (0.35 * min(h, w)) ** 2   # 快速：中央圆，避开边框
            out[pos] = {c: sharpness(g, m if g.shape == m.shape else None) for c, g in gs.items()}
        self.done.emit(out)


class FocusTool(C.ToolWindow):
    def __init__(self, folder: Optional[str] = None):
        super().__init__("对焦助手", "清晰度 = 元件内的边缘强度，数字越大越清楚。实时对焦：边拧边看大字；"
                         "Z 扫焦：一组不同高度的图自动画曲线、找最佳高度；整盘：看 144 孔哪里离焦、托盘是否倾斜。",
                         design=(1280, 860))
        self.tabs = QTabWidget()
        self.body.addWidget(self.tabs, 1)
        self.folder0 = folder or C.remember("focus/folder", default=str(self._default_folder()))
        self._build_live()
        self._build_sweep()
        self._build_tray()

    @staticmethod
    def _default_folder() -> Path:
        try:
            from window.toolbox import scene_dir
            return scene_dir() or C.default_results_root()
        except Exception:
            return C.default_results_root()

    # ------------------------------------------------ 实时
    def _build_live(self):
        w = QWidget(); v = QVBoxLayout(w)
        h = QHBoxLayout()
        h.addWidget(QLabel("盯住文件夹"))
        self.ed_live = QLineEdit(str(self.folder0)); h.addWidget(self.ed_live, 1)
        h.addWidget(C.button("选择…", lambda: self._pick(self.ed_live), "folder-open"))
        self.cb_live = QCheckBox("开始盯"); self.cb_live.toggled.connect(self._live_toggle); h.addWidget(self.cb_live)
        h.addWidget(C.button("清空记录", self._live_reset, "refresh"))
        v.addLayout(h)
        h = QHBoxLayout()
        h.addWidget(QLabel("练习模式：用示例图模拟离焦，模拟 Z"))
        self.sl = QSlider(Qt.Horizontal); self.sl.setRange(-100, 100); self.sl.setValue(60)
        self.sl.valueChanged.connect(self._practice); h.addWidget(self.sl, 1)
        self.lb_z = QLabel(""); h.addWidget(self.lb_z)
        v.addLayout(h)
        self.big = BigNum(); v.addWidget(self.big)
        h = QHBoxLayout()
        self.img = QLabel(); self.img.setAlignment(Qt.AlignCenter); self.img.setMinimumSize(320, 240)
        self.img.setStyleSheet("background:#111; border-radius:6px")
        h.addWidget(self.img, 1)
        self.cv_live, self.fig_live = C.mpl_canvas(6, 3.6); h.addWidget(self.cv_live, 1)
        v.addLayout(h, 1)
        self.tabs.addTab(w, "实时对焦")
        self.hist: List[float] = []
        self.best = 0.0
        self._last = 0.0
        self.timer = QTimer(self); self.timer.timeout.connect(self._poll)
        self._practice_img: Optional[np.ndarray] = None
        self._practice_mask = None
        self._practice_z0 = 0.13           # “真正的焦面”（学生要找到它）
        self._load_practice()

    def _load_practice(self):
        d = Path(self.folder0)
        for p in [d / "pos66_surface1_焦面.jpg"] + sorted(d.glob("*焦面*.jpg"))[:1]:
            if p.exists():
                g = read_gray(p)
                if g is not None:
                    g = cv2.resize(g, (g.shape[1] // 2, g.shape[0] // 2))
                    self._practice_img = g
                    self._practice_mask = element_mask(g)
                    break
        self._practice()

    def _practice(self):
        if self.cb_live.isChecked() or self._practice_img is None:
            return
        z = self.sl.value() / 100
        self.lb_z.setText(f"{z:+.2f}")
        g = blur_sim(self._practice_img, z - self._practice_z0)
        self._show_live(g, sharpness(g, self._practice_mask), f"练习 Z={z:+.2f}")

    def _show_live(self, g: np.ndarray, s: float, label: str):
        from PyQt5.QtGui import QImage, QPixmap
        self.hist.append(s); self.hist = self.hist[-120:]
        self.best = max(self.best, s)
        self.big.set(s, self.best)
        sm = cv2.resize(g, (int(g.shape[1] * 360 / g.shape[0]), 360))
        qi = QImage(sm.data, sm.shape[1], sm.shape[0], sm.strides[0], QImage.Format_Grayscale8).copy()
        self.img.setPixmap(QPixmap.fromImage(qi).scaled(self.img.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        f = self.fig_live; f.clear(); ax = f.add_subplot(111)
        ax.plot(self.hist, "-o", ms=3, color=T.PRIMARY)
        ax.axhline(self.best, color=T.SUCCESS, ls="--", lw=1)
        ax.axhline(self.best * 0.95, color=T.SUCCESS, ls=":", lw=1)
        ax.set_title(f"清晰度变化（{label}）", fontsize=9); ax.set_xlabel("第几张", fontsize=8)
        ax.tick_params(labelsize=7)
        self.cv_live.draw()

    def _live_reset(self):
        self.hist, self.best = [], 0.0
        self.big.set(None, None)
        self._practice()

    def _live_toggle(self, on):
        self._live_reset()
        if on:
            self._last = time.time() - 1
            self.timer.start(700)
            self.say("开始盯文件夹：拍一张新图就刷新。只比较同一台相机、同一个样品。")
        else:
            self.timer.stop()

    def _poll(self):
        d = Path(self.ed_live.text())
        try:
            files = [p for p in d.iterdir() if p.suffix.lower() in IMG_EXT]
        except OSError:
            return
        if not files:
            return
        p = max(files, key=lambda q: q.stat().st_mtime)
        t = p.stat().st_mtime
        if t <= self._last:
            return
        self._last = t
        time.sleep(0.15)
        g = read_gray(p)
        if g is None:
            return
        self._show_live(g, sharpness(g, element_mask(g)), p.name)

    # ------------------------------------------------ Z 扫焦
    def _build_sweep(self):
        w = QWidget(); v = QVBoxLayout(w)
        h = QHBoxLayout()
        h.addWidget(QLabel("扫焦图片文件夹（文件名带 z 值）"))
        self.ed_sw = QLineEdit(C.remember("focus/sweep", default="")); h.addWidget(self.ed_sw, 1)
        h.addWidget(C.button("选择…", lambda: self._pick(self.ed_sw), "folder-open"))
        h.addWidget(C.button("分析", self.sweep, "chart-line", primary=True))
        h.addWidget(C.button("生成练习数据", self.make_demo_sweep, "flask"))
        v.addLayout(h)
        self.lb_sw = QLabel("文件名示例：z_-0.100.bmp、z_0.000.bmp、z_0.100.bmp…（单位随意，mm 或 µm 都行，结果用同一单位）")
        self.lb_sw.setWordWrap(True); v.addWidget(self.lb_sw)
        self.cv_sw, self.fig_sw = C.mpl_canvas(8, 4.5); v.addWidget(self.cv_sw, 1)
        self.tabs.addTab(w, "Z 扫焦曲线")

    def make_demo_sweep(self):
        if self._practice_img is None:
            self.say("没有示例图，无法生成练习数据。", "warn")
            return
        d = Path(C.remember("focus/demo", default=str(Path.home() / "Documents" / "AOI_扫焦练习")))
        d.mkdir(parents=True, exist_ok=True)
        rng = np.random.default_rng()
        z0 = float(rng.uniform(-0.3, 0.3))
        for z in np.round(np.arange(-0.8, 0.81, 0.1), 2):
            g = blur_sim(self._practice_img, z - z0)
            g = np.clip(g.astype(np.float32) + rng.normal(0, 1.5, g.shape), 0, 255).astype(np.uint8)
            cv2.imencode(".jpg", g)[1].tofile(str(d / f"z_{z:+.2f}.jpg"))
        (d / "答案.txt").write_text(f"真实焦面 z = {z0:+.3f}\n", encoding="utf-8")
        self.ed_sw.setText(str(d))
        self.say(f"已生成 17 张练习图到 {d}（答案在 答案.txt），点“分析”。", "ok")
        self.sweep()

    def sweep(self):
        d = Path(self.ed_sw.text())
        C.remember("focus/sweep", str(d))
        pts = []
        files = [p for p in sorted(d.glob("*")) if p.suffix.lower() in IMG_EXT and z_of(p.name) is not None] if d.is_dir() else []
        if not files:
            self.lb_sw.setText("这个文件夹里没有文件名带 z 值的图片。")
            return
        mask = None
        for p in files:
            g = read_gray(p)
            if g is None:
                continue
            if mask is None or mask.shape != g.shape:
                mask = element_mask(g)
            pts.append((z_of(p.name), sharpness(g, mask), p.name))
        z = [a for a, _, _ in pts]; s = [b for _, b, _ in pts]
        zp, how = fit_peak(z, s)
        f = self.fig_sw; f.clear(); ax = f.add_subplot(111)
        o = np.argsort(z)
        ax.plot(np.array(z)[o], np.array(s)[o], "-o", color=T.PRIMARY)
        if zp is not None:
            ax.axvline(zp, color=T.SUCCESS, ls="--")
            ax.set_title(f"最佳 Z ≈ {zp:.3f}（{how}）", fontsize=10)
        ax.set_xlabel("Z"); ax.set_ylabel("清晰度")
        self.cv_sw.draw()
        self.lb_sw.setText(f"{len(pts)} 张图。最佳 Z ≈ <b>{zp:.3f}</b>，{how}。"
                           "把焦面相机移到这个高度；焦后 / 焦前相机按设计间距对称放在两边。")

    # ------------------------------------------------ 整盘
    def _build_tray(self):
        w = QWidget(); v = QVBoxLayout(w)
        h = QHBoxLayout()
        h.addWidget(QLabel("原图文件夹（pre_fusion_images 或示例整盘）"))
        self.ed_tr = QLineEdit(C.remember("focus/tray", default=str(self.folder0))); h.addWidget(self.ed_tr, 1)
        h.addWidget(C.button("选择…", lambda: self._pick(self.ed_tr), "folder-open"))
        self.cb_surf = QComboBox(); self.cb_surf.addItems(["上表面", "下表面"]); h.addWidget(self.cb_surf)
        self.btn_tr = C.button("分析", self.tray, "chart-bar", primary=True); h.addWidget(self.btn_tr)
        v.addLayout(h)
        self.lb_tr = QLabel(""); self.lb_tr.setWordWrap(True); v.addWidget(self.lb_tr)
        self.cv_tr, self.fig_tr = C.mpl_canvas(10, 4.8); v.addWidget(self.cv_tr, 1)
        self.tabs.addTab(w, "整盘清晰度")

    def tray(self):
        d = Path(self.ed_tr.text())
        if (d / "融合结果" / "pre_fusion_images").is_dir():
            d = d / "融合结果" / "pre_fusion_images"
        C.remember("focus/tray", self.ed_tr.text())
        self.btn_tr.setEnabled(False)
        self.wk = TrayWorker(d, self.cb_surf.currentIndex() + 1)
        self.wk.prog.connect(lambda i, n: self.say(f"计算中 {i}/{n}…"))
        self.wk.done.connect(self._tray_done)
        self.wk.start()

    def _tray_done(self, res: dict):
        self.btn_tr.setEnabled(True)
        if not res:
            self.say("没有找到 pos<孔>_surface<面>_<焦后/焦面/焦前>.jpg 原图。", "warn")
            return
        grid = C.hole_grid()
        f = self.fig_tr; f.clear()
        msgs = []
        for i, c in enumerate(C.CAMS):
            a = np.full((12, 12), np.nan)
            vals = np.array([r[c] for r in res.values()])
            med = np.median(vals)
            for pos, r in res.items():
                a[grid[pos]] = r[c] / med
            ax = f.add_subplot(1, 4, i + 1)
            im = ax.imshow(a, cmap="RdYlGn", vmin=0.6, vmax=1.4)
            ax.set_title(f"{c}（相对中位数）", fontsize=9); ax.set_xticks([]); ax.set_yticks([])
            ax.axvline(5.5, color="white", lw=3)
            low = [p for p, r in res.items() if r[c] < 0.7 * med]
            if low:
                msgs.append(f"{c}：{len(low)} 个孔明显偏糊（<70%）：{', '.join(map(str, sorted(low)[:12]))}{' …' if len(low) > 12 else ''}")
            # 倾斜：清晰度对 (行, 列) 线性回归
            rc = np.array([grid[p] for p in res]); y = np.array([res[p][c] / med for p in res])
            A = np.c_[rc, np.ones(len(rc))]
            (kr, kc, _), *_ = np.linalg.lstsq(A, y, rcond=None)
            if max(abs(kr), abs(kc)) * 11 > 0.3:
                side = ("上下" if abs(kr) > abs(kc) else "左右")
                msgs.append(f"{c}：清晰度沿{side}方向有明显梯度（两端差 {max(abs(kr), abs(kc)) * 11 * 100:.0f}%），托盘或相机可能倾斜")
        f.colorbar(im, ax=f.axes[-1], fraction=0.046)
        ax = f.add_subplot(1, 4, 4)
        best = np.full((12, 12), np.nan)
        for pos, r in res.items():
            best[grid[pos]] = int(np.argmax([r[c] / np.median([q[c] for q in res.values()]) for c in C.CAMS]))
        from matplotlib.colors import ListedColormap
        ax.imshow(best, cmap=ListedColormap(["#5B8FF9", "#5AD8A6", "#F6BD16"]), vmin=-0.5, vmax=2.5)
        ax.set_title("相对最清楚的相机\n蓝 焦后 / 绿 焦面 / 黄 焦前", fontsize=9); ax.set_xticks([]); ax.set_yticks([])
        ax.axvline(5.5, color="white", lw=3)
        self.cv_tr.draw()
        self.lb_tr.setText(f"{len(res)} 个孔。" + ("<br>".join(msgs) if msgs else "各孔清晰度均匀，没有明显离焦或倾斜。"))
        self.say("完成。三台相机对焦在元件不同深度，只比较同一台相机在不同孔之间的差异。", "ok")

    def _pick(self, ed: QLineEdit):
        d = C.ask_dir(self, "选择文件夹", "focus/pick", Path(ed.text() or "."))
        if d:
            ed.setText(str(d))


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--folder")
    a, _ = ap.parse_known_args()
    C.run_tool(lambda: FocusTool(a.folder))


if __name__ == "__main__":
    main()
