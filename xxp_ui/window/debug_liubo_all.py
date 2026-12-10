import ctypes
import shutil
import threading
import time
import pandas as pd
from ctypes import memset, cast, c_ubyte
import os
from datetime import datetime
from pathlib import Path
from time import sleep
import queue
import cv2
import numpy as np
import torch
from PIL import Image
from PyQt5 import QtWidgets, uic
import sys
import gclib
from PyQt5.QtCore import QTimer, QDateTime, QEvent, pyqtSlot
from PyQt5.QtGui import QImage, QPixmap, QTransform
from PyQt5.QtWidgets import QFileDialog, QMessageBox
from _ctypes import byref, sizeof, POINTER
from sympy import false

from window.swin_t_single import SwinFusion_single

try:
    from window.autofocus_dp.auto_dp import SwinFusionContrastive3, predict
except ImportError:
    from .autofocus_dp.auto_dp import SwinFusionContrastive3, predict

from window.utils import GetInfo
from haizong3 import tenengrad
from window.control.MvImport.CameraParams_header import MV_FRAME_OUT_INFO_EX, MV_SAVE_IMAGE_TO_FILE_PARAM_EX, \
    MV_Image_Bmp
from window.control.camera import CameraFactory
# from zmcdll.tset3 import optimized_tenengrad, fast_circle_crop, detect_circle_and_extract_inside
# from zmcdll.tset3 import detect_circle_and_extract_inside, optimized_tenengrad, fast_circle_crop
from zmcdll.zauxdllPython import ZAUXDLL
from window.control.light import lightControllor
from window.control.getposxy import getposxy
#相机全局变量
CAM_BACK = "DA3827093"  # 焦后
CAM_FRONT = "DA3562117" # 焦前
CAM_FOCU = "DA3562103"  # 焦面

# —— 路径：工厂默认值不变；换机器（实验室 / 工厂孪生 SIL）时用环境变量重定向 ——
_FACTORY_PROJECT = r'D:\zycgit\ZDevelop_Confocal\xxp_ui'
_THIS_PROJECT = str(Path(__file__).resolve().parents[1])
FTKPIC_ROOT = os.environ.get('XXP_FTKPIC_ROOT', 'E:/ftkpic')
FOCUS_TABLE_CSV = os.environ.get('XXP_FOCUS_TABLE', r"C:\Users\Administrator\Desktop\工装盘焦面2.csv")


def _env_float(name, default):
    try:
        return float(os.environ.get(name, '') or default)
    except ValueError:
        return float(default)


def _project_path(p):
    """工厂工程目录（_FACTORY_PROJECT）下的路径；本机没有该目录时换成本工程目录。"""
    if os.path.isdir(_FACTORY_PROJECT) or not p.startswith(_FACTORY_PROJECT):
        return p
    return _THIS_PROJECT + p[len(_FACTORY_PROJECT):]

def find_first_local_max_index_numpy(lst):
    """
    在列表中找到第一个极大值（局部最大值）的索引。

    参数:
    lst (list): 输入的数值列表

    返回:
    int: 第一个极大值的索引，如果没有找到极大值则返回 -1
    """
    if len(lst) < 3:
        raise ValueError("列表长度必须至少为3以进行极大值判断")

    for i in range(1, len(lst) - 1):
        if lst[i] > lst[i - 1] and lst[i] > lst[i + 1]:
            return i

    # 检查列表的第一个和最后一个元素
    if lst[0] > lst[1]:
        return 0
    if lst[-1] > lst[-2]:
        return len(lst) - 1

    return -1  # 如果没有找到极大值
#
def find_first_local_min_index_numpy(lst):
    """
    在列表中找到第一个极小值（局部最小值）的索引。

    参数:
    lst (list): 输入的数值列表

    返回:
    int: 第一个极小值的索引，如果没有找到极小值则返回 -1
    """
    if len(lst) < 3:
        raise ValueError("列表长度必须至少为3以进行极小值判断")

    for i in range(1, len(lst) - 1):
        # 判断是否为局部最小值
        if lst[i] < lst[i - 1] and lst[i] < lst[i + 1]:
            return i

    # 检查列表的第一个和最后一个元素
    if lst[0] < lst[1]:
        return 0
    if lst[-1] < lst[-2]:
        return len(lst) - 1

    return -1  # 如果没有找到极小值

class Debug_UI(QtWidgets.QMainWindow):

    timer = QTimer()
    condition = threading.Condition()
    _preview_div = 5          # 预览图缩小倍数（新界面改成 2）
    def __init__(self,debug_ui_queue=None,ui_debug_queue=None,debug_image_queue=None,image_debug_queue=None,image_queue = None,mode='mainUICall'):
        super(Debug_UI, self).__init__()
        self.img_get_finished = False
        self.img_flag = None
        self.thread_xy_scan1 = None
        self.auto_focus_sample = None
        self.auto_frame_dict = {}
        self.photo_number = 0
        self.is_showing = False
        self.flag_z_is_bottom = False
        self.thread_run_status = ''
        self.test_mode = 0
        self.pos_z = None
        self.dp_focus_flag = False
        self.debug_image_queue = debug_image_queue
        self.list_pic=[]
        self.image_debug_queue = image_debug_queue
        self.debug_ui_queue = debug_ui_queue
        self.ui_debug_queue = ui_debug_queue
        self.index_auto_focus_sample = 0
        self.autofocus_queue = queue.Queue()
        self.autofocus_flag = False
        self.stop_flag = False
        self.image_queue = image_queue
        self.image_data = {}
        self.pos_y = None
        self.pos_x = None
        self.full_path = None
        self.status = None
        self.pos = None
        self.surface_buffer=[]
        self.is_press_down = None
        self.is_press_up = None
        self.camera_save_index = 0
        self.photo_index=0
        self.xxp_pos=0
        self.timestatus=True
        self.indexofsurface = false
        self.xy_pos = []
        self.xy_pos = getposxy(-10.7,-27.1)
        self.botton_pos=[]
        self.get_image_flag_temp = 0
        self.auto_frame = []
        self.bottom_pos=[]
        self.is_stopping_z = 0
        self.z_pos_list = []
        self.x_pos_list=[]
        self.is_stopping_x=0
        self.is_stopping_y=0
        self.save_path_layerScan = os.path.join(FTKPIC_ROOT, 'layerscan')
        self.save_path_snakeScan = os.path.join(FTKPIC_ROOT, 'snakescan')
        self.save_path_triggerScan = os.path.join(FTKPIC_ROOT, 'trigger')

        self.layerscan_queue = queue.Queue()

        self.Init_hardware()

        self.step_z = 0
        self.camera_save = 0
        # 按钮绑定
        uic.loadUi(_project_path(r'D:\zycgit\ZDevelop_Confocal\xxp_ui\ui\debug.ui'), self)  # 加载UI文件
        # 随料号的初值（全部参数 / 配方）：扫描起点、对焦范围、曝光框（原来写死在 debug.ui 里，曝光框与实际曝光还不一致）
        self.doubleSpinBox_16.setValue(_env_float('XXP_SCAN_START_X', -12.3))
        self.doubleSpinBox_17.setValue(_env_float('XXP_SCAN_START_Y', -27.3))
        self.doubleSpinBox.setValue(_env_float('XXP_FOCUS_UPPER', 8.0))
        self.doubleSpinBox_2.setValue(_env_float('XXP_FOCUS_LOWER', 7.5))
        self.spinBox.setValue(int(_env_float('XXP_EXPOSURE_BACK', 40000)))
        self.spinBox_3.setValue(int(_env_float('XXP_EXPOSURE_FRONT', 20000)))
        self.spinBox_2.setValue(int(_env_float('XXP_EXPOSURE_FOCU', 7000)))
        if not mode == 'mainUICall':
            self.show()
        self.btn_save_105.clicked.connect(self.move_x)
        self.btn_save_106.clicked.connect(self.move_y)
        self.btn_save_61.clicked.connect(self.reset_x)
        self.btn_save_66.clicked.connect(self.reset_y)
        self.btn_save_107.clicked.connect(self.move_z)
        self.pushButton_21.clicked.connect(self.stop_z)
        self.pushButton_13.clicked.connect(self.deletepic)
        self.pushButton_2.clicked.connect(self.timestatus_mode)
        # self.pushButton_3.clicked.connect(self.stagestatus)

        # self.btn_pushButton_12.clicked.connect(self.zcan)
        self.spinBox.valueChanged.connect(self.onValueChanged_cam1)
        self.spinBox_3.valueChanged.connect(self.onValueChanged_cam2)
        self.spinBox_2.valueChanged.connect(self.onValueChanged_cam3)
        self.spinBox_4.valueChanged.connect(self.onValueChanged_cam4)
        self.spinBox_15.valueChanged.connect(self.onValueChanged_Zspeed)

        self.pushButton_24.clicked.connect(self.scan_xy)

        self.btn_save_73.pressed.connect(self.z_up_pressed)
        self.btn_save_73.released.connect(self.z_up_released)
        self.btn_save_72.pressed.connect(self.z_down_pressed)
        self.btn_save_72.released.connect(self.z_down_released)

        self.btn_save_81.pressed.connect(self.z_up_pressed)
        self.btn_save_81.released.connect(self.z_up_released)
        self.btn_save_80.pressed.connect(self.z_down_pressed)
        self.btn_save_80.released.connect(self.z_down_released)

        self.btn_save_77.clicked.connect(self.z_up_10um)
        self.btn_save_78.clicked.connect(self.z_down_10um)

        self.pushButton_26.clicked.connect(self.dp_focus)

        self.pushButton_19.clicked.connect(self.save_pic)
        self.pushButton_18.clicked.connect(self.save_pic)
        self.pushButton_20.clicked.connect(self.save_pic)


        self.pushButton_25.clicked.connect(lambda :{self.autofocus(1)})

        self.btn_save_73.installEventFilter(self)
        self.btn_save_72.installEventFilter(self)
        self.btn_save_81.installEventFilter(self)
        self.btn_save_80.installEventFilter(self)
        self.pushButton_12.clicked.connect(self.zscan)

        self.pushButton_4.clicked.connect(self.auto_focus_pic_take)
        self.pushButton_5.clicked.connect(self.botton_focus)
        self.pushButton_27.clicked.connect(self.botton_focus)



        self.pushButton.clicked.connect(
            lambda : self.light.light15control(1)
        )
        self.pushButton_16.clicked.connect(
            lambda : self.light.light15control(0)
        )
        self.pushButton_17.clicked.connect(
            lambda: self.light.light60control(1)
        )
        self.pushButton_31.clicked.connect(
            lambda: self.light.light60control(0)
        )
        # Z轴置零
        self.btn_save_76.clicked.connect(
            # lambda: self.Zmc.ZAux_Direct_SetUserVar('g_cmd', 4)
            lambda:{self.Zmc.ZAux_Direct_SetSpeed(0,1000),self.Zmc.ZAux_Direct_Single_Datum(0,3)}
        )

        self.timer.timeout.connect(self.update_status)
        self.timer.start(100)

        # 工业视觉风格的调试界面（原控件重新布局，信号不变）；XXP_DEBUG_SKIN=0 用原界面
        self._preview_div = 5
        if os.environ.get('XXP_DEBUG_SKIN', '1') != '0':
            from window.debug_skin import apply_debug_skin
            apply_debug_skin(self)

        self.getUI_thread = GetInfo(self.ui_debug_queue)
        self.getUI_thread.message_received.connect(self.getInfoFromUI)
        self.getUI_thread.start()

        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        # self.model = SwinFusionContrastive3().to(self.device)
        # self.model.load_state_dict(torch.load(r'D:\zycgit\ZDevelop_Confocal\xxp_ui\window\autofocus_dp/best_model.pth'))

        _swin_pth = _project_path(r'D:\zycgit\ZDevelop_Confocal\xxp_ui\bestxinxinxin.pth')
        if os.path.exists(_swin_pth):
            self.model = SwinFusion_single().to(self.device)
            self.model.load_state_dict(
                torch.load(_swin_pth, weights_only=False)[
                    'model_state_dict'])
        else:
            # 本机没有深度对焦模型：只影响「深度对焦」按钮（dp_focus），检测扫描不用它
            self.model = None
            print(f'未找到深度对焦模型 {_swin_pth}，深度对焦不可用')

    @pyqtSlot(dict)
    def getInfoFromUI(self,msg):
        if msg:
            print(msg)
            if msg['type'] == 'Info':
                self.is_showing = not self.is_showing
                if self.is_showing:
                    self.show()
                else:
                    self.hide()
            if msg['type'] == 'Control':
                if msg['func'] == 'Scan':
                    # self.scan_xy()
                    self.botton_focus()

                if msg['func'] == 'Stop':
                    self.stop_flag = True
                if msg['func'] == 'SelfCheck':
                    self.start_self_check()
                if msg['func'] in ('ScanComp', 'ScanCompUndo'):
                    self.start_scan_comp(undo=msg['func'] == 'ScanCompUndo')
                if msg['func'] == 'AlignLive':
                    self.toggle_align_live()
                if msg['func'] == 'Move':
                    # 孔号从 1 开始，与扫描顺序一致（第 i 个扫描位 = 第 i+1 孔）；按当前扫描起点算位置。
                    # 旧代码用 xy_pos[孔号]：错一位，第 144 孔越界。
                    idx = int(msg['button_num']) - 1
                    xy = getposxy(self.doubleSpinBox_16.value(), self.doubleSpinBox_17.value())
                    if 0 <= idx < len(xy):
                        self.g.GCommand(f'pPOSX={xy[idx][0]}')
                        self.g.GCommand('XQ  # MOVEX,1')
                        self.g.GCommand(f'pPOSY={xy[idx][1]}')
                        self.g.GCommand('XQ  # MOVEY,2')
                    else:
                        print(f'移动到孔位：孔号 {idx + 1} 超出范围 1–{len(xy)}')

    def Init_hardware(self):
        try:
            print('正在初始化硬件')
            self.g = gclib.py()
            self.cam = CameraFactory()
            self.Zmc = ZAUXDLL()
            self.light = lightControllor()

            # print('gclib version:', self.g.GVersion())
            self.g.GOpen(os.environ.get('XXP_STAGE_ADDR') or '10.0.0.100 --direct -s ALL')
            print('载物台连接成功')

            strtemp = os.environ.get('XXP_MOTION_IP') or '192.168.0.11'

            iresult = self.Zmc.ZAux_OpenEth(strtemp)
            if 0 != iresult:
                print('运动控制卡连接失败')
            else:
                print('运动控制卡连接成功')
            self.Zmc.ZAux_Direct_SetAtype(0, 1)  # 类型：方向+脉冲
            self.Zmc.ZAux_Direct_SetUnits(0, 40)  # 1units=40脉冲，1um
            # print('脉冲当量',self.Zmc.ZAux_Direct_GetUnits)
            self.Zmc.ZAux_Direct_SetSpeed(0, 1000)
            self.Zmc.ZAux_Direct_SetCreep(0, 1000)
            # time.sleep(1)
            self.Zmc.ZAux_Direct_SetDatumIn(0,0)
            #

            camList = self.cam.setFunc(self.camera_get_img)  # 得到三相机cam句柄
            custom_order = {CAM_BACK: 0, CAM_FRONT: 1, CAM_FOCU: 2}
            #custom_order = {"DA3827093": 0, "DA3562117": 1, "DA3562103": 2,"DA6630523": 3}
            # 使用 sorted 函数，并使用 lambda 表达式作为 key 参数
            self.camList = sorted(camList, key=lambda camList: custom_order[camList['number']])
            print('三相机连接成功')
            #print('四相机连接成功')
            # 曝光随料号（全部参数 / 配方里的 XXP_EXPOSURE_*）
            self.camList[0]['cam'].MV_CC_SetFloatValue("ExposureTime", _env_float('XXP_EXPOSURE_BACK', 40000))
            self.camList[1]['cam'].MV_CC_SetFloatValue("ExposureTime", _env_float('XXP_EXPOSURE_FRONT', 20000))
            self.camList[2]['cam'].MV_CC_SetFloatValue("ExposureTime", _env_float('XXP_EXPOSURE_FOCU', 7000))
            #self.camList[3]['cam'].MV_CC_SetFloatValue("ExposureTime", 1000)
            if self.debug_ui_queue:
                msg = {
                    'type':'hardware_info',
                    'data':'hardware is finished'
                }
                self.debug_ui_queue.put(msg)
        except Exception as e:
            print(f'硬件初始化出现错误：{e}')
