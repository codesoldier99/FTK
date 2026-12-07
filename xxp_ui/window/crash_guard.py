# -*- coding: utf-8 -*-
"""Qt 进程的全局异常钩子。

PyQt5 ≥ 5.5：槽函数里未捕获的异常会直接 abort 整个进程（Windows 退出码 0xC0000409，窗口闪退）。
装上这个钩子后，异常只打印 / 写日志，进程继续运行。
"""
import datetime
import os
import sys
import traceback


def install_excepthook(tag: str, log_dir: str = None):
    log_dir = log_dir or os.environ.get("XXP_CRASH_LOG_DIR") or os.path.join(os.getcwd(), "logs")

    def _hook(exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        print(f"[{stamp}] [未捕获异常:{tag}]\n{text}", file=sys.stderr, flush=True)
        try:
            os.makedirs(log_dir, exist_ok=True)
            with open(os.path.join(log_dir, f"uncaught_{tag}.log"), "a", encoding="utf-8") as f:
                f.write(f"[{stamp}]\n{text}\n")
        except Exception:
            pass

    sys.excepthook = _hook
    return _hook
