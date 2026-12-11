# -*- coding: utf-8 -*-
"""LabelMe 标注 → YOLO 训练集（2026-12-10）。

    python -m window.tool_labelme2yolo
    python -m window.tool_labelme2yolo --src 标注目录 --out 输出目录 [--tile 1024] [--val 0.2]

  * 读取 LabelMe 的 .json（矩形、多边形、圆、线都转成外接框），图片按 json 里的 imagePath 找；
  * 类别映射：点子→splash(0)、划痕→scratch(1)、崩边→chipping(2)，与检测模型一致；
    印记 / 脏污 / 其它 默认跳过（可选“作为额外类别”）；英文标签 splash/scratch/chipping 也认；
  * 可选切片：大图切成 1024×1024（重叠 20%），与检测时的 SAHI 切片一致，小缺陷不会被缩没；
    被切开的框保留在切片内的部分，剩下不到原框 30% 的丢掉；
  * 按图片（不是按切片）随机分训练 / 验证，避免同一张图的切片同时出现在两边；
  * 输出 images/{train,val}、labels/{train,val}、data.yaml、转换报告.txt。
提醒：训练用的数据不要和验收测试集（9.21 / 9.29 / OK174）混在一起。
"""
from __future__ import annotations

import json
import random
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BASE_CLASSES = ["splash", "scratch", "chipping"]
LABEL_MAP = {"点子": "splash", "点": "splash", "splash": "splash", "划痕": "scratch", "scratch": "scratch",
             "崩边": "chipping", "chipping": "chipping"}
EXTRA = {"印记": "mark", "脏污": "dirt", "其它": "other", "其他": "other"}
MIN_KEEP = 0.3


@dataclass
class Report:
    images: int = 0
    boxes: Counter = field(default_factory=Counter)
    skipped_labels: Counter = field(default_factory=Counter)
    missing_images: List[str] = field(default_factory=list)
    bad_json: List[str] = field(default_factory=list)
    tiles: int = 0
    empty_tiles_kept: int = 0
    split: Dict[str, int] = field(default_factory=dict)

    def text(self, classes: List[str]) -> str:
        L = [f"图片 {self.images} 张，输出 {'切片 ' + str(self.tiles) + ' 张，' if self.tiles else ''}"
             f"训练 {self.split.get('train', 0)} / 验证 {self.split.get('val', 0)}"]
        L.append("框数：" + "，".join(f"{c} {self.boxes.get(c, 0)}" for c in classes))
        if self.skipped_labels:
            L.append("跳过的标签：" + "，".join(f"{k} {v}" for k, v in self.skipped_labels.most_common()))
        if self.missing_images:
            L.append(f"找不到图片的 json {len(self.missing_images)} 个：" + "，".join(self.missing_images[:8]))
        if self.bad_json:
            L.append(f"读不了的 json {len(self.bad_json)} 个：" + "，".join(self.bad_json[:8]))
        return "\n".join(L)


def shape_box(sh: dict) -> Optional[Tuple[float, float, float, float]]:
    pts = np.asarray(sh.get("points") or [], float)
    if pts.ndim != 2 or len(pts) == 0:
        return None
    t = sh.get("shape_type", "polygon")
    if t == "circle" and len(pts) >= 2:
        r = float(np.hypot(*(pts[1] - pts[0])))
        cx, cy = pts[0]
        return cx - r, cy - r, cx + r, cy + r
    if t == "point":
        x, y = pts[0]
        return x - 3, y - 3, x + 3, y + 3
    x0, y0 = pts.min(0); x1, y1 = pts.max(0)
    if x1 - x0 < 1:
        x0, x1 = x0 - 1, x1 + 1
    if y1 - y0 < 1:
        y0, y1 = y0 - 1, y1 + 1
    return float(x0), float(y0), float(x1), float(y1)


def class_of(label: str, extra: bool, classes: List[str]) -> Optional[int]:
    lb = (label or "").strip()
    name = LABEL_MAP.get(lb) or LABEL_MAP.get(lb.lower())
    if name is None and extra:
        name = EXTRA.get(lb)
        if name and name not in classes:
            classes.append(name)
    return classes.index(name) if name in classes else None


def find_image(js: Path, d: dict) -> Optional[Path]:
    ip = d.get("imagePath") or ""
    for c in (js.parent / ip, js.parent / Path(ip).name):
        if ip and c.exists():
            return c
    for ext in (".jpg", ".jpeg", ".png", ".bmp", ".tif"):
        c = js.with_suffix(ext)
        if c.exists():
            return c
    return None


def read_img(p: Path) -> Optional[np.ndarray]:
    try:
        return cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
    except Exception:
        return None