# 蛇形扫描
    def scan_xy(self):
        delaytime=1

        self.save_path_snakeScan = FTKPIC_ROOT + '/snakescan/'+self.date_folder + '-' + self.time_folder
        os.makedirs(self.save_path_snakeScan, exist_ok=True)
        os.makedirs(self.save_path_snakeScan+'/焦前', exist_ok=True)
        os.makedirs(self.save_path_snakeScan + '/焦后', exist_ok=True)
        os.makedirs(self.save_path_snakeScan + '/焦面', exist_ok=True)
        os.makedirs(self.save_path_snakeScan + '/检测结果', exist_ok=True)

        x_pos_start = self.doubleSpinBox_16.value()
        y_pos_start = self.doubleSpinBox_17.value()
        self.xy_pos = []
        self.xy_pos = getposxy(x_pos_start,y_pos_start)


        self.thread_xy_scan = threading.Thread(target=self.xy_scan_thread, args=(self.xy_pos, ))
        self.thread_xy_scan.start()


        with self.condition:
            self.thread_run_status = 'xy'
            self.condition.notify_all()

    def xy_scan_thread(self, xy_pos):
        # print('启动xy线程')
        with self.condition:
            self.condition.wait_for(lambda: self.thread_run_status == 'xy')
            # print('执行xy')

            # try:
            start_time = time.time()
            self.timestatus = False
            if self.debug_ui_queue:
                msg = {
                    'type':'info',
                    'data':{
                        'start_time':start_time
                    }
                }
                self.debug_ui_queue.put(msg)

            self.status = 'xy_scan'
            # self.g.GCommand(f'pPOSY={xy_pos[0][1]}')
            # self.g.GCommand('XQ  # MOVEY,2')
            # self.xy_status()
            index = 0
            for (i, pos) in enumerate(xy_pos):
            #     y_now = xy_pos[0][1]

                if i % 12 == 0:
                    y_now = xy_pos[i][1]
                    # print('y:',y_now)
                    print('y位置',i%2)
                    index += 1
                    self.g.GCommand(f'pPOSY={y_now}')
                    self.g.GCommand('XQ  # MOVEY,2')
                    self.xy_status()
                    self.get_image_flag_temp = 0
                    res_x = self.g.GCommand('TPA')
                    res_x = res_x.split(":")[-1].strip()  # 获取冒号后的部分并去除空白字符
                    res_y = self.g.GCommand('TPB')
                    res_y = res_y.split(":")[-1].strip()  # 获取冒号后的部分并去除空白字符
                    if res_x.strip():
                        self.doubleSpinBox_100.setValue(round(float(res_x)) / 6400)
                        self.pos_x = round(float(res_x)) / 6400
                    if res_y.strip():
                        self.doubleSpinBox_101.setValue(round(float(res_y)) / 6400)
                        self.pos_y = round(float(res_y)) / 6400
                    self.autofocus(i%2)
                    self.condition.wait_for(lambda: self.thread_run_status == 'xy')
                else:
                    x = pos[0]
                    # print('x:',x)
                    print('x位置:',i%2)
                    index += 1
                    self.g.GCommand(f'pPOSX={x}')
                    self.g.GCommand('XQ  # MOVEX,1')
                    # self.stagestatus_x()
                    self.xy_status()

                    self.get_image_flag_temp = 0
                    res_x = self.g.GCommand('TPA')
                    res_x = res_x.split(":")[-1].strip()  # 获取冒号后的部分并去除空白字符
                    res_y = self.g.GCommand('TPB')
                    res_y = res_y.split(":")[-1].strip()  # 获取冒号后的部分并去除空白字符
                    if res_x.strip():
                        self.doubleSpinBox_100.setValue(round(float(res_x)) / 6400)
                        self.pos_x = round(float(res_x)) / 6400
                    if res_y.strip():
                        self.doubleSpinBox_101.setValue(round(float(res_y)) / 6400)
                        self.pos_y = round(float(res_y)) / 6400
                    self.autofocus(i%2)
                    self.condition.wait_for(lambda: self.thread_run_status == 'xy')

                print(index)



            self.timestatus = True
            end_time = time.time()
            print(f"蛇形扫描用时: {end_time - start_time} seconds")


  # 底面对焦
    def botton_focus(self):
        self._stop_align_live()
        #复位初始化
        self.xxp_pos=0
        self.camera_save_index=0
        self.image_data={}
        self.surface_buffer=[]
        self.stop_flag=False
        self.scan_groups_sent = 0      # 已发给检测进程的“面”数（三相机一组）
        # 按相机身份凑组（window/frame_group.py）：补拍前的旧帧不会混进下一面
        from window.frame_group import FrameGrouper
        self._grouper = FrameGrouper((CAM_BACK, CAM_FRONT, CAM_FOCU),
                                     stale_ttl_s=_env_float('XXP_FRAME_STALE_TTL_S', 3.0))
        self.img_get_finished = True
        self.camera_save = 0
        self.thread_run_status = 'idle'
        self.save_path_snakeScan = FTKPIC_ROOT + '/snakescan/' + self.date_folder + '-' + self.time_folder
        os.makedirs(self.save_path_snakeScan, exist_ok=True)
        os.makedirs(self.save_path_snakeScan + '/焦前', exist_ok=True)
        os.makedirs(self.save_path_snakeScan + '/焦后', exist_ok=True)
        os.makedirs(self.save_path_snakeScan + '/焦面', exist_ok=True)
        os.makedirs(self.save_path_snakeScan + '/检测结果', exist_ok=True)

        x_pos_start = self.doubleSpinBox_16.value()
        y_pos_start = self.doubleSpinBox_17.value()
        self.xy_pos = []
        self.xy_pos = getposxy(x_pos_start, y_pos_start)
        # 拍摄位置补偿（2026-12-09，Algorithm/scan_comp.py）：每孔名义坐标 + 补偿（mm，不取整）。
        # 没有补偿文件或 XXP_SCAN_COMP=0 时坐标与原来完全相同。
        from Algorithm import scan_comp as _SCOMP
        self._scan_comp = _SCOMP.load_comp(FTKPIC_ROOT)
        if self._scan_comp:
            self.xy_pos = _SCOMP.apply(self.xy_pos, self._scan_comp)
            print(f"[补偿] 扫描叠加拍摄位置补偿（{self._scan_comp.get('time')}，{self._scan_comp.get('mode')}）")
        self._scan_seq = getattr(self, '_scan_seq', 0) + 1
        self._scan_id = f"{self.save_path_snakeScan}#{self._scan_seq}"   # 检测进程据此分盘建目录
        self._cur_hole = 0

        self.thread_xy_scan1 = threading.Thread(target=self.xy_scan1_thread, args=(self.xy_pos,))
        self.thread_xy_scan1.start()

        with self.condition:
            self.thread_run_status = 'xy'
            self.condition.notify_all()

    def xy_scan1_thread(self, xy_pos):
        # print('启动xy线程')
        with self.condition:
            self.condition.wait_for(lambda: self.thread_run_status == 'xy')
            print('执行xy')

            # # try:
            start_time = time.time()
            self.timestatus = False
            if self.debug_ui_queue:
                msg = {
                    'type': 'info',
                    'data': {
                        'start_time': start_time
                    }
                }
                self.debug_ui_queue.put(msg)

            # self.status = 'xy_scan'
            self.status ='snake_scan'
            df = pd.read_csv(FOCUS_TABLE_CSV, header=None)#指定文件编码参数
            a_column_data=df.iloc[:, 1].tolist()#上表面
            b_column_data = df.iloc[:, 2].tolist()#下表面
            index = 0
            if xy_pos:   # 原来第 1 孔只移动 Y：冷启动时 X 不在起点会拍偏
                self.g.GCommand(f'pPOSX={xy_pos[0][0]}')
                self.g.GCommand('XQ  # MOVEX,1')
                self.xy_status()
            cmd_x, cmd_y = (xy_pos[0][0] if xy_pos else None), None
            for (i, pos) in enumerate(xy_pos):
                self._cur_hole = i + 1
                #     y_now = xy_pos[0][1]
                if self.stop_flag:   # 主界面“停止”→ Control/Stop → stop_flag；在下一个孔开始前停下
                    print(f'收到停止指令，扫描在第 {i + 1} 孔前停止')
                    self.status = None
                    if self.debug_ui_queue:
                        self.debug_ui_queue.put({'type': 'error', 'data': f'扫描已停止（完成 {i} 孔）'})
                    break

                if i % 12 == 0:
                    y_now = xy_pos[i][1]
                    print('y位置', i % 2)
                    index += 1
                    self.g.GCommand(f'pPOSY={y_now}')
                    self.g.GCommand('XQ  # MOVEY,2')
                    cmd_y = y_now
                    if cmd_x is not None and abs(pos[0] - cmd_x) > 1e-6:      # 有补偿时行首孔的 X 与上一孔不同
                        self.g.GCommand(f'pPOSX={pos[0]}')
                        self.g.GCommand('XQ  # MOVEX,1')
                    cmd_x = pos[0]

                    self.get_image_flag_temp = 0

                    # 行首点：先拍 A 焦面
                    self.move_z_up(a_column_data[i])
                    self.xy_status()
                    self.z_status()
                    self.camera_save = 4
                    self.status = 'snake_scan'
                    self._shoot_and_wait(0)
                    time.sleep(1)
                    print("拍了A")

                    # 行首点：再拍 B 焦面
                    self.move_z_up(b_column_data[i])
                    self.z_status()
                    sleep(0.5)
                    self.camera_save = 4
                    self.status = 'snake_scan'
                    self._shoot_and_wait(1)
                    print("拍了B")
                    time.sleep(0.5)

                else:
                    x = pos[0]
                    # print('x:',x)
                    print('x位置:', i % 2)
                    index += 1
                    self.g.GCommand(f'pPOSX={x}')
                    self.g.GCommand('XQ  # MOVEX,1')
                    cmd_x = x
                    if cmd_y is not None and abs(pos[1] - cmd_y) > 1e-6:      # 有补偿时同一行各孔的 Y 不同
                        self.g.GCommand(f'pPOSY={pos[1]}')
                        self.g.GCommand('XQ  # MOVEY,2')
                        cmd_y = pos[1]
                    # self.stagestatus_x()


                    self.get_image_flag_temp = 0


                    self.move_z_up(a_column_data[i])
                    self.xy_status()
                    self.z_status()
                    # self.condition.wait_for(lambda: self.thread_run_status == 'xy')
                    self.camera_save = 4
                    self.status = 'snake_scan'
                    self._shoot_and_wait(0)
                    # while not self.img_get_finished:
                    #     pass
                    # self.img_get_finished = False

                    print("拍了A")

                    self.move_z_up(b_column_data[i])
                    self.z_status()
                    # sleep(0.2)
                    self.camera_save = 4
                    self.status ='snake_scan'
                    self._shoot_and_wait(1)
                    # while not self.img_get_finished:
                    #     pass
                    # self.img_get_finished = False
                    print("拍了B")

                    # time.sleep(1)
                print(index)






    # ------------------------------------------------------------------ 开盘前一键自检
    def start_self_check(self):
        """主界面“自检”按钮 → Control/SelfCheck。拍 5 个孔（四角 + 中心）的上表面，判断能否开始检测。"""
        t = getattr(self, 'thread_xy_scan1', None)
        sc = getattr(self, 'thread_self_check', None)
        if (t is not None and t.is_alive()) or (sc is not None and sc.is_alive()):
            if self.debug_ui_queue:
                self.debug_ui_queue.put({'type': 'self_check', 'data': {
                    'level': '不通过', 'ok': False, 'busy': True, 'items': [],
                    'text': '正在扫描或自检，稍后再试'}})
            return
        args = (self.doubleSpinBox_16.value(), self.doubleSpinBox_17.value())   # 与 botton_focus 相同的起点
        self.thread_self_check = threading.Thread(target=self.self_check_thread, args=args, daemon=True)
        self.thread_self_check.start()

    def _self_check_grab(self, timeout=1.5):
        """触发一次，等三台相机各一帧；缺帧时补拍一次。返回 序列号 → 帧。"""
        for _ in range(2):
            self._sc_frames = {}
            self.status = 'self_check'
            self.takePhoto()
            t0 = time.time()
            while len(self._sc_frames) < 3 and time.time() - t0 < timeout:
                time.sleep(0.005)
            if len(self._sc_frames) >= 3:
                break
        self.status = None
        return dict(self._sc_frames)

    def _read_exposures(self):
        out = {}
        try:
            from window.control.MvImport.CameraParams_header import MVCC_FLOATVALUE
        except Exception:
            MVCC_FLOATVALUE = None
        for c in getattr(self, 'camList', []) or []:
            try:
                st = MVCC_FLOATVALUE() if MVCC_FLOATVALUE else type('St', (), {'fCurValue': None})()
                ret = c['cam'].MV_CC_GetFloatValue("ExposureTime", st)
                out[c['number']] = float(st.fCurValue) if ret == 0 and st.fCurValue is not None else None
            except Exception:
                out[c['number']] = None
        return out

    def self_check_thread(self, x_start, y_start):
        from Algorithm import self_check as SC
        from Algorithm.Regis_Fusion.homography_loader import load_homography_matrices
        prev_timestatus = self.timestatus
        self.timestatus = False              # 停掉空闲预览触发，避免混入预览帧
        self.stop_flag = False
        self.camera_save = 0
        stamp = datetime.now().strftime("%Y-%m-%d-%H-%M-%S")
        out_dir = os.path.join(FTKPIC_ROOT, 'selfcheck', stamp)
        report = None
        try:
            if self.debug_ui_queue:
                self.debug_ui_queue.put({'type': 'self_check_progress', 'data': '自检中：移动到第 1/5 个孔'})
            H1, H3 = load_homography_matrices()
            Hs = [H1, np.eye(3), H3]
            from Algorithm import scan_comp as SCOMP
            comp = SCOMP.load_comp(FTKPIC_ROOT)
            xy = SCOMP.apply(getposxy(x_start, y_start), comp)       # 与扫描相同的坐标（含拍摄位置补偿）
            df = pd.read_csv(FOCUS_TABLE_CSV, header=None)
            z_upper = df.iloc[:, 1].tolist()
            records = {}
            extra = []
            align_frames = []
            os.makedirs(out_dir, exist_ok=True)
            for k, hole in enumerate(SC.SELF_CHECK_HOLES):
                if self.stop_flag:
                    raise RuntimeError('收到停止指令，自检中止')
                i = hole - 1
                self.g.GCommand(f'pPOSX={xy[i][0]}')
                self.g.GCommand(f'pPOSY={xy[i][1]}')
                self.g.GCommand('XQ  # MOVEX,1')
                self.xy_status()
                self.g.GCommand('XQ  # MOVEY,2')
                self.xy_status()
                self.move_z_up(z_upper[i])
                self.z_status()
                frames = self._self_check_grab()
                for sn, f in frames.items():
                    im = cv2.flip(f, 1) if sn == SC.CAM_FRONT else f
                    cv2.imencode('.jpg', im)[1].tofile(os.path.join(out_dir, f'pos{hole}_{SC.SERIAL_CN.get(sn, sn)}.jpg'))
                records[hole] = SC.measure_hole({s: frames.get(s) for s in (SC.CAM_BACK, SC.CAM_FRONT, SC.CAM_FOCU)}, Hs)
                align_frames.append(self._align_grays(frames))
                if hole == SC.SELF_CHECK_HOLES[len(SC.SELF_CHECK_HOLES) // 2]:      # 中心孔：平台方向标定
                    extra.append(self._self_check_calibrate(xy[i], frames.get(SC.CAM_FOCU)))
                if self.debug_ui_queue and k + 1 < len(SC.SELF_CHECK_HOLES):
                    self.debug_ui_queue.put({'type': 'self_check_progress',
                                             'data': f'自检中：已拍 {k + 1}/{len(SC.SELF_CHECK_HOLES)} 个孔'})
            report = SC.evaluate(records, self._read_exposures(), Hs)
            try:                                   # 三相机对中 / 配准是否还有效（Algorithm/camera_align.py），只预警
                from Algorithm import camera_align as CA
                extra.extend(CA.verdict(CA.measure([f for f in align_frames if f.get('焦面') is not None], Hs)))
            except Exception as e:
                extra.append({'level': '预警', 'name': '三相机对中', 'detail': f'测量出错：{e}'})
            if comp:
                extra.append({'level': '通过', 'name': '拍摄位置补偿',
                              'detail': f"已启用（{comp.get('time', '')} 生成，{comp.get('mode', '')}，目标 {comp.get('target_name', '')}）"})
            else:
                extra.append({'level': '通过', 'name': '拍摄位置补偿', 'detail': '未启用（扫一整盘后可点“补偿”生成）'})
            report['items'] = report['items'] + extra
            if report['level'] == '通过' and any(it['level'] == '预警' for it in extra):
                warn = [f"{it['name']}：{it['detail']}" for it in extra if it['level'] == '预警']
                report.update(level='预警', text='自检预警，可以开始检测：' + '；'.join(warn))
            report['report_dir'] = SC.save_report(out_dir, report, records)
        except Exception as e:
            import traceback
            traceback.print_exc()
            if self.stop_flag:      # 人为停止：不算不通过，保留上一次自检结果
                report = {'level': '未完成', 'ok': True, 'aborted': True, 'items': [],
                          'text': '自检已停止（未完成）', 'report_dir': out_dir}
            else:
                report = {'level': '不通过', 'ok': False, 'items': [{'level': '不通过', 'name': '自检流程', 'detail': str(e)}],
                          'text': f'自检不通过，不能开始检测：自检流程出错（{e}）', 'report_dir': out_dir}
        finally:
            self.status = None
            self.timestatus = prev_timestatus
        print('[自检]', report['text'])
        if self.debug_ui_queue:
            self.debug_ui_queue.put({'type': 'self_check', 'data': report})
        return report

    def _self_check_calibrate(self, pos_xy, base_focus):
        """平台方向标定：X、Y 各走 +δ 拍焦面图，用整幅图相位相关测画面平移 → J（px/mm）。结果存 FTKPIC_ROOT/calib。"""
        from Algorithm import self_check as SC
        from Algorithm import scan_comp as SCOMP
        name = '平台方向标定'
        if base_focus is None:
            return {'level': '预警', 'name': name, 'detail': '中心孔焦面相机没有出图，本次未标定'}
        d = SCOMP.CAL_STEP_MM
        x0, y0 = pos_xy
        got = []
        try:
            for dx, dy in ((d, 0.0), (0.0, d)):
                self.g.GCommand(f'pPOSX={round(x0 + dx, 4)}')
                self.g.GCommand('XQ  # MOVEX,1')
                self.g.GCommand(f'pPOSY={round(y0 + dy, 4)}')
                self.g.GCommand('XQ  # MOVEY,2')
                self.xy_status()
                f = self._self_check_grab().get(SC.CAM_FOCU)
                if f is None:
                    return {'level': '预警', 'name': name, 'detail': '移动后焦面相机没有出图，本次未标定'}
                sx, sy, resp = SCOMP.image_shift(base_focus, f)
                if resp < 0.1:
                    return {'level': '预警', 'name': name, 'detail': f'画面相关性太低（{resp:.2f}），本次未标定'}
                got.append((sx, sy))
        finally:
            self.g.GCommand(f'pPOSX={x0}')
            self.g.GCommand('XQ  # MOVEX,1')
            self.g.GCommand(f'pPOSY={y0}')
            self.g.GCommand('XQ  # MOVEY,2')
            self.xy_status()
        J, msg = SCOMP.jacobian_from_moves((0.0, 0.0), got[0], got[1], d, d)
        if J is None:
            return {'level': '预警', 'name': name, 'detail': f'标定失败：{msg}（不影响检测）'}
        SCOMP.save_jacobian(FTKPIC_ROOT, J, {'step_mm': d, 'method': 'phase_correlation'})
        return {'level': '通过', 'name': name, 'detail': msg}

    # ------------------------------------------------------------------ 三相机对中（实时）
    @staticmethod
    def _align_grays(frames):
        from Algorithm import self_check as SC
        g = lambda s: SC.to_gray(frames[s]) if frames.get(s) is not None else None
        fr = g(SC.CAM_FRONT)
        return {'焦后': g(SC.CAM_BACK), '焦面': g(SC.CAM_FOCU), '焦前': cv2.flip(fr, 1) if fr is not None else None}

    def toggle_align_live(self):
        """主界面“对中”按钮 → Control/AlignLive：开 / 关实时对中。调相机转接口时看着数字往 0 走。"""
        t = getattr(self, 'thread_align', None)
        if t is not None and t.is_alive():
            self._stop_align_live(wait=False)
            return
        busy = [getattr(self, n, None) for n in ('thread_xy_scan1', 'thread_self_check')]
        if any(b is not None and b.is_alive() for b in busy):
            if self.debug_ui_queue:
                self.debug_ui_queue.put({'type': 'align', 'data': {'running': False, 'text': '正在扫描或自检，稍后再试'}})
            return
        self._align_stop = False
        self.thread_align = threading.Thread(target=self.align_live_thread,
                                             args=(self.doubleSpinBox_16.value(), self.doubleSpinBox_17.value()),
                                             kwargs={'hole': int(_env_float('XXP_ALIGN_HOLE', 66))},
                                             daemon=True)
        self.thread_align.start()

    def _stop_align_live(self, wait=True):
        self._align_stop = True
        t = getattr(self, 'thread_align', None)
        if wait and t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=5)

    def align_live_thread(self, x_start, y_start, hole=66, window=5, max_s=1800):
        """移到中心孔，反复拍三相机，滑动 window 帧取中位，报视场中心偏差和相对配准标定的移动。"""
        from collections import deque
        from Algorithm import camera_align as CA
        from Algorithm import scan_comp as SCOMP
        from Algorithm.Regis_Fusion.homography_loader import load_homography_matrices
        prev_timestatus = self.timestatus
        self.timestatus = False
        self.stop_flag = False
        self.camera_save = 0
        put = (lambda d: self.debug_ui_queue.put({'type': 'align', 'data': d})) if self.debug_ui_queue else (lambda d: None)
        last = {'running': False, 'text': '对中检查已停止'}
        try:
            H1, H3 = load_homography_matrices()
            Hs = [H1, np.eye(3), H3]
            xy = SCOMP.apply(getposxy(x_start, y_start), SCOMP.load_comp(FTKPIC_ROOT))
            z_upper = pd.read_csv(FOCUS_TABLE_CSV, header=None).iloc[:, 1].tolist()
            i = hole - 1
            put({'running': True, 'text': f'对中：移动到第 {hole} 孔…'})
            self.g.GCommand(f'pPOSX={xy[i][0]}')
            self.g.GCommand(f'pPOSY={xy[i][1]}')
            self.g.GCommand('XQ  # MOVEX,1')
            self.xy_status()
            self.g.GCommand('XQ  # MOVEY,2')
            self.xy_status()
            self.move_z_up(z_upper[i])
            self.z_status()
            buf = deque(maxlen=window)
            t0 = time.time()
            n = 0
            while not (self._align_stop or self.stop_flag) and time.time() - t0 < max_s:
                fr = self._align_grays(self._self_check_grab())
                if fr.get('焦面') is None:
                    put({'running': True, 'text': '对中：焦面相机没有出图'})
                    time.sleep(0.5)
                    continue
                buf.append(fr)
                m = CA.measure(list(buf), Hs)
                n += 1
                last = {'running': True, 'text': CA.live_text(m), 'm': m, 'n': n}
                put(last)
                time.sleep(0.2)
            last = dict(last, running=False, text='对中检查已停止。' + last.get('text', '')
                        + '（相机位置调过后要重新做配准标定，再点“自检”确认）')
        except Exception as e:
            import traceback
            traceback.print_exc()
            last = {'running': False, 'text': f'对中检查出错：{e}'}
        finally:
            self.status = None
            self.timestatus = prev_timestatus
        print('[对中]', last['text'])
        put(last)
        return last

    # ------------------------------------------------------------------ 拍摄位置补偿
    def start_scan_comp(self, undo=False):
        """主界面“补偿”按钮 → Control/ScanComp：用最近一整盘的相机质量记录 + 平台方向标定生成每孔补偿。"""
        t = getattr(self, 'thread_xy_scan1', None)
        sc = getattr(self, 'thread_self_check', None)
        if (t is not None and t.is_alive()) or (sc is not None and sc.is_alive()):
            reply = {'ok': False, 'text': '正在扫描或自检，稍后再试'}
        else:
            reply = self._scan_comp_undo() if undo else self._scan_comp_build()
        print('[补偿]', reply['text'])
        if self.debug_ui_queue:
            self.debug_ui_queue.put({'type': 'scan_comp', 'data': reply})
        return reply

    def _scan_comp_build(self):
        from Algorithm import scan_comp as SCOMP
        from Algorithm.Regis_Fusion.homography_loader import load_homography_matrices
        try:
            J = SCOMP.load_jacobian(FTKPIC_ROOT)
            if J is None:
                return {'ok': False, 'text': '还没有平台方向标定：请先放一盘料点“自检”（自检会自动标定），再点“补偿”'}
            res_root = os.environ.get('XXP_RESULT_ROOT', r'E:\ftkpic\results')
            csv_path = SCOMP.find_latest_tray_csv(res_root)
            if not csv_path:
                return {'ok': False, 'text': f'没有找到完整一盘的相机质量记录（{res_root}）：请先扫一整盘，再点“补偿”'}
            H1, H3 = load_homography_matrices()
            comp = SCOMP.build(SCOMP.read_qc_csv(csv_path), J, getposxy(0.0, 0.0), [H1, np.eye(3), H3])
            path = SCOMP.save_comp(FTKPIC_ROOT, comp, source=csv_path)
            return {'ok': True, 'text': SCOMP.summary_text(comp), 'path': path, 'source': csv_path}
        except Exception as e:
            import traceback
            traceback.print_exc()
            return {'ok': False, 'text': f'生成补偿失败：{e}'}

    def _scan_comp_undo(self):
        from Algorithm import scan_comp as SCOMP
        try:
            return {'ok': True, 'undo': True, 'text': SCOMP.undo_comp(FTKPIC_ROOT)}
        except Exception as e:
            return {'ok': False, 'undo': True, 'text': f'撤销补偿失败：{e}'}

    def _shoot_and_wait(self, surface=0, timeout=None):
        """触发三相机，等这一面三台相机各一帧凑齐、作为一组发给检测进程后再返回。

        surface：0 = 每孔第一面（A 焦面 / 上表面），1 = 第二面。随组发出 hole / surface，检测进程按它配对，
        不再按到达顺序“两面配一片”。
        超时（XXP_FRAME_TIMEOUT_S，默认 1.5 s）补拍（XXP_FRAME_RETRIES，默认 1 次）；仍不齐时发一个
        “采图失败”组（缺的相机列在 missing 里），检测进程把这一片判 NG 并标“采图失败，需复检”，后面的片不受影响。
        """
        if timeout is None:
            timeout = _env_float('XXP_FRAME_TIMEOUT_S', 1.5)
        retries = int(_env_float('XXP_FRAME_RETRIES', 1))
        g = getattr(self, '_grouper', None)
        if g is None:
            from window.frame_group import FrameGrouper
            g = self._grouper = FrameGrouper((CAM_BACK, CAM_FRONT, CAM_FOCU),
                                             stale_ttl_s=_env_float('XXP_FRAME_STALE_TTL_S', 3.0))
        self._cur_surface = int(surface)
        self.image_data = {}
        self.camera_save_index = 0
        g.begin({'hole': getattr(self, '_cur_hole', 0), 'surface': int(surface)})
        for attempt in range(retries + 1):
            n0 = getattr(self, 'scan_groups_sent', 0)
            g.arm()
            self.camera_save = 4
            self.status = 'snake_scan'
            self.takePhoto()
            t0 = time.time()
            while getattr(self, 'scan_groups_sent', 0) <= n0:
                if time.time() - t0 > timeout:
                    break
                time.sleep(0.005)
            else:
                return True
            print(f'[分组] 第 {self._cur_hole} 孔第 {surface + 1} 面等三帧超时 {timeout}s'
                  f'（已到 {g.present()}），第 {attempt + 1} 次')
        missing = g.fail()
        self.camera_save = 0
        self.status = None
        self.image_data = {}
        self.camera_save_index = 0
        print(f'[分组] 第 {self._cur_hole} 孔第 {surface + 1} 面采图失败，缺相机 {missing}；报给检测进程判“采图失败”')
        self._send_surface({'capture_failed': True, 'missing': missing})
        return False

    def _send_surface(self, data):
        """把一面（三相机一组，或采图失败占位）发给检测进程，带上孔号 / 面号 / 本盘扫描号。"""
        self.scan_groups_sent = getattr(self, 'scan_groups_sent', 0) + 1
        self.indexofsurface = ~self.indexofsurface
        self.xxp_pos += 1
        if self.debug_image_queue:
            data['result_pic_path'] = rf"{self.save_path_snakeScan}\检测结果\{self.pos_x},{self.pos_y}.jpg"
            data['pos'] = self.xxp_pos
            data['hole'] = getattr(self, '_cur_hole', 0)
            data['surface'] = getattr(self, '_cur_surface', 0)
            data['scan_id'] = getattr(self, '_scan_id', None)
            _comp = getattr(self, '_scan_comp', None)
            if _comp:
                from Algorithm import scan_comp as _SCOMP
                data['scan_comp_mm'] = _SCOMP.offset_for(_comp, getattr(self, '_cur_hole', 0))
            self.debug_image_queue.put(data)
        if self.xxp_pos >= 144:
            self.xxp_pos = 0

