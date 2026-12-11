"""工厂孪生 SIL 测试。

    .venv_twin\\Scripts\\python.exe -m pytest tests_twin -v -p no:cacheprovider
标记：
    debugui  驱动工厂 Debug_UI（需要 Python ≥ 3.12，工厂代码用了 3.12 的 f-string 语法）
    mysql    需要本机 MySQL（tools/sil_mysql.py start）
    twin_e2e 整机三进程跑一整盘（慢，约 5–10 分钟）
"""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
sys.pycache_prefix = str(ROOT / "sil_data" / "twin" / "pycache")   # 不改动仓库里提交的 .pyc
from xxp_platform.sim_factory.install import qt_plugin_env  # noqa: E402

qt_plugin_env()

def _pick_scene() -> Path:
    """XXP_TWIN_SCENE 优先；否则按 install.SCENE_FALLBACKS 顺序取第一个存在的整盘场景（E 盘第 8 轮 → … → 本机 D 盘）。"""
    if os.environ.get("XXP_TWIN_SCENE"):
        return Path(os.environ["XXP_TWIN_SCENE"])
    for d in [r"E:/20261204_175539_8/20261204_175539_553/融合结果/pre_fusion_images",
              r"E:/20261204_181021_9/20261204_181021_888/融合结果/pre_fusion_images",
              r"D:/FTK/源数据/整盘三焦面原图/6月盘_原名6月份-后面两列之内ok"]:
        if (Path(d) / "pos1_surface1_焦面.jpg").exists():
            return Path(d)
    return Path(r"E:/20261204_175539_8/20261204_175539_553/融合结果/pre_fusion_images")


SCENE = _pick_scene()
# 元件基本居中的整盘场景（6 月盘）。自检“正常”用例要求不切边；12-04 第 8/9 轮实拍本身就偏约 60 px、确实切边，
# E 盘接上时 SCENE 会选到它，自检判“不通过”是对的。没有 6 月盘时退回 SCENE。
_CENTERED = Path(r"D:/FTK/源数据/整盘三焦面原图/6月盘_原名6月份-后面两列之内ok")
CENTERED_SCENE = _CENTERED if (_CENTERED / "pos1_surface1_焦面.jpg").exists() else SCENE

# 场景图要配“拍摄当时”的配准矩阵。仓库里的 homography_config.json 已按 12-04 第 8 轮重新精修（2026-12-11），
# 6 月盘是在那之前拍的，用 9-21 标定的旧矩阵（固定在 tests_twin/data/）。第 8/9 轮场景用仓库里的当前矩阵。
JUNE_H = ROOT / "tests_twin" / "data" / "homography_20260921_june_scene.json"
if SCENE == _CENTERED and not os.environ.get("XXP_HOMOGRAPHY_CONFIG"):
    os.environ["XXP_HOMOGRAPHY_CONFIG"] = str(JUNE_H)
WEIGHTS = ROOT / "deploy" / "weights" / "best.pt"


def have_scene():
    return (SCENE / "pos1_surface1_焦面.jpg").exists()


def mysql_up():
    """本机 MySQL 没开就用 tools/sil_mysql.py 启动（找不到 MySQL 程序时返回 False，相关测试跳过）。"""
    import socket
    with socket.socket() as s:
        s.settimeout(0.5)
        if s.connect_ex(("127.0.0.1", 3306)) == 0:
            return True
    try:
        sys.path.insert(0, str(ROOT / "tools"))
        import sil_mysql
        sil_mysql.start()
        return True
    except BaseException as e:  # noqa: BLE001  SystemExit 也算启动失败
        print(f"[tests_twin] MySQL 启动失败：{e}")
        return False


def pytest_configure(config):
    for m in ("debugui: 驱动工厂 Debug_UI（Python ≥ 3.12）", "mysql: 需要本机 MySQL",
              "twin_e2e: 整机三进程跑一整盘（慢）", "scene: 需要场景图（E 盘第 8 轮）"):
        config.addinivalue_line("markers", m)


def pytest_collection_modifyitems(config, items):
    need_db = any("mysql" in it.keywords or "twin_e2e" in it.keywords for it in items)
    db_ok = mysql_up() if need_db else True
    for it in items:
        if "debugui" in it.keywords and sys.version_info < (3, 12):
            it.add_marker(pytest.mark.skip(reason="工厂 debug_liubo_all.py 需要 Python ≥ 3.12"))
        if ("scene" in it.keywords or "twin_e2e" in it.keywords) and not have_scene():
            it.add_marker(pytest.mark.skip(reason=f"场景图不存在：{SCENE}"))
        if ("mysql" in it.keywords or "twin_e2e" in it.keywords) and not db_ok:
            it.add_marker(pytest.mark.skip(reason="本机 MySQL 未运行（python tools/sil_mysql.py start）"))


@pytest.fixture
def make_world(tmp_path):
    """新建一个独立的 SimWorld（覆盖全局单例），参数可改。"""
    from xxp_platform.sim_factory import world as W

    def _make(time_scale=0.02, **over):
        cfg = W.load_twin_config()
        cfg["time_scale"] = time_scale
        cfg["log_dir"] = str(tmp_path / "simlog")
        cfg["scene"]["dir"] = str(SCENE)
        cfg["focus_table"]["csv"] = str(tmp_path / "focus.csv")
        cfg["optics"]["ref_exposure_us"] = {"DA3827093": 40000, "DA3562117": 20000, "DA3562103": 7000}
        for k, v in over.items():
            sect, key = k.split("__")
            cfg[sect][key] = v
        w = W.reset_world(cfg)
        for sn, c in w.cameras.items():
            c.exposure_us = float(cfg["optics"]["ref_exposure_us"][sn])   # 从参考曝光开始
        return w

    yield _make
    from xxp_platform.sim_factory import world as W2
    if W2._WORLD is not None:
        W2._WORLD.close()
    W2._WORLD = None


_QAPP = None


@pytest.fixture(scope="session", autouse=True)
def qapp():
    """整个测试会话只建一个 QApplication。各测试自己建的局部 QApplication 在函数结束时被回收，
    之后的工厂界面 / Debug_UI 里的 QTimer 会报 “wrapped C/C++ object has been deleted”。"""
    global _QAPP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt5.QtWidgets import QApplication
    _QAPP = QApplication.instance() or QApplication(sys.argv)
    yield _QAPP
