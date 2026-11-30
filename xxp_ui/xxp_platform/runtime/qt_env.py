# -*- coding: utf-8 -*-
"""在创建 QApplication 之前强制校正 Qt 插件路径。

常见失败：
  "no Qt platform plugin could be initialized"
原因多为：
  1) 系统/批处理里残留了错误或乱码的 QT_QPA_PLATFORM_PLUGIN_PATH
  2) 指向了另一个 venv 的 PyQt5（ABI 不兼容）
  3) OpenCV 自带 Qt 插件干扰
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional


def fix_qt_plugin_path(force: bool = True) -> Optional[str]:
    """用「当前解释器」的 PyQt5 覆盖插件路径；返回 platforms 目录或 None。"""
    try:
        import PyQt5
    except ImportError:
        return None

    root = Path(PyQt5.__file__).resolve().parent
    # 常见布局：PyQt5/Qt5/plugins/platforms/qwindows.dll
    candidates = [
        root / "Qt5" / "plugins" / "platforms",
        root / "Qt" / "plugins" / "platforms",
        root / "plugins" / "platforms",
    ]
    platforms = None
    for c in candidates:
        if (c / "qwindows.dll").exists() or (c / "qwindows.so").exists():
            platforms = c
            break
    if platforms is None:
        for c in candidates:
            if c.is_dir():
                platforms = c
                break
    if platforms is None:
        return None

    plugins_root = platforms.parent  # .../plugins

    # 清掉可能干扰的旧值（乱码路径 / 其它 venv）
    for key in (
        "QT_QPA_PLATFORM_PLUGIN_PATH",
        "QT_PLUGIN_PATH",
        "QT_QPA_PLATFORM",
    ):
        old = os.environ.get(key)
        if old and force:
            # 若旧路径不含 qwindows，或不是当前 PyQt5 树，一律覆盖
            try:
                old_p = Path(old)
                same_tree = str(root) in str(old_p.resolve())
                has_dll = (old_p / "qwindows.dll").exists() or old_p.name == "platforms" and (
                    old_p / "qwindows.dll"
                ).exists()
                if key == "QT_QPA_PLATFORM":
                    # 不要锁死 offscreen
                    if old.strip().lower() in ("offscreen", "minimal"):
                        os.environ.pop(key, None)
                    continue
                if not same_tree or not has_dll:
                    os.environ.pop(key, None)
            except Exception:
                os.environ.pop(key, None)

    os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = str(platforms)
    os.environ["QT_PLUGIN_PATH"] = str(plugins_root)
    # 规避部分 opencv/qt 冲突：明确使用 windows 平台
    os.environ.setdefault("QT_QPA_PLATFORM", "windows")
    return str(platforms)


def describe() -> str:
    p = os.environ.get("QT_QPA_PLATFORM_PLUGIN_PATH", "")
    ok = Path(p, "qwindows.dll").exists() if p else False
    return f"QT_QPA_PLATFORM_PLUGIN_PATH={p} qwindows={ok}"
