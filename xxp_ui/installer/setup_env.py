# -*- coding: utf-8 -*-
"""学习版安装第二步：下载并安装运行库（只用 Python 标准库，安装包自带的嵌入式 Python 运行）。

安装程序（Inno Setup）解压完文件后自动运行本脚本；以后也可以从开始菜单「修复运行库」再运行。

  1. 用安装包自带的 pip 安装包（python/_bootstrap/pip-*.whl）把 pip 装进嵌入式 Python；
  2. 按 installer/requirements-home.txt 安装运行库，依次尝试国内镜像：清华 → 阿里云 → 华为云 → 中科大；
     安装包旁边有 wheels 文件夹时（离线包，实验室批量安装用）直接用它，不联网；
  3. 逐个导入检查，全部通过后写 python/.deps_ok。

退出码：0 成功，1 失败（窗口停住，让用户截图）。
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent            # <安装目录>/app/installer
APP = HERE.parent                                  # <安装目录>/app
BASE = APP.parent                                  # <安装目录>
PY = Path(sys.executable)
PYDIR = PY.parent
REQ = HERE / "requirements-home.txt"
MARK = PYDIR / ".deps_ok"

MIRRORS = [
    ("清华大学", "https://pypi.tuna.tsinghua.edu.cn/simple"),
    ("阿里云", "https://mirrors.aliyun.com/pypi/simple/"),
    ("华为云", "https://mirrors.huaweicloud.com/repository/pypi/simple"),
    ("中国科学技术大学", "https://mirrors.ustc.edu.cn/pypi/simple"),
]
CHECK_IMPORTS = ["numpy", "cv2", "PyQt5.QtWidgets", "PyQt5.QtSvg", "torch", "torchvision", "ultralytics", "sahi",
                 "pymysql", "yaml", "pandas", "scipy", "shapely", "serial", "sympy"]


def say(msg: str = "") -> None:
    print(msg, flush=True)


def req_hash() -> str:
    return hashlib.sha1(REQ.read_bytes()).hexdigest()[:12]


def run(args, **kw) -> int:
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    env["PIP_NO_WARN_SCRIPT_LOCATION"] = "1"
    for k in ("PIP_INDEX_URL", "PIP_EXTRA_INDEX_URL", "PYTHONPATH", "PYTHONHOME"):
        env.pop(k, None)
    return subprocess.call([str(PY)] + list(args), env=env, **kw)


def has_pip() -> bool:
    return subprocess.call([str(PY), "-m", "pip", "--version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0


def ensure_pip() -> bool:
    if has_pip():
        return True
    boot = PYDIR / "_bootstrap"
    wheels = sorted(boot.glob("pip-*.whl"))
    if not wheels:
        say("[错误] 安装包里缺少 pip（python/_bootstrap/pip-*.whl）。请重新下载安装包。")
        return False
    say("· 安装 pip（安装包自带，不联网）……")
    # 用 -c 调 pip（直接运行 whl/pip 会触发 pip 的“Windows 上不能自己改自己”保护）
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from pip._internal.cli.main import main; "
            "sys.exit(main(['install', '--no-index', '--find-links', sys.argv[2], 'pip']))")
    rc = run(["-c", code, str(wheels[-1]), str(boot)])
    return rc == 0 and has_pip()


def offline_dir():
    for d in (BASE / "wheels", BASE.parent / "wheels"):
        if d.is_dir() and any(d.glob("*.whl")):
            return d
    return None


def install_requirements() -> bool:
    common = ["-m", "pip", "install", "-r", str(REQ), "--no-cache-dir", "--prefer-binary", "--only-binary=:all:",
              "--no-warn-script-location", "--progress-bar", "on"]
    off = offline_dir()
    if off is not None:
        say(f"· 发现离线运行库文件夹 {off}，不联网安装……")
        if run(common + ["--no-index", "--find-links", str(off)]) == 0:
            return True
        say("  离线安装没有成功，改为从国内镜像下载。")
    for name, url in MIRRORS:
        host = url.split("/")[2]
        say("")
        say(f"· 从 {name} 镜像下载运行库（约 350 MB，网速 2 MB/s 时大约 3 分钟）……")
        t0 = time.time()
        rc = run(common + ["-i", url, "--trusted-host", host, "--timeout", "60", "--retries", "5"])
        if rc == 0:
            say(f"  完成，用时 {time.time() - t0:.0f} 秒。")
            return True
        say(f"  {name} 镜像没有成功（退出码 {rc}），换下一个镜像。")
    return False


def verify() -> list:
    bad = []
    for m in CHECK_IMPORTS:
        rc = subprocess.call([str(PY), "-c", f"import {m}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if rc != 0:
            bad.append(m)
    return bad


def main() -> int:
    os.system("")                 # 让 Windows 控制台支持颜色 / 中文刷新
    say("=" * 64)
    say("  FOCtek AOI 学习版 —— 安装运行库（第 2 步，共 2 步）")
    say("=" * 64)
    say(f"安装目录：{BASE}")
    if MARK.exists() and MARK.read_text(encoding="utf-8").strip() == req_hash() and not verify():
        say("运行库已经装好，不需要重复安装。")
        return 0
    if not ensure_pip():
        return fail("pip 安装失败")
    if not install_requirements():
        return fail("所有镜像都没有下载成功。请检查网络（校园网可能需要先登录），然后在开始菜单点「修复运行库」重试")
    say("")
    say("· 检查运行库……")
    bad = verify()
    if bad:
        return fail("以下模块导入失败：" + "、".join(bad))
    MARK.write_text(req_hash(), encoding="utf-8")
    say("")
    say("全部完成！现在可以从桌面或开始菜单启动「FOCtek AOI 学习版」。")
    if "--pause" in sys.argv:
        input("按回车键关闭本窗口……")
    return 0


def fail(why: str) -> int:
    say("")
    say("!" * 64)
    say(f"  安装运行库没有完成：{why}。")
    say("  已经安装好的部分会保留，下次重试只补缺的部分。")
    say("  如果反复失败，请把这个窗口截图发给老师或管理员。")
    say("!" * 64)
    if "--no-pause" not in sys.argv:
        input("按回车键关闭本窗口……")
    return 1


if __name__ == "__main__":
    sys.exit(main())
