"""全部参数表（xxp_platform/params.py）+ 参数表界面 + 管理员工具。"""
import os
import re
import sys
from pathlib import Path

import pytest

from conftest import ROOT

from xxp_platform import params as P

# 工厂运行时代码（参数表必须覆盖这些文件读取的全部 XXP_* 参数，且默认值一致）
FACTORY_FILES = [
    "image_processor_updown.py", "window/debug_liubo_all.py", "window/ui.py", "window/login.py",
    "window/crash_guard.py", "window/control/light.py", "datebase/DB.py",
    "Algorithm/self_check.py", "Algorithm/scan_comp.py", "Algorithm/camera_align.py", "Algorithm/camera_quality.py",
    "Algorithm/Regis_Fusion/Regis_Fusion_lixian.py", "Algorithm/Regis_Fusion/homography_loader.py",
]
# 不是“参数”：运行模式 / 内部开关（由启动器或参数系统自己设置）
NOT_PARAMS = {"XXP_MODE", "XXP_RECIPE_NAME", "XXP_PARAMS_FILE", "XXP_PARAMS_EXTERNAL",
              "AOI_S2_THR"}      # AOI_S2_THR 是 XXP_STAGE2_THR 的旧别名（v31 包内用），参数表只登记 XXP_STAGE2_THR
# 读取点默认值与登记表“默认”含义不同的（登记为可选值，留空 = 各读取点自己的默认）
SITE_DEFAULT_DIFFERS = {"XXP_FAIL_CLOSED"}

_READ = re.compile(r"""(?:environ\.get|getenv|_env_float|_f|_tol|_env_on)\(\s*['"]((?:XXP|AOI)_[A-Z0-9_]+)['"]\s*(?:,\s*([^)]*?))?\)""")


def _reads():
    out = []
    for f in FACTORY_FILES:
        text = (ROOT / f).read_text(encoding="utf-8")
        for m in _READ.finditer(text):
            out.append((f, m.group(1), (m.group(2) or "").strip()))
    return out


def test_every_parameter_read_by_factory_code_is_registered():
    keys = {k for _, k, _ in _reads()} - NOT_PARAMS
    missing = sorted(k for k in keys if k not in P.BY_KEY)
    assert not missing, f"这些参数代码里在读，但全部参数表里没有登记：{missing}"


def test_registry_defaults_equal_code_defaults():
    bad = []
    for f, k, d in _reads():
        if k not in P.BY_KEY or k in SITE_DEFAULT_DIFFERS or not d:
            continue
        lit = re.fullmatch(r"""r?['"](.*)['"]|(-?[0-9.]+)""", d)
        if not lit:
            continue                     # 默认值是变量 / 表达式（如 DEFAULT_THR、CQ.OFFSET_WARN_PX），另有专门检查
        v = lit.group(1) if lit.group(1) is not None else lit.group(2)
        p = P.BY_KEY[k]
        if not P.same(p, v, p.default):
            bad.append(f"{f}: {k} 代码默认 {v!r}，参数表默认 {p.default!r}")
    assert not bad, "\n".join(bad)


def test_defaults_given_by_constants_match():
    from Algorithm import camera_align as CA, camera_quality as CQ
    assert P.BY_KEY["XXP_SC_OFFSET_WARN"].default == CQ.OFFSET_WARN_PX
    assert P.BY_KEY["XXP_ALIGN_CENTER_TOL_PX"].default == CA.CENTER_TOL_PX
    assert P.BY_KEY["XXP_ALIGN_DRIFT_TOL_PX"].default == CA.DRIFT_TOL_PX
    import image_processor_updown as IPU  # noqa: F401  (模型默认路径与检测进程一致)
    assert Path(P.BY_KEY["XXP_MODEL_PATH_NEW"].default) == IPU._XXP_ROOT / "deploy" / "weights" / "best.engine"
    assert Path(P.BY_KEY["XXP_MODEL_PATH_OLD"].default) == IPU._XXP_ROOT / "deploy" / "weights" / "ld_best.pt"


