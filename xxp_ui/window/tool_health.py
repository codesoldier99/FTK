# -*- coding: utf-8 -*-
"""系统健康检查（2026-12-10）：一键检查运行环境、模型、配准、参数、配方、数据库、磁盘空间、相机驱动。

    python -m window.tool_health            # 窗口
    python -m window.tool_health --text     # 只打印文字报告（日志打包也用这个）

每项给出 正常 / 注意 / 问题 + 怎么处理。检查只读，不改任何设置。
"""
from __future__ import annotations

import importlib
import json
import os
import platform
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OK, WARN, ERR, INFO = "正常", "注意", "问题", "信息"


@dataclass
class Item:
    level: str
    name: str
    detail: str
    fix: str = ""


def check_python() -> List[Item]:
    out = [Item(INFO, "Python", f"{platform.python_version()}  {sys.executable}")]
    need = [("PyQt5", "PyQt5.QtCore"), ("OpenCV", "cv2"), ("NumPy", "numpy"), ("PyTorch", "torch"), ("SAHI", "sahi"),
            ("Ultralytics", "ultralytics"), ("PyMySQL", "pymysql"), ("PyYAML", "yaml"), ("Matplotlib", "matplotlib")]
    bad = []
    vers = []
    for cn, mod in need:
        try:
            m = importlib.import_module(mod)
            v = getattr(m, "__version__", None) or getattr(m, "QT_VERSION_STR", None) or ""
            if mod == "PyQt5.QtCore":
                v = m.PYQT_VERSION_STR
            vers.append(f"{cn} {v}")
        except Exception as e:  # noqa: BLE001
            bad.append(f"{cn}（{e.__class__.__name__}）")
    if bad:
        out.append(Item(ERR, "运行库", "缺少或损坏：" + "、".join(bad),
                        "学习版：开始菜单 → 修复运行库；工厂机：运行 00_一键安装环境.bat"))
    else:
        out.append(Item(OK, "运行库", "，".join(vers)))
    return out


def check_gpu() -> List[Item]:
    try:
        import torch
        if torch.cuda.is_available():
            n = torch.cuda.get_device_name(0)
            free, tot = torch.cuda.mem_get_info()
            return [Item(OK, "显卡", f"{n}，显存可用 {free / 2**30:.1f} / {tot / 2**30:.1f} GB")]
        return [Item(INFO, "显卡", "没有可用的 NVIDIA 显卡，用 CPU 检测（每片约 6–10 秒）",
                     "工厂机应有显卡：检查显卡驱动和 CUDA 版 PyTorch")]
    except Exception as e:  # noqa: BLE001
        return [Item(WARN, "显卡", f"检查失败：{e}")]


def effective_env(environ=None) -> dict:
    """检测程序启动时实际看到的环境：参数文件 + 当前料号配方；学习版 / 孪生没有 TensorRT 时
    和 main_twin.py 一样改用 best.pt。工具单独打开时环境变量里没有这些，直接读会误报。"""
    env = dict(os.environ if environ is None else environ)
    try:
        from xxp_platform import params as P
        P.apply_to_environ(environ=env)
    except Exception:  # noqa: BLE001
        pass
    if (env.get("XXP_EDITION") == "home" or env.get("XXP_TWIN_SCENE")) and not env.get("XXP_MODEL_PATH"):
        import importlib.util
        try:
            trt = importlib.util.find_spec("tensorrt") is not None
        except Exception:  # noqa: BLE001
            trt = False
        if not trt:
            env.setdefault("XXP_MODEL_KEY", "old")
            env["XXP_MODEL_PATH"] = str(ROOT / "deploy" / "weights" / "best.pt")
    return env


def check_model(environ=None) -> List[Item]:
    env = effective_env(environ)
    key = env.get("XXP_MODEL_KEY", "new")
    p = env.get("XXP_MODEL_PATH", "").strip()
    if not p:
        p = env.get("XXP_MODEL_PATH_NEW" if key == "new" else "XXP_MODEL_PATH_OLD", "") or str(
            ROOT / "deploy" / "weights" / ("best.engine" if key == "new" else "ld_best.pt"))
    path = Path(p) if Path(p).is_absolute() else ROOT / p
    if not path.exists():
        alt = ROOT / "deploy" / "weights" / "best.pt"
        return [Item(ERR, "检测模型", f"模型文件不存在：{path}（模式 {key}）",
                     f"在“管理 → 全部参数 / 料号”里把模型路径改对" + (f"；本机有 {alt}" if alt.exists() else ""))]
    sz = path.stat().st_size / 2**20
    age = (time.time() - path.stat().st_mtime) / 86400
    lv = OK if sz > 1 else ERR
    return [Item(lv, "检测模型", f"{path.name}（{sz:.0f} MB，{time.strftime('%Y-%m-%d', time.localtime(path.stat().st_mtime))}，"
                                 f"{age:.0f} 天前），模式 {key}", "" if lv == OK else "模型文件太小，可能没拷完整")]


