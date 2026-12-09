# -*- coding: utf-8 -*-
"""工厂孪生 SIL 入口。

与工厂 main.py 完全相同的三进程结构和三个入口类：
    界面进程   window.login.Login → window.ui.MyWindow（工厂界面，MySQL 存盘/样本/缺陷）
    Debug 进程 window.debug_liubo_all.Debug_UI（工厂运动控制 + 相机 + 扫描流程，原代码）
    检测进程   image_processor_updown.ImageProcessor（工厂检测流程）
唯一的区别：Debug 进程在导入 Debug_UI 之前，把 gclib / ZAUXDLL / MVS 相机 / 串口光源换成仿真
（xxp_platform/sim_factory），另开一个“设备仿真监视 / 故障注入”窗口。

运行：06_启动工厂孪生SIL.bat，或 .venv_twin\\Scripts\\python.exe main_twin.py
参数：configs/twin.yaml；常用环境变量：
    XXP_TWIN_TIME_SCALE   物理时长倍率（1 = 真实时间，0.1 = 快 10 倍）
    XXP_TWIN_SCENE        场景图目录（pos{n}_surface{s}_{焦后|焦面|焦前}.jpg）
    XXP_TWIN_AUTORUN=1    自动以操作员身份登录并点“开始检测”（演示 / 自动测试）
    XXP_TWIN_MONITOR=0    不显示设备仿真监视窗口
"""
# 高分屏：按 Windows 显示缩放比例自动缩放界面（100% 的工控屏不受影响），须在创建 QApplication 之前
from xxp_platform.runtime.qt_env import enable_high_dpi as _enable_high_dpi
_enable_high_dpi()
import multiprocessing
import os
import sys
import time
from multiprocessing import Process, Queue
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
# 仓库里提交了一些 __pycache__/*.pyc：孪生的字节码一律写到 sil_data/twin/pycache，不改动它们
_PYC = ROOT / "sil_data" / "twin" / "pycache"
sys.pycache_prefix = str(_PYC)
os.environ.setdefault("PYTHONPYCACHEPREFIX", str(_PYC))


def _twin_environ():
    """子进程继承的环境：工厂界面（非 SIL 外壳）、结果写到 sil_data/twin、实验室用 .pt 权重。"""
    tw = ROOT / "sil_data" / "twin"
    os.environ.setdefault("XXP_MODE", "twin")                 # login.py：非 sil → 用工厂 window/ui.py
    os.environ.setdefault("XXP_FTKPIC_ROOT", str(tw / "ftkpic"))
    os.environ.setdefault("XXP_RESULT_ROOT", str(tw / "results"))
    if not os.environ.get("XXP_MODEL_PATH"):
        engine_ok = False
        try:
            import importlib.util
            engine_ok = importlib.util.find_spec("tensorrt") is not None
        except Exception:
            pass
        if not engine_ok:                                     # 工厂默认 TensorRT best.engine；本机没有 TensorRT
            os.environ.setdefault("XXP_MODEL_KEY", "old")
            os.environ["XXP_MODEL_PATH"] = str(ROOT / "deploy" / "weights" / "best.pt")
    os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    os.environ.setdefault("XXP_TWIN_LOG_DIR", str(tw / "仿真日志" / time.strftime("%Y%m%d_%H%M%S")))
    from xxp_platform.sim_factory.install import qt_plugin_env
    qt_plugin_env()                                           # 中文路径下 Qt 找不到平台插件


def openWindow(ui_debug_queue, debug_ui_queue, ui_image_queue, image_ui_queue, exit_event, twin_ready=None):
    from PyQt5.QtCore import QTimer
    from PyQt5.QtWidgets import QApplication
    from window.login import Login

    from window.crash_guard import install_excepthook
    install_excepthook("twin")
    app = QApplication(sys.argv)
    login = Login(ui_debug_queue, debug_ui_queue, ui_image_queue, image_ui_queue, exit_event)

    if os.environ.get("XXP_TWIN_AUTORUN", "0") == "1":
        state = {"phase": "login"}

        def _tick():
            if state["phase"] == "login":
                login.UserLogin()
                state["phase"] = "wait_hw"
            elif state["phase"] == "wait_hw" and (twin_ready is None or twin_ready.is_set()):
                mw = getattr(login, "main_window", None)
                if mw is not None:
                    print("[twin] 自动点击“开始检测”")
                    mw.runBtnClicked()
                    state["phase"] = "running"
                    t.stop()

        t = QTimer()
        t.timeout.connect(_tick)
        t.start(500)
    sys.exit(app.exec_())


