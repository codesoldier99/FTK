# -*- coding: utf-8 -*-
"""使用说明书配图：在真实程序里逐个打开界面截图，按控件实际位置画编号框（说明文字按编号讲解）。

    <学习版>/python/python.exe app/installer/manual_shots.py <输出目录>
需要先跑过一盘（数据库里有记录），这样历史、统计、单片结果都是真实数据。
环境变量与学习版启动器相同（home_launch.home_environ），数据库端口 13306。
"""
from __future__ import annotations

import multiprocessing
import os
import queue
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parent
sys.path.insert(0, str(APP))
sys.path.insert(0, str(HERE))
os.chdir(APP)
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else APP / "docs" / "使用说明书" / "img")
OUT.mkdir(parents=True, exist_ok=True)

import home_launch as H  # noqa: E402

for k, v in H.home_environ().items():
    if k.startswith(("XXP_", "KMP_")):
        os.environ[k] = v
os.environ["XXP_MODE"] = "twin"

from xxp_platform.runtime.qt_env import enable_high_dpi  # noqa: E402

enable_high_dpi()
from xxp_platform.sim_factory.install import qt_plugin_env  # noqa: E402

qt_plugin_env()
from PyQt5.QtCore import QPoint, QRect, QRectF, Qt  # noqa: E402
from PyQt5.QtGui import QColor, QFont, QPainter, QPen  # noqa: E402
from PyQt5.QtWidgets import QApplication, QWidget  # noqa: E402

app = QApplication(sys.argv)
RED = QColor("#E11D48")
SHOTS = []


def pump(s=0.4):
    t = time.time()
    while time.time() - t < s:
        app.processEvents()
        time.sleep(0.02)


def shot(win: QWidget, name: str, marks=(), pad=4):
    """marks: [(编号, 控件或 QRect(相对 win 的逻辑坐标)), ...]"""
    pump(0.5)
    pm = win.grab()
    dpr = pm.devicePixelRatio() or 1.0
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    f = QFont(app.font().family())
    f.setPixelSize(int(15 * 1))
    f.setBold(True)
    p.setFont(f)
    for num, target in marks:
        if target is None:
            continue
        if isinstance(target, QRect):
            r = QRect(target)
        else:
            if not target.isVisible():
                continue
            tl = target.mapTo(win, QPoint(0, 0))
            r = QRect(tl, target.size())
        r = r.adjusted(-pad, -pad, pad, pad).intersected(QRect(0, 0, win.width(), win.height()).adjusted(1, 1, -2, -2))
        p.setPen(QPen(RED, 2.2))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(r), 5, 5)
        d = 22
        cx = max(d / 2 + 1, min(win.width() - d / 2 - 1, r.left()))
        cy = max(d / 2 + 1, min(win.height() - d / 2 - 1, r.top()))
        p.setPen(Qt.NoPen)
        p.setBrush(RED)
        p.drawEllipse(QRectF(cx - d / 2, cy - d / 2, d, d))
        p.setPen(QColor("white"))
        p.drawText(QRectF(cx - d / 2, cy - d / 2, d, d), Qt.AlignCenter, str(num))
    p.end()
    path = OUT / f"{name}.png"
    pm.save(str(path))
    SHOTS.append(name)
    print("shot", name, pm.width(), pm.height(), flush=True)


ONLY = [x for x in os.environ.get("XXP_SHOTS_ONLY", "").split(",") if x]   # 只重拍某几组，如 align_tool,monitor


def safe(fn):
    if ONLY and fn.__name__ not in ONLY:
        return
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        import traceback
        print(f"[跳过] {fn.__name__}: {e}")
        traceback.print_exc()


# ------------------------------------------------------------------ 登录
from window.login import Login  # noqa: E402

qs = [queue.Queue() for _ in range(4)]


def new_login():
    lg = Login(qs[0], qs[1], qs[2], qs[3], multiprocessing.Event())
    lg.ui.resize(lg.ui.size())
    pump(0.6)
    return lg