# 自动对焦
    def autofocus(self,mode):

        self.timestatus = False
        self.autofocus_flag = True
        self.flag_z_is_bottom = None
        self.z_pos_list=[]

        self.tenengrad_list = []
        print('mode:', mode)
        self.take_img_thread = threading.Thread(target=self.takeAutoFocusImg)
        self.move_thread = threading.Thread(target=lambda :self.AutoMove(mode))
        self.get_img_thread = threading.Thread(target=self.getAutoFocusImg)

        self.move_thread.start()
        self.take_img_thread.start()
        self.get_img_thread.start()

        with self.condition:
            self.thread_run_status = 'auto'
            self.condition.notify_all()

    def AutoMove(self,mode):
        # print('启动auto线程')
        with self.condition:
            self.condition.wait_for(lambda: self.thread_run_status == 'auto')
            # print('auto执行')

            if not mode:
                self.pos_top = self.doubleSpinBox_2.value()
                self.pos_bottom =self.doubleSpinBox.value()
            else:
                self.pos_bottom = self.doubleSpinBox_2.value()
                self.pos_top = self.doubleSpinBox.value()

            print(self.pos_top,self.pos_bottom)

            # self.pos_top = 7.5
            # self.pos_bottom = 8.5

            self.auto_start_time = time.time()
            self.move_z_up(self.pos_top)
            self.z_status()
            # while True:
            #     self.Zmc.ZAux_Direct_SetUserVar('g_cmd',6)
            #     is_stopping = self.Zmc.ZAux_Direct_GetUserVar('local_position')[1].value
            #     print(is_stopping)
            #     if is_stopping==0:
            #         break
            # print(str(pos_z) == str(pos_top))

            # self.cam.setMode(0)
            self.thread_run_status = 'take_pic'
            self.condition.notify_all()
            self.move_z_up(self.pos_bottom)


            # self.condition.wait_for(lambda :self.thread_run_status == 'auto')

    def takeAutoFocusImg(self):
        # print('启动图像线程')
        with self.condition:
            self.condition.wait_for(lambda: self.thread_run_status == 'take_pic')
            self.flag_z_is_bottom = False
        index=0
        while not self.flag_z_is_bottom:
            # print('拍摄图像')
            self.takePhoto()
            index+=1
            print(index)
            time.sleep(0.05)

    def getAutoFocusImg(self):
        data_list = [] #存储队列传来的消息
        tenengrad_list = []
        while True:
            try:
                item = self.autofocus_queue.get()
                if item:
                    if isinstance(item,bool):
                        self.end_auto_time = time.time()
                        print(f'自动对焦用时：{self.end_auto_time - self.auto_start_time} seconds')
                        max_index = find_first_local_max_index_numpy(tenengrad_list)
                        # print(f'最大：',max_index)
                        print(f'最大：', data_list[max_index].items())
                        print(f'焦面位置：{self.z_pos_list[max_index]}')
                        self.bottom_pos.append(self.z_pos_list[max_index])
                        with open("bottom_pos.txt", "a", encoding="utf-8") as file:
                            file.write(str(self.z_pos_list[max_index]))
                            # for item in tenengrad_list:
                            #     file.write(str(item) + "\t")
                            file.write("\n")
                        for key, value in data_list[max_index].items():
                            cv2.imwrite(f'{key}.png',value)
                            if key == 'CAM_BACK':
                            #if key == 'DA3562103':
                                pic_path = rf"{self.save_path_snakeScan}\焦后\{self.pos_x},{self.pos_y}.bmp"
                            if key == 'CAM_FRONT':
                                pic_path = rf"{self.save_path_snakeScan}\焦前\{self.pos_x},{self.pos_y}.bmp"
                            if key == 'CAM_FOCU':
                                pic_path = rf"{self.save_path_snakeScan}\焦面\{self.pos_x},{self.pos_y}.bmp"

                            self.image_data[key] = {
                                'frame': value,
                                'pic_path': pic_path,
                                # 'result_pic_path':result_pic_path
                            }
                        if self.debug_image_queue:
                            result_pic_path = rf"{self.save_path_snakeScan}\检测结果\{self.pos_x},{self.pos_y}.jpg"
                            self.image_data['result_pic_path'] = result_pic_path
                            self.debug_image_queue.put(self.image_data)

                            self.image_data = {}

                        with self.condition:
                            self.thread_run_status = 'xy'
                            self.condition.notify_all()
                        break
                    else:
                        data_list.append(item)
                        value = tenengrad(detect_circle_and_extract_inside(item['CAM_BACK'])[0])
                        # value=optimized_tenengrad(fast_circle_crop(item['DA3827093'])[0])
                        # value = tenengrad(item['DA3827093'])
                        tenengrad_list.append(value)
            except queue.Empty:
                pass




