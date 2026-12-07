# -*- coding: utf-8 -*-
"""SIL AOI v31 processor — factory queue contract + dual-threshold overlays.

Pipeline: focus -> tile YOLO 1024/0.2 -> circular ROI -> stage2 ResNet18.
Enable: XXP_ALGO=aoi_v31
"""
from __future__ import annotations

import os
import queue
import re
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import cv2
import numpy as np

from xxp_platform.hal.factory import CAM_BACK, CAM_FOCU, CAM_FRONT

_POS_RE = re.compile(r"pos\D*?(\d+)", re.IGNORECASE)
_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def _fenv(key: str, default: float) -> float:
    try:
        return float(os.environ.get(key, default))
    except Exception:
        return float(default)


def _band(d: float, auto_ng: float, review_lo: float, keep_thr: float) -> str:
    if d >= auto_ng:
        return "auto_ng"
    if d >= keep_thr:
        return "keep"
    if d >= review_lo:
        return "review"
    return "pass"


class AoiV31Processor:
    def __init__(self, debug_image_queue, image_debug_queue, ui_image_queue, image_ui_queue):
        self.debug_image_queue = debug_image_queue
        self.image_debug_queue = image_debug_queue
        self.ui_image_queue = ui_image_queue
        self.image_ui_queue = image_ui_queue
        self.Tray_id = None
        self.scan_part_counter = 0
        self.final_sample_position = 0
        self.pending: Dict[str, Any] = {}
        self._stop = False
        self.pipeline = None
        self.model_loaded = False
        self._loaded_key = None
        self._load_lock = threading.Lock()
        self._loading = threading.Event()
        self._loading.set()          # 启动时就在加载：检测线程先等加载结束，不直接判 model_missing
        result_root = Path(os.environ.get("XXP_RESULT_ROOT", "sil_data/results"))
        self.result_dir = result_root / datetime.now().strftime("%Y%m%d_%H%M%S") / "检测结果"
        self.result_dir.mkdir(parents=True, exist_ok=True)
        threading.Thread(target=self._loop_debug, daemon=True).start()
        threading.Thread(target=self._loop_ui, daemon=True).start()
        threading.Thread(target=self._load_pipeline, daemon=True, name="aoi-v31-load").start()
        print("[AoiV31Processor] starting (tile 1024/0.2 + ROI + stage2 + dual-thr)")

    @staticmethod
    def _weights_key():
        return tuple(os.environ.get(k, "") for k in ("AOI_DET_WEIGHTS", "AOI_S2_WEIGHTS", "AOI_DET_CONF", "AOI_S2_THR"))

    def _load_pipeline(self) -> bool:
        """加载/重载模型。

        每次「开始检测」UI 都会发 reload_model。旧实现先把 pipeline 置空再加载，
        加载期间到达的前几张图被 fail-closed 判成 model_missing（NG）。
        现在：权重/阈值没变就不重载；需要重载时先建新 pipeline，成功后再原子替换；
        加载期间检测线程等待加载结束。
        """
        key = self._weights_key()
        with self._load_lock:
            if self.model_loaded and self.pipeline is not None and key == self._loaded_key:
                self._loading.clear()
                return True
            self._loading.set()
            try:
                return self._load_pipeline_locked(key)
            finally:
                self._loading.clear()

    def _load_pipeline_locked(self, key) -> bool:
        try:
            from aoi_defect_v31.infer_pipeline import AoiV31Pipeline

            new_pipeline = AoiV31Pipeline()
            self.pipeline = new_pipeline
            self.model_loaded = True
            self._loaded_key = key
            print(
                f"[AoiV31Processor] loaded OK det={self.pipeline.det_w} "
                f"s2={self.pipeline.s2_w} det_conf={self.pipeline.det_conf} "
                f"s2_thr={self.pipeline.defect_thr}"
            )
            return True
        except Exception as e:
            # 新权重加载失败：fail-closed，不悄悄沿用旧模型
            self.model_loaded = False
            self.pipeline = None
            self._loaded_key = None
            print(f"[AoiV31Processor] load failed: {e}")
            import traceback

            traceback.print_exc()
            return False

    def load_model(self, model_path: str = "", conf: Optional[float] = None) -> bool:
        if model_path:
            os.environ["AOI_DET_WEIGHTS"] = str(model_path)
        if conf is not None:
            os.environ["AOI_DET_CONF"] = str(conf)
        return self._load_pipeline()

    def _loop_ui(self):
        while not self._stop:
            try:
                data = self.ui_image_queue.get(timeout=1)
            except queue.Empty:
                continue
            if not data:
                continue
            t = data.get("type")
            if t == "info" and isinstance(data.get("data"), dict):
                self.Tray_id = data["data"].get("tray_id", self.Tray_id)
            elif t == "reload_model":
                path = data.get("model_path") or os.environ.get("AOI_DET_WEIGHTS", "")
                conf = data.get("conf")
                ok = self.load_model(str(path) if path else "", conf=conf)
                try:
                    self.image_ui_queue.put(
                        {
                            "type": "info",
                            "data": f"AOI v31 model {'OK' if ok else 'FAIL'}: {path or 'defaults'}",
                        }
                    )
                except Exception:
                    pass

    def _draw_legend(self, vis, wafer, n_auto, n_keep, n_rev, n_filt):
        lines = [
            f"AOI v31 | {wafer}",
            "RED autoNG d>=0.95 | ORANGE keep | ORANGE2 review | YELLOW filtered | CYAN ROI",
            f"auto={n_auto} keep={n_keep} review={n_rev} filtered={n_filt}",
            "c=det_conf  d=defect_p   dirt!=defect",
        ]
        y0 = 28
        for i, t in enumerate(lines):
            cv2.putText(vis, t, (12, y0 + i * 22), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 3, cv2.LINE_AA)
            cv2.putText(vis, t, (12, y0 + i * 22), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)

    def _detect(self, frame: np.ndarray) -> Dict[str, Any]:
        if frame is None:
            return {"quality": 0, "defections": [], "result_img": None, "review_needed": False, "max_defect_p": 0.0}
        vis = frame.copy()
        if vis.ndim == 2:
            vis = cv2.cvtColor(vis, cv2.COLOR_GRAY2BGR)
        defections: List[Dict[str, Any]] = []
        if (not self.model_loaded or self.pipeline is None) and self._loading.is_set():
            t_wait = time.perf_counter()
            while self._loading.is_set() and time.perf_counter() - t_wait < _fenv("XXP_MODEL_LOAD_WAIT_S", 300):
                time.sleep(0.2)
        if not self.model_loaded or self.pipeline is None:
            if os.environ.get("XXP_FAIL_CLOSED", "1") == "1":
                defections.append(
                    {
                        "defection_type": "model_missing",
                        "defection_pos": (0, 0),
                        "defection_size": 0,
                        "reason": "aoi_v31_not_loaded",
                    }
                )
                return {
                    "quality": 0,
                    "defections": defections,
                    "result_img": vis,
                    "review_needed": True,
                    "max_defect_p": 0.0,
                }
            return {"quality": 1, "defections": [], "result_img": vis, "review_needed": False, "max_defect_p": 0.0}

        auto_ng = _fenv("AOI_S2_AUTO_NG", 0.95)
        review_lo = _fenv("AOI_S2_REVIEW_LO", 0.7)
        keep_thr = float(getattr(self.pipeline, "defect_thr", 0.8))
        draw_filtered = os.environ.get("XXP_DRAW_FILTERED", "1") == "1"

        t0 = time.perf_counter()
        out = self.pipeline.infer_ndarray(vis, stem="sil_focus")
        dt = time.perf_counter() - t0

        n_auto = n_keep = n_rev = n_filt = 0
        max_d = 0.0
        review_needed = False

        try:
            roi = self.pipeline.roi
            cx, cy, r = int(roi["cx"]), int(roi["cy"]), int(roi["r"])
            cv2.circle(vis, (cx, cy), r, (255, 255, 0), 2)
        except Exception:
            pass

        after = out.get("boxes_after_roi") or []
        for b in after:
            dp = b.get("defect_prob")
            if dp is None:
                continue
            dp = float(dp)
            max_d = max(max_d, dp)
            c = float(b.get("conf", 0))
            x1, y1, x2, y2 = [int(v) for v in b["xyxy"]]
            area = max(0, x2 - x1) * max(0, y2 - y1)
            band = _band(dp, auto_ng, review_lo, keep_thr)
            kept = bool(b.get("kept_as_defect")) and area >= 9

            if band == "auto_ng":
                color, thick = (0, 0, 255), 3
                n_auto += 1
            elif band == "keep":
                color, thick = (0, 128, 255), 2
                n_keep += 1
            elif band == "review":
                color, thick = (0, 165, 255), 2
                n_rev += 1
                review_needed = True
            else:
                n_filt += 1
                if not draw_filtered:
                    continue
                color, thick = (0, 255, 255), 1

            if kept or band in ("auto_ng", "keep", "review"):
                s2 = b.get("stage2_cls") or "defect"
                defections.append(
                    {
                        "defection_type": str(s2),
                        "defection_pos": ((x1 + x2) / 2, (y1 + y2) / 2),
                        "defection_size": float(max(x2 - x1, y2 - y1)),
                        "reason": f"c={c:.3f};d={dp:.3f};band={band}",
                        "conf": c,
                        "defect_p": dp,
                        "band": band,
                    }
                )

            cv2.rectangle(vis, (x1, y1), (x2, y2), color, thick)
            tag = f"c={c:.2f} d={dp:.2f}"
            ty = max(18, y1 - 6)
            cv2.putText(vis, tag, (x1, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 3, cv2.LINE_AA)
            cv2.putText(vis, tag, (x1, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1, cv2.LINE_AA)

        wafer = out.get("wafer_label") or "OK"
        if max_d >= auto_ng or any(d.get("band") in ("auto_ng", "keep") for d in defections):
            wafer = "NG"
        if any(d.get("band") == "review" for d in defections):
            review_needed = True
            wafer = "NG"
        quality = 0 if wafer == "NG" else 1

        self._draw_legend(vis, wafer, n_auto, n_keep, n_rev, n_filt)
        print(
            f"[AoiV31Processor] infer {dt:.3f}s raw={out.get('n_raw')} "
            f"roi={out.get('n_after_roi')} kept={out.get('n_kept_defect')} "
            f"label={wafer} max_d={max_d:.3f} review={review_needed}"
        )
        return {
            "quality": quality,
            "defections": defections,
            "result_img": vis,
            "review_needed": review_needed,
            "max_defect_p": max_d,
            "wafer_label": wafer,
        }

    @staticmethod
    def _pos_from_bundle(bundle: dict, focus: dict) -> Optional[int]:
        for key in ("pos", "sample_pos", "position"):
            if key in bundle:
                try:
                    return int(bundle[key])
                except Exception:
                    pass
        pic = str(focus.get("pic_path", ""))
        m = _POS_RE.search(pic)
        if m:
            return int(m.group(1))
        return None

    def _loop_debug(self):
        while not self._stop:
            try:
                bundle = self.debug_image_queue.get(timeout=1)
            except queue.Empty:
                continue
            if not isinstance(bundle, dict):
                continue
            if bundle.get("__sil_eof__"):
                self.image_ui_queue.put({"type": "info", "data": "finish"})
                print("[AoiV31Processor] SIL EOF -> finish")
                continue
            focus = bundle.get(CAM_FOCU) or bundle.get("focus")
            if not focus:
                continue
            frame = focus["frame"]
            det = self._detect(frame)
            pos_hint = self._pos_from_bundle(bundle, focus)
            part = self.scan_part_counter + 1
            pic_path = focus.get("pic_path", "")
            result_pic = str(self.result_dir / f"tmp_s{part}_{pos_hint or 0}.jpg")
            if det["result_img"] is not None:
                cv2.imwrite(result_pic, det["result_img"])

            if self.scan_part_counter == 0:
                self.pending = {
                    "quality": det["quality"],
                    "pic_path": pic_path,
                    "defections": det["defections"],
                    "result_pic_path": result_pic,
                    "result_img": det["result_img"],
                    "pos": pos_hint,
                    "review_needed": det.get("review_needed", False),
                    "max_defect_p": det.get("max_defect_p", 0.0),
                }
                self.scan_part_counter = 1
            else:
                pos = pos_hint or self.pending.get("pos") or (self.final_sample_position + 1)
                self.final_sample_position = int(pos)
                final_res = 1 if self.pending["quality"] == 1 and det["quality"] == 1 else 0
                final_def = self.pending["defections"] + det["defections"]
                review_needed = bool(self.pending.get("review_needed") or det.get("review_needed"))
                max_d = max(float(self.pending.get("max_defect_p") or 0), float(det.get("max_defect_p") or 0))
                s1 = str(self.result_dir / f"{self.Tray_id}_pos{pos}_surface上.jpg")
                s2 = str(self.result_dir / f"{self.Tray_id}_pos{pos}_surface下.jpg")
                if self.pending["result_img"] is not None:
                    cv2.imwrite(s1, self.pending["result_img"])
                if det["result_img"] is not None:
                    cv2.imwrite(s2, det["result_img"])
                sample = {
                    "Tray_id": self.Tray_id,
                    "quality": final_res,
                    "pic_path": {"surface_1": self.pending["pic_path"], "surface_2": pic_path},
                    "defections": final_def,
                    "result_pic_path": {"surface_1": self.pending["result_pic_path"], "surface_2": result_pic},
                    "pos": int(pos),
                    "review_needed": review_needed,
                    "max_defect_p": max_d,
                    "algo": "aoi_v31",
                }
                self.image_ui_queue.put({"type": "Sample_detection_result", "sample_data": sample})
                self.scan_part_counter = 0
                self.pending = {}
