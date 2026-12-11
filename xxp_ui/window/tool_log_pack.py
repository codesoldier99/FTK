# -*- coding: utf-8 -*-
"""日志一键打包（2026-12-10）：出问题时把日志、参数、配方、配准、最近几盘的相机质量与检测明细、系统健康报告
打成一个 zip，放到桌面，直接发给开发人员。

    python -m window.tool_log_pack            # 窗口
    python -m window.tool_log_pack --days 3   # 直接打包

默认不带图片（太大）；需要时勾选“附带最近一盘的结果图”。包里会有本机路径，不含密码（数据库密码不写进包）。
"""
from __future__ import annotations

import io
import os
import sys
import time
import zipfile
from pathlib import Path
from typing import Callable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MAX_FILE = 50 * 2**20         # 单个日志超过 50 MB 只取末尾 50 MB


def log_dirs() -> List[Path]:
    return [d for d in (ROOT / "logs", ROOT.parent / "userdata" / "logs") if d.is_dir()]


def collect(days: int = 3, trays: int = 3, with_images: bool = False) -> List[Tuple[str, Path]]:
    """要打包的 (包内路径, 文件)。"""
    since = time.time() - days * 86400
    out: List[Tuple[str, Path]] = []
    for d in log_dirs():
        tag = "userdata_logs" if d.parent.name == "userdata" else "logs"
        for f in d.rglob("*"):
            try:
                if f.is_file() and f.stat().st_mtime >= since:
                    out.append((f"{tag}/{f.relative_to(d).as_posix()}", f))
            except OSError:
                pass
    for rel in ("configs/params.local.yaml", "configs/tools.yaml", "Algorithm/Regis_Fusion/homography_config.json"):
        if (ROOT / rel).exists():
            out.append((f"配置/{Path(rel).name}", ROOT / rel))
    for f in sorted((ROOT / "configs" / "recipes").glob("*.yaml")):
        out.append((f"配置/recipes/{f.name}", f))
    for f in (ROOT.parent / "版本.txt", ROOT.parent / "userdata" / "setup_env.log"):
        if f.exists():
            out.append((f"安装/{f.name}", f))
    try:
        from window.tool_common import default_results_root, find_trays
        for t in find_trays(default_results_root())[-trays:]:
            base = f"最近几盘/{t.path.parent.name}_{t.name}"
            for sub in ("相机质量", "检测明细"):
                for f in sorted((t.path / sub).glob("*")):
                    if f.is_file():
                        out.append((f"{base}/{sub}/{f.name}", f))
        if with_images:
            ts = find_trays(default_results_root())
            if ts:
                for f in sorted((ts[-1].path / "检测结果").glob("*_surface*.jpg"))[:400]:
                    out.append((f"最近一盘结果图/{f.name}", f))
    except Exception:
        pass
    return out


def env_report() -> str:
    keys = sorted(k for k in os.environ if k.startswith("XXP_") and "PASSWORD" not in k)
    lines = [f"打包时间 {time.strftime('%Y-%m-%d %H:%M:%S')}", f"程序目录 {ROOT}", f"Python {sys.version}", "",
             "生效的 XXP_ 环境变量（不含密码）："] + [f"  {k}={os.environ[k]}" for k in keys]
    try:
        from importlib import metadata
        pk = sorted(f"{d.metadata['Name']}=={d.version}" for d in metadata.distributions() if d.metadata.get("Name"))
        lines += ["", f"已安装的包（{len(pk)}）："] + ["  " + p for p in pk]
    except Exception:
        pass
    return "\n".join(lines)


