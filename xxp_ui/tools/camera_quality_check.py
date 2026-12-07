"""三相机采图质量检测（离线复查 / 开盘前自检）。测量逻辑在 Algorithm/camera_quality.py，与工厂检测流程共用。

用法：
    python tools/camera_quality_check.py <运行目录> [<运行目录> ...] [--surface 1] [--positions 1,12,66,133,144]
                                         [--no-spots] [--workers 8] [--out 输出目录]

运行目录下需有 融合结果/pre_fusion_images/pos{N}_surface{S}_{焦后,焦面,焦前}.jpg（每轮扫描会自动保存）。
开盘前自检只扫四角和中心：--positions 1,12,66,133,144。
检测流程里已内置同样的记录（<运行目录>/相机质量/），本工具用于复查历史数据或多轮合并统计。

输出：<out>/逐位置.csv、<out>/汇总.md、<out>/汇总.json
"""
import argparse
import csv
import glob
import json
import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _rd(p):
    return cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_GRAYSCALE)


def check_position(args):
    run, pos, surface, spots = args
    from Algorithm import camera_quality as CQ
    from Algorithm.Regis_Fusion import Regis_Fusion_lixian as RF
    from Algorithm.Regis_Fusion.homography_loader import load_homography_matrices
    import contextlib
    import io
    d = os.path.join(run, "融合结果", "pre_fusion_images", f"pos{pos}_surface{surface}_")
    base = {"run": os.path.basename(os.path.normpath(run)), "pos": pos}
    try:
        raw = [_rd(d + k + ".jpg") for k in ("焦后", "焦面", "焦前")]
        if any(v is None for v in raw):
            return dict(base, error="缺图")
        with contextlib.redirect_stdout(io.StringIO()):
            H1, H3 = load_homography_matrices()
        Hs = [H1, np.eye(3), H3]
        F = raw[1]
        grays = [RF.warp_image(raw[0], H1, F.shape), F, RF.warp_image(raw[2], H3, F.shape)]
        rec = CQ.analyze_position(grays, Hs, [r.shape for r in raw], spots=spots)
        return dict(base, **rec)
    except Exception as e:  # noqa: BLE001
        return dict(base, error=repr(e))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--surface", type=int, default=1)
    ap.add_argument("--positions", default="")
    ap.add_argument("--no-spots", action="store_true", help="不做点状亮点测焦（更快）")
    ap.add_argument("--workers", type=int, default=max(1, min(8, (os.cpu_count() or 2) - 1)))
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    from Algorithm import camera_quality as CQ
    from Algorithm.Regis_Fusion.homography_loader import load_homography_matrices

    jobs = []
    for run in a.runs:
        files = glob.glob(os.path.join(run, "融合结果", "pre_fusion_images", f"pos*_surface{a.surface}_焦面.jpg"))
        ps = sorted(int(re.search(r"pos(\d+)_", os.path.basename(f)).group(1)) for f in files)
        if a.positions:
            want = {int(x) for x in a.positions.split(",") if x.strip()}
            ps = [p for p in ps if p in want]
        jobs += [(run, p, a.surface, not a.no_spots) for p in ps]
        print(f"{run}: {len(ps)} 个位置")
    if not jobs:
        print("没有找到图像")
        return 1
    if a.workers > 1 and len(jobs) > 1:
        with ProcessPoolExecutor(a.workers) as ex:
            rows = list(ex.map(check_position, jobs, chunksize=2))
    else:
        rows = [check_position(j) for j in jobs]

    out = a.out or os.path.join(os.getcwd(), "相机质量检测_" + os.path.basename(os.path.normpath(a.runs[0])))
    os.makedirs(out, exist_ok=True)
    H1, H3 = load_homography_matrices()
    Hs = [H1, np.eye(3), H3]
    shape = (2048, 2048)
    md_parts, summ_all = [], {}
    runs = list(dict.fromkeys(r["run"] for r in rows))
    for run in runs:
        rs = [r for r in rows if r["run"] == run]
        md, summ = CQ.summarize(rs, Hs, shape, title=f"三相机采图质量：{run}")
        md_parts.append(md)
        summ_all[run] = summ
    if len(runs) > 1:
        md, summ = CQ.summarize(rows, Hs, shape, title="三相机采图质量：全部运行合并（托盘偏移一节按各运行分别看）")
        md_parts.insert(0, md)
        summ_all["_all"] = summ
    text = "\n\n---\n\n".join(md_parts)
    with open(os.path.join(out, "汇总.md"), "w", encoding="utf-8") as fh:
        fh.write(text)
    with open(os.path.join(out, "汇总.json"), "w", encoding="utf-8") as fh:
        json.dump(summ_all, fh, ensure_ascii=False, indent=2)
    with open(os.path.join(out, "逐位置.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        wr = csv.DictWriter(fh, ["run"] + CQ.CSV_KEYS, extrasaction="ignore")
        wr.writeheader()
        for r in rows:
            lv, msg = CQ.status_of(r)
            wr.writerow(dict(r, 结论=lv, 说明=msg))
    print(text)
    print(f"\n输出：{out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
