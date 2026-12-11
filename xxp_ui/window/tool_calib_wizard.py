# -*- coding: utf-8 -*-
"""配准标定向导（2026-12-10，管理员）。

    python -m window.tool_calib_wizard [--folder 原图目录]

换相机、拧过转接口、重新调焦之后，焦后 / 焦前相机到焦面相机的单应矩阵（H1 / H3）要重新标定，
否则三焦面融合会错位。向导分四步：
  1 准备   ：说明要拍什么（一个纹理丰富的样品，三台相机各一张；或直接用最近一盘的原图）
  2 选图   ：选孔位，自动找到 焦后 / 焦面 / 焦前 三张图
  3 计算检查：两种方法
             · 边缘精修（默认，生产片可用）：从当前矩阵出发，用元件边缘的梯度图做 ECC 精细对齐（仿射）；
             · 特征点（标定片）：SIFT + RANSAC，与原标定脚本 image_registration_CUDA1 相同，只适用于三台相机
               都能看清同一纹理的标定片（生产片三台相机对焦在不同深度，看到的颗粒不同，特征点基本配不上）。
             验证：在多个孔上比较侧相机变换后与焦面相机的几何误差（外圆圆心距离 + 平边方向差，px，越小越好），新 vs 旧。
  4 保存   ：每台相机单独判断，只替换确实变好的那台；备份旧文件 → 写入 → 提醒开盘自检
原图约定：与 融合结果/pre_fusion_images 相同（焦前已水平翻转），矩阵把它们变换到焦面坐标。
"""
from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QSpinBox, QStackedWidget, QTextBrowser,
                             QVBoxLayout, QWidget)

from window import theme as T
from window import tool_common as C
from window.tool_exposure import read_gray

sys.path.insert(0, str(C.ROOT / "Algorithm" / "Regis_Fusion"))

MIN_INLIERS = 40
MAX_CORNER_SHIFT_WARN = 30.0
MIN_FRAC_OK = 0.75                # 至少 75% 的验证孔不变差（几何误差不增加 2 px 以上），新矩阵才算稳定      # 新旧矩阵把画面四角映射的位置差 > 30 px：变化很大，确认是否真的动过相机


def hpath() -> Path:
    from homography_loader import homography_config_path
    return Path(homography_config_path())


def load_current() -> Tuple[Optional[np.ndarray], Optional[np.ndarray], dict]:
    try:
        d = json.loads(hpath().read_text(encoding="utf-8"))
        return np.array(d["H1_to_ref"], float), np.array(d["H3_to_ref"], float), d
    except Exception:
        return None, None, {}


def estimate(src: np.ndarray, ref: np.ndarray) -> dict:
    """src → ref 的单应矩阵（SIFT 5000 + FLANN 0.7 + RANSAC 10，与原标定脚本一致；强制 CPU）。"""
    import image_registration_CUDA1 as IR
    IR.use_gpu = False
    s = cv2.resize(src, None, fx=0.5, fy=0.5) if max(src.shape) > 3000 else src
    r = cv2.resize(ref, None, fx=0.5, fy=0.5) if max(ref.shape) > 3000 else ref
    k = src.shape[1] / s.shape[1]
    kps, des = IR.detect_features([s, r])
    if des[0] is None or des[1] is None:
        raise ValueError("图里没有找到特征点（纹理太少）")
    m = IR.match_features(des[0], des[1])
    H, mask, inl = IR.compute_homography(kps[0], kps[1], m)
    if H is None:
        raise ValueError(f"匹配失败（{len(m)} 对匹配）")
    if k != 1:
        S = np.diag([k, k, 1.0])
        H = S @ H @ np.linalg.inv(S)
    return {"H": H / H[2, 2], "matches": len(m), "inliers": int(inl)}


def decompose(H: np.ndarray) -> dict:
    a, b, c, d = H[0, 0], H[0, 1], H[1, 0], H[1, 1]
    return {"rot": float(np.degrees(np.arctan2(c, a))), "scale": float(abs(a * d - b * c) ** 0.5),
            "tx": float(H[0, 2]), "ty": float(H[1, 2])}


def corner_shift(H_new: np.ndarray, H_old: Optional[np.ndarray], shape) -> Optional[float]:
    if H_old is None:
        return None
    h, w = shape[:2]
    pts = np.float32([[0, 0], [w, 0], [w, h], [0, h], [w / 2, h / 2]]).reshape(-1, 1, 2)
    a = cv2.perspectiveTransform(pts, H_new)
    b = cv2.perspectiveTransform(pts, np.asarray(H_old, float))
    return float(np.linalg.norm(a - b, axis=2).max())


