# -*- coding: utf-8 -*-
"""Shared SIL file logger (thread-safe)."""
from __future__ import annotations

import logging
import sys
import threading
from pathlib import Path

_LOCK = threading.Lock()
_LOGGER: logging.Logger | None = None


def get_logger(name: str = "sil") -> logging.Logger:
    global _LOGGER
    with _LOCK:
        if _LOGGER is not None:
            return _LOGGER.getChild(name) if name != "sil" else _LOGGER

        root = Path(__file__).resolve().parents[2]
        log_dir = root / "sil_data" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / "sil_runtime.log"

        logger = logging.getLogger("xxp_sil")
        logger.setLevel(logging.DEBUG)
        logger.handlers.clear()

        fmt = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(threadName)s %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        fh = logging.FileHandler(log_path, encoding="utf-8")
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(fmt)
        sh = logging.StreamHandler(sys.stdout)
        sh.setLevel(logging.INFO)
        sh.setFormatter(fmt)
        logger.addHandler(fh)
        logger.addHandler(sh)
        logger.propagate = False
        _LOGGER = logger
        logger.info("SIL logger ready → %s", log_path)
        return logger.getChild(name) if name != "sil" else logger


def install_excepthook() -> None:
    log = get_logger("excepthook")

    def _hook(exc_type, exc, tb):
        import traceback

        log.error("Uncaught exception:\n%s", "".join(traceback.format_exception(exc_type, exc, tb)))
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = _hook

    # PyQt slot exceptions
    try:
        from PyQt5.QtCore import qInstallMessageHandler, QtMsgType

        def qt_handler(mode, context, message):
            level = logging.WARNING
            if mode == QtMsgType.QtFatalMsg:
                level = logging.CRITICAL
            elif mode == QtMsgType.QtCriticalMsg:
                level = logging.ERROR
            log.log(level, "Qt: %s", message)

        qInstallMessageHandler(qt_handler)
    except Exception:
        pass
