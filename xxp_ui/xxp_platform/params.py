# -*- coding: utf-8 -*-
"""全部参数表（2026-12-09）—— 参照 Mission Planner 的 Full Parameter List。

设计
----
* 一张登记表（REGISTRY）登记软件里所有可调的运行参数：名字、分组、类型、默认值、单位、范围、说明。
  参数名就是环境变量名（XXP_* / AOI_*）：现有代码本来就从环境变量读这些值，登记表不改变任何读取点，
  只是把它们集中起来、有类型、有说明、能在界面上改、能存盘、能导入导出比较。
* 参数值存在本机文件 configs/params.local.yaml（不进 git：每台机器的路径、IP、模型不同；git pull 不会覆盖），
  文件里只存“改过的”（与默认值不同的）参数。
* 启动时 main.py 调 apply_to_environ()：把文件里的值写进环境变量，再起界面 / Debug / 检测三个进程，
  三个进程都继承同一份参数。优先级：启动前已设置的环境变量（bat、测试）> 参数文件 > 代码默认值。
  “启动前已设置”的参数在参数表里标“外部”，界面上改它不会生效，会提示。
* 参数在进程启动时读取，改完要重启软件才生效（参数表界面有“保存并重启”）。
* 新增参数：在 REGISTRY 里加一行，代码里用 os.environ.get(KEY, 默认值) 读，两处默认值必须一致
  （tests_twin/test_params.py 会检查）。

文件格式（YAML）::

    version: 1
    saved_at: '2026-12-09 15:30:00'
    params:
      XXP_RESULT_ROOT: E:/ftkpic/results
      XXP_MODEL_KEY: new

命令行::

    python -m xxp_platform.params list            # 全部参数及当前值、来源
    python -m xxp_platform.params set KEY VALUE   # 改一个（写本机参数文件）
    python -m xxp_platform.params doc             # 重新生成 docs/参数表.md
"""
from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FILE = ROOT / "configs" / "params.local.yaml"
EXTERNAL_ENV = "XXP_PARAMS_EXTERNAL"      # 启动前就设置了的参数名（逗号分隔），子进程据此显示来源
FILE_ENV = "XXP_PARAMS_FILE"              # 换一个参数文件（测试 / 多套配置）

GROUPS: List[Tuple[str, str]] = [
    ("recipe", "料号（配方）"),
    ("acq", "采图设置（随料号）"),
    ("paths", "路径与数据"),
    ("model", "检测模型"),
    ("judge", "判定规则"),
    ("fusion", "图像融合"),
    ("capture", "采图与分组"),
    ("hardware", "硬件通讯"),
    ("selfcheck", "开盘自检"),
    ("align", "三相机对中"),
    ("camqc", "相机质量监测"),
    ("scancomp", "拍摄位置补偿"),
    ("database", "数据库"),
    ("ui", "界面"),
]
GROUP_NAME = dict(GROUPS)


@dataclass(frozen=True)
class Param:
    key: str
    group: str
    label: str
    kind: str                     # dir | file | str | int | float | bool | choice
    default: Any
    desc: str = ""
    unit: str = ""
    lo: Optional[float] = None
    hi: Optional[float] = None
    choices: Tuple[Tuple[str, str], ...] = ()     # (值, 说明)
    pattern: str = ""             # file 类型：候选文件的通配符（界面下拉列出同目录的候选，如模型文件）
    secret: bool = False
    restart: bool = True          # 改后要重启（目前全部参数都在进程启动时读取）

    def choice_values(self) -> List[str]:
        return [c[0] for c in self.choices]


_W = str(ROOT / "deploy" / "weights")

