"""配方（料号）系统（xxp_platform/recipes.py + window/recipe_ui.py，2026-12-09）。

- 配方只存产品参数；机器参数写进配方被忽略；程序目录下的路径存相对路径
- 启动时优先级：外部环境变量 > 当前料号配方 > 本机参数文件 > 默认值；配方缺失不影响开机
- 参数表标出“配方”来源并锁定，配方页可编辑并保存
- 主界面“料号”：选料号 → 写本机参数文件 → 重启；检测中不能切换
- 重启用应用参数之前的环境（否则新选的料号 / 新保存的参数不生效）
"""
import os
import re
import sys
from pathlib import Path

import pytest

from conftest import ROOT

from xxp_platform import params as P
from xxp_platform import recipes as R


@pytest.fixture
def setup(tmp_path):
    d = tmp_path / "recipes"
    pf = tmp_path / "params.local.yaml"
    env = {P.FILE_ENV: str(pf), R.DIR_KEY: str(d)}
    return d, pf, env


def _recipe(d, part, **vals):
    r = R.Recipe(part_no=part, name=f"{part} 名称", params=vals)
    R.save(r, d, by="test")
    return r


# ---------------------------------------------------------------------------- 文件

def test_product_and_machine_split():
    keys = set(R.product_keys())
    for k in ("XXP_MODEL_CONF", "XXP_MODEL_PATH_NEW", "XXP_EXPOSURE_FOCU", "XXP_SCAN_START_X",
              "XXP_FOCUS_UPPER", "XXP_FOCUS_TABLE", "XXP_FUSION_ORIENT", "XXP_CIRCLE_FAIL_NG"):
        assert k in keys, k
    for k in ("XXP_RESULT_ROOT", "XXP_STAGE_ADDR", "XXP_DB_PASSWORD", "XXP_RECIPE", "XXP_RECIPE_DIR",
              "XXP_SELF_CHECK_REQUIRED", "XXP_DEBUG_SKIN"):
        assert k not in keys, k


def test_save_load_roundtrip_and_portable_paths(setup):
    d, _, _ = setup
    model = str(ROOT / "deploy" / "weights" / "v33.engine")
    _recipe(d, "PCX-0800", XXP_MODEL_CONF=0.3, XXP_EXPOSURE_FOCU=6500, XXP_MODEL_PATH_NEW=model)
    text = (d / "PCX-0800.yaml").read_text(encoding="utf-8")
    assert "deploy/weights/v33.engine" in text and str(ROOT) not in text, "程序目录下的路径应存相对路径"
    assert "XXP_RESULT_ROOT" not in text, "配方里不应有机器参数"
    r = R.load("PCX-0800", d)
    assert r.name == "PCX-0800 名称" and r.updated_by == "test" and not r.problems
    assert r.value("XXP_MODEL_CONF") == 0.3 and r.value("XXP_EXPOSURE_FOCU") == 6500
    assert r.value("XXP_MODEL_PATH_NEW") == model
    assert set(r.params) == set(R.product_keys()), "配方存全量产品参数"
    assert [x.part_no for x in R.list_recipes(d)] == ["PCX-0800"]


def test_machine_params_in_recipe_are_ignored(setup):
    d, _, _ = setup
    d.mkdir()
    (d / "X1.yaml").write_text("part_no: X1\nparams:\n  XXP_MODEL_CONF: 0.4\n  XXP_STAGE_ADDR: 1.2.3.4\n"
                               "  XXP_NOPE: 1\n  XXP_EXPOSURE_BACK: abc\n", encoding="utf-8")
    r = R.load("X1", d)
    assert r.params == {"XXP_MODEL_CONF": 0.4}
    text = "\n".join(r.problems)
    assert "XXP_STAGE_ADDR" in text and "机器参数" in text and "XXP_NOPE" in text and "XXP_EXPOSURE_BACK" in text


@pytest.mark.parametrize("bad", ["", " ", "../x", "a/b", "a\\b", "-x", "a" * 65, "x:y"])
def test_invalid_part_numbers(bad):
    assert not R.valid_part_no(bad)[0]
    with pytest.raises(ValueError):
        R.save(R.Recipe(part_no=bad))


def test_delete_keeps_a_copy(setup):
    d, _, _ = setup
    _recipe(d, "DEL-1")
    assert R.delete("DEL-1", d)
    assert not (d / "DEL-1.yaml").exists() and (d / "DEL-1.yaml.deleted").exists()
    assert R.list_recipes(d) == []


# ---------------------------------------------------------------------------- 启动时生效

