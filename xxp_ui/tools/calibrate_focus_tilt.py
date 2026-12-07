"""测量三焦面的固定离焦倾斜方向 focus_tilt_deg（设备倾斜监控用；仅 XXP_FUSION_ORIENT=tilt 时用于融合）。

用法：
    python tools/calibrate_focus_tilt.py <运行目录>[ <运行目录> ...] [--write]

运行目录下需有 融合结果/pre_fusion_images/pos*_surface1_{焦后,焦面,焦前}.jpg（每轮扫描都会自动保存）。
对每张图估计「焦前相对焦后更清晰的方向」ψ，取圆均值。集中度 Rbar ≥ 0.8 才建议写入。
--write 时把结果写入 Algorithm/Regis_Fusion/homography_config.json 的 focus_tilt_deg（先备份原文件）。
换相机、重新调焦或调整台面水平后需要重新标定。
"""
import glob
import json
import os
import re
import shutil
import sys
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
FUSION_DIR = os.path.join(os.path.dirname(HERE), "Algorithm", "Regis_Fusion")
sys.path.insert(0, FUSION_DIR)
import Regis_Fusion_lixian as RF  # noqa: E402


def _rd(p):
    return cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_GRAYSCALE)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    write = "--write" in sys.argv
    if not args:
        print(__doc__)
        return 1
    H1, H3 = RF.load_homography_matrices()
    psis, amps = [], []
    for run in args:
        files = sorted(glob.glob(os.path.join(run, "融合结果", "pre_fusion_images", "pos*_surface1_焦面.jpg")))
        for fp in files[::2]:
            pos = re.search(r"pos(\d+)_", os.path.basename(fp)).group(1)
            base = os.path.join(os.path.dirname(fp), f"pos{pos}_surface1_")
            if not (os.path.exists(base + "焦后.jpg") and os.path.exists(base + "焦前.jpg")):
                continue
            f = _rd(fp)
            wb = RF.warp_image(_rd(base + "焦后.jpg"), H1, f.shape)
            wf = RF.warp_image(_rd(base + "焦前.jpg"), H3, f.shape)
            psi, amp = RF.estimate_focus_tilt(wf, f, wb)
            psis.append(psi)
            amps.append(amp)
        print(f"{run}: 已处理 {len(files[::2])} 张")
    if len(psis) < 10:
        print("有效图像太少（<10），不标定")
        return 1
    a = np.radians(psis)
    mean = float(np.degrees(np.arctan2(np.sin(a).mean(), np.cos(a).mean())) % 360)
    rbar = float(np.hypot(np.cos(a).mean(), np.sin(a).mean()))
    print(f"focus_tilt_deg = {mean:.1f}°   集中度 Rbar = {rbar:.2f}   幅度中位 = {np.median(amps):.3f}   样本 {len(psis)}")
    if rbar < 0.8:
        print("集中度 < 0.8：各片方向不一致，不建议写入（检查配准矩阵/照明/是否混入空孔）")
        return 2
    if write:
        cfg = os.path.join(FUSION_DIR, "homography_config.json")
        with open(cfg, encoding="utf-8") as fh:
            d = json.load(fh)
        shutil.copy2(cfg, cfg + time.strftime(".bak_%Y%m%d_%H%M%S"))
        d["focus_tilt_deg"] = round(mean, 1)
        d["focus_tilt_rbar"] = round(rbar, 3)
        d["focus_tilt_time"] = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False, indent=4)
        print(f"已写入 {cfg}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
