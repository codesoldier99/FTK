# -*- coding: utf-8 -*-
"""OK 片复核：v31 低置信度预筛 + 复核记录读写（界面无关，可单独命令行使用）。

预筛与实验室 v31 流水线一致：2048 图切 1024 块（重叠 20%）→ YOLO11m v31 → 类别内 NMS(0.5)
→ 圆形 ROI（框中心在 (1024,1024) 半径 1024 内）→ 面积 ≥ 9 px²；默认 conf ≥ 0.10。
每张图一个 JSON，镜像存放：<预筛目录>/<相对路径>.json，可断点续跑。

命令行（整批预筛，可在后台先跑好）：
  python -m window.ok_review_engine --root <图像根目录> --out <预筛目录> --plane 焦面
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Dict, List, Optional

import cv2
import numpy as np

XXP_ROOT = Path(__file__).resolve().parents[1]
CLS_NAMES = {0: "麻点", 1: "崩边", 2: "划痕"}
TILE, OVL = 1024, 0.2
ROI = (1024.0, 1024.0, 1024.0)
AREA_GATE = 9.0
IMG_EXT = {".bmp", ".jpg", ".jpeg", ".png", ".tif", ".tiff"}
SPOT_CHECK_PCT = 10  # 预筛无框的图，按固定哈希抽 10% 进入待审队列

# 框级结论（快捷键 1–9）
BOX_LABELS = [
    ("defect_pit", "真缺陷·麻点"),
    ("defect_chip", "真缺陷·崩边"),
    ("defect_scratch", "真缺陷·划痕"),
    ("dust", "脏污/灰尘"),
    ("fiber", "纤维/擦拭痕"),
    ("blur", "离焦光斑"),
    ("edge", "边缘结构"),
    ("fp_other", "其他误报"),
    ("unsure", "看不清→物理复核"),
]
BOX_LABEL_CN = dict(BOX_LABELS)
DEFECT_KEYS = {"defect_pit": 0, "defect_chip": 1, "defect_scratch": 2}  # → YOLO 类别

# 片级结论
VERDICTS = [
    ("clean", "合格·可作负样本"),
    ("defect", "有真缺陷·剔除"),
    ("recheck", "需物理复核"),
    ("bad_image", "图像异常"),
]
VERDICT_CN = dict(VERDICTS)

# 框级确认等级（外测真值用）
CERTS = [("phys", "物理确认"), ("image", "图像确定"), ("doubt", "存疑")]
CERT_CN = dict(CERTS)
SRC_CN = {"gt": "真值", "model": "模型", "cand": "候选", "manual": "人工"}


# ---------------------------------------------------------------- 文件与路径
def imread_any(path, gray: bool = False):
    flag = cv2.IMREAD_GRAYSCALE if gray else cv2.IMREAD_COLOR
    img = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), flag)
    if img is None:
        raise IOError(f"无法读取图像: {path}")
    return img


def _stem_key(p: Path):
    try:
        return (str(p.parent), int(p.stem), "")
    except ValueError:
        nums = re.findall(r"\d+", p.stem)
        return (str(p.parent), int(nums[0]) if nums else 10 ** 9, p.stem)


def list_images(root, plane: Optional[str] = None) -> List[Path]:
    """root 下所有图像；plane 非空时只取目录名或文件名含该焦面字样的图。"""
    root = Path(root)
    out = []
    for dp, dn, fn in os.walk(root):
        dn.sort()
        for f in fn:
            p = Path(dp) / f
            if p.suffix.lower() not in IMG_EXT:
                continue
            if plane and Path(dp).name != plane and plane not in p.stem:
                continue
            out.append(p)
    return sorted(out, key=_stem_key)


def rel_of(root, path) -> str:
    return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()


def cache_path(out_dir, rel: str) -> Path:
    return Path(out_dir) / (rel + ".json")


def sibling_planes(img_path) -> Dict[str, Path]:
    """同一片同一面的 焦前/焦面/焦后 三张图（存在才返回）。
    兼容两种命名：OK 池（目录 焦面/n.bmp，焦后 n+1、焦前 n+2）与整盘（posX_surfaceY_焦面.jpg）。"""
    p = Path(img_path)
    out = {"焦面": p}
    if "焦面" in p.stem:
        for pl in ("焦前", "焦后"):
            q = p.with_name(p.name.replace("焦面", pl))
            if q.exists():
                out[pl] = q
    elif p.parent.name == "焦面":
        try:
            n = int(p.stem)
            for pl, k in (("焦后", 1), ("焦前", 2)):
                q = p.parent.parent / pl / f"{n + k}{p.suffix}"
                if q.exists():
                    out[pl] = q
        except ValueError:
            pass
    return out


def find_weights(extra: Optional[str] = None) -> Path:
    """预筛模型：手动指定 > AOI_DET_WEIGHTS > v31（训练输出目录 / 安装包里的 weights/v31_best.pt）
    > 检测程序当前模型 XXP_MODEL_PATH > deploy/weights/best.pt。
    后两者和 v31 类别顺序相同（0 splash / 1 chipping / 2 scratch），找不到 v31 时也能出框。"""
    cands = [extra, os.environ.get("AOI_DET_WEIGHTS")]
    ups = [XXP_ROOT, XXP_ROOT.parent] + list(XXP_ROOT.parents)[1:4] + [Path(r"D:\FTK"), Path(r"E:\FTK")]
    cands.append(str(XXP_ROOT / "weights" / "v31_best.pt"))
    for up in ups:
        cands.append(str(up / "光学表面瑕疵检测_runs" / "yolo11m_defect_v31_tile" / "weights" / "best.pt"))
    mp = (os.environ.get("XXP_MODEL_PATH") or "").strip()
    if mp:
        cands.append(mp if Path(mp).is_absolute() else str(XXP_ROOT / mp))
    cands.append(str(XXP_ROOT / "deploy" / "weights" / "best.pt"))
    for c in cands:
        if c and Path(c).is_file() and Path(c).suffix == ".pt":
            return Path(c)
    raise FileNotFoundError("找不到预筛模型（v31 best.pt 或 deploy/weights/best.pt）；可在页面上手动选择，或设置环境变量 AOI_DET_WEIGHTS")


def in_spot_check(rel: str, pct: int = SPOT_CHECK_PCT) -> bool:
    return int(hashlib.md5(rel.encode("utf-8")).hexdigest(), 16) % 100 < pct


# ---------------------------------------------------------------- 预筛
def _tiles_for(L, tile=TILE, ovl=OVL):
    if L <= tile:
        return [0]
    step = int(tile * (1 - ovl))
    xs = list(range(0, L - tile + 1, step))
    if xs[-1] != L - tile:
        xs.append(L - tile)
    return xs


class Prescreener:
    """v31 切图检测（低置信度），结果写成每图一个 JSON。torch/ultralytics 在此处才导入。"""

    def __init__(self, conf: float = 0.10, weights: Optional[str] = None, device=None):
        import torch
        from torchvision.ops import batched_nms
        from ultralytics import YOLO
        self.torch, self.nms = torch, batched_nms
        self.weights = find_weights(weights)
        self.model = YOLO(str(self.weights))
        self.device = device if device is not None else (0 if torch.cuda.is_available() else "cpu")
        self.conf = float(conf)

    def predict(self, img) -> List[dict]:
        torch = self.torch
        H, W = img.shape[:2]
        crops, offs = [], []
        for yy in _tiles_for(H):
            for xx in _tiles_for(W):
                crops.append(img[yy:yy + TILE, xx:xx + TILE]); offs.append((xx, yy))
        rs = self.model.predict(crops, imgsz=1024, conf=min(0.05, self.conf), iou=0.7,
                                device=self.device, verbose=False)
        B, C, K = [], [], []
        for rr, (xx, yy) in zip(rs, offs):
            b = rr.boxes.xyxy.cpu().clone()
            if len(b) == 0:
                continue
            b[:, [0, 2]] += xx; b[:, [1, 3]] += yy
            B.append(b); C.append(rr.boxes.conf.cpu()); K.append(rr.boxes.cls.cpu())
        out = []
        if B:
            B, C, K = torch.cat(B), torch.cat(C), torch.cat(K)
            keep = self.nms(B, C, K.long(), 0.5)
            for b, c, k in zip(B[keep].numpy(), C[keep].numpy(), K[keep].numpy()):
                x1, y1, x2, y2 = [float(v) for v in b]
                if c < self.conf or (x2 - x1) * (y2 - y1) < AREA_GATE:
                    continue
                cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
                if (cx - ROI[0]) ** 2 + (cy - ROI[1]) ** 2 > ROI[2] ** 2:
                    continue
                out.append({"xyxy": [round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)],
                            "conf": round(float(c), 4), "cls": int(k),
                            "cls_name": CLS_NAMES.get(int(k), str(int(k)))})
        out.sort(key=lambda d: -d["conf"])
        return out

    def run_file(self, img_path, json_path) -> dict:
        img = imread_any(img_path)
        boxes = self.predict(img)
        rec = {"image": str(img_path), "model": "yolo11m_defect_v31_tile", "weights": str(self.weights),
               "conf_thr": self.conf, "roi": list(ROI), "tile": TILE, "overlap": OVL,
               "size": [int(img.shape[1]), int(img.shape[0])], "boxes": boxes,
               "max_conf": boxes[0]["conf"] if boxes else 0.0, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
        json_path = Path(json_path)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = json_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, json_path)
        return rec


def load_prescreen(out_dir, rel: str) -> Optional[dict]:
    p = cache_path(out_dir, rel)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


# ---------------------------------------------------------------- 复核记录
class ReviewStore:
    """一个复核人一个 JSON 文件：review_<复核人>.json，每次修改原子写入。"""

    def __init__(self, review_dir, reviewer: str):
        self.reviewer = reviewer.strip() or "未命名"
        self.path = Path(review_dir) / f"review_{self.reviewer}.json"
        self.data = {"reviewer": self.reviewer, "created": time.strftime("%Y-%m-%d %H:%M:%S"), "items": {}}
        if self.path.exists():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:
                bak = self.path.with_suffix(f".corrupt_{int(time.time())}.json")
                self.path.replace(bak)
        self.data.setdefault("items", {})

    def get(self, rel: str) -> dict:
        return self.data["items"].get(rel) or {}

    def put(self, rel: str, rec: dict):
        rec = dict(rec)
        rec["reviewer"] = self.reviewer
        rec["time"] = time.strftime("%Y-%m-%d %H:%M:%S")
        self.data["items"][rel] = rec
        self.save()

    def save(self):
        self.data["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def export_csv(self, out_dir) -> List[Path]:
        import csv
        out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d_%H%M")
        p1 = out_dir / f"{self.reviewer}_片级结论_{ts}.csv"
        p2 = out_dir / f"{self.reviewer}_框级结论_{ts}.csv"
        with open(p1, "w", encoding="utf-8-sig", newline="") as f1, open(p2, "w", encoding="utf-8-sig", newline="") as f2:
            w1, w2 = csv.writer(f1), csv.writer(f2)
            w1.writerow(["图像", "片级结论", "备注", "框数", "真缺陷框数", "复核人", "时间"])
            w2.writerow(["图像", "框编号", "来源", "模型类别", "置信度", "x1", "y1", "x2", "y2", "结论", "确认等级",
                         "分区", "宽µm", "高µm", "测量µm", "备注"])
            for rel, r in sorted(self.data["items"].items()):
                boxes = r.get("boxes", [])
                w1.writerow([rel, VERDICT_CN.get(r.get("verdict"), ""), r.get("note", ""), len(boxes),
                             sum(1 for b in boxes if b.get("label") in DEFECT_KEYS), r.get("reviewer"), r.get("time")])
                for b in boxes:
                    x1, y1, x2, y2 = b.get("xyxy", [0, 0, 0, 0])
                    srcs = b.get("srcs") or [b.get("src")]
                    meas = (b.get("meas") or {}).get("um", "")
                    w2.writerow([rel, b.get("id"), "+".join(SRC_CN.get(x, str(x)) for x in srcs),
                                 b.get("cls_name", ""), b.get("conf", ""), x1, y1, x2, y2,
                                 BOX_LABEL_CN.get(b.get("label"), ""), CERT_CN.get(b.get("cert"), ""),
                                 b.get("zone", ""), b.get("w_um", ""), b.get("h_um", ""), meas, b.get("note", "")])
        return [p1, p2]


def suggest_verdict(boxes: List[dict]) -> Optional[str]:
    labels = {b.get("label") for b in boxes}
    if labels & set(DEFECT_KEYS):
        return "defect"
    if "unsure" in labels:
        return "recheck"
    if all(b.get("label") for b in boxes):
        return "clean"
    return None


# ---------------------------------------------------------------- 命令行
def main():
    ap = argparse.ArgumentParser(description="v31 低置信度预筛（OK 片复核用）")
    ap.add_argument("--root", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--plane", default="焦面", help="只处理该焦面；传空字符串表示全部")
    ap.add_argument("--conf", type=float, default=0.10)
    ap.add_argument("--weights", default=None)
    ap.add_argument("--redo", action="store_true")
    a = ap.parse_args()
    imgs = list_images(a.root, a.plane or None)
    todo = [p for p in imgs if a.redo or not cache_path(a.out, rel_of(a.root, p)).exists()]
    print(f"共 {len(imgs)} 张，待处理 {len(todo)} 张", flush=True)
    if not todo:
        return
    ps = Prescreener(conf=a.conf, weights=a.weights)
    print("权重:", ps.weights, "设备:", ps.device, flush=True)
    t0 = time.time(); nbox = nimg = 0
    for i, p in enumerate(todo, 1):
        try:
            rec = ps.run_file(p, cache_path(a.out, rel_of(a.root, p)))
            nbox += len(rec["boxes"]); nimg += bool(rec["boxes"])
        except Exception as e:  # noqa: BLE001
            print("失败", p, e, flush=True)
        if i % 50 == 0 or i == len(todo):
            el = time.time() - t0
            print(f"[{i}/{len(todo)}] 有框图 {nimg} 张，框 {nbox} 个，{el / i:.2f}s/张，"
                  f"预计剩余 {el / i * (len(todo) - i) / 60:.1f} 分钟", flush=True)


if __name__ == "__main__":
    main()
