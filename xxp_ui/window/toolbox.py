# -*- coding: utf-8 -*-
"""工具箱（2026-12-10）：把复核、标注、判图等独立工具集中到一个入口，以后新增工具只需登记一条。

入口：
  * 工厂主界面工具栏「工具」按钮（原“调试2”的位置，所有人可见；管理员专用工具登录后才出现）
  * 单独运行：python -m window.toolbox   （安装包开始菜单「工具箱」）

新增工具的两种办法：
  1) 在下面的 BUILTIN_TOOLS 里加一条 Tool(...)；
  2) 不改代码：在 configs/tools.yaml 里加一项，例如
        - name: 我的统计脚本
          icon: report-analytics            # ui/icons/tabler/ 下的文件名（不带 .svg）
          group: 数据工具
          desc: 统计某一盘的缺陷分布
          command: ["-m", "tools.my_stats"]  # 用本程序的 Python 运行；也可写 ["tools/xxx.py", "参数"]
          admin_only: false
每个工具在独立进程里运行（崩溃不影响主界面），输出写到 logs/tools/<key>.log。
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional

from PyQt5.QtCore import QProcess, QSize, Qt, QUrl
from PyQt5.QtGui import QDesktopServices, QFont
from PyQt5.QtWidgets import (
    QApplication, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QScrollArea, QSizePolicy,
    QToolButton, QVBoxLayout, QWidget,
)

ROOT = Path(__file__).resolve().parents[1]

try:
    from . import theme as T
except ImportError:  # pragma: no cover  直接运行本文件
    sys.path.insert(0, str(ROOT))
    from window import theme as T  # type: ignore


@dataclass
class Tool:
    key: str
    name: str
    icon: str
    desc: str
    group: str = "复核与标注"
    command: List[str] = field(default_factory=list)     # 传给本程序 Python 的参数；空 = 用 action
    action: Optional[Callable[[], None]] = None          # 进程内动作（打开文件夹 / 说明书）
    admin_only: bool = False
    host_method: str = ""        # 从检测软件里打开工具箱时，优先调用主窗口的这个方法（实时连设备）


# ---------------------------------------------------------------- 路径
def scene_dir() -> Optional[Path]:
    """安装包自带 / 孪生使用的整盘图片目录。"""
    cands = [os.environ.get("XXP_TWIN_SCENE", "")]
    try:
        from xxp_platform.sim_factory.world import load_twin_config
        cands.append(load_twin_config()["scene"]["dir"])
    except Exception:
        pass
    cands += [str(ROOT.parent / "data" / "示例整盘"), str(ROOT / "sil_data" / "demo_batches")]
    for c in cands:
        if c and Path(c).is_dir():
            return Path(c)
    return None


def results_dir() -> Path:
    return Path(os.environ.get("XXP_RESULT_ROOT") or (ROOT / "sil_data" / "twin" / "results"))


def manual_dir() -> Optional[Path]:
    for c in (ROOT.parent / "说明书", ROOT / "docs" / "使用说明书"):
        if c.is_dir():
            return c
    return None


def _open_path(p: Optional[Path], what: str) -> None:
    if p is None or not Path(p).exists():
        QMessageBox.information(None, "工具箱", f"没有找到{what}。")
        return
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))


def _open_manual(name: str) -> Callable[[], None]:
    def go():
        d = manual_dir()
        if d is None:
            _open_path(None, "使用说明书")
            return
        for ext in (".pdf", ".html", ".md"):
            f = d / f"{name}{ext}"
            if f.exists():
                _open_path(f, "使用说明书")
                return
        _open_path(d, "使用说明书")
    return go


def builtin_tools() -> List[Tool]:
    sd = scene_dir()
    tools = [
        Tool("review", "OK片复核 · 标注", "checklist",
             "逐张看图：给模型框、人工补画框下结论，片级结论按工厂分区规则实时判定。支持背靠背标注、导出记录。",
             command=["-m", "window.ok_review_page"]),
        Tool("judge_sample", "判图（示例整盘）", "photo-search",
             "直接打开自带的一整盘图片（144 片 × 上下两面 × 三焦面），用模型预筛后逐片判 OK / NG。",
             command=["-m", "window.ok_review_page"] + (["--folder", str(sd)] if sd else [])),
        Tool("arbitrate", "仲裁（合并两人标注）", "git-merge",
             "两名复核人各自标注后，合并两份记录，逐条裁定分歧。",
             command=["-m", "window.ok_review_page", "--mode", "arbitrate"]),
        Tool("align", "相机对中助手", "crosshair",
             "调相机转接口用：靶盘实时显示焦后 / 焦前相机视场中心偏焦面多少像素（默认 20 px 内合格），"
             "大字偏差 + 方向箭头 + 趋势曲线。在检测软件里打开连设备实时测；单独打开是练习模式（用滑块代替拧转接口）。",
             group="设备调试", command=["-m", "window.align_tool"] + (["--folder", str(sd)] if sd else []),
             host_method="openAlignTool"),
        Tool("labelme", "LabelMe 标注", "tags",
             "开源图像标注软件 LabelMe（GPL-3.0，独立运行）。多边形 / 矩形标注缺陷，结果为 JSON。"
             "第一次使用时从国内镜像下载（约 450 MB，装好后占 1.1 GB），之后直接打开。",
             command=["-m", "window.addons", "labelme"] + (["--folder", str(sd)] if sd else [])),
        # ---- 统计分析
        Tool("yield", "良率报表", "chart-bar",
             "按日期 / 料号统计合格率，缺陷帕累托（哪种缺陷、哪个区最多），144 孔位不良率热图，逐盘明细；可导出表格和网页报表。",
             group="统计分析", command=["-m", "window.tool_yield"]),
        Tool("rule_sim", "判定规则试算器", "scale",
             "改分区微米阈值或最低置信度，用历史检测明细重新判一遍，看合格率变化和哪些片翻转。只试算，不改检测程序。",
             group="统计分析", command=["-m", "window.tool_rule_sim"]),
        Tool("camqc_trend", "相机质量趋势", "chart-line",
             "每盘的相机视场偏移、切边、整盘偏移随时间的变化，自动标出突变（相机松动、变脏的早期迹象）。",
             group="统计分析", command=["-m", "window.tool_camqc_trend"]),
        # ---- 设备调试
        Tool("exposure", "光源 / 曝光助手", "sun",
             "三台相机的灰度直方图、过曝比例、99% 亮度，给出“过曝 / 偏暗 / 合适”和建议曝光；整盘光照均匀性热图。",
             group="设备调试", command=["-m", "window.tool_exposure"] + (["--folder", str(sd)] if sd else [])),
        Tool("focus", "对焦助手", "focus-2",
             "实时清晰度大字（边拧边看）、Z 扫焦曲线自动找最佳高度、整盘 144 孔清晰度热图（看托盘倾斜）。带练习模式。",
             group="设备调试", command=["-m", "window.tool_focus"] + (["--folder", str(sd)] if sd else [])),
        Tool("calib", "配准标定向导", "camera-cog",
             "换相机 / 调过转接口后，分四步重新标定焦后、焦前到焦面的变换矩阵；与旧矩阵对比、多孔验证，旧文件自动备份。",
             group="设备调试", command=["-m", "window.tool_calib_wizard"], admin_only=True),
        # ---- 数据与模型
        Tool("labelme2yolo", "LabelMe → YOLO 转换", "transform",
             "把 LabelMe 标注转成 YOLO 训练集：点子 / 划痕 / 崩边对应模型类别，可切成 1024 小图，按图片分训练 / 验证。",
             group="数据与模型", command=["-m", "window.tool_labelme2yolo"]),
        Tool("model_eval", "模型评估与阈值扫描", "chart-dots-3",
             "用人工标注当答案，画各置信度阈值下的查准率 / 查全率 / 漏检 / 误报曲线，给出推荐阈值。",
             group="数据与模型", command=["-m", "window.tool_model_eval"]),
        # ---- 维护
        Tool("health", "系统健康检查", "heart-rate-monitor",
             "一键检查运行库、显卡、模型、配准矩阵、参数、料号、数据库、磁盘空间、相机驱动，出问题给处理办法。",
             group="维护", command=["-m", "window.tool_health"]),
        Tool("db_backup", "数据库备份", "database-export",
             "把检测记录数据库整库导出成压缩文件，保留最近 N 份；可恢复（恢复前自动再备份一次）。",
             group="维护", command=["-m", "window.tool_db_backup"], admin_only=True),
        Tool("log_pack", "日志一键打包", "file-zip",
             "出问题时把日志、参数、配方、配准、最近几盘的相机质量和检测明细、健康报告打成一个压缩包放到桌面，发给开发人员。",
             group="维护", command=["-m", "window.tool_log_pack"]),
        Tool("open_scene", "示例图片文件夹", "folders", "打开自带的整盘图片所在文件夹。",
             group="文件", action=lambda: _open_path(scene_dir(), "示例图片文件夹")),
        Tool("open_results", "检测结果文件夹", "folder-open", "打开每盘检测结果（结果图、相机质量记录）所在文件夹。",
             group="文件", action=lambda: _open_path(results_dir(), "检测结果文件夹")),
        Tool("manual_user", "操作员使用说明", "book", "操作员（普通用户）使用说明书。",
             group="帮助", action=_open_manual("操作员使用说明书")),
        Tool("manual_admin", "管理员使用说明", "book", "管理员使用说明书：料号、参数、设备调试、安装维护。",
             group="帮助", action=_open_manual("管理员使用说明书"), admin_only=True),
    ]
    return tools


def user_tools() -> List[Tool]:
    """configs/tools.yaml 里登记的工具（可选）。格式见模块说明。"""
    p = ROOT / "configs" / "tools.yaml"
    if not p.exists():
        return []
    try:
        import yaml
        items = yaml.safe_load(p.read_text(encoding="utf-8")) or []
    except Exception as e:  # noqa: BLE001
        print(f"[工具箱] configs/tools.yaml 读取失败: {e}")
        return []
    out = []
    for i, it in enumerate(items if isinstance(items, list) else []):
        if not isinstance(it, dict) or not it.get("name") or not it.get("command"):
            continue
        cmd = it["command"]
        out.append(Tool(f"user{i}", str(it["name"]), str(it.get("icon", "tool")), str(it.get("desc", "")),
                        str(it.get("group", "其它工具")), [str(c) for c in (cmd if isinstance(cmd, list) else [cmd])],
                        admin_only=bool(it.get("admin_only", False))))
    return out


def all_tools(is_admin: bool) -> List[Tool]:
    return [t for t in builtin_tools() + user_tools() if is_admin or not t.admin_only]


# ---------------------------------------------------------------- 启动
def gui_python() -> str:
    """有 pythonw.exe 时用它（不弹黑色命令行窗口）。"""
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return str(w if w.exists() else exe)


def launch(tool: Tool, host=None) -> bool:
    if host is not None and tool.host_method and hasattr(host, tool.host_method):
        getattr(host, tool.host_method)()
        return True
    if tool.action is not None:
        tool.action()
        return True
    log_dir = ROOT / "logs" / "tools"
    log_dir.mkdir(parents=True, exist_ok=True)
    p = QProcess()
    p.setProgram(gui_python())
    p.setArguments(tool.command)
    p.setWorkingDirectory(str(ROOT))
    p.setStandardOutputFile(str(log_dir / f"{tool.key}.log"))
    p.setStandardErrorFile(str(log_dir / f"{tool.key}.log"), QProcess.Append)
    ok, _pid = p.startDetached()
    if not ok:
        QMessageBox.warning(None, "工具箱", f"「{tool.name}」启动失败，请查看 logs/tools/{tool.key}.log。")
    return bool(ok)


# ---------------------------------------------------------------- 界面
class ToolboxDialog(QDialog):
    COLS = 3

    def __init__(self, is_admin: bool = False, parent=None, host=None):
        super().__init__(parent)
        self.host = host
        self.setWindowTitle("工具箱")
        self.setObjectName("toolbox")
        self.is_admin = is_admin
        self.buttons = {}
        fam = T.ui_font_family()
        self.setStyleSheet(f"""