def ncc(a: np.ndarray, b: np.ndarray, valid: np.ndarray) -> float:
    x = a[valid].astype(np.float32); y = b[valid].astype(np.float32)
    if x.size < 100:
        return float("nan")
    x -= x.mean(); y -= y.mean()
    return float((x * y).sum() / (np.sqrt((x * x).sum() * (y * y).sum()) + 1e-9))


def align_score(src: np.ndarray, ref: np.ndarray, H: np.ndarray) -> float:
    """变换后与焦面的相关系数（在高通后的图上比，避免亮度差影响）。缩小一半算，快。"""
    s = cv2.resize(src, None, fx=0.5, fy=0.5); r = cv2.resize(ref, None, fx=0.5, fy=0.5)
    S = np.diag([0.5, 0.5, 1.0]); Hs = S @ np.asarray(H, float) @ np.linalg.inv(S)
    w = cv2.warpPerspective(s, Hs, (r.shape[1], r.shape[0]))
    valid = cv2.warpPerspective(np.full_like(s, 255), Hs, (r.shape[1], r.shape[0])) > 0
    hp = lambda g: cv2.GaussianBlur(g.astype(np.float32), (0, 0), 1.5) - cv2.GaussianBlur(g.astype(np.float32), (0, 0), 8)
    return ncc(hp(w), hp(r), valid)


def _grad(g: np.ndarray, k: float) -> np.ndarray:
    g = cv2.resize(g, None, fx=k, fy=k, interpolation=cv2.INTER_AREA).astype(np.float32)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3); gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    m = cv2.GaussianBlur(np.sqrt(gx * gx + gy * gy), (0, 0), 2.0)
    return m / (float(m.max()) + 1e-6)


def refine_ecc(src: np.ndarray, ref: np.ndarray, H0: np.ndarray, k: float = 0.25) -> dict:
    """从 H0 出发，在边缘梯度图上做 ECC 仿射精修（不依赖共同纹理，只要元件边缘清楚）。"""
    a, b = _grad(src, k), _grad(ref, k)
    S = np.diag([k, k, 1.0])
    Hs = S @ np.asarray(H0, float) @ np.linalg.inv(S)
    # findTransformECC(模板=焦面, 输入=侧相机) 求的 W 把“焦面坐标”映射到“侧相机坐标”（与 H 方向相反）
    Wi = np.linalg.inv(Hs)
    W = (Wi / Wi[2, 2])[:2].astype(np.float32)
    cc, W = cv2.findTransformECC(b, a, W, cv2.MOTION_AFFINE,
                                 (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-6), None, 5)
    H = np.linalg.inv(S) @ np.linalg.inv(np.vstack([W, [0, 0, 1]])) @ S
    return {"H": H / H[2, 2], "cc": float(cc)}


def _geom():
    import Regis_Fusion_lixian as RF
    return RF.detect_geometry_robust


def geo_error(src: np.ndarray, ref_geo: dict, H: Optional[np.ndarray], shape) -> float:
    """侧相机图按 H 变换后与焦面相机的几何误差（px）：元件外圆圆心距离，加上平边方向差在元件边缘上造成的位移
    （角度差 × 半径）。圆本身看不出旋转，所以要加平边方向；平边没检出时只算圆心。"""
    if H is None:
        return float("nan")
    w = cv2.warpPerspective(src, np.asarray(H, float), (shape[1], shape[0]))
    g = _geom()(w)
    if not g or g.get("reason"):
        return float("nan")
    d = float(np.hypot(g["center"][0] - ref_geo["center"][0], g["center"][1] - ref_geo["center"][1]))
    if g.get("flat_ok") and ref_geo.get("flat_ok") and g.get("phi_deg") is not None and ref_geo.get("phi_deg") is not None:
        da = np.radians(abs((float(g["phi_deg"]) - float(ref_geo["phi_deg"]) + 180.0) % 360.0 - 180.0))
        d += da * float(ref_geo.get("radius", 980))
    return d