def test_every_param_has_group_label_and_valid_default():
    groups = dict(P.GROUPS)
    for p in P.REGISTRY:
        assert p.group in groups and p.label, p.key
        ok, _, msg = P.parse(p, p.default)
        assert ok, msg
        if p.kind == "choice":
            assert str(p.default) in p.choice_values(), p.key


def test_parse_validates_type_and_range():
    p = P.BY_KEY["XXP_MODEL_CONF"]
    assert P.parse(p, "0.3") == (True, 0.3, "")
    assert not P.parse(p, "abc")[0] and not P.parse(p, "1.5")[0]
    assert not P.parse(P.BY_KEY["XXP_FRAME_RETRIES"], "1.5")[0]
    assert P.parse(P.BY_KEY["XXP_STAGE2"], "是")[1] is True
    assert not P.parse(P.BY_KEY["XXP_MODEL_KEY"], "v99")[0]
    assert P.parse(P.BY_KEY["XXP_STAGE2_THR"], "") == (True, "", "")      # 可留空的参数
    assert P.to_env(P.BY_KEY["XXP_STAGE2"], True) == "1" and P.to_env(P.BY_KEY["XXP_MODEL_CONF"], 0.3) == "0.3"


def test_file_roundtrip_stores_only_changed_and_keeps_backup(tmp_path):
    f = tmp_path / "params.local.yaml"
    P.write_file(f, {"XXP_MODEL_CONF": 0.3, "XXP_MODEL_KEY": "new", "XXP_LIGHT_PORT": "COM5"})
    vals, errs = P.read_file(f)
    assert vals == {"XXP_MODEL_CONF": 0.3, "XXP_LIGHT_PORT": "COM5"} and not errs   # 等于默认的不写
    P.write_file(f, {"XXP_MODEL_CONF": 0.4})
    assert (tmp_path / "params.local.yaml.bak").exists()
    assert P.read_file(f)[0] == {"XXP_MODEL_CONF": 0.4}
    f.write_text("params:\n  XXP_MODEL_CONF: 7\n  XXP_NOT_A_PARAM: 1\n  XXP_MODEL_KEY: new\n", encoding="utf-8")
    vals, errs = P.read_file(f)
    assert vals == {"XXP_MODEL_KEY": "new"} and len(errs) == 2      # 越界、未知参数都报出来，不中断


def test_apply_to_environ_external_env_wins(tmp_path):
    f = tmp_path / "p.yaml"
    P.write_file(f, {"XXP_MODEL_CONF": 0.3, "XXP_LIGHT_PORT": "COM7", "XXP_STAGE2": True})
    env = {"XXP_LIGHT_PORT": "COM9"}             # 启动 bat 设的
    r = P.apply_to_environ(f, env)
    assert env["XXP_MODEL_CONF"] == "0.3" and env["XXP_STAGE2"] == "1"
    assert env["XXP_LIGHT_PORT"] == "COM9" and r["external"] == ["XXP_LIGHT_PORT"]
    rows = {r["param"].key: r for r in P.table(env, f)}
    assert rows["XXP_LIGHT_PORT"]["source"] == "外部" and rows["XXP_MODEL_CONF"]["source"] == "文件"
    assert rows["XXP_MODEL_KEY"]["source"] == "默认" and rows["XXP_MODEL_CONF"]["value"] == 0.3


def test_diff_and_doc():
    d = P.diff({"XXP_MODEL_CONF": 0.3}, {"XXP_MODEL_CONF": "0.30", "XXP_LIGHT_PORT": "COM4"})
    assert [p.key for p, _, _ in d] == ["XXP_LIGHT_PORT"]
    md = P.doc_markdown()
    assert all(f"`{p.key}`" in md for p in P.REGISTRY)
    assert "123456" not in md                      # 密码不出现在文档里


def test_homography_config_param_is_honoured(tmp_path, monkeypatch):
    import json
    import numpy as np
    from Algorithm.Regis_Fusion import homography_loader as HL
    H = {"H1_to_ref": np.diag([2.0, 2.0, 1.0]).tolist(), "H3_to_ref": np.eye(3).tolist()}
    (tmp_path / "h.json").write_text(json.dumps(H), encoding="utf-8")
    monkeypatch.setenv("XXP_HOMOGRAPHY_CONFIG", str(tmp_path / "h.json"))
    H1, _ = HL.load_homography_matrices()
    assert H1[0, 0] == 2.0