def check_homography() -> List[Item]:
    try:
        from Algorithm.Regis_Fusion.homography_loader import homography_config_path, load_homography_matrices
        p = Path(homography_config_path())
        H1, H3 = load_homography_matrices()
    except Exception as e:  # noqa: BLE001
        return [Item(ERR, "配准矩阵", f"读取失败：{e}", "用“配准标定向导”重新标定")]
    import numpy as np
    msgs, lv = [], OK
    for name, H in (("焦后", H1), ("焦前", H3)):
        H = np.asarray(H, float)
        a, b, c, d = H[0, 0], H[0, 1], H[1, 0], H[1, 1]
        s = abs(a * d - b * c) ** 0.5
        msgs.append(f"{name} 缩放 {s:.3f}")
        if abs(s - 1) > 0.05:
            lv = ERR
    ts = ""
    try:
        ts = json.loads(p.read_text(encoding="utf-8")).get("timestamp", "")
    except Exception:
        pass
    age = (time.time() - p.stat().st_mtime) / 86400
    if lv == OK and age > 180:
        lv = WARN
    return [Item(lv, "配准矩阵", f"{p.name}，标定时间 {ts or '未知'}（{age:.0f} 天前）；" + "，".join(msgs),
                 "" if lv == OK else ("缩放异常，配准可能失败：用“配准标定向导”重新标定" if lv == ERR else
                                      "超过半年没重新标定：换相机 / 调焦后务必重新标定"))]


def check_params() -> List[Item]:
    try:
        from xxp_platform import params as P
        vals, probs = P.read_file(P.params_file())
        out = []
        if probs:
            out.append(Item(WARN, "参数文件", f"{P.params_file().name}：" + "；".join(probs[:5]), "在“管理 → 全部参数”里修正后保存"))
        else:
            out.append(Item(OK, "参数文件", f"{P.params_file()}（改过 {len(vals)} 项）"))
        merged = P.current_values()
        merged.update(vals)
        pp = P.check_paths(merged)
        if pp:
            out.append(Item(WARN, "参数里的路径", "；".join(pp[:5]), "在“管理 → 全部参数”里把路径改成本机实际位置"))
        return out
    except Exception as e:  # noqa: BLE001
        return [Item(WARN, "参数文件", f"检查失败：{e}")]


def check_recipe() -> List[Item]:
    try:
        from xxp_platform import recipes as R
        part = R.selected_part_no()
        allr = R.list_recipes()
        if not part:
            return [Item(WARN if allr else INFO, "料号配方", f"还没选料号（共有 {len(allr)} 个配方）",
                         "主界面点“料号”选择本盘产品" if allr else "管理员在“管理 → 配方（料号）”里新建")]
        r = R.load(part)
        if r is None:
            return [Item(ERR, "料号配方", f"当前料号 {part} 的配方文件不存在", "重新选择料号")]
        if r.problems:
            return [Item(WARN, "料号配方", f"{part}：" + "；".join(r.problems[:4]), "在“管理 → 配方（料号）”里修正")]
        return [Item(OK, "料号配方", f"当前料号 {part}（{r.name}），配方 {len(r.params)} 项参数，共 {len(allr)} 个配方")]
    except Exception as e:  # noqa: BLE001
        return [Item(WARN, "料号配方", f"检查失败：{e}")]