def tiles(w: int, h: int, size: int, overlap: float) -> List[Tuple[int, int]]:
    def starts(n):
        if n <= size:
            return [0]
        step = max(1, int(size * (1 - overlap)))
        s = list(range(0, n - size + 1, step))
        if s[-1] != n - size:
            s.append(n - size)
        return s
    return [(x, y) for y in starts(h) for x in starts(w)]


def yolo_lines(boxes, ox, oy, tw, th) -> List[str]:
    out = []
    for c, (x0, y0, x1, y1) in boxes:
        a0, b0 = max(x0, ox), max(y0, oy)
        a1, b1 = min(x1, ox + tw), min(y1, oy + th)
        if a1 <= a0 or b1 <= b0:
            continue
        if (a1 - a0) * (b1 - b0) < MIN_KEEP * (x1 - x0) * (y1 - y0):
            continue
        cx, cy = ((a0 + a1) / 2 - ox) / tw, ((b0 + b1) / 2 - oy) / th
        out.append(f"{c} {cx:.6f} {cy:.6f} {(a1 - a0) / tw:.6f} {(b1 - b0) / th:.6f}")
    return out


def _write(img, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imencode(path.suffix or ".jpg", img)[1].tofile(str(path))


def convert(src: Path, out: Path, tile: int = 0, overlap: float = 0.2, val: float = 0.2, extra: bool = False,
            keep_empty: float = 0.1, seed: int = 0, progress=None) -> Report:
    src, out = Path(src), Path(out)
    classes = list(BASE_CLASSES)
    rep = Report()
    items = []
    for js in sorted(src.rglob("*.json")):
        try:
            d = json.loads(js.read_text(encoding="utf-8"))
            if "shapes" not in d:
                continue
        except Exception:
            rep.bad_json.append(js.name)
            continue
        img = find_image(js, d)
        if img is None:
            rep.missing_images.append(js.name)
            continue
        boxes = []
        for sh in d["shapes"]:
            c = class_of(sh.get("label", ""), extra, classes)
            b = shape_box(sh)
            if c is None or b is None:
                rep.skipped_labels[sh.get("label", "") or "(空)"] += 1
                continue
            boxes.append((c, b))
        items.append((js, img, boxes))
    rng = random.Random(seed)
    order = list(range(len(items)))
    rng.shuffle(order)
    n_val = int(round(len(items) * val)) if len(items) > 1 else 0
    val_set = set(order[:n_val])
    for i, (js, imgp, boxes) in enumerate(items):
        if progress:
            progress(i + 1, len(items))
        img = read_img(imgp)
        if img is None:
            rep.missing_images.append(js.name)
            continue
        H, W = img.shape[:2]
        sp = "val" if i in val_set else "train"
        stem = f"{imgp.parent.name}_{imgp.stem}" if imgp.parent != src else imgp.stem
        boxes = [(c, (max(0, x0), max(0, y0), min(W, x1), min(H, y1))) for c, (x0, y0, x1, y1) in boxes]
        for c, _ in boxes:
            rep.boxes[classes[c]] += 1
        rep.images += 1
        if tile and max(W, H) > tile:
            for (ox, oy) in tiles(W, H, tile, overlap):
                tw, th = min(tile, W), min(tile, H)
                lines = yolo_lines(boxes, ox, oy, tw, th)
                if not lines and rng.random() > keep_empty:
                    continue
                if not lines:
                    rep.empty_tiles_kept += 1
                name = f"{stem}_x{ox}_y{oy}"
                _write(img[oy:oy + th, ox:ox + tw], out / "images" / sp / f"{name}.jpg")
                (out / "labels" / sp).mkdir(parents=True, exist_ok=True)
                (out / "labels" / sp / f"{name}.txt").write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
                rep.tiles += 1
                rep.split[sp] = rep.split.get(sp, 0) + 1
        else:
            _write(img, out / "images" / sp / f"{stem}.jpg")
            (out / "labels" / sp).mkdir(parents=True, exist_ok=True)
            lines = yolo_lines(boxes, 0, 0, W, H)
            (out / "labels" / sp / f"{stem}.txt").write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
            rep.split[sp] = rep.split.get(sp, 0) + 1
    out.mkdir(parents=True, exist_ok=True)
    (out / "data.yaml").write_text(
        f"# 由 LabelMe→YOLO 转换工具生成\npath: {out.as_posix()}\ntrain: images/train\nval: images/val\n"
        f"nc: {len(classes)}\nnames: [{', '.join(classes)}]\n", encoding="utf-8")
    (out / "转换报告.txt").write_text(rep.text(classes) + "\n", encoding="utf-8")
    rep.classes = classes   # type: ignore[attr-defined]
    return rep


def _window():
    from PyQt5.QtWidgets import (QCheckBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QSpinBox,
                                 QTextBrowser)
    from window import tool_common as C

    class L2Y(C.ToolWindow):
        def __init__(self):
            super().__init__("LabelMe → YOLO 转换", "把 LabelMe 标好的 json 转成 YOLO 训练集：点子 / 划痕 / 崩边 对应模型的 3 个类别，"
                             "大图可按检测时的方式切成 1024 小图。提醒：训练数据不要和验收测试集混在一起。",
                             design=(1000, 760), min_size=(720, 520))
            f = QFormLayout()
            self.ed_src = QLineEdit(C.remember("l2y/src", default="")); self.ed_out = QLineEdit(C.remember("l2y/out", default=""))
            for ed, key, t in ((self.ed_src, "l2y/src", "选择 LabelMe 标注目录"), (self.ed_out, "l2y/out", "选择输出目录")):
                h = QHBoxLayout(); h.addWidget(ed, 1)
                h.addWidget(C.button("选择…", lambda _=False, e=ed, k=key, tt=t: self._pick(e, k, tt), "folder-open"))
                f.addRow("标注目录" if ed is self.ed_src else "输出目录", h)
            self.cb_tile = QCheckBox("切成 1024×1024 小图（重叠 20%，与检测一致；推荐）"); self.cb_tile.setChecked(True)
            self.sp_val = QDoubleSpinBox(); self.sp_val.setRange(0, 0.5); self.sp_val.setSingleStep(0.05); self.sp_val.setValue(0.2)
            self.cb_extra = QCheckBox("印记 / 脏污 / 其它 也作为类别（默认跳过）")
            self.sp_seed = QSpinBox(); self.sp_seed.setRange(0, 9999)
            f.addRow("", self.cb_tile); f.addRow("验证集比例", self.sp_val); f.addRow("", self.cb_extra); f.addRow("随机种子", self.sp_seed)
            self.body.addLayout(f)
            h = QHBoxLayout(); h.addWidget(C.button("开始转换", self.run, "transform", primary=True))
            h.addWidget(C.button("打开输出目录", lambda: C.open_path(self.ed_out.text()), "folder")); h.addStretch(1)
            self.body.addLayout(h)
            self.tb = QTextBrowser(); self.body.addWidget(self.tb, 1)

        def _pick(self, ed, key, title):
            d = C.ask_dir(self, title, key, Path(ed.text() or "."))
            if d:
                ed.setText(str(d))
                if ed is self.ed_src and not self.ed_out.text():
                    self.ed_out.setText(str(d.parent / f"{d.name}_yolo"))

        def run(self):
            src, out = Path(self.ed_src.text()), Path(self.ed_out.text())
            if not src.is_dir() or not self.ed_out.text():
                self.say("先选标注目录和输出目录。", "warn"); return
            if out.exists() and any(out.iterdir()):
                from PyQt5.QtWidgets import QMessageBox
                if QMessageBox.question(self, "输出目录不是空的", f"{out} 里已有文件，同名文件会被覆盖。继续？") != QMessageBox.Yes:
                    return
            C.remember("l2y/src", str(src)); C.remember("l2y/out", str(out))
            from PyQt5.QtWidgets import QApplication
            def prog(i, n):
                self.say(f"转换中 {i}/{n}…"); QApplication.processEvents()
            rep = convert(src, out, 1024 if self.cb_tile.isChecked() else 0, 0.2, self.sp_val.value(),
                          self.cb_extra.isChecked(), seed=self.sp_seed.value(), progress=prog)
            self.tb.setPlainText(rep.text(rep.classes) + f"\n\n输出：{out}\n训练命令示例：\n  yolo detect train data=\"{out / 'data.yaml'}\" "
                                 "model=yolov8s.pt imgsz=1024 epochs=100")
            self.say("完成。" if rep.images else "没有找到可用的 LabelMe json。", "ok" if rep.images else "warn")

    return L2Y()


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--src"); ap.add_argument("--out"); ap.add_argument("--tile", type=int, default=0)
    ap.add_argument("--val", type=float, default=0.2); ap.add_argument("--extra", action="store_true")
    a, _ = ap.parse_known_args()
    if a.src and a.out:
        r = convert(Path(a.src), Path(a.out), a.tile, 0.2, a.val, a.extra)
        print(r.text(r.classes))
        return
    from window import tool_common as C
    C.run_tool(_window)


if __name__ == "__main__":
    main()
