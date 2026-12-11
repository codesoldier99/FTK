# -*- coding: utf-8 -*-
import queue
import torch
import random
import threading
import os
import time
import cv2
import numpy as np
from pathlib import Path
from PIL import Image
from ultralytics import YOLO
from ultralytics.utils.plotting import Annotator
from sahi import AutoDetectionModel
from sahi.predict import get_sliced_prediction
from sahi.utils.cv import visualize_object_predictions
from collections import Counter
import tempfile
import re
from datetime import datetime
import sys
from functools import wraps
from concurrent.futures import ThreadPoolExecutor

# 优先使用工程内相对路径；仍兼容旧开发机硬编码。
_XXP_ROOT = Path(__file__).resolve().parent
_regis = _XXP_ROOT / "Algorithm" / "Regis_Fusion"
if _regis.exists():
    sys.path.insert(0, str(_XXP_ROOT))
else:
    sys.path.append(r"d:\zycgit\ZDevelop_Confocal\xxp_ui\Algorithm\Regis_Fusion")
from Algorithm.Regis_Fusion.Regis_Fusion_lixian import fusion_with_known_matrices
from Algorithm.Regis_Fusion.homography_loader import load_homography_matrices
from Algorithm.Regis_Fusion import Regis_Fusion_lixian as _RF
from Algorithm import camera_quality as _CQ

_SCAN_CAMS = ('DA3827093', 'DA3562117', 'DA3562103')   # 焦后 / 焦前 / 焦面

# ===========================
# 新增：性能分析工具（来自第一个文件）
# ===========================
# 全局性能统计字典
performance_stats = {}

# ===========================
# 时间戳与分步骤耗时打印工具
# ===========================
ENABLE_TIMING_LOG = True


def _now_ts():
    """返回毫秒级时间戳。"""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def log_ts(message):
    """带时间戳打印日志，适合被 multiprocessing 子进程调用。"""
    if ENABLE_TIMING_LOG:
        print(f"[{_now_ts()}] {message}", flush=True)


def print_step_summary(title, timings, total_elapsed=None):
    """打印当前流程的分步骤耗时汇总。"""
    if not ENABLE_TIMING_LOG:
        return
    log_ts("=" * 80)
    log_ts(title)
    if timings:
        for idx, (name, elapsed) in enumerate(timings, start=1):
            log_ts(f"  {idx:02d}. {name}: {elapsed:.3f} 秒")
    if total_elapsed is not None:
        log_ts(f"  总耗时: {total_elapsed:.3f} 秒")
    log_ts("=" * 80)


class StepTimer:
    """用于统计单个处理步骤耗时。"""
    def __init__(self, name, timings=None):
        self.name = name
        self.timings = timings
        self.start = None

    def __enter__(self):
        self.start = time.perf_counter()
        log_ts(f"[STEP-START] {self.name}")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        elapsed = time.perf_counter() - self.start
        if self.timings is not None:
            self.timings.append((self.name, elapsed))
        status = "ERROR" if exc_type else "END"
        log_ts(f"[STEP-{status}] {self.name}，耗时: {elapsed:.3f} 秒")
        return False

# 全局配置
ENABLE_CONTRAST_CALC = False
ENABLE_SCRATCH_ENHANCE = False
SCRATCH_CLAHE_CLIP = 0
SCRATCH_TOPHAT_LENGTH = 21
SCRATCH_BLEND_ALPHA = 0
SCRATCH_MULTI_SCALE = False
SCRATCH_CLOSING_LENGTH = 25

# GPU配置检测
def check_gpu_available():
    """检测GPU是否可用"""
    try:
        if torch.cuda.is_available():
            gpu_name = torch.cuda.get_device_name(0)
            return True, gpu_name
    except:
        pass
    return False, None

def get_gpu_usage():
    """获取GPU使用情况"""
    try:
        if torch.cuda.is_available():
            memory_allocated = torch.cuda.memory_allocated(0) / 1024**3  # GB
            memory_reserved = torch.cuda.memory_reserved(0) / 1024**3  # GB
            memory_total = torch.cuda.get_device_properties(0).total_memory / 1024**3  # GB
            utilization = (memory_allocated / memory_total) * 100
            return {
                'allocated': memory_allocated,
                'reserved': memory_reserved,
                'total': memory_total,
                'utilization': utilization
            }
    except:
        pass
    return None

GPU_AVAILABLE, GPU_NAME = check_gpu_available()

def timer_decorator(func_name=None):
    """时间统计装饰器"""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            nonlocal func_name
            if func_name is None:
                func_name = func.__name__
            start_time = time.time()
            result = func(*args, **kwargs)
            end_time = time.time()
            elapsed = end_time - start_time
            # 记录性能统计
            if func_name not in performance_stats:
                performance_stats[func_name] = {'count': 0, 'total_time': 0, 'times': []}
            performance_stats[func_name]['count'] += 1
            performance_stats[func_name]['total_time'] += elapsed
            performance_stats[func_name]['times'].append(elapsed)
            return result
        return wrapper
    return decorator

# def print_performance_stats():
#     """打印性能统计信息"""
#     print("\n" + "="*80)
#     print("性能分析报告".center(80))
#     print("="*80)
#     print(f"{'函数名':<30} {'调用次数':>10} {'总耗时(秒)':>15} {'平均耗时(秒)':>15}")
#     print("-"*80)
#     # 按总耗时排序
#     sorted_stats = sorted(performance_stats.items(),
#                          key=lambda x: x[1]['total_time'],
#                          reverse=True)
#     for func_name, stats in sorted_stats:
#         avg_time = stats['total_time'] / stats['count']
#         print(f"{func_name:<30} {stats['count']:>10} {stats['total_time']:>15.3f} {avg_time:>15.3f}")
#     print("="*80)


# ===========================
# 区域标签与瑕疵规则辅助函数
# ===========================
def get_region_label(region_ratio):
    """根据 region_ratio 返回 A/B/C/D/OUT 区域标签。"""
    try:
        r = float(region_ratio)
    except Exception:
        return "OUT"

    if 0 <= r < 0.333:
        return "A"
    elif 0.333 <= r < 0.519:
        return "B"
    elif 0.519 <= r < 0.815:
        return "C"
    elif 0.815 <= r <= 1.0:
        return "D"
    else:
        return "OUT"



def get_bbox_circle_distance_range(box, cx, cy):
    """
    计算检测框到圆心的最小/最大距离。

    min_dist <= radius 表示检测框与圆内部有交集；
    max_dist >= inner_radius 表示检测框触达外圈区域。
    """
    x1, y1, x2, y2 = [float(v) for v in box]

    if x1 > x2:
        x1, x2 = x2, x1
    if y1 > y2:
        y1, y2 = y2, y1

    # 圆心到矩形的最小距离：圆心在矩形内部时为 0
    closest_x = min(max(float(cx), x1), x2)
    closest_y = min(max(float(cy), y1), y2)
    min_dist = float(np.sqrt((closest_x - cx) ** 2 + (closest_y - cy) ** 2))

    # 圆心到矩形四个角的最大距离
    corners = np.array([
        [x1, y1], [x1, y2], [x2, y1], [x2, y2]
    ], dtype=np.float64)
    dists = np.sqrt((corners[:, 0] - cx) ** 2 + (corners[:, 1] - cy) ** 2)
    max_dist = float(np.max(dists))

    return min_dist, max_dist


def get_bbox_circle_area_ratios(box, cx, cy, radius, d_inner_ratio=0.815, d_outer_ratio=1.0):
    """
    计算检测框内有多少面积真正落在样品圆内，以及有多少面积落在 D 区环带。

    返回：
    - inside_ratio: 框内位于红色拟合圆内的采样面积占比
    - d_band_ratio: 框内位于 D 区环带的采样面积占比

    说明：
    - 这里用像素采样近似面积，比“只要框碰到圆就算”更稳；
    - 对崩边尤其重要：真实崩边可以跨出圆，但主体不能主要在圆外；
    - D 区外侧严格限制到 1.0*r，不允许把圆外工装盘区域算入 D 区。
    """
    x1, y1, x2, y2 = [float(v) for v in box]

    if x1 > x2:
        x1, x2 = x2, x1
    if y1 > y2:
        y1, y2 = y2, y1

    bw = max(1.0, x2 - x1)
    bh = max(1.0, y2 - y1)
    box_area = bw * bh

    # 大框用稀疏采样，小框用逐像素采样，兼顾速度和稳定性。
    if box_area > 40000:
        step = 4
    elif box_area > 10000:
        step = 2
    else:
        step = 1

    xs = np.arange(np.floor(x1) + 0.5, np.ceil(x2), step, dtype=np.float32)
    ys = np.arange(np.floor(y1) + 0.5, np.ceil(y2), step, dtype=np.float32)

    if len(xs) == 0 or len(ys) == 0 or radius <= 0:
        return 0.0, 0.0

    xx, yy = np.meshgrid(xs, ys)
    dist = np.sqrt((xx - float(cx)) ** 2 + (yy - float(cy)) ** 2)

    inside = dist <= float(radius)
    d_band = (dist >= d_inner_ratio * float(radius)) & (dist <= d_outer_ratio * float(radius))

    total = float(dist.size)
    inside_ratio = float(np.count_nonzero(inside) / total)
    d_band_ratio = float(np.count_nonzero(d_band) / total)

    return inside_ratio, d_band_ratio


def get_defect_region_ratio(defect_type, box, circle_info):
    """
    计算瑕疵所在区域比例。

    普通瑕疵：仍然按检测框中心点距离判断。

    崩边 chipping：使用“框面积与圆/ D 区环带重叠比例”判断：
      1) 如果框内落在红色拟合圆内的面积太少，说明主体在工装盘/圆外，返回 OUT；
      2) 如果框内有足够面积位于 D 区环带，则归为 D 区；
      3) 如果框虽在圆内但没有触达 D 区，则按中心区域返回，后续规则会忽略。
    """
    if circle_info is None:
        return -1

    cx, cy = circle_info['center']
    radius = float(circle_info['radius'])
    if radius <= 0:
        return -1

    x1, y1, x2, y2 = [float(v) for v in box]
    center_x = (x1 + x2) / 2.0
    center_y = (y1 + y2) / 2.0
    center_dist = float(np.sqrt((center_x - cx) ** 2 + (center_y - cy) ** 2))
    center_ratio = center_dist / radius

    if defect_type != 'chipping':
        return center_ratio

    inside_ratio, d_band_ratio = get_bbox_circle_area_ratios(
        (x1, y1, x2, y2),
        cx,
        cy,
        radius,
        d_inner_ratio=0.815,
        d_outer_ratio=1.0,
    )

    # 崩边中心点也必须严格在红色拟合圆内。
    # center_ratio > 1.0 说明框主体已经偏到圆外/工装盘侧，直接按 OUT 丢弃。
    if center_ratio > 1.0:
        return max(1.000001, center_ratio)

    # 崩边框主体必须有足够面积在红色拟合圆内部。
    # 低于该比例时，大概率是工装盘/圆外反光或圆外破损，不上报。
    if inside_ratio < 0.45:
        return max(1.000001, center_ratio)

    # 有足够面积落在 D 区环带，才作为 D 区崩边。
    # D 区外侧边界严格等于拟合圆半径 r，不做 1.02/1.005 之类外扩容忍。
    if d_band_ratio >= 0.20:
        return 0.999999

    # 虽然进入圆内，但没有触达 D 区，按中心点所在区域返回；
    # check_defect_in_region 会把 A/B/C 的 chipping 按误检忽略。
    return center_ratio


PIXEL_SIZE_UM = 1.375
PHYSICAL_DIAMETER_UM = 2700.0
PHYSICAL_RADIUS_PX = PHYSICAL_DIAMETER_UM / PIXEL_SIZE_UM / 2.0
DRAW_PHYSICAL_CIRCLE = False


def fit_circle_lstsq(points):
    """
    最小二乘圆拟合：
    (x - cx)^2 + (y - cy)^2 = r^2
    """
    points = np.asarray(points, dtype=np.float64)

    x = points[:, 0]
    y = points[:, 1]

    A = np.column_stack([2 * x, 2 * y, np.ones_like(x)])
    b = x ** 2 + y ** 2

    sol, _, _, _ = np.linalg.lstsq(A, b, rcond=None)

    cx, cy, c = sol
    r = np.sqrt(c + cx ** 2 + cy ** 2)

    return float(cx), float(cy), float(r)