REGISTRY: List[Param] = [
    # ---------------------------------------------------------------- 料号（配方）：机器参数，记录本机用哪个料号
    Param("XXP_RECIPE", "recipe", "当前料号", "str", "",
          "选中料号后，该料号配方里的产品参数（检测模型、判定、融合、采图设置）覆盖本机参数文件。"
          "工人在主界面“料号”里切换；留空 = 不用配方。"),
    Param("XXP_RECIPE_DIR", "recipe", "配方目录", "dir", "",
          "每个料号一个 <料号>.yaml。留空 = configs/recipes。多台设备共用配方可指向共享目录。"),

    # ---------------------------------------------------------------- 采图设置（产品参数，随料号）
    Param("XXP_EXPOSURE_BACK", "acq", "焦后相机曝光", "int", 40000,
          "调试窗口里的曝光框也从这里取初值。", unit="us", lo=20, hi=1000000),
    Param("XXP_EXPOSURE_FRONT", "acq", "焦前相机曝光", "int", 20000, unit="us", lo=20, hi=1000000),
    Param("XXP_EXPOSURE_FOCU", "acq", "焦面相机曝光", "int", 7000, unit="us", lo=20, hi=1000000),
    Param("XXP_SCAN_START_X", "acq", "扫描起点 X", "float", -12.3,
          "整盘扫描第 1 孔的 X 坐标（调试窗口“起点 X”的初值）。", unit="mm", lo=-100, hi=100),
    Param("XXP_SCAN_START_Y", "acq", "扫描起点 Y", "float", -27.3, unit="mm", lo=-100, hi=100),
    Param("XXP_FOCUS_UPPER", "acq", "对焦搜索上限", "float", 8.0,
          "自动对焦在上下限之间找最清晰的 Z。元件厚度不同要改。", unit="mm", lo=0, hi=50),
    Param("XXP_FOCUS_LOWER", "acq", "对焦搜索下限", "float", 7.5, unit="mm", lo=0, hi=50),

    # ---------------------------------------------------------------- 路径与数据
    Param("XXP_RESULT_ROOT", "paths", "检测结果根目录", "dir", r"E:\ftkpic\results",
          "每次运行在此建 <时间戳>/tray<盘号>_<时分秒>/{融合结果,检测结果,相机质量}。"
          "数据库 pic_path 上限 255 字符，目录不宜太深（约 60 字符以内）。"),
    Param("XXP_FTKPIC_ROOT", "paths", "原图 / 标定根目录", "dir", "E:/ftkpic",
          "蛇形扫描原图（snakescan/）、自检报告、拍摄位置补偿与平台方向标定文件都在这里。"),
    Param("XXP_FOCUS_TABLE", "paths", "工装盘焦面表", "file", r"C:\Users\Administrator\Desktop\工装盘焦面2.csv",
          "144 孔的上 / 下表面对焦 Z 坐标（CSV：孔号, 上表面, 下表面）。", pattern="*.csv"),
    Param("XXP_HOMOGRAPHY_CONFIG", "paths", "三相机配准矩阵文件", "file", "",
          "焦后 / 焦前到焦面的单应矩阵（image_registration_CUDA1.py 标定生成）。"
          "留空 = Algorithm/Regis_Fusion/homography_config.json。相机动过后必须重新标定（工具箱 → 配准标定向导）。", pattern="*.json"),
    Param("XXP_BACKUP_DIR", "paths", "数据库备份目录", "dir", "",
          "工具箱“数据库备份”保存 xxp_db_时间.zip 的位置。留空 = 学习版 userdata/backups，工厂机 程序目录/backups。"),
    Param("XXP_CRASH_LOG_DIR", "paths", "崩溃日志目录", "dir", "",
          "界面 / Debug 进程未捕获异常的记录位置。留空 = 当前目录下 logs/。"),

    # ---------------------------------------------------------------- 检测模型
    Param("XXP_MODEL_KEY", "model", "检测模型选择", "choice", "new",
          "new = TensorRT 引擎（工厂默认，快）；old = PyTorch .pt（无 TensorRT 时用）。",
          choices=(("new", "TensorRT 引擎 (.engine)"), ("old", "PyTorch 权重 (.pt)"))),
    Param("XXP_MODEL_PATH_NEW", "model", "TensorRT 模型文件", "file", str(Path(_W) / "best.engine"),
          "XXP_MODEL_KEY=new 时加载。换模型：把新 .engine 放到 deploy/weights 再在这里选。", pattern="*.engine"),
    Param("XXP_MODEL_PATH_OLD", "model", "PyTorch 模型文件", "file", str(Path(_W) / "ld_best.pt"),
          "XXP_MODEL_KEY=old 时加载。", pattern="*.pt"),
    Param("XXP_MODEL_PATH", "model", "强制模型文件（覆盖上面两个）", "file", "",
          "非空时不论 new / old 都加载这个文件。一般留空。", pattern="*.engine;*.pt"),
    Param("XXP_MODEL_CONF", "model", "检测置信度阈值", "float", 0.25,
          "SAHI 切片检测的最低置信度。调低漏检少、误检多。改动后应在 OK 片复核集上验证。", lo=0.01, hi=0.95),
    Param("XXP_SAHI_OVERLAP", "model", "切片重叠比例", "float", 0.2,
          "1024×1024 切片的重叠比例，与 v31 训练一致为 0.2。", lo=0.0, hi=0.5),
    Param("XXP_STAGE2", "model", "启用二阶段分类复判", "bool", False,
          "对一阶段检测框用二阶段分类器复判，滤掉误检。需要二阶段权重。"),
    Param("AOI_S2_WEIGHTS", "model", "二阶段分类器权重", "file", "",
          "留空 = aoi_defect_v31 默认位置。", pattern="*.pt;*.pth"),
    Param("XXP_STAGE2_THR", "model", "二阶段缺陷概率阈值", "float", "",
          "二阶段判为缺陷的概率阈值（AOI_S2_THR 优先）。留空 = 阈值文件里的 defect_prob_thr（默认 0.8）。",
          lo=0.0, hi=1.0),

    # ---------------------------------------------------------------- 判定规则
    Param("XXP_FAIL_CLOSED", "judge", "故障时的判定策略", "choice", "",
          "模型未加载等故障时怎么判。默认：主模型没加载判 NG，辅助过滤（二阶段 / 划痕）失败时保留原框继续。",
          choices=(("", "默认（主模型故障判 NG）"), ("1", "严格（任何故障都停）"), ("0", "演示（模型未加载随机判，仅无相机演示）"))),
    Param("XXP_CIRCLE_FAIL_NG", "judge", "外圆拟合失败判 NG", "bool", True,
          "元件外圆找不到时无法分区判定，默认判 NG。"),
    Param("XXP_FOV_CUT_NG", "judge", "焦面视场切边判 NG", "bool", False,
          "焦面相机视场切到元件时判 NG（默认只标记，不判）。"),
    Param("XXP_SAVE_DETAILS", "judge", "保存检测明细 JSON", "bool", True,
          "每面的全部检测框（类别、置信度、尺寸、分区、理由）写到 <盘>/检测明细/，供良率报表、判定规则试算、模型阈值评估使用。"),
    Param("XXP_REVIEW_BORDERLINE", "judge", "临界框进待复核", "bool", True,
          "只因临界（低置信度 / 尺寸接近阈值）框判 NG 的片标“待复核”。"),
    Param("XXP_REVIEW_CONF", "judge", "临界框置信度上限", "float", 0.35, lo=0.0, hi=1.0,
          desc="置信度低于此值的缺陷框算临界框。"),
    Param("XXP_REVIEW_SIZE_MARGIN", "judge", "临界框尺寸裕量", "float", 0.15, lo=0.0, hi=1.0,
          desc="尺寸在判定阈值 ±此比例内算临界框。"),
    Param("XXP_SCRATCH_RIDGE", "judge", "划痕脊线过滤", "bool", False,
          "用脊线强度过滤假划痕框（实验功能）。"),
    Param("XXP_SCRATCH_RIDGE_THR", "judge", "划痕脊线阈值", "float", 24.9, lo=0.0, hi=255.0,
          desc="脊线强度低于此值的划痕框被滤掉。"),
    Param("XXP_SURFACE1_INPUT", "judge", "上表面检测输入", "choice", "fused",
          "上表面用三焦面融合图还是单焦面图检测。",
          choices=(("fused", "三焦面融合图"), ("focus", "仅焦面相机图"))),
    Param("XXP_SURF2_OWN_CIRCLE", "judge", "下表面单独拟合外圆", "bool", False,
          "默认下表面沿用上表面的外圆（同一位置）；元件会动时打开。"),
    Param("XXP_CIRCLE_GEOM", "judge", "外圆与融合几何", "choice", "constrain",
          "上表面检测外圆怎样利用融合阶段的稳健几何（元件边缘细线拟出的圆，跨轮更稳）。",
          choices=(("constrain", "约束（默认）：用它做初值和校验，不一致或拟圆失败时改用它"),
                   ("direct", "直接用融合几何的圆"),
                   ("off", "不用（旧版）"))),
    Param("XXP_CIRCLE_GEOM_DR", "judge", "外圆相对融合几何的半径偏移", "float", 15.0,
          "检测外圆（亮边外沿）比融合几何的元件圆大多少。", unit="px", lo=-60.0, hi=60.0),
    Param("XXP_CIRCLE_GEOM_CTOL", "judge", "外圆圆心允许偏差", "float", 25.0,
          "约束模式下拟出的圆心离融合几何圆心超过此值就改用融合几何。", unit="px", lo=0.0, hi=200.0),
    Param("XXP_CIRCLE_GEOM_RTOL", "judge", "外圆半径允许偏差", "float", 20.0,
          "约束模式下拟出的半径与（融合几何半径 + 偏移）相差超过此值就改用融合几何。", unit="px", lo=0.0, hi=200.0),

    # ---------------------------------------------------------------- 图像融合
    Param("XXP_FUSION_ORIENT", "fusion", "融合条带方向", "choice", "flat",
          "flat = 按每片平边（默认，一致率最高）；tilt = 按设备固定离焦方向；legacy = 旧算法。",
          choices=(("flat", "按平边（默认）"), ("tilt", "按设备倾斜方向"), ("legacy", "旧算法"))),
    Param("XXP_FUSION_FOV_MASK", "fusion", "融合时屏蔽视场外区域", "bool", False,
          "配准后落在某相机视场外的区域不参与融合。"),
    Param("XXP_FOCUS_TILT_DEG", "fusion", "设备离焦方向", "float", "",
          "tilt 模式用的方向角（度）。留空 = 配准文件里的 focus_tilt_deg，再没有则 260。", unit="°", lo=0.0, hi=360.0),

    # ---------------------------------------------------------------- 采图与分组
    Param("XXP_FRAME_TIMEOUT_S", "capture", "等三帧超时", "float", 1.5, unit="s", lo=0.3, hi=10.0,
          desc="触发后等三台相机各一帧的时间，超时补拍。"),
    Param("XXP_FRAME_RETRIES", "capture", "补拍次数", "int", 1, lo=0, hi=5,
          desc="超时后补拍几次；仍不齐这一面报“采图失败”，该片判 NG 并标需复检，后面的片不受影响。"),
    Param("XXP_FRAME_STALE_TTL_S", "capture", "晚到旧帧等待时限", "float", 3.0, unit="s", lo=0.5, hi=30.0,
          desc="补拍后，上一次触发的帧在这段时间内晚到会被丢弃（不混进下一面）；超过则认为真丢了。"),

    # ---------------------------------------------------------------- 硬件通讯
    Param("XXP_STAGE_ADDR", "hardware", "XY 平台控制器地址", "str", "10.0.0.100 --direct -s ALL",
          "Galil 控制器 GOpen 参数。"),
    Param("XXP_MOTION_IP", "hardware", "Z 轴运动控制卡 IP", "str", "192.168.0.11",
          "正运动 ZMC 控制卡以太网地址。"),
    Param("XXP_LIGHT_PORT", "hardware", "光源控制器串口", "str", "COM3"),

    # ---------------------------------------------------------------- 开盘自检
    Param("XXP_SELF_CHECK_REQUIRED", "selfcheck", "开始检测前必须自检", "bool", False,
          "打开后，没做过自检（或自检不通过）不能开始检测。"),
    Param("XXP_SELF_CHECK_DIALOG", "selfcheck", "自检不通过弹窗", "bool", True),
    Param("XXP_SC_EXPOSURE_US", "selfcheck", "预期曝光", "str", "3000", unit="us",
          desc="一个值（三台相同）或“焦后,焦前,焦面”三个值；实际曝光偏离超过容差时预警。"),
    Param("XXP_SC_EXPOSURE_TOL", "selfcheck", "曝光容差", "float", 0.05, lo=0.0, hi=1.0),
    Param("XXP_SC_DARK_P99", "selfcheck", "过暗阈值（99 分位灰度）", "float", 20, lo=0, hi=255),
    Param("XXP_SC_SAT_WARN", "selfcheck", "饱和像素比例预警", "float", 0.01, lo=0.0, hi=1.0),
    Param("XXP_SC_SAT_FAIL", "selfcheck", "饱和像素比例不通过", "float", 0.05, lo=0.0, hi=1.0),
    Param("XXP_SC_MIN_FOUND", "selfcheck", "5 孔至少找到元件数", "float", 3, lo=1, hi=5),
    Param("XXP_SC_CUT_FAIL", "selfcheck", "切边不通过阈值", "float", 45, unit="px", lo=0, hi=500,
          desc="某相机 5 孔视场余量中位 < -此值判不通过。"),
    Param("XXP_SC_OFFSET_WARN", "selfcheck", "托盘偏移预警", "float", 25.0, unit="px", lo=0, hi=500),
    Param("XXP_SC_OFFSET_FAIL", "selfcheck", "托盘偏移不通过", "float", 100, unit="px", lo=0, hi=1000),

    # ---------------------------------------------------------------- 三相机对中
    Param("XXP_ALIGN_HOLE", "align", "对中检查孔位", "int", 66, lo=1, hi=144,
          desc="“对中”实时检查停在哪个孔（默认 66，托盘中部）。"),
    Param("XXP_ALIGN_CENTER_TOL_PX", "align", "视场中心偏差容许", "float", 20.0, unit="px", lo=1, hi=200,
          desc="焦后 / 焦前视场中心相对焦面的偏差超过此值判“未对中”（每边余量约 45 px）。"),
    Param("XXP_ALIGN_DRIFT_TOL_PX", "align", "相对配准标定移动容许", "float", 15.0, unit="px", lo=1, hi=200,
          desc="相机相对配准标定时移动超过此值判“需要重新标定配准”。"),

    # ---------------------------------------------------------------- 相机质量监测
    Param("XXP_CAMERA_QC", "camqc", "逐片相机质量记录", "bool", True,
          "每片记录三相机视场余量、亮度等（相机质量/逐位置.csv），整盘汇总，异常预警。补偿功能依赖它。"),
    Param("XXP_CAMERA_QC_SPOTS", "camqc", "记录镜头脏点", "bool", False),

    # ---------------------------------------------------------------- 拍摄位置补偿
    Param("XXP_SCAN_COMP", "scancomp", "扫描时叠加拍摄位置补偿", "bool", True,
          "关闭后扫描坐标恢复名义值（补偿文件保留）。"),
    Param("XXP_SCAN_COMP_MODE", "scancomp", "补偿模式", "choice", "hole",
          choices=(("hole", "逐孔（默认）"), ("model", "整盘仿射 + 区块模型"), ("mean", "整盘平均"))),
    Param("XXP_SCAN_COMP_TARGET", "scancomp", "补偿目标点", "choice", "minimax",
          choices=(("minimax", "三相机余量折中（默认）"), ("focus", "对准焦面中心"))),
    Param("XXP_SCAN_COMP_MAX_MM", "scancomp", "单孔补偿上限", "float", 0.4, unit="mm", lo=0.01, hi=2.0),
    Param("XXP_SCAN_COMP_R_TOL", "scancomp", "外圆半径异常阈值", "float", 30, unit="px", lo=1, hi=200,
          desc="外圆拟合半径偏离中位超过此值的孔不用自身测量值，用整盘模型估算。"),
    Param("XXP_SCAN_COMP_MIN_ROWS", "scancomp", "生成补偿所需最少有效孔数", "int", 140, lo=10, hi=144),

    # ---------------------------------------------------------------- 数据库
    Param("XXP_DB_HOST", "database", "主机", "str", "localhost"),
    Param("XXP_DB_PORT", "database", "端口", "int", 3306, lo=1, hi=65535),
    Param("XXP_DB_USER", "database", "用户", "str", "root"),
    Param("XXP_DB_PASSWORD", "database", "密码", "str", "123456", secret=True),
    Param("XXP_DB_NAME", "database", "库名", "str", "xxp"),

    # ---------------------------------------------------------------- 界面
    Param("XXP_UI_ADAPT", "ui", "界面按屏幕自适应缩放", "bool", False,
          "工控屏分辨率与设计不同时打开。"),
    Param("XXP_DEBUG_SKIN", "ui", "设备调试窗口用新界面", "bool", True,
          "深色工业风布局（三相机大视图 + 实时坐标 + 分页操作）。关掉则恢复原来的调试窗口。", restart=True),
]

