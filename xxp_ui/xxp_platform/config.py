# -*- coding: utf-8 -*-
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

ROOT = Path(__file__).resolve().parents[1]


@dataclass
class SystemConfig:
    mode: str = "sil"
    project_root: Path = ROOT
    result_root: Path = ROOT / "sil_data" / "results"
    offline_image_root: Path = ROOT / "sil_data" / "fixtures"
    model_path: str = ""
    model_key: str = "old"
    algo: str = "yolo"  # yolo | mock
    fail_closed: bool = True
    db: Dict[str, Any] = field(default_factory=dict)
    camera_ids: Dict[str, str] = field(
        default_factory=lambda: {
            "back": "DA3827093",
            "front": "DA3562117",
            "focus": "DA3562103",
        }
    )

    def apply_to_environ(self) -> None:
        """Push config into process env so legacy modules pick it up.

        Existing XXP_* env vars (e.g. from launcher bat) take precedence.
        """
        def _set(key: str, value: str) -> None:
            if not (os.environ.get(key) or "").strip():
                os.environ[key] = value

        _set("XXP_MODE", self.mode)
        _set("XXP_PROJECT_ROOT", str(self.project_root))
        _set("XXP_RESULT_ROOT", str(self.result_root))
        _set("XXP_OFFLINE_IMAGE_ROOT", str(self.offline_image_root))
        if self.model_path:
            _set("XXP_MODEL_PATH", self.model_path)
        _set("XXP_MODEL_KEY", self.model_key)
        _set("XXP_ALGO", self.algo)
        _set("XXP_FAIL_CLOSED", "1" if self.fail_closed else "0")
        db = self.db or {}
        os.environ["XXP_DB_HOST"] = str(db.get("host", "127.0.0.1"))
        os.environ["XXP_DB_PORT"] = str(db.get("port", 3307))
        os.environ["XXP_DB_USER"] = str(db.get("user", "xxp"))
        os.environ["XXP_DB_PASSWORD"] = str(db.get("password", "xxp_sil"))
        os.environ["XXP_DB_NAME"] = str(db.get("database", "xxp"))
        self.result_root.mkdir(parents=True, exist_ok=True)
        self.offline_image_root.mkdir(parents=True, exist_ok=True)


def load_config(path: Optional[str | Path] = None) -> SystemConfig:
    cfg_path = Path(path) if path else ROOT / "configs" / "system.sil.yaml"
    data: Dict[str, Any] = {}
    if cfg_path.exists() and yaml is not None:
        data = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    elif cfg_path.exists():
        # minimal fallback without PyYAML
        data = {"mode": "sil"}

    paths = data.get("paths") or {}
    model = data.get("model") or {}
    db = data.get("database") or {}

    def _resolve(p, default: Path) -> Path:
        if not p:
            return default
        path = Path(p)
        if not path.is_absolute():
            path = ROOT / path
        return path

    return SystemConfig(
        mode=str(data.get("mode", "sil")),
        project_root=ROOT,
        result_root=_resolve(paths.get("result_root"), ROOT / "sil_data" / "results"),
        offline_image_root=_resolve(
            paths.get("offline_image_root"), ROOT / "sil_data" / "fixtures"
        ),
        model_path=str(model.get("path", "") or ""),
        model_key=str(model.get("key", "old")),
        algo=str(data.get("algo", "yolo")),
        fail_closed=bool(data.get("fail_closed", True)),
        db=db,
    )
