import struct
import sys
import serial
import time
from PyQt5 import uic
from PyQt5.QtWidgets import QApplication, QDialog
from PyQt5.QtCore import QTimer


def crc16_modbus(data):
    """
    修正后的Modbus CRC16校验（返回双字节，低位在前）
    """
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return bytes([crc & 0xFF, (crc >> 8) & 0xFF])  # 低位在前


def number_to_serial_command(number):
    """
    生成符合协议字节序的串口命令
    """
    head_address = 0x7F
    payload_length = 5  # 固定长度：op_code（1字节）+ 数据（4字节）
    op_code = 0x33

    # 使用小端序生成4字节数据（1000 → 0xE8 0x03 0x00 0x00）
    data = struct.pack('<I', number)  # 注意 '<I' 表示小端序

    # 构建不含CRC的命令部分
    command_without_crc = bytes([head_address, payload_length, op_code]) + data

    # 计算CRC并拼接完整命令
    crc_bytes = crc16_modbus(command_without_crc)
    complete_command = command_without_crc + crc_bytes

    return complete_command

def decimal_to_float_hex_little_endian(number):
    """
    将十进制数转换为 IEEE 754 单精度浮点数格式的 16 进制表示（小端格式，高低位相反）

    参数:
        number (float): 要转换的十进制数

    返回:
        str: 浮点数的 16 进制表示（不含 '0x' 前缀）
        list: 浮点数的字节数组（小端格式）
    """
    # 使用小端格式 '<f' 将数字打包为单精度浮点数（32位）
    packed = struct.pack('<f', number)

    # 将打包的字节转换为十六进制字符串并去掉 '0x' 前缀
    hex_representation = ''.join(f'{byte:02X}' for byte in packed)

    # 以字节数组形式返回（方便查看每个字节）
    byte_array = list(packed)

    return hex_representation, byte_array
def number_to_serial_command_flu(number):
    """
    生成符合协议字节序的串口命令
    """
    head_address = 0x7F
    payload_length = 5  # 固定长度：op_code（1字节）+ 数据（4字节）
    op_code = 0x02
    # 使用小端序生成4字节数据（1000 → 0xE8 0x03 0x00 0x00）
    data = struct.pack('<I', number)  # 注意 '<I' 表示小端序

    # 构建不含CRC的命令部分
    command_without_crc = bytes([head_address, payload_length, op_code]) + data

    # 计算CRC并拼接完整命令
    crc_bytes = crc16_modbus(command_without_crc)
    complete_command = command_without_crc + crc_bytes

    return complete_command
def print_hex_command(command):
    hex_list = ['0x{:02x}'.format(b) for b in command]
    print("Generated Serial Command:", hex_list)


class lightControllor:
    def __init__(self):
        self.light = None
        self.last_command_time = 0  # 记录上次发送命令的时间
        try:
            self.initSerialPort()
        except Exception as e:
            print(f"串口初始化错误: {e}")

    def initSerialPort(self):
        # 初始化串口
        try:
            self.light = serial.Serial(
                port='COM7',  # 串口号，根据实际情况修改
                baudrate=115200,  # 波特率
                bytesize=8,  # 数据位
                parity='N',  # 校验位
                stopbits=1,  # 停止位
                timeout=1  # 超时时间
            )
            print("串口初始化成功")
        except Exception as e:
            print(f"串口初始化失败: {e}")
            # 创建一个空对象用于调试
            self.light = type('DummySerial', (), {'write': lambda self, x: print(f"模拟发送: {x}")})()

    def send_command(self, command):
        """发送命令到串口，增加防抖功能"""
        current_time = time.time()

        # 如果与上次发送命令的时间间隔小于0.5秒，则忽略此次发送
        if current_time - self.last_command_time < 0.5:
            print("命令发送过于频繁，已忽略本次请求")
            return False

        try:
            # 更新上次发送命令的时间
            self.last_command_time = current_time

            # 直接发送命令
            if hasattr(self.light, 'write'):
                self.light.write(command)
                print(f"已发送命令: {[hex(byte) for byte in command]}")
            else:
                print("串口未初始化，无法发送命令")
            return True
        except Exception as e:
            print(f"发送命令错误: {e}")
            return False


