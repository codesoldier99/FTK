import sys
import numpy as np
from PyQt5.QtCore import (Qt, pyqtSignal, QPoint, QPropertyAnimation,
                          QEasingCurve, QRectF, QEvent)
from PyQt5.QtGui import (QPixmap, QImage, QPainter, QColor, QFont,
                         QLinearGradient, QBrush, QPalette, QMouseEvent, QTransform)
from PyQt5.QtWidgets import (QApplication, QMainWindow, QGraphicsView, QGraphicsScene,
                             QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
                             QSizePolicy, QFrame, QStackedLayout, QScrollBar)


class ImageViewer(QGraphicsView):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setup_ui()
        self.fullscreen_window = None
        self._host_window = None

    def setup_ui(self):
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QGraphicsView.NoFrame)
        self.scene = QGraphicsScene(self)
        self.setScene(self.scene)
        self.setStyleSheet("background: #1E1E1E; border-radius: 8px;")

    def display_image(self, source):
        pixmap = self.create_pixmap(source)
        if pixmap.isNull():
            return

        if hasattr(self, 'image_item'):
            self.image_item.setPixmap(pixmap)
        else:
            self.image_item = self.scene.addPixmap(pixmap)
        self.fit_view()

    def create_pixmap(self, source):
        if isinstance(source, str):
            return QPixmap(source)
        elif isinstance(source, np.ndarray):
            return self.numpy_to_pixmap(source)
        return QPixmap()

    def numpy_to_pixmap(self, arr):
        height, width = arr.shape[0], arr.shape[1]
        if arr.ndim == 2:
            return QPixmap.fromImage(QImage(arr.data, width, height, width, QImage.Format_Grayscale8))
        elif arr.ndim == 3:
            channels = arr.shape[2]
            fmt = QImage.Format_RGB888 if channels == 3 else QImage.Format_RGBA8888
            return QPixmap.fromImage(QImage(arr.data, width, height, width * channels, fmt).rgbSwapped())
        return QPixmap()

    def fit_view(self):
        if hasattr(self, 'image_item'):
            self.fitInView(self.image_item, Qt.KeepAspectRatio)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_view()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.show_fullscreen()
        super().mousePressEvent(event)

    def show_fullscreen(self):
        if not hasattr(self, 'image_item'):
            return
        # Close any previous fullscreen first
        if self.fullscreen_window is not None:
            try:
                self.fullscreen_window.close()
            except Exception:
                pass
            self.fullscreen_window = None
        host = self.window()
        self._host_window = host
        self.fullscreen_window = FullscreenViewer(self.image_item.pixmap(), parent=host)
        self.fullscreen_window.closed.connect(self.handle_fullscreen_close)
        self.fullscreen_window.showFullScreen()
        self.fullscreen_window.raise_()
        self.fullscreen_window.activateWindow()

    def handle_fullscreen_close(self):
        self.fullscreen_window = None
        host = self._host_window or self.window()
        if host is not None:
            try:
                host.show()
                host.raise_()
                host.activateWindow()
            except Exception:
                pass