login = new_login()
L = login.ui
shot(L, "01_登录_操作员", [(1, L.pushButton_2), (2, L.pushButton_3)])
L.stackedWidget.setCurrentIndex(1)
pump()
shot(L, "02_登录_管理员", [(1, L.lineEdit), (2, L.lineEdit_2), (3, L.pushButton)])

# ------------------------------------------------------------------ 操作员主界面
L.stackedWidget.setCurrentIndex(0)
login.UserLogin()
mw = login.main_window
U = mw.ui
U.resize(1280, 900)
pump(1.2)
try:
    L.hide()
except Exception:
    pass
shot(U, "03_主界面_操作员", [
    (1, U.runBtn), (2, U.allStopBtn), (3, U.recipeBtn), (4, U.selfCheckBtn), (5, U.historyBtn),
    (6, U.setBtn_3), (7, U.setBtn_4), (8, U.frame_30), (9, U.ConfigBtn), (10, U.plateNum), (11, U.stackedWidget),
    (12, U.frame_5),
])

# 最近一盘的真实结果填到首页托盘（与检测过程中界面的样子一致）
db = mw.myDatabase


def latest_tray():
    import pymysql
    c = pymysql.connect(host="127.0.0.1", port=int(os.environ["XXP_DB_PORT"]), user="root", password="123456",
                        database="xxp", charset="utf8mb4")
    with c.cursor() as cur:
        cur.execute("SELECT Tray_id, COUNT(*) FROM sample GROUP BY Tray_id HAVING COUNT(*) >= 20 ORDER BY Tray_id DESC LIMIT 1")
        row = cur.fetchone()
        if not row:
            return None, []
        tid = row[0]
        cur.execute("SELECT pos, quality, pic_path FROM sample WHERE Tray_id=%s ORDER BY pos", (tid,))
        return tid, cur.fetchall()


tid, rows = latest_tray()
print("latest tray", tid, len(rows))
import cv2  # noqa: E402

mw.samples_result = []
mw.Tray_id = tid
for pos, q, pic in rows:
    ok = str(q) in ("1", "True", "true")
    mw.detect_button.changeButtonType(int(pos), "pass" if ok else "fail")
    paths = (pic or "").split("*")
    imgs = []
    for pth in paths[:2]:
        im = cv2.imread(pth) if pth and os.path.exists(pth) else None
        imgs.append(im if im is not None else pth)
    mw.samples_result.append({"res": ok, "result_pic_path": {}, "result_img": imgs})
U.plateNum.setText(f"盘编号：{tid}")
U.info.setText(f"检测完成（{len(rows)}/144）")
shot(U, "04_主界面_检测结果", [(1, U.frame_30), (2, U.info)])


def detail():
    first_ng = next((i for i, s in enumerate(mw.samples_result) if not s["res"]), 0)
    mw.go_to_page(1)
    mw.viewer.display_image(mw.samples_result[first_ng]["result_img"][0])
    mw.viewer1.display_image(mw.samples_result[first_ng]["result_img"][1])
    U.label_27.setText(f"盘编号：{tid}")
    U.label_28.setText(f"位置标号：{first_ng + 1}")
    U.label_30.setText(f"检测时间：{db.getTrayDetectTime(tid)}")
    pump(0.8)
    shot(U, "05_单片结果", [(1, U.backBtn_2), (2, U.frame_46), (3, U.frame_47), (4, U.frame_78), (5, U.frame_80)])


safe(detail)


def stats():
    mw.go_to_page(0)
    mw.ShowStatistic()
    pump(1.0)
    shot(U, "06_全盘统计", [(1, U.backBtn_3), (2, U.frame_87), (3, U.groupBox), (4, U.groupBox_2)])
    mw.go_back()


safe(stats)