def openDebug(debug_ui_queue, ui_debug_queue, debug_image_queue, image_debug_queue, twin_ready=None):
    from xxp_platform.sim_factory.install import install_sim_hardware

    world = install_sim_hardware()                 # 必须在导入 Debug_UI 之前
    # 工厂 Debug_UI 每帧往当前目录写 frame.jpg、自动对焦写 bottom_pos.txt（仓库里有同名文件）：换到孪生工作目录
    work = ROOT / "sil_data" / "twin" / "debug_cwd"
    work.mkdir(parents=True, exist_ok=True)
    os.chdir(work)

    from PyQt5.QtCore import QTimer
    from PyQt5.QtWidgets import QApplication
    from window.debug_liubo_all import Debug_UI
    from xxp_platform.sim_factory.monitor import maybe_show_monitor

    from window.crash_guard import install_excepthook
    install_excepthook("twin")
    app = QApplication(sys.argv)
    debug_UI = Debug_UI(debug_ui_queue, ui_debug_queue, debug_image_queue, image_debug_queue, mode='mainUICall')
    monitor = maybe_show_monitor(world, debug_UI)  # noqa: F841  保持引用
    if twin_ready is not None:
        # Debug_UI 的 100 ms 定时器至少跑过一次（date_folder 等在里面初始化）后才算就绪
        QTimer.singleShot(1500, twin_ready.set)
    app.exec_()


def open_image_processor(debug_image_queue, image_debug_queue, ui_image_queue, image_ui_queue):
    from image_processor_updown import ImageProcessor

    ImageProcessor(debug_image_queue, image_debug_queue, ui_image_queue, image_ui_queue)


def _ensure_mysql():
    sys.path.insert(0, str(ROOT / "tools"))
    import sil_mysql

    if not sil_mysql.port_open():
        print("[twin] 启动本机 MySQL ...")
    sil_mysql.start()


RESTART_FLAG = ROOT / "configs" / ".restart_requested"


def _load_params():
    """与工厂 main.py 相同：本机参数文件 + 当前料号配方写入环境变量（孪生自己设的目录 / 模型以孪生为准）。"""
    try:
        from xxp_platform import params as P
        r = P.apply_to_environ()
        print(f"[参数] {r['file']}：应用 {len(r['applied'])} 项" +
              (f"；料号 {r['recipe']}：配方 {len(r['recipe_applied'])} 项" if r.get('recipe') else ''))
        for e in r['errors']:
            print('[参数][警告]', e)
    except Exception as e:
        print(f'[参数][警告] 读取参数文件失败，全部用默认值：{e}')


if __name__ == '__main__':
    multiprocessing.freeze_support()
    _ORIG_ENV = dict(os.environ)        # 重启用（见 main.py）
    _twin_environ()
    _load_params()
    try:
        os.remove(RESTART_FLAG)
    except OSError:
        pass
    _ensure_mysql()
    print("=" * 70)
    print(" FOCtek xxp_ui — 工厂孪生 SIL（工厂三进程 + 仿真硬件 + MySQL）")
    print(f" 模型   {os.environ.get('XXP_MODEL_PATH', '(工厂默认 best.engine)')}")
    print(f" 结果   {os.environ['XXP_RESULT_ROOT']}")
    print(f" 原图   {os.environ['XXP_FTKPIC_ROOT']}")
    print(f" 日志   {os.environ['XXP_TWIN_LOG_DIR']}")
    print("=" * 70)

    exit_event = multiprocessing.Event()
    twin_ready = multiprocessing.Event()

    ui_debug_queue = Queue()
    debug_ui_queue = Queue()

    debug_image_queue = Queue()
    image_debug_queue = Queue()

    ui_image_queue = Queue()
    image_ui_queue = Queue()

    processor = Process(target=open_image_processor, args=(debug_image_queue, image_debug_queue, ui_image_queue, image_ui_queue))
    processor.start()

    ui = Process(target=openWindow, args=(ui_debug_queue, debug_ui_queue, ui_image_queue, image_ui_queue, exit_event, twin_ready))
    ui.start()

    debug = Process(target=openDebug, args=(debug_ui_queue, ui_debug_queue, debug_image_queue, image_debug_queue, twin_ready))
    debug.start()

    exit_event.wait()

    ui.terminate()
    debug.terminate()
    processor.terminate()

    # 管理员工具“保存并重启” / 主界面切换料号：等子进程退干净再拉起新实例（与工厂 main.py 相同）
    if RESTART_FLAG.exists():
        for p in (ui, debug, processor):
            p.join(timeout=10)
        import subprocess
        subprocess.Popen([sys.executable] + sys.argv, cwd=str(ROOT), env=_ORIG_ENV)