class FullscreenViewer(QMainWindow):
    closed = pyqtSignal()

    def __init__(self, pixmap, parent=None):
        super().__init__(parent)
        self.pixmap = pixmap
        self._parent_ref = parent
        self.setup_ui()
        self.setup_animations()
        self.adjust_initial_zoom()

    def setup_ui(self):
        # Keep a normal top-level fullscreen window (NOT translucent frameless
        # with an opaque mask on top — that previously blocked the close button).
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.setStyleSheet("background-color: #111111;")
        self.setWindowTitle("瑕疵原图预览 — Esc / 关闭 返回")

        main_widget = QWidget(self)
        self.setCentralWidget(main_widget)
        root = QVBoxLayout(main_widget)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top bar always visible / clickable
        bar = QWidget(main_widget)
        bar.setFixedHeight(56)
        bar.setStyleSheet("background-color: rgba(30,30,30,0.95);")
        bar_lay = QHBoxLayout(bar)
        bar_lay.setContentsMargins(16, 8, 16, 8)
        tip = QLabel("滚轮缩放 · 拖拽平移 · Esc 或点「关闭」返回检测主界面")
        tip.setStyleSheet("color: rgba(255,255,255,0.85); font: 12pt 'Microsoft YaHei UI';")
        self.zoom_label = QLabel("100%")
        self.zoom_label.setStyleSheet(
            "color: rgba(255,255,255,0.9); font: 500 14px 'Segoe UI';"
            "padding: 4px 12px; background-color: rgba(0,0,0,0.35); border-radius: 4px;"
        )
        self.close_btn = QPushButton("关闭 / 返回")
        self.close_btn.setCursor(Qt.PointingHandCursor)
        self.close_btn.setMinimumHeight(36)
        self.close_btn.setMinimumWidth(120)
        self.close_btn.clicked.connect(self.close)
        self.close_btn.setStyleSheet(
            "QPushButton{background:#C0392B;color:white;border:none;border-radius:8px;"
            "font: bold 12pt 'Microsoft YaHei UI'; padding: 6px 14px;}"
            "QPushButton:hover{background:#E74C3C;}"
        )
        bar_lay.addWidget(tip, 1)
        bar_lay.addWidget(self.zoom_label, 0)
        bar_lay.addWidget(self.close_btn, 0)
        root.addWidget(bar)

        self.view = GraphicsView()
        self.view.setScene(QGraphicsScene(self))
        self.image_item = self.view.scene().addPixmap(self.pixmap)
        self.image_item.setTransformationMode(Qt.SmoothTransformation)
        self.view.zoom_updated.connect(self.handle_zoom_updated)
        root.addWidget(self.view, 1)

        # Keep legacy names used by animations
        self.toolbar = bar
        self.content_widget = main_widget

    def setup_animations(self):
        self.zoom_animation = QPropertyAnimation(self.zoom_label, b"windowOpacity")
        self.zoom_animation.setDuration(1200)
        self.zoom_animation.setStartValue(1.0)
        self.zoom_animation.setEndValue(0.0)
        self.zoom_animation.setEasingCurve(QEasingCurve.OutCubic)

    def adjust_initial_zoom(self):
        scale = 0.8
        center = self.view.mapToScene(self.view.rect().center())
        self.view.apply_zoom(scale, center)
        self.handle_zoom_updated(self.view.scale_factor)

    def handle_zoom_updated(self, factor):
        self.zoom_label.setText(f"{factor * 100:.1f}%")
        self.zoom_label.setWindowOpacity(1.0)
        self.zoom_animation.start()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Escape, Qt.Key_Backspace, Qt.Key_Q):
            self.close()
            return
        super().keyPressEvent(event)

    def mouseDoubleClickEvent(self, event):
        # Double-click empty area also closes
        self.close()

    def closeEvent(self, event):
        self.closed.emit()
        parent = self._parent_ref
        super().closeEvent(event)
        if parent is not None:
            try:
                parent.show()
                parent.raise_()
                parent.activateWindow()
            except Exception:
                pass


class GraphicsView(QGraphicsView):
    zoom_updated = pyqtSignal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setup_ui()
        self.scale_factor = 1.0
        self.last_mouse_pos = None
        self.setTransformationAnchor(QGraphicsView.NoAnchor)

    def setup_ui(self):
        self.setRenderHints(QPainter.Antialiasing |
                            QPainter.SmoothPixmapTransform |
                            QPainter.TextAntialiasing)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QGraphicsView.NoFrame)
        self.setStyleSheet("background: #111111;")
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)

    def wheelEvent(self, event):
        mouse_pos = event.pos()
        scene_pos = self.mapToScene(mouse_pos)
        zoom_factor = 1.25 if event.angleDelta().y() > 0 else 0.8
        self.apply_zoom(zoom_factor, scene_pos)

    def apply_zoom(self, factor, center):
        old_transform = self.transform()
        new_transform = QTransform()
        new_transform.translate(center.x(), center.y())
        new_transform.scale(factor, factor)
        new_transform.translate(-center.x(), -center.y())
        new_transform = new_transform * old_transform
        self.setTransform(new_transform)
        self.scale_factor *= factor
        self.zoom_updated.emit(self.scale_factor)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.last_mouse_pos = event.pos()
            self.setCursor(Qt.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.last_mouse_pos:
            delta = event.pos() - self.last_mouse_pos
            self.last_mouse_pos = event.pos()
            h_bar = self.horizontalScrollBar()
            v_bar = self.verticalScrollBar()
            h_bar.setValue(h_bar.value() - delta.x())
            v_bar.setValue(v_bar.value() - delta.y())
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.last_mouse_pos = None
            self.setCursor(Qt.ArrowCursor)
        super().mouseReleaseEvent(event)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setup_ui()

    def setup_ui(self):
        self.setWindowTitle("Professional Image Viewer")
        self.setGeometry(100, 100, 1024, 768)
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        layout = QVBoxLayout(central_widget)
        layout.setContentsMargins(20, 20, 20, 20)
        self.viewer = ImageViewer()
        layout.addWidget(self.viewer)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    font = QFont("Segoe UI", 10)
    app.setFont(font)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())
