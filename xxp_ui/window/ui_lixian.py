# import halcon as ha
import queue
import threading
import time
import random
from functools import partial
from pathlib import Path

import cv2
import numpy as np
from PyQt5 import uic
from PyQt5.QtCore import QPoint, QTimer, QRect, pyqtSlot, QThread
from PyQt5.QtGui import QMouseEvent, QIcon
from PyQt5.QtWidgets import (
    QMainWindow, QGridLayout, QCheckBox, QPushButton, QLabel, QFileDialog, QMessageBox, QDialog,
    QVBoxLayout as _QVBoxLayout, QHBoxLayout as _QHBoxLayout, QComboBox, QDialogButtonBox,
    QApplication, QSizePolicy,
)
from PyQt5 import QtCore
from datebase.DB import DBController

from .utils import *
from .HistoryCard import HistoryCard
from collections import deque
from .Panel import SlidingPanel
from .NotificationManager import notification_manager
from .PictureViewer import ImageViewer


class MyWindow(QMainWindow):
    time1 = QTimer()  # 定时器500ms初始化
    myDatabase = None  # 惰性初始化：须在 bootstrap 切换 SQLite 之后再创建
    # tcp_client = TCPClient('localhost',port=27015)
    # g = gclib.py()
    # cam = CameraFactory()
    # Zmc = ZAUXDLL()
    # light = lightControllor()

    image_queue = queue.Queue(maxsize=144)

    samples_result = {}  # pos(int) -> sample dict（按孔位索引，便于点孔看图）
    # samples = []
    sample_res = []
    stopFlag = False
    Tray_id = None

    def __init__(self, ui_debug_queue, debug_ui_queue,ui_image_queue,image_ui_queue,exit_event,mode):
        super().__init__()

        self.scan_start_time = 0
        self.history_button = None
        self.mode = mode
        self.detect_button = None
        # SIL：默认使用环境变量中的离线数据集目录，免去每次弹窗选文件夹
        import os as _os
        self.offline_image_root = (_os.environ.get("XXP_OFFLINE_IMAGE_ROOT") or "").strip()
        self.model_path = (_os.environ.get("XXP_MODEL_PATH") or "").strip()

        self.ui_debug_queue = ui_debug_queue
        self.debug_ui_queue = debug_ui_queue
        self.ui_image_queue = ui_image_queue
        self.image_ui_queue = image_ui_queue
        self.exit_event = exit_event

        # 数据库：优先用 bootstrap 打过补丁的 DBController（SQLite），失败则占位
        if MyWindow.myDatabase is None:
            try:
                from datebase.DB import DBController as _DBC
                MyWindow.myDatabase = _DBC()
            except Exception as e:
                print(f"[UI] DB init deferred/fallback: {e}")

                class _NullDB:
                    def getLastTrayId(self):
                        return int(time.time()) % 100000

                    def addNewTrayToDB(self):
                        return None

                    def __getattr__(self, _name):
                        def _noop(*_a, **_k):
                            return None

                        return _noop

                MyWindow.myDatabase = _NullDB()
        self.myDatabase = MyWindow.myDatabase

        self.InitUI(mode)
        # SIL：参数在「参数配置」页统一管理，不再弹窗
        # self.detect_button.changeButtonType(50, 'pass')
        # self.detect_button.changeButtonType(1, 'pass')

        # print('gclib version:', self.g.GVersion())
        # self.g.GOpen('10.0.0.100 --direct -s ALL')
        #
        # strtemp = '192.168.0.11'
        # iresult = self.Zmc.ZAux_OpenEth(strtemp)
        # if 0 != iresult:
        #     print('运动控制卡连接失败')
        # else:
        #     print('运动控制卡连接成功')

    def mouseMoveEvent(self, e: QMouseEvent):  # 重写移动事件，控制窗口移动
        if self.isMaximized():
            return
        if self._startPos:
            self._endPos = e.pos() - self._startPos
            self.ui.move(self.ui.pos() + self._endPos)
            if hasattr(self.ui, "panel") and not self.ui.panel.isHidden():
                self.ui.panel.move(QRect(
                    self.ui.x() + self.ui.width(),
                    self.ui.y(),
                    self.ui.panel.width(),
                    self.ui.height()
                ).topLeft())

    def mousePressEvent(self, e: QMouseEvent):
        if self.isMaximized():
            self._startPos = None
            return
        self._isTracking = True
        self._startPos = QPoint(e.x(), e.y())

    def mouseReleaseEvent(self, e: QMouseEvent):
        self._isTracking = False
        self._startPos = None
        self._endPos = None


    def keyPressEvent(self, event):
        """Esc：全屏已关时，从详情/配置页退回检测主界面。"""
        try:
            from PyQt5.QtCore import Qt as _Qt
            if event.key() == _Qt.Key_Escape:
                ov = getattr(self, "_preview_overlay", None)
                if ov is not None and ov.isVisible():
                    self.hide_hole_preview()
                    return
                cur = 0
                try:
                    cur = int(self.ui.stackedWidget_2.currentIndex())
                except Exception:
                    cur = 0
                if cur != 0:
                    self.go_back()
                    if int(self.ui.stackedWidget_2.currentIndex()) != 0:
                        self.go_to_page(0)
                    return
        except Exception as e:
            print(f"[UI] keyPressEvent: {e}")
        try:
            super().keyPressEvent(event)
        except Exception:
            pass

    def closeEvent(self, event):
        """关闭主窗：通知后台并退出 QApplication（登录窗已 hide，不能依赖 QuitOnLastWindowClosed）。"""
        self.exit_event.set()
        event.accept()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def stateChanged(self):  # 定时器循环函数
        self._time, self._date, _ = getDateAndTime()
        self.ui.label_5.setText(self._time)

        # msg = self.image_ui_queue.get(0.01)
        # if msg:
        #     pos = msg['pos']
        #     res = msg['res']
        #     if res:
        #         self.detect_button.changeButtonType(pos, 'pass')
        #     else:
        #         self.detect_button.changeButtonType(pos, 'fail')

    def InitUI(self, mode):
        # 窗口初始化

        ui_dir = Path(__file__).resolve().parents[1] / "ui"
        self.ui: QWidget = uic.loadUi(str(ui_dir / "ftk.ui"), self)
        self.config_ui: QWidget = uic.loadUi(str(ui_dir / "config.ui"))
        # self.debug_ui = Debug_UI(self.g, self.cam, self.Zmc, self.light,self.image_queue)
        # self.debug_ui.hide()




        self.ui.setWindowFlag(QtCore.Qt.FramelessWindowHint)
        self.ui.setAttribute(QtCore.Qt.WA_TranslucentBackground)
        self.history_layout = QGridLayout(self.ui.scrollAreaWidgetContents_2)
        self.ui.stackedWidget_3.hide()

        # 消息通知管理器初始化label对象
        notification_manager.set_notification_label(self.ui.info)

        # 连接服务器
        # self.tcp_client = TCPClient('localhost', port=27015,func=self.receiveMessageFromZYC)

        # 定时器初始化，动态显示时间
        self.time1.timeout.connect(self.stateChanged)
        self.time1.start(500)

        # 槽函数连接及个别按钮失效初始化（工装盘按钮在自适应之后再创建，避免缩放后消失）
        self.ui.backBtn_2.clicked.connect(self.go_back)
        self.ui.backBtn_3.clicked.connect(self.go_back)
        self.ui.backBtn_4.clicked.connect(self.go_back)
        self.ui.ConfigBtn.clicked.connect(self.ShowStatistic)
        self.ui.ConfigBtn_2.clicked.connect(self.ShowStatistic)
        self.ui.panel = SlidingPanel(self.ui,self.myDatabase)
        self.ui.historyBtn.clicked.connect(self.toggle_side_panel)
        self.ui.setBtn_3.clicked.connect(lambda :self.ui.stackedWidget_2.setCurrentIndex(4))
        self.ui.runBtn.clicked.connect(self.runBtnClicked)
        self.ui.allStopBtn.clicked.connect(self.stop)
        self.ui.LoginBtn.clicked.connect(self.AdminLogin)
        self.ui.label_29.hide()
        self.ui.UnloginBtn.clicked.connect(self.AdminUnlogin)
        self.ui.ConfigBtn.setEnabled(False)
        self.initOfflineControls()
        self.initSilSettingsPage()

        # 调试2 默认接线在 polishSilAdminSidebar 中按 SIL 重绑；非 SIL 保留定位配置
        import os as _os_mode
        if _os_mode.environ.get("XXP_MODE", "").lower() not in ("sil", "sim", "offline"):
            self.ui.setBtn_4.clicked.connect(self.initConfigUI)

        # 屏幕自适应（固定几何 UI → 按屏幕比例放大）——须在 buttonInit 之前
        try:
            from .ui_adapt import adapt_main_window
            self._ui_scale = adapt_main_window(self.ui, design=(800, 720))
        except Exception as e:
            self._ui_scale = 1.0
            print(f"[UI] adapt_main_window failed: {e}")

        # 工装盘 144 孔：按缩放后的尺寸创建，并铺满中间区域
        self.buttonInit()
        self.ensureTrayLayout()

        # 无边框窗口：最小化 / 最大化 / 关闭
        try:
            from .ui_polish import install_window_controls
            install_window_controls(self.ui)
        except Exception as e:
            print(f"[UI] window chrome failed: {e}")

        # 回到检测主页，避免落在空白页
        try:
            self.ui.stackedWidget_2.setCurrentIndex(0)
        except Exception:
            pass

        # OK 片复核（顶栏「OK片复核」→ 预筛 + 人工逐框标注），失败不影响检测主流程
        try:
            from .ok_review_page import install_ok_review
            install_ok_review(self)
        except Exception as e:
            print(f"[UI] install_ok_review failed: {e}")

        self.ui.show()
        # 无边框窗：用 availableGeometry 强制铺满（可用 XXP_UI_MAXIMIZE=0 关闭）
        try:
            import os as _os_max
            if _os_max.environ.get("XXP_UI_MAXIMIZE", "1").strip().lower() not in ("0", "false", "no", "off"):
                from .ui_polish import force_maximize_frameless
                force_maximize_frameless(self.ui)
        except Exception as _e_max:
            print(f"[UI] force_maximize failed: {_e_max}")
            try:
                self.ui.showMaximized()
            except Exception:
                pass
        # 世界级工业视觉 HMI 抛光（Cognex/Keyence/Omron/MERLIC/Basler）
        try:
            import os as _os_batch
            from .ui_polish import apply_commercial_shell
            _batch = (_os_batch.environ.get("XXP_SIL_BATCH")
                      or _os_batch.environ.get("XXP_DEMO_BATCH")
                      or "9.29")
            apply_commercial_shell(self.ui, batch_name=str(_batch))
        except Exception as _e_shell:
            print(f"[UI] apply_commercial_shell failed: {_e_shell}")
        self.ui.raise_()
        self.ui.activateWindow()
        from PyQt5.QtCore import QTimer as _QTimer
        # Permanent L/R split from first paint (fixed ratios, not tiny→chaotic)
        self._xxp_split_left = 0.40
        try:
            self._ensure_preview_overlay()
            self.hide_hole_preview()  # shows placeholder, pane stays visible
        except Exception as _e_pane:
            print(f"[UI] init detail pane: {_e_pane}")
        try:
            from .ui_polish import polish_top_nav_icons, layout_window_chrome
            polish_top_nav_icons(self.ui, icon_size=28)
            layout_window_chrome(self.ui)
            self._xxp_nav_polished = True
        except Exception as _e_nav:
            print(f"[UI] init nav/chrome: {_e_nav}")
        _QTimer.singleShot(0, self._on_main_resized)
        _QTimer.singleShot(80, self._on_main_resized)
        _QTimer.singleShot(250, self._on_main_resized)
        _QTimer.singleShot(600, self._on_main_resized)

        # 页面控制队列初始化
        self.page_history = deque([0])

        # 统计图绘制初始化
        self.figBoxXXP = FigBox()  # 单个片统计
        self.figBoxTray = FigBox()  # 全盘统计左图
        self.figBoxTrayDefection = FigBox()  # 全盘统计右图

        layout = QVBoxLayout(self.ui.frame_46)

        # 创建 ImageViewerWidget 并指定 QFrame 作为父部件
        # 使用图像路径加载图像
        self.viewer = ImageViewer(self.ui.frame_46)

        layout1 = QVBoxLayout(self.ui.frame_47)

        # 创建 ImageViewerWidget 并指定 QFrame 作为父部件
        # 使用图像路径加载图像
        self.viewer1 = ImageViewer(self.ui.frame_47)
        # self.viewer.set_image('60+15.bmp')
        # 或者使用 NumPy 数组加载图像
        # img_np = np.random.randint(0, 256, (400, 600, 3), dtype=np.uint8)
        # self.viewer = ImageViewerWidget(img_np, self.frame)

        # 将 ImageViewerWidget 添加到 QFrame 的布局中
        layout.addWidget(self.viewer)
        layout1.addWidget(self.viewer1)

        # 设置 QFrame 的布局
        self.ui.frame_46.setLayout(layout)
        self.ui.frame_47.setLayout(layout1)
        # msg = {
        #     'func': 'run',
        #     'tray_id':self.Tray_id
        # }
        # self.tcp_client.send_message(msg)

        # 判断登录身份
        if mode == 'user':
            self.ui.setBtn.setVisible(False)
            self.ui.label_10.setVisible(False)
            try:
                self.ui.setBtn_4.setVisible(False)
                self.ui.label_11.setVisible(False)
            except Exception:
                pass
            self.ui.stackedWidget_4.setCurrentIndex(1)
        else:
            self.ui.stackedWidget_4.setCurrentIndex(0)
            self.polishSilAdminSidebar()

        # image_process_thread = threading.Thread(target=self.getInfoFromImageProcessor)
        # image_process_thread.start()
        #
        # debug_thread = threading.Thread(target=self.getInfoFromDebug)
        # debug_thread.start()

        self.getDebug_thread = GetInfo(self.debug_ui_queue)
        self.getDebug_thread.message_received.connect(self.getInfoFromDebug)
        self.getDebug_thread.start()

        self.getImage_thread = GetInfo(self.image_ui_queue)
        self.getImage_thread.message_received.connect(self.getInfoFromImageProcessor)
        self.getImage_thread.start()




        # panel.toggle_side_panel()

    def toggle_side_panel(self):
        if self.ui.panel.isHidden():
            # if self.Tray_id:
            #     self.ui.panel.addNewTrayHistory(self.Tray_id)
            self.ui.panel.show_animation(self.ui.geometry())
        else:
            self.ui.panel.hide_animation(self.ui.geometry())
            self.go_to_page(0)
            list = self.ui.panel.findChildren(HistoryCard)
            if list:
                for item in list:
                    item.is_chosen.variable = False

    def initConfigUI(self):
        print('config')
        buttonList = find_button(self.config_ui.frame_30)
        sheet = '''
                QPushButton{
                    border:1px solid black;
                    border-radius:15px;
                    background-color: rgb(217, 217, 217);

                    font: 10pt "黑体";
                }
                QPushButton:hover {
                    background-color: #555;  /* 鼠标悬停时的背景颜色 */
                    border-style: inset;
                }

                QPushButton:pressed {
                    background-color: #777;  /* 鼠标点击时的背景颜色 */
                    border-style: inset;
                }
                '''
        for (i, item) in enumerate(buttonList):
            item.setIcon(QIcon(None))
            item.setObjectName(f'config_{i + 1}')
            item.setText(f'{i + 1}')
            # print(f'func:positioning,number:{i + 1}')
            item.clicked.connect(partial(self.configSendMsg, i + 1))
            item.setStyleSheet(sheet)
            # item.setEnabled(False)
        self.config_ui.show()

    def initOfflineControls(self):
        # 兼容旧页：仅保留只读摘要；完整配置在「参数配置」页。
        self.offlineCheckBox = QCheckBox('离线检测', self.ui.page_2)
        self.offlineCheckBox.setGeometry(80, 300, 120, 30)
        self.offlineCheckBox.setChecked(True)
        self.offlineCheckBox.setStyleSheet('font: 12pt "黑体";')
        self.offlinePathLabel = QLabel(self.offline_image_root or '未选择目录（请到参数配置页设置）', self.ui.page_2)
        self.offlinePathLabel.setGeometry(80, 340, 450, 40)
        self.offlinePathLabel.setWordWrap(True)
        self.offlinePathLabel.setStyleSheet('font: 10pt "黑体"; color: rgb(80, 80, 80);')
        self.modelPathLabel = QLabel(self.model_path or '未选择模型（请到参数配置页设置）', self.ui.page_2)
        self.modelPathLabel.setGeometry(80, 385, 450, 50)
        self.modelPathLabel.setWordWrap(True)
        self.modelPathLabel.setStyleSheet('font: 10pt "黑体"; color: rgb(80, 80, 80);')

    def polishSilAdminSidebar(self):
        """整合「调试/调试2」：保留一个调试入口，调试2位改为参数配置（带图标）。
        同时统一 历史/设置/调试/参数配置 图标尺寸与风格，锁定顶栏高度。"""
        try:
            from .ui_polish import polish_top_nav_icons, layout_window_chrome
            polish_top_nav_icons(self.ui, icon_size=28)
            layout_window_chrome(self.ui)
        except Exception as e:
            print(f"[UI] polish_top_nav_icons failed: {e}")
            # 兜底：仍把调试2改成参数配置
            try:
                self.ui.label_11.setText("参数配置")
            except Exception:
                pass

        try:
            self.ui.setBtn.clicked.disconnect()
        except TypeError:
            pass
        try:
            self.ui.setBtn.clicked.connect(self.showSilDebugStatus)
        except Exception:
            pass
        try:
            self.ui.setBtn_4.clicked.disconnect()
        except TypeError:
            pass
        try:
            self.ui.setBtn_4.clicked.connect(self.openSilSettings)
        except Exception:
            pass

    def showSilDebugStatus(self):
        """单一调试入口：展示 SIL 硬件抽象状态，避免再开第二套调试窗。"""
        try:
            self.ui_debug_queue.put({"type": "Info", "data": "show"})
        except Exception:
            pass
        notification_manager.show_notification(
            "SIL 调试：仿真相机/运动/光源已就绪（无真实硬件）"
        )

    def openSilSettings(self):
        if hasattr(self, "_sil_settings_idx"):
            self.go_to_page(self._sil_settings_idx)
        else:
            notification_manager.show_notification("参数配置页未初始化")

    def initSilSettingsPage(self):
        """主界面嵌入统一参数配置页（替代启动弹窗）。"""
        try:
            from .sil_settings_page import SilSettingsPage, load_merged_settings, apply_settings_to_environ
            cfg = load_merged_settings()
            apply_settings_to_environ(cfg)
            paths = cfg.get("paths") or {}
            model = cfg.get("model") or {}
            if paths.get("offline_image_root"):
                self.offline_image_root = str(paths["offline_image_root"])
            if model.get("path"):
                self.model_path = str(model["path"])
            if hasattr(self, "offlinePathLabel"):
                self.offlinePathLabel.setText(self.offline_image_root or "未选择")
            if hasattr(self, "modelPathLabel"):
                self.modelPathLabel.setText(self.model_path or "未选择")

            self.sil_settings_page = SilSettingsPage(
                on_apply=self.onSilSettingsApplied,
                on_back=lambda: self.go_to_page(0),
            )
            self._sil_settings_idx = self.ui.stackedWidget_2.addWidget(self.sil_settings_page)
            # 入口只保留侧栏「参数配置」图标，不再叠放左上角浮动按钮
            if hasattr(self, "silSettingsBtn") and self.silSettingsBtn is not None:
                try:
                    self.silSettingsBtn.hide()
                    self.silSettingsBtn.deleteLater()
                except Exception:
                    pass
                self.silSettingsBtn = None
        except Exception as e:
            import traceback
            print("[SIL] initSilSettingsPage failed:", e)
            traceback.print_exc()

    def onSilSettingsApplied(self, cfg: dict):
        try:
            paths = cfg.get("paths") or {}
            model = cfg.get("model") or {}
            self.offline_image_root = str(paths.get("offline_image_root") or self.offline_image_root or "")
            self.model_path = str(model.get("path") or self.model_path or "")
            if hasattr(self, "offlinePathLabel"):
                self.offlinePathLabel.setText(self.offline_image_root or "未选择")
            if hasattr(self, "modelPathLabel"):
                self.modelPathLabel.setText(self.model_path or "未选择")
            conf = float(model.get("conf", 0.25))
            if self.model_path:
                self.ui_image_queue.put({"type": "reload_model", "model_path": self.model_path, "conf": conf})
            notification_manager.show_notification("参数已应用：数据盘/模型已更新")
            # 应用后回到主检测页
            self.go_to_page(0)
        except Exception as e:
            notification_manager.show_notification(f"应用参数失败: {e}")

    def chooseOfflineFolder(self):
        folder = QFileDialog.getExistingDirectory(self.ui, '选择离线原图目录（一盘数据）', self.offline_image_root or 'E:/')
        if folder:
            self.offline_image_root = folder
            if hasattr(self, 'offlinePathLabel'):
                self.offlinePathLabel.setText(folder)
            notification_manager.show_notification(f'已载入数据盘: {folder}')

    def chooseModelFile(self):
        start = self.model_path or r'd:\foctek_aoi_work\runs\detect'
        path, _ = QFileDialog.getOpenFileName(
            self.ui, '选择 YOLO 模型权重', start, 'YOLO Weights (*.pt *.engine);;All (*.*)'
        )
        if path:
            self.model_path = path
            if hasattr(self, 'modelPathLabel'):
                self.modelPathLabel.setText(path)
            self.ui_image_queue.put({'type': 'reload_model', 'model_path': path, 'conf': 0.25})
            notification_manager.show_notification(f'已切换模型: {path}')

    def configSendMsg(self, num):
        msg = {
            'type' : 'Control',
            'func': 'Move',
            'button_num': num
        }
        self.ui_debug_queue.put(msg)
        # self.tcp_client.send_message(msg)
        # sendDataToZYC(f'func:positioning,number:{num}')f


    def _expected_scan_total(self) -> int:
        """演示集实际孔位数；未知则 144。"""
        try:
            from pathlib import Path as _P
            import re as _re
            root = _P(self.offline_image_root) if self.offline_image_root else None
            if root and root.exists():
                pos = set()
                for f in root.glob("pos*_surface*_焦面.*"):
                    m = _re.search(r"pos(\d+)", f.name, _re.I)
                    if m:
                        pos.add(int(m.group(1)))
                if pos:
                    return len(pos)
        except Exception:
            pass
        return 144

    def _on_main_resized(self):
        """最大化/缩放后：主框铺满窗口 + 左右分屏重铺 + 顶栏控件复位。"""
        try:
            frame = getattr(self.ui, "frame", None)
            if frame is not None:
                # 留一点圆角边距
                m = 8
                frame.setGeometry(m, m, max(100, self.ui.width() - 2 * m), max(100, self.ui.height() - 2 * m))
                frame.setMinimumSize(0, 0)
                frame.setMaximumSize(16777215, 16777215)
        except Exception as e:
            print(f"[UI] expand frame: {e}")
        try:
            from .ui_polish import layout_window_chrome, polish_top_nav_icons
            layout_window_chrome(self.ui)
            # re-assert icon metrics after adapt/maximize geometry churn
            if not getattr(self, "_xxp_nav_polished", False):
                polish_top_nav_icons(self.ui, icon_size=28)
                self._xxp_nav_polished = True
        except Exception as e:
            print(f"[UI] chrome/nav on resize: {e}")
        try:
            self.ensureTrayLayout()
        except Exception as e:
            print(f"[UI] ensureTrayLayout: {e}")
        # KPI 条跟随
        try:
            from .ui_polish import layout_kpi_strip
            layout_kpi_strip(self.ui)
        except Exception:
            pass
        # 右侧详情栏始终跟随（固定左右分屏）
        try:
            self._ensure_preview_overlay()
            self._layout_preview_overlay()
            ov = getattr(self, "_preview_overlay", None)
            if ov is not None:
                ov.show()
                ov.raise_()
        except Exception as e:
            print(f"[UI] detail pane layout: {e}")

    def _ensure_preview_overlay(self):
        """同屏分栏预览（右半屏）：参考 Keyence zoom modal + Cognex WebHMI Display。"""
        if getattr(self, "_preview_overlay", None) is not None:
            return
        from PyQt5.QtWidgets import (
            QFrame, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy
        )
        from PyQt5.QtCore import Qt
        from .PictureViewer import ImageViewer
        try:
            from .ui_polish import preview_overlay_stylesheet, OK, NG
        except Exception:
            OK, NG = "#22C55E", "#EF4444"
            def preview_overlay_stylesheet():
                return ""

        host = getattr(self.ui, "frame_20", None) or getattr(self.ui, "frame", None) or self.ui
        ov = QFrame(host)
        ov.setObjectName("xxpPreviewOverlay")
        ov.setStyleSheet(preview_overlay_stylesheet())
        lay = QVBoxLayout(ov)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        top = QHBoxLayout()
        title = QLabel("孔位预览")
        title.setObjectName("xxpPreviewTitle")
        self._preview_title = title
        status = QLabel("—")
        status.setObjectName("xxpPreviewHint")
        self._preview_status = status
        hint = QLabel("左=面1　右=面2　·　点击左侧孔位查看瑕疵位置/类型")
        hint.setObjectName("xxpPreviewHint")
        back = QPushButton("清除选中")
        back.setObjectName("xxpBackTrayBtn")
        back.setCursor(Qt.PointingHandCursor)
        back.clicked.connect(self.hide_hole_preview)
        top.addWidget(title, 0)
        top.addWidget(status, 0)
        top.addWidget(hint, 1)
        top.addWidget(back, 0)
        lay.addLayout(top)

        defect_lab = QLabel("请点击左侧整盘示意中的孔位，查看瑕疵位置与类型示意图")
        defect_lab.setObjectName("xxpPreviewHint")
        defect_lab.setWordWrap(True)
        defect_lab.setMinimumHeight(36)
        self._preview_defect_lab = defect_lab
        lay.addWidget(defect_lab, 0)

        imgs = QHBoxLayout()
        imgs.setSpacing(10)
        left_box = QVBoxLayout()
        right_box = QVBoxLayout()
        l1 = QLabel("面 1")
        l1.setObjectName("xxpPreviewHint")
        l2 = QLabel("面 2")
        l2.setObjectName("xxpPreviewHint")
        self._preview_viewer_l = ImageViewer(ov)
        self._preview_viewer_r = ImageViewer(ov)
        self._preview_viewer_l.setMinimumHeight(240)
        self._preview_viewer_r.setMinimumHeight(240)
        self._preview_viewer_l.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._preview_viewer_r.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        left_box.addWidget(l1)
        left_box.addWidget(self._preview_viewer_l, 1)
        right_box.addWidget(l2)
        right_box.addWidget(self._preview_viewer_r, 1)
        imgs.addLayout(left_box, 1)
        imgs.addLayout(right_box, 1)
        lay.addLayout(imgs, 1)

        ov.hide()
        self._preview_overlay = ov
        self._preview_host = host

    def _layout_preview_overlay(self):
        """固定左右分屏：左 ~40% 整盘示意，右 ~58% 孔位瑕疵详情（启动即可见）。"""
        ov = getattr(self, "_preview_overlay", None)
        host = getattr(self, "_preview_host", None)
        if ov is None or host is None:
            return
        margin = 10
        gap = 10
        kpi_h = 74
        hw = max(200, host.width())
        hh = max(200, host.height())
        # Right pane ~58% (detail), left tray handled in ensureTrayLayout ~40%
        left_frac = float(getattr(self, "_xxp_split_left", 0.40))
        x = int(hw * left_frac) + gap
        y = kpi_h
        w = max(320, hw - x - margin)
        h = max(240, hh - y - margin)
        ov.setGeometry(x, y, w, h)
        ov.show()
        ov.raise_()

    def show_hole_preview(self, button_num: int, show0, show1, status: str, defections=None):
        """Update the permanent right-hand detail pane for the selected hole."""
        self._ensure_preview_overlay()
        self._layout_preview_overlay()
        self._selected_hole = int(button_num)
        self._preview_title.setText(f"孔位 {button_num}")
        try:
            st = getattr(self, "_preview_status", None)
            if st is not None:
                st.setText(str(status))
                if str(status).upper() in ("OK", "PASS", "合格", "PASS/OK") or str(status) in ("合格", "OK") or "OK" in str(status):
                    st.setObjectName("xxpPreviewStatusOK")
                elif str(status).upper() in ("NG", "FAIL", "不合格") or str(status) in ("不合格", "NG") or "NG" in str(status):
                    st.setObjectName("xxpPreviewStatusNG")
                else:
                    st.setObjectName("xxpPreviewHint")
                from .ui_polish import preview_overlay_stylesheet
                self._preview_overlay.setStyleSheet(preview_overlay_stylesheet())
        except Exception:
            pass
        # Defect position + type schematic summary
        try:
            dlab = getattr(self, "_preview_defect_lab", None)
            if dlab is not None:
                defs = defections if defections is not None else []
                if not defs:
                    sample = self.samples_result.get(int(button_num)) or {}
                    defs = sample.get("defections") or []
                if not defs:
                    if "OK" in str(status) or str(status) in ("合格",):
                        dlab.setText(f"孔位 {button_num}：合格，无瑕疵")
                    else:
                        dlab.setText(f"孔位 {button_num}：暂无瑕疵明细（可能尚未检测或未写入）")
                else:
                    lines = [f"孔位 {button_num} · 共 {len(defs)} 处瑕疵："]
                    type_map = {
                        "splash": "麻点/凹坑",
                        "pit": "凹坑",
                        "scratch": "划痕",
                        "chipping": "崩边",
                        "particle": "颗粒",
                        "stain": "脏污",
                    }
                    for i, d in enumerate(defs[:12], 1):
                        if not isinstance(d, dict):
                            lines.append(f"  {i}. {d}")
                            continue
                        raw_t = str(d.get("defection_type") or d.get("type") or "?")
                        tname = type_map.get(raw_t.lower(), raw_t)
                        pos = d.get("defection_pos") or d.get("pos") or d.get("center_rc") or "—"
                        size = d.get("defection_size") or d.get("size") or ""
                        size_s = f" · 尺寸 {size}" if size not in ("", None) else ""
                        lines.append(f"  {i}. [{tname}] 位置 {pos}{size_s}")
                    if len(defs) > 12:
                        lines.append(f"  …另有 {len(defs) - 12} 处")
                    dlab.setText("\n".join(lines))
        except Exception as e:
            print(f"[UI] defect summary: {e}")
        if show0 is not None:
            self._preview_viewer_l.display_image(show0)
        if show1 is not None:
            self._preview_viewer_r.display_image(show1)
        self._preview_overlay.show()
        self._preview_overlay.raise_()
        try:
            notification_manager.show_notification(
                f"已选孔位 {button_num} → {status}"
            )
        except Exception:
            pass

    def hide_hole_preview(self):
        """Clear selection; keep the right detail pane visible (fixed split)."""
        self._selected_hole = None
        try:
            if getattr(self, "_preview_title", None) is not None:
                self._preview_title.setText("孔位详情")
            if getattr(self, "_preview_status", None) is not None:
                self._preview_status.setText("未选中")
                self._preview_status.setObjectName("xxpPreviewHint")
            if getattr(self, "_preview_defect_lab", None) is not None:
                self._preview_defect_lab.setText("请点击左侧整盘示意中的孔位，查看瑕疵位置与类型示意图")
            for viewer in (
                getattr(self, "_preview_viewer_l", None),
                getattr(self, "_preview_viewer_r", None),
            ):
                if viewer is None:
                    continue
                try:
                    viewer.display_image(None)
                except Exception:
                    pass
        except Exception:
            pass
        ov = getattr(self, "_preview_overlay", None)
        if ov is not None:
            try:
                from .ui_polish import preview_overlay_stylesheet
                ov.setStyleSheet(preview_overlay_stylesheet())
            except Exception:
                pass
            ov.show()
            ov.raise_()
        # still close any accidental fullscreen viewers below
        _ = None  # placeholder so following viewer-close loop stays intact
        # 关闭可能的全屏看图
        for viewer in (
            getattr(self, "_preview_viewer_l", None),
            getattr(self, "_preview_viewer_r", None),
            getattr(self, "viewer", None),
            getattr(self, "viewer1", None),
        ):
            try:
                fw = getattr(viewer, "fullscreen_window", None)
                if fw is not None:
                    fw.close()
            except Exception:
                pass


    def buttonInit(self):
        scale = float(getattr(self, "_ui_scale", 1.0) or 1.0)
        # initial size; ensureTrayLayout() will apply_fit_size to true 12x12 fit
        btn_size = max(16, min(40, int(round(28 * min(scale, 1.4)))))
        self.detect_button = initButtons(self.ui, self.ui.frame_30, btn_size, "detect")
        self.history_button = initButtons(self.ui, self.ui.frame_38, btn_size, "history")

    def ensureTrayLayout(self):
        """把 frame_30 工装盘铺满 frame_20，并按可用区域缩放 144 孔。"""
        try:
            f20 = self.ui.frame_20
            f30 = self.ui.frame_30
            f33 = getattr(self.ui, "frame_33", None)
            f86 = getattr(self.ui, "frame_86", None)  # 全盘统计
            plate = getattr(self.ui, "plateNum", None)
            # CRITICAL: kpi_h must be defined (was NameError → tray never laid out)
            kpi_h = 74
            w, h = max(f20.width(), 1), max(f20.height(), 1)
            scale = float(getattr(self, "_ui_scale", 1.0) or 1.0)
            left = max(56, int(round(68 * min(scale, 1.35))))
            right = max(88, int(round(90 * min(scale, 1.35))))
            if f33 is not None:
                f33.setGeometry(0, kpi_h, left, min(max(0, h - kpi_h), max(120, int(round(220 * min(scale, 1.35))))))
                f33.raise_()
            # f86 / plateNum: keep plate badge under tray; stats frame hidden in split mode
            if plate is not None:
                pw = max(90, int(round(120 * min(scale, 1.35))))
                ph = max(36, int(round(44 * min(scale, 1.35))))
                plate.setGeometry(left, max(kpi_h, h - ph - 6), pw, ph)
                plate.raise_()
            # Fixed L/R split: tray occupies left ~40% of frame_20 (right is detail pane)
            left_frac = float(getattr(self, "_xxp_split_left", 0.40))
            gap = 10
            tray_w = max(160, int(w * left_frac) - left - gap)
            # keep a little right gutter unused by tray (detail pane owns it)
            tray_h = max(120, h - 4)
            well_h = max(80, int(tray_h) - kpi_h)
            f30.setGeometry(left, kpi_h, tray_w, well_h)
            # hide old right-side chrome that used to sit over the detail pane
            if f86 is not None:
                try:
                    f86.hide()
                except Exception:
                    pass
            if plate is not None:
                try:
                    plate.raise_()
                except Exception:
                    pass
            try:
                from .ui_polish import tray_well_stylesheet, layout_kpi_strip
                layout_kpi_strip(self.ui)
                f30.setStyleSheet(tray_well_stylesheet())
            except Exception:
                f30.setStyleSheet("QFrame#frame_30{background: #182235; border: 1px solid #2A3648; border-radius: 12px;}")
            f30.show()
            f30.raise_()
            # fit 12x12 hole buttons into the well — fill most of each cell
            if self.detect_button is not None:
                inner_w = max(80, tray_w - 4)
                inner_h = max(80, well_h - 4)
                cell = int(min(inner_w / 12.0, inner_h / 12.0))
                # Use ~92% of cell so circles are large; soft cap 72 matches Button.apply_fit_size
                btn_size = max(14, min(72, int(cell * 0.92)))
                try:
                    self.detect_button.apply_fit_size(btn_size)
                    self.detect_button.enable_all_for_select()
                except Exception as _e_fit:
                    print(f"[UI] apply_fit_size: {_e_fit}")
                self.detect_button.show()
                self.detect_button.setMinimumSize(0, 0)
                self.detect_button.setMaximumSize(16777215, 16777215)
                try:
                    self.detect_button.resize(max(100, tray_w - 4), max(100, well_h - 4))
                except Exception:
                    pass
                lay = f30.layout()
                if lay is not None:
                    lay.setContentsMargins(2, 2, 2, 2)
                    lay.setSpacing(0)
                    lay.activate()
            print(f"[UI] tray layout frame_20={w}x{h} frame_30={tray_w}x{well_h} btn={btn_size if self.detect_button else '-'} scale={scale:.2f}")
        except Exception as e:
            print(f"[UI] ensureTrayLayout failed: {e}")

    def resizeEvent(self, event):
        try:
            super().resizeEvent(event)
        except Exception:
            pass
        try:
            self._on_main_resized()
        except Exception:
            try:
                self.ensureTrayLayout()
            except Exception:
                pass

        # main_frame = QFrame(self)
        # main_layout = QVBoxLayout()
        # main_layout.addWidget(main_frame)
        # Button = Buttons(main_frame, 30)
        # self.ui.frame_30.setLayout(main_layout)
        # detectButtonManager = ButtonManager(self.ui.frame_30)
        # buttonList = detectButtonManager.buttons
        # for (i, item) in enumerate(buttonList):
        #     item.setIcon(QIcon(None))
        #     item.setObjectName(f'detect_{i + 1}')
        #     item.clicked.connect(self.XXPResShowBtnClick)
        #     item.setEnabled(False)
        # historyButtonManager = ButtonManager(self.ui.frame_38)
        # buttonList = historyButtonManager.buttons
        # for (i, item) in enumerate(buttonList):
        #     item.setIcon(QIcon(None))
        #     item.setObjectName(f'detect_{i + 1}')
        #     item.clicked.connect(self.XXPResShowBtnClick)

        # buttonList = find_button(self.ui.frame_30)
        # sheet = '''
        # QPushButton{
        #     border:1px solid black;
        #     border-radius:15px;
        #     background-color: rgb(217, 217, 217);
        #
        #     font: 10pt "黑体";
        # }
        # '''
        # for (i, item) in enumerate(buttonList):
        #     item.setIcon(QIcon(None))
        #     item.setObjectName(f'detect_{i + 1}')
        #     item.setText(f'{i + 1}')
        #     item.clicked.connect(self.XXPResShowBtnClick)
        #     item.setStyleSheet(sheet)
        #     item.setEnabled(False)
        #
        # buttonList = find_button(self.ui.frame_38)
        # for (i, item) in enumerate(buttonList):
        #     item.setIcon(QIcon(None))
        #     item.setObjectName(f'history_{i + 1}')
        #     item.setText(f'{i + 1}')
        #     item.clicked.connect(self.XXPResShowBtnClick)
        #     item.setStyleSheet(sheet)

        # --test
        # button = self.findChild(QPushButton, 'detect_1')
        # changeSampleState(button, 1)

    @staticmethod
    def _msg_summary(msg) -> str:
        """避免 print 整包消息（含 2048 图）导致控制台刷爆/闪退。"""
        if not isinstance(msg, dict):
            return repr(type(msg))
        t = msg.get("type")
        if t == "Sample_detection_result":
            sd = msg.get("sample_data") or {}
            return f"{{type=Sample_detection_result pos={sd.get('pos')} quality={sd.get('quality')}}}"
        if t == "info":
            return f"{{type=info data={msg.get('data')!r}}}"
        return f"{{type={t} keys={list(msg.keys())}}}"

    @pyqtSlot(dict)
    def getInfoFromImageProcessor(self,msg): # 获取从图像处理进程发来的消息
        import traceback
        try:
            print(self._msg_summary(msg))
            if not isinstance(msg, dict):
                return
            if msg.get('type') == 'Sample_detection_result':
                sample_result = msg['sample_data']
                pos = int(sample_result['pos'])
                res = sample_result['quality']
                result_pic_path = sample_result.get('result_pic_path') or {}
                # 不常驻内存大图：点孔时从磁盘/原图目录加载
                defections = sample_result.get('defections') or []
                defects_num = len(defections)

                try:
                    s1 = result_pic_path.get('surface_1', '') if isinstance(result_pic_path, dict) else ''
                    s2 = result_pic_path.get('surface_2', '') if isinstance(result_pic_path, dict) else ''
                    data = {
                        'Tray_id': self.Tray_id,
                        'quality': res,
                        'pic_path': f'{s1}*{s2}',
                        'pos': pos,
                        'defection_num': defects_num,
                    }
                    self.myDatabase.addNewSampleToDB(data)
                    sample_id = self.myDatabase.getLastSampleId() - 1
                    threading.Thread(
                        target=self.saveDefectionsToDB, args=(sample_id, defections), daemon=True
                    ).start()
                except Exception as e:
                    print(f"[UI] DB write sample failed pos={pos}: {e}")

                self.samples_result[pos] = {
                    'pos': pos,
                    'res': res,
                    'result_pic_path': result_pic_path,
                    'result_img': None,
                    'pic_path': sample_result.get('pic_path'),
                    'defections': defections,
                }
                # Live-refresh right pane if this hole is currently selected
                try:
                    if getattr(self, "_selected_hole", None) == pos:
                        self.XXPResShowBtnClick_for_pos(pos)
                except Exception:
                    pass
                try:
                    self.detect_button.changeButtonType(pos, 'pass' if res else 'fail')
                except Exception as e:
                    print(f"[UI] changeButtonType failed: {e}")
                total = self._expected_scan_total()
                done_n = len(self.samples_result)
                ok_n = sum(1 for s in self.samples_result.values() if s.get('res'))
                ng_n = done_n - ok_n
                try:
                    from .ui_polish import update_kpi_strip
                    update_kpi_strip(self.ui, ok=ok_n, ng=ng_n, done=done_n, total=total)
                except Exception:
                    pass
                notification_manager.show_notification(
                    f'检测中...({done_n}/{total})  当前孔位 {pos}'
                )

            if msg.get('type') == 'camera_quality':
                # 相机质量预警 / 整盘汇总（image_processor_updown._camera_qc_*）
                try:
                    notification_manager.set_sticky(str(msg.get('data', '')))
                except Exception as e:
                    print(f"[UI] camera_quality: {e}")
            if msg.get('type') == 'info':
                if msg.get('data') == 'finish':
                    end_time = time.time()
                    duration = end_time - (self.scan_start_time or end_time)
                    try:
                        if self.Tray_id is not None:
                            self.myDatabase.updateTrayDetectDuration(self.Tray_id, duration)
                    except Exception:
                        pass
                    done = len(self.samples_result)
                    ok_n = sum(1 for s in self.samples_result.values() if s.get('res'))
                    ng_n = done - ok_n
                    try:
                        from .ui_polish import update_kpi_strip
                        update_kpi_strip(
                            self.ui, ok=ok_n, ng=ng_n, done=done,
                            total=self._expected_scan_total(),
                        )
                    except Exception:
                        pass
                    # 演示集 <<144：未扫孔标为 unscanned，避免像「卡在 14」
                    try:
                        scanned = set(int(k) for k in self.samples_result.keys())
                        for i in range(1, 145):
                            if i not in scanned:
                                self.detect_button.changeButtonType(i, 'unscanned')
                    except Exception as _e_uns:
                        print(f"[UI] mark unscanned failed: {_e_uns}")
                    try:
                        notification_manager.show_notification(
                            f'检测完成：本批 {done} 件（OK={ok_n} NG={ng_n}），用时{duration:.1f}s；'
                            f'灰蓝孔=未扫描；点击绿/红孔在主界面看图'
                        )
                    except Exception:
                        pass
                    try:
                        self.ui.ConfigBtn.setEnabled(True)
                        self.ui.runBtn.setEnabled(True)
                    except Exception:
                        pass
                    print(f"[UI] detect finish done={done} OK={ok_n} NG={ng_n} {duration:.1f}s")
                elif isinstance(msg.get('data'), str) and msg['data']:
                    notification_manager.show_notification(str(msg['data']))
        except Exception as e:
            print(f"[UI] getInfoFromImageProcessor error: {e}")
            traceback.print_exc()
            try:
                self.ui.runBtn.setEnabled(True)
            except Exception:
                pass
        # while True:
        #     try:
        #         msg = self.image_ui_queue.get(2)
        #         if msg:
        #             print(msg)
        #             if msg['type']=='Sample_detection_result':
        #
        #                 sample_result = msg['sample_data']
        #
        #                 pos = sample_result['pos']
        #                 res = sample_result['quality']
        #                 result_pic_path = sample_result['result_pic_path']
        #
        #                 sample={
        #                     'res':res,
        #                     'result_pic_path':result_pic_path
        #                 }
        #
        #                 self.samples_result.append(sample)
        #
        #                 if res:
        #                     self.detect_button.changeButtonType(pos, 'pass')
        #                 else:
        #                     self.detect_button.changeButtonType(pos, 'fail')
        #                 total = self._expected_scan_total()
                done_n = len(self.samples_result)
                notification_manager.show_notification(
                    f'检测中...({done_n}/{total})  当前孔位 {pos}'
                )
        #             if msg['type']=='info':
        #                 notification_manager.show_notification(f'检测完成，检测用时：')
        #
        #
        #     except queue.Empty:
        #         pass

    def saveDefectionsToDB(self,sample_id,defections):
        for defection in defections:
            data = {
                'Sample_id': sample_id,
                'defection_type': defection['defection_type'],
                'defection_pos': str(defection['defection_pos']),
                'defection_size': defection["defection_size"]}
            self.myDatabase.addNewDefectionToDB(data)

    @pyqtSlot(dict)
    def getInfoFromDebug(self,msg): # 获取从debug发来的消息
        if not isinstance(msg, dict):
            return
        data = msg.get('data')
        mtype = msg.get('type')
        if mtype == 'info':
            if isinstance(data, dict) and 'start_time' in data:
                self.scan_start_time = data['start_time']
            elif isinstance(data, str) and data:
                notification_manager.show_notification(data)
        if mtype == 'hardware_info':
            notification_manager.show_notification('设备初始化完成！')
        if mtype == 'error':
            notification_manager.show_notification(str(data))
            try:
                self.ui.runBtn.setEnabled(True)
            except Exception:
                pass
        # try:
        #     msg = self.debug_ui_queue.get(2)
        #     if msg:
        #         if msg['type'] == 'info':
        #             data = msg['data']
        #             self.scan_start_time = data['start_time']
        #             print(f'检测开始时间为：{self.scan_start_time}')
        #
        # except queue.Empty:
        #     pass
    # @pyqtSlot(str)
    # def receiveMessageFromZYC(self,message):
    #     if message:
    #         # try:
    #             # Convert JSON string to Python dictionary
    #             msg = json.loads(message)
    #             print('接收到服务器消息：',msg)
    #             # try:
    #             if not self.stopFlag:
    #                 if isinstance(msg, dict):
    #                     data = msg['data']
    #                     if msg['type'] == 'new_sample':
    #
    #                         # self.samples.append(data['pic_path'])
    #                         img = ha.read_image(data['pic_path'])
    #                         res,quality,defections = detect(img)
    #                         self.viewer.set_image(res)
    #                         if not quality:
    #                             self.detect_button.changeButtonType(data['pos'], 'fail')
    #                         else:
    #                             self.detect_button.changeButtonType(data['pos'], 'pass')
    #
    #                         sample_data = {
    #                                 'Tray_id': data['tray_id'],
    #                                 'quality': int(quality),#1--合格，0--不合格
    #                                 'pic_path': data['pic_path'],
    #                                 'pos': data['pos'],
    #                                 'defection_num': len(defections)
    #                             }
    #                         # print(sample_data)
    #                         self.myDatabase.addNewSampleToDB(sample_data)
    #                         Sample_id = self.myDatabase.getLastSampleId()
    #                         defection_data = []
    #                         if defections:
    #                             for defection in defections:
    #                                 temp = {
    #                                     'Sample_id': Sample_id,
    #                                     'defection_type': defection['defection_type'],
    #                                     'defection_pos': json.dumps(defection['defection_pos']),
    #                                     'defection_size': defection['defection_size'],
    #                                 }
    #                                 defection_data.append(temp)
    #                                 self.myDatabase.addNewDefectionToDB(temp)
    #                             notification_manager.show_notification(f'检测中...({data["pos"]}/144)')
    #                         self.samples.append({
    #                                 'sample_data':sample_data,
    #                                 'defection_data':defection_data
    #                             })
    #                         if data["pos"] >= 144:
    #                             notification_manager.show_notification('检测完成(144/144)')
    #                             self.ui.ConfigBtn.setEnabled(True)
    #                             self.ui.runBtn.setEnabled(True)
    #                             self.ui.panel.addNewTrayHistory(self.Tray_id)
    #
    #
    #                             # image_data = base64.b64decode(data['image'])
    #                             # # 将二进制数据转换为 NumPy 数组
    #                             # nparr = np.frombuffer(image_data, np.uint8)
    #                             # # 使用 OpenCV 解码图像
    #                             # image = cv2.imdecode(nparr, cv2.IMREAD_GRAYSCALE)
    #                             # image_halcon = ha.himage_from_numpy_array(image)
    #                             # res = detect(image_halcon)
    #                             # cv2.imwrite('out.bmp',res)
    #
    #                         # if msg['type'] == 'new_sample':
    #                         #     sample_data = {
    #                         #         'Tray_id': data['tray_id'],
    #                         #         'quality': data['quality'],
    #                         #         'pic_path': data['pic_path'],
    #                         #         'pos': data['pos'],
    #                         #         'defection_num': len(data['defection'])
    #                         #     }
    #                         #     self.myDatabase.addNewSampleToDB(sample_data)
    #                         #     Sample_id = self.myDatabase.getLastSampleId()
    #                         #     pos = data['pos']
    #                         #     if data['quality'] == 0:
    #                         #         self.detect_button.changeButtonType(pos,'fail')
    #                         #     else:
    #                         #         self.detect_button.changeButtonType(pos,'pass')
    #                         #     defection_data = []
    #                         #     if data['defection']:
    #                         #         for defection in data['defection']:
    #                         #             temp = {
    #                         #                 'Sample_id': Sample_id,
    #                         #                 'defection_type': defection['defection_type'],
    #                         #                 'defection_pos': json.dumps(defection['defection_pos']),
    #                         #                 'defection_size': defection['defection_size'],
    #                         #             }
    #                         #             defection_data.append(temp)
    #                         #             self.myDatabase.addNewDefectionToDB(temp)
    #                         #         notification_manager.show_notification(f'检测中...({data["pos"]}/144)')
    #                         #     self.samples.append({
    #                         #         'sample_data':sample_data,
    #                         #         'defection_data':defection_data
    #                         #     })
    #                         #
    #                         #
    #                         #     if data["pos"] >= 144:
    #                         #         notification_manager.show_notification('检测完成(144/144)')
    #                         #         self.ui.ConfigBtn.setEnabled(True)
    #                         #         self.ui.runBtn.setEnabled(True)
    #                         #         self.ui.panel.addNewTrayHistory(self.Tray_id)
    #
    #         #     except Exception as e:
    #         #         print(e)
    #         #
    #         # except json.JSONDecodeError as e:
    #         #     print(f"Failed to decode JSON: {e}")
    #
    #     # self.ZYCMsg = message
    #     # if self.ZYCMsg:
    #     #     # print('接收到服务器消息：', self.ZYCMsg)
    #     #     try:
    #     #         if not self.stopFlag:
    #     #             if isinstance(self.ZYCMsg, dict):
    #     #                 data = self.ZYCMsg['data']
    #     #                 if self.ZYCMsg['type'] == 'new_sample':
    #     #                     # print(data['defection'])
    #     #                     sample_data = {
    #     #                         'Tray_id': data['tray_id'],
    #     #                         'quality': data['quality'],
    #     #                         'pic_path': data['pic_path'],
    #     #                         'pos': data['pos'],
    #     #                         'defection_num': len(data['defection'])
    #     #                     }
    #     #
    #     #                     Sample_id = self.myDatabase.getLastSampleId()
    #     #                     pos = data['pos']
    #     #                     # button = self.findChild(QPushButton, f'detect_{pos}')
    #     #                     # changeSampleState(button, int(data['quality']))
    #     #                     if data['quality'] == 0:
    #     #                         self.detect_button.changeButtonType(pos,'fail')
    #     #                     else:
    #     #                         self.detect_button.changeButtonType(pos,'pass')
    #     #                     defection_data = {}
    #     #                     if data['defection']:
    #     #                         for defection in data['defection']:
    #     #                             defection_data = {
    #     #                                 'Sample_id': Sample_id,
    #     #                                 'defection_type': defection['defection_type'],
    #     #                                 'defection_pos': json.dumps(defection['defection_pos']),
    #     #                                 'defection_size': defection['defection_size'],
    #     #                             }
    #     #                             # print(defection_data)
    #     #                             # self.myDatabase.addNewDefectionToDB(defection_data)
    #     #                         self.ui.info.setText(f'检测中...({data["pos"]}/144)')
    #     #                     self.samples.append({
    #     #                         'sample_data':sample_data,
    #     #                         'defection_data':defection_data
    #     #                     })
    #     #
    #     #
    #     #                     if data["pos"] >= 144:
    #     #                         self.ui.info.setText('检测完成(144/144)')
    #     #                         self.ui.ConfigBtn.setEnabled(True)
    #     #                         self.ui.runBtn.setEnabled(True)
    #     #                         DBThread = threading.Thread(target=self.addSampleToDB)
    #     #                         DBThread.start()
    #     #
    #     #     except Exception as e:
    #     #         print(e)


    def go_to_page(self, index):
        try:
            index = int(index)
        except Exception:
            index = 0
        if not hasattr(self, "page_history") or self.page_history is None:
            from collections import deque
            self.page_history = deque([0])
        if not self.page_history:
            self.page_history.append(0)
        if index != self.page_history[-1]:
            self.page_history.append(index)
        self.ui.stackedWidget_2.setCurrentIndex(index)

    def go_back(self):
        """返回上一页；历史异常时强制回到检测主界面(index=0)。"""
        try:
            if not hasattr(self, "page_history") or self.page_history is None:
                from collections import deque
                self.page_history = deque([0])
            if len(self.page_history) > 1:
                # 移除当前页面索引
                self.page_history.pop()
                previous_index = self.page_history[-1]
            else:
                previous_index = 0
                self.page_history = type(self.page_history)([0])
            self.ui.stackedWidget_2.setCurrentIndex(int(previous_index))
            if int(previous_index) == 0:  # 若回退页为首页，关闭历史记录栏
                try:
                    if hasattr(self.ui, "panel") and not self.ui.panel.isHidden():
                        self.toggle_side_panel()
                except Exception:
                    pass
            # 关闭可能残留的全屏看图窗
            for viewer in (getattr(self, "viewer", None), getattr(self, "viewer1", None)):
                try:
                    fw = getattr(viewer, "fullscreen_window", None)
                    if fw is not None:
                        fw.close()
                except Exception:
                    pass
        except Exception as e:
            print(f"[UI] go_back fallback to home: {e}")
            try:
                self.ui.stackedWidget_2.setCurrentIndex(0)
            except Exception:
                pass


    def XXPResShowBtnClick_for_pos(self, button_num: int):
        """Programmatic select (e.g. live update while scanning)."""
        sample = self.samples_result.get(int(button_num))
        if not sample:
            return
        from pathlib import Path as _P
        def _load_file(path: str):
            if not path:
                return None
            p = _P(path)
            if not p.exists():
                return None
            data = np.fromfile(str(p), dtype=np.uint8)
            return cv2.imdecode(data, cv2.IMREAD_COLOR)
        def _load_orig(surface: int):
            root = self.offline_image_root
            if not root:
                return None
            for name in (
                f'pos{button_num}_surface{surface}_焦面.jpg',
                f'pos{button_num}_surface{surface}_焦面.bmp',
                f'pos{button_num}_surface{surface}_焦面.png',
            ):
                p = _P(root) / name
                if p.exists():
                    data = np.fromfile(str(p), dtype=np.uint8)
                    return cv2.imdecode(data, cv2.IMREAD_COLOR)
            return None
        rpp = sample.get('result_pic_path') or {}
        s1 = rpp.get('surface_1') if isinstance(rpp, dict) else None
        s2 = rpp.get('surface_2') if isinstance(rpp, dict) else None
        orig0, orig1 = _load_orig(1), _load_orig(2)
        show0 = orig0 if orig0 is not None else _load_file(s1)
        show1 = orig1 if orig1 is not None else _load_file(s2)
        status = 'OK(绿)' if sample.get('res') else 'NG(红)'
        self.show_hole_preview(
            int(button_num), show0, show1, status,
            defections=sample.get('defections') or [],
        )

    def XXPResShowBtnClick(self):#数字按钮：选中孔位 → 右侧详情（瑕疵位置/类型示意）
        button = self.ui.sender()

        if button:
            buttonName = button.objectName()
            button_num = int(buttonName.split('_')[1])  # 1..144 孔位
            sample = self.samples_result.get(button_num)

            def _load_file(path: str):
                if not path:
                    return None
                from pathlib import Path as _P
                p = _P(path)
                if not p.exists():
                    return None
                data = np.fromfile(str(p), dtype=np.uint8)
                return cv2.imdecode(data, cv2.IMREAD_COLOR)

            def _load_orig(surface: int):
                root = self.offline_image_root
                if not root:
                    return None
                from pathlib import Path as _P
                for name in (
                    f'pos{button_num}_surface{surface}_焦面.jpg',
                    f'pos{button_num}_surface{surface}_焦面.bmp',
                    f'pos{button_num}_surface{surface}_焦面.png',
                ):
                    p = _P(root) / name
                    if p.exists():
                        data = np.fromfile(str(p), dtype=np.uint8)
                        return cv2.imdecode(data, cv2.IMREAD_COLOR)
                return None

            if not sample:
                # Still select the hole; try loading offline originals if present
                orig0, orig1 = _load_orig(1), _load_orig(2)
                self.show_hole_preview(
                    button_num, orig0, orig1, "未检测", defections=[]
                )
                notification_manager.show_notification(f'已选孔位 {button_num}（尚无检测结果）')
                return

            # 优先原图；其次结果图路径（不再依赖内存中的大图）
            rpp = sample.get('result_pic_path') or {}
            s1 = rpp.get('surface_1') if isinstance(rpp, dict) else None
            s2 = rpp.get('surface_2') if isinstance(rpp, dict) else None
            orig0, orig1 = _load_orig(1), _load_orig(2)
            show0 = orig0 if orig0 is not None else _load_file(s1)
            show1 = orig1 if orig1 is not None else _load_file(s2)
            status = 'OK(绿)' if sample.get('res') else 'NG(红)'
            self.show_hole_preview(
                button_num, show0, show1, status,
                defections=sample.get('defections') or [],
            )




            #
            # self.ui.label_28.setText('样品位置编号:' + str(button_num))
            # if buttonName.split('_')[0] == 'detect':
            #     Tray_id = self.Tray_id
            # else:
            #     Tray_id = int(self.ui.label_26.text().split('：')[1])
            # #
            # self.ui.label_27.setText(f'盘编号：{Tray_id}')
            # time_info = self.myDatabase.getTrayDetectTime(Tray_id)
            # self.ui.label_30.setText(f'时间：{time_info}')
            #
            # count_splash = 0
            # count_scratch = 0
            # count_chipping = 0
            # def_info = self.myDatabase.getDefectionByPos(Tray_id, int(button_num))
            # if def_info:
            #     for defection in def_info:
            #         if defection['defection_type'] == 'splash':
            #             count_splash += 1
            #         elif defection['defection_type'] == 'scratch':
            #             count_scratch += 1
            #         else:
            #             count_chipping += 1
            #
            #     # data = {
            #     #     'x': ['麻点', '划痕', '崩边'],
            #     #     'y': [count_splash, count_scratch, count_chipping],
            #     #     'title': '单片样品瑕疵数量统计图'
            #     # }
            #     # data = {'麻点': count_splash, '划痕': count_scratch, '崩边': count_chipping}
            #     data = {
            #         'data': {'麻点': count_splash, '划痕': count_scratch, '崩边': count_chipping},
            #         'title': '单片样品瑕疵数量统计图'
            #     }
            #     plotFig(self.ui.frame_113, data, self.figBoxXXP)
            #     # plotFig(data, self.ui, self.ui.frame_113)
            # else:
            #     # data = {
            #     #     'x': ['麻点', '划痕', '崩边'],
            #     #     'y': [0, 0, 0],
            #     #     'title': '无瑕疵'
            #     # }
            #     data = {
            #         'data': {'麻点': 0, '划痕': 0, '崩边': 0},
            #         'title': '无瑕疵'
            #     }
            #     plotFig(self.ui.frame_113, data, self.figBoxXXP)

            # self.debug_ui.g.GCommand(f'pPOSX={ self.debug_ui.xy_pos[button_num][0]}')
            # self.debug_ui.g.GCommand('XQ  # MOVEX,1')
            # self.debug_ui.g.GCommand(f'pPOSY={ self.debug_ui.xy_pos[button_num][1]}')
            # self.debug_ui.g.GCommand('XQ  # MOVEY,2')

        # if button:
        #     buttonName = button.objectName()
        #     print(f'{buttonName} was clicked')
        #     button_num = buttonName.split('_')[1]
        #     if buttonName.split('_')[0] == 'detect':
        #         Tray_id = self.Tray_id
        #     else:
        #         Tray_id = int(self.ui.label_26.text().split('：')[1])
        #     time_info = self.myDatabase.getTrayDetectTime(Tray_id)
        #
        #     self.ui.label_28.setText('样品位置编号:' + button_num)
        #
        #     self.ui.label_27.setText(f'盘编号：{Tray_id}')
        #     self.ui.label_30.setText(f'时间：{time_info}')
        #     count_splash = 0
        #     count_scratch = 0
        #     count_chipping = 0
        #     def_info = self.myDatabase.getDefectionByPos(Tray_id, int(button_num))
        #     if def_info:
        #         for defection in def_info:
        #             if defection['defection_type'] == 'splash':
        #                 count_splash += 1
        #             elif defection['defection_type'] == 'scratch':
        #                 count_scratch += 1
        #             else:
        #                 count_chipping += 1
        #
        #         # data = {
        #         #     'x': ['麻点', '划痕', '崩边'],
        #         #     'y': [count_splash, count_scratch, count_chipping],
        #         #     'title': '单片样品瑕疵数量统计图'
        #         # }
        #         # data = {'麻点': count_splash, '划痕': count_scratch, '崩边': count_chipping}
        #         data = {
        #             'data': {'麻点': count_splash, '划痕': count_scratch, '崩边': count_chipping},
        #             'title': '单片样品瑕疵数量统计图'
        #         }
        #         plotFig(self.ui.frame_113, data, self.figBoxXXP)
        #         # plotFig(data, self.ui, self.ui.frame_113)
        #     else:
        #         # data = {
        #         #     'x': ['麻点', '划痕', '崩边'],
        #         #     'y': [0, 0, 0],
        #         #     'title': '无瑕疵'
        #         # }
        #         data = {
        #             'data': {'麻点': 0, '划痕': 0, '崩边': 0},
        #             'title': '无瑕疵'
        #         }
        #         plotFig(self.ui.frame_113, data, self.figBoxXXP)
        #         # y_ticks = self.figBoxXXP._dynamic_ax.get_yticks()
        #         # self.figBoxXXP._dynamic_ax.set_yticks(y_ticks)

    def ShowStatistic(self):

        if self.ui.stackedWidget_2.currentIndex() == 3:
            Tray_id = int(self.ui.label_26.text().split('：')[1])
        else:
            Tray_id = self.Tray_id

        self.go_to_page(2)
        # self.switch_page(2)
        # info = self.myDatabase.getSampleBelongToTray(Tray_id)
        time_info = self.myDatabase.getTrayDetectTime(Tray_id)
        duration = self.myDatabase.getTrayDetectDuration(Tray_id)
        good_count,bad_count = self.myDatabase.countSampleOfTray(Tray_id)
        defections_count =  self.myDatabase.countDefectionOfSample(Tray_id)
        self.ui.label_43.setText(f'日期：{time_info.split(" ")[0]}')
        self.ui.label_44.setText(f'时间：{time_info.split(" ")[1]}')
        self.ui.label_45.setText(f'盘编号：{Tray_id}')
        if duration is None:
            self.ui.label_46.setText('检测总耗时：未知')
        else:
            self.ui.label_46.setText(f'检测总耗时：{float(duration):.2f}秒')

        data = {
            'data': {'合格品': good_count, '不合格品': bad_count},
            'title': '整盘样品情况统计图'
        }

        plotFig(self.ui.groupBox, data, self.figBoxTray)

        count_splash = 0
        count_scratch = 0
        count_chipping = 0
        for detection in defections_count:
            if detection['defection_type'] == 'splash':
                count_splash = detection['defect_count']
            elif detection['defection_type'] == 'scratch':
                count_scratch = detection['defect_count']
            elif detection['defection_type'] == 'chipping':
                count_chipping = detection['defect_count']
        data = {
            'data': {'麻点': count_splash, '划痕': count_scratch, '崩边': count_chipping},
            'title': '整盘瑕疵种类数量统计图'
        }
        plotFig(self.ui.groupBox_2, data, self.figBoxTrayDefection)


    # def hideSetBtnClick(self):
    #     self.isHistoryShowing = False
    #     self.myDatabase.history_begin_num = 0
    #     self.ui.move(self.l + 300, self.t)
    #     self.ui.stackedWidget_3.setVisible(False)
    #     self.ui.stackedWidget_2.setCurrentIndex(0)
    #     sheet = """
    #             #frame{
    #                     border-radius:30px;
    #                     background-color: rgb(244, 244, 244);
    #                   }
    #             """
    #     self.ui.frame.setStyleSheet(sheet)
    #     # list = self.ui.scrollAreaWidgetContents_2.findChildren(HistoryCard)
    #     # if list:
    #     #     for item in list:
    #     #         item.deleteLater()


    def runBtnClicked(self):
        """开始检测（全程异常保护，避免闪退）。"""
        import traceback
        try:
            from xxp_platform.services.sil_logger import get_logger
            log = get_logger("ui")
        except Exception:
            log = None

        def _err(msg):
            print(msg)
            if log:
                log.error(msg)
            try:
                notification_manager.show_notification(str(msg)[:180])
            except Exception:
                pass
            try:
                self.ui.runBtn.setEnabled(True)
                self.ui.ConfigBtn.setEnabled(True)
            except Exception:
                pass

        try:
            print('检测开始')
            if log:
                log.info(
                    "runBtnClicked tray=%s model=%s data=%s",
                    self.offline_image_root,
                    self.model_path,
                    self.offline_image_root,
                )
            self.stopFlag = False
            try:
                if hasattr(self.ui, "panel") and not self.ui.panel.isHidden():
                    self.ui.panel.hide_animation(self.ui.geometry())
            except Exception as e:
                if log:
                    log.warning("panel hide_animation: %s", e)
            try:
                self.detect_button.changeAllButtonType(['pending'] * 144)
            except Exception as e:
                if log:
                    log.warning("changeAllButtonType: %s", e)

            self.samples_result = {}
            # 注意：必须是 self.ui.stackedWidget_2（此前写成 self.stackedWidget_2 会直接异常退出）
            self.previous_index = self.ui.stackedWidget_2.currentIndex()
            self.ui.stackedWidget_2.setCurrentIndex(0)
            try:
                from .ui_polish import update_kpi_strip
                import os as _os_b
                _batch = (_os_b.environ.get("XXP_SIL_BATCH")
                          or _os_b.environ.get("XXP_DEMO_BATCH")
                          or "9.29")
                update_kpi_strip(
                    self.ui, ok=0, ng=0, done=0,
                    total=self._expected_scan_total(), batch=str(_batch),
                )
            except Exception:
                pass
            notification_manager.show_notification(f"检测中...(0/{self._expected_scan_total()})")
            self.ui.runBtn.setEnabled(False)
            self.ui.ConfigBtn.setEnabled(False)

            try:
                self.Tray_id = self.myDatabase.getLastTrayId()
            except Exception as e:
                _err(f"数据库读取盘号失败（将使用临时盘号）: {e}")
                self.Tray_id = int(time.time()) % 100000
            try:
                self.ui.plateNum.setText(f'盘编号：{self.Tray_id}')
                self.ui.label.show()
            except Exception:
                pass

            use_offline = True
            if use_offline and not self.offline_image_root:
                # 引导到参数配置页，而不是盲目弹窗
                notification_manager.show_notification('请先在「参数配置」中选择数据盘')
                if hasattr(self, "_sil_settings_idx"):
                    self.go_to_page(self._sil_settings_idx)
                self.ui.runBtn.setEnabled(True)
                return
            from pathlib import Path as _P
            if use_offline and not _P(self.offline_image_root).exists():
                _err(f"数据盘不存在: {self.offline_image_root}")
                return

            if self.model_path:
                conf = 0.25
                try:
                    conf = float(__import__("os").environ.get("XXP_MODEL_CONF", "0.25"))
                except Exception:
                    pass
                self.ui_image_queue.put(
                    {"type": "reload_model", "model_path": self.model_path, "conf": conf}
                )

            msg = {
                "type": "Control",
                "func": "OfflineScan" if use_offline else "Scan",
            }
            if use_offline:
                msg["image_root"] = self.offline_image_root
            self.ui_debug_queue.put(msg)

            self.ui_image_queue.put(
                {"type": "info", "data": {"tray_id": self.Tray_id}}
            )

            try:
                self.myDatabase.addNewTrayToDB()
            except Exception as e:
                # 不因写库失败中断检测
                if log:
                    log.warning("addNewTrayToDB failed: %s", e)
        except Exception as e:
            _err(f"开始检测失败: {e}\n{traceback.format_exc()}")
            return

        # 以下为历史注释代码占位，保持原文件结构
        if False:
            self.myDatabase.addNewTrayToDB()
        # self.detect_button.changeButtonType(0, 'fail')
        # self.detect_button.changeButtonType(1, 'fail')
        # self.detect_button.changeButtonType(2, 'fail')
        # self.detect_button.changeButtonType(2, 'fail')
        # self.debug_ui.scan_xy()
        # self.debug_ui.timestatus = False
        # self.debug_ui.takePhoto()
        # self.debug_ui.autofocus()
        # self.tcp_client.send_message(msg)
        # self..send_message(msg)
        # self.myDatabase.addNewTrayToDB()

    def stop(self):

        msg = {
            'type': 'Control',
            'func': 'Stop'
        }
        self.ui_debug_queue.put(msg)
        # self.debug_ui.stop_flag = True
        self.ui.runBtn.setEnabled(True)


        # sendDataToZYC('func:stop')
        # self.__init__(self.mode)
        # self.stopFlag = True

    def AdminLogin(self):
        print('AdminLogin')

        admin = self.ui.lineEdit_5.text()
        password = self.ui.lineEdit_6.text()
        from .login import admin_password,admin_user_name
        if admin == admin_user_name and password == admin_password:
            self.ui.setBtn.setVisible(True)
            self.ui.label_10.setVisible(True)
            try:
                self.ui.setBtn_4.setVisible(True)
                self.ui.label_11.setVisible(True)
            except Exception:
                pass
            self.polishSilAdminSidebar()
            self.ui.info.setText('管理员登录成功！')
            try:
                from collections import deque
                self.page_history = deque([0])
            except Exception:
                pass
            self.ui.stackedWidget_2.setCurrentIndex(0)
            self.ui.stackedWidget_4.setCurrentIndex(0)
        else:
            self.ui.label_29.show()
            thread = threading.Thread(target=lambda: {time.sleep(1), self.ui.label_29.hide()})
            thread.start()
        self.ui.lineEdit_6.setText('')

    def AdminUnlogin(self):
        self.ui.info.setText('管理员退出登录！')
        try:
            from collections import deque
            self.page_history = deque([0])
        except Exception:
            pass
        self.ui.stackedWidget_2.setCurrentIndex(0)
        self.ui.stackedWidget_4.setCurrentIndex(1)
        self.ui.setBtn.setVisible(False)
        self.ui.label_10.setVisible(False)
        try:
            self.ui.setBtn_4.setVisible(False)
            self.ui.label_11.setVisible(False)
        except Exception:
            pass
        if hasattr(self, "offlineCheckBox"):
            self.offlineCheckBox.setChecked(False)

