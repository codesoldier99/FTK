"""工厂检测软件测试的公共设置。

运行（用工厂同一个虚拟环境）：
    D:\\FTK\\福特科结题\\AOI\\.venv\\Scripts\\python.exe -m pytest tests_factory -v
只跑快速单元测试：  -m "not realdata and not e2e"
真实数据位于 E 盘（第 7/8/9 轮同一盘扫描）；不在时相关测试自动跳过。
"""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

def _first_existing(*cands):
    for c in cands:
        if Path(c).exists():
            return Path(c)
    return Path(cands[0])


RAW_RUNS = {
    7: Path(os.environ.get("XXP_TEST_RUN7") or _first_existing(r"E:/333/20261204_160321_485",
                                                             r"E:/12月04-多批次测试/20261204_160321_485")),
    8: Path(os.environ.get("XXP_TEST_RUN8", r"E:/20261204_175539_8/20261204_175539_553")),
    9: Path(os.environ.get("XXP_TEST_RUN9", r"E:/20261204_181021_9/20261204_181021_888")),
}
WEIGHTS = Path(os.environ.get("XXP_TEST_WEIGHTS", str(ROOT / "deploy" / "weights" / "best.pt")))


def pre_fusion(rnd, pos, surf, kind):
    return RAW_RUNS[rnd] / "融合结果" / "pre_fusion_images" / f"pos{pos}_surface{surf}_{kind}.jpg"


def have_real_data():
    return all(pre_fusion(r, 1, 1, "焦面").exists() for r in RAW_RUNS)


def pytest_configure(config):
    config.addinivalue_line("markers", "realdata: 需要 E 盘第 7/8/9 轮原图")
    config.addinivalue_line("markers", "e2e: 端到端（真实模型 + 检测流程），较慢")


def pytest_collection_modifyitems(config, items):
    skip_data = pytest.mark.skip(reason="E 盘真实数据不存在")
    skip_w = pytest.mark.skip(reason=f"模型权重不存在: {WEIGHTS}")
    for it in items:
        if ("realdata" in it.keywords or "e2e" in it.keywords) and not have_real_data():
            it.add_marker(skip_data)
        if "e2e" in it.keywords and not WEIGHTS.exists():
            it.add_marker(skip_w)
