# -*- coding: utf-8 -*-
"""生成学习版安装包 FOCtekAOI_学习版_Setup_<版本>.exe（在开发机上运行）。

    python installer/build_installer.py                 # 默认参数
    python installer/build_installer.py --scene <整盘图片目录> --out D:/FTK/FOCtekAOI_build

步骤：
  1. 程序：xxp_ui 里 git 跟踪的文件（不含 _bak、临时文件），去掉测试、旧权重、压缩包，只留 deploy/weights/best.pt；
  2. Python：嵌入式 Python 3.12（华为云镜像，失败换 npmmirror），加 pip 安装包（清华镜像）；
  3. MySQL：本机免安装版精简（只留运行需要的程序和 share；国内镜像只有到 8.0.29 的旧版，所以随包带）；
  4. 整盘图片：pos{孔}_surface{面}_{焦前|焦面|焦后}.jpg，144 孔 × 2 面 × 3 焦面 = 864 张；
  5. 说明书：docs/使用说明书/*.pdf|*.html；
  6. 用 Inno Setup（npmmirror 上的 innosetup-compiler）编译。
运行库（torch 等，约 350 MB）不放进安装包，安装时由 setup_env.py 从国内镜像下载。
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP_SRC = HERE.parent                                    # xxp_ui
TOOLS = Path(os.environ.get("XXP_BUILD_TOOLS", "D:/FTK/tools"))
CACHE = TOOLS / "installer_cache"
PY_VER = "3.12.10"
PY_URLS = [
    f"https://mirrors.huaweicloud.com/python/{PY_VER}/python-{PY_VER}-embed-amd64.zip",
    f"https://registry.npmmirror.com/-/binary/python/{PY_VER}/python-{PY_VER}-embed-amd64.zip",
]
PIP_INDEX = ["https://pypi.tuna.tsinghua.edu.cn/simple", "https://mirrors.aliyun.com/pypi/simple/"]
ISCC_URL = "https://registry.npmmirror.com/innosetup-compiler/-/innosetup-compiler-6.3.1.tgz"

EXCLUDE_PREFIX = ("tests_", "weights/", "deploy/", "_bak", "datasets/", "results/", "logs/", "sil_data/", "stage/",
                  "__pycache__/", "installer/build/", "Algorithm/demo_img/", "Algorithm/result/",
                  "docs/使用说明书/img/")
EXCLUDE_SUFFIX = (".rar", ".zip", ".7z", ".pyc", ".engine", ".onnx", ".torchscript", ".log", ".bak")
KEEP = ("deploy/weights/best.pt",)
MYSQL_BIN_KEEP = ("mysqld.exe", "mysql.exe", "mysqladmin.exe", "mysqldump.exe")


def log(msg):
    print(msg, flush=True)


def download(urls, dest: Path) -> Path:
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    for u in urls:
        try:
            log(f"  下载 {u}")
            tmp = dest.with_suffix(dest.suffix + ".part")
            with urllib.request.urlopen(u, timeout=120) as r, open(tmp, "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
            tmp.replace(dest)
            return dest
        except Exception as e:  # noqa: BLE001
            log(f"  失败：{e}")
    raise SystemExit(f"下载失败：{dest.name}")


def tracked_files() -> list:
    out = subprocess.run(["git", "ls-files", "-z", "."], cwd=APP_SRC, capture_output=True, check=True).stdout
    files = [f for f in out.decode("utf-8").split("\0") if f]
    keep = []
    for f in files:
        if f in KEEP:
            keep.append(f)
            continue
        if f.startswith(EXCLUDE_PREFIX) or "/__pycache__/" in f or f.endswith(EXCLUDE_SUFFIX):
            continue
        if "/_bak" in f or f.startswith("_") and f.endswith((".bat", ".py")):
            continue
        keep.append(f)
    # 新加、还没提交的安装包相关文件也要带上
    for extra in ("installer/setup_env.py", "installer/home_launch.py", "installer/requirements-home.txt",
                  "installer/安装前请读.txt", "installer/manual_shots.py", "window/toolbox.py"):
        if (APP_SRC / extra).exists() and extra not in keep:
            keep.append(extra)
    for p in (APP_SRC / "ui" / "icons" / "tabler").glob("*"):
        rel = p.relative_to(APP_SRC).as_posix()
        if rel not in keep:
            keep.append(rel)
    return keep


DEMO_RECIPE = """# 学习版示例料号（build_installer.py 生成）
version: 1
part_no: DEMO-0800
name: 示例平凸透镜 Φ8（学习版）
customer: 示例
note: 学习版自带，检测模型用 deploy/weights/best.pt
updated_at: ''
updated_by: installer
params:
  XXP_MODEL_KEY: old
  XXP_MODEL_PATH: deploy/weights/best.pt
  XXP_MODEL_CONF: 0.25
  XXP_CIRCLE_GEOM: constrain
