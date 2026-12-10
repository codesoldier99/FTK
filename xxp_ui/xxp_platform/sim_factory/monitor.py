# -*- coding: utf-8 -*-
"""孪生设备监视 + 故障注入面板（和工厂 Debug 窗口同一进程，直接读写 SimWorld）。"""
from __future__ import annotations

import os

from PyQt5.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt5.QtGui import QColor, QFont, QPainter, QPen
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
                             QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from xxp_platform.sim_factory.world import CAM_BACK, CAM_FOCU, CAM_FRONT, CAM_KIND, SimWorld


class TrayMap(QWidget):
    def __init__(self, world: SimWorld, parent=None):
        super().__init__(parent)
        self.world = world
        self.setMinimumSize(360, 360)

    def paintEvent(self, _):
        w = self.world
        snap = self._snap
        holes = w.hole_centers()
        xs = [h[0] for h in holes]
        ys = [h[1] for h in holes]
        pad = 6.0
        x0, x1, y0, y1 = min(xs) - pad, max(xs) + pad, min(ys) - pad, max(ys) + pad
        W, H = self.width(), self.height()
        s = min(W / (x1 - x0), H / (y1 - y0))

        def P(x, y):
            return QPointF((x - x0) * s, H - (y - y0) * s)

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(28, 31, 36))
        r = 2.0 * s
        cap = snap.get("captured", {})
        for i, (hx, hy) in enumerate(holes, 1):
            got = cap.get(i, [])
            col = QColor(60, 66, 76) if not got else (QColor(70, 160, 90) if len(got) >= 2 else QColor(200, 170, 60))
            if snap.get("hole") == i:
                col = QColor(80, 150, 240)
            p.setPen(QPen(QColor(110, 118, 130), 1))
            p.setBrush(col)
            p.drawEllipse(P(hx, hy), r, r)
            if s > 6:
                p.setPen(QColor(220, 220, 220))
                _f = QFont("Microsoft YaHei")
                _f.setPixelSize(max(6, int(r * 0.9)))      # 按像素定字号：随孔圈大小缩放，不随 DPI 变
                p.setFont(_f)
                p.drawText(QRectF(P(hx, hy).x() - r, P(hx, hy).y() - r, 2 * r, 2 * r), Qt.AlignCenter, str(i))
        c = P(snap.get("x_mm", 0.0), snap.get("y_mm", 0.0))
        p.setPen(QPen(QColor(255, 80, 80), 2))
        p.drawLine(QPointF(c.x() - 10, c.y()), QPointF(c.x() + 10, c.y()))
        p.drawLine(QPointF(c.x(), c.y() - 10), QPointF(c.x(), c.y() + 10))
        p.end()

    _snap: dict = {}


