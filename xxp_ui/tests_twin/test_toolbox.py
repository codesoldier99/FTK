# -*- coding: utf-8 -*-
"""工具箱 / 相机对中助手 / 附加工具（2026-12-10）。不连设备、不联网。"""
import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
_APP = []


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication(sys.argv)
    _APP.append(a)
    return a


def test_builtin_tools_have_icons_and_unique_keys():
    from window import toolbox as TB
    tools = TB.builtin_tools()
    keys = [t.key for t in tools]
    assert len(keys) == len(set(keys))
    for k in ("review", "judge_sample", "arbitrate", "align", "labelme", "manual_user", "manual_admin"):
        assert k in keys
    for t in tools:
        assert (ROOT / "ui" / "icons" / "tabler" / f"{t.icon}.svg").exists(), t.icon
    assert "manual_admin" not in [t.key for t in TB.all_tools(False)]
    assert "manual_admin" in [t.key for t in TB.all_tools(True)]


def test_user_tools_yaml(tmp_path, monkeypatch):
    from window import toolbox as TB
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "tools.yaml").write_text(
        "- name: 良率报表\n  icon: chart-bar\n  group: 统计\n  command: ['-m', 'tools.x']\n"
        "- name: 缺命令\n- 不是字典\n- name: 管理员工具\n  command: a.py\n  admin_only: true\n", encoding="utf-8")
    monkeypatch.setattr(TB, "ROOT", tmp_path)
    ut = TB.user_tools()
    assert [t.name for t in ut] == ["良率报表", "管理员工具"]
    assert ut[0].command == ["-m", "tools.x"] and ut[1].command == ["a.py"] and ut[1].admin_only


def test_toolbox_dialog_builds(app):
    from window import toolbox as TB
    d = TB.ToolboxDialog(is_admin=False)
    assert "review" in d.buttons and "manual_admin" not in d.buttons
    d.close()
    d = TB.ToolboxDialog(is_admin=True)
    assert "manual_admin" in d.buttons
    d.close()


@pytest.mark.parametrize("cx,cy,want", [
    (0, 0, "在合格范围内"), (12, -10, "在合格范围内"),
    (-40, 0, "画面偏左 40 px；把视场往 → 向右 调"),
    (0, 50, "偏下 50 px；把视场往 ↑ 向上 调"),
    (30, -30, "画面偏右 30 px，偏上 30 px；把视场往 ← 向左 ↓ 向下 调"),
])
def test_direction_text(cx, cy, want):
    from window.align_tool import direction_text
    assert direction_text(cx, cy, 20) == want


def test_align_tool_banner_and_streak(app):
    from window.align_tool import AlignTool, CAMS
    w = AlignTool(folder=str(ROOT))
    bad = {c: {"center_px": [40.0, 0.0], "drift_px": [0.0, 0.0], "n": 5} for c in CAMS}
    good = {c: {"center_px": [3.0, -2.0], "drift_px": [0.0, 0.0], "n": 5} for c in CAMS}
    w.on_measure(bad)
    assert w.ok_streak == 0 and "调整中" in w.banner.text()
    for _ in range(5):
        w.on_measure(good)
    assert w.ok_streak >= 5 and "合格" in w.banner.text()
    w.on_measure({CAMS[0]: good[CAMS[0]]})      # 一台测不出 → 不能算合格
    assert w.ok_streak == 0
    assert len(w.log_rows) == 7
    w.close()


def test_addons_registry_and_env(tmp_path, monkeypatch):
    from window import addons as A
    monkeypatch.setenv("XXP_ADDON_DIR", str(tmp_path))
    monkeypatch.setenv("QT_PLUGIN_PATH", "x")
    a = A.ADDONS["labelme"]
    assert a.license == "GPL-3.0" and a.pip[0].startswith("labelme==")
    assert A.addon_dir(a) == tmp_path / "labelme" and not A.installed(a)
    env = A.addon_env(a)
    assert env["PYTHONPATH"] == str(tmp_path / "labelme") and "QT_PLUGIN_PATH" not in env
    labels = Path(a.args[a.args.index("--labels") + 1])
    assert labels.exists() and "崩边" in labels.read_text(encoding="utf-8")
    assert all(u.startswith("https://") for _, u in A.MIRRORS)
