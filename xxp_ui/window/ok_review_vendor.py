# -*- coding: utf-8 -*-
"""OK 片复核 / 外测真值：工厂拟圆与分区规则、平边几何、亮脊响应（原样抽取，勿手改）。

由构建脚本从以下源文件逐函数抽取，函数体未改动：
  - 福特科结题/ZDevelop_Confocal/xxp_ui/image_processor_updown.py
  - 福特科结题/ZDevelop_Confocal/aoi_defect_v31/scratch_ridge_filter.py
  - ftk_handoff_20261202/ftk_handoff/algos/edge_geometry.py
scipy.ndimage 的 5 个用法换成了下面的 numpy/OpenCV 等价实现（_NDI），以免多装依赖。
生成时间：2026-12-03 17:04
"""
from __future__ import annotations
import math
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Sequence

import cv2
import numpy as np


class _NDI:
    """scipy.ndimage 子集（只覆盖 edge_geometry 用到的参数组合）。"""

    @staticmethod
    def gaussian_filter(a, sigma):
        sy, sx = sigma if isinstance(sigma, (tuple, list)) else (sigma, sigma)
        return cv2.GaussianBlur(np.asarray(a, np.float32), (0, 0), sigmaX=float(sx), sigmaY=float(sy),
                                borderType=cv2.BORDER_REFLECT)

    @staticmethod
    def gaussian_filter1d(x, sigma, mode="wrap"):
        x = np.asarray(x, np.float64); r = int(4.0 * sigma + 0.5)
        k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2); k /= k.sum()
        xp = np.pad(x, r, mode="wrap" if mode == "wrap" else "reflect")
        return np.convolve(xp, k, mode="valid")

    @staticmethod
    def median_filter(x, size, mode="wrap"):
        x = np.asarray(x, np.float64); h = size // 2
        xp = np.pad(x, h, mode="wrap" if mode == "wrap" else "reflect")
        return np.median(np.lib.stride_tricks.sliding_window_view(xp, size), axis=1)

    @staticmethod
    def binary_closing(m, structure, border_value=0):
        k = np.ones(len(structure), int); n = len(k)
        dil = np.convolve(np.asarray(m, int), k, mode="same") > 0
        return np.convolve(dil.astype(int), k, mode="same") == n

    @staticmethod
    def label(m):
        n, lab = cv2.connectedComponents(np.asarray(m, np.uint8)[None], connectivity=4)
        return lab[0], n - 1


ndi = _NDI()


# ---------------------------------------------------------------- image_processor_updown.py
PIXEL_SIZE_UM = 1.375
PHYSICAL_DIAMETER_UM = 2700.0
PHYSICAL_RADIUS_PX = PHYSICAL_DIAMETER_UM / PIXEL_SIZE_UM / 2.0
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