def test_apply_precedence(setup):
    d, pf, env = setup
    _recipe(d, "A", XXP_MODEL_CONF=0.4, XXP_EXPOSURE_FOCU=5000, XXP_SCAN_START_X=-11.0)
    P.write_file(pf, {"XXP_RECIPE": "A", "XXP_MODEL_CONF": 0.3, "XXP_RESULT_ROOT": "D:/r"})
    env["XXP_EXPOSURE_FOCU"] = "9000"                          # 外部（bat / 测试）设置的优先
    r = P.apply_to_environ(pf, env)
    assert r["recipe"] == "A" and not r["errors"]
    assert env["XXP_MODEL_CONF"] == "0.4", "配方覆盖本机参数文件"
    assert env["XXP_RESULT_ROOT"] == "D:/r", "机器参数照常来自本机参数文件"
    assert env["XXP_EXPOSURE_FOCU"] == "9000", "外部设置的不被配方覆盖"
    assert float(env["XXP_SCAN_START_X"]) == -11.0
    assert env["XXP_RECIPE_NAME"] == "A 名称"
    cur = P.current_values(env)
    assert cur["XXP_MODEL_CONF"] == 0.4


def test_missing_recipe_does_not_block_startup(setup):
    d, pf, env = setup
    P.write_file(pf, {"XXP_RECIPE": "GONE", "XXP_MODEL_CONF": 0.3})
    r = P.apply_to_environ(pf, env)
    assert env["XXP_MODEL_CONF"] == "0.3"
    assert any("GONE" in e and "不存在" in e for e in r["errors"])


def test_table_marks_recipe_source(setup):
    d, pf, env = setup
    _recipe(d, "A", XXP_MODEL_CONF=0.4)
    P.write_file(pf, {"XXP_RECIPE": "A", "XXP_RESULT_ROOT": "D:/r"})
    src = {r["param"].key: r["source"] for r in P.table(env, pf)}
    assert src["XXP_MODEL_CONF"] == "配方" and src["XXP_RESULT_ROOT"] == "文件" and src["XXP_DB_HOST"] == "默认"
    src = {r["param"].key: r["source"] for r in P.table(env, pf, with_recipe=False)}
    assert src["XXP_MODEL_CONF"] == "默认"


def test_restart_must_use_env_from_before_params_were_applied(setup):
    """重启拉起的新实例若继承已应用参数的环境，会把旧值当“外部设置”，新料号不生效。"""
    d, pf, env0 = setup
    _recipe(d, "A", XXP_MODEL_CONF=0.4)
    _recipe(d, "B", XXP_MODEL_CONF=0.6)
    R.select("A", pf)
    env1 = dict(env0)
    P.apply_to_environ(pf, env1)
    assert env1["XXP_MODEL_CONF"] == "0.4"
    R.select("B", pf)                                          # 工人切换料号 → 重启
    inherited = dict(env1)
    inherited.pop(P.EXTERNAL_ENV, None)
    P.apply_to_environ(pf, inherited)
    assert inherited["XXP_MODEL_CONF"] == "0.4", "（说明问题：继承的环境里旧值被当成外部设置）"
    fresh = dict(env0)
    P.apply_to_environ(pf, fresh)
    assert fresh["XXP_MODEL_CONF"] == "0.6" and fresh["XXP_RECIPE"] == "B"
    for f in ("main.py", "main_twin.py"):
        src = (ROOT / f).read_text(encoding="utf-8")
        assert re.search(r"_ORIG_ENV = dict\(os\.environ\)", src), f
        assert "env=_ORIG_ENV" in src, f"{f} 重启时应使用应用参数之前的环境"


def test_debug_ui_reads_acq_params():
    src = (ROOT / "window" / "debug_liubo_all.py").read_text(encoding="utf-8")
    for k in ("XXP_EXPOSURE_BACK", "XXP_EXPOSURE_FRONT", "XXP_EXPOSURE_FOCU", "XXP_SCAN_START_X",
              "XXP_SCAN_START_Y", "XXP_FOCUS_UPPER", "XXP_FOCUS_LOWER"):
        assert k in src, k


# ---------------------------------------------------------------------------- 界面

_APP = []


@pytest.fixture
def qapp():
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PyQt5.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv)
    _APP.append(app)          # 必须一直持有：QApplication 被回收会连带销毁 window.ui 里类级别的 QTimer
    return app


