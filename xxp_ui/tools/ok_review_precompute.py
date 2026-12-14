# -*- coding: utf-8 -*-
"""给一个图像文件夹预先算好 OK 片复核用的模型预筛和算法辅助结果（拟圆 / 分区 / 平边 / 焦面平移）。

安装包构建时对示例整盘调用（build_installer.py），学生打开「判图（示例整盘）」就直接有模型框，
不用等模型在自己电脑上跑。结果的键与复核页一致：「文件夹名/文件名」。

    python tools/ok_review_precompute.py --folder <图像文件夹> --out <输出目录> [--weights v31.pt] [--conf 0.10]

输出：<out>/prescreen_v31_c010/<文件夹名>/....json、<out>/algo_cache/<文件夹名>/....json
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from window import ok_review_engine as E  # noqa: E402
from window import ok_review_geom as G  # noqa: E402


def precompute(folder: Path, out: Path, weights=None, conf: float = 0.10, algo: bool = True, log=print) -> dict:
    folder, out = Path(folder), Path(out)
    imgs = E.list_images(folder, "焦面") or E.list_images(folder, None)
    keys = [(p, f"{folder.name}/{E.rel_of(folder, p)}") for p in imgs]
    pre_dir, algo_dir = out / "prescreen_v31_c010", out / "algo_cache"
    ps = E.Prescreener(conf=conf, weights=weights)
    log(f"预筛模型 {ps.weights}，{len(keys)} 张")
    t0, n_box = time.time(), 0
    for i, (p, k) in enumerate(keys, 1):
        dst = E.cache_path(pre_dir, k)
        rec = E.load_prescreen(pre_dir, k) if dst.exists() else ps.run_file(p, dst)
        n_box += len((rec or {}).get("boxes", []))
        if i % 50 == 0:
            log(f"  预筛 {i}/{len(keys)}（{time.time() - t0:.0f} s）")
    cache = G.AlgoCache(algo_dir)
    n_algo = 0
    if algo:
        for i, (p, k) in enumerate(keys, 1):
            try:
                cache.compute(k, E.sibling_planes(p), lambda q: E.imread_any(q, gray=True))
                n_algo += 1
            except Exception as e:  # noqa: BLE001
                log(f"  算法辅助失败 {k}: {e}")
            if i % 50 == 0:
                log(f"  算法辅助 {i}/{len(keys)}（{time.time() - t0:.0f} s）")
    log(f"完成：{len(keys)} 张，模型框 {n_box} 个，算法辅助 {n_algo} 张，用时 {time.time() - t0:.0f} s")
    return {"images": len(keys), "boxes": n_box, "algo": n_algo, "weights": str(ps.weights)}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--folder", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--weights", default=None)
    ap.add_argument("--conf", type=float, default=0.10)
    ap.add_argument("--no-algo", action="store_true")
    a = ap.parse_args()
    precompute(Path(a.folder), Path(a.out), a.weights, a.conf, not a.no_algo)


if __name__ == "__main__":
    main()
