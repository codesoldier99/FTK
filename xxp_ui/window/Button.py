import sys
from PyQt5.QtWidgets import QApplication, QFrame, QWidget, QVBoxLayout, QGridLayout, QPushButton
from PyQt5.QtCore import Qt, QSize
from PyQt5.QtGui import QColor, QPalette

# Industrial dark-shell hole palette (aligned with ui_polish)
_HOLE = {
    "pass": ("#22C55E", "#166534", "#041016"),       # OK green
    "fail": ("#EF4444", "#7F1D1D", "#FFFFFF"),       # NG red
    "pending": ("#3A4658", "#2A3648", "#E8EEF5"),    # waiting slate
    "unscanned": ("#1E293B", "#0F172A", "#64748B"),  # darker = not in this batch
    "skip": ("#1E293B", "#0F172A", "#64748B"),
}


def arrangeButtons(frames, buttons):
    button_num = 0
    for i in range(3):
        for frame_index in range(2):
            for row in range(6):
                frames[frame_index].layout().addWidget(buttons[button_num], row, i * 2)
                button_num += 1
        for frame_index in reversed(range(2)):
            for row in reversed(range(6)):
                frames[frame_index].layout().addWidget(buttons[button_num], row, i * 2 + 1)
                button_num += 1
    for i in range(3):
        for frame_index in range(2):
            for row in range(6):
                frames[frame_index + 2].layout().addWidget(buttons[button_num], row, i * 2)
                button_num += 1
        for frame_index in reversed(range(2)):
            for row in reversed(range(6)):
                frames[frame_index + 2].layout().addWidget(buttons[button_num], row, i * 2 + 1)
                button_num += 1


class SingleButton(QPushButton):
    def __init__(self, win, sample_id, status="pending", parent=None, size=30, name="detect"):
        super().__init__(parent)
        self.sample_id = sample_id
        self.status = status
        self.size = size
        self.win = win
        self.setFixedSize(size, size)
        self.setObjectName(f"{name}_{sample_id}")
        self.setStyleSheet(self.get_style_sheet(status))
        self.setText(str(sample_id))
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(f"孔位 {sample_id} · 待检")
        self.setEnabled(False)
        self.clicked.connect(lambda: win.XXPResShowBtnClick())

    def get_style_sheet(self, status):
        color, pressed_color, fg = _HOLE.get(status, _HOLE["pending"])
        # Digits scale with circle diameter (3-digit ids need ~0.38*size)
        fs = max(9, min(22, int(round(self.size * 0.40))))
        rad = max(6, self.size // 2)
        if status in ("unscanned", "skip"):
            border = "#475569"
            border_w = "1px dashed"
        elif status == "pending":
            border = "#1E2A3C"
            border_w = "1px solid"
        else:
            border = "#0B1220"
            border_w = "1px solid"
        return f"""
            QPushButton {{
                background-color: {color};
                border: {border_w} {border};
                border-radius: {rad}px;
                padding: 0px;
                color: {fg};
                font-size: {fs}px;
                font-weight: 700;
                font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
            }}
            QPushButton:hover {{
                background-color: {pressed_color};
                border: 1px solid #0EA5A0;
            }}
            QPushButton:disabled {{
                color: {fg};
            }}
        """

    def set_style_sheet(self, status):
        self.status = status
        self.setStyleSheet(self.get_style_sheet(status))
        tip = {
            "pass": "合格 OK · 点击预览",
            "fail": "不合格 NG · 点击预览",
            "pending": "待检",
            "unscanned": "未扫描（本批无此孔位）",
            "skip": "跳过",
        }.get(status, status)
        self.setToolTip(f"孔位 {self.sample_id} · {tip}")


class Buttons(QWidget):
    def __init__(self, win, parent=None, size=20, button_name="detect"):
        super().__init__(parent)
        self.buttons = [SingleButton(win, str(i + 1), size=size, name=button_name) for i in range(144)]
        self.size = size
        self.window = win
        self.initUI()

    def initUI(self):
        main_frame = QFrame(self)
        main_frame.setObjectName("xxpTrayInner")
        main_frame.setStyleSheet(
            "QFrame#xxpTrayInner{border: 1px solid #2A3648; border-radius: 10px; background: transparent;}"
        )
        main_layout = QVBoxLayout()
        main_layout.setContentsMargins(1, 1, 1, 1)
        main_layout.setSpacing(0)
        main_layout.addWidget(main_frame)
        self.setLayout(main_layout)

        grid_layout = QGridLayout()
        grid_layout.setContentsMargins(2, 2, 2, 2)
        grid_layout.setSpacing(1)
        main_frame.setLayout(grid_layout)

        frames = []
        for i in range(2):
            for j in range(2):
                frame = QFrame(main_frame)
                frame.setStyleSheet("QFrame{border: none; background: transparent;}")
                sub_layout = QGridLayout(frame)
                sub_layout.setSpacing(1)
                sub_layout.setContentsMargins(0, 0, 0, 0)
                frame.setLayout(sub_layout)
                grid_layout.addWidget(frame, j, i)
                frames.append(frame)

        grid_layout.setRowStretch(0, 1)
        grid_layout.setRowStretch(1, 1)
        grid_layout.setColumnStretch(0, 1)
        grid_layout.setColumnStretch(1, 1)
        arrangeButtons(frames, self.buttons)

    def apply_fit_size(self, size: int) -> None:
        """Resize all 144 hole buttons to fill most of each tray cell."""
        # Allow larger circles so 12x12 fills the navy well (was hard-capped ~34/48).
        size = int(max(12, min(72, size)))
        self.size = size
        for button in self.buttons:
            button.size = size
            button.setFixedSize(size, size)
            # CRITICAL: keep current status (was resetting to pending before)
            status = getattr(button, "status", "pending") or "pending"
            button.set_style_sheet(status)
        try:
            main_frame = self.layout().itemAt(0).widget()
            grid = main_frame.layout()
            if grid is not None:
                grid.setContentsMargins(1, 1, 1, 1)
                grid.setSpacing(1)
            for i in range(grid.count()):
                fr = grid.itemAt(i).widget()
                if fr is None:
                    continue
                lay = fr.layout()
                if lay is not None:
                    # Tight gap so circles dominate the cell, still not touching.
                    lay.setSpacing(max(0, min(3, size // 20)))
                    lay.setContentsMargins(0, 0, 0, 0)
        except Exception:
            pass

    def changeButtonType(self, sample_id, status):
        button = self.buttons[int(sample_id) - 1]
        button.set_style_sheet(status)
        if status in ("pending", "unscanned", "skip"):
            button.setEnabled(False)
        else:
            button.setEnabled(True)

    def changeAllButtonType(self, status):
        for i, button in enumerate(self.buttons):
            st = status[i]
            button.set_style_sheet(st)
            if st in ("pending", "unscanned", "skip"):
                button.setEnabled(False)
            else:
                button.setEnabled(True)

    def set_button_result_data(self, sample_id, result_image_path, defections=None):
        if 1 <= sample_id <= 144:
            self.buttons[sample_id - 1].set_result_data(result_image_path, defections)


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        main_frame = QFrame(self)
        main_layout = QVBoxLayout()
        main_layout.addWidget(main_frame)
        Button = Buttons(main_frame, 36)
        Button.changeButtonType(20, "fail")
        self.setLayout(main_layout)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())
