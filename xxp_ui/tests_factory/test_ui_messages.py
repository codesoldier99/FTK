"""界面对相机质量消息的处理（Qt offscreen，不弹窗）。"""
import os
import types

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def qapp():
    try:
        from xxp_platform.runtime.qt_env import fix_qt_plugin_path
        fix_qt_plugin_path()
    except Exception:
        pass
    from PyQt5.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture()
def label(qapp):
    from PyQt5.QtWidgets import QLabel
    from window.NotificationManager import notification_manager
    lb = QLabel()
    old_label, old_sticky = notification_manager.notification_label, notification_manager.sticky
    notification_manager.set_notification_label(lb)
    notification_manager.set_sticky("")
    yield lb, notification_manager
    notification_manager.notification_label = old_label
    notification_manager.sticky = old_sticky


def test_sticky_suffix_survives_following_notifications(label):
    lb, nm = label
    nm.show_notification("检测中...(3/144)")
    nm.set_sticky("相机质量预警：托盘整盘偏移 x+9/y+55 px")
    assert lb.text() == "检测中...(3/144)  ｜  相机质量预警：托盘整盘偏移 x+9/y+55 px"
    nm.show_notification("检测中...(4/144)")
    assert lb.text().startswith("检测中...(4/144)") and "整盘偏移" in lb.text()
    nm.set_sticky("相机质量：切边 3、预警 1、通过 140")
    assert lb.text().count("｜") == 1 and lb.text().endswith("通过 140")
    nm.set_sticky("")
    assert lb.text() == "检测中...(4/144)"


@pytest.mark.parametrize("modname,clsname", [("window.ui", "UI"), ("window.ui_lixian", None)])
def test_ui_handler_routes_camera_quality(label, modname, clsname, monkeypatch):
    lb, nm = label
    import importlib
    from unittest import mock
    import pymysql
    monkeypatch.setattr(pymysql, "connect", mock.MagicMock())     # 工厂界面导入时会连 MySQL，这里不需要真库
    mod = importlib.import_module(modname)
    fn = None
    for name in dir(mod):
        obj = getattr(mod, name)
        if isinstance(obj, type) and hasattr(obj, "getInfoFromImageProcessor") and obj.__module__ == mod.__name__:
            fn = obj.getInfoFromImageProcessor
            break
    assert fn is not None, f"{modname} 里找不到 getInfoFromImageProcessor"
    fake = types.SimpleNamespace(_msg_summary=lambda m: "")
    nm.show_notification("检测中...(5/144)")
    fn(fake, {"type": "camera_quality", "data": "相机质量预警：前 5 个位置中 5 个有相机切边"})
    assert "前 5 个位置中 5 个有相机切边" in lb.text()
    # 其它未知类型不报错、不改通知
    before = lb.text()
    fn(fake, {"type": "something_else"})
    assert lb.text() == before
