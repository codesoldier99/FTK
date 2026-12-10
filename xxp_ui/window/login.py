import os
import sys
import threading
import time
from PyQt5 import uic, QtCore
from PyQt5.QtCore import QPoint, Qt, QProcess
from PyQt5.QtGui import QMouseEvent
from PyQt5.QtWidgets import QMainWindow, QWidget, QApplication, QGraphicsDropShadowEffect  # noqa: keep QApplication for closeEvent
import warnings

import os as _os

# SIL 模式复用工厂同款 UI（离线栈 ui_lixian），界面与产线一致；工厂默认仍走 ui.py。
if _os.environ.get("XXP_MODE", "").lower() in ("sil", "sim", "offline"):
    from .ui_lixian import MyWindow
else:
    from .ui import MyWindow

warnings.filterwarnings("ignore", category=DeprecationWarning, message=".*sipPyTypeDict.*")

processes = []

admin_user_name = 'admin'
admin_password = '123456'

def clearFile(filepath):
    with open(filepath, 'w', encoding='utf-8') as file:
        file.write('')
        print('已清空',filepath)


class Login(QMainWindow):
    admin_user_name = admin_user_name
    admin_password = admin_password

    def __init__(self,ui_debug_queue, debug_ui_queue,ui_image_queue,image_ui_queue,exit_event):
        super().__init__()
        self.ui_debug_queue = ui_debug_queue
        self.debug_ui_queue = debug_ui_queue
        self.ui_image_queue = ui_image_queue
        self.image_ui_queue = image_ui_queue
        self.exit_event = exit_event
        self.InitUI()
        # clearFile('msg/shared_data_win_to_ZYC.txt')
        # clearFile('msg/shared_data_ZYC_to_win.txt')

    def mouseMoveEvent(self, e: QMouseEvent):  # 重写移动事件，控制窗口移动
        if self._startPos:
            self._endPos = e.pos() - self._startPos
            self.ui.move(self.ui.pos() + self._endPos)

    def mousePressEvent(self, e: QMouseEvent):
        self._isTracking = True
        self._startPos = QPoint(e.x(), e.y())

    def mouseReleaseEvent(self, e: QMouseEvent):
        self._isTracking = False
        self._startPos = None
        self._endPos = None

    def closeEvent(self, event):
        """登录窗关闭：若尚未进入主界面，则退出应用。"""
        self.exit_event.set()
        event.accept()
        # 主窗已打开时由主窗 closeEvent 负责 quit；此处仅处理「只关登录」
        if getattr(self, "main_window", None) is None:
            app = QApplication.instance()
            if app is not None:
                app.quit()

    def InitUI(self):
        from pathlib import Path as _Path
        ui_path = _Path(__file__).resolve().parents[1] / "ui" / "login.ui"
        self.ui: QWidget = uic.loadUi(str(ui_path), self)
        self.ui.setWindowFlag(QtCore.Qt.FramelessWindowHint)
        _sil = _os.environ.get("XXP_MODE", "").lower() in ("sil", "sim", "offline")
        # SIL: solid dark shell (no translucent) — avoids white banding / grab artifacts
        if _sil:
            self.ui.setAttribute(QtCore.Qt.WA_TranslucentBackground, False)
            try:
                from .ui_polish import BG_APP
                self.ui.setStyleSheet(f"background: {BG_APP};")
            except Exception:
                self.ui.setStyleSheet("background: #0B1220;")
        else:
            self.ui.setAttribute(QtCore.Qt.WA_TranslucentBackground)
        self.ui.setWindowTitle("xxp_ui SIL 登录" if _sil else "xxp_ui 登录")
        # 仅 SIL 或显式打开自适应时缩放登录窗，避免改工厂工控屏布局
        if _sil or _os.environ.get("XXP_UI_ADAPT", "").strip() in ("1", "true", "yes"):
            try:
                from .ui_adapt import adapt_login_window
                adapt_login_window(self.ui)
            except Exception as e:
                print(f"[Login] adapt failed: {e}")
        if _sil:
            try:
                from .ui_polish import polish_login_form
                polish_login_form(self.ui)
            except Exception as e:
                print(f"[Login] polish_login_form failed: {e}")
        self.ui.show()
        self.ui.raise_()
        self.ui.activateWindow()

        self.ui.pushButton.clicked.connect(self.AdminLogin)
        self.ui.pushButton_2.clicked.connect(self.UserLogin)
        self.ui.pushButton_3.clicked.connect(lambda: self.ui.stackedWidget.setCurrentIndex(1))

        self.ui.lineEdit_2.returnPressed.connect(self.AdminLogin)

        _sil2 = _os.environ.get('XXP_MODE', '').lower() in ('sil', 'sim', 'offline')
        if not _sil2:
            shadow = QGraphicsDropShadowEffect(self)
            shadow.setBlurRadius(15)
            shadow.setColor(Qt.gray)
            shadow.setOffset(5, 5)
            self.ui.frame.setGraphicsEffect(shadow)
        else:
            try:
                self.ui.frame.setGraphicsEffect(None)
            except Exception:
                pass

        self.ui.label_3.hide()
        if not _sil2:
            try:
                from .main_theme import apply_login as _apply_login_theme
                _apply_login_theme(self)
            except Exception as e:
                print(f"[Login] 主题未应用: {e}")

        self.ui.show()

    def AdminLogin(self):
        print('AdminLogin')
        admin = self.ui.lineEdit.text()
        password = self.ui.lineEdit_2.text()
        if admin == self.admin_user_name and password == self.admin_password:
            self.openWindow('admin')
            # process = QProcess(self)
            # process.start(r'D:\postgraduatefile\ZDevelp\Remote_Develop\ARemoteDevelop.exe')
            # # process.start(r'D:\postgraduatefile\ZDevelp_Confocal\ZDevelp_Confocal\ZDevelop.exe')
            # thread = threading.Thread(
            #     target=lambda: os.system(r'D:\postgraduatefile\ZDevelp_Confocal\ZDevelp_Confocal\ZDevelop.exe')
            # )
            # thread.start()
            #
            # window = MyWindow(mode='admin')
            # self.ui.close()
        else:
            self.ui.label_3.show()
            thread = threading.Thread(target=lambda: {time.sleep(1), self.ui.label_3.hide()})
            thread.start()

    def UserLogin(self):
        print('UserLogin')
        self.openWindow('user')
        # process = QProcess(self)
        # process.start(r'D:\postgraduatefile\ZDevelp\Remote_Develop\ARemoteDevelop.exe')
        # # process.start(r'D:\postgraduatefile\ZDevelp_Confocal\ZDevelp_Confocal\ZDevelop.exe')
        # thread = threading.Thread(
        #     target=lambda: os.system(r'D:\postgraduatefile\ZDevelp_Confocal\ZDevelp_Confocal\ZDevelop.exe'))
        # thread.start()
        # window = MyWindow(mode='user')
        # self.ui.close()
        #

    def openWindow(self, mode):
        global processes

        # 必须挂到 self：YOLO/torch 加载时常 gc.collect()，仅局部变量会被回收，
        # 主窗口销毁后「最后可见窗」关闭 → QApplication 直接退出（表现为点运行就闪退）。
        self.main_window = MyWindow(
            self.ui_debug_queue,
            self.debug_ui_queue,
            self.ui_image_queue,
            self.image_ui_queue,
            self.exit_event,
            mode=mode,
        )
        self.ui.hide()
