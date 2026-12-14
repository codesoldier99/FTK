# -*- coding: utf-8 -*-
"""学习版启动器（开始菜单 / 桌面快捷方式指向这里，用 pythonw.exe 运行，不弹黑色窗口）。

  home_launch.py               启动检测软件（工厂界面 + 仿真设备 + 自带整盘图片）
  home_launch.py --monitor     同上，并显示「设备仿真监视 / 故障注入」窗口（教学用）
  home_launch.py --toolbox     只打开工具箱（复核、标注、判图……）
  home_launch.py --setup       重新安装 / 修复运行库
  home_launch.py --stop-db     停止本程序的数据库（卸载时调用）

所有数据都在安装目录里：数据库 userdata/mysql_data，检测结果 app/sil_data/twin/results，日志 userdata/logs。
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parent
BASE = APP.parent
PYDIR = Path(sys.executable).parent
PY = PYDIR / "python.exe"
USERDATA = BASE / "userdata"
LOGS = USERDATA / "logs"
CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_CONSOLE = 0x00000010


def msgbox(text: str, title: str = "FOCtek AOI 学习版", flags: int = 0x40) -> int:
    try:
        return ctypes.windll.user32.MessageBoxW(None, text, title, flags)
    except Exception:
        print(text)
        return 1


def home_environ() -> dict:
    env = dict(os.environ)
    for k in ("PYTHONPATH", "PYTHONHOME", "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH"):
        env.pop(k, None)
    scene = BASE / "data" / "示例整盘"
    env.update({
        "XXP_EDITION": "home",
        "XXP_MYSQL_HOME": str(BASE / "mysql"),
        "XXP_MYSQL_DATA": str(USERDATA / "mysql_data"),
        "XXP_DB_PORT": env.get("XXP_DB_PORT") or "13306",      # 不占用电脑上可能已有的 MySQL 3306
        "XXP_TWIN_SCENE": str(scene),
        "XXP_ADDON_DIR": str(USERDATA / "addons"),
        "XXP_USERDATA": str(USERDATA),
        "XXP_TWIN_TIME_SCALE": env.get("XXP_TWIN_TIME_SCALE") or "0.3",
        "XXP_TWIN_MONITOR": "1" if "--monitor" in sys.argv else "0",
        "XXP_TWIN_LOG_DIR": str(LOGS / "仿真日志" / time.strftime("%Y%m%d_%H%M%S")),
        "PYTHONIOENCODING": "utf-8",
        "PYTHONPYCACHEPREFIX": str(USERDATA / "pycache"),
        "KMP_DUPLICATE_LIB_OK": "TRUE",
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
    })
    return env


def deps_ok() -> bool:
    return (PYDIR / ".deps_ok").exists()


def run_setup() -> int:
    """在新的命令行窗口里运行 setup_env.py（能看到下载进度）。"""
    return subprocess.call([str(PY), str(HERE / "setup_env.py"), "--pause"], cwd=str(APP),
                           env=home_environ(), creationflags=CREATE_NEW_CONSOLE)


def main() -> int:
    LOGS.mkdir(parents=True, exist_ok=True)
    if "--setup" in sys.argv:
        return run_setup()
    if "--stop-db" in sys.argv:
        if not deps_ok():
            return 0
        return subprocess.call([str(PY), str(APP / "tools" / "sil_mysql.py"), "stop"], cwd=str(APP),
                               env=home_environ(), creationflags=CREATE_NO_WINDOW, timeout=60)
    if not deps_ok():
        if msgbox("运行库还没有装好（第一次安装时可能被中断了）。\n\n点“确定”现在下载安装（约 350 MB，使用国内镜像），点“取消”退出。",
                  flags=0x41) != 1:
            return 1
        if run_setup() != 0 or not deps_ok():
            return 1
    env = home_environ()
    if "--toolbox" in sys.argv:
        args = ["-m", "window.toolbox"]
        log = LOGS / "toolbox.log"
    else:
        args = ["-u", "main_twin.py"]
        log = LOGS / f"run_{time.strftime('%Y%m%d_%H%M%S')}.log"
    with open(log, "w", encoding="utf-8", errors="replace") as f:
        p = subprocess.Popen([str(PY)] + args, cwd=str(APP), env=env, stdout=f, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
        t0 = time.time()
        rc = p.wait()
    if rc != 0 and time.time() - t0 < 60:
        tail = ""
        try:
            tail = "\n".join(log.read_text(encoding="utf-8", errors="replace").splitlines()[-12:])
        except Exception:
            pass
        msgbox(f"程序没有正常启动（退出码 {rc}）。\n\n日志：{log}\n\n最后几行：\n{tail}\n\n"
               "可以试试开始菜单里的「修复运行库」；仍然不行请把这个窗口截图发给管理员。", flags=0x10)
    return rc


if __name__ == "__main__":
    sys.exit(main())