QDialog#toolbox {{ background: {T.BG}; }}
QLabel {{ font-family: "{fam}"; color: {T.TEXT}; }}
QLabel[role="title"] {{ font-size: 15pt; font-weight: 600; }}
QLabel[role="group"] {{ font-size: 11pt; font-weight: 600; color: {T.TEXT_MUTED}; padding-top: 6px; }}
QLabel[role="hint"] {{ font-size: 9.5pt; color: {T.TEXT_MUTED}; }}
QToolButton[role="card"] {{
    font-family: "{fam}"; font-size: 10.5pt; color: {T.TEXT};
    background: {T.SURFACE}; border: 1px solid {T.BORDER}; border-radius: 8px; padding: 10px 6px 8px 6px;
}}
QToolButton[role="card"]:hover {{ border: 1px solid {T.PRIMARY}; background: {T.PRIMARY_SOFT}; }}
QToolButton[role="card"]:pressed {{ background: #E3F2F2; }}
""")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 14, 18, 14)
        title = QLabel("工具箱"); title.setProperty("role", "title")
        hint = QLabel("点一下打开工具；每个工具单独运行，关闭工具不影响主程序。鼠标停在图标上可看说明。")
        hint.setProperty("role", "hint"); hint.setWordWrap(True)
        outer.addWidget(title)
        outer.addWidget(hint)
        area = QScrollArea(); area.setWidgetResizable(True); area.setFrameShape(QFrame.NoFrame)
        body = QWidget(); body.setObjectName("toolbox_body")
        body.setStyleSheet(f"QWidget#toolbox_body {{ background: {T.BG}; }}")
        self.grid = QVBoxLayout(body); self.grid.setContentsMargins(0, 0, 0, 0); self.grid.setSpacing(6)
        area.setWidget(body)
        outer.addWidget(area, 1)
        self._build()
        try:
            scr = (parent.screen() if parent is not None and hasattr(parent, "screen") else None) or QApplication.primaryScreen()
            w, h = T.fit_window_size((860, 900), (560, 480), scr.availableGeometry(), fill=0.85)
            self.resize(w, h)
        except Exception:
            self.resize(760, 600)

    def _build(self):
        groups = {}
        for t in all_tools(self.is_admin):
            groups.setdefault(t.group, []).append(t)
        for g, items in groups.items():
            lab = QLabel(g); lab.setProperty("role", "group")
            self.grid.addWidget(lab)
            box = QGridLayout(); box.setSpacing(10)
            for i, t in enumerate(items):
                b = QToolButton()
                b.setProperty("role", "card")
                b.setObjectName(f"tool_{t.key}")
                b.setText(t.name)
                b.setIcon(T.icon(t.icon if T.has_icon(t.icon) else "tool"))
                b.setIconSize(QSize(34, 34))
                b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
                b.setToolTip(t.desc)
                b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
                b.setMinimumHeight(92)
                b.setCursor(Qt.PointingHandCursor)
                b.clicked.connect(lambda _=False, tt=t: launch(tt, self.host))
                self.buttons[t.key] = b
                box.addWidget(b, i // self.COLS, i % self.COLS)
            for c in range(self.COLS):
                box.setColumnStretch(c, 1)
            self.grid.addLayout(box)
        self.grid.addStretch(1)


def main():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)
    try:
        from xxp_platform.runtime.qt_env import enable_high_dpi
        enable_high_dpi()
    except Exception:
        pass
    app = QApplication.instance() or QApplication(sys.argv)
    T.apply_app_theme(app)
    dlg = ToolboxDialog(is_admin="--admin" in sys.argv)
    dlg.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