#Z轴控制
    def z_up_pressed(self):
        self.Zmc.ZAux_Direct_Single_Vmove(0,1)

    def z_up_released(self):
        self.Zmc.ZAux_Direct_Single_Cancel(0,3)

    def z_down_pressed(self):
        self.Zmc.ZAux_Direct_Single_Vmove(0,-1)

    def z_down_released(self):
        self.Zmc.ZAux_Direct_Single_Cancel(0,3)

    def move_z_relative_down(self):

        while True:
            if self.is_press_down:
                self.Zmc.ZAux_Direct_Single_Move(0, -10)
                # self.Zmc.ZAux_Direct_SetUserVar('relative_step', -1000)
                # self.Zmc.ZAux_Direct_SetUserVar('g_cmd', 3)
                sleep(0.05)
            else:
                # self.Zmc.ZAux_Direct_Rapidstop(0)
                break

    def stop_z(self):
        # self.Zmc.ZAux_Direct_Single_Move(0, 0)
        self.Zmc.ZAux_Direct_Rapidstop(0)
        # self.Zmc.ZAux_Direct_SetUserVar('relative_step', 0)
        # self.Zmc.ZAux_Direct_SetUserVar('g_cmd', 3)
# Z位置
    def get_z_pos(self):
        ret, value = self.Zmc.ZAux_Direct_GetMpos(0)  # 假设轴号为0
        if ret == 0:  # 检查错误码是否为0（成功）
            end_position = value.value * 40 / 40000  # 通过.value读取实际值
            return end_position
            # print(f"最终位置: {end_position}")
        else:
            print(f"错误码: {ret}")

