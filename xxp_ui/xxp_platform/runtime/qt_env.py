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


def ensure_plugin_path() -> None:
    """程序装在中文路径下时（如 D:/福特科/…），Qt 按本地编码解析自己的位置会变成乱码，找不到 PyQt5 自带的
    平台插件，QApplication 弹“no Qt platform plugin”后卡死或退出（2026-12-10 实测）。
    这里只在当前设置无效时，显式指向本解释器的 PyQt5 插件目录；不改 QT_QPA_PLATFORM。"""
    cur = os.environ.get("QT_QPA_PLATFORM_PLUGIN_PATH", "")
    if cur and (Path(cur) / "qwindows.dll").exists():
        return
    try:
        import PyQt5
    except ImportError:
        return
    plugins = Path(PyQt5.__file__).resolve().parent / "Qt5" / "plugins"
    if (plugins / "platforms").is_dir():
        os.environ["QT_PLUGIN_PATH"] = str(plugins)
        os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = str(plugins / "platforms")


def enable_high_dpi() -> None:
    """按屏幕缩放比例自动放大界面（2026-12-09）。必须在创建 QApplication 之前调用，子进程继承环境变量。

    原来没开 Qt 高 DPI 缩放：在 250% 缩放的高分屏（如 3840×2400）上，字体按 DPI 放大 2.5 倍而控件尺寸仍是
    物理像素，主界面文字被截断、重叠；按像素设字号的窗口（孪生监视窗）字又小得看不清。
    打开后 Qt 按 Windows 显示缩放比例整体缩放（允许 1.25 / 1.5 / 2.5 这类小数倍）；
    100% 缩放的工控屏缩放系数为 1，界面与原来完全相同。
    想关掉：启动前设 QT_ENABLE_HIGHDPI_SCALING=0；手动指定倍数：QT_SCALE_FACTOR=1.5。
    """
    ensure_plugin_path()
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    os.environ.setdefault("QT_SCALE_FACTOR_ROUNDING_POLICY", "PassThrough")
    os.environ.pop("QT_DEVICE_PIXEL_RATIO", None)            # 已废弃的旧变量，会与上面冲突
    try:
        from PyQt5.QtCore import Qt, QCoreApplication
        if QCoreApplication.instance() is None:
            if os.environ.get("QT_ENABLE_HIGHDPI_SCALING") != "0":
                QCoreApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
            QCoreApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    except Exception:
        pass