def ransac_circle(
    points,
    iterations=4000,
    threshold=10,
    seed=42,
    expected_radius=None,
    radius_tol=55,
    expected_center=None,
    center_tol=90,
):
    """
    受约束 RANSAC 圆拟合。

    改进点：
    1. 半径必须接近楔形片理论半径，避免拟到工装盘；
    2. 圆心不能离图像中心太远，避免拟到偏心工装圆；
    3. 打分时不仅看内点数量，也惩罚半径偏差和圆心偏差。
    """
    points = np.asarray(points, dtype=np.float64)

    if len(points) < 30:
        raise RuntimeError(f"有效边界点太少，当前只有 {len(points)} 个点")

    rng = np.random.default_rng(seed)

    best_inliers = None
    best_score = -1e18
    best_circle = None

    n = len(points)

    for _ in range(iterations):
        idx = rng.choice(n, 3, replace=False)
        sample = points[idx]

        try:
            cx, cy, r = fit_circle_lstsq(sample)
        except Exception:
            continue

        if not np.isfinite(cx) or not np.isfinite(cy) or not np.isfinite(r):
            continue

        if r <= 0:
            continue

        radius_penalty = 0.0
        if expected_radius is not None:
            radius_err = abs(r - expected_radius)
            if radius_err > radius_tol:
                continue
            radius_penalty = radius_err

        center_penalty = 0.0
        if expected_center is not None:
            ex, ey = expected_center
            center_err = np.sqrt((cx - ex) ** 2 + (cy - ey) ** 2)
            if center_err > center_tol:
                continue
            center_penalty = center_err

        dist = np.sqrt((points[:, 0] - cx) ** 2 + (points[:, 1] - cy) ** 2)
        residual = np.abs(dist - r)

        inliers = residual < threshold
        inlier_count = int(inliers.sum())

        score = inlier_count - 0.6 * radius_penalty - 0.25 * center_penalty

        if score > best_score:
            best_score = score
            best_inliers = inliers
            best_circle = (cx, cy, r)

    if best_inliers is None or best_circle is None:
        raise RuntimeError("受约束 RANSAC 拟合失败，没有找到稳定楔形片外径圆")

    inlier_points = points[best_inliers]
    cx, cy, r = fit_circle_lstsq(inlier_points)

    if expected_radius is not None:
        if abs(r - expected_radius) > radius_tol:
            raise RuntimeError(
                f"最终拟合半径异常: r={r:.1f}, expected={expected_radius:.1f}"
            )

    if expected_center is not None:
        ex, ey = expected_center
        center_err = np.sqrt((cx - ex) ** 2 + (cy - ey) ** 2)
        if center_err > center_tol:
            raise RuntimeError(
                f"最终拟合圆心异常: center=({cx:.1f},{cy:.1f}), "
                f"expected=({ex:.1f},{ey:.1f})"
            )

    return cx, cy, r, inlier_points

def extract_outer_diameter_points(
    gray,
    init_center=None,
    num_angles=1440,
    physical_radius_px=PHYSICAL_RADIUS_PX,
    search_margin=170,
    outer_radius_window=130,
    min_inner_dark=120,
    min_rise_contrast=16,
    min_fall_drop=8,
    inner_search_min_ratio=0.32,
    inner_search_max_ratio=0.56,
    edge_width_min=8,
    edge_width_max=105,
    prefer_edge_width=45,
):
    """
    提取楔形片外径边界点。此版本不再直接围绕理论半径找最强边，
    而是先锁定“样品黑色内部 -> 样品亮边”的内侧边界，
    再只在该亮边后方有限厚度范围内寻找外侧下降边。

    这样可以避免把更外侧的工装盘/融合黑边误认为楔形片外径。

    返回值：
    - outer_points: 楔形片外径候选点
    - inner_points: 与 outer_points 一一对应的亮边内侧候选点
    """

    h, w = gray.shape[:2]

    if init_center is None:
        cx0, cy0 = w / 2.0, h / 2.0
    else:
        cx0, cy0 = init_center

    img = cv2.GaussianBlur(gray, (0, 0), 2.0).astype(np.float32)
    min_hw = min(h, w)

    # 搜索范围要覆盖样品亮边内侧和外侧，但不能只盯着理论半径。
    # 因为融合/裁切后，理论 981.8 px 可能会偏外，容易靠近工装盘。
    r_min = int(max(0, min(inner_search_min_ratio * min_hw, physical_radius_px - search_margin)))
    r_max = int(min(min_hw * 0.60, max(inner_search_max_ratio * min_hw, physical_radius_px + search_margin)))

    angles = np.linspace(0, 2 * np.pi, num_angles, endpoint=False)

    outer_points = []
    inner_points = []

    for theta in angles:
        rs = np.arange(r_min, r_max, dtype=np.float32)

        xs = cx0 + rs * np.cos(theta)
        ys = cy0 + rs * np.sin(theta)

        valid = (xs >= 1) & (xs < w - 2) & (ys >= 1) & (ys < h - 2)
        if valid.sum() < 100:
            continue

        xs_valid = xs[valid].astype(np.float32)
        ys_valid = ys[valid].astype(np.float32)
        rs_valid = rs[valid]

        profile = cv2.remap(
            img,
            xs_valid.reshape(1, -1),
            ys_valid.reshape(1, -1),
            interpolation=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REFLECT
        ).reshape(-1)

        if len(profile) < 100:
            continue

        profile_smooth = cv2.GaussianBlur(
            profile.reshape(-1, 1),
            (1, 31),
            0
        ).reshape(-1)

        grad = np.diff(profile_smooth)

        margin = 25
        if len(grad) <= 2 * margin:
            continue

        # -------------------------------------------------
        # Step 1：找样品亮边内侧：黑色样品内部 -> 亮边
        # 关键：选“第一个可信的内侧亮边”，而不是最外侧工装盘边。
        # -------------------------------------------------
        search_idxs = np.arange(margin, len(grad) - margin, dtype=np.int32)

        # 只考虑理论半径附近及其内侧的上升边，避免直接抓到外侧工装结构。
        inner_radius_upper = physical_radius_px + 20
        search_idxs = search_idxs[rs_valid[search_idxs] <= inner_radius_upper]
        if len(search_idxs) == 0:
            continue

        # 取正梯度较强的若干候选，再按半径从小到大检查。
        pos_grad = grad[search_idxs]
        strong = pos_grad > 0
        if not np.any(strong):
            continue

        search_idxs = search_idxs[strong]
        pos_grad = pos_grad[strong]

        # 取前 30 个较强上升边候选，减少噪声误选。
        top_k = min(30, len(search_idxs))
        top_order = np.argsort(pos_grad)[-top_k:]
        candidate_inner_idxs = search_idxs[top_order]
        candidate_inner_idxs = candidate_inner_idxs[np.argsort(rs_valid[candidate_inner_idxs])]

        inner_idx = None
        for idx in candidate_inner_idxs:
            inside_start = max(0, idx - 35)
            inside_end = idx
            after_start = idx + 1
            after_end = min(len(profile_smooth), idx + 36)

            if inside_end <= inside_start or after_end <= after_start:
                continue

            inside_mean = float(profile_smooth[inside_start:inside_end].mean())
            after_mean = float(profile_smooth[after_start:after_end].mean())
            rise_contrast = after_mean - inside_mean

            # 内侧必须是样品暗区；后面必须明显进入亮边。
            if inside_mean > min_inner_dark:
                continue
            if rise_contrast < min_rise_contrast:
                continue

            inner_idx = int(idx)
            break

        if inner_idx is None:
            continue

        r_inner = rs_valid[inner_idx]

        # -------------------------------------------------
        # Step 2：只在样品亮边的有限厚度范围内找外侧下降边。
        # 这个硬约束是防止跳到工装盘的关键。
        # -------------------------------------------------
        fall_start = inner_idx + edge_width_min
        fall_end = min(len(grad) - 5, inner_idx + edge_width_max)

        if fall_end <= fall_start:
            continue

        candidate_idxs = np.arange(fall_start, fall_end, dtype=np.int32)
        candidate_rs = rs_valid[candidate_idxs]

        # 外侧边不能离理论外径太远，但这个约束放宽；真正限制靠 edge_width_max。
        radius_err = np.abs(candidate_rs - physical_radius_px)
        radius_valid = radius_err <= outer_radius_window
        if not np.any(radius_valid):
            continue

        candidate_idxs = candidate_idxs[radius_valid]
        candidate_rs = candidate_rs[radius_valid]
        radius_err = radius_err[radius_valid]

        neg_grad = -grad[candidate_idxs]
        valid_drop = neg_grad > 0
        if not np.any(valid_drop):
            continue

        candidate_idxs = candidate_idxs[valid_drop]
        candidate_rs = candidate_rs[valid_drop]
        radius_err = radius_err[valid_drop]
        neg_grad = neg_grad[valid_drop]

        edge_width = candidate_rs - r_inner

        # 综合评分：下降明显 + 边缘厚度合理 + 不偏离理论外径太多。
        # 不能单纯选择最强负梯度，否则外侧工装盘容易获胜。
        width_penalty = np.abs(edge_width - prefer_edge_width)
        score = neg_grad - 0.12 * width_penalty - 0.03 * radius_err

        # 从得分最高的候选开始检查真实下降幅度。
        order = np.argsort(score)[::-1]
        outer_idx = None

        for oi in order[:10]:
            idx = int(candidate_idxs[oi])
            before_outer = float(profile_smooth[max(0, idx - 20):idx].mean())
            after_outer = float(profile_smooth[idx + 1:min(len(profile_smooth), idx + 31)].mean())
            fall_drop = before_outer - after_outer

            if fall_drop < min_fall_drop:
                continue

            # 如果下降之后几乎是全黑背景，很可能是融合黑边/工装盘外边界，不作为样品外径。
            # 阈值很低，只用于排除纯黑背景。
            if after_outer < 3:
                continue

            outer_idx = idx
            break

        if outer_idx is None:
            continue

        r_outer = rs_valid[outer_idx]

        # 最终硬约束：样品边缘亮带不允许异常厚。
        if not (edge_width_min <= (r_outer - r_inner) <= edge_width_max):
            continue

        x_inner = cx0 + r_inner * np.cos(theta)
        y_inner = cy0 + r_inner * np.sin(theta)
        x_outer = cx0 + r_outer * np.cos(theta)
        y_outer = cy0 + r_outer * np.sin(theta)

        inner_points.append([x_inner, y_inner])
        outer_points.append([x_outer, y_outer])

    outer_points = np.asarray(outer_points, dtype=np.float32)
    inner_points = np.asarray(inner_points, dtype=np.float32)

    return outer_points, inner_points


def _env_float_c(name, default):
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return float(default)


def circle_geom_mode():
    """检测外圆与融合稳健几何的关系：constrain（默认）/ direct / off，见 XXP_CIRCLE_GEOM。"""
    m = os.environ.get("XXP_CIRCLE_GEOM", "constrain").strip().lower()
    return m if m in ("constrain", "direct", "off") else "constrain"


