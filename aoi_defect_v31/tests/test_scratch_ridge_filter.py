"""python -m pytest aoi_defect_v31/tests/test_scratch_ridge_filter.py  （或直接 python 运行）"""
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from aoi_defect_v31.scratch_ridge_filter import filter_detections, ridge_score  # noqa: E402


def _scene():
    rng = np.random.default_rng(0)
    img = (60 + rng.normal(0, 3, (600, 600))).clip(0, 255).astype(np.uint8)
    cv2.line(img, (100, 100), (260, 180), 140, 2)          # 一条亮细线（真划痕）
    return img


def test_line_kept_empty_dropped():
    img = _scene()
    line_box = (90, 90, 270, 190)
    empty_box = (350, 350, 550, 500)
    assert ridge_score(img, line_box) > 24.9
    assert ridge_score(img, empty_box) < 24.9
    dets = [("scratch", 2, line_box, 0.9), ("scratch", 2, empty_box, 0.9), ("splash", 0, empty_box, 0.9)]
    keep, dropped = filter_detections(img, dets)
    assert [d[2] for d in keep] == [line_box, empty_box] and keep[1][0] == "splash"
    assert len(dropped) == 1 and dropped[0][0][2] == empty_box


if __name__ == "__main__":
    test_line_kept_empty_dropped()
    print("ok")