BY_KEY: Dict[str, Param] = {p.key: p for p in REGISTRY}
assert len(BY_KEY) == len(REGISTRY), "参数名重复"


# =============================================================================== 值的转换与校验

# 产品参数：随料号变（存在配方里）；其余是机器参数（存在本机参数文件）
PRODUCT_GROUPS = ("acq", "model", "judge", "fusion")
PRODUCT_EXTRA = ("XXP_FOCUS_TABLE", "XXP_SC_EXPOSURE_US")


def is_product(p: Param) -> bool:
    return p.group in PRODUCT_GROUPS or p.key in PRODUCT_EXTRA


def parse(p: Param, raw: Any) -> Tuple[bool, Any, str]:
    """把用户输入 / 文件里的值转成参数类型。返回 (ok, value, 错误说明)。"""
    if raw is None:
        return True, p.default, ""
    if p.default in ("", None) and str(raw).strip() == "":      # 可留空的参数（留空 = 用代码里的默认来源）
        return True, "", ""
    if p.kind == "bool":
        if isinstance(raw, bool):
            return True, raw, ""
        s = str(raw).strip().lower()
        if s in ("1", "true", "yes", "on", "是", "开"):
            return True, True, ""
        if s in ("0", "false", "no", "off", "否", "关", ""):
            return True, False, ""
        return False, None, f"{p.key}：应为 是/否（1/0），收到 {raw!r}"
    if p.kind in ("int", "float"):
        try:
            v = float(str(raw).strip())
        except ValueError:
            return False, None, f"{p.key}：应为数字，收到 {raw!r}"
        if p.kind == "int":
            if v != int(v):
                return False, None, f"{p.key}：应为整数，收到 {raw!r}"
            v = int(v)
        if p.lo is not None and v < p.lo:
            return False, None, f"{p.key}：{v} 小于下限 {p.lo:g}"
        if p.hi is not None and v > p.hi:
            return False, None, f"{p.key}：{v} 大于上限 {p.hi:g}"
        return True, v, ""
    s = "" if raw is None else str(raw).strip()
    if p.kind == "choice" and s not in p.choice_values():
        return False, None, f"{p.key}：只能是 {p.choice_values()}，收到 {raw!r}"
    return True, s, ""


