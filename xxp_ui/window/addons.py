# -*- coding: utf-8 -*-
"""按需安装的开源附加工具（2026-12-10）。第一次使用时从国内镜像下载到独立目录，之后直接打开。

    python -m window.addons labelme [--folder 图片目录]

* 每个附加工具装在自己的目录（XXP_ADDON_DIR/<名字>，学习版在 userdata/addons），用 pip --target 隔离：
  不改动检测软件自己的运行库，卸载 = 删掉这个目录。
* 在独立进程里运行，PYTHONPATH 指向它自己的目录；许可证（如 LabelMe 是 GPL-3.0）随工具本身，
  本软件不修改、不内嵌其代码。
新增一个附加工具：在 ADDONS 里加一条 Addon(...)。
"""
from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from PyQt5.QtCore import QProcess, Qt
from PyQt5.QtWidgets import QApplication, QDialog, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MIRRORS = [
    ("清华大学", "https://pypi.tuna.tsinghua.edu.cn/simple"),
    ("阿里云", "https://mirrors.aliyun.com/pypi/simple/"),
    ("华为云", "https://mirrors.huaweicloud.com/repository/pypi/simple"),
    ("中国科学技术大学", "https://mirrors.ustc.edu.cn/pypi/simple"),
]


@dataclass
class Addon:
    key: str
    name: str
    pip: List[str]                 # pip 安装参数（包名 + 版本）
    module: str                    # python -m <module> 启动
    license: str
    homepage: str
    size_mb: int
    desc: str
    args: List[str] = field(default_factory=list)


ADDONS = {
    "labelme": Addon(
        "labelme", "LabelMe 图像标注", ["labelme==7.11.1"], "labelme", "GPL-3.0", "https://github.com/wkentaro/labelme",
        450, "多边形 / 矩形 / 点标注，结果保存为与图片同名的 JSON；支持 AI 辅助分割（第一次用时另下载模型）。装好后约占 1.1 GB 硬盘。",
        args=["--labels", str(ROOT / "configs" / "labelme_labels.txt")]),
}


def addon_root() -> Path:
    return Path(os.environ.get("XXP_ADDON_DIR") or (ROOT / "sil_data" / "addons"))


def addon_dir(a: Addon) -> Path:
    return addon_root() / a.key


def installed(a: Addon) -> bool:
    return (addon_dir(a) / ".installed").exists()


def py_exe() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").exists():
        return str(exe.with_name("python.exe"))
    return str(exe)


def gui_py() -> str:
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return str(w if w.exists() else exe)


def addon_env(a: Addon) -> dict:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(addon_dir(a))
    env["QT_API"] = "pyside6"
    for k in ("QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH"):
        env.pop(k, None)            # 检测软件的 PyQt5 插件路径会让 PySide6 找错插件
    return env


BOOT = ("import sys, runpy; d = sys.argv[1]; m = sys.argv[2]; sys.path.insert(0, d); "
        "sys.argv = [m] + sys.argv[3:]; runpy.run_module(m, run_name='__main__', alter_sys=True)")


def launch(a: Addon, folder: Optional[str] = None) -> bool:
    # 学习版的嵌入式 Python 有 ._pth 文件，不认 PYTHONPATH：用一小段启动代码把附加工具目录放到最前面
    args = ["-c", BOOT, str(addon_dir(a)), a.module]
    if folder:
        args.append(folder)
    args += a.args
    log = ROOT / "logs" / "tools" / f"addon_{a.key}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "w", encoding="utf-8", errors="replace") as f:
        subprocess.Popen([gui_py()] + args, cwd=str(folder or ROOT), env=addon_env(a), stdout=f, stderr=subprocess.STDOUT,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return True


class InstallDialog(QDialog):
    """依次尝试国内镜像安装，实时显示 pip 输出。"""

    def __init__(self, a: Addon, parent=None):
        super().__init__(parent)
        self.a = a
        self.ok = False
        self.mirror_i = 0
        self.setWindowTitle(f"安装 {a.name}")
        self.resize(760, 460)
        v = QVBoxLayout(self)
        self.lb = QLabel(f"正在从国内镜像下载 {a.name}（约 {a.size_mb} MB）……")
        v.addWidget(self.lb)
        self.out = QPlainTextEdit()
        self.out.setReadOnly(True)
        v.addWidget(self.out, 1)
        h = QHBoxLayout()
        h.addStretch(1)
        self.btn = QPushButton("取消")
        self.btn.clicked.connect(self._cancel)
        h.addWidget(self.btn)
        v.addLayout(h)
        try:
            from window.theme import style_dialog
            style_dialog(self, design=(760, 460), min_size=(560, 360), fill=0.6)
        except Exception:
            pass
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(self._done)
        self._next()

    def _next(self):
        if self.mirror_i >= len(MIRRORS):
            self.lb.setText("所有镜像都没有下载成功。请检查网络后重试（校园网请先登录）。")
            self.btn.setText("关闭")
            return
        name, url = MIRRORS[self.mirror_i]
        self.lb.setText(f"正在从 {name} 镜像下载 {self.a.name}（约 {self.a.size_mb} MB）……")
        d = addon_dir(self.a)
        d.mkdir(parents=True, exist_ok=True)
        args = ["-m", "pip", "install", "--target", str(d), "--upgrade", "--no-cache-dir", "--prefer-binary",
                "--disable-pip-version-check", "--no-warn-script-location", "-i", url,
                "--trusted-host", url.split("/")[2], "--timeout", "60", "--retries", "3"] + self.a.pip
        self.out.appendPlainText(f"$ pip install {' '.join(self.a.pip)}  （{name}）")
        self.proc.start(py_exe(), args)

    def _read(self):
        t = bytes(self.proc.readAllStandardOutput()).decode("utf-8", "replace")
        for line in t.splitlines():
            if line.strip():
                self.out.appendPlainText(line.rstrip())

    def _done(self, code, _status):
        if code == 0:
            (addon_dir(self.a) / ".installed").write_text(" ".join(self.a.pip), encoding="utf-8")
            self.ok = True
            self.lb.setText("安装完成。")
            self.accept()
            return
        self.out.appendPlainText(f"（退出码 {code}，换下一个镜像）")
        self.mirror_i += 1
        self._next()

    def _cancel(self):
        if self.proc.state() != QProcess.NotRunning:
            self.proc.kill()
        self.reject()


def ensure_and_launch(key: str, folder: Optional[str] = None, parent=None) -> bool:
    a = ADDONS[key]
    if not installed(a):
        r = QMessageBox.question(
            parent, a.name,
            f"{a.name} 是开源软件（许可证 {a.license}，{a.homepage}）。\n\n{a.desc}\n\n"
            f"第一次使用需要从国内镜像下载约 {a.size_mb} MB，装在：\n{addon_dir(a)}\n\n现在下载吗？")
        if r != QMessageBox.Yes:
            return False
        dlg = InstallDialog(a, parent)
        dlg.exec_()
        if not dlg.ok:
            return False
    return launch(a, folder)


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("key", choices=sorted(ADDONS))
    ap.add_argument("--folder")
    args, _ = ap.parse_known_args()
    try:
        from xxp_platform.runtime.qt_env import enable_high_dpi
        enable_high_dpi()
    except Exception:
        pass
    app = QApplication.instance() or QApplication(sys.argv)
    try:
        from window.theme import apply_app_theme
        apply_app_theme(app)
    except Exception:
        pass
    ok = ensure_and_launch(args.key, args.folder)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