# Main UI class
class MainWindow(QDialog):
    def __init__(self):
        super().__init__()

        # 初始化按钮防抖状态
        self.button_enabled = True

        # 按钮防抖计时器
        self.button_timer = QTimer()
        self.button_timer.setSingleShot(True)
        self.button_timer.setInterval(500)  # 500毫秒防抖时间
        self.button_timer.timeout.connect(self.enable_buttons)  # 一次性连接信号

        try:
            # Load the UI from the file
            uic.loadUi('jiguang355.ui', self)
            print("UI加载成功")

            # 创建 lightControllor 的实例
            self.lit = lightControllor()

            # 一次性连接按钮的点击事件，避免重复连接
            self.pushButton.clicked.connect(self.on_pushButton_clicked)
            self.pushButton_2.clicked.connect(self.on_pushButton_2_clicked)
            self.pushButton_3.clicked.connect(self.on_pushButton_3_clicked)  # 新增：连接pushButton_3的点击事件
            self.pushButton_4.clicked.connect(self.on_pushButton_4_clicked)

            # 确保spinBox存在，否则可能会在点击pushButton_3时出错
            if hasattr(self, 'spinBox'):
                # 可以设置spinBox的范围和默认值
                self.spinBox.setRange(0, 10000)  # 根据您的需求设置范围
                self.spinBox.setValue(1000)  # 设置默认值
            else:
                print("警告: UI中未找到spinBox控件")

        except Exception as e:
            print(f"UI初始化错误: {e}")

    def enable_buttons(self):
        """重新启用按钮"""
        self.button_enabled = True
        print("按钮已重新启用")

    def on_pushButton_clicked(self):
        """pushButton按钮点击响应 - 增加防抖功能"""
        print("pushButton 被点击")
        if not self.button_enabled:
            print("按钮处于禁用状态，忽略此次点击")
            return

        self.button_enabled = False
        self.button_timer.start()

        command = bytes([0x7F, 0x05, 0x21, 0x01, 0x00, 0x00, 0x00, 0x28, 0x69])
        self.lit.send_command(command)

    def on_pushButton_2_clicked(self):
        """pushButton2按钮点击响应 - 增加防抖功能"""
        print("pushButton_2 被点击")
        if not self.button_enabled:
            print("按钮处于禁用状态，忽略此次点击")
            return

        self.button_enabled = False
        self.button_timer.start()

        command = bytes([0x7F, 0x05, 0x21, 0x00, 0x00, 0x00, 0x00, 0x29, 0x95])
        self.lit.send_command(command)

    def on_pushButton_3_clicked(self):
        """pushButton3按钮点击响应 - 获取spinBox的值并发送对应的串口命令"""
        print("pushButton_3 被点击")
        if not self.button_enabled:
            print("按钮处于禁用状态，忽略此次点击")
            return

        self.button_enabled = False
        self.button_timer.start()

        try:
            # 获取spinBox的值
            if hasattr(self, 'spinBox'):
                spinbox_value = self.spinBox.value()
                print(f"获取到spinBox的值: {spinbox_value}")

                # 使用数值生成命令
                command = number_to_serial_command(spinbox_value)
                print_hex_command(command)

                # 发送命令
                self.lit.send_command(command)
            else:
                print("错误: 未找到spinBox控件，无法获取数值")
        except Exception as e:
            print(f"生成或发送命令时出错: {e}")

    def on_pushButton_4_clicked(self):
        """pushButton4按钮点击响应 - 获取spinBox_2的值并将其转换为单精度浮点数后发送"""
        print("pushButton_4 被点击")
        if not self.button_enabled:
            print("按钮处于禁用状态，忽略此次点击")
            return

        self.button_enabled = False
        self.button_timer.start()

        try:
            # 获取spinBox_2的值
            if hasattr(self, 'spinBox_2'):
                spinbox_value = float(self.spinBox_2.value())  # 将值转换为浮点数
                print(f"获取到spinBox_2的值: {spinbox_value}")

                # 将浮点数转换为小端格式单精度浮点数字节
                head_address = 0x7F
                payload_length = 5  # 固定长度：op_code（1字节）+ 数据（4字节）
                op_code = 0x02

                # 使用小端格式转换浮点数为4字节
                float_bytes = struct.pack('<f', spinbox_value)  # '<f' 表示小端格式的单精度浮点数

                # 构建不含CRC的命令部分
                command_without_crc = bytes([head_address, payload_length, op_code]) + float_bytes

                # 计算CRC并拼接完整命令
                crc_bytes = crc16_modbus(command_without_crc)
                command = command_without_crc + crc_bytes

                print(f"浮点数 {spinbox_value} -> 小端格式16进制: {float_bytes.hex().upper()}")
                print_hex_command(command)

                # 发送命令
                self.lit.send_command(command)
            else:
                print("错误: 未找到spinBox_2控件，无法获取数值")
        except Exception as e:
            print(f"生成或发送命令时出错: {e}")

if __name__ == '__main__':
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())
