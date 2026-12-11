# -*- coding: utf-8 -*-
"""使用说明书配图（工具箱里的分析 / 调试 / 维护工具，2026-12-10）。

    python installer/manual_shots_tools.py <输出目录> [--results 检测结果根目录] [--scene 示例整盘目录]
不需要启动主程序；需要结果目录里至少有一盘带“检测明细”和“相机质量”的结果。
编号框画在控件的实际位置，说明书正文按编号讲解（与 manual_shots.py 相同的画法）。
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parent
sys.path.insert(0, str(APP))
os.chdir(APP)

ap = argparse.ArgumentParser()
ap.add_argument("out", nargs="?", default=str(APP / "docs" / "使用说明书" / "img"))
ap.add_argument("--results")
ap.add_argument("--scene")
ap.add_argument("--only", default="")
A = ap.parse_args()
OUT = Path(A.out); OUT.mkdir(parents=True, exist_ok=True)
if A.results:
    os.environ["XXP_RESULT_ROOT"] = A.results

from xxp_platform.runtime.qt_env import enable_high_dpi  # noqa: E402

enable_high_dpi()                       # 含中文路径下的 Qt 插件路径修正
from PyQt5.QtCore import QPoint, QRect, QRectF, Qt  # noqa: E402
from PyQt5.QtGui import QColor, QFont, QPainter, QPen  # noqa: E402
from PyQt5.QtWidgets import QApplication, QGroupBox, QLabel, QWidget  # noqa: E402

app = QApplication(sys.argv)
from window import theme as T  # noqa: E402

T.apply_app_theme(app)
from window import tool_common as C  # noqa: E402

RED = QColor("#E11D48")
MAX_W = 1600
ONLY = [x for x in A.only.split(",") if x]
SCENE = A.scene or ""
if not SCENE:
    from window.toolbox import scene_dir
    SCENE = str(scene_dir() or "")


def pump(s=0.4):
    t = time.time()
    while time.time() - t < s:
        app.processEvents(); time.sleep(0.02)


def wait(th_owner, attr, tmax=600):
    t = time.time()
    while time.time() - t < tmax:
        app.processEvents()
        th = getattr(th_owner, attr, None)
        if th is not None and th.isFinished():
            pump(0.6); return
        time.sleep(0.05)


def shot(win: QWidget, name: str, marks=(), pad=4):
    pump(0.6)
    pm = win.grab()
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
    f = QFont(app.font().family()); f.setPixelSize(15); f.setBold(True); p.setFont(f)
    for num, target in marks:
        if target is None:
            continue
        if isinstance(target, QRect):
            r = QRect(target)
        else:
            if not target.isVisible():
                continue
            r = QRect(target.mapTo(win, QPoint(0, 0)), target.size())
        r = r.adjusted(-pad, -pad, pad, pad).intersected(QRect(0, 0, win.width(), win.height()).adjusted(1, 1, -2, -2))
        p.setPen(QPen(RED, 2.2)); p.setBrush(Qt.NoBrush); p.drawRoundedRect(QRectF(r), 5, 5)
        d = 22
        cx = max(d / 2 + 1, min(win.width() - d / 2 - 1, r.left()))
        cy = max(d / 2 + 1, min(win.height() - d / 2 - 1, r.top()))
        p.setPen(Qt.NoPen); p.setBrush(RED); p.drawEllipse(QRectF(cx - d / 2, cy - d / 2, d, d))
        p.setPen(QColor("white")); p.drawText(QRectF(cx - d / 2, cy - d / 2, d, d), Qt.AlignCenter, str(num))
    p.end()
    if pm.width() > MAX_W:                       # 高分屏截图太大：缩到 1600 宽，说明书 PDF 不至于太大
        pm = pm.scaledToWidth(MAX_W, Qt.SmoothTransformation)
    pm.save(str(OUT / f"{name}.png"))
    print("shot", name, pm.width(), pm.height(), flush=True)


def safe(fn):
    if ONLY and fn.__name__ not in ONLY:
        return fn
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        import traceback
        print(f"[跳过] {fn.__name__}: {e}"); traceback.print_exc()
    return fn


def show(w, size=(1280, 820)):
    w.resize(*size); w.show(); pump(0.8)
    return w


def union(*ws) -> QRect:
    r = QRect()
    for w in ws:
        if w is not None and w.isVisible():
            r = r.united(QRect(w.mapTo(w.window(), QPoint(0, 0)), w.size()))
    return r


# ------------------------------------------------------------------ 工具箱
@safe
def toolbox():
    """截工具箱的内容区（不受屏幕高度限制，所有分组都能截全）。"""
    from window.toolbox import ToolboxDialog
    for admin, name in ((False, "11_工具箱"), (True, "26_工具箱_管理员")):
        tb = ToolboxDialog(is_admin=admin); tb.resize(900, 700); tb.show(); pump(0.8)
        body = tb.findChild(QWidget, "toolbox_body")
        body.resize(body.width(), body.sizeHint().height()); pump(0.5)
        groups = [l for l in body.findChildren(QLabel) if l.property("role") == "group"]
        marks = []
        for i, g in enumerate(groups):
            nxt = groups[i + 1] if i + 1 < len(groups) else None
            r = QRect(g.mapTo(body, QPoint(0, 0)), g.size())
            bottom = nxt.mapTo(body, QPoint(0, 0)).y() - 6 if nxt else body.height() - 4
            marks.append((i + 1, QRect(r.left(), r.top(), body.width() - 2 * max(r.left(), 2), bottom - r.top())))
        shot(body, name, marks)
        tb.close()


# ------------------------------------------------------------------ 统计分析
@safe
def yield_report():
    from window.tool_yield import YieldReport
    w = show(YieldReport())
    w.d0.setDate(w.d0.date().addDays(-3650)); w.run(); pump(1.0)
    kp = list(w.kpi.values())
    shot(w, "30_良率报表_每日", [(1, union(w.rb_dir, w.ed_root, w.rb_db)), (2, union(w.d0, w.d1, w.cb_part, w.cb_zone)),
                                (3, w.btn_run), (4, union(*[k.parentWidget() for k in kp])), (5, w.tabs)])
    w.tabs.setCurrentIndex(1); pump()
    shot(w, "31_良率报表_帕累托", [(1, w.cv_par), (2, w.tbl_par)])
    w.tabs.setCurrentIndex(2); pump()
    shot(w, "32_良率报表_孔位热图", [(1, w.cv_hole)])
    w.close()


@safe
def rule_sim():
    from window.tool_rule_sim import RuleSim
    w = show(RuleSim(), (1360, 860))
    w.lst.selectAll(); pump()
    key = next(k for k in w.spins if k[0] == "D")
    w.spins[key].setValue(w.spins[key].value() * 1.5)
    w.run(); pump(1.0)
    if w.tbl.rowCount():
        w.tbl.selectRow(0); pump(0.6)
    gb = w.findChildren(QGroupBox)
    shot(w, "33_判定规则试算器", [(1, w.lst), (2, gb[0] if gb else None), (3, w.sp_conf), (4, w.btn_run),
                                 (5, w.lb_sum), (6, w.tbl), (7, w.img)])
    w.close()


@safe
def camqc():
    from window.tool_camqc_trend import CamQcTrend
    w = show(CamQcTrend())
    if hasattr(w, "d0"):
        w.d0.setDate(w.d0.date().addDays(-3650))
    w.run(); pump(1.0)
    shot(w, "34_相机质量趋势", [(1, union(w.ed_root, w.d0, w.d1)), (2, w.lb_alert), (3, w.tabs)])
    w.close()


# ------------------------------------------------------------------ 设备调试
@safe
def exposure():
    from window.tool_exposure import ExposureTool
    w = show(ExposureTool(SCENE), (1300, 860))
    w.sl.setValue(230); pump(0.6)
    c = w.cards
    shot(w, "35_曝光助手", [(1, union(w.ed, w.sp_pos)), (2, w.cb_watch), (3, w.sl), (4, c["焦后"].img),
                           (5, c["焦后"].cv), (6, c["焦后"].lb)])
    w.tabs.setCurrentIndex(1); w._latest_tray(); pump(0.8)
    shot(w, "36_曝光助手_整盘", [(1, w.ed_tray), (2, w.lb_tray), (3, w.cv_t)])
    w.close()


@safe
def focus():
    from window.tool_focus import FocusTool
    w = show(FocusTool(SCENE), (1280, 860))
    for v in (70, 50, 30, 20, 16): w.sl.setValue(v); pump(0.25)
    shot(w, "37_对焦助手_实时", [(1, union(w.ed_live, w.cb_live)), (2, w.sl), (3, w.big), (4, w.img), (5, w.cv_live)])
    w.tabs.setCurrentIndex(1)
    C.remember("focus/demo", "D:/FTK/AOI_扫焦练习"); w.make_demo_sweep(); pump(0.6)     # 截图里不出现个人用户目录
    shot(w, "38_对焦助手_扫焦", [(1, w.ed_sw), (2, w.lb_sw), (3, w.cv_sw)])
    w.tabs.setCurrentIndex(2); w.ed_tr.setText(SCENE); w.tray(); wait(w, "wk")
    shot(w, "39_对焦助手_整盘", [(1, union(w.ed_tr, w.cb_surf)), (2, w.lb_tr), (3, w.cv_tr)])
    w.close()


@safe
def calib():
    from window.tool_calib_wizard import CalibWizard
    w = show(CalibWizard(SCENE), (1300, 880))
    w.go(1); pump(0.6)
    shot(w, "40_配准向导_选图", [(1, union(*w.step_lbs)), (2, w.ed), (3, w.sp_pos), (4, w.ed_chk),
                                (5, union(*w.thumbs.values())), (6, w.btn_next)])
    w.go(1); wait(w, "wk")
    shot(w, "41_配准向导_检查", [(1, w.lb_res), (2, union(w.ov["H1_old"], w.ov["H1"])), (3, union(w.ov["H3_old"], w.ov["H3"])),
                                (4, w.tbl)])
    w.go(1); pump()
    shot(w, "42_配准向导_保存", [(1, w.lb_save), (2, w.btn_save)])
    w.close()


# ------------------------------------------------------------------ 数据与模型、维护
@safe
def l2y():
    from window.tool_labelme2yolo import _window
    w = show(_window(), (1000, 700))
    gt = os.environ.get("XXP_SHOTS_EVAL_GT", "")
    if gt:                                      # 用示例标注真跑一次，截图里有转换报告
        w.ed_src.setText(gt); w.ed_out.setText(gt + "_yolo"); w.run(); pump(0.5)
    shot(w, "43_LabelMe转YOLO", [(1, w.ed_src), (2, w.ed_out), (3, w.cb_tile), (4, w.sp_val), (5, w.cb_extra), (6, w.tb)])
    w.close()


@safe
def model_eval():
    gt = os.environ.get("XXP_SHOTS_EVAL_GT", "")
    from window.tool_model_eval import _window
    w = show(_window(), (1300, 900))
    if gt:
        w.ed_gt.setText(gt); w.run(); wait(w, "wk", 1800)
    shot(w, "44_模型评估", [(1, union(w.ed_gt, w.ed_model)), (2, union(w.sp_iou, w.cb_miss, w.sp_miss)), (3, w.btn),
                           (4, w.lb), (5, w.tabs)])
    w.tabs.setCurrentIndex(1); pump()
    shot(w, "45_模型评估_漏检误报", [(1, w.cv2)])
    w.close()


@safe
def health():
    from window.tool_health import _window
    w = show(_window(), (1100, 760)); wait(w, "w", 180)
    w.tbl.resizeRowsToContents()
    shot(w, "46_系统健康检查", [(1, w.btn), (2, w.tbl), (3, w.status)])
    w.close()


@safe
def db_backup():
    from window.tool_db_backup import _window
    w = show(_window(), (980, 620))
    shot(w, "47_数据库备份", [(1, w.ed), (2, w.sp), (3, w.tbl)])
    w.close()


@safe
def log_pack():
    from window.tool_log_pack import _window
    w = show(_window(), (820, 520))
    w.ed.setText(r"D:\AOI日志包")                 # 截图里不出现个人用户目录（默认是桌面）
    shot(w, "48_日志打包", [(1, union(w.sp_days, w.sp_trays)), (2, w.cb_img), (3, w.ed)])
    w.close()


print("END", flush=True)
os._exit(0)
