"""三相机对中检查（离线）。测量逻辑在 Algorithm/camera_align.py，与开盘前自检、主界面“对中”共用。

用法：
    python tools/camera_alignment_check.py <运行目录或 pre_fusion_images 目录> [...] [--homography 配准文件] [--limit 24]

对每个运行目录输出：
  - 焦后 / 焦前相机视场中心偏焦面多少 px（理想 0；> 20 px 说明相机装偏了，要机械调整）
  - 相对配准标定移动了多少 px（> 15 px 说明相机在转接口里走位了，要紧固并重做配准标定）
多个目录按时间排，可以看出相机哪天开始走位。--homography 默认用程序当前使用的配准文件。
"""
import argparse
import glob
import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from Algorithm import camera_align as CA  # noqa: E402
from Algorithm.Regis_Fusion.homography_loader import load_homography_matrices  # noqa: E402


def _pre_dirs(path):
    if os.path.basename(os.path.normpath(path)) == "pre_fusion_images":
        return [path]
    return sorted(glob.glob(os.path.join(path, "**", "pre_fusion_images"), recursive=True))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--homography", default=None, help="配准文件（homography_config.json），默认程序当前使用的")
    ap.add_argument("--limit", type=int, default=24, help="每个目录最多用多少个孔位")
    ap.add_argument("--surface", type=int, default=1)
    ap.add_argument("--json", default=None, help="把结果另存为 JSON")
    a = ap.parse_args(argv)
    H1, H3 = load_homography_matrices(a.homography)
    Hs = [H1, np.eye(3), H3]
    print(f"配准文件：{a.homography or '程序默认'}；标定时视场中心 焦后 {CA.fov_center(H1).round(1).tolist()}、"
          f"焦前 {CA.fov_center(H3).round(1).tolist()} px")
    dirs = [d for r in a.runs for d in _pre_dirs(r)]
    dirs.sort(key=os.path.getmtime)
    allres = {}
    for d in dirs:
        frames = CA.load_run_frames(d, surface=a.surface, limit=a.limit)
        if not frames:
            continue
        m = CA.measure(frames, Hs)
        allres[d] = m
        print(f"\n{d}（{len(frames)} 个孔位）")
        print("  " + CA.live_text(m))
        for it in CA.verdict(m):
            print(f"  [{it['level']}] {it['name']}：{it['detail']}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(allres, fh, ensure_ascii=False, indent=1)
    if not allres:
        print("没有找到 pre_fusion_images（每轮扫描会保存在 <运行目录>/融合结果/pre_fusion_images）")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
