# -*- coding: utf-8 -*-
"""SIL 参数配置页：数据盘 / 模型 / 算法 / 路径 / 数据库，统一读写配置文件。"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from PyQt5.QtCore import pyqtSignal, Qt
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit, QComboBox,
    QGroupBox, QFormLayout, QFileDialog, QMessageBox, QScrollArea, QCheckBox, QDoubleSpinBox,
    QSpinBox, QFrame,
)

try:
    import yaml
except ImportError:
    yaml = None

ROOT = Path(__file__).resolve().parents[1]
USER_CFG = ROOT / "configs" / "sil_user.yaml"
BASE_CFG = ROOT / "configs" / "system.sil.yaml"


def _read_yaml(path: Path) -> Dict[str, Any]:
    if not path.exists() or yaml is None:
        return {}
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def _write_yaml(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if yaml is None:
        # minimal dump
        lines = []
        for k, v in data.items():
            lines.append(f"{k}: {v}")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def load_merged_settings() -> Dict[str, Any]:
    base = _read_yaml(BASE_CFG)
    user = _read_yaml(USER_CFG)
    # shallow+paths merge
    out = dict(base)
    out.update({k: v for k, v in user.items() if k not in ("paths", "model", "database")})
    out["paths"] = {**(base.get("paths") or {}), **(user.get("paths") or {})}
    out["model"] = {**(base.get("model") or {}), **(user.get("model") or {})}
    out["database"] = {**(base.get("database") or {}), **(user.get("database") or {})}
    # env overrides win
    if os.environ.get("XXP_OFFLINE_IMAGE_ROOT"):
        out.setdefault("paths", {})["offline_image_root"] = os.environ["XXP_OFFLINE_IMAGE_ROOT"]
    if os.environ.get("XXP_MODEL_PATH"):
        out.setdefault("model", {})["path"] = os.environ["XXP_MODEL_PATH"]
    if os.environ.get("XXP_ALGO"):
        out["algo"] = os.environ["XXP_ALGO"]
    if os.environ.get("XXP_RESULT_ROOT"):
        out.setdefault("paths", {})["result_root"] = os.environ["XXP_RESULT_ROOT"]
    if os.environ.get("XXP_MODEL_CONF"):
        out.setdefault("model", {})["conf"] = float(os.environ["XXP_MODEL_CONF"])
    return out


def apply_settings_to_environ(cfg: Dict[str, Any]) -> None:
    paths = cfg.get("paths") or {}
    model = cfg.get("model") or {}
    db = cfg.get("database") or {}
    if cfg.get("algo"):
        os.environ["XXP_ALGO"] = str(cfg["algo"])
    if paths.get("offline_image_root"):
        os.environ["XXP_OFFLINE_IMAGE_ROOT"] = str(paths["offline_image_root"])
    if paths.get("result_root"):
        p = Path(paths["result_root"])
        if not p.is_absolute():
            p = ROOT / p
        os.environ["XXP_RESULT_ROOT"] = str(p)
    if model.get("path"):
        os.environ["XXP_MODEL_PATH"] = str(model["path"])
    if model.get("key"):
        os.environ["XXP_MODEL_KEY"] = str(model["key"])
    if model.get("conf") is not None:
        os.environ["XXP_MODEL_CONF"] = str(model["conf"])
    if model.get("imgsz") is not None:
        os.environ["XXP_MODEL_IMGSZ"] = str(model["imgsz"])
    os.environ["XXP_FAIL_CLOSED"] = "1" if cfg.get("fail_closed", True) else "0"
    if str(cfg.get("algo", "")).lower() in ("aoi_v31", "aoi", "v31"):
        os.environ["XXP_ALGO"] = "aoi_v31"
        os.environ["XXP_STAGE2"] = "1"
    model_cfg = cfg.get("model") or {}
    if model_cfg.get("path") and "v31" in str(model_cfg.get("path")).lower():
        os.environ["AOI_DET_WEIGHTS"] = str(model_cfg["path"])
    s2 = (cfg.get("stage2") or {})
    if s2.get("weights"):
        os.environ["AOI_S2_WEIGHTS"] = str(s2["weights"])
    if s2.get("thr") is not None:
        os.environ["AOI_S2_THR"] = str(s2["thr"])
        os.environ["XXP_STAGE2_THR"] = str(s2["thr"])
    if s2.get("auto_ng") is not None:
        os.environ["AOI_S2_AUTO_NG"] = str(s2["auto_ng"])
    if s2.get("review_lo") is not None:
        os.environ["AOI_S2_REVIEW_LO"] = str(s2["review_lo"])
    if model_cfg.get("conf") is not None:
        os.environ["AOI_DET_CONF"] = str(model_cfg["conf"])
    if db.get("host"):
        os.environ["XXP_DB_HOST"] = str(db["host"])
    if db.get("port"):
        os.environ["XXP_DB_PORT"] = str(db["port"])
    if db.get("user"):
        os.environ["XXP_DB_USER"] = str(db["user"])
    if db.get("password"):
        os.environ["XXP_DB_PASSWORD"] = str(db["password"])
    if db.get("database"):
        os.environ["XXP_DB_NAME"] = str(db["database"])
    if db.get("backend"):
        os.environ["XXP_DB_BACKEND"] = str(db["backend"])


class SilSettingsPage(QWidget):
    """分类参数配置界面。"""

    settings_applied = pyqtSignal(dict)

    def __init__(
        self,
        parent=None,
        on_apply: Optional[Callable[[dict], None]] = None,
        on_back: Optional[Callable[[], None]] = None,
    ):
        super().__init__(parent)
        self._on_apply = on_apply
        self._on_back = on_back
        self._build()
        self.reload_from_disk()

    def _build(self) -> None:
        try:
            from .ui_polish import settings_page_stylesheet, ACCENT
            self.setStyleSheet(settings_page_stylesheet())
        except Exception:
            ACCENT = "#0E7C66"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)

        # 顶栏：标题 + 返回（随时可退出配置页）
        top = QHBoxLayout()
        title = QLabel("参数配置")
        title.setStyleSheet(
            f'font: 18pt "Microsoft YaHei UI"; font-weight: 700; color: {ACCENT};'
        )
        top.addWidget(title, 0, Qt.AlignVCenter)
        top.addStretch(1)
        self.btn_back = QPushButton("← 返回主界面")
        self.btn_back.setCursor(Qt.PointingHandCursor)
        self.btn_back.setStyleSheet(
            "QPushButton{background:#FFFFFF;border:1px solid #C9D4DC;border-radius:8px;"
            "padding:8px 16px;font:11pt 'Microsoft YaHei UI';}"
            "QPushButton:hover{background:#E8EEF1;}"
        )
        self.btn_back.clicked.connect(self._back)
        top.addWidget(self.btn_back, 0, Qt.AlignVCenter)
        outer.addLayout(top)

        tip = QLabel("修改后点「应用并保存」。也可随时点右上角返回主界面，无需强制保存。")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#5A6A75; font: 10pt 'Microsoft YaHei UI'; padding: 2px 0 8px 0;")
        outer.addWidget(tip)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setSpacing(10)

        # —— 数据 ——
        g_data = QGroupBox("1. 数据盘 / 离线图像")
        f_data = QFormLayout(g_data)
        self.ed_tray = QLineEdit()
        row = QHBoxLayout()
        row.addWidget(self.ed_tray, 1)
        b = QPushButton("浏览…")
        b.clicked.connect(self._browse_tray)
        row.addWidget(b)
        self.cb_tray_preset = QComboBox()
        tray_presets = [
            ("【演示】9.29 复核批次", str(ROOT / "sil_data" / "demo_batches" / "batch_929_20260929")),
            ("【演示】9.21 焦面批次", str(ROOT / "sil_data" / "demo_batches" / "batch_921_20260921")),
            ("fixtures 合成演示", str(ROOT / "sil_data" / "fixtures")),
            ("9.21 原始焦面(仅参考)", r"D:\foctek_aoi_work\9.21焦面标注\焦面"),
            ("E: 9-29-右半边ok", r"E:\9-29-右半边ok"),
            ("E: 9-21-最后一列ok", r"E:\9-21-最后一列ok"),
        ]
        self.cb_tray_preset.clear()
        self.cb_tray_preset.addItem("", "")
        for label, path in tray_presets:
            if Path(path).exists():
                self.cb_tray_preset.addItem(label, path)
        self.cb_tray_preset.currentIndexChanged.connect(
            lambda _i: self.ed_tray.setText(self.cb_tray_preset.currentData() or "")
        )
        f_data.addRow("批次预设", self.cb_tray_preset)
        f_data.addRow("原图目录", row)
        lay.addWidget(g_data)

        # —— 模型 ——
        g_model = QGroupBox("2. 检测模型")
        f_model = QFormLayout(g_model)
        self.ed_model = QLineEdit()
        rowm = QHBoxLayout()
        rowm.addWidget(self.ed_model, 1)
        bm = QPushButton("浏览…")
        bm.clicked.connect(self._browse_model)
        rowm.addWidget(bm)
        self.cb_model_preset = QComboBox()
        for mp in [
            r"D:\光学表面瑕疵检测_runs\yolo11m_defect_v31_tile\weights\best.pt",
            r"d:\foctek_aoi_work\runs\detect\rA_yolo26s_det_ok148\weights\best.pt",
            r"d:\foctek_aoi_work\runs\detect\rG_spot4_okneg\weights\best.pt",
            r"d:\foctek_aoi_work\runs\detect\rF_ok_othertrays\weights\best.pt",
        ]:
            if Path(mp).exists():
                self.cb_model_preset.addItem(mp)
        self.cb_model_preset.currentTextChanged.connect(lambda t: self.ed_model.setText(t) if t else None)
        self.sp_conf = QDoubleSpinBox()
        self.sp_conf.setRange(0.01, 0.99)
        self.sp_conf.setSingleStep(0.05)
        self.sp_conf.setValue(0.25)
        self.sp_imgsz = QSpinBox()
        self.sp_imgsz.setRange(320, 2048)
        self.sp_imgsz.setSingleStep(64)
        self.sp_imgsz.setValue(1280)
        f_model.addRow("预设权重", self.cb_model_preset)
        f_model.addRow("模型路径", rowm)
        f_model.addRow("置信度 conf", self.sp_conf)
        f_model.addRow("推理尺寸 imgsz", self.sp_imgsz)
        lay.addWidget(g_model)

        # —— 算法 ——
        g_algo = QGroupBox("3. 算法 / 运行模式")
        f_algo = QFormLayout(g_algo)
        self.cb_algo = QComboBox()
        self.cb_algo.addItems(["aoi_v31", "yolo_sil", "mock", "yolo"])
        self.ck_fail = QCheckBox("模型未加载时 fail-closed（判 NG）")
        self.ck_fail.setChecked(True)
        f_algo.addRow("算法后端", self.cb_algo)
        f_algo.addRow(self.ck_fail)
        self.sp_s2_thr = QDoubleSpinBox(); self.sp_s2_thr.setRange(0.05, 0.99); self.sp_s2_thr.setSingleStep(0.05); self.sp_s2_thr.setValue(0.80)
        self.sp_auto_ng = QDoubleSpinBox(); self.sp_auto_ng.setRange(0.05, 0.99); self.sp_auto_ng.setSingleStep(0.05); self.sp_auto_ng.setValue(0.95)
        self.sp_review_lo = QDoubleSpinBox(); self.sp_review_lo.setRange(0.05, 0.99); self.sp_review_lo.setSingleStep(0.05); self.sp_review_lo.setValue(0.70)
        self.ed_s2 = QLineEdit(); self.ed_s2.setText(r"D:\foctek_aoi_work\stage2_review_20261103\weights\best.pt")
        f_algo.addRow("stage2 权重", self.ed_s2)
        f_algo.addRow("stage2 keep thr (d)", self.sp_s2_thr)
        f_algo.addRow("双阈值 autoNG", self.sp_auto_ng)
        f_algo.addRow("双阈值 review低", self.sp_review_lo)
        tip = QLabel("图例: 红=autoNG / 橙=keep / 黄=filtered / 青=ROI；脏污不等于瑕疵")
        tip.setStyleSheet("color:#0E7C66; font: 9pt 'Microsoft YaHei UI';")
        f_algo.addRow(tip)
        lay.addWidget(g_algo)

        # —— 路径 ——
        g_path = QGroupBox("4. 结果路径")
        f_path = QFormLayout(g_path)
        self.ed_result = QLineEdit()
        rowr = QHBoxLayout()
        rowr.addWidget(self.ed_result, 1)
        br = QPushButton("浏览…")
        br.clicked.connect(self._browse_result)
        rowr.addWidget(br)
        f_path.addRow("结果目录", rowr)
        lay.addWidget(g_path)

        # —— 数据库 ——
        g_db = QGroupBox("5. 数据库")
        f_db = QFormLayout(g_db)
        self.cb_db = QComboBox()
        self.cb_db.addItems(["auto", "sqlite", "mysql"])
        self.ed_db_host = QLineEdit("127.0.0.1")
        self.sp_db_port = QSpinBox()
        self.sp_db_port.setRange(1, 65535)
        self.sp_db_port.setValue(3307)
        self.ed_db_user = QLineEdit("xxp")
        self.ed_db_pass = QLineEdit("xxp_sil")
        self.ed_db_name = QLineEdit("xxp")
        f_db.addRow("后端", self.cb_db)
        f_db.addRow("Host", self.ed_db_host)
        f_db.addRow("Port", self.sp_db_port)
        f_db.addRow("User", self.ed_db_user)
        f_db.addRow("Password", self.ed_db_pass)
        f_db.addRow("Database", self.ed_db_name)
        lay.addWidget(g_db)

        # buttons
        btn_row = QHBoxLayout()
        self.btn_reload = QPushButton("从文件重新加载")
        self.btn_apply = QPushButton("应用并保存")
        self.btn_apply.setCursor(Qt.PointingHandCursor)
        self.btn_apply.setStyleSheet(
            "QPushButton{background:#0E7C66;color:white;font:12pt 'Microsoft YaHei UI';"
            "padding:10px 20px;border-radius:8px;border:none;}"
            "QPushButton:hover{background:#0A5F4F;}"
        )
        self.btn_exit = QPushButton("退出配置")
        self.btn_exit.setCursor(Qt.PointingHandCursor)
        self.btn_exit.setStyleSheet(
            "QPushButton{background:#FFFFFF;border:1px solid #C9D4DC;border-radius:8px;"
            "padding:10px 18px;font:11pt 'Microsoft YaHei UI';}"
            "QPushButton:hover{background:#E8EEF1;}"
        )
        self.btn_reload.clicked.connect(self.reload_from_disk)
        self.btn_apply.clicked.connect(self.apply_and_save)
        self.btn_exit.clicked.connect(self._back)
        btn_row.addWidget(self.btn_reload)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_exit)
        btn_row.addWidget(self.btn_apply)
        lay.addLayout(btn_row)
        lay.addStretch(1)

        scroll.setWidget(body)
        outer.addWidget(scroll)

    def _back(self) -> None:
        if self._on_back:
            try:
                self._on_back()
                return
            except Exception:
                pass
        # 兜底：切到 stacked 第 0 页
        w = self.window()
        sw = getattr(w, "stackedWidget_2", None) if w is not None else None
        if sw is not None:
            sw.setCurrentIndex(0)

    def _browse_tray(self):
        folder = QFileDialog.getExistingDirectory(self, "选择数据盘", self.ed_tray.text() or "E:/")
        if folder:
            self.ed_tray.setText(folder)

    def _browse_model(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择模型", self.ed_model.text() or r"d:\foctek_aoi_work\runs\detect",
            "YOLO (*.pt *.engine);;All (*.*)",
        )
        if path:
            self.ed_model.setText(path)

    def _browse_result(self):
        folder = QFileDialog.getExistingDirectory(self, "选择结果目录", self.ed_result.text() or str(ROOT / "sil_data"))
        if folder:
            self.ed_result.setText(folder)

    def reload_from_disk(self):
        cfg = load_merged_settings()
        paths = cfg.get("paths") or {}
        model = cfg.get("model") or {}
        db = cfg.get("database") or {}
        tray_default = str(paths.get("offline_image_root") or os.environ.get("XXP_OFFLINE_IMAGE_ROOT") or "")
        if not tray_default:
            tray_default = str(ROOT / "sil_data" / "demo_batches" / "batch_929_20260929")
        self.ed_tray.setText(tray_default)
        # 自动勾选匹配的批次预设（默认 9.29）
        try:
            matched = False
            for i in range(self.cb_tray_preset.count()):
                data = self.cb_tray_preset.itemData(i) or ""
                if data and str(Path(data).resolve()).lower() == str(Path(tray_default).resolve()).lower():
                    self.cb_tray_preset.setCurrentIndex(i)
                    matched = True
                    break
            if not matched:
                # 路径包含 929 / batch_929 时强制选演示 9.29
                low = tray_default.replace("\\", "/").lower()
                if "batch_929" in low or "9.29" in low or "9-29" in low:
                    for i in range(self.cb_tray_preset.count()):
                        if "9.29" in (self.cb_tray_preset.itemText(i) or ""):
                            self.cb_tray_preset.setCurrentIndex(i)
                            if self.cb_tray_preset.currentData():
                                self.ed_tray.setText(self.cb_tray_preset.currentData())
                            break
        except Exception as _e_preset:
            print(f"[SIL settings] preset select: {_e_preset}")
        self.ed_model.setText(str(model.get("path") or os.environ.get("XXP_MODEL_PATH") or ""))
        self.ed_result.setText(str(paths.get("result_root") or "sil_data/results"))
        stage2 = cfg.get("stage2") or {}
        if hasattr(self, "ed_s2") and stage2.get("weights"):
            self.ed_s2.setText(str(stage2.get("weights")))
        if hasattr(self, "sp_s2_thr") and stage2.get("thr") is not None:
            self.sp_s2_thr.setValue(float(stage2.get("thr")))
        if hasattr(self, "sp_auto_ng") and stage2.get("auto_ng") is not None:
            self.sp_auto_ng.setValue(float(stage2.get("auto_ng")))
        if hasattr(self, "sp_review_lo") and stage2.get("review_lo") is not None:
            self.sp_review_lo.setValue(float(stage2.get("review_lo")))
        algo = str(cfg.get("algo") or "aoi_v31")
        i = self.cb_algo.findText(algo)
        if i >= 0:
            self.cb_algo.setCurrentIndex(i)
        self.ck_fail.setChecked(bool(cfg.get("fail_closed", True)))
        try:
            self.sp_conf.setValue(float(model.get("conf", 0.25)))
        except Exception:
            self.sp_conf.setValue(0.25)
        try:
            self.sp_imgsz.setValue(int(model.get("imgsz", 1280)))
        except Exception:
            self.sp_imgsz.setValue(1280)
        bi = self.cb_db.findText(str(db.get("backend") or "auto"))
        if bi >= 0:
            self.cb_db.setCurrentIndex(bi)
        self.ed_db_host.setText(str(db.get("host") or "127.0.0.1"))
        try:
            self.sp_db_port.setValue(int(db.get("port") or 3307))
        except Exception:
            pass
        self.ed_db_user.setText(str(db.get("user") or "xxp"))
        self.ed_db_pass.setText(str(db.get("password") or "xxp_sil"))
        self.ed_db_name.setText(str(db.get("database") or "xxp"))

    def collect(self) -> Dict[str, Any]:
        return {
            "mode": "sil",
            "algo": self.cb_algo.currentText(),
            "fail_closed": self.ck_fail.isChecked(),
            "paths": {
                "offline_image_root": self.ed_tray.text().strip(),
                "result_root": self.ed_result.text().strip() or "sil_data/results",
            },
            "stage2": {
                "weights": self.ed_s2.text().strip() if hasattr(self, "ed_s2") else r"D:\foctek_aoi_work\stage2_review_20261103\weights\best.pt",
                "thr": float(self.sp_s2_thr.value()) if hasattr(self, "sp_s2_thr") else 0.8,
                "auto_ng": float(self.sp_auto_ng.value()) if hasattr(self, "sp_auto_ng") else 0.95,
                "review_lo": float(self.sp_review_lo.value()) if hasattr(self, "sp_review_lo") else 0.7,
            },
            "model": {
                "key": "old",
                "path": self.ed_model.text().strip(),
                "conf": float(self.sp_conf.value()),
                "imgsz": int(self.sp_imgsz.value()),
            },
            "database": {
                "backend": self.cb_db.currentText(),
                "host": self.ed_db_host.text().strip(),
                "port": int(self.sp_db_port.value()),
                "user": self.ed_db_user.text().strip(),
                "password": self.ed_db_pass.text(),
                "database": self.ed_db_name.text().strip(),
            },
        }

    def apply_and_save(self):
        cfg = self.collect()
        tray = cfg["paths"]["offline_image_root"]
        model = cfg["model"]["path"]
        if tray and not Path(tray).exists():
            QMessageBox.warning(self, "配置", f"数据盘目录不存在：\n{tray}")
            return
        if model and not Path(model).exists():
            QMessageBox.warning(self, "配置", f"模型文件不存在：\n{model}")
            return
        try:
            _write_yaml(USER_CFG, cfg)
            apply_settings_to_environ(cfg)
            self.settings_applied.emit(cfg)
            if self._on_apply:
                self._on_apply(cfg)
            # 轻提示后自动返回主界面（不再模态堵死）
            try:
                from .NotificationManager import notification_manager
                notification_manager.show_notification(f"参数已保存：{USER_CFG.name}")
            except Exception:
                QMessageBox.information(self, "配置", f"已保存并应用：\n{USER_CFG}")
            self._back()
        except Exception as e:
            QMessageBox.critical(self, "配置失败", str(e))
