# 高分屏：按 Windows 显示缩放比例自动缩放界面（100% 的工控屏不受影响），须在创建 QApplication 之前
from xxp_platform.runtime.qt_env import enable_high_dpi as _enable_high_dpi
_enable_high_dpi()
import multiprocessing
import os
import sys

from PyQt5.QtWidgets import QApplication
from multiprocessing import Process, Queue

from image_processor_updown import ImageProcessor
from window.login import Login
from window.debug_liubo_all  import Debug_UI
from window.crash_guard import install_excepthook


def openWindow(ui_debug_queue, debug_ui_queue,ui_image_queue,image_ui_queue,exit_event):
    install_excepthook('ui')   # 槽函数异常只记日志，不让主界面闪退
    app = QApplication(sys.argv)
    login = Login(ui_debug_queue, debug_ui_queue,ui_image_queue,image_ui_queue,exit_event)

    sys.exit(app.exec_())

def openDebug(debug_ui_queue,ui_debug_queue,debug_image_queue,image_debug_queue):
    install_excepthook('debug')
    app = QApplication(sys.argv)
    debug_UI = Debug_UI(debug_ui_queue,ui_debug_queue,debug_image_queue,image_debug_queue,mode='mainUICall')
    app.exec_()

def open_image_processor(debug_image_queue, image_debug_queue,ui_image_queue,image_ui_queue):
    ImageProcessor(debug_image_queue, image_debug_queue,ui_image_queue,image_ui_queue)





RESTART_FLAG = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'configs', '.restart_requested')


def _load_params():
    """全部参数表（xxp_platform/params.py）：本机参数文件 configs/params.local.yaml 写入环境变量，
    三个子进程继承同一份参数。启动前已设置的环境变量（bat / 测试）优先。"""
    try:
        from xxp_platform import params as P
        r = P.apply_to_environ()
        print(f"[参数] {r['file']}：应用 {len(r['applied'])} 项" +
              (f"；外部已设置 {len(r['external'])} 项（以外部为准）" if r['external'] else ''))
        if r.get('recipe'):
            print(f"[料号] {r['recipe']}：配方覆盖 {len(r['recipe_applied'])} 项产品参数")
        for e in r['errors']:
            print('[参数][警告]', e)
    except Exception as e:      # 参数文件坏了也要能开机：全部按默认值
        print(f'[参数][警告] 读取参数文件失败，全部用默认值：{e}')


if __name__ == '__main__':
    # 重启时用“应用参数之前”的环境拉起新实例：否则新实例把上次写进环境变量的参数当成“外部设置”，
    # 刚保存的参数 / 刚切换的料号都不生效
    _ORIG_ENV = dict(os.environ)
    _load_params()
    try:
        os.remove(RESTART_FLAG)
    except OSError:
        pass
    exit_event = multiprocessing.Event()

    ui_debug_queue = Queue()
    debug_ui_queue = Queue()

    debug_image_queue = Queue()
    image_debug_queue = Queue()

    ui_image_queue = Queue()
    image_ui_queue = Queue()



    # 启动图像处理进程
    processor = Process(target=open_image_processor, args=(debug_image_queue, image_debug_queue,ui_image_queue,image_ui_queue))
    processor.start()



    ui = Process(target=openWindow, args=(ui_debug_queue, debug_ui_queue,ui_image_queue,image_ui_queue,exit_event))
    ui.start()
    #
    debug = Process(target=openDebug, args=(debug_ui_queue,ui_debug_queue,debug_image_queue,image_debug_queue))
    debug.start()
    #
    exit_event.wait()

    ui.terminate()
    debug.terminate()
    processor.terminate()

    # 管理员工具“保存并重启”：主界面写重启标记后退出，这里等子进程退干净（释放相机 / 串口）再拉起新实例
    if os.path.exists(RESTART_FLAG):
        for p in (ui, debug, processor):
            p.join(timeout=10)
        import subprocess
        subprocess.Popen([sys.executable] + sys.argv, cwd=os.path.dirname(os.path.abspath(__file__)), env=_ORIG_ENV)

