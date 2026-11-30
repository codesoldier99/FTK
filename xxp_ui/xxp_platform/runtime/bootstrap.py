# -*- coding: utf-8 -*-
"""Bootstrap SIL / factory environment without polluting global Python."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from xxp_platform.config import SystemConfig, load_config


def ensure_sys_path(project_root: Path) -> None:
    root = str(project_root.resolve())
    if root not in sys.path:
        sys.path.insert(0, root)


def _mysql_reachable(cfg: SystemConfig) -> bool:
    try:
        import pymysql  # noqa: F401
    except ImportError:
        return False
    try:
        import pymysql

        db = cfg.db or {}
        conn = pymysql.connect(
            host=str(db.get("host", "127.0.0.1")),
            port=int(db.get("port", 3307)),
            user=str(db.get("user", "xxp")),
            password=str(db.get("password", "xxp_sil")),
            database=str(db.get("database", "xxp")),
            connect_timeout=2,
        )
        conn.close()
        return True
    except Exception:
        return False


def install_db_backend(cfg: SystemConfig) -> str:
    """Use MySQL when available; otherwise SQLite so lab PCs without Docker still work."""
    backend = os.environ.get("XXP_DB_BACKEND", (cfg.db or {}).get("backend", "auto")).lower()
    if backend == "mysql" or (backend == "auto" and _mysql_reachable(cfg)):
        os.environ["XXP_DB_BACKEND"] = "mysql"
        return "mysql"

    # Patch legacy DBController before UI imports it.
    from xxp_platform.services.sqlite_db import SQLiteDBController
    import datebase.DB as dbmod

    sqlite_path = str(cfg.project_root / "sil_data" / "xxp_sil.db")

    class _Patched(SQLiteDBController):
        def __init__(self):
            super().__init__(sqlite_path)

    dbmod.DBController = _Patched  # type: ignore
    os.environ["XXP_DB_BACKEND"] = "sqlite"
    print(f"[bootstrap] MySQL unreachable → SQLite backend: {sqlite_path}")
    return "sqlite"


def bootstrap(config_path: str | None = None) -> SystemConfig:
    cfg = load_config(config_path)
    ensure_sys_path(cfg.project_root)
    cfg.apply_to_environ()
    # Prefer project-local Algorithm path over hardcoded D:\zycgit
    algo = cfg.project_root / "Algorithm" / "Regis_Fusion"
    if algo.exists() and str(algo) not in sys.path:
        sys.path.insert(0, str(algo.parent.parent))
    os.chdir(cfg.project_root)
    if cfg.mode.lower() in ("sil", "sim", "offline"):
        install_db_backend(cfg)
    return cfg