"""


def stage_app(stage: Path):
    dst = stage / "app"
    files = tracked_files()
    for f in files:
        s = APP_SRC / f
        if not s.is_file():
            continue
        d = dst / f
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(s, d)
    log(f"  程序文件 {len(files)} 个")
    # 配方文件随现场而定（.gitignore 不提交）；学习版带一个能直接用的示例料号（.pt 模型、不依赖工厂路径）
    rd = dst / "configs" / "recipes"
    rd.mkdir(parents=True, exist_ok=True)
    (rd / "DEMO-0800.yaml").write_text(DEMO_RECIPE, encoding="utf-8")


def fetch_pip_wheel() -> Path:
    """从国内 PyPI 镜像的 simple 页面找最新的 pip-*-py3-none-any.whl 直接下载（不依赖本机 pip）。"""
    import re
    from urllib.parse import urljoin
    for idx in PIP_INDEX:
        try:
            page_url = idx.rstrip("/") + "/pip/"
            html = urllib.request.urlopen(page_url, timeout=60).read().decode("utf-8", "replace")
            links = re.findall(r'href="([^"]*?(pip-(\d+(?:\.\d+)*)-py3-none-any\.whl)[^"]*)"', html)
            if not links:
                continue
            href, name, _ = max(links, key=lambda t: [int(x) for x in t[2].split(".")])
            return download([urljoin(page_url, href)], CACHE / name)
        except Exception as e:  # noqa: BLE001
            log(f"  {idx} 失败：{e}")
    raise SystemExit("下载 pip 安装包失败")


def stage_python(stage: Path):
    z = download(PY_URLS, CACHE / f"python-{PY_VER}-embed-amd64.zip")
    dst = stage / "python"
    with zipfile.ZipFile(z) as zf:
        zf.extractall(dst)
    tag = "".join(PY_VER.split(".")[:2])
    pth = dst / f"python{tag}._pth"
    pth.write_text(f"python{tag}.zip\n.\nLib\\site-packages\n..\\app\nimport site\n", encoding="utf-8")
    boot = dst / "_bootstrap"
    boot.mkdir(exist_ok=True)
    whl = sorted(CACHE.glob("pip-*.whl"))
    if not whl:
        whl = [fetch_pip_wheel()]
    shutil.copy2(whl[-1], boot / whl[-1].name)
    log(f"  嵌入式 Python {PY_VER} + {whl[-1].name}")


def find_mysql(explicit: str = "") -> Path:
    if explicit:
        return Path(explicit)
    for name in ("mysql-8.2.0-winx64", "mysql-8.0.44-winx64"):
        p = TOOLS / name
        if (p / "bin" / "mysqld.exe").exists():
            return p
    raise SystemExit("找不到 MySQL 免安装版，请用 --mysql 指定")


def stage_mysql(stage: Path, home: Path):
    dst = stage / "mysql"
    (dst / "bin").mkdir(parents=True, exist_ok=True)
    for f in (home / "bin").iterdir():
        n = f.name.lower()
        if n in MYSQL_BIN_KEEP or (n.endswith(".dll") and "debug" not in n):
            shutil.copy2(f, dst / "bin" / f.name)
    shutil.copytree(home / "share", dst / "share", dirs_exist_ok=True)
    for f in ("LICENSE", "README"):
        if (home / f).exists():
            shutil.copy2(home / f, dst / f)
    log(f"  MySQL {home.name}（精简）")


def stage_scene(stage: Path, scene: Path):
    dst = stage / "data" / "示例整盘"
    dst.mkdir(parents=True, exist_ok=True)
    n = 0
    for f in sorted(scene.glob("pos*_surface*_*.jpg")):
        shutil.copy2(f, dst / f.name)
        n += 1
    if n == 0:
        raise SystemExit(f"整盘图片目录里没有 pos*_surface*_*.jpg：{scene}")
    (dst / "说明.txt").write_text(
        "一整盘（144 片）的原始图像：每片上下两面，每面三台相机（焦前 / 焦面 / 焦后）。\n"
        "文件名 pos{孔号}_surface{1=上表面,2=下表面}_{焦前|焦面|焦后}.jpg。\n"
        "检测软件的仿真相机从这里取图；工具箱「判图（示例整盘）」也直接打开这个文件夹。\n"
        f"来源：{scene.name}（工厂第 8 轮实拍）。\n", encoding="utf-8")
    log(f"  整盘图片 {n} 张")


V31_DEFAULT = Path(r"D:/FTK/光学表面瑕疵检测_runs/yolo11m_defect_v31_tile/weights/best.pt")


def stage_review(stage: Path, weights: str = ""):
    """OK 片复核：带上 v31 预筛模型，并给示例整盘预先算好模型框和算法辅助（学生打开就有框）。"""
    w = Path(weights) if weights else V31_DEFAULT
    if not w.is_file():
        log(f"  [警告] 没有 v31 模型 {w}：复核工具改用 deploy/weights/best.pt 预筛")
        w = APP_SRC / "deploy" / "weights" / "best.pt"
    else:
        d = stage / "app" / "weights" / "v31_best.pt"
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(w, d)
        log(f"  v31 预筛模型 {w.stat().st_size / 2**20:.0f} MB")
    sys.path.insert(0, str(APP_SRC / "tools"))
    import ok_review_precompute as PC
    r = PC.precompute(stage / "data" / "示例整盘", stage / "data" / "示例整盘_复核缓存", weights=str(w),
                      log=lambda m: log("  " + m))
    if r["images"] == 0:
        raise SystemExit("示例整盘没有焦面图，预筛失败")


def stage_manual(stage: Path):
    """docs/使用说明书/*.md → 单文件 HTML + PDF（installer/make_manual.py）。"""
    sys.path.insert(0, str(HERE))
    import make_manual
    made = make_manual.build(stage / "说明书")
    log(f"  说明书 {len(made)} 个文件")


def make_icon(stage: Path):
    """程序图标：Tabler 显微镜图标（深青色圆底白色线条），多尺寸 .ico。
    只用 PIL 按 SVG 的线段 / 圆弧画（不依赖 Qt 和屏幕，锁屏 / 远程会话下也能构建）。"""
    from PIL import Image, ImageDraw
    S = 1024                       # 先画大图再缩小，边缘平滑
    k = S / 256 * 160 / 24         # 图标 24 单位 → 圆底中间 160/256 的区域
    o = S / 256 * 48
    w = int(round(2 * k))          # Tabler 线宽 2
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse([S * 8 / 256, S * 8 / 256, S * 248 / 256, S * 248 / 256], fill=(0x0E, 0x7C, 0x86, 255))
    P = lambda x, y: (o + x * k, o + y * k)  # noqa: E731
    white = (255, 255, 255, 255)
    lines = [[(5, 21), (19, 21)], [(6, 18), (8, 18)], [(7, 18), (7, 21)],
             [(9, 11), (12, 14), (18, 8), (15, 5), (9, 11)], [(10.5, 12.5), (9, 14)], [(17, 3), (20, 6)]]
    for pts in lines:
        xy = [P(*q) for q in pts]
        d.line(xy, fill=white, width=w, joint="curve")
        for x, y in xy:            # 圆头
            d.ellipse([x - w / 2, y - w / 2, x + w / 2, y + w / 2], fill=white)
    cx, cy = P(12, 15)             # 圆弧 M12 21 a6 6 0 0 0 3.715 -10.712：圆心 (12,15)，半径 6
    r = 6 * k
    d.arc([cx - r - w / 2, cy - r - w / 2, cx + r + w / 2, cy + r + w / 2], -51.7, 90, fill=white, width=w)
    for x, y in (P(12, 21), P(15.715, 10.288)):
        d.ellipse([x - w / 2, y - w / 2, x + w / 2, y + w / 2], fill=white)
    im.resize((256, 256), Image.LANCZOS).save(
        stage / "app.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def find_iscc(explicit: str = "") -> Path:
    if explicit:
        return Path(explicit)
    for p in (TOOLS / "innosetup_dl" / "package" / "bin" / "ISCC.exe",
              Path("C:/Program Files (x86)/Inno Setup 6/ISCC.exe")):
        if p.exists():
            return p
    tgz = download([ISCC_URL], CACHE / "innosetup-compiler-6.3.1.tgz")
    out = TOOLS / "innosetup_dl"
    with tarfile.open(tgz) as t:
        t.extractall(out)
    return out / "package" / "bin" / "ISCC.exe"


def git_version() -> str:
    try:
        h = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=APP_SRC, capture_output=True, text=True).stdout.strip()
        d = subprocess.run(["git", "log", "-1", "--format=%cd", "--date=format:%Y%m%d"], cwd=APP_SRC,
                           capture_output=True, text=True).stdout.strip()
        return f"{d}.{h}" if h else "dev"
    except Exception:
        return "dev"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", default="", help="整盘图片目录（默认 configs/twin.yaml 里的 scene.dir）")
    ap.add_argument("--out", default="D:/FTK/FOCtekAOI_build")
    ap.add_argument("--mysql", default="")
    ap.add_argument("--iscc", default="")
    ap.add_argument("--version", default="")
    ap.add_argument("--review-weights", default="", help="OK 片复核预筛用的 v31 模型（默认 D:/FTK/光学表面瑕疵检测_runs/...）")
    ap.add_argument("--stage-only", action="store_true", help="只准备文件，不编译安装包（测试用）")
    a = ap.parse_args()

    out = Path(a.out)
    stage = out / "stage"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    scene = Path(a.scene) if a.scene else None
    if scene is None:
        sys.path.insert(0, str(APP_SRC))
        from xxp_platform.sim_factory.world import load_twin_config
        scene = Path(load_twin_config()["scene"]["dir"])
    ver = a.version or git_version()
    log(f"[1/6] 程序 → {stage}")
    stage_app(stage)
    log("[2/6] Python")
    stage_python(stage)
    log("[3/6] MySQL")
    stage_mysql(stage, find_mysql(a.mysql))
    log(f"[4/6] 整盘图片 {scene}")
    stage_scene(stage, scene)
    log("[4b] OK 片复核：v31 模型 + 示例整盘预筛")
    stage_review(stage, a.review_weights)
    log("[5/6] 说明书")
    stage_manual(stage)
    (stage / "userdata").mkdir(exist_ok=True)
    make_icon(stage)
    (stage / "版本.txt").write_text(f"FOCtek AOI 学习版 {ver}\n", encoding="utf-8")
    if a.stage_only:
        log("只准备文件（--stage-only），完成。")
        return
    log("[6/6] 编译安装包")
    iscc = find_iscc(a.iscc)
    shutil.copy2(HERE / "ChineseSimplified.isl", stage / "ChineseSimplified.isl")
    cmd = [str(iscc), f"/DAppVersion={ver}", f"/DStageDir={stage}", f"/DOutDir={out}", "/Qp", str(HERE / "FOCtekAOI.iss")]
    log("  " + " ".join(cmd))
    subprocess.run(cmd, check=True)
    exe = sorted(out.glob("FOCtekAOI_*Setup*.exe"), key=lambda p: p.stat().st_mtime)[-1]
    h = hashlib.sha256(exe.read_bytes()).hexdigest()
    (out / (exe.name + ".sha256.txt")).write_text(f"{h}  {exe.name}\n", encoding="utf-8")
    log(f"完成：{exe}（{exe.stat().st_size / 1e6:.0f} MB）\nSHA256 {h}")


if __name__ == "__main__":
    main()
