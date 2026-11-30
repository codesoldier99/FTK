# -*- coding: utf-8 -*-
"""Scale fixed-geometry Qt Designer UIs to the current screen."""
from __future__ import annotations

from typing import Optional, Tuple

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import QApplication, QWidget


# ftk.ui MainWindow 标称 800x720，但侧栏等控件延伸到约 1380；主可视框为 800x720。
DEFAULT_DESIGN = (800, 720)


def screen_scale(design: Tuple[int, int] = DEFAULT_DESIGN, margin: float = 0.92) -> float:
    app = QApplication.instance()
    if app is None:
        return 1.0
    screen = app.primaryScreen().availableGeometry()
    sx = (screen.width() * margin) / max(design[0], 1)
    sy = (screen.height() * margin) / max(design[1], 1)
    scale = min(sx, sy)
    # 允许放大：小屏笔记本不低于 1.0（若设计本身偏小），大屏可到 2.0
    return float(max(1.0, min(scale, 2.2)))


def _scale_font(widget: QWidget, scale: float) -> None:
    font: QFont = widget.font()
    if font.pointSizeF() > 0:
        font.setPointSizeF(max(8.0, font.pointSizeF() * scale))
        widget.setFont(font)
    elif font.pointSize() > 0:
        font.setPointSize(max(8, int(round(font.pointSize() * scale))))
        widget.setFont(font)


def scale_absolute_tree(root: QWidget, scale: float) -> None:
    """按比例缩放 root 及其「无布局管理」的子树几何（相对父控件）。"""
    if scale == 1.0 or root is None:
        return

    def walk(parent: QWidget) -> None:
        # 直接子控件
        for child in parent.findChildren(QWidget, options=Qt.FindDirectChildrenOnly):
            # 有 layout 的容器：只缩放字体，几何交给 layout
            g = child.geometry()
            if parent.layout() is None:
                child.setGeometry(
                    int(round(g.x() * scale)),
                    int(round(g.y() * scale)),
                    max(1, int(round(g.width() * scale))),
                    max(1, int(round(g.height() * scale))),
                )
            _scale_font(child, scale)
            # 最小/最大尺寸
            if child.minimumWidth() > 0:
                child.setMinimumWidth(max(0, int(round(child.minimumWidth() * scale))))
            if child.minimumHeight() > 0:
                child.setMinimumHeight(max(0, int(round(child.minimumHeight() * scale))))
            if 0 < child.maximumWidth() < 16777215:
                child.setMaximumWidth(max(1, int(round(child.maximumWidth() * scale))))
            if 0 < child.maximumHeight() < 16777215:
                child.setMaximumHeight(max(1, int(round(child.maximumHeight() * scale))))
            walk(child)

    # 根窗口本身
    rw, rh = root.width(), root.height()
    if rw <= 0 or rh <= 0:
        rw, rh = DEFAULT_DESIGN
    new_w, new_h = max(400, int(round(rw * scale))), max(300, int(round(rh * scale)))
    root.resize(new_w, new_h)
    root.setMinimumSize(int(new_w * 0.6), int(new_h * 0.6))
    _scale_font(root, scale)
    walk(root)

    # 居中
    app = QApplication.instance()
    if app is not None:
        screen = app.primaryScreen().availableGeometry()
        root.move(
            screen.x() + max(0, (screen.width() - new_w) // 2),
            screen.y() + max(0, (screen.height() - new_h) // 2),
        )


def adapt_main_window(window: QWidget, design: Tuple[int, int] = DEFAULT_DESIGN) -> float:
    """对主窗口做一次性自适应；返回使用的 scale。

    默认不再锁死窗口尺寸：缩放后清除最大尺寸限制，便于 showMaximized /
    用户拖拽随分辨率变化。可用环境变量 XXP_UI_MAXIMIZE=0 关闭后续最大化。
    """
    scale = screen_scale(design)
    # 先把设计尺寸落到标称值，再统一放大
    window.resize(design[0], design[1])
    frame = getattr(window, "frame", None)
    if isinstance(frame, QWidget):
        frame.setGeometry(0, 0, design[0], design[1])
        frame.setMinimumSize(0, 0)
        frame.setMaximumSize(16777215, 16777215)
    scale_absolute_tree(window, scale)
    # 允许最大化/自由缩放（scale_absolute_tree 可能设了偏紧的 minimum）
    try:
        window.setMaximumSize(16777215, 16777215)
        app = QApplication.instance()
        if app is not None:
            ag = app.primaryScreen().availableGeometry()
            # 最小不低于设计的 70%，但也不锁死到某一固定像素
            window.setMinimumSize(max(960, int(design[0] * 0.75)), max(640, int(design[1] * 0.75)))
            # 若尚未最大化，先放到接近可用区域，便于随后 showMaximized
            if not window.isMaximized():
                window.resize(min(ag.width(), max(window.width(), int(ag.width() * 0.92))),
                              min(ag.height(), max(window.height(), int(ag.height() * 0.92))))
    except Exception:
        pass
    return scale


def adapt_login_window(window: QWidget, design: Tuple[int, int] = (523, 569)) -> float:
    scale = screen_scale(design, margin=0.55)  # 登录窗不必全屏
    scale = max(1.0, min(scale, 1.8))
    window.resize(design[0], design[1])
    scale_absolute_tree(window, scale)
    return scale
