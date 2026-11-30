# -*- coding: utf-8 -*-
"""把工厂/U盘上的离线图像导入到 sil_data/fixtures（傻瓜式）。"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from xxp_platform.services.sil_feeder import parse_flat_offline_images, write_synthetic_fixture

IMG_EXTS = {".bmp", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}


def _copy_flat(src: Path, dest: Path) -> int:
    flat = parse_flat_offline_images(src)
    n = 0
    for surfaces in flat.values():
        for kinds in surfaces.values():
            for p in kinds.values():
                shutil.copy2(p, dest / p.name)
                n += 1
    return n


def _copy_subdir_layout(src: Path, dest: Path) -> int:
    alias = {
        "焦后": "焦后",
        "back": "焦后",
        "焦前": "焦前",
        "front": "焦前",
        "焦面": "焦面",
        "focus": "焦面",
    }
    folders = {}
    for child in src.iterdir():
        if not child.is_dir():
            continue
        key = alias.get(child.name) or alias.get(child.name.lower())
        if key:
            folders[key] = child
    if set(folders) != {"焦后", "焦前", "焦面"}:
        return 0

    def listed(d: Path):
        return sorted([p for p in d.iterdir() if p.is_file() and p.suffix.lower() in IMG_EXTS])

    backs, fronts, focuses = listed(folders["焦后"]), listed(folders["焦前"]), listed(folders["焦面"])
    n = min(len(backs), len(fronts), len(focuses))
    copied = 0
    # 每两行 = 1 个样本的两面；奇数时最后一行复制为 surface2
    sample = 0
    i = 0
    while i < n:
        sample += 1
        for surface, idx in ((1, i), (2, i + 1 if i + 1 < n else i)):
            for kind, files in (("焦后", backs), ("焦前", fronts), ("焦面", focuses)):
                src_f = files[idx]
                name = f"pos{sample}_surface{surface}_{kind}{src_f.suffix.lower()}"
                shutil.copy2(src_f, dest / name)
                copied += 1
        i += 2
    return copied


def main():
    ap = argparse.ArgumentParser(description="导入 SIL 离线数据集")
    ap.add_argument("src", nargs="?", help="源目录")
    ap.add_argument("--dest", default=str(ROOT / "sil_data" / "fixtures"))
    ap.add_argument("--demo", action="store_true", help="生成演示合成图")
    ap.add_argument("--clear", action="store_true", help="导入前清空目标目录中的图像")
    args = ap.parse_args()

    dest = Path(args.dest)
    dest.mkdir(parents=True, exist_ok=True)

    if args.clear:
        for p in dest.iterdir():
            if p.is_file() and p.suffix.lower() in IMG_EXTS:
                p.unlink()

    if args.demo or not args.src:
        write_synthetic_fixture(dest, n_samples=2)
        print(f"[OK] 演示数据集 → {dest}")
        return 0

    src = Path(args.src)
    if not src.exists():
        print(f"[ERR] 源目录不存在: {src}")
        return 1

    n = _copy_flat(src, dest)
    if n:
        print(f"[OK] 平铺格式复制 {n} 张 → {dest}")
        return 0

    n = _copy_subdir_layout(src, dest)
    if n:
        print(f"[OK] 分目录格式转换复制 {n} 张 → {dest}")
        return 0

    # 兜底：复制所有图片到 fixtures 根目录
    n = 0
    for p in src.rglob("*"):
        if p.is_file() and p.suffix.lower() in IMG_EXTS:
            shutil.copy2(p, dest / p.name)
            n += 1
    if n:
        print(f"[OK] 已复制 {n} 张 → {dest}")
        if not parse_flat_offline_images(dest):
            print("[WARN] 尚未形成完整 pos*_surface*_* 配对，请按手册重命名，或加 --demo。")
        return 0

    print("[ERR] 未找到图像。可先: python tools/import_dataset.py --demo")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