def test_recipe_manager_page(setup, qapp):
    from window.recipe_ui import RecipeManager
    d, pf, env = setup
    P.write_file(pf, {"XXP_MODEL_CONF": 0.33})
    m = RecipeManager(directory=d, params_path=pf, environ=env, ask=False)
    assert m.recipe is None and m.list.count() == 0
    r = m.new_recipe("PCX-0800", "平凸透镜 Φ8")
    assert r.value("XXP_MODEL_CONF") == 0.33, "新建料号取当前本机参数"
    assert m.recipe.part_no == "PCX-0800" and m.editor is not None
    rows = m.editor.table.rowCount()
    assert rows == len(R.product_keys()), "配方页只列产品参数"
    assert m.editor._source["XXP_MODEL_PATH_NEW"] == "默认", "相对路径展开后与默认值相同，不应显示为改过"
    assert m.editor._widgets["XXP_MODEL_CONF"].isEnabled(), "配方页里产品参数可编辑（不像全部参数页那样锁定）"

    m.editor.set_value("XXP_EXPOSURE_FOCU", 6200)
    m.f_note.setText("上表面镀膜")
    assert m.editor.save()
    r = R.load("PCX-0800", d)
    assert r.value("XXP_EXPOSURE_FOCU") == 6200 and r.note == "上表面镀膜" and r.name == "平凸透镜 Φ8"

    m.copy_recipe("PCX-1000")
    assert m.recipe.part_no == "PCX-1000" and R.load("PCX-1000", d).value("XXP_EXPOSURE_FOCU") == 6200
    assert m.use_recipe()
    assert R.selected_part_no(env, pf) == "PCX-1000"
    assert m.list.currentItem().text().startswith("★")
    assert not m.delete_recipe(), "当前料号不能删"
    m.refresh(select="PCX-0800")
    assert m.delete_recipe()
    assert [x.part_no for x in R.list_recipes(d)] == ["PCX-1000"]

    out = m.export_recipe(str(d.parent / "exp.yaml"))
    text = Path(out).read_text(encoding="utf-8").replace("part_no: PCX-1000", "part_no: NEW-1")
    (d.parent / "NEW-1.yaml").write_text(text, encoding="utf-8")
    imp = m.import_recipe(str(d.parent / "NEW-1.yaml"))
    assert imp is not None and R.load("NEW-1", d).value("XXP_EXPOSURE_FOCU") == 6200


def test_param_editor_locks_recipe_params(setup, qapp):
    from window.param_editor import ParamEditor
    d, pf, env = setup
    _recipe(d, "A", XXP_MODEL_CONF=0.4)
    P.write_file(pf, {"XXP_RECIPE": "A"})
    e = ParamEditor(path=pf, environ=env, ask=False)
    assert not e._widgets["XXP_MODEL_CONF"].isEnabled()
    assert "配方" in e._widgets["XXP_MODEL_CONF"].toolTip()
    assert e._widgets["XXP_RESULT_ROOT"].isEnabled()


def test_admin_console_has_recipe_page(setup, qapp, monkeypatch):
    from window.admin_console import PAGES, AdminConsole
    d, pf, env = setup
    monkeypatch.setenv(R.DIR_KEY, str(d))
    assert PAGES.index("配方（料号）") == 1

    class Host:
        def is_busy(self):
            return ""
    c = AdminConsole(Host(), params_path=pf, ask=False)
    c.nav.setCurrentRow(PAGES.index("配方（料号）"))
    assert c.stack.currentWidget() is c.recipes


def test_picker_lists_and_selects(setup, qapp):
    from window.recipe_ui import RecipePicker
    d, _, _ = setup
    _recipe(d, "A")
    _recipe(d, "B")
    p = RecipePicker(directory=d, current="B", running="A")
    assert p.list.count() == 2 and p.list.currentItem().data(0x0100) == "B"
    p.search.setText("a")
    assert p.list.count() == 1
    assert p.select("A")
    p._accept()
    assert p.part_no == "A"


def test_main_window_recipe_switch(setup, qapp, monkeypatch):
    """主界面“料号”：空闲时切换 → 写本机参数文件并请求重启；检测中拒绝。"""
    import window.ui as U
    d, pf, env = setup
    _recipe(d, "A")
    _recipe(d, "B")
    monkeypatch.setenv(P.FILE_ENV, str(pf))
    monkeypatch.setenv(R.DIR_KEY, str(d))
    monkeypatch.setenv(R.RECIPE_KEY, "A")
    monkeypatch.setenv(P.EXTERNAL_ENV, "")
    notes = []
    monkeypatch.setattr(U, "notification_manager", type("N", (), {"show_notification": staticmethod(notes.append)}))

    class Fake:
        busy = ""
        restarted = 0

        def is_busy(self):
            return self.busy

        def request_restart(self):
            self.restarted += 1
            return True

        def _refresh_recipe_label(self):
            return R.running_part_no()

    f = Fake()
    f.busy = "检测进行中，请先停止"
    assert U.MyWindow.recipeClicked(f, picker=lambda: "B") is False
    assert f.restarted == 0 and "不能切换料号" in notes[-1]
    f.busy = ""
    assert U.MyWindow.recipeClicked(f, picker=lambda: "A") is False, "选正在用的料号不重启"
    assert U.MyWindow.recipeClicked(f, picker=lambda: "B") is True
    assert f.restarted == 1 and R.selected_part_no({}, pf) == "B"