def history():
    mw.go_to_page(0)
    mw.toggle_side_panel()
    pump(1.5)
    # 历史栏是贴在主窗口右边的独立窗口：主窗口 + 历史栏拼成一张图
    from PyQt5.QtGui import QPixmap
    shot(U, "_tmp_main", [(1, U.historyBtn)])
    shot(U.panel, "_tmp_panel", [(2, QRect(6, 6, U.panel.width() - 12, U.panel.height() - 12))])
    a_, b_ = QPixmap(str(OUT / "_tmp_main.png")), QPixmap(str(OUT / "_tmp_panel.png"))
    comb = QPixmap(a_.width() + b_.width(), max(a_.height(), b_.height()))
    comb.fill(QColor("#FFFFFF"))
    pc = QPainter(comb); pc.drawPixmap(0, 0, a_); pc.drawPixmap(a_.width(), 0, b_); pc.end()
    comb.save(str(OUT / "07_历史记录栏.png"))
    for t in ("_tmp_main", "_tmp_panel"):
        (OUT / f"{t}.png").unlink(missing_ok=True)
        SHOTS.remove(t)
    SHOTS.append("07_历史记录栏")
    from window.HistoryCard import HistoryCard
    cards = U.panel.findChildren(HistoryCard)
    if cards:
        cards[0].mousePressEvent(None)
        pump(1.0)
        shot(U, "08_历史托盘", [(1, U.frame_38), (2, U.frame_14), (3, U.ConfigBtn_2), (4, U.backBtn_4)])
    mw.toggle_side_panel()
    pump(0.8)


safe(history)


def recipe():
    from window.recipe_ui import RecipePicker
    from xxp_platform import recipes as R
    cur = R.selected_part_no() or ""
    dlg = RecipePicker(current=cur, running=cur)
    dlg.show()
    pump(0.6)
    shot(dlg, "09_选择料号", [(1, dlg.search), (2, dlg.list)])
    dlg.close()


safe(recipe)


def settings_page():
    mw.go_to_page(4)
    pump(0.6)
    shot(U, "10_设置_管理员登录", [(1, U.lineEdit_5), (2, U.lineEdit_6), (3, U.LoginBtn)])
    mw.go_to_page(0)


safe(settings_page)


def toolbox_user():
    tb = mw.openToolbox()
    tb.resize(900, 1000)
    pump(0.6)
    b = tb.buttons
    shot(tb, "11_工具箱", [(1, b.get("review")), (2, b.get("judge_sample")), (3, b.get("arbitrate")),
                          (4, b.get("labelme")), (5, b.get("align")), (6, b.get("open_scene")),
                          (7, b.get("open_results")), (8, b.get("manual_user"))])
    tb.close()


safe(toolbox_user)


def review_page():
    from PyQt5.QtWidgets import QMainWindow
    from window.ok_review_page import OkReviewPage
    from window.toolbox import scene_dir
    w = QMainWindow()
    page = OkReviewPage()
    w.setCentralWidget(page)
    w.resize(1600, 940)
    w.show()
    pump(0.8)
    sd = scene_dir()
    if sd:
        page._no_prompt = True
        page.load_folder(str(sd))
        pump(2.0)
    shot(w, "12_OK片复核_判图", [(1, page.modeBox), (2, page.table), (3, getattr(page, "view", None)),
                              (4, getattr(page, "rootLabel", None))])
    w.close()


safe(review_page)

