"""成像模型：名义位姿下逐像素等于录制图；偏移 / 离焦 / 曝光 / 光源 / 运动模糊 / 相机忙 的物理效果。"""
import time

import cv2
import numpy as np
import pytest

from conftest import SCENE
from xxp_platform.sim_factory.world import CAM_BACK, CAM_FOCU, CAM_FRONT

pytestmark = pytest.mark.scene


def _scene(pos, surf, kind):
    return cv2.imdecode(np.fromfile(str(SCENE / f"pos{pos}_surface{surf}_{kind}.jpg"), np.uint8), cv2.IMREAD_GRAYSCALE)


def _goto(w, hole, surf, dx=0.0, dy=0.0, dz=0.0):
    hx, hy = w.hole_centers()[hole - 1]
    w.x.set_position(hx + dx)
    w.y.set_position(hy + dy)
    up, lo = w.focus_heights()[hole - 1]
    w.z.set_position(((up if surf == 1 else lo) + dz) * 1000)


def _grab_all(w):
    for c in w.cameras.values():
        c.opened = c.grabbing = True
        c.busy_until = 0.0
        while not c.jobs.empty():
            c.jobs.get()
    ev = w.trigger()
    return {sn: w.render(sn, ev) for sn in ev.window}


def _sharp(img):
    return float(cv2.Laplacian(img, cv2.CV_64F).var())


def test_nominal_pose_reproduces_recorded_frames_exactly(make_world):
    w = make_world()
    for hole, surf in ((1, 1), (1, 2), (77, 1), (144, 2)):
        _goto(w, hole, surf)
        fr = _grab_all(w)
        assert np.array_equal(fr[CAM_BACK], _scene(hole, surf, "焦后"))
        assert np.array_equal(fr[CAM_FOCU], _scene(hole, surf, "焦面"))
        # 焦前：文件里是翻转后的图，相机原始帧是未翻转的（工厂检测流程会再翻一次）
        assert np.array_equal(cv2.flip(fr[CAM_FRONT], 1), _scene(hole, surf, "焦前"))


def test_xy_offset_shifts_image_and_off_tray_is_dark(make_world):
    w = make_world()
    px = w.cfg["optics"]["px_per_mm"]
    _goto(w, 10, 1, dx=0.1)                                      # 0.1 mm → 50 px
    f = _grab_all(w)[CAM_FOCU]
    ref = _scene(10, 1, "焦面")
    shift = int(round(0.1 * px)) * int(w.cfg["optics"]["image_sign"][0])
    assert np.abs(f[:, 100:-100].astype(int) - np.roll(ref, shift, axis=1)[:, 100:-100].astype(int)).mean() < 2.0
    _goto(w, 10, 1, dy=-3.0)                                     # 第 1 排往托盘外走 3 mm：视野里没有元件
    f = _grab_all(w)[CAM_FOCU]
    assert f.max() <= w.cfg["optics"]["background_level"] and w.last_trigger["hole"] is None
    _goto(w, 10, 1, dx=3.0)                                      # 往右 3 mm：离第 11 孔只有 1.5 mm，看到的是邻孔元件
    _grab_all(w)
    assert w.last_trigger["hole"] == 11


def test_tray_offset_fault_moves_parts(make_world):
    w = make_world()
    hx, hy = w.hole_centers()[4]
    w.cfg["tray"]["offset_mm"] = [0.11, 0.0]                     # 实测整盘偏移量级（≈55 px）
    w.x.set_position(hx)
    w.y.set_position(hy)
    up, _ = w.focus_heights()[4]
    w.z.set_position(up * 1000)
    w.trigger()
    assert w.last_trigger["hole"] == 5 and w.last_trigger["dx_mm"] == pytest.approx(-0.11)


def test_defocus_blurs_and_selects_surface_by_z(make_world):
    w = make_world()
    _goto(w, 20, 1)
    s0 = _sharp(_grab_all(w)[CAM_FOCU])
    _goto(w, 20, 1, dz=0.05)
    s1 = _sharp(_grab_all(w)[CAM_FOCU])
    assert s1 < 0.5 * s0
    assert w.last_trigger["surface"] == 1 and w.last_trigger["dz_mm"] == pytest.approx(0.05)
    _goto(w, 20, 2)
    assert np.array_equal(_grab_all(w)[CAM_FOCU], _scene(20, 2, "焦面"))


def test_exposure_gain_and_lights(make_world):
    w = make_world()
    _goto(w, 30, 1)
    base = _grab_all(w)[CAM_BACK].astype(float)
    w.cameras[CAM_BACK].exposure_us = 20000                     # 参考 40000 → 一半
    half = _grab_all(w)[CAM_BACK].astype(float)
    m = base < 250
    assert half[m].mean() == pytest.approx(base[m].mean() / 2, rel=0.05)
    w.cameras[CAM_BACK].exposure_us = 40000
    w.lights = {"light15": False, "light60": False}
    dark = _grab_all(w)[CAM_BACK]
    assert dark.mean() < 0.05 * base.mean() + 1


def test_motion_during_exposure_blurs(make_world):
    w = make_world(time_scale=1.0)
    _goto(w, 40, 1)
    sharp = _sharp(_grab_all(w)[CAM_BACK])
    hx, _ = w.hole_centers()[39]
    w.x.set_position(hx - 0.2)
    w.x.move_to(hx + 0.2)                                       # 曝光 40 ms 期间载物台在动
    time.sleep(0.004)
    fr = _grab_all(w)
    assert w.last_trigger is not None
    assert _sharp(fr[CAM_BACK]) < 0.7 * sharp


def test_trigger_while_busy_is_dropped(make_world):
    w = make_world(time_scale=1.0)
    _goto(w, 50, 1)
    for c in w.cameras.values():
        c.opened = c.grabbing = True
        c.busy_until = 0.0
    w.trigger()
    ev2 = w.trigger()                                            # 焦后 40 ms 曝光还没完
    assert CAM_BACK not in ev2.window and w.cameras[CAM_BACK].overruns == 1
