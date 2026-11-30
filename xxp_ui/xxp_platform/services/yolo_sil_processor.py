# -*- coding: utf-8 -*-
"""SIL YOLO detector — same queue contract as ImageProcessor, no SAHI required.

Uses ultralytics YOLO .pt directly on focus frames. Supports runtime model reload
via ui_image_queue message: {'type':'reload_model','model_path':'...','conf':0.25}.
"""
from __future__ import annotations

import os
import queue
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

import cv2
import numpy as np

from xxp_platform.hal.factory import CAM_BACK, CAM_FOCU, CAM_FRONT

_POS_RE = re.compile(r"pos\D*?(\d+)", re.IGNORECASE)


class YoloSilProcessor:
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
        self.model = None
        self.model_loaded = False
        self.conf = float(os.environ.get("XXP_MODEL_CONF", "0.25"))
        self.imgsz = int(os.environ.get("XXP_MODEL_IMGSZ", "1280"))
        result_root = Path(os.environ.get("XXP_RESULT_ROOT", "sil_data/results"))
        self.result_dir = result_root / datetime.now().strftime("%Y%m%d_%H%M%S") / "检测结果"
        self.result_dir.mkdir(parents=True, exist_ok=True)
        path = (os.environ.get("XXP_MODEL_PATH") or "").strip()
        # 延迟加载，避免阻塞 SIL 启动线程导致登录窗迟迟不出现
        threading.Thread(target=self._loop_debug, daemon=True).start()
        threading.Thread(target=self._loop_ui, daemon=True).start()
        threading.Thread(target=lambda: self.load_model(path), daemon=True, name="yolo-load").start()
        print(f"[YoloSilProcessor] starting, will load: {path}")

    def load_model(self, model_path: str, conf: Optional[float] = None) -> bool:
        self.model_loaded = False
        self.model = None
        if conf is not None:
            self.conf = float(conf)
        if not model_path or not Path(model_path).exists():
            print(f"[YoloSilProcessor] model missing: {model_path!r}")
            return False
        try:
            from ultralytics import YOLO

            self.model = YOLO(model_path)
            self.model_loaded = True
            os.environ["XXP_MODEL_PATH"] = str(model_path)
            print(f"[YoloSilProcessor] loaded OK: {model_path} conf={self.conf}")
            return True
        except Exception as e:
            print(f"[YoloSilProcessor] load failed: {e}")
            import traceback

            traceback.print_exc()
            return False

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
                path = data.get("model_path") or os.environ.get("XXP_MODEL_PATH", "")
                conf = data.get("conf", self.conf)
                ok = self.load_model(str(path), conf=conf)
                # notify UI via debug channel if available
                try:
                    self.image_ui_queue.put(
                        {
                            "type": "info",
                            "data": f"模型{'已加载' if ok else '加载失败'}: {path}",
                        }
                    )
                except Exception:
                    pass

    def _detect(self, frame: np.ndarray) -> Dict[str, Any]:
        if frame is None:
            return {"quality": 0, "defections": [], "result_img": None}
        vis = frame.copy()
        if vis.ndim == 2:
            vis = cv2.cvtColor(vis, cv2.COLOR_GRAY2BGR)
        defections = []
        if not self.model_loaded or self.model is None:
            if os.environ.get("XXP_FAIL_CLOSED", "1") == "1":
                defections.append(
                    {
                        "defection_type": "model_missing",
                        "defection_pos": (0, 0),
                        "defection_size": 0,
                        "reason": "model_not_loaded",
                    }
                )
                return {"quality": 0, "defections": defections, "result_img": vis}
            return {"quality": 1, "defections": [], "result_img": vis}

        r = self.model.predict(
            source=vis,
            imgsz=self.imgsz,
            conf=self.conf,
            verbose=False,
            max_det=300,
        )[0]
        names = r.names or {}
        if r.boxes is not None and len(r.boxes):
            xyxy = r.boxes.xyxy.cpu().numpy()
            confs = r.boxes.conf.cpu().numpy()
            clss = r.boxes.cls.cpu().numpy().astype(int)
            for (x1, y1, x2, y2), c, k in zip(xyxy, confs, clss):
                x1, y1, x2, y2 = map(int, [x1, y1, x2, y2])
                label = names.get(int(k), str(int(k)))
                defections.append(
                    {
                        "defection_type": str(label),
                        "defection_pos": ((x1 + x2) / 2, (y1 + y2) / 2),
                        "defection_size": float(max(x2 - x1, y2 - y1)),
                        "reason": f"conf={c:.3f}",
                    }
                )
                cv2.rectangle(vis, (x1, y1), (x2, y2), (0, 0, 255), 2)
                cv2.putText(
                    vis,
                    f"{label} {c:.2f}",
                    (x1, max(20, y1 - 6)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6,
                    (0, 255, 255),
                    2,
                )
        quality = 0 if defections else 1
        return {"quality": quality, "defections": defections, "result_img": vis}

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
                print("[YoloSilProcessor] SIL EOF → finish")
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
                }
                self.scan_part_counter = 1
            else:
                pos = pos_hint or self.pending.get("pos") or (self.final_sample_position + 1)
                self.final_sample_position = int(pos)
                final_res = 1 if self.pending["quality"] == 1 and det["quality"] == 1 else 0
                final_def = self.pending["defections"] + det["defections"]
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
                    "pos": int(pos),
                    "defections": final_def,
                    "result_pic_path": {"surface_1": s1, "surface_2": s2},
                    # 不传大图进 UI 队列，避免内存暴涨闪退；已写盘到 result_pic_path
                    "result_img": None,
                }
                self.image_ui_queue.put({"type": "Sample_detection_result", "sample_data": sample})
                print(f"[YoloSilProcessor] pos={pos} quality={'OK' if final_res else 'NG'} defs={len(final_def)}")
                # 尽快释放本孔缓存图
                self.pending = {}
                self.scan_part_counter = 0
                det["result_img"] = None
            _ = bundle.get(CAM_BACK), bundle.get(CAM_FRONT)
            time.sleep(0.001)
