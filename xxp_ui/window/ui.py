# import halcon as ha
import json
import os
import queue
import threading
import time
import random
from functools import partial

import cv2
from pathlib import Path
from PyQt5 import uic
from PyQt5.QtCore import QPoint, QTimer, QRect, pyqtSlot, QThread
from PyQt5.QtGui import QMouseEvent, QIcon
from PyQt5.QtWidgets import QMainWindow, QGridLayout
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
    myDatabase = DBController()  # 数据库控制类初始化
    # tcp_client = TCPClient('localhost',port=27015)
    # g = gclib.py()
    # cam = CameraFactory()
    # Zmc = ZAUXDLL()
    # light = lightControllor()

    image_queue = queue.Queue(maxsize=144)

    samples_result = []#接收样品信息的列表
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

        self.ui_debug_queue = ui_debug_queue
        self.debug_ui_queue = debug_ui_queue
        self.ui_image_queue = ui_image_queue
        self.image_ui_queue = image_ui_queue
        self.exit_event = exit_event

        self.InitUI(mode)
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

    def closeEvent(self, event):
        """重写关闭事件，设置退出标志"""
        self.exit_event.set()
        event.accept()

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
        try:
            from .ui_polish import install_window_controls
            install_window_controls(self.ui)
        except Exception as e:
            print(f"[UI] window chrome failed: {e}")
        self.ui.show()
        self.ui.raise_()
        self.ui.activateWindow()


        # 消息通知管理器初始化label对象
        notification_manager.set_notification_label(self.ui.info)

        # 连接服务器
        # self.tcp_client = TCPClient('localhost', port=27015,func=self.receiveMessageFromZYC)

        # 定时器初始化，动态显示时间
        self.time1.timeout.connect(self.stateChanged)
        self.time1.start(500)

        # 所有楔形片按钮初始化
        self.buttonInit()

        # 槽函数连接及个别按钮失效初始化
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
        self.self_check_result = None      # 开盘前自检：None 未做 / 'running' / 自检报告 dict
        self.align_running = False
        self._scan_comp_busy = False
        self.admin_console = None
        try:
            self._init_self_check_button()
            self._init_admin_button()      # 补偿 / 对中 / 全部参数等工程功能在“管理”里（仅管理员可见）
            self._init_recipe_button()     # 料号：操作员选料号即可开工
        except Exception as e:
            print(f"[UI] 自检按钮初始化失败: {e}")
        self.ui.LoginBtn.clicked.connect(self.AdminLogin)
        self.ui.label_29.hide()
        self.ui.UnloginBtn.clicked.connect(self.AdminUnlogin)
        self.ui.ConfigBtn.setEnabled(False)

        # “调试2”（孔位移动面板，config.ui）已去掉（2026-12-10）：孔号与位置表错一位、第 144 孔越界、
        # 未登录也能在扫描中移动载物台、每次管理员登录重复连接信号。
        # 这个位置改作「工具」（工具箱：OK片复核 / 标注 / 判图 / 仲裁 …，window/toolbox.py），所有人可见。
        self.toolbox = None
        self._is_admin = False
        self.ui.label_11.setText('工具')
        self.ui.setBtn_4.setToolTip('工具箱：OK片复核、标注、判图、仲裁等')
        self.ui.setBtn_4.clicked.connect(self.openToolbox)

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
            self.ui.stackedWidget_4.setCurrentIndex(1)
        else:
            self.ui.stackedWidget_4.setCurrentIndex(0)
        self._set_admin_visible(mode != 'user')
        self.ui.setBtn.clicked.connect(lambda: self.ui_debug_queue.put({
            'type': 'Info',
            'data': 'show'
        }))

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

        # 外观与自适应（矢量图标、统一字体、窗口随屏幕缩放）；XXP_UI_THEME=0 关闭，失败不影响运行
        try:
            from .main_theme import apply as _apply_main_theme
            _apply_main_theme(self)
        except Exception as e:
            print(f"[UI] 主题未应用: {e}")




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
        if getattr(self, '_config_ui_wired', False):      # 只连接一次：旧代码每打开一次多连一遍，点一下发多次移动
            self.config_ui.show()
            self.config_ui.raise_()
            return
        self._config_ui_wired = True
        for (i, item) in enumerate(buttonList):
            item.setIcon(QIcon(None))
            item.setObjectName(f'config_{i + 1}')
            item.setText(f'{i + 1}')
            # print(f'func:positioning,number:{i + 1}')
            item.clicked.connect(partial(self.configSendMsg, i + 1))
            item.setStyleSheet(sheet)
            # item.setEnabled(False)
        self.config_ui.show()

    def configSendMsg(self, num):
        msg = {
            'type' : 'Control',
            'func': 'Move',
            'button_num': num
        }
        self.ui_debug_queue.put(msg)
        # self.tcp_client.send_message(msg)
        # sendDataToZYC(f'func:positioning,number:{num}')f

    def buttonInit(self):
        self.detect_button = initButtons(self.ui,self.ui.frame_30,30,'detect')
        # detect_button.changeButtonType(30,'pass')

        self.history_button = initButtons(self.ui,self.ui.frame_38,30,'history')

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
        if not isinstance(msg, dict):
            return repr(type(msg))
        t = msg.get("type")
        if t == "Sample_detection_result":
            sd = msg.get("sample_data") or {}
            return f"{{type=Sample_detection_result pos={sd.get('pos')} quality={sd.get('quality')}}}"
        return f"{{type={t}}}"

    @pyqtSlot(dict)
    def getInfoFromImageProcessor(self,msg): # 获取从图像处理进程发来的消息
        try:
            print(self._msg_summary(msg))
        except Exception:
            pass
        if not isinstance(msg, dict):
            return
        if msg['type'] == 'Sample_detection_result':

            sample_result = msg['sample_data']

            pos = sample_result['pos']
            res = sample_result['quality']
            result_pic_path = sample_result['result_pic_path']
            result_img = sample_result['result_img']
            defections = sample_result['defections']
            defects_num = len(defections)


            # print("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",pos,res,self.Tray_id,result_pic_path)
            data = {'Tray_id': self.Tray_id, 'quality': res, 'pic_path': result_pic_path['surface_1']+'*'+result_pic_path['surface_2'], 'pos': pos, 'defection_num': defects_num}
            # print("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",data)
            self.myDatabase.addNewSampleToDB(data)
            sample_id = self.myDatabase.getLastSampleId() - 1
            thread = threading.Thread(target=self.saveDefectionsToDB,args=(sample_id,defections,))
            thread.start()

            sample={
                'res':res,
                'result_pic_path':result_pic_path,
                'result_img':result_img
            }

            self.samples_result.append(sample)

            if res:
                self.detect_button.changeButtonType(pos, 'pass')
            else:
                self.detect_button.changeButtonType(pos, 'fail')
            notification_manager.show_notification(f'检测中...({pos}/144)')
        if msg.get('type') == 'camera_quality':
            # 相机质量预警 / 整盘汇总（image_processor_updown._camera_qc_*）
            try:
                notification_manager.set_sticky(str(msg.get('data', '')))
            except Exception as e:
                print(f"[UI] camera_quality: {e}")
        if msg['type']=='info':
            if msg['data']=='finish':
                end_time = time.time()
                duration = end_time - (self.scan_start_time or end_time)
                try:
                    if self.Tray_id is not None:
                        self.myDatabase.updateTrayDetectDuration(self.Tray_id, duration)
                except Exception as e:
                    print(f"[UI] updateTrayDetectDuration: {e}")
                notification_manager.show_notification(f'检测完成，检测用时：{duration:.2f}秒')
                self.ui.ConfigBtn.setEnabled(True)
                self.ui.runBtn.setEnabled(True)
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
        #                 notification_manager.show_notification(f'检测中...({pos}/144)')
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
                # 必须是合法 JSON：工厂表里 defection_pos 是 json 列，str((x, y)) 得到 "(x, y)" 会被 MySQL 拒绝（3140）
                'defection_pos': json.dumps([float(v) for v in defection['defection_pos']]),
                'defection_size': defection["defection_size"]}
            self.myDatabase.addNewDefectionToDB(data)

    @pyqtSlot(dict)
    def getInfoFromDebug(self,msg): # 获取从debug发来的消息
        if not isinstance(msg, dict):
            return
        data = msg.get('data')
        mtype = msg.get('type')
        if mtype == 'info' and isinstance(data, dict) and 'start_time' in data:
            self.scan_start_time = data['start_time']
        if mtype == 'hardware_info':
            notification_manager.show_notification('设备初始化完成！')
        if mtype in ('self_check_progress', 'self_check', 'scan_comp', 'align') and self.admin_console is not None:
            try:
                self.admin_console.on_debug_msg(mtype, data)
            except Exception as e:
                print(f"[UI] 管理员工具更新失败: {e}")
        if mtype == 'self_check_progress':
            notification_manager.show_notification(str(data))
        if mtype == 'self_check' and isinstance(data, dict):
            self._on_self_check_result(data)
        if mtype == 'scan_comp' and isinstance(data, dict):
            self._on_scan_comp_result(data)
        if mtype == 'align' and isinstance(data, dict):
            self._on_align(data)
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
        if index != self.page_history[-1]:
            self.page_history.append(index)
        self.ui.stackedWidget_2.setCurrentIndex(index)

    def go_back(self):
        if len(self.page_history) > 1:
            # 移除当前页面索引
            self.page_history.pop()
            # 设置前一个页面为当前页面
            previous_index = self.page_history[-1]
            self.ui.stackedWidget_2.setCurrentIndex(previous_index)
            if previous_index == 0:  # 若回退页为首页，关闭历史记录栏
                if not self.ui.panel.isHidden():
                    self.toggle_side_panel()

    def XXPResShowBtnClick(self):#数字按钮
        self.go_to_page(1)
        button = self.ui.sender()

        if button:
            buttonName = button.objectName()
            button_num = buttonName.split('_')[1]
            print(button_num)
            button_num=int(button_num)-1

            # msg = {
            #     'type':'Control',
            #     'func':'Move',
            #     'button_num':button_num-1
            # }
            # self.ui_debug_queue.put(msg)
            print(f"[UI] show hole {button_num} n={len(self.samples_result)}")
            # result_pic_path =
            self.viewer.display_image(self.samples_result[button_num]['result_img'][0]) #界面展示图像
            self.viewer1.display_image(self.samples_result[button_num]['result_img'][1])  # 界面展示图像
            # cv2.imshow(f'{button_num}',result_pic_path)
            # cv2.waitKey(0)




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
        blocked = self._self_check_blocks_start()
        if blocked:
            notification_manager.show_notification(blocked)
            print('[自检] 不允许开始检测：', blocked)
            return
        print('检测开始')
        try:
            self.stopFlag = False
            self.samples_result=[]
            self.samples_res = []
            if hasattr(self.ui, "panel") and not self.ui.panel.isHidden():
                self.ui.panel.hide_animation(self.ui.geometry())
            self.detect_button.changeAllButtonType(['pending']*144)
            self.previous_index = self.ui.stackedWidget_2.currentIndex()
            self.ui.stackedWidget_2.setCurrentIndex(0)
            notification_manager.show_notification('检测中...(0/144)')
            self.ui.runBtn.setEnabled(False)
            self.ui.ConfigBtn.setEnabled(False)

            self.Tray_id = self.myDatabase.getLastTrayId()
            self.ui.plateNum.setText(f'盘编号：{self.Tray_id}')
            self.ui.label.show()
            msg = {
                'type':'Control',
                'func':'Scan'
            }
            self.ui_debug_queue.put(msg)

            msg = {
                'type':'info',
                'data':{
                    'tray_id':self.Tray_id
                }
            }
            self.ui_image_queue.put(msg)

            self.myDatabase.addNewTrayToDB()
        except Exception as e:
            import traceback
            print(f"[UI] 开始检测失败: {e}\n{traceback.format_exc()}")
            try:
                notification_manager.show_notification(f"开始检测失败: {e}")
                self.ui.runBtn.setEnabled(True)
                self.ui.ConfigBtn.setEnabled(True)
            except Exception:
                pass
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

    # ------------------------------------------------------------------ 开盘前一键自检
    def _add_toolbar_button(self, after_frame, key, text, tooltip, draw):
        """在工具栏 after_frame 后面加一个按钮，样式照抄“停止”（图标 60×60 + 下方 16pt 文字）。draw(painter, w) 画图标。"""
        from PyQt5.QtWidgets import QFrame, QPushButton, QLabel
        from PyQt5.QtGui import QPixmap, QPainter, QPen, QColor
        from PyQt5.QtCore import Qt, QSize
        ref_btn, ref_lab = self.ui.allStopBtn, self.ui.label_8
        ref_frame = ref_btn.parentWidget()
        bar = ref_frame.parentWidget().layout()
        frame = QFrame(ref_frame.parentWidget())
        frame.setObjectName('frame_' + key)
        frame.setSizePolicy(ref_frame.sizePolicy())
        frame.setFrameShape(ref_frame.frameShape())
        frame.setFrameShadow(ref_frame.frameShadow())
        grid = QGridLayout(frame)
        ref_grid = ref_frame.layout()
        grid.setContentsMargins(ref_grid.contentsMargins())
        grid.setSpacing(ref_grid.spacing())
        btn = QPushButton(frame)
        btn.setObjectName(key + 'Btn')
        btn.setSizePolicy(ref_btn.sizePolicy())
        btn.setStyleSheet(ref_btn.styleSheet())
        btn.setToolTip(tooltip)
        size = ref_btn.iconSize() if ref_btn.iconSize().width() > 0 else QSize(60, 60)
        pm = QPixmap(size.width() * 2, size.height() * 2)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        w = pm.width()
        pen = QPen(QColor(18, 150, 219), w * 0.07)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        draw(p, w)
        p.end()
        btn.setIcon(QIcon(pm))
        btn.setIconSize(size)
        lab = QLabel(text, frame)
        lab.setObjectName('label_' + key)
        lab.setSizePolicy(ref_lab.sizePolicy())
        lab.setStyleSheet(ref_lab.styleSheet())
        grid.addWidget(btn, 0, 0, Qt.AlignHCenter | Qt.AlignVCenter)
        grid.addWidget(lab, 1, 0, Qt.AlignHCenter | Qt.AlignBottom)
        idx = bar.indexOf(after_frame)
        bar.insertWidget(idx + 1, frame, bar.stretch(idx))
        return frame, btn, lab

    # ------------------------------------------------------------------ 管理员工具
    def _init_admin_button(self):
        """“自检”后面加“管理”按钮（仅管理员可见）：打开管理员工具（window/admin_console.py）。"""
        from PyQt5.QtCore import QPointF
        import math

        def draw(p, w):                       # 齿轮
            c = w / 2
            p.drawEllipse(QPointF(c, c), w * 0.14, w * 0.14)
            p.drawEllipse(QPointF(c, c), w * 0.28, w * 0.28)
            for k in range(8):
                a = k * math.pi / 4
                p.drawLine(QPointF(c + w * 0.28 * math.cos(a), c + w * 0.28 * math.sin(a)),
                           QPointF(c + w * 0.41 * math.cos(a), c + w * 0.41 * math.sin(a)))

        frame, btn, lab = self._add_toolbar_button(
            self.ui.selfCheckBtn.parentWidget(), 'admin', '管理',
            '管理员工具：三相机对中、拍摄位置补偿、全部参数、离线工具、系统信息', draw)
        btn.clicked.connect(self.openAdminConsole)
        self.ui.adminBtn = btn
        self.ui.label_admin = lab
        self.ui.frame_admin = frame

    def _init_recipe_button(self):
        """“停止”后面加“料号”按钮（所有人可见）：显示当前料号，点开选料号 → 重启后按该料号的配方开工。"""
        from PyQt5.QtCore import QRectF

        def draw(p, w):                       # 标签（吊牌）
            p.drawRoundedRect(QRectF(w * 0.18, w * 0.30, w * 0.64, w * 0.52), w * 0.06, w * 0.06)
            p.drawLine(int(w * 0.30), int(w * 0.48), int(w * 0.70), int(w * 0.48))
            p.drawLine(int(w * 0.30), int(w * 0.64), int(w * 0.58), int(w * 0.64))
            p.drawLine(int(w * 0.50), int(w * 0.30), int(w * 0.50), int(w * 0.16))
            p.drawEllipse(QRectF(w * 0.44, w * 0.08, w * 0.12, w * 0.12))

        frame, btn, lab = self._add_toolbar_button(
            self.ui.allStopBtn.parentWidget(), 'recipe', '料号',
            '选择料号：每个料号有自己的检测模型、判定规则、曝光、扫描起点、对焦范围（管理员在“管理 → 配方”里维护）', draw)
        btn.clicked.connect(self.recipeClicked)
        self.ui.recipeBtn = btn
        self.ui.label_recipe = lab
        self.ui.frame_recipe = frame
        self._refresh_recipe_label()

    def _refresh_recipe_label(self):
        from xxp_platform import recipes as R
        running = R.running_part_no()
        try:
            chosen = R.selected_part_no()
        except Exception:
            chosen = running
        lab = getattr(self.ui, 'label_recipe', None)
        if lab is not None:
            text = running or '料号'
            lab.setText(text if len(text) <= 10 else text[:9] + '…')
            if not hasattr(self, '_recipe_lab_style'):
                self._recipe_lab_style = lab.styleSheet()
            # 料号比“运行 / 停止”长：用小一号的字，免得被按钮列宽截断
            lab.setStyleSheet(self._recipe_lab_style + ('; font: 10pt "Microsoft YaHei"' if running else ''))
            lab.ensurePolished()
            lab.setMinimumWidth(lab.fontMetrics().horizontalAdvance(lab.text()) + 6)
            name = os.environ.get('XXP_RECIPE_NAME', '')
            tip = f'当前料号：{running}　{name}' if running else '未选料号（产品参数按本机参数文件）'
            if chosen != running:
                tip += f'\n已选 {chosen or "（不用配方）"}，重启后生效'
            lab.setToolTip(tip)
            self.ui.recipeBtn.setToolTip(tip)
        try:
            title = self.ui.windowTitle().split('　料号：')[0]
            self.ui.setWindowTitle(title + (f'　料号：{running}' if running else ''))
        except Exception:
            pass
        return running

    def recipeClicked(self, picker=None):
        """选料号。picker 供测试注入（返回料号或 None）。"""
        from PyQt5.QtWidgets import QMessageBox
        from xxp_platform import recipes as R
        busy = self.is_busy()
        if busy:
            notification_manager.show_notification(f'{busy}，不能切换料号')
            return False
        running, chosen = R.running_part_no(), R.selected_part_no()
        if picker is None:
            from .recipe_ui import RecipePicker
            dlg = RecipePicker(self.ui, current=chosen, running=running)
            part = dlg.part_no if dlg.exec_() == dlg.Accepted else None
        else:
            part = picker()
        if not part or part == running:
            if part and chosen != running:          # 选回正在用的：撤销待重启的选择
                R.select(part)
                self._refresh_recipe_label()
            return False
        r = R.load(part)
        name = r.name if r else ''
        if picker is None and QMessageBox.question(
                self.ui, '切换料号', f'切换到料号 {part}　{name}？\n\n软件将重启（约 20 秒），重启后按该料号的参数检测。'
        ) != QMessageBox.Yes:
            return False
        R.select(part)
        notification_manager.show_notification(f'已切换到料号 {part}，正在重启…')
        self._refresh_recipe_label()
        return self.request_restart()

    def openToolbox(self):
        try:
            from .toolbox import ToolboxDialog
            if self.toolbox is None or self.toolbox.is_admin != self._is_admin:
                if self.toolbox is not None:
                    self.toolbox.close()
                self.toolbox = ToolboxDialog(is_admin=self._is_admin, parent=self.ui, host=self)
                self.toolbox.setWindowFlags(self.toolbox.windowFlags() | QtCore.Qt.Window)
            self.toolbox.show()
            self.toolbox.raise_()
            self.toolbox.activateWindow()
        except Exception as e:
            print(f'[工具箱] 打开失败: {e}')
        return self.toolbox

    def _set_admin_visible(self, on):
        self._is_admin = bool(on)
        f = getattr(self.ui, 'frame_admin', None)
        if f is not None:
            f.setVisible(bool(on))
        if not on and self.admin_console is not None:
            self.admin_console.hide()

    def openAdminConsole(self):
        if self.admin_console is None:
            from .admin_console import AdminConsole
            self.admin_console = AdminConsole(self)
        self.admin_console.show()
        self.admin_console.raise_()
        self.admin_console.activateWindow()
        return self.admin_console

    def is_busy(self):
        """管理员工具发命令前问一下：检测 / 自检进行中返回原因，空闲返回空串。"""
        if self.self_check_result == 'running':
            return '自检进行中，请稍后'
        if not self.ui.runBtn.isEnabled() and not self.align_running:
            return '检测进行中，请先停止'
        if self._scan_comp_busy:
            return '正在生成补偿，请稍后'
        return ''

    def openDebugWindow(self):
        self.ui_debug_queue.put({'type': 'Info', 'data': 'show'})

    def request_restart(self):
        """管理员工具“保存并重启”：写重启标记后退出；main.py 等子进程退出后重新启动。"""
        if not self.ui.runBtn.isEnabled() and not self.align_running:
            notification_manager.show_notification('检测进行中，不能重启。请先停止')
            return False
        flag = Path(__file__).resolve().parents[1] / 'configs' / '.restart_requested'
        try:
            flag.write_text(time.strftime('%Y-%m-%d %H:%M:%S'), encoding='utf-8')
        except OSError as e:
            notification_manager.show_notification(f'重启失败：{e}')
            return False
        self.ui.close()
        return True

    def alignClicked(self):
        if not self.align_running and not self.ui.runBtn.isEnabled():
            notification_manager.show_notification('检测或自检进行中，不能做对中检查')
            return
        self.ui_debug_queue.put({'type': 'Control', 'func': 'AlignLive'})
        if not self.align_running:
            notification_manager.show_notification('对中检查启动中…')

    def openAlignTool(self):
        """三相机对中助手（window/align_tool.py）：靶盘 + 大字偏差 + 方向提示，数据来自 Debug 进程实时对中。"""
        try:
            from .align_tool import AlignTool
            if getattr(self, 'align_tool', None) is None:
                self.align_tool = AlignTool(host=self, parent=self.ui)
                self.align_tool.setWindowFlags(self.align_tool.windowFlags() | QtCore.Qt.Window)
            self.align_tool.show()
            self.align_tool.raise_()
            self.align_tool.activateWindow()
        except Exception as e:
            print(f'[对中助手] 打开失败: {e}')
        return getattr(self, 'align_tool', None)

    def _on_align(self, d):
        try:
            if getattr(self, 'align_tool', None) is not None:
                self.align_tool.on_align_msg(d)
        except Exception as e:
            print(f'[对中助手] {e}')
        running = bool(d.get('running'))
        if running != getattr(self, 'align_running', False):
            self.align_running = running
            try:
                self.ui.runBtn.setEnabled(not running)
                self.ui.selfCheckBtn.setEnabled(not running)
            except Exception:
                pass
            if running:
                self.self_check_result = None      # 要调相机了：之前的自检结论作废
        notification_manager.show_notification(str(d.get('text', '')))

    def scanCompClicked(self):
        if not self.ui.runBtn.isEnabled():
            notification_manager.show_notification('检测或自检进行中，不能生成补偿')
            return
        if self._scan_comp_busy:
            return
        self._scan_comp_busy = True
        notification_manager.show_notification('正在生成拍摄位置补偿…')
        self.ui_debug_queue.put({'type': 'Control', 'func': 'ScanComp'})

    def scanCompUndoClicked(self):
        self.ui_debug_queue.put({'type': 'Control', 'func': 'ScanCompUndo'})

    def _on_scan_comp_result(self, rep):
        self._scan_comp_busy = False
        text = str(rep.get('text', ''))
        notification_manager.show_notification(text)
        if rep.get('ok') and not rep.get('undo'):
            self.self_check_result = None        # 拍摄位置变了，之前的自检结论不再代表现状

    def _init_self_check_button(self):
        """在工具栏“停止”后面加“自检”按钮。"""
        from PyQt5.QtCore import QPointF

        def draw(p, w):
            p.drawEllipse(QPointF(w / 2, w / 2), w * 0.40, w * 0.40)
            p.drawPolyline(QPointF(w * 0.30, w * 0.52), QPointF(w * 0.45, w * 0.66), QPointF(w * 0.71, w * 0.37))

        frame, btn, lab = self._add_toolbar_button(
            self.ui.allStopBtn.parentWidget(), 'selfCheck', '自检',
            '开盘前自检：拍四角和中心 5 个孔，检查相机出图、亮度、切边、托盘位置、曝光', draw)
        btn.clicked.connect(self.selfCheckClicked)
        self.ui.selfCheckBtn = btn
        self.ui.label_selfCheck = lab

    def selfCheckClicked(self):
        if not self.ui.runBtn.isEnabled() and self.self_check_result != 'running':
            notification_manager.show_notification('检测进行中，不能自检')
            return
        if self.self_check_result == 'running':
            notification_manager.show_notification('自检进行中…')
            return
        self._self_check_prev = self.self_check_result
        self.self_check_result = 'running'
        self.ui.selfCheckBtn.setEnabled(False)
        self.ui.runBtn.setEnabled(False)
        notification_manager.show_notification('自检中：移动到第 1/5 个孔')
        self.ui_debug_queue.put({'type': 'Control', 'func': 'SelfCheck'})

    def _on_self_check_result(self, rep):
        if rep.get('busy') or rep.get('aborted'):     # 正忙 / 人为停止：保留上一次结果
            self.self_check_result = getattr(self, '_self_check_prev', None)
        else:
            self.self_check_result = rep
        try:
            self.ui.selfCheckBtn.setEnabled(True)
            self.ui.runBtn.setEnabled(True)
        except Exception:
            pass
        text = str(rep.get('text', ''))
        level = rep.get('level')
        if not (rep.get('busy') or rep.get('aborted')):
            notification_manager.set_sticky('' if level == '通过' else text)
        notification_manager.show_notification(text)
        if rep.get('report_dir'):
            print(f"[自检] 报告：{rep['report_dir']}")
        from PyQt5.QtGui import QGuiApplication
        headless = QGuiApplication.platformName() == 'offscreen'     # offscreen 插件里 QMessageBox.show 会崩（Qt 自身问题）
        if level == '不通过' and not rep.get('busy') and not headless and os.environ.get('XXP_SELF_CHECK_DIALOG', '1') == '1':
            try:
                from PyQt5.QtWidgets import QMessageBox
                lines = [f"{it['name']}：{it['detail']}" for it in rep.get('items', []) if it.get('level') != '通过']
                box = QMessageBox(QMessageBox.Warning, '自检不通过', text.split('：')[0],
                                  QMessageBox.Ok, self)
                box.setInformativeText('\n'.join(lines[:8]) + (f"\n\n报告：{rep['report_dir']}" if rep.get('report_dir') else ''))
                box.setModal(False)
                box.show()
                self._self_check_box = box
            except Exception as e:
                print(f"[UI] 自检结果弹窗失败: {e}")

    def _self_check_blocks_start(self):
        """返回不允许开始检测的原因；允许时返回 ''。
        自检不通过 → 不允许，直到重新自检通过或预警；自检进行中 → 不允许；
        没做过自检 → 默认允许（XXP_SELF_CHECK_REQUIRED=1 时要求先自检）。"""
        r = getattr(self, 'self_check_result', None)
        if r == 'running':
            return '自检进行中，结束后再开始检测'
        if isinstance(r, dict) and not r.get('ok', True):
            return '上次自检不通过，请处理后重新自检：' + str(r.get('text', '')).split('：', 1)[-1]
        if r is None and os.environ.get('XXP_SELF_CHECK_REQUIRED', '0') == '1':
            return '请先点“自检”，自检通过或预警后才能开始检测'
        return ''

    def stop(self):

        msg = {
            'type': 'Control',
            'func': 'Stop'
        }
        self.ui_debug_queue.put(msg)   # Debug 进程收到后置 stop_flag，扫描线程在下一个孔前停下
        # 原来这里还有 self.debug_ui.stop_flag = True：Debug_UI 在另一个进程，MyWindow 没有 debug_ui 属性，
        # 抛 AttributeError 导致主界面闪退（0xC0000409）。已删除。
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
            self._set_admin_visible(True)
            self.ui.info.setText('管理员登录成功！')
            self.ui.stackedWidget_2.setCurrentIndex(0)
            self.ui.stackedWidget_4.setCurrentIndex(0)
        else:
            self.ui.label_29.show()
            thread = threading.Thread(target=lambda: {time.sleep(1), self.ui.label_29.hide()})
            thread.start()
        self.ui.lineEdit_6.setText('')

    def AdminUnlogin(self):
        self.ui.info.setText('管理员退出登录！')
        self.ui.stackedWidget_2.setCurrentIndex(0)
        self.ui.stackedWidget_4.setCurrentIndex(1)
        self.ui.setBtn.setVisible(False)
        self.ui.label_10.setVisible(False)
        self._set_admin_visible(False)