def test_align_tolerance_param(monkeypatch):
    from Algorithm import camera_align as CA
    m = {"焦后": {"center_px": [25.0, 0.0], "drift_px": [0.0, 0.0], "n": 3, "spread_px": [1, 1]},
         "焦前": {"center_px": [0.0, 0.0], "drift_px": [0.0, 0.0], "n": 3, "spread_px": [1, 1]}}
    assert CA.verdict(m)[0]["level"] == "预警"
    monkeypatch.setenv("XXP_ALIGN_CENTER_TOL_PX", "30")
    assert CA.verdict(m)[0]["level"] == "通过"
    assert "✓" in CA.live_text(m).split("；")[0]


# --------------------------------------------------------------------------- 界面

@pytest.fixture(scope="module")
def app():
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PyQt5.QtWidgets import QApplication
    return QApplication.instance() or QApplication(sys.argv)


def test_param_editor_edit_validate_save(app, tmp_path):
    from window.param_editor import ParamEditor, C_SOURCE
    f = tmp_path / "params.local.yaml"
    env = {"XXP_LIGHT_PORT": "COM9", P.EXTERNAL_ENV: "XXP_LIGHT_PORT"}
    ed = ParamEditor(path=f, environ=env, ask=False)
    assert ed.table.rowCount() == len(P.REGISTRY)
    row = {p.key: i for i, p in enumerate(P.REGISTRY)}
    assert not ed._widgets["XXP_LIGHT_PORT"].isEnabled()              # 外部设置的不能改
    assert ed.table.item(row["XXP_LIGHT_PORT"], C_SOURCE).text() == "外部"
    ed.set_value("XXP_MODEL_CONF", "2.0")                             # 越界
    assert "XXP_MODEL_CONF" in ed._errors and not ed.btn_save.isEnabled() and not ed.save()
    ed.set_value("XXP_MODEL_CONF", "0.3")
    ed.set_value("XXP_MODEL_KEY", "old")
    ed.set_value("XXP_STAGE2", "1")
    ed.set_value("XXP_RESULT_ROOT", r"D:\r")
    assert ed.pending() == {"XXP_MODEL_CONF": 0.3, "XXP_MODEL_KEY": "old", "XXP_STAGE2": True, "XXP_RESULT_ROOT": r"D:\r"}
    assert ed.table.item(row["XXP_MODEL_CONF"], C_SOURCE).text() == "未保存"
    assert ed.save()
    assert P.read_file(f)[0] == {"XXP_MODEL_CONF": 0.3, "XXP_MODEL_KEY": "old", "XXP_STAGE2": True, "XXP_RESULT_ROOT": r"D:\r"}
    assert not ed.pending() and ed.table.item(row["XXP_MODEL_CONF"], C_SOURCE).text() == "文件"
    assert "XXP_MODEL_CONF" in ed.running_differs()                   # 已保存、重启后生效
    ed.table.selectRow(row["XXP_MODEL_KEY"])
    ed.reset_selected()
    assert ed.pending() == {"XXP_MODEL_KEY": "new"}
    ed.only_changed.setChecked(True)
    visible = [p.key for p in P.REGISTRY if not ed.table.isRowHidden(row[p.key])]
    assert set(visible) == {"XXP_MODEL_CONF", "XXP_STAGE2", "XXP_RESULT_ROOT", "XXP_MODEL_KEY", "XXP_LIGHT_PORT"}
    ed.only_changed.setChecked(False)
    ed.search.setText("检测置信度")
    assert [p.key for p in P.REGISTRY if not ed.table.isRowHidden(row[p.key])] == ["XXP_MODEL_CONF"]


def test_param_editor_export_load_compare(app, tmp_path):
    from window.param_editor import ParamEditor
    a = ParamEditor(path=tmp_path / "a.yaml", environ={P.EXTERNAL_ENV: ""}, ask=False)
    a.set_value("XXP_MOTION_IP", "192.168.0.99")
    a.save()
    exp = a.export_to_file(str(tmp_path / "export.yaml"))
    assert len(P.read_file(Path(exp))[0]) == len(P.REGISTRY)           # 导出全部（含默认值）
    b = ParamEditor(path=tmp_path / "b.yaml", environ={P.EXTERNAL_ENV: ""}, ask=False)
    d = b.compare_with_file(exp)
    assert [p.key for p, _, _ in d] == ["XXP_MOTION_IP"]
    assert b.load_from_file(exp) == 1 and b.pending() == {"XXP_MOTION_IP": "192.168.0.99"}


