# -*- coding: utf-8 -*-
"""
xxp_ui 软件在环(SIL)入口 — 界面与工厂三进程架构一致，硬件走 HAL 模拟。

借鉴 dac-3d_system_v3.0：
  Layer4 UI (ui_lixian / 工厂同款)
  Layer3 Services (ImageProcessor 或 Mock)
  Layer1 HAL (SimCamera / SimMotion / SimLight) via debug_liubo_lixian OfflineScan

用法:
  START_SIL.bat
  或: python main_sil.py
"""
from __future__ import annotations

# 高分屏：按 Windows 显示缩放比例自动缩放界面（100% 的工控屏不受影响），须在创建 QApplication 之前
from xxp_platform.runtime.qt_env import enable_high_dpi as _enable_high_dpi
_enable_high_dpi()

import multiprocessing
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 强制子进程使用同一解释器，避免被 PATH 里的 uv/python 抢走
try:
    import multiprocessing as _mp
    _mp.set_executable(sys.executable)
except Exception:
    pass



def _acquire_gui_lock():
    """整机只允许一个 SIL GUI（文件锁）。"""
    import atexit
    lock_dir = ROOT / "sil_data" / "logs"
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock_path = lock_dir / "sil_gui.lock"
    fp = open(lock_path, "a+", encoding="utf-8")
    try:
        import msvcrt
        # non-blocking exclusive lock on first byte
        msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        print("[SIL] another SIL GUI holds the lock — exit this process")
        try:
            fp.close()
        except Exception:
            pass
        return None
    except Exception as e:
        print(f"[SIL] lock fallback: {e}")
    fp.seek(0)
    fp.truncate()
    fp.write(str(os.getpid()) + "\n" + str(sys.executable) + "\n")
    fp.flush()

    def _release():
        try:
            import msvcrt
            fp.seek(0)
            msvcrt.locking(fp.fileno(), msvcrt.LK_UNLCK, 1)
        except Exception:
            pass
        try:
            fp.close()
        except Exception:
            pass

    atexit.register(_release)
    return fp


from xxp_platform.runtime.bootstrap import bootstrap


def _fix_qt_plugin_path() -> None:
    """强制用当前解释器的 PyQt5 校正插件路径（覆盖乱码/错 venv 残留）。"""
    try:
        from xxp_platform.runtime.qt_env import fix_qt_plugin_path

        fix_qt_plugin_path(force=True)
    except Exception:
        try:
            import PyQt5

            plugin = Path(PyQt5.__file__).resolve().parent / "Qt5" / "plugins" / "platforms"
            if (plugin / "qwindows.dll").exists():
                os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = str(plugin)
                os.environ["QT_PLUGIN_PATH"] = str(plugin.parent)
        except Exception:
            pass


def _child_bootstrap():
    """每个子进程必须重新 bootstrap（multiprocessing 不共享模块补丁）。"""
    bootstrap(ROOT / "configs" / "system.sil.yaml")
    _fix_qt_plugin_path()


def openWindow(ui_debug_queue, debug_ui_queue, ui_image_queue, image_ui_queue, exit_event):
    _child_bootstrap()
    lock_path = _acquire_gui_lock()
    if lock_path is None:
        # 已有实例：直接退出，避免第二个登录窗抢焦点
        sys.exit(0)

    from PyQt5.QtWidgets import QApplication
    from window.login import Login

    app = QApplication(sys.argv)
    app.setApplicationName("xxp_ui SIL")
    Login(ui_debug_queue, debug_ui_queue, ui_image_queue, image_ui_queue, exit_event)
    sys.exit(app.exec_())


def openDebug(debug_ui_queue, ui_debug_queue, debug_image_queue, image_debug_queue):
    """SIL Debug：默认轻量桥接（无 pandas/相机 SDK）；可设 XXP_SIL_LEGACY_DEBUG=1 用原离线 Debug 窗。"""
    _child_bootstrap()
    if os.environ.get("XXP_SIL_LEGACY_DEBUG", "0") == "1":
        from PyQt5.QtWidgets import QApplication
        from window.debug_liubo_lixian import Debug_UI

        app = QApplication(sys.argv)
        Debug_UI(debug_ui_queue, ui_debug_queue, debug_image_queue, image_debug_queue, mode="mainUICall")
        app.exec_()
        return
    from xxp_platform.services.sil_debug_bridge import SilDebugBridge

    SilDebugBridge(debug_ui_queue, ui_debug_queue, debug_image_queue, image_debug_queue)


