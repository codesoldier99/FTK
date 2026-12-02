"""划痕框框内线状响应校验（Scratch ridge check）。

目的：清掉 YOLO「划痕」类里框内并没有线状结构的误报——空的巨型框、擦拭痕样的淡纹、灰尘点串。
只作用于划痕框；麻点、崩边框原样保留。

做法：
  1. 在原始灰度图（不要用弱划痕增强后的图）上把框外扩 24 px 裁图；框内为检查区，框外一圈为背景参照。
  2. 用高斯导数（σ=1.5 px）求 Hessian，亮脊响应 = max(-λ_min, 0)·σ²。
  3. 用背景圈的中位数 / MAD 把框内最大亮脊响应标准化，得到 ridge_score
     （= 框内最强线状信号比周围背景高出多少个稳健标准差）。
  4. ridge_score < 阈值（默认 24.9）的划痕框判为误报并丢弃。

标定（2026-12-02，v31 切图检测框，conf≥0.25，工厂分区微米规则，规格口径）：
  阈值只在 9.21 上选；9.29 / OK heldout174 只做报告。
    9.21   灵敏/特异 0.78/0.565 → 0.78/0.663
    9.29   0.918/0.756 → 0.918/0.756
    OK174  特异 0.908 → 0.914
  依赖：仅 numpy + OpenCV（与 skimage.feature.hessian_matrix(use_gaussian_derivatives=True) 数值一致）。
"""
from __future__ import annotations

import math
from functools import lru_cache
from typing import Iterable, Sequence

import cv2
import numpy as np

DEFAULT_THR = 24.9
SIGMA = 1.5
PAD = 24
SCRATCH_NAMES = ("scratch", "划痕")


@lru_cache(maxsize=8)
def _gauss_kernels(sigma: float, truncate: float = 8.0):
    """与 scipy.ndimage.gaussian_filter 相同的 0 阶 / 1 阶一维核（卷积方向，已翻转为 OpenCV 相关运算用）。"""
    r = int(truncate * sigma + 0.5)
    x = np.arange(-r, r + 1, dtype=np.float64)
    phi = np.exp(-0.5 / (sigma * sigma) * x * x)
    phi /= phi.sum()
    d1 = -x / (sigma * sigma) * phi
    # scipy 做的是卷积；cv2.sepFilter2D 做相关 → 翻转核
    return phi[::-1].copy(), d1[::-1].copy()


def _sep(img, kx, ky):
    return cv2.sepFilter2D(img, cv2.CV_64F, kx, ky, borderType=cv2.BORDER_CONSTANT)


def bright_ridge(img: np.ndarray, sigma: float = SIGMA) -> np.ndarray:
    """亮脊响应 max(-λ_min, 0)·σ²（skimage hessian_matrix 的 gaussian-derivative 实现，mode='constant'）。"""
    s = sigma / math.sqrt(2.0)
    if sigma <= 1:
        raise ValueError("sigma must be > 1 (truncate=8 branch)")
    g0, g1 = _gauss_kernels(round(s, 12))
    img = img.astype(np.float64)
    gr = _sep(img, g0, g1)            # d/dr（行方向=ky）
    gc = _sep(img, g1, g0)            # d/dc
    hrr = _sep(gr, g0, g1)
    hrc = _sep(gr, g1, g0)
    hcc = _sep(gc, g1, g0)
    tmp = np.sqrt(((hrr - hcc) / 2.0) ** 2 + hrc ** 2)
    l2 = (hrr + hcc) / 2.0 - tmp
    return np.maximum(-l2, 0.0) * sigma * sigma


def ridge_score(gray: np.ndarray, xyxy: Sequence[float], sigma: float = SIGMA, pad: int = PAD) -> float:
    """单个框的 ridge_score。gray: 原始灰度图（H×W）。"""
    H, W = gray.shape[:2]
    x1, y1 = int(xyxy[0]), int(xyxy[1])
    x2, y2 = int(np.ceil(xyxy[2])), int(np.ceil(xyxy[3]))
    X1, Y1, X2, Y2 = max(x1 - pad, 0), max(y1 - pad, 0), min(x2 + pad, W), min(y2 + pad, H)
    c = gray[Y1:Y2, X1:X2].astype(np.float32)
    if c.size == 0:
        return float("inf")       # 无法判断 → 不丢
    inb = np.zeros(c.shape, bool)
    inb[y1 - Y1:y2 - Y1 + 1, x1 - X1:x2 - X1 + 1] = True
    ring = ~inb
    R = bright_ridge(c, sigma)
    rr = R[ring] if ring.any() else R.ravel()
    med = np.median(rr)
    mad = 1.4826 * np.median(np.abs(rr - med)) + 1e-3
    return float((R[inb].max() - med) / mad)


def to_gray(img: np.ndarray) -> np.ndarray:
    if img.ndim == 2:
        return img
    if img.shape[2] == 4:
        return cv2.cvtColor(img, cv2.COLOR_BGRA2GRAY)
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def filter_detections(gray: np.ndarray, detections: Iterable, thr: float = DEFAULT_THR,
                      name_of=lambda d: d[0], box_of=lambda d: d[2]):
    """过滤检测列表；默认适配工厂 (name, id, (x1,y1,x2,y2), score) 元组。
    返回 (保留列表, 被丢弃的 [(det, score)])。只检查划痕框。"""
    keep, dropped = [], []
    for d in detections:
        if name_of(d) in SCRATCH_NAMES:
            s = ridge_score(gray, box_of(d))
            if s < thr:
                dropped.append((d, s))
                continue
        keep.append(d)
    return keep, dropped