def test_param_editor_model_candidates(app, tmp_path):
    from window.param_editor import ParamEditor
    (tmp_path / "v31.engine").write_bytes(b"x")
    (tmp_path / "v33.engine").write_bytes(b"x")
    (tmp_path / "note.txt").write_bytes(b"x")
    ed = ParamEditor(path=tmp_path / "p.yaml", environ={P.EXTERNAL_ENV: ""}, ask=False)
    ed.set_value("XXP_MODEL_PATH_NEW", str(tmp_path / "v31.engine"))
    ed._set_widget("XXP_MODEL_PATH_NEW", str(tmp_path / "v31.engine"))
    cb = ed._widgets["XXP_MODEL_PATH_NEW"].combo
    items = [cb.itemText(i) for i in range(cb.count())]
    assert str(tmp_path / "v33.engine") in items and not any(i.endswith("note.txt") for i in items)


class _Host:
    def __init__(self):
        self.calls = []
        self.busy = ""

    def __getattr__(self, name):
        if name in ("selfCheckClicked", "scanCompClicked", "scanCompUndoClicked", "alignClicked",
                    "openDebugWindow", "initConfigUI", "request_restart"):
            return lambda: self.calls.append(name)
        raise AttributeError(name)

    def is_busy(self):
        return self.busy


def test_admin_console_routes_commands_and_shows_results(app, tmp_path):
    from window.admin_console import AdminConsole, PAGES
    h = _Host()
    c = AdminConsole(h, params_path=tmp_path / "p.yaml", ask=False)
    assert [c.nav.item(i).text() for i in range(c.nav.count())] == PAGES
    c.btn_self_check.click(); c.btn_align.click(); c.btn_comp.click(); c.btn_comp_undo.click()
    assert h.calls == ["selfCheckClicked", "alignClicked", "scanCompClicked", "scanCompUndoClicked"]
    c.on_debug_msg("align", {"running": True, "text": "对中：焦后 中心 x+3 y-2 px ✓"})
    assert c.btn_align.text() == "停止对中" and not c.btn_comp.isEnabled() and "x+3" in c.lbl_align.text()
    h.busy = "检测进行中，请先停止"
    c.btn_align.click()                                     # 对中运行中再点 = 停止，不被“忙”拦住
    assert h.calls[-1] == "alignClicked"
    c.on_debug_msg("align", {"running": False, "text": "对中检查已停止"})
    c.btn_comp.click()
    assert h.calls[-1] == "alignClicked" and "检测进行中" in c.lbl_comp.text()
    c.on_debug_msg("scan_comp", {"ok": True, "text": "拍摄位置补偿已生成"})
    assert "已生成" in c.lbl_comp.text()
    c.on_debug_msg("self_check", {"text": "自检预警", "items": [
        {"name": "焦前相机对中", "level": "预警", "detail": "x-28 y+45"}, {"name": "焦面亮度", "level": "通过"}]})
    assert "焦前相机对中" in c.lbl_self_check.text() and "焦面亮度" not in c.lbl_self_check.text()
    c.params.restart_requested.emit()
    assert h.calls[-1] == "request_restart"
    c.nav.setCurrentRow(PAGES.index("系统信息"))
    assert "模型文件" in c.info.toPlainText() and "参数文件" in c.info.toPlainText()


def test_admin_console_offline_alignment_check_runs_tool(app, tmp_path):
    from window.admin_console import AdminConsole
    c = AdminConsole(_Host(), params_path=tmp_path / "p.yaml", ask=False)
    c.align_dir.setText(str(tmp_path))                     # 空目录：工具应正常结束并说明没有数据
    c.run_align_check()
    assert c._proc.waitForFinished(120000)
    app.processEvents()
    out = c.align_out.toPlainText()
    assert "完成（退出码" in out