# ------------------------------------------------------------------ 管理员
def admin_parts():
    U.lineEdit_5.setText("admin")
    U.lineEdit_6.setText("123456")
    mw.AdminLogin()
    pump(1.0)
    shot(U, "20_主界面_管理员", [(1, U.adminBtn), (2, U.setBtn), (3, U.setBtn_4)])
    ac = mw.openAdminConsole()
    ac.resize(1280, 820)
    pump(0.8)
    names = ["21_管理_设备调试", "22_管理_配方料号", "23_管理_全部参数", "24_管理_离线工具", "25_管理_系统信息"]
    for i, n in enumerate(names):
        ac.nav.setCurrentRow(i)
        pump(0.8)
        marks = [(1, ac.nav)]
        if i == 0:
            from PyQt5.QtWidgets import QGroupBox
            for j, gb in enumerate(ac.stack.currentWidget().findChildren(QGroupBox)[:4]):
                marks.append((j + 2, gb))
        if i == 1:
            rm = ac.recipes
            from PyQt5.QtWidgets import QListWidget
            lw = rm.findChildren(QListWidget)
            if lw:
                marks.append((2, lw[0]))
        if i == 2:
            from PyQt5.QtWidgets import QTableView, QTreeView, QLineEdit
            t = ac.params.findChildren(QTreeView) or []
            tv = ac.params.findChildren(QTableView) or []
            le = ac.params.findChildren(QLineEdit) or []
            if le:
                marks.append((2, le[0]))
            if t:
                marks.append((3, t[0]))
            if tv:
                marks.append((4, tv[0]))
        shot(ac, n, marks)
    ac.hide()
    tb = mw.openToolbox()
    tb.resize(900, 1000)
    pump(0.6)
    shot(tb, "26_工具箱_管理员", [(1, tb.buttons.get("manual_admin"))])
    tb.close()


safe(admin_parts)


def align_tool():
    from window.align_tool import AlignTool
    from window.toolbox import scene_dir
    w = AlignTool(folder=str(scene_dir()))
    w.resize(1280, 900)
    w.show()
    pump(0.5)
    sx, sy, _ = w.sliders["焦后"]
    sx.setValue(45); sy.setValue(-25)
    w.start()
    t0 = time.time()
    while time.time() - t0 < 25 and len(w.log_rows) < 4:
        pump(0.3)
    p = w.panels
    shot(w, "13_对中助手_调整中", [(1, w.banner), (2, w.btn_start), (3, w.sp_tol), (4, p["焦后"].eye), (5, p["焦后"].lb_xy),
                                (6, p["焦后"].lb_hint), (7, p["焦后"].spark), (8, p["焦前"].eye), (9, w.practice)])
    # 滑块代替拧转接口（+s → 读数约 −s）：按读数反复修正滑块，直到两台相机都进绿圈
    def settle(n=8, tmax=30):
        n0 = len(w.log_rows); t0 = time.time()
        while time.time() - t0 < tmax and len(w.log_rows) < n0 + n:
            pump(0.3)
    for _ in range(4):
        settle()
        worst = 0
        for cam, col in (("焦后", 1), ("焦前", 5)):
            xs = [float(r[col]) for r in w.log_rows[-3:] if r[col] != ""]
            ys = [float(r[col + 1]) for r in w.log_rows[-3:] if r[col + 1] != ""]
            if not (xs and ys):
                continue
            mx, my = sorted(xs)[len(xs) // 2], sorted(ys)[len(ys) // 2]
            worst = max(worst, abs(mx), abs(my))
            a_, b_, _ = w.sliders[cam]
            a_.setValue(a_.value() + int(round(mx * 0.8)))
            b_.setValue(b_.value() + int(round(my * 0.8)))
        if worst < 8:
            break
    t0 = time.time()
    while time.time() - t0 < 30 and w.ok_streak < 5:
        pump(0.3)
    shot(w, "14_对中助手_合格", [(1, w.banner), (2, w.practice)])
    w.stop()
    w.close()


safe(align_tool)


def monitor():
    from xxp_platform.sim_factory import monitor as M
    from xxp_platform.sim_factory.world import get_world
    world = get_world()
    w = M.TwinMonitor(world, None)
    w.show()
    pump(1.0)
    from PyQt5.QtWidgets import QGroupBox
    gbs = {g.title(): g for g in w.findChildren(QGroupBox)}
    marks = [(i + 1, g) for i, g in enumerate(gbs.values())]
    shot(w, "27_设备仿真监视", marks + [(len(marks) + 1, w.map)])
    w.close()


safe(monitor)
print("SHOTS", ",".join(SHOTS))
os._exit(0)