def judge_camera(rows: List[dict], key: str) -> Tuple[str, float, float]:
    """(good / unstable / same / worse / bad, 旧中位数, 新中位数)：
    新矩阵的几何误差中位数比旧的小 2 px 以上，且至少 MIN_FRAC_OK 的验证孔不变差，才算变好。
    （单个孔的平边检测偶尔会跳，所以不要求每个孔都变好。）"""
    old = np.array([r[f"{key}_old"] for r in rows], float); new = np.array([r[f"{key}_new"] for r in rows], float)
    ok = ~np.isnan(new)
    if ok.sum() < max(2, len(rows) // 2):
        return "bad", float(np.nanmedian(old)) if np.isfinite(old).any() else float("nan"), float("nan")
    mo = float(np.nanmedian(old)) if np.isfinite(old).any() else float("inf")
    mn = float(np.nanmedian(new))
    both = ok & ~np.isnan(old)
    frac = float(np.mean(new[both] <= old[both] + 2.0)) if both.any() else 1.0
    if mn < mo - 2.0 and frac >= MIN_FRAC_OK:
        return "good", mo, mn
    if mn < mo - 2.0:
        return "unstable", mo, mn                # 中位数变好，但个别孔明显变差：不可信
    return ("same" if mn <= mo + 2.0 else "worse"), mo, mn


def overlay(src: np.ndarray, ref: np.ndarray, H: np.ndarray, size=900) -> np.ndarray:
    w = cv2.warpPerspective(src, H, (ref.shape[1], ref.shape[0]))
    k = size / max(ref.shape)
    a = cv2.resize(ref, None, fx=k, fy=k); b = cv2.resize(w, None, fx=k, fy=k)
    return np.dstack([a, b, a // 2])        # RGB：红紫=焦面，绿=变换后；对齐处为灰白


def save_new(H1: np.ndarray, H3: np.ndarray, note: str) -> Tuple[Path, Optional[Path]]:
    p = hpath()
    bak = None
    if p.exists():
        bak = p.with_name(f"{p.stem}.bak_{time.strftime('%Y%m%d_%H%M%S')}{p.suffix}")
        shutil.copy2(p, bak)
    d = {"H1_to_ref": np.asarray(H1).tolist(), "H3_to_ref": np.asarray(H3).tolist(),
         "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
         "description": f"配准标定向导：{note}"}
    p.write_text(json.dumps(d, ensure_ascii=False, indent=4), encoding="utf-8")
    return p, bak


class Worker(QThread):
    done = pyqtSignal(object)
    prog = pyqtSignal(str)

    def __init__(self, folder: Path, pos: int, surface: int, check_pos: List[int], method: str = "ecc"):
        super().__init__()
        self.folder, self.pos, self.surface, self.check_pos, self.method = folder, pos, surface, check_pos, method

    def _imgs(self, pos):
        fs = {c: self.folder / f"pos{pos}_surface{self.surface}_{c}.jpg" for c in C.CAMS}
        if not all(f.exists() for f in fs.values()):
            return None
        return {c: read_gray(f) for c, f in fs.items()}

    def run(self):
        try:
            im = self._imgs(self.pos)
            if im is None:
                raise ValueError(f"孔位 {self.pos} 缺少三台相机的图")
            H1o, H3o, _ = load_current()
            if self.method == "ecc" and (H1o is None or H3o is None):
                raise ValueError("边缘精修需要从当前矩阵出发，但没有找到当前矩阵文件；请用“特征点（标定片）”方法")
            res = {"pos": self.pos, "shape": im["焦面"].shape, "method": self.method}
            for key, cam, Ho in (("H1", "焦后", H1o), ("H3", "焦前", H3o)):
                self.prog.emit(f"计算 {cam} → 焦面…")
                try:
                    e = refine_ecc(im[cam], im["焦面"], Ho) if self.method == "ecc" else estimate(im[cam], im["焦面"])
                except (cv2.error, ValueError) as ex:
                    e = {"H": None, "error": str(ex).splitlines()[0][:120]}
                if e.get("H") is not None:
                    e.update(decompose(e["H"]))
                    if "inliers" in e and (e["inliers"] < MIN_INLIERS or abs(e["scale"] - 1) > 0.05):
                        e = {"H": None, "error": f"特征点不可靠（内点 {e['inliers']}/{e['matches']}，缩放 {e['scale']:.3f}）；"
                                                 "生产片三台相机看到的纹理不同，请用标定片或改用“边缘精修”"}
                if e.get("H") is not None:
                    e["shift"] = corner_shift(e["H"], Ho, im["焦面"].shape)
                    e["overlay"] = overlay(im[cam], im["焦面"], e["H"])
                else:
                    e["shift"] = None; e["overlay"] = None
                e["overlay_old"] = overlay(im[cam], im["焦面"], Ho) if Ho is not None else None
                res[key] = e
            rows = []
            for p in [self.pos] + self.check_pos:
                self.prog.emit(f"在孔位 {p} 上验证…")
                g = self._imgs(p)
                if g is None:
                    continue
                geo = _geom()(g["焦面"])
                if not geo or geo.get("reason"):
                    continue
                r = {"pos": p}
                for key, cam, Ho in (("H1", "焦后", H1o), ("H3", "焦前", H3o)):
                    r[f"{key}_new"] = geo_error(g[cam], geo, res[key]["H"], g["焦面"].shape)
                    r[f"{key}_old"] = geo_error(g[cam], geo, Ho, g["焦面"].shape)
                rows.append(r)
            res["check"] = rows
            for key in ("H1", "H3"):
                res[key]["verdict"] = judge_camera(rows, key) if rows and res[key]["H"] is not None else ("bad", float("nan"), float("nan"))
            self.done.emit(res)
        except Exception as e:  # noqa: BLE001
            self.done.emit(e)


class CalibWizard(C.ToolWindow):
    STEPS = ["1 准备", "2 选图", "3 计算与检查", "4 保存"]

    def __init__(self, folder: Optional[str] = None):
        super().__init__("配准标定向导", "换相机、拧过转接口、重新调焦后，重新算焦后 / 焦前相机到焦面相机的变换矩阵。"
                         "保存前会和当前矩阵比较、在多个孔上验证；旧文件自动备份，随时可以恢复。",
                         design=(1300, 880))
        self.folder0 = folder
        self.res = None
        h = QHBoxLayout()
        self.step_lbs = []
        for s in self.STEPS:
            lb = QLabel(s); lb.setAlignment(Qt.AlignCenter); lb.setMinimumHeight(34)
            self.step_lbs.append(lb); h.addWidget(lb, 1)
        self.body.addLayout(h)
        self.stack = QStackedWidget(); self.body.addWidget(self.stack, 1)
        self.stack.addWidget(self._page_prepare())
        self.stack.addWidget(self._page_pick())
        self.stack.addWidget(self._page_check())
        self.stack.addWidget(self._page_save())
        h = QHBoxLayout(); h.addStretch(1)
        self.btn_back = C.button("上一步", lambda: self.go(-1), "arrow-left")
        self.btn_next = C.button("下一步", lambda: self.go(1), "arrow-right", primary=True)
        h.addWidget(self.btn_back); h.addWidget(self.btn_next)
        self.body.addLayout(h)
        self.go(0)

    # ---------------- pages
    def _page_prepare(self):
        w = QTextBrowser()
        H1, H3, d = load_current()
        cur = "（没有找到当前矩阵文件）"
        if H1 is not None:
            a, b = decompose(H1), decompose(H3)
            cur = (f"当前矩阵：{hpath()}<br>标定时间 {d.get('timestamp', '未知')}；"
                   f"焦后 旋转 {a['rot']:.2f}° 缩放 {a['scale']:.4f}；焦前 旋转 {b['rot']:.2f}° 缩放 {b['scale']:.4f}")
        w.setHtml(f"""
<h3>什么时候需要重新标定</h3>
<ul><li>换了相机、镜头或转接口，或者拧过转接口（用“相机对中助手”调过之后一定要重标）</li>
<li>检测结果图出现重影、边缘发虚，开盘自检提示“配准”异常</li></ul>
<h3>准备</h3>
<ol><li>托盘上放好样品，正常扫一盘（或者只扫几个孔）。原图会保存在本盘结果目录的 <b>融合结果/pre_fusion_images</b>。</li>
<li>选一个<b>元件边缘完整、干净</b>的孔位做标定；再选 4–6 个分散的孔位做验证（越多越可靠）。</li>
<li>方法：<b>边缘精修</b>（默认）从当前矩阵出发微调，生产片就能用，适合拧过转接口后的小幅调整；
<b>特征点</b>需要三台相机都看得清同一图案的标定片（换相机等大改动时用）。</li>
<li>标定只用软件，不动设备。保存前旧矩阵自动备份，有问题可以恢复。</li></ol>
<p style='color:{T.TEXT_MUTED}'>{cur}</p>""")
        return w

    def _page_pick(self):
        w = QWidget(); v = QVBoxLayout(w)
        h = QHBoxLayout(); h.addWidget(QLabel("原图文件夹"))
        default = self.folder0 or C.remember("calib/folder", default="")
        if not default:
            ts = C.find_trays(C.default_results_root())
            if ts:
                default = str(ts[-1].path / "融合结果" / "pre_fusion_images")
        self.ed = QLineEdit(default); h.addWidget(self.ed, 1)
        h.addWidget(C.button("选择…", self._pick, "folder-open"))
        v.addLayout(h)
        h = QHBoxLayout()
        h.addWidget(QLabel("标定孔位")); self.sp_pos = QSpinBox(); self.sp_pos.setRange(1, 144); self.sp_pos.setValue(66)
        self.sp_pos.valueChanged.connect(self._preview); h.addWidget(self.sp_pos)
        h.addWidget(QLabel("表面")); self.sp_surf = QSpinBox(); self.sp_surf.setRange(1, 2); h.addWidget(self.sp_surf)
        self.sp_surf.valueChanged.connect(self._preview)
        h.addWidget(QLabel("验证孔位（逗号分隔）")); self.ed_chk = QLineEdit("1,30,50,80,100,120,144"); h.addWidget(self.ed_chk, 1)
        h.addWidget(QLabel("方法"))
        self.cb_method = QComboBox(); self.cb_method.addItems(["边缘精修（生产片）", "特征点（标定片）"]); h.addWidget(self.cb_method)
        v.addLayout(h)
        h = QHBoxLayout()
        self.thumbs = {}
        for c in C.CAMS:
            box = QVBoxLayout(); lb = QLabel(c); lb.setAlignment(Qt.AlignCenter); box.addWidget(lb)
            im = QLabel(); im.setMinimumSize(240, 200); im.setAlignment(Qt.AlignCenter)
            im.setStyleSheet("background:#111; border-radius:6px"); box.addWidget(im, 1)
            self.thumbs[c] = im; h.addLayout(box, 1)
        v.addLayout(h, 1)
        return w

    def _page_check(self):
        w = QWidget(); v = QVBoxLayout(w)
        self.lb_res = QLabel("—"); self.lb_res.setWordWrap(True); v.addWidget(self.lb_res)
        h = QHBoxLayout()
        self.ov = {}
        for key, t in (("H1_old", "焦后 · 旧矩阵"), ("H1", "焦后 · 新矩阵"), ("H3_old", "焦前 · 旧矩阵"), ("H3", "焦前 · 新矩阵")):
            box = QVBoxLayout(); lb = QLabel(t); lb.setAlignment(Qt.AlignCenter); box.addWidget(lb)
            im = QLabel(); im.setMinimumSize(220, 200); im.setAlignment(Qt.AlignCenter)
            im.setStyleSheet("background:#111; border-radius:6px"); box.addWidget(im, 1)
            self.ov[key] = im; h.addLayout(box, 1)
        v.addLayout(h, 1)
        v.addWidget(QLabel("叠加图：对齐的地方是灰白色；红紫色和绿色分开（重影）说明没对齐。"))
        self.tbl = C.new_table(); self.tbl.setMaximumHeight(220); v.addWidget(self.tbl)
        return w

    def _page_save(self):
        w = QWidget(); v = QVBoxLayout(w)
        self.lb_save = QLabel("—"); self.lb_save.setWordWrap(True); v.addWidget(self.lb_save)
        h = QHBoxLayout()
        self.btn_save = C.button("保存新矩阵", self.save, "device-floppy", primary=True); h.addWidget(self.btn_save)
        h.addWidget(C.button("恢复上一次的备份…", self.restore, "history")); h.addStretch(1)
        v.addLayout(h); v.addStretch(1)
        return w

    # ---------------- flow
    def go(self, d: int):
        i = self.stack.currentIndex() + d
        if d > 0 and i == 2:
            if not self._start_compute():
                return
        if d > 0 and i == 3 and self.res is None:
            return
        i = max(0, min(3, i))
        self.stack.setCurrentIndex(i)
        for j, lb in enumerate(self.step_lbs):
            on = j == i
            lb.setStyleSheet(f"border-radius:6px; font-weight:{'bold' if on else 'normal'};"
                             f"background:{T.PRIMARY if on else 'transparent'}; color:{'white' if on else T.TEXT_MUTED}")
        self.btn_back.setEnabled(i > 0)
        self.btn_next.setEnabled(i < 3)
        if i == 1:
            self._preview()
        if i == 3:
            self._fill_save()

    def _dir(self) -> Path:
        d = Path(self.ed.text())
        if (d / "融合结果" / "pre_fusion_images").is_dir():
            d = d / "融合结果" / "pre_fusion_images"
        return d

    def _pick(self):
        d = C.ask_dir(self, "选择原图文件夹（pre_fusion_images）", "calib/folder", Path(self.ed.text() or "."))
        if d:
            self.ed.setText(str(d)); self._preview()

    def _set_pix(self, lb: QLabel, rgb_or_gray: Optional[np.ndarray]):
        from PyQt5.QtGui import QImage, QPixmap
        if rgb_or_gray is None:
            lb.setText("—"); return
        a = rgb_or_gray
        k = 420 / max(a.shape[:2]); a = np.ascontiguousarray(cv2.resize(a, None, fx=k, fy=k))
        fmt = QImage.Format_RGB888 if a.ndim == 3 else QImage.Format_Grayscale8
        qi = QImage(a.data, a.shape[1], a.shape[0], a.strides[0], fmt).copy()
        lb.setPixmap(QPixmap.fromImage(qi).scaled(lb.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _preview(self):
        d = self._dir(); p = self.sp_pos.value(); s = self.sp_surf.value()
        ok = True
        for c in C.CAMS:
            f = d / f"pos{p}_surface{s}_{c}.jpg"
            g = read_gray(f) if f.exists() else None
            ok &= g is not None
            self._set_pix(self.thumbs[c], g)
        self.say("三张图都在，可以下一步。" if ok else f"缺图：需要 pos{p}_surface{s}_焦后/焦面/焦前.jpg", "ok" if ok else "warn")

    def _start_compute(self) -> bool:
        d = self._dir()
        if not (d / f"pos{self.sp_pos.value()}_surface{self.sp_surf.value()}_焦面.jpg").exists():
            self.say("先选好有三张图的孔位。", "warn")
            return False
        C.remember("calib/folder", self.ed.text())
        chk = []
        for t in self.ed_chk.text().replace("，", ",").split(","):
            try:
                v = int(t)
                if 1 <= v <= 144 and v != self.sp_pos.value():
                    chk.append(v)
            except ValueError:
                pass
        self.res = None
        self.lb_res.setText("计算中，约 10–30 秒…")
        self.btn_next.setEnabled(False)
        self.wk = Worker(d, self.sp_pos.value(), self.sp_surf.value(), chk, "ecc" if self.cb_method.currentIndex() == 0 else "sift")
        self.wk.prog.connect(lambda s: self.say(s))
        self.wk.done.connect(self._computed)
        self.wk.start()
        return True

    def _computed(self, res):
        self.btn_next.setEnabled(True)
        if isinstance(res, Exception):
            self.lb_res.setText(f"<span style='color:{T.DANGER}'>标定失败：{res}</span><br>换一个元件边缘更完整、更干净的孔位再试。")
            self.say("标定失败", "err")
            return
        self.res = res
        VTXT = {"good": ("变好了，建议采用", T.SUCCESS), "same": ("和旧矩阵差不多，保留旧的", T.TEXT_MUTED),
                "worse": ("比旧矩阵差，保留旧的", T.DANGER), "bad": ("计算失败 / 不可靠，保留旧的", T.DANGER),
                "unstable": ("中位数变好，但不少孔变差，不稳定，保留旧的", T.WARNING)}
        lines = []
        for key, cam in (("H1", "焦后"), ("H3", "焦前")):
            e = res[key]
            v, mo, mn = e["verdict"]
            txt, col = VTXT[v]
            if e["H"] is None:
                detail = f"失败：{e.get('error', '')}"
            else:
                q = (f"内点 {e['inliers']}/{e['matches']}" if "inliers" in e else f"边缘相关系数 {e['cc']:.3f}")
                sh = "" if e["shift"] is None else f"，与当前矩阵相比画面最多移动 {e['shift']:.1f} px" +                     ("（变化大：确认确实动过相机）" if e["shift"] > MAX_CORNER_SHIFT_WARN else "")
                detail = f"{q}，缩放 {e['scale']:.4f}，旋转 {e['rot']:.2f}°{sh}"
            lines.append(f"<b>{cam} → 焦面</b>：{detail}<br>　验证：几何误差中位数 旧 <b>{mo:.1f} px</b> → 新 <b>{mn:.1f} px</b>　"
                         f"<span style='color:{col}; font-weight:bold'>{txt}</span>")
            self._set_pix(self.ov[key], e["overlay"])
            self._set_pix(self.ov[key + "_old"], e["overlay_old"])
        f = lambda x: "—" if x != x else f"{x:.1f}"
        rows = [(r["pos"], f(r["H1_old"]), f(r["H1_new"]), f(r["H3_old"]), f(r["H3_new"])) for r in res["check"]]
        C.fill_table(self.tbl, ["孔位", "焦后 旧 (px)", "焦后 新 (px)", "焦前 旧 (px)", "焦前 新 (px)"], rows)
        lines.append(f"<span style='color:{T.TEXT_MUTED}'>验证方法：侧相机图按矩阵变换后，与焦面相机的元件外圆圆心距离 + 平边方向差造成的边缘位移，"
                     f"在 {len(rows)} 个孔上取中位数；越小越好。中位数小 2 px 以上、且至少 {MIN_FRAC_OK * 100:.0f}% 的孔不变差才采用。</span>")
        self.lb_res.setText("<br>".join(lines))
        use = [cam for key, cam in (("H1", "焦后"), ("H3", "焦前")) if res[key]["verdict"][0] == "good"]
        self.say(f"可以保存：只替换 {'、'.join(use)} 的矩阵。" if use else "两台相机都没有变好，不建议保存。",
                 "ok" if use else "warn")

    def _fill_save(self):
        if self.res is None:
            return
        use = [cam for key, cam in (("H1", "焦后"), ("H3", "焦前")) if self.res[key]["verdict"][0] == "good"]
        if use:
            keep = [c for c in ("焦后", "焦前") if c not in use]
            self.lb_save.setText(f"将替换 <b>{'、'.join(use)}</b> 相机的矩阵" + (f"，{'、'.join(keep)} 保留旧矩阵" if keep else "") + "。"
                                 f"<br><br>写入 {hpath()}，旧文件先备份为同目录的 .bak_时间 文件。"
                                 "<br><b>保存后请重启检测软件，并做一次开盘自检。</b>")
        else:
            self.lb_save.setText(f"<span style='color:{T.WARNING}'>两台相机的新矩阵都没有比旧矩阵更好，不需要保存。</span>"
                                 "<br>可以回到上一步换标定孔位 / 换方法再试；如果确实动过相机而效果仍不好，"
                                 "用标定片按“特征点”方法标定。")
        self.btn_save.setEnabled(bool(use))

    def save(self):
        H1o, H3o, _ = load_current()
        H1 = self.res["H1"]["H"] if self.res["H1"]["verdict"][0] == "good" else H1o
        H3 = self.res["H3"]["H"] if self.res["H3"]["verdict"][0] == "good" else H3o
        if H1 is None or H3 is None:
            QMessageBox.warning(self, "保存", "缺少一台相机的矩阵，不能保存。")
            return
        if QMessageBox.question(self, "保存", "用新矩阵替换当前配准矩阵？（旧文件会自动备份）") != QMessageBox.Yes:
            return
        m = {"ecc": "边缘精修", "sift": "特征点"}[self.res["method"]]
        p, bak = save_new(H1, H3, f"{m}，孔位 {self.res['pos']}")
        self.say(f"已保存 {p}" + (f"；旧文件备份为 {bak.name}" if bak else "") + "。请重启检测软件并做开盘自检。", "ok")

    def restore(self):
        p = hpath()
        baks = sorted(b for b in p.parent.glob(f"{p.stem}.bak_*{p.suffix}") if "before_restore" not in b.name)
        if not baks:
            QMessageBox.information(self, "恢复", "没有备份。")
            return
        b = baks[-1]
        if QMessageBox.question(self, "恢复", f"恢复为 {b.name}？（当前文件也会先备份）") != QMessageBox.Yes:
            return
        shutil.copy2(p, p.with_name(f"{p.stem}.bak_{time.strftime('%Y%m%d_%H%M%S')}_before_restore{p.suffix}"))
        shutil.copy2(b, p)
        self.say(f"已恢复为 {b.name}。请重启检测软件。", "ok")


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--folder")
    a, _ = ap.parse_known_args()
    C.run_tool(lambda: CalibWizard(a.folder))


if __name__ == "__main__":
    main()