def detect_and_mask_circle(image):
    """
    使用“内边缘锚定”的楔形片外径拟圆方法检测圆形并输出掩码。
    完全兼容原接口：return masked_img, circle_info

    注意：
    - 先拟合样品亮边内侧圆；
    - 再用一一对应的外侧边界点拟合外径圆；
    - 通过“外径半径 - 内边缘半径”的厚度约束，避免拟到工装盘。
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

    init_center = (w / 2.0, h / 2.0)

    try:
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
            return None, None

        # 先拟合亮边内侧圆，用它作为样品位置锚点。
        cx_inner, cy_inner, r_inner_fit, inner_inlier_points = ransac_circle(
            inner_points,
            iterations=3000,
            threshold=10,
            seed=42,
            expected_radius=None,
            expected_center=init_center,
            center_tol=120,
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
            return None, None

        expected_outer_radius = r_inner_fit + float(np.median(edge_width[valid_pair]))

        cx, cy, r_outer_fit, inlier_points = ransac_circle(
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
            print(
                f"外径拟圆厚度异常: inner_r={r_inner_fit:.1f}, "
                f"outer_r={r_outer_fit:.1f}, width={final_edge_width:.1f}"
            )
            return None, None

    except Exception as e:
        print(f"外径拟圆失败: {e}")
        return None, None

    # mask 半径严格等于拟合外径，不再外扩。
    # 这样圆外工装盘区域会在检测前被置黑，减少工装盘崩边误报。
    R_extended = r_outer_fit

    mask = np.zeros((h, w), dtype=np.uint8)
    cv2.circle(mask, (int(round(cx)), int(round(cy))), int(round(R_extended)), 255, -1)

    masked_img = cv2.bitwise_and(img, img, mask=mask)

    circle_info = {
        'center': (cx, cy),
        'radius': r_outer_fit,
        'extended_radius': R_extended
    }

    return masked_img, circle_info

def check_defect_in_region(defect_type, defect_size, defect_info, all_defects, region_ratio, radius):
    width, height = defect_size
    pixel_factor = 5.5 / 4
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

        spot_threshold = 10 / pixel_factor  # 10 μm -> px
        scratch_width_threshold = 10 / pixel_factor  # 10 μm -> px
        scratch_length_threshold = 300 / pixel_factor  # 300 μm -> px

        if defect_type == 'splash':
            if max_size >= spot_threshold:
                return False, (
                    f"区域A中发现超标麻点"
                    f"（尺寸{width:.1f}x{height:.1f}px，"
                    f"阈值{spot_threshold:.1f}px，约10μm）"
                )

        elif defect_type == 'scratch':
            scratch_length = max(width, height)
            scratch_width = min(width, height)

            # 先判断划痕宽度
            if scratch_width >= scratch_width_threshold:
                return False, (
                    f"区域A中发现超宽划痕"
                    f"（宽度{scratch_width:.1f}px，"
                    f"阈值{scratch_width_threshold:.1f}px，约10μm）"
                )

            # 再判断划痕长度
            if scratch_length >= scratch_length_threshold:
                return False, (
                    f"区域A中发现超长划痕"
                    f"（长度{scratch_length:.1f}px，"
                    f"阈值{scratch_length_threshold:.1f}px，约300μm）"
                )

            # A区划痕数量统计，严格限定在 region_ratio < 0.333
            scratch_count = sum(
                1 for d in all_defects
                if d['type'] == 'scratch'
                and 0 <= d.get('region_ratio', -1) < 0.333
            )

            if scratch_count >= 2:
                return False, f"区域A中划痕数量超标（{scratch_count}条，允许<2条）"

    elif 0.333 <= region_ratio < 0.519:
        if defect_type == 'splash':
            min_threshold = 10 / pixel_factor
            max_threshold = 50 / pixel_factor
            if max_size < min_threshold:
                return True, ""
            elif max_size > max_threshold:
                return False, f"区域B中发现过大麻点（尺寸{width:.1f}x{height:.1f}px，最大阈值{max_threshold:.1f}px）"
            else:
                valid_splash_count = sum(1 for d in all_defects if d['type'] == 'splash' and 0.333 <= d['region_ratio'] < 0.519 and min_threshold <= max(d['size']) <= max_threshold)
                if valid_splash_count > 5:
                    return False, f"区域B中(10-50μm)麻点数量超标（{valid_splash_count}个，允许≤5个）"
        elif defect_type == 'scratch':
            threshold = 40 / pixel_factor
            if max_size >= threshold:
                return False, f"区域B中发现超标划痕（尺寸{width:.1f}x{height:.1f}px，阈值{threshold:.1f}px）"
            total_scratch_length = sum(max(d['size']) for d in all_defects if d['type'] == 'scratch' and 0.333<= d['region_ratio'] < 0.519)
            max_total = 67.5 / pixel_factor
            if total_scratch_length > max_total:
                return False, f"区域B中划痕总长度超标（{total_scratch_length:.1f}px，阈值{max_total:.1f}px）"

    elif 0.519 <= region_ratio < 0.815:
        if defect_type == 'splash':
            max_threshold = 200 / pixel_factor
            if max_size > max_threshold:
                return False, f"区域C中发现超大麻点（尺寸{width:.1f}x{height:.1f}px，最大阈值{max_threshold:.1f}px）"
        elif defect_type == 'scratch':
            threshold = 40 / pixel_factor
            if max_size >= threshold:
                return False, f"区域C中发现超标划痕（尺寸{width:.1f}x{height:.1f}px，阈值{threshold:.1f}px）"

    elif 0.815 <= region_ratio <= 1:
        if defect_type == 'chipping':
            threshold = 100 / pixel_factor
            if width >= threshold or height >= threshold:
                return False, f"区域D中发现超标崩边（尺寸{width:.1f}x{height:.1f}px，阈值{threshold:.1f}px）"
        elif defect_type in ['splash', 'scratch']:
            return True, "ignore"

    return True, ""


# ---------------------------------------------------------------- scratch_ridge_filter.py
SIGMA = 1.5
PAD = 24
@lru_cache(maxsize=8)
def _gauss_kernels(sigma: float, truncate: float = 8.0):
    """与 scipy.ndimage.gaussian_filter 相同的 0 阶 / 1 阶一维核（卷积方向，已翻转为 OpenCV 相关运算用）。"""
    r = int(truncate * sigma + 0.5)
    x = np.arange(-r, r + 1, dtype=np.float64)
    phi = np.exp(-0.5 / (sigma * sigma) * x * x)
    phi /= phi.sum()
    d1 = -x / (sigma * sigma) * phi
    # scipy 做的是卷积；cv2.sepFilter2D 做相关 → 翻转核
    return phi[::-1].copy(), d1[::-1].copy()

def _sep(img, kx, ky):
    return cv2.sepFilter2D(img, cv2.CV_64F, kx, ky, borderType=cv2.BORDER_CONSTANT)

def bright_ridge(img: np.ndarray, sigma: float = SIGMA) -> np.ndarray:
    """亮脊响应 max(-λ_min, 0)·σ²（skimage hessian_matrix 的 gaussian-derivative 实现，mode='constant'）。"""
    s = sigma / math.sqrt(2.0)
    if sigma <= 1:
        raise ValueError("sigma must be > 1 (truncate=8 branch)")
    g0, g1 = _gauss_kernels(round(s, 12))
    img = img.astype(np.float64)
    gr = _sep(img, g0, g1)            # d/dr（行方向=ky）
    gc = _sep(img, g1, g0)            # d/dc
    hrr = _sep(gr, g0, g1)
    hrc = _sep(gr, g1, g0)
    hcc = _sep(gc, g1, g0)
    tmp = np.sqrt(((hrr - hcc) / 2.0) ** 2 + hrc ** 2)
    l2 = (hrr + hcc) / 2.0 - tmp
    return np.maximum(-l2, 0.0) * sigma * sigma

def ridge_score(gray: np.ndarray, xyxy: Sequence[float], sigma: float = SIGMA, pad: int = PAD) -> float:
    """单个框的 ridge_score。gray: 原始灰度图（H×W）。"""
    H, W = gray.shape[:2]
    x1, y1 = int(xyxy[0]), int(xyxy[1])
    x2, y2 = int(np.ceil(xyxy[2])), int(np.ceil(xyxy[3]))
    X1, Y1, X2, Y2 = max(x1 - pad, 0), max(y1 - pad, 0), min(x2 + pad, W), min(y2 + pad, H)
    c = gray[Y1:Y2, X1:X2].astype(np.float32)
    if c.size == 0:
        return float("inf")       # 无法判断 → 不丢
    inb = np.zeros(c.shape, bool)
    inb[y1 - Y1:y2 - Y1 + 1, x1 - X1:x2 - X1 + 1] = True
    ring = ~inb
    R = bright_ridge(c, sigma)
    rr = R[ring] if ring.any() else R.ravel()
    med = np.median(rr)
    mad = 1.4826 * np.median(np.abs(rr - med)) + 1e-3
    return float((R[inb].max() - med) / mad)


# ---------------------------------------------------------------- edge_geometry.py
PX_UM = 1.375
@dataclass
class EdgeResult:
    theta: np.ndarray          # (N,) 弧度
    r: np.ndarray              # 边缘亚像素半径 (px)
    r0: np.ndarray             # 整体形状
    deficit: np.ndarray        # δ = r0 - r (px)，>0 表示材料亏损
    strength: np.ndarray       # 亮脊强度（相对中位数）
    turning: float             # ∮κ ds / 2π，正常应≈1
    coverage: float = 1.0      # 边缘可测的弧长比例
    flat: dict | None = None   # 平边：方位、离圆心距离、长度、高度（µm）
    chips: list = field(default_factory=list)
    glares: list = field(default_factory=list)

def polar_unwrap(img: np.ndarray, center, R: float, r_in=0.80, r_out=1.06, n_theta=None):
    """以 (cx,cy) 为圆心，把半径 [r_in·R, r_out·R] 的环带展开成 (n_r, n_theta)，约 1 px/样点。"""
    cx, cy = center
    n_theta = n_theta or int(round(2 * np.pi * R))
    rs = np.arange(r_in * R, r_out * R, 1.0)
    th = np.linspace(-np.pi, np.pi, n_theta, endpoint=False)
    mx = (cx + rs[:, None] * np.cos(th)[None]).astype(np.float32)
    my = (cy + rs[:, None] * np.sin(th)[None]).astype(np.float32)
    P = cv2.remap(img.astype(np.float32), mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    return P, rs, th

def _robust_fourier(th, r, w, M=4, iters=6, k_in=2.5):
    """r ≈ a0 + Σ(am cos mθ + bm sin mθ)。只剔除向内（r 偏小）的离群点和弱亮脊点。"""
    cols = [np.ones_like(th)] + [f(m * th) for m in range(1, M + 1) for f in (np.cos, np.sin)]
    A = np.stack(cols, 1)
    keep = w > 0
    for _ in range(iters):
        c, *_ = np.linalg.lstsq(A[keep], r[keep], rcond=None)
        res = r - A @ c
        mad = 1.4826 * np.median(np.abs(res[keep] - np.median(res[keep]))) + 1e-6
        keep = (w > 0) & (res > -k_in * mad) & (res < 4 * mad)
    return A @ c

def _dcut_model(th, r, w, center, R, flat_ratio, M=3, k_in=2.5):
    """D 形外形：圆弧（稳健傅里叶，避开平边）∧ 平边（稳健直线）。返回 r0(θ) 与平边参数。"""
    n = len(th)
    alpha = np.arccos(flat_ratio)                                     # 平边半张角
    rs_ = ndi.median_filter(np.where(w > 0, r, np.nan_to_num(np.median(r[w > 0]))), size=101, mode='wrap')
    # 先用 1 阶傅里叶去掉圆心偏差，再找最低处 → 平边方位
    A1 = np.stack([np.ones(n), np.cos(th), np.sin(th)], 1)
    c1, *_ = np.linalg.lstsq(A1[w > 0], r[w > 0], rcond=None)
    thf = th[np.argmin(rs_ - A1 @ c1)]
    dth = np.angle(np.exp(1j * (th - thf)))
    # 圆弧：避开平边 ±1.3α
    warc = w * (np.abs(dth) > 1.3 * alpha)
    rc = _robust_fourier(th, r, warc, M=M)
    # 平边：按图纸平边垂直于过圆心的半径，只有方位 θ_f 和距离 d 两个参数。
    # 崩边只会让边缘向内退，所以用 τ = 0.85 的分位数损失（pinball）联合搜索 (θ_f, d)：
    # 模型贴住边缘点的外包络，向内的崩边点只是少数离群点，不会把直线拉歪。
    sel = (np.abs(dth) < 1.25 * alpha) & (w > 0)
    ti, ri, rci = th[sel], r[sel], rc[sel]
    d_nom = flat_ratio * R
    dgrid = d_nom + np.arange(-30, 30.01, 0.5)
    tau = 0.85
    best = None
    for t in thf + np.radians(np.arange(-8, 8.001, 0.1)):
        ci = np.cos(ti - t)
        rl_ = np.where(ci[None] > 0.2, dgrid[:, None] / np.maximum(ci[None], 1e-6), np.inf)
        e = ri[None] - np.minimum(rci[None], rl_)
        loss = np.maximum(tau * e, (tau - 1) * e).sum(1)
        j = int(np.argmin(loss))
        if best is None or loss[j] < best[0]:
            best = (loss[j], t, dgrid[j])
    _, tf, d = best
    nvec = np.array([np.cos(tf), np.sin(tf)])
    cosang = np.cos(th) * nvec[0] + np.sin(th) * nvec[1]
    rl = np.where(cosang > 0.2, d / np.maximum(cosang, 1e-6), np.inf)
    r0 = np.minimum(rc, rl)
    on_flat = rl < rc
    # 平边参数（µm）
    idx = np.where(on_flat)[0]
    if len(idx):
        p1 = rl[idx[0]] * np.array([np.cos(th[idx[0]]), np.sin(th[idx[0]])])
        p2 = rl[idx[-1]] * np.array([np.cos(th[idx[-1]]), np.sin(th[idx[-1]])])
        far = -np.min(rc * cosang)                                     # 对面圆顶到圆心沿法向的距离
        flat = dict(theta_deg=float(np.degrees(np.arctan2(nvec[1], nvec[0]))), dist_um=d * PX_UM,
                    length_um=float(np.linalg.norm(p1 - p2) * PX_UM), height_um=float((d + far) * PX_UM),
                    span_deg=float(len(idx) * 360 / n))
    else:
        flat = None
    return r0, flat

def _segments(mask, min_len):
    """环形布尔序列上的连续段（首尾相接）。"""
    n = len(mask)
    if mask.all():
        return [(0, n)]
    shift = int(np.argmin(mask))           # 从一个 False 处断开
    m = np.roll(mask, -shift)
    lab, k = ndi.label(m)
    out = []
    for i in range(1, k + 1):
        idx = np.where(lab == i)[0]
        if len(idx) >= min_len:
            out.append(((idx[0] + shift) % n, len(idx)))
    return out

def analyze_edge(img, center, R, depth_um=4.0, min_arc_um=8.0, glare_z=4.0, M=4,
                 dcut: bool = True, flat_ratio: float = 1250 / 1350) -> EdgeResult:
    P, rs, th = polar_unwrap(img, center, R)
    V, _, _ = polar_unwrap(np.ones_like(img, dtype=np.float32), center, R)   # 图像覆盖范围
    Ps = ndi.gaussian_filter(P, (1.2, 2.0))
    # 只在名义边缘附近找亮脊，避免被内部缺陷或圆外托盘带偏
    lo_r = (flat_ratio - 0.04) * R if dcut else 0.93 * R     # 平边中点在 0.926R，窗口要包住它
    win = (rs > lo_r) & (rs < R + 12)                     # 崩边只会向内退；外侧留 12 px 容纳拟圆误差
    sub = np.where(V[win] > 0.99, Ps[win], -np.inf); rw = rs[win]
    # 搜索窗口不完整落在图像内的列：边缘可能就在图像外，标为不可测，而不是“亮脊断开”
    covered = (V[win] > 0.99).all(0)
    sub = np.where(np.isfinite(sub), sub, np.nanmin(np.where(np.isfinite(sub), sub, np.nan)))
    k = np.argmax(sub, 0)
    kc = np.clip(k, 1, len(rw) - 2)
    y0, y1, y2 = (sub[kc - 1, np.arange(len(th))], sub[kc, np.arange(len(th))], sub[kc + 1, np.arange(len(th))])
    den = y0 - 2 * y1 + y2
    d = np.clip(np.where(np.abs(den) > 1e-9, 0.5 * (y0 - y2) / np.where(den == 0, 1, den), 0), -1, 1)
    r = rw[kc] + d
    peak = y1
    base = np.median(Ps[win], 0)
    strength = (peak - base) / (np.median(peak - base) + 1e-6)
    w = ((strength > 0.3) & covered).astype(float)        # 亮脊太弱或不可测的列不参与整体拟合
    flat = None
    if dcut:
        r0, flat = _dcut_model(th, r, w, center, R, flat_ratio, M=min(M, 3))
    else:
        r0 = _robust_fourier(th, r, w, M=M)
    deficit = r0 - r
    # 亮脊断开（强度很低）也计入亏损：崩边常让边缘散射中断
    deficit = np.where((strength < 0.3) & covered, np.maximum(deficit, depth_um / PX_UM + 1), deficit)
    deficit = np.where(covered, deficit, 0.0)

    # 整体约束：由 r(θ) 计算闭合曲线的总转角 / 2π
    rr = ndi.gaussian_filter1d(np.where(w > 0, r, r0), 3, mode='wrap')
    x, y = rr * np.cos(th), rr * np.sin(th)
    dx, dy = np.gradient(x), np.gradient(y)
    ang = np.unwrap(np.arctan2(dy, dx))
    turning = float((ang[-1] - ang[0] + (ang[1] - ang[0])) / (2 * np.pi))

    res = EdgeResult(th, r, r0, deficit, strength, turning, coverage=float(covered.mean()), flat=flat)
    thr = depth_um / PX_UM
    dpx = 2 * np.pi / len(th)
    for s, L in _segments(ndi.binary_closing(deficit > thr, np.ones(5), border_value=0) & (deficit > 0.5 * thr) | (deficit > thr),
                          max(2, int(min_arc_um / PX_UM))):
        # 双阈值：高阈值检出，再沿弧向两端延伸到低阈值，量出完整外接框
        n = len(th); dsm = ndi.gaussian_filter1d(deficit, 2, mode='wrap'); lo = 0.3 * thr
        a, b = s, s + L - 1
        for _ in range(600):
            if dsm[(a - 1) % n] > lo: a -= 1
            else: break
        for _ in range(600):
            if dsm[(b + 1) % n] > lo: b += 1
            else: break
        L = b - a + 1; s = a % n
        idx = (s + np.arange(L)) % n
        dep = deficit[idx]
        # 图像外接框：在 θ 段内，从 r0 到 r 的所有点
        pts_t = np.repeat(th[idx], 2)
        pts_r = np.concatenate([r0[idx], r[idx]])
        X = center[0] + pts_r * np.cos(np.concatenate([th[idx], th[idx]]))
        Y = center[1] + pts_r * np.sin(np.concatenate([th[idx], th[idx]]))
        bw, bh = (X.max() - X.min()) * PX_UM, (Y.max() - Y.min()) * PX_UM
        if any(abs(((np.degrees(th[idx[L // 2]]) - c['theta_deg']) + 180) % 360 - 180) < 1e-6 for c in res.chips):
            continue
        res.chips.append(dict(theta_deg=float(np.degrees(th[idx[L // 2]])), arc_um=float(L * dpx * R * PX_UM),
                              depth_um=float(dep.max() * PX_UM), box_w_um=float(bw), box_h_um=float(bh),
                              bbox=(float(X.min()), float(Y.min()), float(X.max()), float(Y.max())),
                              spec_ng=bool(bw >= 100 or bh >= 100)))
    # 亮度异常但几何不亏损 → 亮环/反光
    z = (strength - np.median(strength)) / (1.4826 * np.median(np.abs(strength - np.median(strength))) + 1e-6)
    for s, L in _segments((z > glare_z) & (np.abs(deficit) < 0.5 * thr), max(3, int(min_arc_um / PX_UM))):
        idx = (s + np.arange(L)) % len(th)
        res.glares.append(dict(theta_deg=float(np.degrees(th[idx[L // 2]])), arc_um=float(L * dpx * R * PX_UM)))
    return res