def to_env(p: Param, v: Any) -> str:
    if v is None or v == "":
        return ""
    if p.kind == "bool":
        return "1" if v else "0"
    if p.kind == "float":
        return f"{float(v):g}" if float(v) == float(f"{float(v):g}") else repr(float(v))
    if p.kind == "int":
        return str(int(v))
    return "" if v is None else str(v)


def same(p: Param, a: Any, b: Any) -> bool:
    ok1, va, _ = parse(p, a)
    ok2, vb, _ = parse(p, b)
    if not (ok1 and ok2):
        return False
    if p.kind in ("dir", "file"):
        return os.path.normcase(os.path.normpath(va)) == os.path.normcase(os.path.normpath(vb)) if va and vb else va == vb
    return va == vb


def display(p: Param, v: Any) -> str:
    if p.secret and v:
        return "******"
    if v is None or v == "":
        return "（空）" if p.kind != "choice" else dict(p.choices).get("", "（空）")
    if p.kind == "bool":
        return "是" if v else "否"
    if p.kind == "choice":
        return dict(p.choices).get(str(v), str(v))
    return to_env(p, v)


# =============================================================================== 参数文件

def params_file() -> Path:
    return Path(os.environ.get(FILE_ENV) or DEFAULT_FILE)


def read_file(path: Path) -> Tuple[Dict[str, Any], List[str]]:
    """读参数文件：返回 ({参数名: 值}, [问题])。未登记的参数名、非法值记为问题，不中断。"""
    path = Path(path)
    if not path.exists():
        return {}, []
    if yaml is None:
        return {}, [f"缺少 PyYAML，无法读取 {path}"]
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as e:
        return {}, [f"{path} 格式错误：{e}"]
    raw = data.get("params", data) if isinstance(data, dict) else {}
    out, errs = {}, []
    for k, v in (raw or {}).items():
        p = BY_KEY.get(str(k))
        if p is None:
            if k not in ("version", "saved_at"):
                errs.append(f"未知参数 {k}（已忽略）")
            continue
        ok, val, msg = parse(p, v)
        if ok:
            out[p.key] = val
        else:
            errs.append(msg)
    return out, errs