def check_db() -> List[Item]:
    try:
        from window.report_data import db_connect
        t0 = time.time()
        con = db_connect()
        cur = con.cursor()
        n = {}
        for t in ("tray", "sample", "defection"):
            cur.execute(f"SELECT COUNT(*) FROM {t}")
            n[t] = cur.fetchone()[0]
        cur.execute("SELECT MAX(Detect_time) FROM tray")
        last = cur.fetchone()[0]
        con.close()
        port = os.environ.get("XXP_DB_PORT", "3306")
        return [Item(OK, "数据库", f"端口 {port} 连接正常（{(time.time() - t0) * 1000:.0f} ms）；{n['tray']} 盘、{n['sample']} 片、"
                                 f"{n['defection']} 条缺陷记录；最近一盘 {last or '无'}")]
    except Exception as e:  # noqa: BLE001
        return [Item(ERR, "数据库", f"连接失败：{e}",
                     "学习版：关掉所有程序重新打开（会自动启动数据库）；工厂机：检查 MySQL 服务是否启动、账号密码是否与参数一致")]


def _free_gb(p: Path) -> float:
    try:
        return shutil.disk_usage(str(p)).free / 2**30
    except OSError:
        return -1


def check_disk() -> List[Item]:
    from window.tool_common import default_results_root
    out = []
    root = default_results_root()
    free = _free_gb(root)
    lv = OK if free >= 20 else (WARN if free >= 5 else ERR)
    out.append(Item(lv, "结果目录空间", f"{root}：剩余 {free:.1f} GB",
                    "" if lv == OK else "清理旧的检测结果 / 原图（先备份），每盘结果约 0.5–1 GB"))
    try:
        t = root / f".write_test_{os.getpid()}"
        t.write_text("x", encoding="utf-8")
        t.unlink()
    except Exception as e:  # noqa: BLE001
        out.append(Item(ERR, "结果目录写入", f"{root} 不能写入：{e}", "检查目录权限，或在参数里把结果目录改到能写的位置"))
    n = 2 * len(os.path.join(str(root), "20261210_000000_000", "tray999_000000", "检测结果", "pos144_surface1_detect.jpg")) + 1
    if n > 255:
        out.append(Item(WARN, "结果目录路径长度", f"图片路径约 {n} 字符，超过数据库字段上限 255，样品会写库失败",
                        "把结果目录（XXP_RESULT_ROOT）设得短一些，例如 D:\\results"))
    sysd = Path(os.environ.get("SystemDrive", "C:") + "\\")
    fs = _free_gb(sysd)
    if 0 <= fs < 5:
        out.append(Item(WARN, "系统盘空间", f"{sysd} 剩余 {fs:.1f} GB", "系统盘太满会让程序和数据库变慢甚至出错"))
    return out


def check_logs() -> List[Item]:
    tot = 0
    for d in (ROOT / "logs", ROOT.parent / "userdata" / "logs"):
        if d.is_dir():
            for f in d.rglob("*"):
                try:
                    if f.is_file():
                        tot += f.stat().st_size
                except OSError:
                    pass
    lv = OK if tot < 5 * 2**30 else WARN
    return [Item(lv, "日志大小", f"{tot / 2**20:.0f} MB", "" if lv == OK else "日志超过 5 GB：用“日志打包”留存后清理旧日志")]


def check_camera() -> List[Item]:
    if os.environ.get("XXP_TWIN_SCENE"):
        return [Item(INFO, "相机", "学习版 / 孪生：使用仿真相机（自带整盘图片）")]
    import ctypes.util
    found = ctypes.util.find_library("MvCameraControl")
    cand = [Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Common Files" / "MVS" / "Runtime"]
    if found or any(p.exists() for p in cand):
        return [Item(OK, "相机驱动", f"海康 MVS 运行库：{found or cand[0]}")]
    return [Item(WARN, "相机驱动", "没有找到海康 MVS 运行库（MvCameraControl.dll）",
                 "工厂机请安装海康 MVS 客户端；学习版可忽略")]


def check_selfcheck() -> List[Item]:
    root = Path(os.environ.get("XXP_FTKPIC_ROOT", "E:/ftkpic")) / "selfcheck"
    if not root.is_dir():
        return [Item(INFO, "开盘自检", "还没有自检记录")]
    subs = sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)
    if not subs:
        return [Item(INFO, "开盘自检", "还没有自检记录")]
    age = (time.time() - subs[-1].stat().st_mtime) / 3600
    return [Item(OK if age < 24 else WARN, "开盘自检", f"最近一次 {subs[-1].name}（{age:.0f} 小时前）",
                 "" if age < 24 else "超过一天没做开盘自检：开盘前点主界面“自检”")]