def _usable_geom(geom):
    """只接受 detect_geometry_robust 的结果（含 r_in、没有 reason）；legacy 几何不可用。"""
    if not geom or geom.get("reason") or "r_in" not in geom:
        return None
    try:
        cx, cy = (float(v) for v in geom["center"])
        r = float(geom["radius"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (np.isfinite(cx) and np.isfinite(cy) and np.isfinite(r) and r > 0):
        return None
    return cx, cy, r


def _fit_outer_circle(gray_8u, init_center, inner_center_tol=120):
    """内边缘锚定的外径拟圆。成功返回 (cx, cy, r_outer, r_inner)，失败返回 (None, 原因)。"""
    outer_points, inner_points = extract_outer_diameter_points(
        gray_8u,
        init_center=init_center,
        num_angles=1440,
        physical_radius_px=PHYSICAL_RADIUS_PX,
        search_margin=170,
        outer_radius_window=130,
        min_inner_dark=120,
        min_rise_contrast=16,
        min_fall_drop=8,
        edge_width_min=8,
        edge_width_max=105,
        prefer_edge_width=45,
    )

    if len(outer_points) < 30 or len(inner_points) < 30:
        return None, f"边界点太少（外 {len(outer_points)} / 内 {len(inner_points)}）"

    # 先拟合亮边内侧圆，用它作为样品位置锚点。
    cx_inner, cy_inner, r_inner_fit, _ = ransac_circle(
        inner_points,
        iterations=3000,
        threshold=10,
        seed=42,
        expected_radius=None,
        expected_center=init_center,
        center_tol=inner_center_tol,
    )

    # 利用内侧圆过滤一一对应的外侧点。
    inner_dist = np.sqrt(
        (inner_points[:, 0] - cx_inner) ** 2 +
        (inner_points[:, 1] - cy_inner) ** 2
    )
    inner_residual = np.abs(inner_dist - r_inner_fit)

    outer_dist_from_inner_center = np.sqrt(
        (outer_points[:, 0] - cx_inner) ** 2 +
        (outer_points[:, 1] - cy_inner) ** 2
    )
    edge_width = outer_dist_from_inner_center - r_inner_fit

    valid_pair = (
        (inner_residual < 15) &
        (edge_width >= 8) &
        (edge_width <= 105)
    )

    outer_points_filtered = outer_points[valid_pair]

    if len(outer_points_filtered) < 30:
        return None, f"成对外侧点太少（{len(outer_points_filtered)}）"

    expected_outer_radius = r_inner_fit + float(np.median(edge_width[valid_pair]))

    cx, cy, r_outer_fit, _ = ransac_circle(
        outer_points_filtered,
        iterations=3000,
        threshold=10,
        seed=42,
        expected_radius=expected_outer_radius,
        radius_tol=35,
        expected_center=(cx_inner, cy_inner),
        center_tol=60,
    )

    # 最终厚度检查：如果外径比内边缘大太多，大概率跳到了工装盘。
    final_edge_width = r_outer_fit - r_inner_fit
    if final_edge_width < 5 or final_edge_width > 110:
        return None, (f"外径拟圆厚度异常: inner_r={r_inner_fit:.1f}, "
                      f"outer_r={r_outer_fit:.1f}, width={final_edge_width:.1f}")
    return (float(cx), float(cy), float(r_outer_fit), float(r_inner_fit)), ""


def _masked_with_circle(img, cx, cy, r):
    h, w = img.shape[:2]
    mask = np.zeros((h, w), dtype=np.uint8)
    cv2.circle(mask, (int(round(cx)), int(round(cy))), int(round(r)), 255, -1)
    return cv2.bitwise_and(img, img, mask=mask)


@timer_decorator()
def detect_and_mask_circle(image, geom=None):
    """
    使用“内边缘锚定”的楔形片外径拟圆方法检测圆形并输出掩码。
    返回 masked_img, circle_info；失败返回 (None, None)。

    - 先拟合样品亮边内侧圆，再用一一对应的外侧边界点拟合外径圆；
    - 通过“外径半径 - 内边缘半径”的厚度约束，避免拟到工装盘。

    geom：融合阶段的稳健几何（Regis_Fusion_lixian.LAST_FUSION_GEOM，元件边缘细线拟出的圆）。
    2026-12-10 第 7/8/9 轮实测：稳健几何的元件圆跨轮更稳，单独的检测拟圆会拟到亮边内圈或跳到工装盘。
    给了 geom 时按 XXP_CIRCLE_GEOM：
      constrain（默认）：用 geom 圆心做初值；拟出的外圆必须与「geom 圆心、geom 半径 + 偏移」一致，
                       否则（或拟圆失败）改用 geom 圆 + 偏移，不再判拟圆失败；
      direct：直接用 geom 圆 + 偏移；
      off：忽略 geom，与旧版完全相同。
    偏移 XXP_CIRCLE_GEOM_DR：检测外圆（亮边外沿）比元件边缘细线圆大的像素数，实测中位约 15 px。
    circle_info['source'] 记录用的是 fit / geom / geom_fallback。
    """
    if image is None:
        return None, None

    if len(image.shape) == 3:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        img = image.copy()
    else:
        gray = image.copy()
        img = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)

    h, w = gray.shape[:2]

    if gray.dtype != np.uint8:
        gray_8u = cv2.normalize(gray, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
    else:
        gray_8u = gray

    mode = circle_geom_mode()
    g = _usable_geom(geom) if mode != "off" else None
    if g is not None:
        dr = _env_float_c("XXP_CIRCLE_GEOM_DR", 15.0)
        g_circle = (g[0], g[1], g[2] + dr)
    else:
        g_circle = None

    def _out(cx, cy, r, source):
        info = {'center': (cx, cy), 'radius': r, 'extended_radius': r, 'source': source}
        # mask 半径严格等于外径，不再外扩：圆外工装盘区域在检测前被置黑，减少工装盘崩边误报。
        return _masked_with_circle(img, cx, cy, r), info

    if g_circle is not None and mode == "direct":
        return _out(*g_circle, "geom")

    init_center = (g_circle[0], g_circle[1]) if g_circle is not None else (w / 2.0, h / 2.0)
    try:
        fit, why = _fit_outer_circle(gray_8u, init_center, inner_center_tol=60 if g_circle is not None else 120)
    except Exception as e:
        fit, why = None, f"{e}"

    if g_circle is None:
        if fit is None:
            print(f"外径拟圆失败: {why}")
            return None, None
        return _out(fit[0], fit[1], fit[2], "fit")

    ctol = _env_float_c("XXP_CIRCLE_GEOM_CTOL", 25.0)
    rtol = _env_float_c("XXP_CIRCLE_GEOM_RTOL", 20.0)
    if fit is not None:
        dc = float(np.hypot(fit[0] - g_circle[0], fit[1] - g_circle[1]))
        dr_err = abs(fit[2] - g_circle[2])
        if dc <= ctol and dr_err <= rtol:
            return _out(fit[0], fit[1], fit[2], "fit")
        why = f"与融合几何不一致（圆心差 {dc:.1f} px，半径差 {dr_err:.1f} px）"
    print(f"外径拟圆改用融合几何: {why}")
    return _out(*g_circle, "geom_fallback")


def apply_circle_mask(image, circle_info):
    """
    直接复用已有 circle_info 生成样品 mask，不重新拟圆。

    用于同一个样品的第二面：
    - 第一面已经完成外径拟圆；
    - 第二面优先复用第一面的圆心和半径；
    - 如果 circle_info 无效，则返回 None，外层会回退到重新拟圆。
    """
    if image is None or circle_info is None:
        return None, None

    if len(image.shape) == 3:
        img = image.copy()
    else:
        img = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)

    h, w = img.shape[:2]

    try:
        cx, cy = circle_info['center']
        radius = float(circle_info.get('radius', circle_info.get('extended_radius', 0)))
    except Exception:
        return None, None

    if not np.isfinite(cx) or not np.isfinite(cy) or not np.isfinite(radius):
        return None, None

    if radius <= 0:
        return None, None

    mask = np.zeros((h, w), dtype=np.uint8)
    cv2.circle(
        mask,
        (int(round(cx)), int(round(cy))),
        int(round(radius)),
        255,
        -1
    )

    masked_img = cv2.bitwise_and(img, img, mask=mask)

    reused_circle_info = {
        'center': (float(cx), float(cy)),
        'radius': float(radius),
        'extended_radius': float(circle_info.get('extended_radius', radius))
    }

    return masked_img, reused_circle_info

# ===========================
# 弱划痕预处理增强（不变）
# ===========================
def enhance_weak_scratches(img, clahe_clip=3.0, tophat_length=21, blend_alpha=0.6,
                            multi_scale=True, closing_length=25):
    """
    弱划痕预处理增强（改进版）
    """
    is_color = len(img.shape) == 3
    if is_color:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    else:
        gray = img.copy()

    clahe = cv2.createCLAHE(clipLimit=clahe_clip, tileGridSize=(8, 8))
    gray_clahe = clahe.apply(gray)

    scratch_map = np.zeros_like(gray, dtype=np.float32)
    angles = [0, 30, 60, 90, 120, 150]
    if multi_scale:
        scales = [tophat_length, tophat_length * 2, tophat_length * 3]
    else:
        scales = [tophat_length]

    for scale in scales:
        for angle in angles:
            kernel = np.zeros((scale, scale), dtype=np.uint8)
            cx = scale // 2
            for i in range(scale):
                rad = np.radians(angle)
                x = int(cx + (i - cx) * np.cos(rad))
                y = int(cx + (i - cx) * np.sin(rad))
                if 0 <= x < scale and 0 <= y < scale:
                    kernel[y, x] = 1
            if kernel.sum() == 0:
                kernel[cx, :] = 1
            black_hat = cv2.morphologyEx(gray_clahe, cv2.MORPH_BLACKHAT, kernel)
            white_hat = cv2.morphologyEx(gray_clahe, cv2.MORPH_TOPHAT, kernel)
            scratch_map = np.maximum(scratch_map, black_hat.astype(np.float32))
            scratch_map = np.maximum(scratch_map, white_hat.astype(np.float32))

    if closing_length > 0:
        closed_map = np.zeros_like(scratch_map)
        scratch_uint8 = np.clip(scratch_map, 0, 255).astype(np.uint8)
        for angle in angles:
            close_kernel = np.zeros((closing_length, closing_length), dtype=np.uint8)
            cx = closing_length // 2
            for i in range(closing_length):
                rad = np.radians(angle)
                x = int(cx + (i - cx) * np.cos(rad))
                y = int(cx + (i - cx) * np.sin(rad))
                if 0 <= x < closing_length and 0 <= y < closing_length:
                    close_kernel[y, x] = 1
            if close_kernel.sum() == 0:
                close_kernel[cx, :] = 1
            closed = cv2.morphologyEx(scratch_uint8, cv2.MORPH_CLOSE, close_kernel)
            closed_map = np.maximum(closed_map, closed.astype(np.float32))
        scratch_map = closed_map

    if is_color:
        enhanced = img.astype(np.float32)
        for c in range(3):
            enhanced[:, :, c] = img[:, :, c].astype(np.float32) + scratch_map * blend_alpha
        enhanced = np.clip(enhanced, 0, 255).astype(np.uint8)
    else:
        enhanced = np.clip(
            img.astype(np.float32) + scratch_map * blend_alpha, 0, 255
        ).astype(np.uint8)
    return enhanced

# ===========================
# 对比度指标计算（不变）
# ===========================
@timer_decorator()
def calculate_contrast_metrics(original_img, defect_position, original_gray_cache=None):
    x1, y1, x2, y2 = [int(v) for v in defect_position]
    img_height, img_width = original_img.shape[:2]
    x1 = max(0, x1)
    y1 = max(0, y1)
    x2 = min(img_width - 1, x2)
    y2 = min(img_height - 1, y2)
    defect_region = original_img[y1:y2 + 1, x1:x2 + 1]

    if defect_region.size == 0 or defect_region.shape[0] < 3 or defect_region.shape[1] < 3:
        return {
            'weber_contrast': 0.0, 'michelson_contrast': 0.0, 'rms_contrast': 0.0,
            'cnr': 0.0, 'dsnr': 0.0, 'contrast_size_product': 0.0, 'local_contrast': 0.0,
            'snr': 0.0, 'edge_strength': 0.0, 'defect_mean': 0.0, 'background_mean': 0.0,
            'background_std': 0.0, 'defect_std': 0.0, 'defect_size': (0, 0),
            'contrast_level': 'unknown', 'dsnr_level': 'unknown'
        }

    if original_gray_cache is not None:
        original_gray = original_gray_cache
    elif len(original_img.shape) == 3:
        original_gray = cv2.cvtColor(original_img, cv2.COLOR_BGR2GRAY)
    else:
        original_gray = original_img

    if len(defect_region.shape) == 3:
        defect_gray = cv2.cvtColor(defect_region, cv2.COLOR_BGR2GRAY)
    else:
        defect_gray = defect_region

    defect_gray_float = defect_gray.astype(np.float64)
    original_gray_float = original_gray.astype(np.float64)

    defect_mean = float(np.mean(defect_gray_float))
    defect_std = float(np.std(defect_gray_float))
    defect_max = float(np.max(defect_gray_float))
    defect_min = float(np.min(defect_gray_float))
    defect_size = (defect_gray.shape[1], defect_gray.shape[0])
    defect_area = defect_gray.shape[0] * defect_gray.shape[1]

    expand_factor = 2
    bg_x1 = max(0, int(x1 - (x2 - x1) * expand_factor))
    bg_y1 = max(0, int(y1 - (y2 - y1) * expand_factor))
    bg_x2 = min(img_width - 1, int(x2 + (x2 - x1) * expand_factor))
    bg_y2 = min(img_height - 1, int(y2 + (y2 - y1) * expand_factor))

    bg_region = original_gray_float[bg_y1:bg_y2 + 1, bg_x1:bg_x2 + 1]
    mask = np.ones(bg_region.shape, dtype=bool)

    rel_x1 = x1 - bg_x1
    rel_y1 = y1 - bg_y1
    rel_x2 = x2 - bg_x1
    rel_y2 = y2 - bg_y1

    if rel_y1 >= 0 and rel_y2 < mask.shape[0] and rel_x1 >= 0 and rel_x2 < mask.shape[1]:
        mask[rel_y1:rel_y2 + 1, rel_x1:rel_x2 + 1] = False

    background_pixels = bg_region[mask]
    if background_pixels.size == 0:
        background_mean = defect_mean
        background_std = defect_std
    else:
        background_mean = float(np.mean(background_pixels))
        background_std = float(np.std(background_pixels))

    weber_contrast = abs(defect_mean - background_mean) / (background_mean + 1e-10)
    michelson_contrast = (defect_max - defect_min) / (defect_max + defect_min + 1e-10)
    rms_contrast = defect_std / (defect_mean + 1e-10)
    cnr = abs(defect_mean - background_mean) / (background_std + 1e-10)
    dsnr = abs(defect_mean - background_mean) / (background_std + 1e-10)
    contrast_size_product = weber_contrast * defect_area
    local_contrast = abs(defect_mean - background_mean) / (defect_mean + background_mean + 1e-10)
    snr = defect_mean / (background_std + 1e-10)

    edge_strength = 0.0
    if defect_gray_float.shape[0] > 1 and defect_gray_float.shape[1] > 1:
        sobelx = cv2.Sobel(defect_gray_float, cv2.CV_64F, 1, 0, ksize=3)
        sobely = cv2.Sobel(defect_gray_float, cv2.CV_64F, 0, 1, ksize=3)
        edge_magnitude = np.sqrt(sobelx ** 2 + sobely ** 2)
        edge_strength = float(np.mean(edge_magnitude))

    if weber_contrast > 0.2:
        contrast_level = '高对比度'
    elif weber_contrast >= 0.1:
        contrast_level = '中对比度'
    elif weber_contrast >= 0.03:
        contrast_level = '低对比度'
    else:
        contrast_level = '极低对比度'

    if dsnr >= 10:
        dsnr_level = '高对比度（常规算法可检）'
    elif dsnr >= 6:
        dsnr_level = '中对比度（简单增强可检）'
    elif dsnr >= 3:
        dsnr_level = '低对比度（需专用算法）'
    else:
        dsnr_level = '极低对比度（需优化成像）'

    return {
        'weber_contrast': float(weber_contrast), 'michelson_contrast': float(michelson_contrast),
        'rms_contrast': float(rms_contrast), 'cnr': float(cnr), 'dsnr': float(dsnr),
        'contrast_size_product': float(contrast_size_product), 'local_contrast': float(local_contrast),
        'snr': float(snr), 'edge_strength': float(edge_strength), 'defect_mean': float(defect_mean),
        'background_mean': float(background_mean), 'background_std': float(background_std),
        'defect_std': float(defect_std), 'defect_size': defect_size, 'defect_area': defect_area,
        'contrast_level': contrast_level, 'dsnr_level': dsnr_level
    }

# ===========================
# 分区域瑕疵合格性检查（不变）
# ===========================
# ===========================
# 临界缺陷判别（重复性修正，2026-12-05）
# ===========================
# 同一片多轮扫描，OK/NG 翻转主要来自「贴着阈值」的框：置信度刚过 0.25、尺寸刚过阈值。
# 这类框成像稍有变化（平移 5 px 就有 ~6% 的面翻转）就会出现/消失或跨过阈值。
# 一面上所有超标框都属临界时，该面仍判 NG，但标记 review_needed，建议分到人工复检通道，
# 不要直接当作确定的 NG/OK。XXP_REVIEW_BORDERLINE=0 关闭。
_BORDER_SIZE_UM = {
    ("chipping", "D"): 100.0, ("splash", "A"): 10.0, ("splash", "B"): 50.0, ("splash", "C"): 200.0,
    ("scratch", "A"): 300.0, ("scratch", "B"): 40.0, ("scratch", "C"): 40.0,
}


def is_borderline_defect(defect):
    """defect: process_image_with_sahi 输出的 defect_details 项。"""
    reason = str(defect.get("reason", ""))
    if "数量" in reason or "总长度" in reason:
        return False          # 计数/累计类判定不按单框临界处理
    conf_m = float(os.environ.get("XXP_REVIEW_CONF", "0.35"))
    size_m = float(os.environ.get("XXP_REVIEW_SIZE_MARGIN", "0.15"))
    if float(defect.get("confidence", 1.0)) < conf_m:
        return True
    bb = defect.get("bbox") or {}
    t_um = _BORDER_SIZE_UM.get((defect.get("category"), defect.get("region")))
    if t_um is None:
        return False
    w, h = float(bb.get("width", 0)), float(bb.get("height", 0))
    if defect.get("category") == "scratch" and defect.get("region") == "A" and "宽" in reason:
        size_px, t_um = min(w, h), 10.0
    else:
        size_px = max(w, h)
    return size_px * 1.375 < t_um * (1.0 + size_m)


# 分区判定阈值（单位 μm，图纸要求）。2026-12-10 从 check_defect_in_region 的字面量抽出来，数值不变；
# 判定规则试算器（tools/rule_sim.py）传入修改后的副本，用历史检测明细试算，不影响在线检测。
DEFAULT_RULES = {
    "um_per_px": 5.5 / 4,
    "A": {"splash_um": 10.0, "scratch_width_um": 10.0, "scratch_length_um": 300.0, "scratch_count": 2},
    "B": {"splash_min_um": 10.0, "splash_max_um": 50.0, "splash_count": 5, "scratch_um": 40.0, "scratch_total_um": 67.5},
    "C": {"splash_max_um": 200.0, "scratch_um": 40.0},
    "D": {"chipping_um": 100.0},
}


def check_defect_in_region(defect_type, defect_size, defect_info, all_defects, region_ratio, radius, rules=None):
    R = rules or DEFAULT_RULES
    width, height = defect_size
    pixel_factor = R["um_per_px"]
    max_size = max(width, height)

    # 崩边只允许出现在 D 区；A/B/C/OUT 中的 chipping 按误检忽略，
    # 不参与不合格判定，也不在结果图上画框。
    region_label_for_rule = get_region_label(region_ratio)

    # OUT 区域：样品外区域，所有瑕疵一律忽略，
    # 不参与不合格判定，也不在结果图和最终上报中输出。
    if region_label_for_rule == "OUT":
        return True, "ignore"

    if defect_type == 'chipping' and region_label_for_rule != "D":
        return True, "ignore"

    if 0 <= region_ratio < 0.333:
        # A区：直径 φ0.9 范围内
        # 图纸要求：
        # 1) 点子 < 0.01 mm，也就是 < 10 μm
        # 2) 划痕宽度 < 0.01 mm，也就是 < 10 μm
        # 3) 划痕长度 < 0.3 mm，也就是 < 300 μm
        # 4) 划痕数量 < 2 条
        a = R["A"]
        spot_threshold = a["splash_um"] / pixel_factor
        scratch_width_threshold = a["scratch_width_um"] / pixel_factor
        scratch_length_threshold = a["scratch_length_um"] / pixel_factor

        if defect_type == 'splash':
            if max_size >= spot_threshold:
                return False, (
                    f"区域A中发现超标麻点"
                    f"（尺寸{width:.1f}x{height:.1f}px，"
                    f"阈值{spot_threshold:.1f}px，约{a['splash_um']:g}μm）"
                )

        elif defect_type == 'scratch':
            scratch_length = max(width, height)
            scratch_width = min(width, height)

            # 先判断划痕宽度
            if scratch_width >= scratch_width_threshold:
                return False, (
                    f"区域A中发现超宽划痕"
                    f"（宽度{scratch_width:.1f}px，"
                    f"阈值{scratch_width_threshold:.1f}px，约{a['scratch_width_um']:g}μm）"
                )

            # 再判断划痕长度
            if scratch_length >= scratch_length_threshold:
                return False, (
                    f"区域A中发现超长划痕"
                    f"（长度{scratch_length:.1f}px，"
                    f"阈值{scratch_length_threshold:.1f}px，约{a['scratch_length_um']:g}μm）"
                )

            # A区划痕数量统计，严格限定在 region_ratio < 0.333
            scratch_count = sum(
                1 for d in all_defects
                if d['type'] == 'scratch'
                and 0 <= d.get('region_ratio', -1) < 0.333
            )

            if scratch_count >= a["scratch_count"]:
                return False, f"区域A中划痕数量超标（{scratch_count}条，允许<{a['scratch_count']}条）"

    elif 0.333 <= region_ratio < 0.519:
        b = R["B"]
        if defect_type == 'splash':
            min_threshold = b["splash_min_um"] / pixel_factor
            max_threshold = b["splash_max_um"] / pixel_factor
            if max_size < min_threshold:
                return True, ""
            elif max_size > max_threshold:
                return False, f"区域B中发现过大麻点（尺寸{width:.1f}x{height:.1f}px，最大阈值{max_threshold:.1f}px）"
            else:
                valid_splash_count = sum(1 for d in all_defects if d['type'] == 'splash' and 0.333 <= d['region_ratio'] < 0.519 and min_threshold <= max(d['size']) <= max_threshold)
                if valid_splash_count > b["splash_count"]:
                    return False, (f"区域B中({b['splash_min_um']:g}-{b['splash_max_um']:g}μm)麻点数量超标"
                                   f"（{valid_splash_count}个，允许≤{b['splash_count']}个）")
        elif defect_type == 'scratch':
            threshold = b["scratch_um"] / pixel_factor
            if max_size >= threshold:
                return False, f"区域B中发现超标划痕（尺寸{width:.1f}x{height:.1f}px，阈值{threshold:.1f}px）"
            total_scratch_length = sum(max(d['size']) for d in all_defects if d['type'] == 'scratch' and 0.333<= d['region_ratio'] < 0.519)
            max_total = b["scratch_total_um"] / pixel_factor
            if total_scratch_length > max_total:
                return False, f"区域B中划痕总长度超标（{total_scratch_length:.1f}px，阈值{max_total:.1f}px）"

    elif 0.519 <= region_ratio < 0.815:
        c = R["C"]
        if defect_type == 'splash':
            max_threshold = c["splash_max_um"] / pixel_factor
            if max_size > max_threshold:
                return False, f"区域C中发现超大麻点（尺寸{width:.1f}x{height:.1f}px，最大阈值{max_threshold:.1f}px）"
        elif defect_type == 'scratch':
            threshold = c["scratch_um"] / pixel_factor
            if max_size >= threshold:
                return False, f"区域C中发现超标划痕（尺寸{width:.1f}x{height:.1f}px，阈值{threshold:.1f}px）"

    elif 0.815 <= region_ratio <= 1:
        if defect_type == 'chipping':
            threshold = R["D"]["chipping_um"] / pixel_factor
            if width >= threshold or height >= threshold:
                return False, f"区域D中发现超标崩边（尺寸{width:.1f}x{height:.1f}px，阈值{threshold:.1f}px）"
        elif defect_type in ['splash', 'scratch']:
            return True, "ignore"

    return True, ""

# ===========================
# ImageProcessor 主类（完全不变）
# ===========================
class _SerialWorker:
    """单线程任务队列（接口同 ThreadPoolExecutor.submit），在解释器 shutdown 后仍可提交。"""

    def __init__(self, name):
        import queue as _q
        from concurrent.futures import Future
        self._Future = Future
        self._q = _q.Queue()
        threading.Thread(target=self._run, name=name, daemon=True).start()

    def submit(self, fn, *a, **k):
        fut = self._Future()
        self._q.put((fut, fn, a, k))
        return fut

    def _run(self):
        while True:
            fut, fn, a, k = self._q.get()
            if not fut.set_running_or_notify_cancel():
                continue
            try:
                fut.set_result(fn(*a, **k))
            except BaseException as e:
                fut.set_exception(e)


class ImageProcessor:
    def __init__(self, debug_image_queue, image_debug_queue, ui_image_queue, image_ui_queue):
        self.pos = 0
        self.Tray_id = None
        self.debug_image_queue = debug_image_queue
        self.image_debug_queue = image_debug_queue
        self.ui_image_queue = ui_image_queue
        self.image_ui_queue = image_ui_queue
        self.pending_sample_data = {}
        self.scan_part_counter = 0
        self.final_sample_position = 0
        self.current_sample_total_start = None
        self.current_sample_processing_elapsed = 0.0
        _default_old = str(_XXP_ROOT / "deploy" / "weights" / "ld_best.pt")
        _default_new = str(_XXP_ROOT / "deploy" / "weights" / "best.engine")
        _env_model = os.environ.get("XXP_MODEL_PATH", "").strip()
        try:
            _model_conf = float(os.environ.get("XXP_MODEL_CONF", "0.25") or 0.25)    # 全部参数表：检测置信度阈值
        except ValueError:
            _model_conf = 0.25
        self.model_configs = {
            "old": {#原模型
                "type": "sahi_path",
                "model_path": _env_model or os.environ.get("XXP_MODEL_PATH_OLD", _default_old),
                "conf": _model_conf,
            },
            "new": {#tensort加速
                "type": "sahi_yolo_preload",
                "model_path": _env_model or os.environ.get("XXP_MODEL_PATH_NEW", _default_new),
                "conf": _model_conf,
            }
        }
        # 工厂默认仍走 TensorRT（new）；实验室 SIL 通过 XXP_MODEL_KEY=old 切 .pt
        self.active_model_key = os.environ.get("XXP_MODEL_KEY", "new")
        self.sahi_model = None
        self.model_loaded = False
        self.load_defect_model(self.active_model_key)
        self.run_timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        _result_root = os.environ.get("XXP_RESULT_ROOT", r"E:\ftkpic\results")
        self.run_result_dir = os.path.join(
            _result_root,
            self.run_timestamp
        )
        # 每盘一个子目录（2026-12-09）：原来整次运行共用一个目录，图名只按孔号，连续扫几盘时后一盘覆盖前一盘的图，
        # 数据库里各盘的图片路径也都指向最后一盘。现在收到每一盘的第一组图时建 <运行目录>/tray<盘号>_<时分秒>/。
        self.tray_result_dir = self.run_result_dir
        self.fusion_result_dir = os.path.join(self.tray_result_dir, "融合结果")
        self.result_dir = os.path.join(self.tray_result_dir, "检测结果")
        self._tray_open = False
        self._scan_id = None
        os.makedirs(self.run_result_dir, exist_ok=True)
        self._init_camera_qc()
        self.getInfoFromDebug_thread = threading.Thread(target=self.getInfoFromDebug)
        self.getInfoFromDebug_thread.start()
        self.getInfoFromUI_thread = threading.Thread(target=self.getInfoFromUI)
        self.getInfoFromUI_thread.start()

    # ------------------------------------------------------------------
    # 三相机采图质量监测（2026-12-06）：只记录和预警，默认不改变 OK/NG。
    #   XXP_CAMERA_QC=0        关闭
    #   XXP_CAMERA_QC_SPOTS=1  另外统计点状亮点（默认关；生产图上三台相机几乎没有共视点，测不出焦面，只作参考）
    #   XXP_FOV_CUT_NG=<px>    焦面相机切边深度超过 <px> 时该面判 NG（默认 0 = 不判）
    # 结果：<运行目录>/tray<盘号>_<时分秒>/相机质量/逐位置.csv、汇总.md、汇总.json
    # ------------------------------------------------------------------
    def _init_camera_qc(self):
        self.camera_qc = None
        self._camera_qc_pool = None
        if not _CQ._env_on("XXP_CAMERA_QC", "1"):
            return
        try:
            # 不能用 ThreadPoolExecutor：工厂 main.py 的检测进程构造完 ImageProcessor 主函数就返回，解释器进入
            # shutdown 状态，此后 executor.submit 一律抛 "cannot schedule new futures after interpreter shutdown"。
            self._camera_qc_pool = _SerialWorker("camera_qc")   # 每盘的记录在 _begin_tray 里新建
        except Exception as e:
            log_ts(f"[相机质量] 初始化失败，已关闭: {e}")
            self.camera_qc = None

    def _new_camera_qc(self):
        H1, H3 = load_homography_matrices()
        self.camera_qc = _CQ.CameraQualityMonitor(os.path.join(self.tray_result_dir, "相机质量"),
                                                  Hs=[H1, np.eye(3), H3])

    def _begin_tray(self, scan_id=None):
        """新的一盘：建本盘结果目录和相机质量记录。上一盘没扫完（中途停止）时按新一盘从第 1 孔重新编号。"""
        if self._tray_open:
            if self.final_sample_position or self.scan_part_counter:
                log_ts(f"[样本流程] 上一盘只处理到第 {self.final_sample_position} 片就开始了新的一盘，新盘从第 1 片重新编号")
            if self.camera_qc is not None:
                self._camera_qc_finish_tray()
            self.final_sample_position = 0
            self.scan_part_counter = 0
            self.pending_sample_data = {}
            self.current_sample_total_start = None
        stamp = datetime.now().strftime("%H%M%S")
        name = f"tray{self.Tray_id}_{stamp}" if self.Tray_id is not None else f"scan_{stamp}"
        self.tray_result_dir = os.path.join(self.run_result_dir, name)
        self.fusion_result_dir = os.path.join(self.tray_result_dir, "融合结果")
        self.result_dir = os.path.join(self.tray_result_dir, "检测结果")
        os.makedirs(self.fusion_result_dir, exist_ok=True)
        os.makedirs(self.result_dir, exist_ok=True)
        _n = 2 * len(os.path.join(self.result_dir, "pos144_surface1_detect.jpg")) + 1
        if _n > 255:     # 数据库 sample.pic_path 是 varchar(255)，存“上表面图*下表面图”，超长时整条样本写不进库
            log_ts(f"[样本流程][警告] 结果目录太长：图片路径约 {_n} 字符，超过数据库 pic_path 上限 255，"
                   f"样本会写库失败。请把 XXP_RESULT_ROOT 设短（当前 {self.run_result_dir}）")
        self._scan_id = scan_id
        self._tray_open = True
        log_ts(f"[样本流程] 新的一盘，结果目录 {self.tray_result_dir}")
        if self._camera_qc_pool is not None:
            try:
                self._new_camera_qc()
            except Exception as e:
                log_ts(f"[相机质量] 新建本盘记录失败: {e}")
                self.camera_qc = None

    def _camera_qc_surface1(self, pos, img_back, img_focus, img_front_flipped, geom, comp=None):
        """上表面：同步算出切边（用于标注和判定），其余测量放到后台线程。返回同步结果 dict。"""
        if self.camera_qc is None:
            return None
        try:
            H1, H3 = load_homography_matrices()
            Hs = [H1, np.eye(3), H3]
            shapes = [img_back.shape, img_focus.shape, img_front_flipped.shape]
            if geom is None or geom.get("reason"):
                g = cv2.cvtColor(img_focus, cv2.COLOR_BGR2GRAY) if img_focus.ndim == 3 else img_focus
                geom = _RF.detect_geometry_robust(g)
            if geom.get("reason"):
                sync = {"error": "未找到元件(" + str(geom["reason"]) + ")"}
            else:
                sync = _CQ.piece_coverage(geom["center"], float(geom["radius"]), Hs, shapes)
            monitor = self.camera_qc
            spots = _CQ._env_on("XXP_CAMERA_QC_SPOTS", "0")

            def _bg():
                try:
                    def gray(im):
                        return cv2.cvtColor(im, cv2.COLOR_BGR2GRAY) if im.ndim == 3 else im
                    gb, gf, gr = gray(img_back), gray(img_focus), gray(img_front_flipped)
                    grays = [_RF.warp_image(gb, H1, gf.shape), gf, _RF.warp_image(gr, H3, gf.shape)]
                    rec = _CQ.analyze_position(grays, Hs, shapes, geom=geom, spots=spots)
                    if comp:      # 本孔扫描时叠加的拍摄位置补偿（mm），生成下一版补偿时要用
                        rec.update(comp_dx_mm=comp[0], comp_dy_mm=comp[1])
                    warn = monitor.add(pos, rec)
                    if warn:
                        log_ts(f"[相机质量] {warn}")
                        self.image_ui_queue.put({'type': 'camera_quality', 'data': warn})
                except Exception as e:
                    log_ts(f"[相机质量] pos{pos} 记录失败: {e}")

            self._camera_qc_pool.submit(_bg)
            return sync
        except Exception as e:
            log_ts(f"[相机质量] pos{pos} 失败: {e}")
            return None

    def _camera_qc_finish_tray(self):
        if self.camera_qc is None:
            return
        monitor = self.camera_qc

        def _fin():
            try:
                md, summ = monitor.finalize()
                txt = monitor.short_text(summ)
                log_ts(f"[相机质量] 整盘汇总已写入 {monitor.out_dir}；{txt}")
                self.image_ui_queue.put({'type': 'camera_quality', 'data': txt, 'summary_dir': monitor.out_dir})
            except Exception as e:
                log_ts(f"[相机质量] 汇总失败: {e}")

        self._camera_qc_pool.submit(_fin)   # 排在本盘所有位置之后执行
        self.camera_qc = None                # 下一盘的记录在收到它的第一组图时新建（目录按新盘号命名）

    def load_defect_model(self, model_key="old"):
        import traceback
        self.model_loaded = False
        self.sahi_model = None
        cfg = self.model_configs.get(model_key, None)
        if cfg is None:
            print(f"[ERR] 未知 model_key: {model_key} (可选: {list(self.model_configs.keys())})")
            return
        model_path = cfg["model_path"]
        conf = float(cfg.get("conf", 0.25))
        print("\n========== load_defect_model ==========")
        print("model_key:", model_key)
        print("model_path:", model_path)
        print("exists:", os.path.exists(model_path))
        print("torch:", torch.__version__)
        print("cuda_available:", torch.cuda.is_available())
        if not os.path.exists(model_path):
            print(f"[ERR] 模型文件不存在: {model_path}")
            return
        try:
            if model_key == "old":
                self.sahi_model = AutoDetectionModel.from_pretrained(
                    model_type="ultralytics",
                    model_path=model_path,
                    confidence_threshold=conf,
                    device="cuda:0" if torch.cuda.is_available() else "cpu"
                )
            elif model_key == "new":
                yolo_model = YOLO(model_path, task="detect")
                self.sahi_model = AutoDetectionModel.from_pretrained(
                    model_type="ultralytics",
                    model=yolo_model,
                    confidence_threshold=conf,
                    device="cuda:0" if torch.cuda.is_available() else "cpu"
                )
                print("YOLO internal model:", type(getattr(yolo_model, "model", None)))
                print("SAHI detection_model device:", getattr(self.sahi_model, "device", None))
            self.model_loaded = True
            self.active_model_key = model_key
            print(f"[OK] 模型加载成功，当前模式: {self.active_model_key}")
        except Exception as e:
            print(f"[ERR] 加载模型失败({model_key}): {e}")
            traceback.print_exc()
            self.model_loaded = False
            self.sahi_model = None

    @timer_decorator()

    def _ensure_stage2(self):
        """Lazy-load aoi_defect_v31 stage2 when XXP_STAGE2=1."""
        if getattr(self, "_aoi_stage2_ready", False):
            return True
        if getattr(self, "_aoi_stage2_failed", False):
            return False
        try:
            import sys
            from pathlib import Path
            repo = Path(__file__).resolve().parents[1]  # xxp_ui -> repo root
            # this file is under xxp_ui/; parent is ZDevelop_Confocal
            if str(repo) not in sys.path:
                sys.path.insert(0, str(repo))
            from aoi_defect_v31.infer_pipeline import Stage2Clf, crop_box, resolve_weight, LOCAL_S2, DEFAULT_S2, THR_JSON, CLASS_NAMES
            import json
            import torch
            s2_w = resolve_weight("AOI_S2_WEIGHTS", LOCAL_S2, DEFAULT_S2)
            device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
            self._aoi_clf = Stage2Clf(s2_w, device)
            thr = json.loads(THR_JSON.read_text(encoding="utf-8"))
            self._aoi_s2_thr = float(os.environ.get("AOI_S2_THR") or os.environ.get("XXP_STAGE2_THR") or thr.get("defect_prob_thr", 0.8))
            self._aoi_crop_box = crop_box
            self._aoi_class_names = CLASS_NAMES
            self._aoi_stage2_ready = True
            print(f"[XXP_STAGE2] loaded {s2_w} thr={self._aoi_s2_thr}")
            return True
        except Exception as e:
            self._aoi_stage2_failed = True
            print(f"[XXP_STAGE2] load failed: {e}")
            import traceback
            traceback.print_exc()
            if os.environ.get("XXP_FAIL_CLOSED", "0") == "1":
                raise
            return False

    def _stage2_filter_detection_data(self, bgr_or_rgb, detection_data):
        """Keep only boxes with P(defect) >= thr. dirt/other suppressed (脏污≠瑕疵)."""
        if not detection_data:
            return detection_data
        if not self._ensure_stage2():
            return detection_data
        t0 = time.perf_counter()
        img = bgr_or_rgb
        if img.ndim == 2:
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        crops, kept_meta = [], []
        for det in detection_data:
            xyxy = list(det[2])
            c = self._aoi_crop_box(img, xyxy)
            if c is None:
                continue
            crops.append(c)
            kept_meta.append(det)
        probs = self._aoi_clf.predict_batch(crops)
        out = []
        for det, pr in zip(kept_meta, probs):
            defect_p = float(pr[0])
            if defect_p >= self._aoi_s2_thr:
                # annotate score into a 5-tuple-compatible structure by rebuilding
                name, cid, box, score = det
                out.append((name, cid, box, float(score), defect_p))
            # else drop (dirt/other/nuisance)
        # normalize back to 4-tuple for downstream (name,id,box,score)
        norm = []
        for item in out:
            if len(item) == 5:
                name, cid, box, score, dp = item
                norm.append((name, cid, box, score))
            else:
                norm.append(item)
        print(f"[XXP_STAGE2] {len(detection_data)}->{len(norm)} boxes in {time.perf_counter()-t0:.3f}s thr={self._aoi_s2_thr}")
        return norm

    def _scratch_ridge_filter_detection_data(self, frame, detection_data):
        """Drop scratch boxes whose in-box bright-ridge score < thr (see aoi_defect_v31/scratch_ridge_filter.py)."""
        if not detection_data:
            return detection_data
        try:
            import sys
            from pathlib import Path
            repo = Path(__file__).resolve().parents[1]
            if str(repo) not in sys.path:
                sys.path.insert(0, str(repo))
            from aoi_defect_v31.scratch_ridge_filter import filter_detections, to_gray, DEFAULT_THR
            thr = float(os.environ.get("XXP_SCRATCH_RIDGE_THR", DEFAULT_THR))
            t0 = time.perf_counter()
            keep, dropped = filter_detections(to_gray(frame), detection_data, thr=thr)
            print(f"[XXP_SCRATCH_RIDGE] {len(detection_data)}->{len(keep)} boxes "
                  f"(dropped scratch scores: {[round(s, 1) for _, s in dropped]}) in {time.perf_counter()-t0:.3f}s thr={thr}")
            return keep
        except Exception as e:
            print(f"[XXP_SCRATCH_RIDGE] failed, keep all boxes: {e}")
            if os.environ.get("XXP_FAIL_CLOSED", "0") == "1":
                raise
            return detection_data

    def process_image_with_sahi(
        self,
        frame,
        conf_threshold=0.25,
        slice_height=1024,
        slice_width=1024,
        reuse_circle_info=None,
        geom=None
    ):
        total_start = time.perf_counter()
        step_timings = []
        try:
            log_ts("[检测流程] 开始 process_image_with_sahi")

            with StepTimer("圆形拟合与样品掩码", step_timings):
                _own_circle = os.environ.get("XXP_SURF2_OWN_CIRCLE", "0").strip() in ("1", "true", "True", "yes", "on")
                if reuse_circle_info is not None and _own_circle:
                    # 可选：第二面自己拟圆，失败才复用第一面的圆。
                    # 注意（2026-12-05 实测 3 轮×144 片）：默认的「复用第一面」重复性更好
                    # （面级轮间一致率 0.83–0.86 vs 自己拟圆 0.77–0.88），因为第二面拟圆本身不稳
                    # （每轮 3–19 张失败），所以默认不开。
                    masked_frame, circle_info = detect_and_mask_circle(frame, geom=geom)
                    if masked_frame is None or circle_info is None:
                        print("  >> 第二面拟圆失败，回退复用第一面拟圆")
                        masked_frame, circle_info = apply_circle_mask(frame, reuse_circle_info)
                elif reuse_circle_info is not None:
                    masked_frame, circle_info = apply_circle_mask(frame, reuse_circle_info)
                    if masked_frame is None or circle_info is None:
                        print("  >> 警告: 复用圆 mask 失败，改为重新拟圆")
                        masked_frame, circle_info = detect_and_mask_circle(frame, geom=geom)
                    else:
                        center_x, center_y = circle_info['center']
                        radius = circle_info['radius']
                        print(
                            f"  >> 复用第一面拟圆成功 - 圆心: ({center_x:.1f}, {center_y:.1f}), "
                            f"半径: {radius:.1f}px"
                        )
                else:
                    masked_frame, circle_info = detect_and_mask_circle(frame, geom=geom)

                if masked_frame is None or circle_info is None:
                    print("  >> 警告: 圆形拟合失败，使用原始图像进行检测")
                    masked_frame = frame
                    circle_info = None
                else:
                    center_x, center_y = circle_info['center']
                    radius = circle_info['radius']
                    print(f"  >> 圆形拟合/掩码完成 - 圆心: ({center_x:.1f}, {center_y:.1f}), 半径: {radius:.1f}px")

            with StepTimer("弱划痕增强", step_timings):
                if ENABLE_SCRATCH_ENHANCE:
                    infer_img = enhance_weak_scratches(
                        masked_frame,
                        clahe_clip=SCRATCH_CLAHE_CLIP,
                        tophat_length=SCRATCH_TOPHAT_LENGTH,
                        blend_alpha=SCRATCH_BLEND_ALPHA,
                        multi_scale=SCRATCH_MULTI_SCALE,
                        closing_length=SCRATCH_CLOSING_LENGTH
                    )
                else:
                    infer_img = masked_frame

            with StepTimer("推理图像格式准备", step_timings):
                if len(infer_img.shape) == 2:
                    rgb_frame = cv2.cvtColor(infer_img, cv2.COLOR_GRAY2RGB)
                else:
                    rgb_frame = infer_img.copy()

            with StepTimer("SAHI切片检测", step_timings):
                print(f"  >> 当前检测模型: {self.active_model_key}")
                # Align with aoi_defect_v31 tile training: 1024 / overlap 0.2 (was 0.0)
                _ovl = float(os.environ.get("XXP_SAHI_OVERLAP", "0.2"))
                _sh = int(slice_height) if slice_height else 1024
                _sw = int(slice_width) if slice_width else 1024
                print(f"  >> SAHI slice={_sw}x{_sh} overlap={_ovl} (v31 geometry)")
                result = get_sliced_prediction(
                    image=rgb_frame,
                    detection_model=self.sahi_model,
                    slice_height=_sh,
                    slice_width=_sw,
                    overlap_height_ratio=_ovl,
                    overlap_width_ratio=_ovl,
                    perform_standard_pred=True,
                    postprocess_type="NMS",
                    postprocess_match_threshold=0.9,
                    postprocess_match_metric="IOU"
                )

            with StepTimer("检测候选整理与区域判定", step_timings):
                annotator = Annotator(rgb_frame, line_width=1)
                detection_data = [
                    (det.category.name, det.category.id,
                     (det.bbox.minx, det.bbox.miny, det.bbox.maxx, det.bbox.maxy),
                     float(det.score.value))
                    for det in result.object_prediction_list
                ]
                # Optional stage2 rescoring BEFORE check_defect_in_region (flagged; default off)
                if os.environ.get("XXP_STAGE2", "0").strip() in ("1", "true", "True", "yes", "on"):
                    with StepTimer("stage2复判过滤", step_timings):
                        detection_data = self._stage2_filter_detection_data(rgb_frame, detection_data)
                # Optional scratch ridge check BEFORE check_defect_in_region (flagged; default off).
                # 在原始 frame（非弱划痕增强图）上校验划痕框内是否有线状结构，丢弃空框/淡纹/点串误报。
                if os.environ.get("XXP_SCRATCH_RIDGE", "0").strip() in ("1", "true", "True", "yes", "on"):
                    with StepTimer("划痕线状响应校验", step_timings):
                        detection_data = self._scratch_ridge_filter_detection_data(frame, detection_data)
                cnt = 0
                defect_details = []
                all_defects_for_check = []
                unqualified_reasons = []
                defects_to_mark = []

                original_gray_cache = None
                if ENABLE_CONTRAST_CALC:
                    if len(frame.shape) == 3:
                        original_gray_cache = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                    else:
                        original_gray_cache = frame

                for det in detection_data:
                    minx, miny, maxx, maxy = det[2]
                    width = maxx - minx
                    height = maxy - miny
                    defect_type = det[0]
                    defect_center_x = (minx + maxx) / 2
                    defect_center_y = (miny + maxy) / 2
                    region_ratio = -1
                    if circle_info is not None:
                        region_ratio = get_defect_region_ratio(
                            defect_type,
                            (minx, miny, maxx, maxy),
                            circle_info
                        )
                    defect_info = {
                        'type': defect_type,
                        'size': (width, height),
                        'position': (minx, miny, maxx, maxy),
                        'center': (defect_center_x, defect_center_y),
                        'region_ratio': region_ratio
                    }
                    all_defects_for_check.append(defect_info)

                for det in detection_data:
                    cnt += 1
                    minx, miny, maxx, maxy = det[2]
                    confidence = det[3]
                    width = maxx - minx
                    height = maxy - miny
                    defect_type = det[0]
                    region_ratio = -1
                    if circle_info is not None:
                        region_ratio = get_defect_region_ratio(
                            defect_type,
                            (minx, miny, maxx, maxy),
                            circle_info
                        )

                    contrast_metrics = None
                    if defect_type == 'splash' and ENABLE_CONTRAST_CALC and original_gray_cache is not None:
                        try:
                            contrast_metrics = calculate_contrast_metrics(
                                frame, (minx, miny, maxx, maxy), original_gray_cache
                            )
                        except Exception:
                            pass

                    is_qualified = True
                    reason = ""
                    if circle_info is not None:
                        is_qualified, reason = check_defect_in_region(
                            defect_type, (width, height),
                            {'type': defect_type, 'size': (width, height), 'region_ratio': region_ratio},
                            all_defects_for_check,
                            region_ratio,
                            circle_info['radius']
                        )
                    region_label = get_region_label(region_ratio)

                    # OUT 区域是样品外区域，直接丢弃：
                    # 不画框、不参与不合格、不进入最终上报。
                    if circle_info is not None and region_label == "OUT":
                        continue

                    is_ignored = (reason == "ignore")

                    # reason == "ignore" 的瑕疵不作为不合格，也不在结果图上画框。
                    if (not is_ignored) and (not is_qualified):
                        unqualified_reasons.append(reason)

                    defect_info = {
                        "id": cnt, "category": defect_type, "category_id": int(det[1]),
                        "confidence": float(confidence),
                        "bbox": {
                            "x1": float(minx), "y1": float(miny), "x2": float(maxx),
                            "y2": float(maxy), "width": float(width), "height": float(height)
                        },
                        "region": region_label,
                        "region_ratio": region_ratio,
                        "is_qualified": is_qualified,
                        "is_ignored": is_ignored,
                        "reason": reason
                    }
                    if contrast_metrics is not None:
                        defect_info['contrast_metrics'] = contrast_metrics
                    defect_details.append(defect_info)

                    if not is_ignored:
                        defects_to_mark.append((det[2], defect_type, confidence, is_qualified, region_ratio))

            with StepTimer("检测结果绘制", step_timings):
                result_img = annotator.result()
                for box_info in defects_to_mark:
                    box, defect_type, conf, is_qualified, region_ratio = box_info
                    if not is_qualified:
                        box_color = (0, 0, 255)
                        text_color = (255, 255, 255)
                    else:
                        box_color = (0, 255, 0)
                        text_color = (0, 0, 0)
                    region_label = get_region_label(region_ratio)
                    label = f"{defect_type}{region_label} {conf:.2f}"
                    x1, y1, x2, y2 = map(int, box)
                    cv2.rectangle(result_img, (x1, y1), (x2, y2), box_color, 1)
                    font = cv2.FONT_HERSHEY_SIMPLEX
                    font_scale = 0.4
                    thickness = 1
                    (tw, th), _ = cv2.getTextSize(label, font, font_scale, thickness)
                    cv2.rectangle(result_img, (x1, y1 - th - 8), (x1 + tw + 6, y1), box_color, -1)
                    cv2.putText(result_img, label, (x1 + 3, y1 - 4), font, font_scale, (0, 0, 0), thickness + 1, cv2.LINE_AA)
                    cv2.putText(result_img, label, (x1 + 3, y1 - 4), font, font_scale, text_color, thickness, cv2.LINE_AA)

                if circle_info is not None:
                    center_x, center_y = int(circle_info['center'][0]), int(circle_info['center'][1])
                    radius = int(circle_info['radius'])
                    cv2.circle(result_img, (center_x, center_y), radius, (0, 0, 255), 2)
                    cv2.circle(result_img, (center_x, center_y), 5, (0, 255, 0), -1)
                    regions = [0.333, 0.519, 0.815, 1]
                    colors = [(255, 100, 0), (0, 200, 0), (0, 100, 255), (0, 0, 255)]
                    for i, ratio in enumerate(regions):
                        r = int(radius * ratio)
                        thickness = 2 if i == len(regions) - 1 else 1
                        cv2.circle(result_img, (center_x, center_y), r, colors[i], thickness)

            print(f"  >> 检测完成，共检测到 {cnt} 个瑕疵，不合格 {len(unqualified_reasons)} 个")
            if unqualified_reasons:
                for r in unqualified_reasons[:3]:
                    print(f"     - {r}")
                if len(unqualified_reasons) > 3:
                    print(f"     ... (还有{len(unqualified_reasons)-3}个)")

            print_step_summary(
                "单面检测 process_image_with_sahi 分步骤耗时统计",
                step_timings,
                time.perf_counter() - total_start
            )
            return result_img, result, cnt, defect_details, circle_info

        except Exception as e:
            print_step_summary(
                "单面检测 process_image_with_sahi 异常前耗时统计",
                step_timings,
                time.perf_counter() - total_start
            )
            print(f"处理图像时出错: {e}")
            import traceback
            traceback.print_exc()
            return None, None, 0, [], None

    def getInfoFromDebug(self):
        while True:
            data = None
            try:
                data = self.debug_image_queue.get(timeout=2)
                if not data:
                    continue
                _sid = data.get('scan_id') if isinstance(data, dict) else None
                if not self._tray_open or (_sid is not None and _sid != self._scan_id):
                    self._begin_tray(_sid)
                if not self._sync_surface(data):
                    continue
                if data.get('capture_failed') or any(c not in data for c in _SCAN_CAMS):
                    _miss = data.get('missing') or [c for c in _SCAN_CAMS if c not in data]
                    self._commit_failed_surface(self.scan_part_counter, _miss, '补拍后三台相机仍未到齐')
                    continue

                surface_total_start = time.perf_counter()
                surface_timings = []
                sample_completed = False
                sample_completed_position = None

                if self.scan_part_counter == 0 or self.current_sample_total_start is None:
                    self.current_sample_total_start = surface_total_start
                    self.current_sample_processing_elapsed = 0.0

                part_number = self.scan_part_counter + 1
                surface_type = "上表面" if part_number == 1 else "下表面"
                log_ts(f"[样本流程] 接收到样本第 {part_number} 部分（{surface_type}）图像")

                with StepTimer("原始图像保存与焦前翻转", surface_timings):
                    Image.fromarray(data['DA3562103']['frame']).save(data['DA3562103']['pic_path'])
                    img_2117_rotated = Image.fromarray(data['DA3562117']['frame'])
                    img_2117 = np.array(img_2117_rotated)
                    flip_img = cv2.flip(img_2117, 1)
                    flip_img_pil = Image.fromarray(flip_img)
                    flip_img_pil.save(data['DA3562117']['pic_path'])
                    img_7093_flipped = Image.fromarray(data['DA3827093']['frame'])
                    img_7093_flipped.save(data['DA3827093']['pic_path'])
                    current_pic_paths = [
                        data['DA3562103']['pic_path'],
                        data['DA3562117']['pic_path'],
                        data['DA3827093']['pic_path']
                    ]

                with StepTimer("检测结果路径准备", surface_timings):
                    pos_for_filename = self.final_sample_position + 1
                    current_result_pic_path = os.path.join(
                        self.result_dir,
                        f"pos{pos_for_filename}_surface{part_number}_detect.jpg"
                    )

                log_ts(f"[融合流程] 开始处理第 {part_number} 部分（{surface_type}）")

                with StepTimer("融合输入准备", surface_timings):
                    img_back = data['DA3827093']['frame'].copy()
                    img_focus = data['DA3562103']['frame'].copy()
                    img_front = data['DA3562117']['frame'].copy()
                    flip_img_front = cv2.flip(img_front, 1)
                    fusion_image_list = [img_back, img_focus, flip_img_front]

                with StepTimer("融合前图像保存", surface_timings):
                    pos_for_filename = self.final_sample_position + 1
                    pre_fusion_dir = os.path.join(self.fusion_result_dir, "pre_fusion_images")
                    os.makedirs(pre_fusion_dir, exist_ok=True)
                    img_back_path = os.path.join(pre_fusion_dir, f"pos{pos_for_filename}_surface{part_number}_焦后.jpg")
                    cv2.imwrite(img_back_path, img_back)
                    img_focus_path = os.path.join(pre_fusion_dir, f"pos{pos_for_filename}_surface{part_number}_焦面.jpg")
                    cv2.imwrite(img_focus_path, img_focus)
                    flip_img_front_path = os.path.join(pre_fusion_dir, f"pos{pos_for_filename}_surface{part_number}_焦前.jpg")
                    cv2.imwrite(flip_img_front_path, flip_img_front)

                # ==================================================
                # 检测输入选择：
                # 第 1 面 / 上表面：正常执行三焦面配准融合，并用融合图检测；
                # 第 2 面 / 下表面：跳过单应矩阵加载和图像配准融合，直接用焦面图检测。
                # ==================================================
                _s1_input = os.environ.get("XXP_SURFACE1_INPUT", "fused").strip().lower()
                if part_number == 1 and _s1_input == "focus":
                    # 可选：上表面直接用焦面图检测（XXP_SURFACE1_INPUT=focus）。
                    # 2026-12-05：旧融合的平边方向检测会跳变，已在 Regis_Fusion_lixian.detect_geometry_robust 中修正；
                    # 修正后融合图的轮间一致率（0.852）高于焦面图（0.819），故默认仍用融合图。
                    fused_image = None
                    warped_images = None
                    detect_input_image = img_focus.copy()
                    detect_input_source = "上表面焦面图（XXP_SURFACE1_INPUT=focus）"
                    log_ts("[融合流程] 上表面使用焦面图检测（未做融合）")
                elif part_number == 1:
                    with StepTimer("单应矩阵加载", surface_timings):
                        H1_to_ref, H3_to_ref = load_homography_matrices()
                        homographies = [H1_to_ref, np.eye(3), H3_to_ref]

                    with StepTimer("图像配准融合", surface_timings):
                        fused_image, warped_images = fusion_with_known_matrices(
                            fusion_image_list,
                            homographies=homographies,
                            result_dir=self.fusion_result_dir,
                            verbose=True,
                            use_downscale=False
                        )

                    with StepTimer("融合结果保存", surface_timings):
                        pos_for_filename = self.final_sample_position + 1
                        fusion_result_filename = f"fused_image_pos{pos_for_filename}_surface{part_number}.jpg"
                        fusion_result_path = os.path.join(self.fusion_result_dir, fusion_result_filename)
                        if fused_image is not None:
                            cv2.imwrite(fusion_result_path, fused_image)
                            log_ts(f"[融合流程] 上表面融合结果已保存: {fusion_result_path}")
                            detect_input_image = fused_image
                            detect_input_source = "上表面融合图"
                        else:
                            log_ts("[融合流程] 警告: 上表面 fused_image 为 None，回退为焦面图检测")
                            detect_input_image = img_focus.copy()
                            detect_input_source = "上表面焦面图（融合失败回退）"
                else:
                    fused_image = None
                    warped_images = None
                    detect_input_image = img_focus.copy()
                    detect_input_source = "下表面焦面图"
                    log_ts("[融合流程] 下表面跳过单应矩阵加载和图像配准融合，直接使用焦面图进行检测")

                surface_qc = None
                _geom = None
                if part_number == 1:
                    _geom = _RF.LAST_FUSION_GEOM if fused_image is not None else None
                    surface_qc = self._camera_qc_surface1(pos_for_filename, img_back, img_focus, flip_img_front, _geom,
                                                          comp=data.get('scan_comp_mm'))

                defections = []
                res = 1
                surface_review = False
                result_img = None
                defect_count = 0
                defect_details = []
                used_circle_info = None

                if self.model_loaded:
                    with StepTimer("瑕疵检测完整流程", surface_timings):
                        reuse_circle_info = None

                        # 同一个样品的第二面优先复用第一面拟好的圆，避免重复耗时拟圆。
                        if self.scan_part_counter == 1 and self.pending_sample_data:
                            reuse_circle_info = self.pending_sample_data.get('circle_info', None)
                            if reuse_circle_info is not None:
                                log_ts("[检测流程] 第二面启用第一面拟圆复用 mask")

                        log_ts(f"[检测流程] 当前检测输入: {detect_input_source}")

                        result_img, _, defect_count, defect_details, used_circle_info = self.process_image_with_sahi(
                            detect_input_image,
                            conf_threshold=0.25,
                            slice_height=1024,
                            slice_width=1024,
                            reuse_circle_info=reuse_circle_info,
                            geom=_geom if part_number == 1 else None
                        )
                    log_ts(f"[检测流程] 瑕疵检测完成，检测到 {defect_count} 个瑕疵")

                    with StepTimer("检测结果图保存与缺陷上报整理", surface_timings):
                        # 外圆拟合失败：无法分区、无法按规则判定 → 该面按 NG（fail-closed）。
                        # 旧行为是跳过规则判定、默认 OK；设 XXP_CIRCLE_FAIL_NG=0 可恢复旧行为。
                        circle_fail_ng = (
                            used_circle_info is None
                            and os.environ.get("XXP_CIRCLE_FAIL_NG", "1").strip() not in ("0", "false", "False", "no", "off")
                        )
                        if circle_fail_ng and result_img is not None:
                            cv2.putText(result_img, "CIRCLE FIT FAILED -> NG", (30, 60), cv2.FONT_HERSHEY_SIMPLEX,
                                        1.6, (0, 0, 0), 8, cv2.LINE_AA)
                            cv2.putText(result_img, "CIRCLE FIT FAILED -> NG", (30, 60), cv2.FONT_HERSHEY_SIMPLEX,
                                        1.6, (0, 0, 255), 3, cv2.LINE_AA)
                        if result_img is not None:
                            cv2.imwrite(current_result_pic_path, result_img)
                        if circle_fail_ng:
                            log_ts("[检测流程] 外圆拟合失败，无法按分区规则判定 → 该面判 NG")
                            res = 0
                            defections.append({
                                'defection_type': 'circle_fit_failed',
                                'defection_pos': (0, 0),
                                'defection_size': 0,
                                'reason': '外圆拟合失败，按 NG 处理'
                            })
                        # 视场切边：焦面相机（检测图坐标系）里元件外圆被画面边框切掉，D 区有一段没拍到。
                        _cut = (surface_qc or {}).get("margin_focus")
                        if _cut is not None and _cut < 0:
                            _txt = f"FOV CUT {-_cut:.0f}px"
                            if result_img is not None:
                                cv2.putText(result_img, _txt, (30, 120), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 8, cv2.LINE_AA)
                                cv2.putText(result_img, _txt, (30, 120), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 165, 255), 3, cv2.LINE_AA)
                                cv2.imwrite(current_result_pic_path, result_img)
                            try:
                                _cut_ng = float(os.environ.get("XXP_FOV_CUT_NG", "0") or 0)
                            except ValueError:
                                _cut_ng = 0.0
                            if _cut_ng > 0 and -_cut > _cut_ng:
                                log_ts(f"[检测流程] 视场切边 {-_cut:.0f}px > {_cut_ng:.0f}px（XXP_FOV_CUT_NG）→ 该面判 NG")
                                res = 0
                                defections.append({
                                    'defection_type': 'fov_cut',
                                    'defection_pos': (0, 0),
                                    'defection_size': float(-_cut),
                                    'reason': f'视场切边 {-_cut:.0f}px，D 区未完整检测'
                                })
                        has_unqualified = any(
                            (not d.get('is_qualified', True)) and (not d.get('is_ignored', False))
                            for d in defect_details
                        )
                        if has_unqualified:
                            res = 0
                            _bad = [d for d in defect_details
                                    if (not d.get('is_qualified', True)) and (not d.get('is_ignored', False))]
                            if (os.environ.get("XXP_REVIEW_BORDERLINE", "1").strip() not in ("0", "false", "False", "no", "off")
                                    and not circle_fail_ng and all(is_borderline_defect(d) for d in _bad)):
                                surface_review = True
                                log_ts("[检测流程] 本面超标框均为临界框 → NG 但标记待复核(review_needed)")
                            for defect in _bad:
                                bbox = defect["bbox"]
                                defections.append({
                                    'defection_type': defect["category"],
                                    'defection_pos': ((bbox["x1"] + bbox["x2"]) / 2, (bbox["y1"] + bbox["y2"]) / 2),
                                    'defection_size': max(bbox["width"], bbox["height"]),
                                    'reason': ("[待复核] " if is_borderline_defect(defect) else "") + defect.get('reason', '')
                                })
                else:
                    # 模型未加载：默认 fail-closed 判 NG（2026-12-05 起工厂也默认如此）。
                    # 旧行为是工厂随机给 OK/NG —— 一旦模型没加载上，结果完全不可重复。
                    # 只有显式设 XXP_FAIL_CLOSED=0 才走随机模拟（仅供无相机的演示）。
                    _fail_closed = os.environ.get("XXP_FAIL_CLOSED", "1")
                    if str(_fail_closed) == "1":
                        log_ts("[检测流程] 错误: 模型未加载，fail-closed → 判 NG（不随机）")
                        res = 0
                        defections = [{
                            'defection_type': 'model_missing',
                            'defection_pos': (0, 0),
                            'defection_size': 0,
                            'reason': 'model_not_loaded'
                        }]
                    else:
                        log_ts("[检测流程] 警告: 模型未加载，使用随机结果进行模拟")
                        res = random.randint(0, 1)

                self._save_surface_details(part_number, res, defect_details, used_circle_info, defections,
                                           current_pic_paths, surface_qc)
                with StepTimer("单面结果缓存/合并/发送UI", surface_timings):
                    sample_completed_position = self._commit_surface(
                        part_number, res, current_pic_paths, defections, current_result_pic_path,
                        result_img, used_circle_info, surface_review, surface_qc)
                    sample_completed = sample_completed_position is not None

                surface_total_elapsed = time.perf_counter() - surface_total_start
                self.current_sample_processing_elapsed += surface_total_elapsed
                print_step_summary(
                    f"pos{pos_for_filename}_surface{part_number} 单面处理分步骤耗时统计",
                    surface_timings,
                    surface_total_elapsed
                )

                if sample_completed:
                    sample_processing_elapsed = self.current_sample_processing_elapsed
                    sample_wall_elapsed = None
                    if self.current_sample_total_start is not None:
                        sample_wall_elapsed = time.perf_counter() - self.current_sample_total_start
                    log_ts("=" * 80)
                    log_ts(f"样本 {sample_completed_position} 两面处理总耗时: {sample_processing_elapsed:.3f} 秒")
                    if sample_wall_elapsed is not None:
                        log_ts(f"样本 {sample_completed_position} 两面流程墙钟耗时: {sample_wall_elapsed:.3f} 秒")
                    log_ts("=" * 80)
                    self.current_sample_total_start = None
                    self.current_sample_processing_elapsed = 0.0

            except queue.Empty:
                pass
            except Exception as e:
                print(f"图像处理过程中发生严重错误: {e}")
                import traceback
                traceback.print_exc()
                _h = data.get('hole') if isinstance(data, dict) else None
                _committed = False
                if _h and (self.final_sample_position + 1, self.scan_part_counter) == (int(_h), int(data.get('surface', -1))):
                    try:      # 新格式：这一面记“处理出错”判 NG，片号保持对齐，不丢整片
                        self._commit_failed_surface(self.scan_part_counter, [], f'处理出错：{e}')
                        _committed = True
                    except Exception as e2:
                        print(f"记录处理出错的一面也失败了: {e2}")
                if not _committed:
                    self.pending_sample_data = {}
                    self.scan_part_counter = 0
                    self.current_sample_total_start = None
                    self.current_sample_processing_elapsed = 0.0

    def _sync_surface(self, data):
        """按 Debug 发来的孔号 / 面号对齐（2026-12-09）。返回 False 表示这一组丢弃。

        原来检测进程按到达顺序“两面配一片”：只要中途丢了一面，整盘余下的片全部错位，最后卡在 144。
        现在每组带 hole（1..144）/ surface（0 = 第一面，1 = 第二面）：落后的（重复、过时）丢弃；
        跳过的面按“采图失败”补上，后面的片照常对齐。老格式（没有 hole）仍按到达顺序。"""
        hole, surf = data.get('hole'), data.get('surface')
        if not hole or surf not in (0, 1):
            return True
        got = (int(hole), int(surf))
        exp = (self.final_sample_position + 1, self.scan_part_counter)
        if got < exp:
            log_ts(f"[样本流程][警告] 收到第 {got[0]} 孔第 {got[1] + 1} 面，但已处理到第 {exp[0]} 孔第 {exp[1] + 1} 面：重复或过时的一组，丢弃")
            return False
        guard = 0
        while (self.final_sample_position + 1, self.scan_part_counter) < got and guard < 288:
            guard += 1
            h, sf = self.final_sample_position + 1, self.scan_part_counter
            log_ts(f"[样本流程][警告] 第 {h} 孔第 {sf + 1} 面没有收到图（下一组已是第 {got[0]} 孔第 {got[1] + 1} 面），按采图失败处理")
            self._commit_failed_surface(sf, ['全部相机'], '没有收到这一面的图')
        return True

    def _commit_failed_surface(self, part_idx, missing, reason):
        """这一面没采到完整的三相机图：判 NG（宁可多判，不漏判），标“采图失败，需复检”，生成一张说明图。"""
        part_number = int(part_idx) + 1
        hole = self.final_sample_position + 1
        cam_cn = {'DA3827093': '焦后', 'DA3562117': '焦前', 'DA3562103': '焦面'}
        miss_cn = [cam_cn.get(c, str(c)) for c in (missing or [])]
        surf_cn = '上表面' if part_number == 1 else '下表面'
        os.makedirs(self.result_dir, exist_ok=True)
        path = os.path.join(self.result_dir, f"pos{hole}_surface{part_number}_detect.jpg")
        img = np.full((512, 512, 3), 60, np.uint8)
        cv2.putText(img, "CAPTURE FAILED", (40, 200), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 255), 3, cv2.LINE_AA)
        cv2.putText(img, f"hole {hole} surface {part_number}", (40, 270), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2, cv2.LINE_AA)
        try:
            cv2.imencode('.jpg', img)[1].tofile(path)
        except Exception as e:
            log_ts(f"[样本流程] 采图失败说明图保存失败: {e}")
        why = (f"缺{'、'.join(miss_cn)}，" if miss_cn else '') + str(reason)
        log_ts(f"[样本流程][警告] 第 {hole} 孔{surf_cn}采图失败（{why}）→ 这一片判 NG，需复检")
        defect = {'defection_type': 'capture_failed', 'defection_pos': (0, 0), 'defection_size': 0,
                  'reason': f"{surf_cn}采图失败：{why}"}
        if self.scan_part_counter == 0 or self.current_sample_total_start is None:
            self.current_sample_total_start = time.perf_counter()
            self.current_sample_processing_elapsed = 0.0
        done = self._commit_surface(part_number, 0, [], [defect], path, img, None, False, None,
                                    flags=[f"{surf_cn}采图失败（{why}），需复检"])
        if done is not None:
            self.current_sample_total_start = None
            self.current_sample_processing_elapsed = 0.0
        return done

    def _commit_surface(self, part_number, res, current_pic_paths, defections, current_result_pic_path,
                        result_img, used_circle_info, surface_review, surface_qc, flags=None):
        """一面的结果：第 1 面缓存，第 2 面与第 1 面合并成一片发给 UI。返回完成的片号，未完成返回 None。"""
        sample_completed_position = None
        if self.scan_part_counter == 0:
            self.pending_sample_data = {
                'quality': res,
                'pic_path': current_pic_paths,
                'defections': defections,
                'result_pic_path': current_result_pic_path,
                'result_img': result_img,
                'circle_info': used_circle_info,
                'review': surface_review,
                'camera_qc': surface_qc,
                'flags': list(flags or []),
            }
            self.scan_part_counter = 1
            log_ts("[样本流程] 第一部分处理完成，等待第二部分")
        elif self.scan_part_counter == 1:
            log_ts("[样本流程] 第二部分处理完成，开始合并最终结果")
            first_part_data = self.pending_sample_data
            final_res = 1 if first_part_data['quality'] == 1 and res == 1 else 0
            # 待复核：整片 NG，且每个判 NG 的面都只因临界框而 NG
            _ng_surfaces = [(first_part_data['quality'], first_part_data.get('review', False)), (res, surface_review)]
            review_needed = final_res == 0 and all(rv for q, rv in _ng_surfaces if q == 0)
            final_defections = first_part_data['defections'] + defections
            self.final_sample_position += 1
            result_dir = self.result_dir
            os.makedirs(result_dir, exist_ok=True)

            tray_id = self.Tray_id if self.Tray_id is not None else "unknown_tray"
            base_name = f"{tray_id}_pos{self.final_sample_position}"
            # first_part_data 是第 1 面 / 上表面；result_img 是第 2 面 / 下表面。
            # 原代码这里把上下表面文件名写反了，现已修正。
            surface1_path = os.path.join(result_dir, f"{base_name}_surface上.jpg")
            if first_part_data['result_img'] is not None:
                cv2.imwrite(surface1_path, first_part_data['result_img'])
            surface2_path = os.path.join(result_dir, f"{base_name}_surface下.jpg")
            if result_img is not None:
                cv2.imwrite(surface2_path, result_img)

            final_sample_data = {
                'Tray_id': self.Tray_id,
                'quality': final_res,
                'pic_path': {'surface_1': first_part_data['pic_path'], 'surface_2': current_pic_paths},
                'pos': self.final_sample_position,
                'defections': final_defections,
                'result_pic_path': {
                    'surface_1': first_part_data['result_pic_path'],
                    'surface_2': current_result_pic_path
                },
                # 顺序保持与 surface_1 / surface_2 一致：
                # surface_1 = 第 1 面 / 上表面，surface_2 = 第 2 面 / 下表面。
                'result_img': [first_part_data['result_img'], result_img],
                'review_needed': review_needed,
                'quality_flags': (self._quality_flags(first_part_data.get('camera_qc'))
                                  + first_part_data.get('flags', []) + list(flags or []))
            }
            print(final_sample_data)
            self.image_ui_queue.put({'type': 'Sample_detection_result', 'sample_data': final_sample_data})
            log_ts(f"[样本流程] 样本 {self.final_sample_position} 的最终结果已发送到UI，最终质量: {'合格' if final_res == 1 else '不合格'}")
            sample_completed_position = self.final_sample_position
            self.pending_sample_data = {}
            self.scan_part_counter = 0

            if self.final_sample_position >= 144:
                self._camera_qc_finish_tray()
                self.final_sample_position = 0
                self._tray_open = False
                self.image_ui_queue.put({'type': 'info', 'data': 'finish'})
                log_ts("[样本流程] 所有样本处理完成")
                # print_performance_stats()
        return sample_completed_position

    def _save_surface_details(self, part_number, res, defect_details, circle_info, defections, pic_paths, qc):
        """每面的检测明细（全部框：类别、置信度、尺寸、分区、判定理由）写成 JSON：<盘>/检测明细/pos{N}_surface{k}.json。
        供良率报表、判定规则试算、模型阈值评估离线使用；写失败只打印，不影响检测。设 XXP_SAVE_DETAILS=0 关闭。"""
        if os.environ.get("XXP_SAVE_DETAILS", "1").strip() in ("0", "false", "False", "no", "off"):
            return
        try:
            import json as _json
            d = os.path.join(getattr(self, "tray_result_dir", None) or os.path.dirname(self.result_dir), "检测明细")
            os.makedirs(d, exist_ok=True)
            pos = self.final_sample_position + 1
            surf = self.scan_part_counter + 1
            ci = None
            if circle_info:
                ci = {"center": [float(circle_info["center"][0]), float(circle_info["center"][1])],
                      "radius": float(circle_info["radius"]), "source": str(circle_info.get("source", ""))}
            rec = {
                "version": 1, "tray_id": self.Tray_id, "pos": pos, "surface": surf, "part_number": part_number,
                "time": time.strftime("%Y-%m-%d %H:%M:%S"), "verdict": int(res),
                "model": getattr(self, "active_model_key", os.environ.get("XXP_MODEL_KEY", "new")),
                "conf_threshold": float((self.model_configs.get(getattr(self, "active_model_key", ""), {}) or {}).get("conf", 0.25)),
                "part_no": os.environ.get("XXP_RECIPE") or "",
                "circle": ci,
                "defects": [{k: v for k, v in dd.items() if k != "contrast_metrics"} for dd in (defect_details or [])],
                "reasons": [str(x.get("reason", x.get("defection_type", ""))) for x in (defections or [])],
                "pic_paths": [str(x) for x in (pic_paths or [])] if isinstance(pic_paths, (list, tuple)) else str(pic_paths),
                "camera_qc": {k: (float(v) if isinstance(v, (int, float)) else v) for k, v in (qc or {}).items()
                              if isinstance(v, (int, float, str, bool)) or v is None},
            }
            with open(os.path.join(d, f"pos{pos}_surface{surf}.json"), "w", encoding="utf-8") as f:
                _json.dump(rec, f, ensure_ascii=False, default=str)
        except Exception as e:  # noqa: BLE001
            print(f"[检测明细] 保存失败（不影响检测）: {e}")

    @staticmethod
    def _quality_flags(qc):
        """整片的采图质量标记（UI/数据库可选读取；不影响判定）。"""
        flags = []
        if not qc:
            return flags
        if qc.get("error"):
            flags.append("上表面相机质量：" + qc["error"])
            return flags
        for c in _CQ.CAMS:
            m = qc.get(f"margin_{c}")
            if m is not None and m < 0:
                flags.append(f"上表面{_CQ.CAM_CN[c]}相机视场切边{-m:.0f}px")
        return flags

    def getInfoFromUI(self):
        while True:
            try:
                data = self.ui_image_queue.get(timeout=2)
                if data:
                    print('图像处理进程接收到UI消息：', data)
                    if data['type'] == 'info':
                        self.Tray_id = data['data']['tray_id']
                    elif data['type'] == 'reload_model':
                        self.load_defect_model()
            except queue.Empty:
                pass