def write_file(path: Path, values: Dict[str, Any], only_changed: bool = True, note: str = "") -> Path:
    """写参数文件。only_changed=True 只写与默认值不同的（本机参数文件）；False 写全部（导出 / 备份）。
    原文件先备份为 .bak，写到临时文件再替换，断电不会留下半个文件。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {}
    for p in REGISTRY:
        if p.key not in values:
            if not only_changed:
                body[p.key] = p.default
            continue
        v = values[p.key]
        if only_changed and same(p, v, p.default):
            continue
        body[p.key] = v
    doc = {"version": 1, "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"), "params": body}
    head = "# xxp_ui 参数文件（xxp_platform/params.py）。" + (note or "只存与默认值不同的参数。") + "\n"
    text = head + (yaml.safe_dump(doc, allow_unicode=True, sort_keys=False) if yaml else repr(doc))
    if path.exists():
        try:
            bak = path.with_suffix(path.suffix + ".bak")
            bak.write_bytes(path.read_bytes())
        except OSError:
            pass
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return path


def external_keys(environ=None) -> List[str]:
    env = os.environ if environ is None else environ
    s = env.get(EXTERNAL_ENV)
    if s is not None:
        return [k for k in s.split(",") if k]
    return [p.key for p in REGISTRY if (env.get(p.key) or "").strip()]


def apply_to_environ(path: Optional[Path] = None, environ=None) -> Dict[str, Any]:
    """启动时调用（main.py，起子进程之前）：参数文件写入环境变量。启动前已设置的环境变量优先，不覆盖。
    返回 {'file', 'applied': [...], 'external': [...], 'errors': [...]}。"""
    env = os.environ if environ is None else environ
    path = Path(path) if path else params_file()
    ext = [p.key for p in REGISTRY if (env.get(p.key) or "").strip()]
    if EXTERNAL_ENV not in env:
        env[EXTERNAL_ENV] = ",".join(ext)
    vals, errs = read_file(path)
    applied = []
    for k, v in vals.items():
        if k in ext:
            continue
        s = to_env(BY_KEY[k], v)
        if s == "":
            env.pop(k, None)
            continue
        env[k] = s
        applied.append(k)
    # 当前料号的配方覆盖产品参数（外部设置的仍优先）
    recipe = {"part_no": "", "applied": [], "errors": []}
    try:
        from . import recipes as R
        recipe = R.apply(env, ext)
    except Exception as e:                 # 配方坏了也要能开机
        errs.append(f"读取配方失败：{e}")
    errs.extend(recipe["errors"])
    return {"file": str(path), "applied": applied, "external": ext, "errors": errs,
            "recipe": recipe["part_no"], "recipe_applied": recipe["applied"]}


def current_values(environ=None) -> Dict[str, Any]:
    """当前进程实际生效的值（环境变量 > 默认值）。"""
    env = os.environ if environ is None else environ
    out = {}
    for p in REGISTRY:
        s = env.get(p.key)
        if s is None or (s == "" and p.kind != "choice"):
            out[p.key] = p.default
            continue
        ok, v, _ = parse(p, s)
        out[p.key] = v if ok else p.default
    return out


def table(environ=None, path: Optional[Path] = None, with_recipe: bool = True) -> List[dict]:
    """参数表的每一行：当前生效值、文件值、默认值、来源（外部 / 配方 / 文件 / 默认）。
    with_recipe：按本机参数文件里选中的料号标出“配方”来源（编辑配方本身时传 False）。"""
    env = os.environ if environ is None else environ
    file_vals, _ = read_file(Path(path) if path else params_file())
    ext = set(external_keys(env))
    cur = current_values(env)
    rec_keys = set()
    if with_recipe:
        try:
            from . import recipes as R
            part = (env.get(R.RECIPE_KEY) or "").strip() if R.RECIPE_KEY in ext else str(file_vals.get(R.RECIPE_KEY) or "")
            r = R.load(part, R.recipe_dir(env, file_vals)) if part else None
            if r is not None:
                rec_keys = set(r.params)
        except Exception:
            pass
    rows = []
    for p in REGISTRY:
        if p.key in ext:
            src = "外部"
        elif p.key in rec_keys:
            src = "配方"
        elif p.key in file_vals and not same(p, file_vals[p.key], p.default):
            src = "文件"
        else:
            src = "默认"
        rows.append({"param": p, "value": cur[p.key], "file": file_vals.get(p.key), "source": src,
                     "changed": not same(p, cur[p.key], p.default)})
    return rows


def diff(a: Dict[str, Any], b: Dict[str, Any]) -> List[Tuple[Param, Any, Any]]:
    """两套参数（缺的按默认）不同的项。"""
    out = []
    for p in REGISTRY:
        va, vb = a.get(p.key, p.default), b.get(p.key, p.default)
        if not same(p, va, vb):
            out.append((p, va, vb))
    return out


def check_paths(values: Dict[str, Any]) -> List[str]:
    """路径类参数指向的文件 / 目录不存在时给提示（不阻止保存：可能是另一台机器的配置）。"""
    msgs = []
    for p in REGISTRY:
        if p.kind not in ("dir", "file"):
            continue
        v = values.get(p.key, p.default)
        if not v:
            continue
        if p.kind == "file" and not os.path.isfile(v):
            msgs.append(f"{p.label}（{p.key}）：文件不存在 {v}")
        if p.kind == "dir" and not os.path.isdir(v):
            msgs.append(f"{p.label}（{p.key}）：目录不存在 {v}（运行时会自动创建的除外）")
    return msgs


def doc_markdown() -> str:
    lines = ["# 全部参数表", "",
             "由 `xxp_platform/params.py` 生成（`python -m xxp_platform.params doc`）。参数名即环境变量名。",
             "在软件里：管理员登录 → 工具栏“管理” → “全部参数”。改完“保存并重启”生效。",
             "本机参数文件：`configs/params.local.yaml`（只存改过的，不进 git）。",
             "标〔随料号〕的是产品参数：选了料号后以该料号配方（`configs/recipes/<料号>.yaml`）为准，"
             "见 `xxp_platform/recipes.py`。", ""]
    for g, gname in GROUPS:
        ps = [p for p in REGISTRY if p.group == g]
        if not ps:
            continue
        lines += [f"## {gname}", "", "| 参数 | 名称 | 默认值 | 单位 / 范围 | 说明 |", "|---|---|---|---|---|"]
        for p in ps:
            rng = p.unit
            if p.lo is not None or p.hi is not None:
                rng = (rng + " " if rng else "") + f"{p.lo:g} ~ {p.hi:g}"
            if p.choices:
                rng = " / ".join(f"`{v}` {d}" if v else f"（空）{d}" for v, d in p.choices)
            dv = "（空）" if p.default in ("", None) else ("******" if p.secret else display(p, p.default))
            dv = dv.replace(str(ROOT), "<程序目录>")          # 文档与机器无关
            tag = " 〔随料号〕" if is_product(p) else ""
            lines.append(f"| `{p.key}` | {p.label}{tag} | {dv} | {rng} | {p.desc.replace('|', '/')} |")
        lines.append("")
    return "\n".join(lines)


def _main(argv: List[str]) -> int:
    cmd = argv[0] if argv else "list"
    if cmd == "list":
        for r in table():
            p = r["param"]
            print(f"{p.key:28s} {display(p, r['value']):40s} [{r['source']}] {p.label}")
        return 0
    if cmd == "set" and len(argv) == 3:
        p = BY_KEY.get(argv[1])
        if p is None:
            print(f"未知参数 {argv[1]}")
            return 2
        ok, v, msg = parse(p, argv[2])
        if not ok:
            print(msg)
            return 2
        vals, _ = read_file(params_file())
        vals[p.key] = v
        print("已写入", write_file(params_file(), vals))
        return 0
    if cmd == "doc":
        out = ROOT / "docs" / "参数表.md"
        out.write_text(doc_markdown(), encoding="utf-8")
        print("已生成", out)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
