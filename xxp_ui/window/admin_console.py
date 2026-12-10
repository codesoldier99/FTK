# -*- coding: utf-8 -*-
"""管理员工具（2026-12-09）。

界面分层（视觉检测设备的通常做法）：
  * 主界面 = 操作员：开始 / 停止 / 自检 / 历史 / 统计。按钮少、不会误碰到标定类功能。
  * 管理员工具 = 工程师 / 设备管理员（管理员登录后工具栏出现“管理”）：
      1. 设备调试：自检、三相机对中（实时）、拍摄位置补偿 / 撤销、Debug 调试窗口、平台点位
      2. 配方（料号）：每个料号的产品参数；新建 / 复制 / 删除 / 设为当前 / 导入导出（window/recipe_ui.py）
      3. 全部参数：全部运行参数（Mission Planner 式参数表，window/param_editor.py）
      4. 离线工具：历史数据三相机对中检查、打开结果 / 原图 / 自检报告 / 日志目录
      5. 系统信息：版本、模型文件、配准文件、参数文件、外部覆盖的参数
这个窗口只发命令、显示结果；命令经主界面（host）发给 Debug 进程，与主界面按钮走同一条路，
忙闲互锁（检测中不能对中 / 补偿）也由主界面统一判断。

host 需要提供（window/ui.py 的 MyWindow 已实现；测试里可用假对象）：
  selfCheckClicked() scanCompClicked() scanCompUndoClicked() alignClicked()
  openDebugWindow() initConfigUI() request_restart() is_busy() -> str（忙时返回原因，空串 = 空闲）
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from PyQt5.QtCore import QProcess, QSize, Qt, QUrl
from PyQt5.QtGui import QDesktopServices, QFont
from PyQt5.QtWidgets import (
    QDialog, QFileDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QPlainTextEdit, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from xxp_platform import params as P
from .param_editor import ParamEditor

ROOT = Path(__file__).resolve().parents[1]
PAGES = ["设备调试", "配方（料号）", "全部参数", "离线工具", "系统信息"]


def _env(key):
    p = P.BY_KEY.get(key)
    v = os.environ.get(key)
    return v if v not in (None, "") else (p.default if p else "")


class AdminConsole(QDialog):
    def __init__(self, host, parent=None, params_path=None, ask=True):
        super().__init__(parent)
        self.host = host
        self._ask = ask
        self.setWindowTitle("管理员工具")
        self.setStyleSheet("QWidget{font-family:'Microsoft YaHei';font-size:10pt} QGroupBox{font-weight:bold}")
        self.setWindowFlags(self.windowFlags() | Qt.WindowMaximizeButtonHint | Qt.WindowMinimizeButtonHint)
        self.resize(1400, 860)
        self.align_running = False
        self._proc = None

        lay = QHBoxLayout(self)
        self.nav = QListWidget()
        self.nav.addItems(PAGES)
        self.nav.setFixedWidth(170)
        self.nav.setObjectName("xxp_nav")
        f = QFont(self.nav.font())
        f.setPointSize(11)
        self.nav.setFont(f)
        try:
            from . import theme as _T
            for i, ic in enumerate(("tool", "tag", "adjustments-horizontal", "folders", "info-circle")):
                if i < self.nav.count():
                    self.nav.item(i).setIcon(_T.icon(ic))
            self.nav.setIconSize(QSize(20, 20))
        except Exception:
            pass
        lay.addWidget(self.nav)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)
        self.stack.addWidget(self._page_device())
        from .recipe_ui import RecipeManager
        self.recipes = RecipeManager(params_path=params_path, ask=ask)
        self.recipes.restart_requested.connect(self._restart)
        self.stack.addWidget(self.recipes)
        self.params = ParamEditor(path=params_path, ask=ask)
        self.params.restart_requested.connect(self._restart)
        self.stack.addWidget(self.params)
        self.stack.addWidget(self._page_offline())
        self.stack.addWidget(self._page_info())
        self.nav.currentRowChanged.connect(self._goto)
        self.nav.setCurrentRow(0)
        try:
            from .theme import style_dialog
            style_dialog(self, design=(1400, 860), min_size=(820, 560))
        except Exception:
            pass

    def _goto(self, i):
        self.stack.setCurrentIndex(i)
        if PAGES[i] == "设备调试":
            self.refresh_comp_status()
        if PAGES[i] == "系统信息":
            self.refresh_info()
        if PAGES[i] == "全部参数" and not self.params.pending():
            self.params.reload()            # 配方页改了当前料号 → 参数来源（配方 / 文件）跟着变
        if PAGES[i] == "配方（料号）":
            self.recipes.refresh()

    # ================================================================== 设备调试
    def _page_device(self):
        w = QWidget()
        g = QGridLayout(w)

        # —— 自检
        box = QGroupBox("开盘前自检")
        v = QVBoxLayout(box)
        v.addWidget(QLabel("拍四角和中心 5 个孔：相机出图、亮度、切边、托盘位置、曝光、三相机对中 / 配准、平台方向标定。"))
        self.btn_self_check = QPushButton("运行自检")
        self.btn_self_check.clicked.connect(lambda: self._call("selfCheckClicked"))
        v.addWidget(self.btn_self_check)
        self.lbl_self_check = QLabel("—")
        self.lbl_self_check.setWordWrap(True)
        v.addWidget(self.lbl_self_check)
        g.addWidget(box, 0, 0)

        # —— 三相机对中
        box = QGroupBox("三相机对中（调相机转接口时用）")
        v = QVBoxLayout(box)
        tol = _env("XXP_ALIGN_CENTER_TOL_PX")
        v.addWidget(QLabel(
            f"平台停在第 {_env('XXP_ALIGN_HOLE')} 孔连续拍照，约每秒刷新焦后 / 焦前视场中心相对焦面的偏差（px）。\n"
            f"边推相机边看，两台都在 ±{tol} px 以内（✓）后锁紧。只在垂直光轴的平面里推，不要拧 C 口螺纹"
            "（转一圈焦面移约 50 µm）。\n调完必须重做配准标定（image_registration_CUDA1.py），再运行自检。"))
        self.btn_align = QPushButton("开始实时对中")
        self.btn_align.clicked.connect(lambda: self._call("alignClicked"))
        v.addWidget(self.btn_align)
        if hasattr(self.host, "openAlignTool"):
            b = QPushButton("打开对中助手（靶盘 · 大字 · 方向提示）")
            b.clicked.connect(lambda: self.host.openAlignTool())
            v.addWidget(b)
        self.lbl_align = QLabel("—")
        f = QFont(self.lbl_align.font())
        f.setPointSize(16)
        f.setBold(True)
        self.lbl_align.setFont(f)
        self.lbl_align.setWordWrap(True)
        self.lbl_align.setMinimumHeight(90)
        self.lbl_align.setFrameShape(QFrame.StyledPanel)
        v.addWidget(self.lbl_align)
        g.addWidget(box, 0, 1)

        # —— 拍摄位置补偿
        box = QGroupBox("拍摄位置补偿")
        v = QVBoxLayout(box)
        v.addWidget(QLabel("流程：自检 → 扫一整盘 → 生成补偿 → 再自检。补偿让三台相机的视场余量一样大，减少切边。"))
        h = QHBoxLayout()
        self.btn_comp = QPushButton("生成补偿")
        self.btn_comp.clicked.connect(lambda: self._call("scanCompClicked"))
        self.btn_comp_undo = QPushButton("撤销补偿")
        self.btn_comp_undo.clicked.connect(self._undo_comp)
        h.addWidget(self.btn_comp)
        h.addWidget(self.btn_comp_undo)
        v.addLayout(h)
        self.lbl_comp_status = QLabel("—")
        self.lbl_comp_status.setWordWrap(True)
        v.addWidget(self.lbl_comp_status)
        self.lbl_comp = QLabel("")
        self.lbl_comp.setWordWrap(True)
        v.addWidget(self.lbl_comp)
        g.addWidget(box, 1, 0)

        # —— 其它调试
        box = QGroupBox("调试窗口")
        v = QVBoxLayout(box)
        b = QPushButton("Debug 调试窗口（相机 / 光源 / 平台 / 对焦）")
        b.clicked.connect(lambda: self._call("openDebugWindow", check_busy=False))
        v.addWidget(b)
        b = QPushButton("平台点位（移动到第 N 孔）")
        b.clicked.connect(lambda: self._call("initConfigUI"))
        v.addWidget(b)
        v.addStretch(1)
        g.addWidget(box, 1, 1)
        g.setRowStretch(2, 1)
        return w

    def _call(self, name, check_busy=True):
        fn = getattr(self.host, name, None)
        if fn is None:
            return
        # 对中运行中再点 = 停止，不拦
        if check_busy and not (name == "alignClicked" and self.align_running):
            busy = self.host.is_busy() if hasattr(self.host, "is_busy") else ""
            if busy:
                self.lbl_align.setText(busy) if name == "alignClicked" else self.lbl_comp.setText(busy)
                return
        fn()

    def _undo_comp(self):
        if self._ask:
            from PyQt5.QtWidgets import QMessageBox
            if QMessageBox.question(self, "撤销补偿", "撤销最近一次拍摄位置补偿？（恢复上一版；没有上一版则不再补偿）") != QMessageBox.Yes:
                return
        self._call("scanCompUndoClicked")

    def refresh_comp_status(self):
        try:
            from Algorithm import scan_comp as SC
            root = _env("XXP_FTKPIC_ROOT")
            c = SC.load_comp(root)
            if os.environ.get("XXP_SCAN_COMP", "1") == "0":
                t = "扫描补偿已关闭（参数 XXP_SCAN_COMP = 否）"
            elif not c:
                t = "当前没有拍摄位置补偿（扫描用名义坐标）"
            else:
                s = c.get("stats", {})
                t = (f"当前补偿：{c.get('time', '?')} 生成，{c.get('mode')}，{c.get('n_measured', '?')} 孔实测；"
                     f"平均 x {s.get('comp_mean_um', [0, 0])[0]:+.0f} µm / y {s.get('comp_mean_um', [0, 0])[1]:+.0f} µm")
            J = SC.load_jacobian(root) if hasattr(SC, "load_jacobian") else None
            t += "\n平台方向标定：" + ("已标定（自检时自动更新）" if J is not None else "未标定，请先运行一次自检")
        except Exception as e:
            t = f"读取补偿状态失败：{e}"
        self.lbl_comp_status.setText(t)

    # —— 主界面转来的 Debug 消息
    def on_debug_msg(self, mtype, data):
        if mtype == "self_check_progress":
            self.lbl_self_check.setText(str(data))
        elif mtype == "self_check" and isinstance(data, dict):
            items = [f"{it['name']}：{it['level']}  {it.get('detail', '')}" for it in data.get("items", [])
                     if it.get("level") != "通过" or "对中" in it.get("name", "") or "配准" in it.get("name", "")]
            self.lbl_self_check.setText(str(data.get("text", "")) + ("\n" + "\n".join(items[:10]) if items else ""))
            self.refresh_comp_status()
        elif mtype == "scan_comp" and isinstance(data, dict):
            self.lbl_comp.setText(str(data.get("text", "")))
            self.refresh_comp_status()
        elif mtype == "align" and isinstance(data, dict):
            self.align_running = bool(data.get("running"))
            self.btn_align.setText("停止对中" if self.align_running else "开始实时对中")
            self.btn_comp.setEnabled(not self.align_running)
            self.btn_self_check.setEnabled(not self.align_running)
            self.lbl_align.setText(str(data.get("text", "")))

    # ================================================================== 离线工具
    def _page_offline(self):
        w = QWidget()
        v = QVBoxLayout(w)
        box = QGroupBox("历史数据三相机对中检查（tools/camera_alignment_check.py）")
        bv = QVBoxLayout(box)
        bv.addWidget(QLabel("选一次运行的结果目录或原图目录（可多选上一级目录），统计焦后 / 焦前视场中心与配准漂移。"
                            "用来对比运输前后、调整前后相机有没有走位。"))
        h = QHBoxLayout()
        self.align_dir = QLineEdit(_env("XXP_RESULT_ROOT"))
        b = QPushButton("…")
        b.setFixedWidth(28)
        b.clicked.connect(self._pick_align_dir)
        self.btn_align_check = QPushButton("检查")
        self.btn_align_check.clicked.connect(self.run_align_check)
        h.addWidget(self.align_dir, 1)
        h.addWidget(b)
        h.addWidget(self.btn_align_check)
        bv.addLayout(h)
        self.align_out = QPlainTextEdit()
        self.align_out.setReadOnly(True)
        bv.addWidget(self.align_out, 1)
        v.addWidget(box, 1)

        box = QGroupBox("打开目录")
        h = QHBoxLayout(box)
        ftk = _env("XXP_FTKPIC_ROOT")
        for text, path in (("检测结果", _env("XXP_RESULT_ROOT")), ("蛇形扫描原图", os.path.join(ftk, "snakescan")),
                           ("自检报告", os.path.join(ftk, "selfcheck")), ("补偿 / 标定", os.path.join(ftk, "calib")),
                           ("日志", _env("XXP_CRASH_LOG_DIR") or str(ROOT / "logs")),
                           ("参数文件", str(P.params_file().parent))):
            b = QPushButton(text)
            b.setToolTip(path)
            b.clicked.connect(lambda _c=False, p=path: self._open_dir(p))
            h.addWidget(b)
        v.addWidget(box)
        return w

    def _pick_align_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择结果目录", self.align_dir.text())
        if d:
            self.align_dir.setText(os.path.normpath(d))

    def run_align_check(self):
        d = self.align_dir.text().strip()
        if not d or not os.path.isdir(d):
            self.align_out.setPlainText(f"目录不存在：{d}")
            return
        if self._proc is not None and self._proc.state() != QProcess.NotRunning:
            return
        self.align_out.setPlainText(f"检查中：{d}\n")
        self._proc = QProcess(self)
        self._proc.setProcessChannelMode(QProcess.MergedChannels)
        from PyQt5.QtCore import QProcessEnvironment
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONIOENCODING", "utf-8")
        self._proc.setProcessEnvironment(env)
        self._proc.setWorkingDirectory(str(ROOT))
        self._proc.readyRead.connect(lambda: self.align_out.appendPlainText(
            bytes(self._proc.readAll()).decode("utf-8", "replace").rstrip()))
        self._proc.finished.connect(lambda code, _s: self.align_out.appendPlainText(
            f"\n—— 完成（退出码 {code}）"))
        self.btn_align_check.setEnabled(False)
        self._proc.finished.connect(lambda *_: self.btn_align_check.setEnabled(True))
        self._proc.start(sys.executable, ["-X", "utf8", str(ROOT / "tools" / "camera_alignment_check.py"), d])

    @staticmethod
    def _open_dir(path):
        if path and not os.path.exists(path):
            try:
                os.makedirs(path, exist_ok=True)
            except OSError:
                pass
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    # ================================================================== 系统信息
    def _page_info(self):
        w = QWidget()
        v = QVBoxLayout(w)
        self.info = QPlainTextEdit()
        self.info.setReadOnly(True)
        f = QFont("Consolas")
        f.setPointSize(10)
        self.info.setFont(f)
        v.addWidget(self.info, 1)
        b = QPushButton("刷新")
        b.clicked.connect(self.refresh_info)
        v.addWidget(b)
        return w

    def refresh_info(self):
        self.info.setPlainText(system_info_text())

    def _restart(self):
        fn = getattr(self.host, "request_restart", None)
        if fn:
            fn()


def _file_line(label, path):
    if not path:
        return f"{label}：（未设置）"
    if not os.path.exists(path):
        return f"{label}：{path}    ✗ 不存在"
    st = os.stat(path)
    return (f"{label}：{path}    {st.st_size / 1e6:.1f} MB，修改于 "
            f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(st.st_mtime))}")


def _git_version():
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%h %ci %s"], cwd=str(ROOT), capture_output=True,
                             text=True, encoding="utf-8", timeout=5)
        return out.stdout.strip() or "?"
    except Exception:
        return "?（没有 git）"


def system_info_text() -> str:
    key = _env("XXP_MODEL_KEY")
    model = os.environ.get("XXP_MODEL_PATH") or _env("XXP_MODEL_PATH_NEW" if key == "new" else "XXP_MODEL_PATH_OLD")
    homo = _env("XXP_HOMOGRAPHY_CONFIG") or str(ROOT / "Algorithm" / "Regis_Fusion" / "homography_config.json")
    homo_time = ""
    try:
        import json
        homo_time = json.load(open(homo, encoding="utf-8")).get("timestamp", "")
    except Exception:
        pass
    ext = P.external_keys()
    rows = P.table()
    changed = [r for r in rows if r["changed"]]
    lines = [
        f"程序版本：{_git_version()}",
        f"当前料号：{os.environ.get('XXP_RECIPE') or '（未选，产品参数按本机参数文件）'}"
        + (f"　{os.environ.get('XXP_RECIPE_NAME', '')}" if os.environ.get('XXP_RECIPE') else ""),
        f"程序目录：{ROOT}",
        f"Python：{sys.version.split()[0]}  {sys.executable}",
        "",
        f"检测模型：{key}",
        _file_line("模型文件", model),
        _file_line("配准矩阵", homo) + (f"（标定时间 {homo_time}）" if homo_time else ""),
        _file_line("焦面表", _env("XXP_FOCUS_TABLE")),
        "",
        f"相机：焦后 DA3827093 / 焦前 DA3562117 / 焦面 DA3562103",
        f"XY 平台：{_env('XXP_STAGE_ADDR')}    Z 轴控制卡：{_env('XXP_MOTION_IP')}    光源：{_env('XXP_LIGHT_PORT')}",
        "",
        f"参数文件：{P.params_file()}" + ("" if P.params_file().exists() else "（还没有，全部用默认值）"),
        f"与默认值不同的参数（当前生效）：{len(changed)} 项",
    ]
    for r in changed:
        p = r["param"]
        lines.append(f"    {p.key:28s} = {P.display(p, r['value'])}   [{r['source']}] {p.label}")
    if ext:
        lines += ["", "启动前由环境变量设置的参数（参数表里不能改）：" + ", ".join(ext)]
    return "\n".join(lines)
