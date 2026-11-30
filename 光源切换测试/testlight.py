import sys
import serial
from PyQt5 import uic
from PyQt5.QtWidgets import QApplication, QWidget, QMessageBox
from PyQt5.QtCore import QTimer


class LightController:
    def __init__(self):
        self.laser = None  # 激光器串口
        self.light_source = None  # 光源控制器串口
        self.init_serial_ports()

    def init_serial_ports(self):
        """初始化串口连接"""
        try:
            # 初始化激光器串口
            self.laser = serial.Serial(
                port='COM5',
                baudrate=9600,
                bytesize=8,
                parity='N',
                stopbits=1,
                timeout=1
            )
            print("激光器串口(COM5)初始化成功")

            # 初始化光源控制器串口
            self.light_source = serial.Serial(
                port='COM6',
                baudrate=19200,
                bytesize=8,
                parity='N',
                stopbits=1,
                timeout=1
            )
            print("光源控制器串口(COM6)初始化成功")

        except serial.SerialException as e:
            QMessageBox.critical(None, "串口错误", f"串口初始化失败: {str(e)}")
            sys.exit(1)

    def calculate_checksum(self, command):
        """计算校验位（校验和）"""
        return sum(command) & 0xFF  # 计算前8位字节的和并取低8位

    def generate_command(self, spinbox_value):
        """根据输入值生成控制命令"""
        # 基础命令前7位
        base_command = [0x53, 0x0A, 0x02, 0x01, 0x00, 0x00, 0x00]

        # 确保输入值在有效范围内
        value = max(0, min(55, spinbox_value))
        eighth_byte = value & 0xFF

        # 构建完整命令
        command = base_command + [eighth_byte]
        checksum = self.calculate_checksum(command)

        # 添加校验位和结束符
        command.append(checksum)
        command.append(0x0D)

        return command

    def set_laser_power(self, mode):
        """设置激光器开关状态"""
        try:
            if mode == 0:  # 开启
                cmd = bytes([0x53, 0x0A, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x5F, 0x0D])
            else:  # 关闭
                cmd = bytes([0x53, 0x0A, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00, 0x5E, 0x0D])

            self.laser.write(cmd)
        except Exception as e:
            QMessageBox.warning(NNone, "控制错误", f"激光器控制失败: {str(e)}")

    def set_laser_power_level(self, power_level):
        """设置激光器功率等级"""
        try:
            command = self.generate_command(power_level)
            print("发送命令:", [hex(byte) for byte in command])
            self.laser.write(bytes(command))
        except Exception as e:
            QMessageBox.warning(None, "控制错误", f"功率设置失败: {str(e)}")

    def light_source_on(self):
        """开启光源控制器"""
        try:
            cmd = bytes([0x01, 0x06, 0x00, 0x01, 0x00, 0x64, 0x00, 0x20, 0x9A])
            self.light_source.write(cmd)
            print("光源开启命令已发送")
        except Exception as e:
            QMessageBox.warning(None, "控制错误", f"光源开启失败: {str(e)}")

    def light_source_off(self):
        """关闭光源控制器"""
        try:
            cmd = bytes([0x01, 0x06, 0x00, 0x01, 0x00, 0x00, 0x00, 0x0A, 0x5A])
            self.light_source.write(cmd)
            print("光源关闭命令已发送")
        except Exception as e:
            QMessageBox.warning(None, "控制错误", f"光源关闭失败: {str(e)}")


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()

        # 加载UI文件
        try:
            uic.loadUi('jiguang.ui', self)
        except FileNotFoundError:
            QMessageBox.critical(None, "错误", "未找到界面文件jiguang.ui")
            sys.exit(1)

        # 初始化控制器
        self.controller = LightController()

        # 连接按钮信号
        self.pushButton_2.clicked.connect(self.on_laser_on)
        self.pushButton_23.clicked.connect(self.on_laser_off)
        self.pushButton_4.clicked.connect(self.on_light_source_on)
        self.pushButton_5.clicked.connect(self.on_light_source_off)
        self.pushButton_6.clicked.connect(self.start_cycle)  # 开始循环
        self.pushButton_7.clicked.connect(self.stop_cycle)  # 停止循环

        # 初始化功率调节控件
        self.doubleSpinBox_15.setRange(0, 55)
        self.doubleSpinBox_15.setDecimals(0)
        self.pushButton_3.clicked.connect(self.on_power_adjust)

        # 初始化循环控制
        self.cycle_timer = QTimer(self)
        self.cycle_timer.timeout.connect(self.cycle_step)
        self.current_cycle_step = 0
        self.cycle_running = False

    def on_laser_on(self):
        """开启激光"""
        self.controller.set_laser_power(0)

    def on_laser_off(self):
        """关闭激光"""
        self.controller.set_laser_power(1)

    def on_power_adjust(self):
        """调整功率"""
        power_level = int(self.doubleSpinBox_15.value())
        self.controller.set_laser_power_level(power_level)

    def on_light_source_on(self):
        """开启光源"""
        self.controller.light_source_on()

    def on_light_source_off(self):
        """关闭光源"""
        self.controller.light_source_off()

    def cycle_step(self):
        """循环控制步骤"""
        if not self.cycle_running:
            return

        if self.current_cycle_step == 0:  # 开启激光
            self.on_laser_on()
            self.cycle_timer.setInterval(1000)  # 1秒后下一步
            self.current_cycle_step = 1
        elif self.current_cycle_step == 1:  # 关闭激光
            self.on_laser_off()
            self.cycle_timer.setInterval(100)  # 0.1秒后下一步
            self.current_cycle_step = 2
        elif self.current_cycle_step == 2:  # 开启光源
            self.on_light_source_on()
            self.cycle_timer.setInterval(500)  # 0.5秒后下一步
            self.current_cycle_step = 3
        elif self.current_cycle_step == 3:  # 关闭光源
            self.on_light_source_off()
            self.cycle_timer.setInterval(100)  # 0.1秒后回到第一步
            self.current_cycle_step = 0

    def start_cycle(self):
        """开始循环"""
        if not self.cycle_running:
            self.cycle_running = True
            self.current_cycle_step = 0
            self.cycle_step()  # 立即执行第一步
            self.cycle_timer.start()

    def stop_cycle(self):
        """停止循环"""
        if self.cycle_running:
            self.cycle_running = False
            self.cycle_timer.stop()
            # 确保所有设备关闭
            self.on_laser_off()
            self.on_light_source_off()


if __name__ == '__main__':
    app = QApplication(sys.argv)
    try:
        window = MainWindow()
        window.show()
        sys.exit(app.exec_())
    except Exception as e:
        QMessageBox.critical(None, "错误", f"程序异常: {str(e)}")
        sys.exit(1)