# Z轴绝对运动
    def move_z_up(self,pos):
        ret = self.Zmc.ZAux_Direct_Single_MoveAbs(0,pos*1000)
        if not ret == 0:
            print('z轴绝对运动报错！！！！！！！！')
        # pos=pos*40000
        # self.Zmc.ZAux_Direct_SetUserVar('absolute_step', pos)
        # self.Zmc.ZAux_Direct_SetUserVar('g_cmd', 2)
# Z轴速度
    def onValueChanged_Zspeed(self, val):
        # speed = val * 600 / 1000
        self.Zmc. ZAux_Direct_SetSpeed(0,val)
        # self.Zmc.ZAux_Direct_SetUserVar('z_speed', speed)
        # self.Zmc.ZAux_Direct_SetUserVar('g_cmd', 5)

    def move_z(self):
        # print("2222")
        a = self.doubleSpinBox_12.value()
        self.move_z_up(a)
#    层扫
    def zscan(self):
        self.img_flag = 'layerscan'
        scan_up=self.doubleSpinBox_9.value()
        scan_down=self.doubleSpinBox_14.value()
        scan_step=self.doubleSpinBox_13.value()
        base_path = FTKPIC_ROOT + "/layerscan"  # 指定基础路径
        date_folder_path = os.path.join(base_path, self.date_folder)
        os.makedirs(date_folder_path, exist_ok=True)  # 如果文件夹已存在则忽略

        # 创建时间文件夹
        time_folder_path = os.path.join(date_folder_path, self.time_folder)
        os.makedirs(time_folder_path, exist_ok=True)  # 如果文件夹已存在则忽略

        self.full_path = time_folder_path

        # self.move_z_up(scan_up)

        receive_img_thread = threading.Thread(target=self.receive_img)
        thread_z_scan = threading.Thread(target=self.z_scan_thread,args=(scan_up,scan_down,scan_step,))
        thread_z_scan.start()
        receive_img_thread.start()

    def auto_focus_pic_take(self):
        self.auto_focus_sample = True
        self.focus_pos = self.doubleSpinBox_15.value()
        scan_step = 0.02
        scan_up = self.focus_pos + 50 * scan_step
        scan_down = self.focus_pos - 50 * scan_step

        step = 0.02
        start = 1.0
        end = -1.0
        num_points = int((start - end) / step) + 1
        self.auto_image_name = [round(start - i * step, 2) for i in range(num_points)]
        # self.auto_image_name = np.arange(scan_up,)

        base_path = FTKPIC_ROOT + "/auto_focus_sample"  # 指定基础路径
        os.makedirs(base_path, exist_ok=True)  # 如果文件夹已存在则忽略

        sample_dir = f'{len([p for p in Path(base_path).iterdir() if p.is_dir()])+1}'
        sample_path = os.path.join(base_path, sample_dir)
        os.makedirs(sample_path, exist_ok=True)  # 如果文件夹已存在则忽略

        # sub_dir = os.path.join(sample_path, self.time_folder)
        os.makedirs(sample_path+'/cam1', exist_ok=True)
        os.makedirs(sample_path + '/cam2', exist_ok=True)
        os.makedirs(sample_path + '/cam3', exist_ok=True)

        self.cam1_path = sample_path+'/cam1'
        self.cam2_path = sample_path + '/cam2'
        self.cam3_path = sample_path + '/cam3'



        thread_z_scan = threading.Thread(target=self.z_scan_thread1, args=(scan_up, scan_down, scan_step,))
        thread_z_scan.start()

    def z_scan_thread1(self, scan_up, scan_down, scan_step):
        self.timestatus = False
        self.status = 'take_sample_pic'
        self.move_z_up(scan_up)
        self.z_status()

        self.pos_z = round(self.get_z_pos(), 4)
        # print(self.pos_z)
        # time.sleep(2)
        self.camera_save = 5
        self.status = 'take_sample_pic'
        self.takePhoto()
        while self.pos_z > scan_down:
            self.move_z_up(self.pos_z - scan_step)
            self.z_status()
            # sleep(1)
            # self.Zmc.ZAux_Direct_SetUserVar('g_cmd', 1)
            # self.pos_z = self.Zmc.ZAux_Direct_GetUserVar('local_position')[1].value
            self.pos_z = self.get_z_pos()
            # print(self.pos_z)
            self.camera_save = 5
            self.status = 'take_sample_pic'
            self.takePhoto()

        # self.timestatus = True

    def dp_focus(self):
        self.dp_focus_img_list = {}
        self.dp_focus_flag = True
        # self.dp_img_queue = Queue(3)
        self.takePhoto()
        thread = threading.Thread(target=self.dp_focus_get_img)
        thread.start()

    def dp_focus_get_img(self):
        while True:
            if len(self.dp_focus_img_list) >= 3:
                print(self.dp_focus_img_list)
                im1 = self.dp_focus_img_list['CAM_BACK']
                im2 = self.dp_focus_img_list['CAM_FRONT']
                im3 = self.dp_focus_img_list['CAM_FOCU']
                res = predict(im1,im2,im3,self.model,self.device)
                print(res)

                self.Zmc.ZAux_Direct_Single_Move(0,-res*1000)
                self.z_status()
                self.dp_focus_flag = False
                self.dp_focus_img_list = {}
                self.takePhoto()
                break





    def z_status(self):

        self.is_stopping_z=self.Zmc.ZAux_Direct_GetIfIdle(0)[1].value
        # print(self.is_stopping_z)
        while self.is_stopping_z==0:
            self.is_stopping_z=self.Zmc.ZAux_Direct_GetIfIdle(0)[1].value
            # print('z轴没停止',self.is_stopping_z)


    def z_scan_thread(self,scan_up,scan_down,scan_step):
        self.timestatus = False
        self.status = 'z_scan'
        # self.Zmc.ZAux_Direct_SetUserVar('z_speed', 500)
        # self.Zmc.ZAux_Direct_SetUserVar('z_speed', (scan_up-scan_down)*100/5)
        # self.Zmc.ZAux_Direct_SetUserVar('g_cmd', 5)
        # print('z_scan_thread')
        # sleep(0.5)
        self.move_z_up(scan_up)
        self.z_status()

        self.pos_z=round(self.get_z_pos(),4)
        # print(self.pos_z)
        self.camera_save = 1
        self.status = 'z_scan'
        self.takePhoto()
        while self.pos_z>scan_down:
            self.move_z_up(self.pos_z-scan_step)
            self.z_status()
            # sleep(1)
            # self.Zmc.ZAux_Direct_SetUserVar('g_cmd', 1)
            # self.pos_z = self.Zmc.ZAux_Direct_GetUserVar('local_position')[1].value
            self.pos_z=round(self.get_z_pos(),4)
            # print(self.pos_z)
            self.camera_save = 3
            self.status = 'z_scan'
            self.takePhoto()
            time.sleep(0.3)

        self.img_flag = None
        # self.timestatus = True

    def z_up_10um(self):
        self.Zmc.ZAux_Direct_Single_Move(0,10)
    def z_down_10um(self):
        self.Zmc.ZAux_Direct_Single_Move(0,-10)
    # 图片删除
    def deletepic(self):
        # 打开文件夹选择对话框
        folder_path = QFileDialog.getExistingDirectory(self, "选择文件夹")
        if not folder_path:
            return  # 如果用户取消选择，直接返回

        # 确认是否删除
        reply = QMessageBox.question(
            self,
            "确认删除",
            f"确定要删除文件夹 '{folder_path}' 下的所有内容吗？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply == QMessageBox.No:
            return  # 如果用户选择不删除，直接返回

        # 删除文件夹内容
        try:
            self.delete_folder_contents(folder_path)
            QMessageBox.information(self, "完成", "文件夹内容已删除！")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"删除失败: {str(e)}")

    def delete_folder_contents(self, folder_path):
        # 遍历文件夹内容并删除
        for item in os.listdir(folder_path):
            item_path = os.path.join(folder_path, item)
            if os.path.isfile(item_path) or os.path.islink(item_path):
                os.unlink(item_path)  # 删除文件或符号链接
            elif os.path.isdir(item_path):
                shutil.rmtree(item_path)  # 删除子文件夹及其内容