CHECKS: List[Callable[[], List[Item]]] = [check_python, check_gpu, check_model, check_homography, check_params,
                                          check_recipe, check_db, check_disk, check_logs, check_camera, check_selfcheck]


def run_all(progress=None) -> List[Item]:
    out = []
    for i, fn in enumerate(CHECKS):
        if progress:
            progress(i, len(CHECKS), fn.__name__)
        try:
            out += fn()
        except Exception as e:  # noqa: BLE001
            out.append(Item(WARN, fn.__name__, f"检查本身出错：{e}"))
    return out


def text_report(items: List[Item]) -> str:
    lines = [f"系统健康检查  {time.strftime('%Y-%m-%d %H:%M:%S')}  {platform.platform()}", f"程序目录 {ROOT}", ""]
    for it in items:
        lines.append(f"[{it.level}] {it.name}：{it.detail}" + (f"\n        处理：{it.fix}" if it.fix else ""))
    n = {k: sum(1 for i in items if i.level == k) for k in (ERR, WARN)}
    lines += ["", f"问题 {n[ERR]} 项，注意 {n[WARN]} 项"]
    return "\n".join(lines)


# ---------------------------------------------------------------- 窗口
def _window():
    from PyQt5.QtCore import QThread, pyqtSignal
    from PyQt5.QtWidgets import QHBoxLayout
    from window import theme as T
    from window import tool_common as C

    class Worker(QThread):
        done = pyqtSignal(list)
        prog = pyqtSignal(str)

        def run(self):
            self.done.emit(run_all(lambda i, n, name: self.prog.emit(f"检查中 {i + 1}/{n}…")))

    class Health(C.ToolWindow):
        def __init__(self):
            super().__init__("系统健康检查", "一键检查运行环境、检测模型、配准矩阵、参数、料号配方、数据库、磁盘空间、相机驱动。"
                             "只读检查，不改任何设置。出问题时按“处理”一栏操作，或把报告发给开发人员。",
                             design=(1100, 760))
            h = QHBoxLayout()
            self.btn = C.button("重新检查", self.run, "refresh", primary=True)
            h.addWidget(self.btn)
            h.addWidget(C.button("复制报告", self.copy, "copy"))
            h.addWidget(C.button("保存报告…", self.save, "file-export"))
            h.addStretch(1)
            self.body.addLayout(h)
            self.tbl = C.new_table()
            self.tbl.setWordWrap(True)
            self.body.addWidget(self.tbl, 1)
            self.items: List[Item] = []
            self.run()

        def run(self):
            self.btn.setEnabled(False)
            self.w = Worker(self)
            self.w.prog.connect(lambda s: self.say(s))
            self.w.done.connect(self.show_items)
            self.w.start()

        def show_items(self, items):
            self.items = items
            col = {OK: T.SUCCESS, WARN: T.WARNING, ERR: T.DANGER, INFO: T.TEXT_MUTED}
            mark = {OK: "✓ 正常", WARN: "! 注意", ERR: "✗ 问题", INFO: "· 信息"}
            C.fill_table(self.tbl, ["状态", "项目", "情况", "处理"],
                         [(mark[i.level], i.name, i.detail, i.fix) for i in items], colors=[col[i.level] for i in items])
            self.tbl.resizeRowsToContents()
            ne = sum(1 for i in items if i.level == ERR)
            nw = sum(1 for i in items if i.level == WARN)
            self.say("全部正常。" if not (ne or nw) else f"问题 {ne} 项，注意 {nw} 项。", "ok" if not (ne or nw) else ("err" if ne else "warn"))
            self.btn.setEnabled(True)

        def copy(self):
            from PyQt5.QtWidgets import QApplication
            QApplication.clipboard().setText(text_report(self.items))
            self.say("报告已复制，可以直接粘贴到微信 / 邮件。", "ok")

        def save(self):
            f = C.ask_save(self, "保存报告", "health/export", f"健康检查_{time.strftime('%Y%m%d_%H%M')}.txt", "文本 (*.txt)")
            if f:
                f.write_text(text_report(self.items), encoding="utf-8")
                self.say(f"已保存 {f}", "ok")

    return Health()


def main():
    if "--text" in sys.argv:
        print(text_report(run_all()))
        return
    from window import tool_common as C
    C.run_tool(_window)


if __name__ == "__main__":
    main()