class TwinMonitor(QWidget):
    def __init__(self, world: SimWorld, debug_ui=None):
        super().__init__()
        self.world = world
        self.debug_ui = debug_ui
        self.setWindowTitle("工厂孪生 · 设备仿真监视 / 故障注入")
        self.setStyleSheet("QWidget{font-family:'Microsoft YaHei';font-size:12px} QGroupBox{font-weight:bold}")
        root = QHBoxLayout(self)
        left = QVBoxLayout()
        root.addLayout(left, 3)

        g = QGroupBox("载物台 XY（Galil 10.0.0.100）")
        f = QFormLayout(g)
        self.lb_x, self.lb_y, self.lb_hole, self.lb_gvars = QLabel(), QLabel(), QLabel(), QLabel()
        f.addRow("X", self.lb_x)
        f.addRow("Y", self.lb_y)
        f.addRow("当前孔位", self.lb_hole)
        f.addRow("控制器变量", self.lb_gvars)
        left.addWidget(g)

        g = QGroupBox("Z 轴 / IO（ZMC 192.168.0.11）")
        f = QFormLayout(g)
        self.lb_z, self.lb_io, self.lb_trig = QLabel(), QLabel(), QLabel()
        f.addRow("Z", self.lb_z)
        f.addRow("输出口", self.lb_io)
        f.addRow("最近触发", self.lb_trig)
        left.addWidget(g)

        g = QGroupBox("相机（海康 MVS，Line0 硬触发）")
        v = QVBoxLayout(g)
        self.tb = QTableWidget(3, 8)
        self.tb.setHorizontalHeaderLabels(["相机", "序列号", "曝光 us", "参考曝光", "触发", "帧数", "丢触发", "平均灰度"])
        self.tb.verticalHeader().setVisible(False)
        self.tb.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tb.setMinimumHeight(110)
        v.addWidget(self.tb)
        left.addWidget(g)

        g = QGroupBox("光源（串口 COM3）")
        h = QHBoxLayout(g)
        self.lb_light = QLabel()
        h.addWidget(self.lb_light)
        left.addWidget(g)

        g = QGroupBox("故障注入（立即生效）")
        grid = QGridLayout(g)
        t = world.cfg["tray"]
        self.sp_dx = self._spin(-3, 3, 0.01, t["offset_mm"][0], " mm")
        self.sp_dy = self._spin(-3, 3, 0.01, t["offset_mm"][1], " mm")
        self.sp_jit = self._spin(0, 1, 0.005, t.get("hole_jitter_mm", 0.0), " mm")
        self.sp_dz = self._spin(-0.5, 0.5, 0.005, world.cfg["focus_table"].get("true_offset_mm", 0.0), " mm")
        self.sp_ts = self._spin(0.01, 10, 0.05, world.time_scale, " ×")
        self.sp_drop = self._spin(0, 1, 0.01, world.cfg["camera"].get("drop_prob", 0.0), "")
        self.cb_light = QCheckBox("光源故障（不亮）")
        self.cmb_cam = QComboBox()
        self.cmb_cam.addItems(["相机全部在线", "焦后掉线", "焦前掉线", "焦面掉线"])
        ms = world.cfg["camera"].get("mount_shift_px") or {}
        self.sp_bx = self._spin(-150, 150, 1, (ms.get(CAM_BACK) or [0, 0])[0], " px")
        self.sp_by = self._spin(-150, 150, 1, (ms.get(CAM_BACK) or [0, 0])[1], " px")
        self.sp_fx = self._spin(-150, 150, 1, (ms.get(CAM_FRONT) or [0, 0])[0], " px")
        self.sp_fy = self._spin(-150, 150, 1, (ms.get(CAM_FRONT) or [0, 0])[1], " px")
        for sp in (self.sp_bx, self.sp_by, self.sp_fx, self.sp_fy):
            sp.setDecimals(0)
        rows = [("托盘整体偏移 X", self.sp_dx), ("托盘整体偏移 Y", self.sp_dy), ("每孔随机偏差 σ", self.sp_jit),
                ("实际焦面 − 焦面表", self.sp_dz), ("时间倍率（物理时长 ×）", self.sp_ts), ("丢帧概率", self.sp_drop),
                ("焦后相机安装偏移 X", self.sp_bx), ("焦后相机安装偏移 Y", self.sp_by),
                ("焦前相机安装偏移 X", self.sp_fx), ("焦前相机安装偏移 Y", self.sp_fy)]
        for i, (name, wdg) in enumerate(rows):
            grid.addWidget(QLabel(name), i, 0)
            grid.addWidget(wdg, i, 1)
            wdg.valueChanged.connect(self._apply)
        grid.addWidget(self.cb_light, len(rows), 0)
        grid.addWidget(self.cmb_cam, len(rows), 1)
        self.cb_light.stateChanged.connect(self._apply)
        self.cmb_cam.currentIndexChanged.connect(self._apply)
        btn = QPushButton("打开工厂 Debug 窗口")
        btn.clicked.connect(self._show_debug)
        grid.addWidget(btn, len(rows) + 1, 0, 1, 2)
        left.addWidget(g)

        self.lb_log = QLabel(f"仿真日志：{world.log_dir}")
        self.lb_log.setWordWrap(True)
        self.lb_log.setTextInteractionFlags(Qt.TextSelectableByMouse)
        left.addWidget(self.lb_log)

        right = QVBoxLayout()
        right.addWidget(QLabel("托盘（蓝 = 当前孔，黄 = 已拍一面，绿 = 两面都拍了，红十字 = 相机光轴）"))
        self.map = TrayMap(world)
        right.addWidget(self.map, 1)
        root.addLayout(right, 4)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(200)
        self.resize(1100, 720)
        self.refresh()

    @staticmethod
    def _spin(lo, hi, step, val, suffix):
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(3)
        s.setSingleStep(step)
        s.setValue(float(val))
        s.setSuffix(suffix)
        return s

    def _show_debug(self):
        if self.debug_ui is not None:
            self.debug_ui.show()
            self.debug_ui.raise_()

    def _apply(self, *_):
        w = self.world
        w.cfg["tray"]["offset_mm"] = [self.sp_dx.value(), self.sp_dy.value()]
        w.cfg["tray"]["hole_jitter_mm"] = self.sp_jit.value()
        w.cfg["focus_table"]["true_offset_mm"] = self.sp_dz.value()
        w.time_scale = self.sp_ts.value()
        w.cfg["camera"]["drop_prob"] = self.sp_drop.value()
        w.cfg["light"]["fault"] = self.cb_light.isChecked()
        w.cfg["camera"]["mount_shift_px"] = {CAM_BACK: [self.sp_bx.value(), self.sp_by.value()],
                                              CAM_FRONT: [self.sp_fx.value(), self.sp_fy.value()]}
        idx = self.cmb_cam.currentIndex()
        w.cfg["camera"]["offline"] = [] if idx == 0 else [[CAM_BACK, CAM_FRONT, CAM_FOCU][idx - 1]]
        w.log_event("twin", "fault_injection",
                    f"偏移=({self.sp_dx.value():.3f},{self.sp_dy.value():.3f}) σ={self.sp_jit.value():.3f} "
                    f"dz={self.sp_dz.value():.3f} 时间倍率={w.time_scale} 丢帧={self.sp_drop.value():.2f} "
                    f"光源故障={self.cb_light.isChecked()} 掉线={w.cfg['camera']['offline']}")

    def refresh(self):
        s = self.world.snapshot()
        mv = lambda b: "<b style='color:#e07020'>运动中</b>" if b else "停止"
        self.lb_x.setText(f"{s['x_mm']:+.4f} mm　（TPA {s['x_counts']}）　{mv(s['x_moving'])}")
        self.lb_y.setText(f"{s['y_mm']:+.4f} mm　（TPB {s['y_counts']}）　{mv(s['y_moving'])}")
        self.lb_hole.setText("视野内无元件" if s["hole"] is None else
                             f"第 {s['hole']} 孔　偏离 ({s['hole_dx_mm']:+.3f}, {s['hole_dy_mm']:+.3f}) mm")
        gv = s["galil_vars"]
        self.lb_gvars.setText(" ".join(f"{k}={v:g}" for k, v in sorted(gv.items())) +
                              ("" if s["galil_connected"] else "　<b style='color:red'>未连接</b>"))
        self.lb_z.setText(f"{s['z_mm']:.4f} mm　速度 {s['z_speed_units_s']:.0f} um/s　{mv(s['z_moving'])}" +
                          ("" if s["zmc_connected"] else "　<b style='color:red'>未连接</b>"))
        self.lb_io.setText(" ".join(f"OP{k}={v}" for k, v in sorted(s["outputs"].items())) +
                           f"　触发次数 {s['trigger_count']}")
        lt = s["last_trigger"]
        if lt:
            where = "视野内无元件" if lt["hole"] is None else f"孔 {lt['hole']} {'上' if lt['surface'] == 1 else '下'}表面"
            self.lb_trig.setText(f"#{lt['tid']} {where}　X {lt['x_mm']:+.3f} Y {lt['y_mm']:+.3f} Z {lt['z_mm']:.4f}　"
                                 f"偏差 dx {lt['dx_mm']:+.3f} dy {lt['dy_mm']:+.3f} dz {lt['dz_mm']:+.4f} mm　"
                                 f"出图相机 {len(lt['cameras'])}/3")
        for r, sn in enumerate([CAM_BACK, CAM_FRONT, CAM_FOCU]):
            c = s["cameras"].get(sn, {})
            off = sn in (self.world.cfg["camera"].get("offline") or [])
            vals = [CAM_KIND[sn], sn, f"{c.get('exposure_us', 0):.0f}",
                    "-" if c.get("ref_exposure_us") is None else f"{c['ref_exposure_us']:.0f}",
                    "掉线" if off else ("硬触发" if c.get("trigger_mode") else "连续"),
                    str(c.get("frames", 0)), str(c.get("overruns", 0) + c.get("dropped", 0)),
                    f"{c.get('last_mean', 0):.1f}"]
            for k, val in enumerate(vals):
                self.tb.setItem(r, k, QTableWidgetItem(val))
        L = s["lights"]
        fault = self.world.cfg["light"].get("fault")
        self.lb_light.setText(f"15° 环光：{'开' if L.get('light15') else '关'}　　60° 环光：{'开' if L.get('light60') else '关'}"
                              + ("　　<b style='color:red'>故障注入：不亮</b>" if fault else ""))
        self.map._snap = s
        self.map.update()


def maybe_show_monitor(world: SimWorld, debug_ui=None):
    if os.environ.get("XXP_TWIN_MONITOR", "1") == "0":
        return None
    m = TwinMonitor(world, debug_ui)
    m.show()
    return m
