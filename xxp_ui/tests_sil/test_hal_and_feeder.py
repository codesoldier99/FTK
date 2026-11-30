# -*- coding: utf-8 -*-
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from xxp_platform.hal.factory import CAM_BACK, CAM_FOCU, CAM_FRONT, create_hardware
from xxp_platform.services.sil_feeder import parse_flat_offline_images, write_synthetic_fixture


def test_sim_hardware_connect_and_grab(tmp_path):
    hw = create_hardware("sil", image_size=128)
    assert hw.connect_all()
    assert hw.motion.home()
    hw.motion.move_xy(1.0, 2.0)
    assert hw.motion.get_xy() == (1.0, 2.0)
    hw.light.set_channel(0, 200)
    pkt = hw.cameras[CAM_FOCU].grab()
    assert pkt.frame.shape[0] == 128
    assert pkt.camera_id == CAM_FOCU
    hw.disconnect_all()


def test_synthetic_fixture_parse(tmp_path):
    out = write_synthetic_fixture(tmp_path / "fix", n_samples=2, size=64)
    mapping = parse_flat_offline_images(out)
    assert 1 in mapping and 2 in mapping
    assert set(mapping[1][1].keys()) == {"焦后", "焦面", "焦前"}
    img = np.fromfile(str(mapping[1][1]["焦面"]), dtype=np.uint8)
    assert img.size > 0


def test_camera_ids_contract():
    assert CAM_BACK.startswith("DA")
    assert CAM_FRONT.startswith("DA")
    assert CAM_FOCU.startswith("DA")