#相机控制
    def onValueChanged_cam1(self,val):
        print(self.camList[0]['number']+f'调整曝光时间：{val}')
        ret = self.camList[0]['cam'].MV_CC_SetFloatValue("ExposureTime", float(val))

    def onValueChanged_cam2(self,val):
        print(self.camList[1]['number'] + f'调整曝光时间：{val}')
        ret = self.camList[1]['cam'].MV_CC_SetFloatValue("ExposureTime", float(val))

    def onValueChanged_cam3(self, val):
        print(self.camList[2]['number'] + f'调整曝光时间：{val}')
        ret = self.camList[2]['cam'].MV_CC_SetFloatValue("ExposureTime", float(val))

    def onValueChanged_cam4(self, val):
        print(self.camList[3]['number'] + f'调整曝光时间：{val}')
        ret = self.camList[3]['cam'].MV_CC_SetFloatValue("ExposureTime", float(val))

    def takePhoto(self):

        self.Zmc.ZAux_Direct_SetOp(0, 1)
        # self.Zmc.ZAux_Direct_SetOp(1, 1)
        # self.Zmc.ZAux_Direct_SetOp(2, 1)
        sleep(0.05)
        self.Zmc.ZAux_Direct_SetOp(0, 0)
        # self.Zmc.ZAux_Direct_SetOp(1, 0)
        # self.Zmc.ZAux_Direct_SetOp(2, 0)
        # print('picture')
# 存图
    def save_pic(self):
        button = self.sender()
        print(button.objectName())
        self.status = 'trigger'
        if button.objectName() == 'pushButton_20':  # 相机1触发存图
            self.camera_save = 1
        if button.objectName() == 'pushButton_18':  # 相机2触发存图
            self.camera_save = 2
        if button.objectName() == 'pushButton_19':  # 相机3触发存图
            self.camera_save = 3
        print(self.camera_save)