def pack(dest: Optional[Path] = None, days: int = 3, trays: int = 3, with_images: bool = False,
         progress: Optional[Callable[[str], None]] = None) -> Path:
    dest = Path(dest or (Path.home() / "Desktop"))
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / f"AOI日志包_{os.environ.get('COMPUTERNAME', 'PC')}_{time.strftime('%Y%m%d_%H%M%S')}.zip"
    files = collect(days, trays, with_images)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for i, (arc, f) in enumerate(files):
            if progress and i % 25 == 0:
                progress(f"打包 {i + 1}/{len(files)}")
            try:
                sz = f.stat().st_size
                if sz > MAX_FILE:
                    with open(f, "rb") as fh:
                        fh.seek(sz - MAX_FILE)
                        z.writestr(arc + ".末尾50MB", fh.read())
                else:
                    z.write(f, arc)
            except OSError:
                continue
        if progress:
            progress("生成系统健康报告…")
        try:
            from window.tool_health import run_all, text_report
            z.writestr("系统健康检查.txt", text_report(run_all()).encode("utf-8"))
        except Exception as e:  # noqa: BLE001
            z.writestr("系统健康检查.txt", f"生成失败：{e}".encode("utf-8"))
        z.writestr("运行环境.txt", env_report().encode("utf-8"))
        z.writestr("说明.txt", ("FOCtek AOI 日志包。请连同问题描述（什么时候、做了什么、看到什么提示）一起发给开发人员。\n"
                                f"包含最近 {days} 天的日志、参数、配方、配准矩阵、最近 {trays} 盘的相机质量和检测明细。\n").encode("utf-8"))
    return path


def _window():
    from PyQt5.QtWidgets import QCheckBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QSpinBox
    from window import tool_common as C

    class LogPack(C.ToolWindow):
        def __init__(self):
            super().__init__("日志一键打包", "出问题时点一下：把日志、参数、配方、配准、最近几盘的相机质量与检测明细、"
                             "系统健康报告打成一个压缩包放到桌面，直接发给开发人员。不含数据库密码。",
                             design=(820, 560), min_size=(640, 420))
            f = QFormLayout()
            self.sp_days = QSpinBox(); self.sp_days.setRange(1, 60); self.sp_days.setValue(3); self.sp_days.setSuffix(" 天")
            self.sp_trays = QSpinBox(); self.sp_trays.setRange(0, 50); self.sp_trays.setValue(3); self.sp_trays.setSuffix(" 盘")
            self.cb_img = QCheckBox("附带最近一盘的结果图（会大很多，约 100–300 MB）")
            h = QHBoxLayout()
            self.ed = QLineEdit(str(C.remember("logpack/dir", default=str(Path.home() / "Desktop"))))
            h.addWidget(self.ed, 1); h.addWidget(C.button("选择…", self._pick, "folder-open"))
            f.addRow("日志范围：最近", self.sp_days)
            f.addRow("检测记录：最近", self.sp_trays)
            f.addRow("", self.cb_img)
            f.addRow("保存到", h)
            self.body.addLayout(f)
            h = QHBoxLayout()
            h.addWidget(C.button("打包", self.run, "file-zip", primary=True)); h.addStretch(1)
            self.body.addLayout(h)
            self.lb = QLabel(""); self.lb.setWordWrap(True)
            self.body.addWidget(self.lb)
            self.body.addStretch(1)
            n = len(collect(3, 3, False))
            self.say(f"默认会打包约 {n} 个文件。")

        def _pick(self):
            d = C.ask_dir(self, "保存到", "logpack/dir", Path(self.ed.text()))
            if d:
                self.ed.setText(str(d))

        def run(self):
            C.remember("logpack/dir", self.ed.text())
            try:
                p = pack(Path(self.ed.text()), self.sp_days.value(), self.sp_trays.value(), self.cb_img.isChecked(),
                         progress=lambda s: self.say(s))
            except Exception as e:  # noqa: BLE001
                self.say(f"打包失败：{e}", "err")
                return
            self.lb.setText(f"已生成 <b>{p.name}</b>（{p.stat().st_size / 2**20:.1f} MB）<br>{p.parent}")
            self.say("完成。把这个压缩包连同问题描述一起发给开发人员。", "ok")
            C.open_path(p.parent)

    return LogPack()


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int)
    ap.add_argument("--out")
    a, _ = ap.parse_known_args()
    if a.days:
        print(pack(Path(a.out) if a.out else None, a.days, progress=print))
        return
    from window import tool_common as C
    C.run_tool(_window)


if __name__ == "__main__":
    main()
