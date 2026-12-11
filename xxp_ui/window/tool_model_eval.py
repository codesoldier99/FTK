# -*- coding: utf-8 -*-
"""模型评估与阈值扫描（2026-12-10）。

    python -m window.tool_model_eval
    python -m window.tool_model_eval --gt 标注目录 --model best.pt [--out 结果目录]

真值：LabelMe 标注目录（*.json + 图片），或 YOLO 数据集（images/ + labels/，可以是 LabelMe→YOLO 的输出）。
推理：与检测程序相同的 SAHI 切片（1024 / 重叠 0.2 / NMS 0.9），先用低阈值 0.05 跑一遍并缓存，
      之后改阈值、IoU 都是瞬间出结果。
输出：每类在各阈值下的 查准率 P / 查全率 R / F1 曲线、整图级（有没有缺陷）漏检与误报、推荐阈值；
      可导出 CSV 和图。
说明：这是“框对不对”的评估，不含分区微米规则（规则效果用“判定规则试算器”看）。
      评估用的图片不要拿去训练；验收测试集只用来评估。
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from window.tool_labelme2yolo import BASE_CLASSES, class_of, find_image, shape_box  # noqa: E402

LOW_CONF = 0.05
THRS = [round(float(x), 2) for x in np.arange(0.05, 0.951, 0.05)]
IMG_EXT = (".jpg", ".jpeg", ".png", ".bmp", ".tif")

Box = Tuple[int, float, float, float, float]            # cls, x0, y0, x1, y1
Pred = Tuple[int, float, float, float, float, float]    # cls, x0, y0, x1, y1, score


# ---------------------------------------------------------------- 真值
def load_gt(src: Path) -> Dict[str, Tuple[Path, List[Box]]]:
    """返回 {图片键: (图片路径, 框列表)}。"""
    src = Path(src)
    out: Dict[str, Tuple[Path, List[Box]]] = {}
    lab = src / "labels"
    if lab.is_dir() and (src / "images").is_dir():                 # YOLO 数据集
        import cv2
        for img in sorted((src / "images").rglob("*")):
            if img.suffix.lower() not in IMG_EXT:
                continue
            rel = img.relative_to(src / "images")
            txt = lab / rel.with_suffix(".txt")
            im = cv2.imdecode(np.fromfile(str(img), np.uint8), cv2.IMREAD_GRAYSCALE)
            if im is None:
                continue
            H, W = im.shape
            boxes = []
            if txt.exists():
                for line in txt.read_text(encoding="utf-8").splitlines():
                    p = line.split()
                    if len(p) >= 5:
                        c, cx, cy, w, h = int(p[0]), *map(float, p[1:5])
                        boxes.append((c, (cx - w / 2) * W, (cy - h / 2) * H, (cx + w / 2) * W, (cy + h / 2) * H))
            out[rel.as_posix()] = (img, boxes)
        return out
    classes = list(BASE_CLASSES)
    for js in sorted(src.rglob("*.json")):                          # LabelMe
        try:
            d = json.loads(js.read_text(encoding="utf-8"))
        except Exception:
            continue
        if "shapes" not in d:
            continue
        img = find_image(js, d)
        if img is None:
            continue
        boxes = []
        for sh in d["shapes"]:
            c = class_of(sh.get("label", ""), False, classes)
            b = shape_box(sh)
            if c is not None and b is not None:
                boxes.append((c, *b))
        out[img.relative_to(src).as_posix()] = (img, boxes)
    # 没有 json 的图片当作“无缺陷”图一起评估（误报）
    for img in sorted(src.rglob("*")):
        if img.suffix.lower() in IMG_EXT and not img.with_suffix(".json").exists() and "images" not in img.parts:
            out.setdefault(img.relative_to(src).as_posix(), (img, []))
    return out


# ---------------------------------------------------------------- 推理（带缓存）
def _cache_key(model: Path, img: Path) -> str:
    s = f"{model.resolve()}|{model.stat().st_mtime}|{img.resolve()}|{img.stat().st_mtime}|{LOW_CONF}"
    return hashlib.md5(s.encode("utf-8")).hexdigest()


def load_model(model_path: Path):
    import torch
    from sahi import AutoDetectionModel
    return AutoDetectionModel.from_pretrained(model_type="ultralytics", model_path=str(model_path),
                                              confidence_threshold=LOW_CONF,
                                              device="cuda:0" if torch.cuda.is_available() else "cpu")


def predict(model, img_path: Path) -> List[Pred]:
    import cv2
    from sahi.predict import get_sliced_prediction
    bgr = cv2.imdecode(np.fromfile(str(img_path), np.uint8), cv2.IMREAD_COLOR)
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    r = get_sliced_prediction(image=rgb, detection_model=model, slice_height=1024, slice_width=1024,
                              overlap_height_ratio=0.2, overlap_width_ratio=0.2, perform_standard_pred=True,
                              postprocess_type="NMS", postprocess_match_threshold=0.9, postprocess_match_metric="IOU",
                              verbose=0)
    names = {n: i for i, n in enumerate(BASE_CLASSES)}
    out = []
    for d in r.object_prediction_list:
        c = names.get(d.category.name, d.category.id)
        out.append((int(c), float(d.bbox.minx), float(d.bbox.miny), float(d.bbox.maxx), float(d.bbox.maxy), float(d.score.value)))
    return out


def run_predictions(gt: dict, model_path: Path, cache_file: Path, progress=None, stop=lambda: False) -> Dict[str, List[Pred]]:
    cache = {}
    if cache_file.exists():
        try:
            cache = json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            cache = {}
    model = None
    preds: Dict[str, List[Pred]] = {}
    keys = list(gt)
    for i, k in enumerate(keys):
        if stop():
            break
        img = gt[k][0]
        ck = _cache_key(model_path, img)
        if ck in cache:
            preds[k] = [tuple(p) for p in cache[ck]]
        else:
            if model is None:
                if progress:
                    progress(i, len(keys), "加载模型…")
                model = load_model(model_path)
            preds[k] = predict(model, img)
            cache[ck] = preds[k]
            if i % 10 == 0:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(json.dumps(cache), encoding="utf-8")
        if progress:
            progress(i + 1, len(keys), img.name)
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(cache), encoding="utf-8")
    return preds


# ---------------------------------------------------------------- 指标
def iou(a, b) -> float:
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0.0


def match_counts(gt_boxes: List[Box], preds: List[Pred], thr: float, iou_thr: float, nc: int,
                 class_agnostic: bool = False) -> np.ndarray:
    """返回 nc×3 的 [TP, FP, FN]（贪心按分数匹配）。"""
    out = np.zeros((nc, 3), int)
    P = sorted([p for p in preds if p[5] >= thr], key=lambda p: -p[5])
    used = [False] * len(gt_boxes)
    for p in P:
        best, bj = 0.0, -1
        for j, g in enumerate(gt_boxes):
            if used[j] or (not class_agnostic and g[0] != p[0]):
                continue
            v = iou(p[1:5], g[1:5])
            if v > best:
                best, bj = v, j
        if bj >= 0 and best >= iou_thr:
            used[bj] = True
            out[min(gt_boxes[bj][0], nc - 1), 0] += 1
        else:
            out[min(p[0], nc - 1), 1] += 1
    for j, g in enumerate(gt_boxes):
        if not used[j]:
            out[min(g[0], nc - 1), 2] += 1
    return out


def sweep(gt: dict, preds: dict, iou_thr: float = 0.3, thrs=THRS, nc: int = 3) -> dict:
    """各阈值下每类 P/R/F1 和整图级指标。"""
    res = {"thr": list(thrs), "cls": {c: {"P": [], "R": [], "F1": [], "TP": [], "FP": [], "FN": []} for c in range(nc + 1)},
           "img": {"miss": [], "false": [], "n_def": 0, "n_clean": 0}}
    has_def = {k: len(v[1]) > 0 for k, v in gt.items() if k in preds}
    res["img"]["n_def"] = sum(has_def.values())
    res["img"]["n_clean"] = len(has_def) - res["img"]["n_def"]
    for t in thrs:
        tot = np.zeros((nc, 3), int)
        miss = false = 0
        for k, (_, g) in gt.items():
            if k not in preds:
                continue
            tot += match_counts(g, preds[k], t, iou_thr, nc)
            anyp = any(p[5] >= t for p in preds[k])
            if has_def[k] and not anyp:
                miss += 1
            if not has_def[k] and anyp:
                false += 1
        rows = list(tot) + [tot.sum(0)]
        for c, (tp, fp, fn) in enumerate(rows):
            P = tp / (tp + fp) if tp + fp else float("nan")
            R = tp / (tp + fn) if tp + fn else float("nan")
            F = 2 * P * R / (P + R) if P == P and R == R and P + R > 0 else float("nan")
            d = res["cls"][c]
            for key, v in (("P", P), ("R", R), ("F1", F), ("TP", int(tp)), ("FP", int(fp)), ("FN", int(fn))):
                d[key].append(v)
        res["img"]["miss"].append(miss)
        res["img"]["false"].append(false)
    return res


def recommend(res: dict, max_miss_rate: Optional[float] = None) -> Tuple[float, str]:
    """推荐阈值：默认取总体 F1 最大；若给了整图漏检率上限，取满足上限的最大阈值（漏检优先）。"""
    thr = res["thr"]
    if max_miss_rate is not None and res["img"]["n_def"]:
        ok = [t for t, m in zip(thr, res["img"]["miss"]) if m / res["img"]["n_def"] <= max_miss_rate]
        if ok:
            t = max(ok)
            return t, f"整图漏检率 ≤ {max_miss_rate * 100:.0f}% 的最高阈值"
        return thr[0], "所有阈值都达不到漏检要求：取最低阈值，并考虑补充训练数据"
    f = np.array(res["cls"][len(res["cls"]) - 1]["F1"], float)
    if np.all(np.isnan(f)):
        return 0.25, "没有可用的标注框：保持默认 0.25"
    i = int(np.nanargmax(f))
    return thr[i], f"总体 F1 最大（{f[i]:.3f}）"


# ---------------------------------------------------------------- 窗口
def _window():
    from PyQt5.QtCore import QThread, pyqtSignal
    from PyQt5.QtWidgets import (QCheckBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QTabWidget,
                                 QVBoxLayout, QWidget)
    from window import theme as T
    from window import tool_common as C

    class Worker(QThread):
        prog = pyqtSignal(int, int, str)
        done = pyqtSignal(object)

        def __init__(self, gt, model, cache):
            super().__init__()
            self.gt, self.model, self.cache, self._stop = gt, model, cache, False

        def run(self):
            try:
                self.done.emit(run_predictions(self.gt, self.model, self.cache, lambda i, n, s: self.prog.emit(i, n, s),
                                               lambda: self._stop))
            except Exception as e:  # noqa: BLE001
                self.done.emit(e)

    class Eval(C.ToolWindow):
        def __init__(self):
            super().__init__("模型评估与阈值扫描", "用人工标注当标准答案，看模型在不同置信度阈值下 查准率 / 查全率 / 漏检 / 误报。"
                             "第一次要跑一遍推理（GPU 每张约 1 秒，CPU 约 5–10 秒），结果缓存，之后改阈值立刻出结果。",
                             design=(1300, 900))
            f = QFormLayout()
            self.ed_gt = QLineEdit(C.remember("eval/gt", default=""))
            self.ed_model = QLineEdit(C.remember("eval/model", default=str(self._default_model())))
            for ed, key, isdir in ((self.ed_gt, "eval/gt", True), (self.ed_model, "eval/model", False)):
                h = QHBoxLayout(); h.addWidget(ed, 1)
                h.addWidget(C.button("选择…", lambda _=False, e=ed, k=key, d=isdir: self._pick(e, k, d), "folder-open"))
                f.addRow("标注目录（LabelMe 或 YOLO）" if isdir else "模型文件（.pt）", h)
            h = QHBoxLayout()
            self.sp_iou = QDoubleSpinBox(); self.sp_iou.setRange(0.05, 0.9); self.sp_iou.setSingleStep(0.05); self.sp_iou.setValue(0.3)
            self.sp_iou.valueChanged.connect(self.refresh)
            self.cb_miss = QCheckBox("漏检优先：整图漏检率不超过"); self.cb_miss.toggled.connect(self.refresh)
            self.sp_miss = QDoubleSpinBox(); self.sp_miss.setRange(0, 50); self.sp_miss.setValue(2); self.sp_miss.setSuffix(" %")
            self.sp_miss.valueChanged.connect(self.refresh)
            h.addWidget(QLabel("框匹配 IoU ≥")); h.addWidget(self.sp_iou); h.addSpacing(20)
            h.addWidget(self.cb_miss); h.addWidget(self.sp_miss); h.addStretch(1)
            f.addRow("评估设置", h)
            self.body.addLayout(f)
            h = QHBoxLayout()
            self.btn = C.button("开始评估", self.run, "player-play", primary=True); h.addWidget(self.btn)
            h.addWidget(C.button("停止", self.stop, "player-stop"))
            h.addWidget(C.button("导出…", self.export, "file-export")); h.addStretch(1)
            self.body.addLayout(h)
            self.lb = QLabel("—"); self.lb.setWordWrap(True); self.body.addWidget(self.lb)
            self.tabs = QTabWidget(); self.body.addWidget(self.tabs, 1)
            self.cv1, self.fig1 = C.mpl_canvas(10, 4.5); self.tabs.addTab(self.cv1, "P / R / F1 曲线")
            self.cv2, self.fig2 = C.mpl_canvas(10, 4.5); self.tabs.addTab(self.cv2, "整图漏检 / 误报")
            self.tbl = C.new_table(); self.tabs.addTab(self.tbl, "数据表")
            self.gt = self.preds = self.res = None

        @staticmethod
        def _default_model() -> Path:
            for n in ("best.pt", "ld_best.pt"):
                p = C.ROOT / "deploy" / "weights" / n
                if p.exists():
                    return p
            return C.ROOT / "deploy" / "weights" / "best.pt"

        def _pick(self, ed, key, isdir):
            if isdir:
                d = C.ask_dir(self, "选择标注目录", key, Path(ed.text() or "."))
            else:
                from PyQt5.QtWidgets import QFileDialog
                f, _ = QFileDialog.getOpenFileName(self, "选择模型", ed.text(), "YOLO 模型 (*.pt)")
                d = Path(f) if f else None
            if d:
                ed.setText(str(d))

        def run(self):
            src, model = Path(self.ed_gt.text()), Path(self.ed_model.text())
            if not src.is_dir() or not model.is_file():
                self.say("先选好标注目录和模型文件（.pt；.engine 只能在工厂机上用）。", "warn"); return
            C.remember("eval/gt", str(src)); C.remember("eval/model", str(model))
            self.gt = load_gt(src)
            if not self.gt:
                self.say("标注目录里没有找到图片 / 标注。", "warn"); return
            nb = sum(len(v[1]) for v in self.gt.values())
            self.say(f"{len(self.gt)} 张图，{nb} 个标注框，开始推理…")
            cache = src / ".aoi_eval_cache" / f"{model.stem}.json"
            self.btn.setEnabled(False)
            self.wk = Worker(self.gt, model, cache)
            self.wk.prog.connect(lambda i, n, s: self.say(f"推理 {i}/{n}  {s}"))
            self.wk.done.connect(self._done)
            self.wk.start()

        def stop(self):
            if getattr(self, "wk", None):
                self.wk._stop = True

        def _done(self, preds):
            self.btn.setEnabled(True)
            if isinstance(preds, Exception):
                self.say(f"推理失败：{preds}", "err"); return
            self.preds = preds
            self.refresh()

        def refresh(self):
            if not self.preds:
                return
            gt = {k: v for k, v in self.gt.items() if k in self.preds}
            self.res = res = sweep(gt, self.preds, self.sp_iou.value())
            t, why = recommend(res, self.sp_miss.value() / 100 if self.cb_miss.isChecked() else None)
            i = res["thr"].index(t); a = res["cls"][3]
            nd, ncl = res["img"]["n_def"], res["img"]["n_clean"]
            self.lb.setText(
                f"<b>推荐阈值 {t:.2f}</b>（{why}）。该阈值下：查准率 {a['P'][i] * 100:.1f}%，查全率 {a['R'][i] * 100:.1f}%；"
                f"有缺陷的 {nd} 张图漏检 {res['img']['miss'][i]} 张，无缺陷的 {ncl} 张图误报 {res['img']['false'][i]} 张。"
                f"　当前检测程序用的是 0.25。<br><span style='color:{T.TEXT_MUTED}'>只评估了 {len(gt)} 张图，"
                "样本少时结论不稳；改阈值前用“判定规则试算器”看对整盘结论的影响。</span>")
            names = BASE_CLASSES + ["总体"]
            cols = ["#5B8FF9", "#5AD8A6", "#F6BD16", "#333333"]
            f = self.fig1; f.clear()
            for j, key in enumerate(("P", "R", "F1")):
                ax = f.add_subplot(1, 3, j + 1)
                for c in range(4):
                    ax.plot(res["thr"], res["cls"][c][key], "-", color=cols[c], lw=2.2 if c == 3 else 1.2, label=names[c])
                ax.axvline(t, color=T.SUCCESS, ls="--"); ax.axvline(0.25, color="#999", ls=":")
                ax.set_title({"P": "查准率 P", "R": "查全率 R", "F1": "F1"}[key], fontsize=10)
                ax.set_ylim(0, 1.02); ax.set_xlabel("置信度阈值", fontsize=8); ax.tick_params(labelsize=7)
                if j == 0:
                    ax.legend(fontsize=7)
            self.cv1.draw()
            f = self.fig2; f.clear(); ax = f.add_subplot(111)
            if nd:
                ax.plot(res["thr"], np.array(res["img"]["miss"]) / nd * 100, "-o", ms=3, color=T.DANGER, label=f"漏检率（{nd} 张有缺陷）")
            if ncl:
                ax.plot(res["thr"], np.array(res["img"]["false"]) / ncl * 100, "-o", ms=3, color=T.WARNING, label=f"误报率（{ncl} 张无缺陷）")
            ax.axvline(t, color=T.SUCCESS, ls="--"); ax.axvline(0.25, color="#999", ls=":")
            ax.set_xlabel("置信度阈值"); ax.set_ylabel("%"); ax.legend()
            self.cv2.draw()
            rows = []
            for k, th in enumerate(res["thr"]):
                r = [f"{th:.2f}"]
                for c in range(4):
                    d = res["cls"][c]
                    r += [f"{d['P'][k]:.3f}", f"{d['R'][k]:.3f}"]
                rows.append(r + [res["img"]["miss"][k], res["img"]["false"][k]])
            C.fill_table(self.tbl, ["阈值"] + [f"{n} {m}" for n in names for m in ("P", "R")] + ["整图漏检", "整图误报"], rows)
            self._rows = rows
            self.say("完成。", "ok")

        def export(self):
            if not self.res:
                return
            d = C.ask_dir(self, "导出到", "eval/export", Path(self.ed_gt.text()))
            if not d:
                return
            names = BASE_CLASSES + ["总体"]
            C.write_csv(d / "阈值扫描.csv", ["阈值"] + [f"{n} {m}" for n in names for m in ("P", "R")] + ["整图漏检", "整图误报"], self._rows)
            self.fig1.savefig(d / "PR曲线.png", dpi=150); self.fig2.savefig(d / "漏检误报.png", dpi=150)
            self.say(f"已导出到 {d}", "ok"); C.open_path(d)

    return Eval()


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--gt"); ap.add_argument("--model"); ap.add_argument("--iou", type=float, default=0.3)
    a, _ = ap.parse_known_args()
    if a.gt and a.model:
        gt = load_gt(Path(a.gt))
        preds = run_predictions(gt, Path(a.model), Path(a.gt) / ".aoi_eval_cache" / f"{Path(a.model).stem}.json",
                                lambda i, n, s: print(f"\r{i}/{n}", end=""))
        res = sweep(gt, preds, a.iou)
        t, why = recommend(res)
        i = res["thr"].index(t)
        print(f"\n推荐阈值 {t}（{why}）P={res['cls'][3]['P'][i]:.3f} R={res['cls'][3]['R'][i]:.3f}")
        return
    from window import tool_common as C
    C.run_tool(_window)


if __name__ == "__main__":
    main()