# XY载物台
    def move_x(self):
        a=self.doubleSpinBox_10.value()
        self.g.GCommand(f'pPOSX={a}')
        self.g.GCommand('XQ  # MOVEX,1')
        # print('开始')
        self.xy_status()
        # print('停止')

    def move_y(self):
        a=self.doubleSpinBox_11.value()
        self.g.GCommand(f'pPOSY={a}')
        self.g.GCommand('XQ  # MOVEY,2')
        self.xy_status()
        # print('y停止')

    def reset_x(self):
        self.g.GCommand('XQ#HOMEX')

    def reset_y(self):
        self.g.GCommand('XQ#HOMEY')

    def is_non_zero(self,s):
        s = s.strip()
        if not s:
            return False
        try:
            num = float(s)
            return num != 0
        except ValueError:
            return False

    def xy_status(self):
        # print(self.g.GCommand('pMOVEX='))
        # print(self.g.GCommand('pMOVEY='))
        is_stopping = self.is_non_zero(self.g.GCommand('pMOVEX=')) or self.is_non_zero(self.g.GCommand('pMOVEY='))
        print(is_stopping)
        while is_stopping == 1:
            is_stopping = self.is_non_zero(self.g.GCommand('pMOVEX=')) or self.is_non_zero(self.g.GCommand('pMOVEY='))
            # print(is_stopping)
        time.sleep(0.1)

    def stagestatus_x(self):

        self.is_stopping_x = round(float(self.g.GCommand('pMOVEX=')))

        # print(round(float(self.is_stopping_x))==1)
        while self.is_stopping_x == 1:
            self.is_stopping_x = round(float(self.g.GCommand('pMOVEX=')))
            # print('x轴没停止',self.is_stopping_x)
        time.sleep(0.01)

    def stagestatus_y(self):
        # ss=self.g.GCommand('pMOVEX=')
        # print(ss)

        self.is_stopping_y = round(float(self.g.GCommand('pMOVEY=')))
        # print(self.is_stopping_z)
        while self.is_stopping_y == 1:
            self.is_stopping_y = round(float(self.g.GCommand('pMOVEY=')))
            # print('x轴没停止',self.is_stopping_z)
        time.sleep(0.01)
# XY位置
    def update_status(self):

        # print(self.doubleSpinBox_10.value())
        if self.timestatus:
            res_x = self.g.GCommand('TPA')
            res_x = res_x.split(":")[-1].strip()  # 获取冒号后的部分并去除空白字符
            res_y = self.g.GCommand('TPB')
            res_y = res_y.split(":")[-1].strip()  # 获取冒号后的部分并去除空白字符
            if res_x.strip():
                self.doubleSpinBox_100.setValue(round(float(res_x)) / 6400)
                self.pos_x = round(float(res_x)) / 6400
            if res_y.strip():
                self.doubleSpinBox_101.setValue(round(float(res_y)) / 6400)
                self.pos_y = round(float(res_y)) / 6400

            if res_x and res_y:
                self.pos_x = round(float(res_x)) / 6400
                self.pos_y = round(float(res_y)) / 6400

            self.takePhoto()

        # self.Zmc.ZAux_Direct_SetUserVar('g_cmd', 1)
        # pos = self.Zmc.ZAux_Direct_GetUserVar('local_position')[1].value
        # pos=self.Zmc.ZAux_Direct_GetEndMove(0)
        # Z轴位置


        end_position = self.get_z_pos()

        # self.doubleSpinBox_102.setValue(int(pos) / 40000)
        # self.doubleSpinBox_104.setValue(int(pos) / 40000)
        # print(type(pos))
        if end_position:
            self.doubleSpinBox_102.setValue(end_position)
            self.doubleSpinBox_104.setValue(end_position)

        # if len(self.z_pos_list) >= 3:
        #     self.z_pos_list = self.z_pos_list[1:]
        # self.z_pos_list.append(pos)
        #
        #
        #
        # if all(x == self.z_pos_list[0] for x in self.z_pos_list) and len(self.z_pos_list)>=3:
        #     self.is_stopping_z = True





        now = datetime.now()
        self.date_folder = now.strftime("%Y-%m-%d")  # 日期文件夹名称，例如 "2023-10-05"
        self.time_folder = now.strftime("%H-%M-%S")  # 时间文件夹名称，例如 "14-30-00"



        # if self.is_press:
        #     Zmc.ZAux_Direct_SetUserVar('relative_step', 2000)
        #     Zmc.ZAux_Direct_SetUserVar('g_cmd', 3)

        # print(pos)

#     def img(self):
#         while True:
#             frame,number = self.queue.get()
#             if
#                 break
#     #
    def camera_get_img(self,frame,number):
        if getattr(self, 'status', None) == 'self_check':   # 开盘前自检：只收帧，不走保存/分组
            self._sc_frames[number] = frame.copy()
            return
        _g = getattr(self, '_grouper', None)
        if _g is not None and _g.take_stale(number):       # 上一面补拍欠下、现在才到的旧帧：丢掉，不混进这一面
            print(f'[分组] 丢弃相机 {number} 上一面晚到的旧帧')
            return
