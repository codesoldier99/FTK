import sys
import serial
from PyQt5 import uic
from PyQt5.QtWidgets import QApplication, QWidget

class lightControllor:
    def __init__(self):
        self.light = None
        self.initSerialPort()

    def initSerialPort(self):
        # Initialize serial port
        self.light = serial.Serial(
            port='COM6',  # Serial port, adjust based on your system
            baudrate=9600,  # Baudrate
            bytesize=8,  # Data bits
            parity='N',  # Parity bit
            stopbits=1,  # Stop bit
            timeout=1  # Timeout
        )

    def calculate_checksum(self, command):
        """计算校验位（校验和）"""
        return sum(command) & 0xFF  # 计算前 8 位字节的和并取低 8 位

    def generate_command(self, spinbox_value):
        """根据 doubleSpinBox_15 的值生成命令"""
        # 原始命令前 8 位
        base_command = [0x53, 0x0A, 0x02, 0x01, 0x00, 0x00, 0x00]

        # 将 spinbox_value 转换为 8 位字节（此处假设是整数）
        eighth_byte = spinbox_value & 0xFF  # 获取低 8 位

        # 添加第 8 位到命令中
        command = base_command + [eighth_byte]

        # 计算校验位（第 9 位）
        checksum = self.calculate_checksum(command)

        # 将校验位和最后一位（0x0D）添加到命令中
        command.append(checksum)
        command.append(0x0D)

        return command
    def laserpower(self, mode):
        if mode == 0:
            hex_command = bytes([0x53, 0x0A, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x5F, 0x0D])
        else:
            hex_command = bytes([0x53, 0x0A, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00, 0x5E, 0x0D])
        self.light.write(hex_command)

    def laserpower1(self, spinbox_value):
        """根据 spinbox_value 发送命令"""
        command = self.generate_command(spinbox_value)
        print("Generated Command:", [hex(byte) for byte in command])  # 打印生成的命令（以十六进制表示）
        # 发送命令到串口
        self.light.write(bytes(command))
# Main UI class
class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        # Load the UI from the file
        uic.loadUi('jiguang.ui', self)

        # Create an instance of lightControllor
        self.lit = lightControllor()

        # Connect the buttons to the respective methods
        self.pushButton_2.clicked.connect(self.on_pushButton_2_clicked)
        self.pushButton_23.clicked.connect(self.on_pushButton_23_clicked)

    def on_pushButton_2_clicked(self):
        self.lit.laserpower(0)

    def on_pushButton_23_clicked(self):
        self.lit.laserpower(1)

        # 设置 spinbox 数值范围
        self.doubleSpinBox_15.setRange(0, 55)  # 设置数值范围为 0 到 55
        self.doubleSpinBox_15.setDecimals(0)  # 禁用小数位

        # 连接按钮的点击事件
        self.pushButton_3.clicked.connect(self.on_pushButton_3_clicked)


    def on_pushButton_3_clicked(self):
        # 获取 spinbox 的值并转换为整数
        spinbox_value = int(self.doubleSpinBox_15.value())  # 获取并转换为整数
        self.lit.laserpower1(spinbox_value)  # 传递 spinbox_value 给 laserpower 方法


if __name__ == '__main__':
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())
