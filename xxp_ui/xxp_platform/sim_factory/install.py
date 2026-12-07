# -*- coding: utf-8 -*-
"""把工厂硬件驱动模块换成仿真模块。必须在 import window.debug_liubo_all 之前调用（只在 Debug 进程里）。"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional

from xxp_platform.sim_factory import world as W

_DRIVER_MODULES = {
    "gclib": "xxp_platform.sim_factory.gclib_sim",
    "zmcdll.zauxdllPython": "xxp_platform.sim_factory.zaux_sim",
    "window.control.camera": "xxp_platform.sim_factory.camera_sim",
    "window.control.light": "xxp_platform.sim_factory.light_sim",
}

SCENE_FALLBACKS = [
    r"E:/20261204_175539_8/20261204_175539_553/融合结果/pre_fusion_images",   # 第 8 轮（同一盘 144 片，上下表面）
    r"E:/20261204_181021_9/20261204_181021_888/融合结果/pre_fusion_images",   # 第 9 轮
    r"E:/333/20261204_160321_485/融合结果/pre_fusion_images",   # 第 7 轮
    r"D:/FTK/源数据/整盘三焦面原图/6月盘_原名6月份-后面两列之内ok",   # 本机 D 盘整盘（E 盘不在时用）
    str(W.ROOT / "sil_data" / "demo_batches" / "batch_929_20260929"),
]


def resolve_scene(cfg: dict) -> str:
    cands = [cfg["scene"].get("dir") or ""] + SCENE_FALLBACKS
    for c in cands:
        if c and (Path(c) / "pos1_surface1_焦面.jpg").exists():
            return str(Path(c))
    return cands[0]


def qt_plugin_env():
    """工程放在中文路径下时，Qt 找不到 PyQt5 自带的平台插件，QApplication 直接崩溃（0xC0000409）。
    工厂工程在纯英文路径 D:/zycgit 下，没有这个问题。这里显式指定插件目录（不改 QT_QPA_PLATFORM）。"""
    try:
        import PyQt5
    except ImportError:
        return
    plugins = Path(PyQt5.__file__).resolve().parent / "Qt5" / "plugins"
    if (plugins / "platforms").is_dir():
        os.environ["QT_PLUGIN_PATH"] = str(plugins)
        os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = str(plugins / "platforms")


def twin_env(cfg: Optional[dict] = None, root: Optional[Path] = None) -> dict:
    """孪生运行时给工厂代码的环境变量（路径重定向到 sil_data/twin，工厂默认值不受影响）。"""
    root = root or (W.ROOT / "sil_data" / "twin")
    return {
        "XXP_FTKPIC_ROOT": str(root / "ftkpic"),
        "XXP_RESULT_ROOT": str(root / "results"),
    }


def install_sim_hardware(config_path: Optional[str] = None, cfg: Optional[dict] = None) -> "W.SimWorld":
    import importlib

    already = [m for m in _DRIVER_MODULES if m in sys.modules and
               getattr(sys.modules[m], "__name__", "") != _DRIVER_MODULES[m]]
    if already:
        raise RuntimeError(f"真驱动模块已经导入，无法替换：{already}（install_sim_hardware 要在导入 Debug_UI 之前调用）")
    cfg = cfg or W.load_twin_config(config_path)
    cfg["scene"]["dir"] = resolve_scene(cfg)
    world = W.get_world(cfg)
    for k, v in twin_env(cfg).items():
        os.environ.setdefault(k, v)
    os.environ["XXP_FOCUS_TABLE"] = world.focus_csv
    import zmcdll  # noqa: F401  真包只有说明文字，不加载 DLL
    import window.control  # noqa: F401
    for name, target in _DRIVER_MODULES.items():
        sys.modules[name] = importlib.import_module(target)
    world.log_event("twin", "install", f"驱动已替换为仿真：{', '.join(_DRIVER_MODULES)}；焦面表 {world.focus_csv}")
    return world