# 相机按钮取图
#         print('chufa',self.timestatus,self.autofocus_flag)
#         if self.flag == 'zdjj':
#             self.queue.put((frame,number))
        self.get_image_flag_temp += 1
        # if self.get_image_flag_temp>=3:
        #     self.get_image_flag_temp = 0
        if self.camera_save == 1:
            if number == CAM_BACK:
                # print(number)
                # cv2.imwrite(f'frame_{self.camera_save}.jpg', frame)
                now = datetime.now()
                # date_folder = now.strftime("%Y-%m-%d")
                # time_folder = now.strftime("%H-%M-%S")
                if self.status == 'trigger':
                    img = Image.fromarray(frame)
                    # DA3827093 → 焦后，水平翻转
                    #flipped_img = img.transpose(Image.FLIP_LEFT_RIGHT)
                    img.save(
                         rf"{self.save_path_triggerScan}\焦后\{self.date_folder + '-' + self.time_folder}.bmp")
                    overwrite_dir = _project_path(r"D:\zycgit\ZDevelop_Confocal\xxp_ui\Algorithm\demo_img\demo")
                    if not os.path.exists(overwrite_dir):
                        os.makedirs(overwrite_dir)
                    overwrite_save_path = rf"{overwrite_dir}\焦后.bmp"
                    if os.path.exists(overwrite_save_path):
                        os.remove(overwrite_save_path)
                    img.save(overwrite_save_path)
                elif self.status == 'snake_scan':
                    img = Image.fromarray(frame)
                    # DA3827093 → 焦后，水平翻转
                    #flipped_img = img.transpose(Image.FLIP_LEFT_RIGHT)
                    img.save(
                        rf"{self.save_path_snakeScan}\焦后\{self.pos_x}-{self.pos_y}.bmp")

                # cv2.imwrite(rf"E:\ftkpic\trigger\焦面\{timestamp}.jpg", frame)
                self.camera_save = 0
        if self.camera_save == 2:
            if number == CAM_FRONT:
                # print(number)
                now = datetime.now()
                date_folder = now.strftime("%Y-%m-%d")
                time_folder = now.strftime("%H-%M-%S")
                if self.status == 'trigger':
                    img = Image.fromarray(frame)
                    flipped_img = img.transpose(Image.FLIP_LEFT_RIGHT)
                    flipped_img.save(
                        rf"{self.save_path_triggerScan}\焦前\{self.date_folder + "-" + self.time_folder}.bmp")
                    overwrite_dir = _project_path(r"D:\zycgit\ZDevelop_Confocal\xxp_ui\Algorithm\demo_img\demo")
                    if not os.path.exists(overwrite_dir):
                        os.makedirs(overwrite_dir)
                    overwrite_save_path = rf"{overwrite_dir}\焦前.bmp"
                    if os.path.exists(overwrite_save_path):
                        os.remove(overwrite_save_path)
                    flipped_img.save(overwrite_save_path)
                # elif self.status == 'z_scan':
                #     Image.fromarray(frame).save(
                #         rf"{self.full_path}\{self.pos_z}.bmp")
                elif self.status == 'snake_scan':
                    img = Image.fromarray(frame)
                    flipped_img = img.transpose(Image.FLIP_LEFT_RIGHT)
                    flipped_img.save(
                        rf"{self.save_path_snakeScan}\焦前\{self.pos_x}-{self.pos_y}.bmp")

                self.camera_save = 0
        if self.camera_save == 3:
            if number == CAM_FOCU:
                # print(number)
                now = datetime.now()
                date_folder = now.strftime("%Y-%m-%d")
                time_folder = now.strftime("%H-%M-%S")
                if self.status == 'trigger':
                    img = Image.fromarray(frame)
                    # DA3562103 → 焦面，水平翻转（镜像）
                    #flipped_img = img.transpose(Image.FLIP_LEFT_RIGHT)
                    img.save(
                        rf"{self.save_path_triggerScan}\焦面\{self.date_folder + "-" + self.time_folder}.bmp")
                    overwrite_dir = _project_path(r"D:\zycgit\ZDevelop_Confocal\xxp_ui\Algorithm\demo_img\demo")
                    if not os.path.exists(overwrite_dir):
                        os.makedirs(overwrite_dir)
                    overwrite_save_path = rf"{overwrite_dir}\焦面.bmp"
                    if os.path.exists(overwrite_save_path):
                        os.remove(overwrite_save_path)
                    img.save(overwrite_save_path)
                # elif self.status == 'z_scan':
                #     Image.fromarray(frame).save(
                #         rf"{self.full_path}\{self.pos_z}.bmp")
                elif self.status == 'snake_scan':
                    img = Image.fromarray(frame)
                    img.save(
                        rf"{self.save_path_snakeScan}\焦面\{self.pos_x}-{self.pos_y}.bmp")

                self.camera_save = 0
                self.status = None
        if self.camera_save == 4:
            print('z轴位置',self.get_z_pos())
            self.camera_save_index += 1
            self.photo_index +=1
            if self.status == 'snake_scan':

                print(number,frame.shape)
                img = frame
                if number == CAM_BACK:
                    # DA3827093 → 焦后，不翻转（trigger已翻转，这里保存镜像即原始图）
                    pic_path = rf"{self.save_path_snakeScan}\焦后\{self.photo_index}.bmp"
                    Image.fromarray(img).save(pic_path)
                if number == CAM_FRONT:
                    # DA3562117 → 焦前，水平镜像翻转（原错误已修复）
                    pic_path = rf"{self.save_path_snakeScan}\焦前\{self.photo_index}.bmp"
                    img_pil = Image.fromarray(img)  # 将numpy数组转为PIL Image
                    flipped_img = img_pil.transpose(Image.FLIP_LEFT_RIGHT)  # 水平镜像翻转
                    flipped_img.save(pic_path)  # 保存翻转后的图像
                    img = np.array(img)  # 转回numpy数组
                if number == CAM_FOCU:
                    # DA3562103 → 焦面，水平翻转（镜像）
                    pic_path = rf"{self.save_path_snakeScan}\焦面\{self.photo_index}.bmp"
                    img = Image.fromarray(img)
                    img.save(pic_path)
                    img = np.array(img)  # 转回 numpy 用于后续处理

                _item = {'frame': img, 'pic_path': pic_path}
                if _g is not None:
                    _group = _g.offer(number, _item)       # 三台各到一帧才算齐；同一台重复到帧取最新
                    self.image_data = dict(_group) if _group is not None else {}
                else:                                      # 没经过 botton_focus 的老调用：按原来的计数方式
                    self.image_data[number] = _item
                    _group = self.image_data if self.camera_save_index >= 3 else None
                # if self.camera_save_index >= 3:
                #
                #     # 1. 确定当前表面的类型 (用于子进程区分处理)
                #     # 假设 indexofsurface 切换逻辑：0 为 Top, -1 为 Bottom
                #     s_type = "Top" if self.indexofsurface == false else "Bottom"
                #     print(s_type,'---------------------------------------')
                #     self.image_data['surface_type'] = s_type
                #
                #     # 2. 将当前表面数据存入临时缓冲区 (必须使用 .copy()，避免 self.image_data={} 影响数据)
                #     self.surface_buffer.append(self.image_data.copy())
                #
                #     # --- 状态重置（为下一个表面做准备） ---
                #     self.indexofsurface = ~self.indexofsurface  # 翻转表面标志
                #     self.camera_save_index = 0
                #     self.camera_save = 0
                #     self.status = None
                #     self.img_get_finished = True
                #     self.image_data = {}
                #
                #     # 3. 核心打包逻辑：缓冲区凑齐 2 个表面（无论顺序是上下还是下上）
                #     if len(self.surface_buffer) == 2:
                #
                #         self.xxp_pos += 1  # 完成一个元件，编号加 1
                #         print(self.xxp_pos, '---------------------------------------')
                #         # 结果图片的基础保存路径（不带后缀）
                #         res_base = rf"{self.save_path_snakeScan}\检测结果\pos_{self.xxp_pos}_{self.pos_x}_{self.pos_y}"
                #
                #         # 构建大礼包
                #         bundle = {
                #             'pos': self.xxp_pos,
                #             'tray_id': self.Tray_id,
                #             'surfaces': self.surface_buffer,  # 包含两个面数据的列表
                #             'result_base_path': res_base
                #         }
                #
                #         if self.debug_image_queue:
                #             try:
                #                 # 使用 block=False，如果队列满了立即报错而不是卡死
                #                 self.debug_image_queue.put(bundle, block=False)
                #                 print(f"--- [发送成功] 元件 {self.xxp_pos} ---")
                #             except queue.Full:
                #                 print("!!! [警告] 队列已满，  子进程处理太慢，该帧被跳过，防止卡死 !!!")
                #         self.surface_buffer = []

                    # # 4. 满盘检测
                    # if self.xxp_pos >= 144:
                    #     # 这里可以触发 UI 的完成消息
                    #     print("本盘 144 个样本已全部发送至处理队列")
                if _group is not None:
                    self._send_surface(self.image_data)
                    self.image_data = {}
                    self.camera_save_index=0
                    self.camera_save = 0
                    self.status = None
                    self.img_get_finished = True
        # print(self.timestatus,self.autofocus_flag)
        # pr

        if self.dp_focus_flag:
            self.dp_focus_img_list[f'{number}'] = frame

        if self.img_flag == 'layerscan':
            self.layerscan_queue.put((number,frame))


        if self.auto_focus_sample:

            self.list_pic.append(number)

            if number == CAM_BACK:
                # if self.camera_save == 5:
                if self.status == 'take_sample_pic':
                    path = rf"{self.cam1_path}\{self.auto_image_name[self.index_auto_focus_sample]}.jpg"
                    Image.fromarray(frame).save(path)
                self.camera_save = 0
            elif number == CAM_FRONT:
                # if self.camera_save == 5:
                if self.status == 'take_sample_pic':
                    path = rf"{self.cam2_path}\{self.auto_image_name[self.index_auto_focus_sample]}.jpg"
                    Image.fromarray(frame).save(path)
                self.camera_save = 0
            elif number == CAM_FOCU:
                # if self.camera_save == 5:
                if self.status == 'take_sample_pic':
                    path = rf"{self.cam3_path}\{self.auto_image_name[self.index_auto_focus_sample]}.jpg"
                    Image.fromarray(frame).save(path)
                self.camera_save = 0
            if len(self.list_pic)>=3:
                self.index_auto_focus_sample += 1
                self.list_pic = []
                if self.index_auto_focus_sample>100:
                    self.index_auto_focus_sample = 0
        # if self.camera_save == 5:
        #     print(number)
            # if self.status == 'take_sample_pic':
                # print(number)
                # if number == 'DA3827093':
                #     Image.fromarray(frame).save(
                #         rf"{self.cam1_path}\{self.pos_z - self.focus_pos}.bmp")
                # if number == 'DA3562117':
                #     Image.fromarray(frame).save(
                #         rf"{self.cam2_path}\{self.pos_z - self.focus_pos}.bmp")
                # if number == 'DA3562103':
                #
                #     Image.fromarray(frame).save(
                #         rf"{self.cam3_path}\{self.pos_z - self.focus_pos}.bmp")
            self.camera_save = 0

        if not self.timestatus:
            # print('计时器状态更新停止')
            # print(self.autofocus_flag)
            if self.autofocus_flag:
                # if number == 'DA3827093':
                if not self.flag_z_is_bottom:
                    pos_z = self.get_z_pos()
                    print('z轴到达',pos_z)
                    # print(self.Zmc.ZAux_Direct_GetIfIdle(0)[1].value)
                    self.z_pos_list.append(pos_z)
                    self.auto_frame_dict[f'{number}'] = frame
                    #     {
                    #         f'{number}':frame,
                    #     }
                    # )
                    if len(self.auto_frame_dict)>=3:
                        self.photo_number += 1
                        print('拍到',self.photo_number)
                        # print(self.flag_z_is_bottom)
                        self.autofocus_queue.put(self.auto_frame_dict)
                        self.auto_frame_dict = {}
                        if self.Zmc.ZAux_Direct_GetIfIdle(0)[1].value==-1:
                            print('tingzhi')
                            self.flag_z_is_bottom = True
                            self.photo_number = 0
                            self.autofocus_queue.put(self.flag_z_is_bottom)

            # if self.status == 'take_sample_pic':
            #     print(number)
            #     if number == 'DA3827093':
            #
            #         Image.fromarray(frame).save(
            #             rf"{self.cam1_path}\{self.pos_z - self.focus_pos}.bmp")
            #     if number == 'DA3562117':
            #
            #         Image.fromarray(frame).save(
            #             rf"{self.cam2_path}\{self.pos_z- self.focus_pos}.bmp")
            #     if number == 'DA3562103':
            #
            #         Image.fromarray(frame).save(
            #             rf"{self.cam3_path}\{self.pos_z - self.focus_pos}.bmp")
# 三个相机显示
        height, width = frame.shape
        q_img = QImage(frame.data, width, height, width, QImage.Format_Grayscale8)
        if number == CAM_BACK:
            # DA3827093 不进行翻转，直接显示
            self.label_9.setPixmap(QPixmap.fromImage(q_img).scaled(width // self._preview_div, height // self._preview_div))
        if number == CAM_FRONT:
            transform = QTransform().scale(-1, 1)
            mirrored_img = q_img.transformed(transform)
            self.label_10.setPixmap(QPixmap.fromImage(mirrored_img).scaled(width // self._preview_div, height // self._preview_div))
        if number == CAM_FOCU:
           self.label_8.setPixmap(QPixmap.fromImage(q_img).scaled(width // self._preview_div, height // self._preview_div))
           cv2.imwrite('frame.jpg',frame)
        #if number == 'DA6630523':
           # self.label_13.setPixmap(QPixmap.fromImage(q_img).scaled(width // self._preview_div, height // self._preview_div))
           # cv2.imwrite('frame.jpg',frame)

    # def camera_get_img(self,frame,number):
    #     if self.img_flag == 'layerscan':
    #         self.layerscan_queue.put((number,frame))

    def receive_img(self):
        index = 0
        scan_up = self.doubleSpinBox_9.value()
        scan_down = self.doubleSpinBox_14.value()
        scan_step = self.doubleSpinBox_13.value()
        while True:
            # try:
            #     item = self.layerscan_queue.get(timeout=1)
            #     if item[0]==CAM_BACK:
            #         index += 1
            #         print(index)
            #         dis=round(scan_up-scan_step*index,4)
            #         frame = item[1]
            #         Image.fromarray(frame).save(rf"{self.full_path}\{dis}.bmp")
            #         index += 1
            #
            # except queue.Empty:
            #     if self.img_flag != 'layerscan':
            #         break
            try:
                # 先取第一条数据（触发超时）
                item = self.layerscan_queue.get(timeout=0.5)
                # 嵌套循环：取出所有可用数据
                while True:
                    if item[0] == CAM_FOCU:
                        index += 1
                        print(index)
                        dis = round(scan_up - scan_step * index, 4)
                        frame = item[1]
                        Image.fromarray(frame).save(rf"{self.full_path}\{dis}.bmp")
                        #index += 1

                    # 检查队列是否为空，空则退出内层循环
                    if self.layerscan_queue.empty():
                        break
                    # 非阻塞取下一条数据
                    item = self.layerscan_queue.get_nowait()
            except queue.Empty:
                # 超时无数据，跳过
                pass
            except Exception as e:
                print(f"处理数据失败：{e}")


    def timestatus_mode(self):
        self.timestatus = not self.timestatus
        self.auto_focus_sample = False

    def closeEvent(self, event):
        """
        重写 closeEvent 方法，隐藏窗口而非关闭
        """
        event.ignore()  # 忽略默认的关闭事件
        self.hide()  # 隐藏窗口
        self.is_showing=False

# 主程序初始化（测试）
if __name__ == '__main__':

    app = QtWidgets.QApplication(sys.argv)
    window = Debug_UI(mode ='test')
    sys.exit(app.exec_())