def open_image_processor(debug_image_queue, image_debug_queue, ui_image_queue, image_ui_queue):
    _child_bootstrap()
    algo = os.environ.get("XXP_ALGO", "yolo").lower()
    if algo == "mock":
        from xxp_platform.services.mock_image_processor import MockImageProcessor

        MockImageProcessor(debug_image_queue, image_debug_queue, ui_image_queue, image_ui_queue)
        # keep process alive
        import time

        while True:
            time.sleep(1)
    elif algo in ("aoi_v31", "aoi", "v31"):
        # Tile YOLO 1024/0.2 + ROI + stage2 (see xxp_platform/services/AOI_V31_WIRE.md)
        from xxp_platform.services.aoi_v31_processor import AoiV31Processor

        AoiV31Processor(debug_image_queue, image_debug_queue, ui_image_queue, image_ui_queue)
        import time

        while True:
            time.sleep(1)
    elif algo in ("yolo_sil", "yolo", "sil_yolo"):
        # Prefer lightweight SIL YOLO (no SAHI). Fall back to factory ImageProcessor if forced.
        if os.environ.get("XXP_USE_FACTORY_PROCESSOR", "0") == "1":
            from image_processor_updown import ImageProcessor

            ImageProcessor(debug_image_queue, image_debug_queue, ui_image_queue, image_ui_queue)
        else:
            from xxp_platform.services.yolo_sil_processor import YoloSilProcessor

            YoloSilProcessor(debug_image_queue, image_debug_queue, ui_image_queue, image_ui_queue)
            import time

            while True:
                time.sleep(1)
    else:
        from image_processor_updown import ImageProcessor

        ImageProcessor(debug_image_queue, image_debug_queue, ui_image_queue, image_ui_queue)


def _use_inline() -> bool:
    """Windows 下默认单进程线程模式，避免 spawn/中文路径/stdout 重定向导致子进程挂死。"""
    flag = os.environ.get("XXP_SIL_INLINE", "").strip().lower()
    if flag in ("1", "true", "yes", "on"):
        return True
    if flag in ("0", "false", "no", "off"):
        return False
    return os.name == "nt"


def main_inline():
    """UI 主线程 + 检测/喂图后台线程（共享 queue.Queue）。"""
    import queue
    import threading

    try:
        from xxp_platform.services.sil_logger import get_logger, install_excepthook

        install_excepthook()
        log = get_logger("main")
    except Exception:
        log = None

    cfg = bootstrap(ROOT / "configs" / "system.sil.yaml")
    _fix_qt_plugin_path()
    print("=" * 70)
    print(" FOCtek xxp_ui — SIL (inline / single-process)")
    print(f" mode={cfg.mode} algo={os.environ.get('XXP_ALGO', cfg.algo)}")
    print(f" model={os.environ.get('XXP_MODEL_PATH', cfg.model_path)}")
    print(f" data={os.environ.get('XXP_OFFLINE_IMAGE_ROOT', cfg.offline_image_root)}")
    print(f" results={cfg.result_root}")
    print("=" * 70)
    if log:
        log.info(
            "SIL start algo=%s model=%s data=%s",
            os.environ.get("XXP_ALGO"),
            os.environ.get("XXP_MODEL_PATH"),
            os.environ.get("XXP_OFFLINE_IMAGE_ROOT"),
        )

    from xxp_platform.services.sil_feeder import write_synthetic_fixture

    offline = Path(os.environ.get("XXP_OFFLINE_IMAGE_ROOT") or cfg.offline_image_root)
    if offline.exists() and not any(offline.glob("pos*_surface*_*")):
        print("[SIL] generating synthetic fixtures...")
        write_synthetic_fixture(offline, n_samples=2)

    exit_event = threading.Event()
    ui_debug_queue = queue.Queue()
    debug_ui_queue = queue.Queue()
    debug_image_queue = queue.Queue()
    image_debug_queue = queue.Queue()
    ui_image_queue = queue.Queue()
    image_ui_queue = queue.Queue()

    def _proc():
        open_image_processor(debug_image_queue, image_debug_queue, ui_image_queue, image_ui_queue)

    def _dbg():
        openDebug(debug_ui_queue, ui_debug_queue, debug_image_queue, image_debug_queue)

    # 先抢 GUI 锁，再启后台线程，避免 torch/mp 重跑脚本时再开一扇登录窗
    lock_path = _acquire_gui_lock()
    if lock_path is None:
        sys.exit(0)

    threading.Thread(target=_proc, name="sil-processor", daemon=True).start()
    threading.Thread(target=_dbg, name="sil-debug", daemon=True).start()

    from PyQt5.QtWidgets import QApplication
    from window.login import Login

    app = QApplication(sys.argv)
    app.setApplicationName("xxp_ui SIL")
    # 登录窗 hide 后若主窗被误毁，默认会因「最后可见窗关闭」而退出；改由主窗 closeEvent 主动 quit
    app.setQuitOnLastWindowClosed(False)
    # 必须持有引用，否则 Login 窗口会被 GC 立即销毁，exec_ 马上返回
    login_win = Login(ui_debug_queue, debug_ui_queue, ui_image_queue, image_ui_queue, exit_event)
    code = app.exec_()
    exit_event.set()
    del login_win
    try:
        # lock_path may be file handle from msvcrt lock
        if lock_path is not None and hasattr(lock_path, "close"):
            lock_path.close()
    except Exception:
        pass
    sys.exit(code)


def main_multiprocess():
    cfg = bootstrap(ROOT / "configs" / "system.sil.yaml")
    _fix_qt_plugin_path()
    print("=" * 70)
    print(" FOCtek xxp_ui — Software-in-the-Loop (SIL)")
    print(f" mode={cfg.mode} algo={cfg.algo}")
    print(f" fixtures={cfg.offline_image_root}")
    print(f" results={cfg.result_root}")
    print(f" db={cfg.db}")
    print("=" * 70)

    from xxp_platform.services.sil_feeder import write_synthetic_fixture

    if not any(cfg.offline_image_root.glob("pos*_surface*_*")):
        print("[SIL] generating synthetic fixtures...")
        write_synthetic_fixture(cfg.offline_image_root, n_samples=2)

    exit_event = multiprocessing.Event()
    ui_debug_queue = multiprocessing.Queue()
    debug_ui_queue = multiprocessing.Queue()
    debug_image_queue = multiprocessing.Queue()
    image_debug_queue = multiprocessing.Queue()
    ui_image_queue = multiprocessing.Queue()
    image_ui_queue = multiprocessing.Queue()

    processor = multiprocessing.Process(
        target=open_image_processor,
        args=(debug_image_queue, image_debug_queue, ui_image_queue, image_ui_queue),
    )
    processor.start()

    ui = multiprocessing.Process(
        target=openWindow,
        args=(ui_debug_queue, debug_ui_queue, ui_image_queue, image_ui_queue, exit_event),
    )
    ui.start()

    debug = multiprocessing.Process(
        target=openDebug,
        args=(debug_ui_queue, ui_debug_queue, debug_image_queue, image_debug_queue),
    )
    debug.start()

    exit_event.wait()
    ui.terminate()
    debug.terminate()
    processor.terminate()


def main():
    if _use_inline():
        main_inline()
    else:
        main_multiprocess()


def _windows_single_instance_mutex():
    """Named mutex: second process exits before any Qt/torch init."""
    if os.name != "nt":
        return True
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        # Own process mutex; do not request initial ownership race-prone
        handle = kernel32.CreateMutexW(None, False, "Local\\FOCtekXXPSilGUI_v1")
        ERROR_ALREADY_EXISTS = 183
        if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
            print("[SIL] another SIL instance already running — exit")
            return False
        # keep handle alive for process lifetime
        global _SIL_MUTEX_HANDLE
        _SIL_MUTEX_HANDLE = handle
        return True
    except Exception as e:
        print(f"[SIL] mutex warn: {e}")
        return True


if __name__ == "__main__":
    multiprocessing.freeze_support()
    if not _windows_single_instance_mutex():
        raise SystemExit(0)
    main()
