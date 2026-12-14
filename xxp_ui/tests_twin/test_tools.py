# -*- coding: utf-8 -*-
"""工具箱新工具（2026-12-10）的算法部分：不开窗口，只测计算。"""
from __future__ import annotations

import os

import json
import random
import zipfile

import cv2
import numpy as np
import pytest


# ---------------------------------------------------------------- 判定规则
def test_rules_default_and_override():
    IPU = pytest.importorskip("image_processor_updown")
    chk = IPU.check_defect_in_region
    R = IPU.DEFAULT_RULES
    info = {"type": "splash", "size": (10, 10), "region_ratio": 0.2}     # A 区 13.75 µm 点子 > 10 µm
    ok, _ = chk("splash", (10, 10), info, [info], 0.2, 1000)
    assert not ok
    loose = json.loads(json.dumps(R))
    loose["A"]["splash_um"] = 20.0
    ok2, _ = chk("splash", (10, 10), info, [info], 0.2, 1000, rules=loose)
    assert ok2
    assert R["A"]["splash_um"] == 10.0          # 不能被调用方改坏


def test_rules_match_vendor_copy():
    """重构后的判定与 OK 复核工具里保留的原版逐字一致（抽样）。"""
    IPU = pytest.importorskip("image_processor_updown")
    V = pytest.importorskip("window.ok_review_vendor")
    rng = random.Random(1)
    for _ in range(3000):
        n = rng.randint(1, 6)
        alld = []
        for _ in range(n):
            t = rng.choice(["splash", "scratch", "chipping"])
            sz = (rng.uniform(1, 400), rng.uniform(1, 400))
            alld.append({"type": t, "size": sz, "region_ratio": rng.choice([-1, rng.uniform(0, 1.05)])})
        d = alld[0]
        a = IPU.check_defect_in_region(d["type"], d["size"], d, alld, d["region_ratio"], 1000)
        b = V.check_defect_in_region(d["type"], d["size"], d, alld, d["region_ratio"], 1000)
        assert a == b


def test_rule_sim_rejudge_keeps_non_box_reasons():
    from window.tool_rule_sim import rejudge_surface

    def never(*a, **k):
        return False, "box"
    rec = {"reasons": ["外圆拟合失败"], "circle": None, "defects": [{"category": "splash", "confidence": 0.9,
                                                                       "bbox": {"width": 5, "height": 5}}]}
    v, why = rejudge_surface(rec, {}, 0.25, never)
    assert v == 0 and why == ["外圆拟合失败"]
    rec = {"reasons": [], "circle": {"radius": 980}, "defects": [{"category": "splash", "confidence": 0.2,
                                                                     "bbox": {"width": 5, "height": 5}}]}
    assert rejudge_surface(rec, {}, 0.25, never)[0] == 1        # 低于最低置信度的框不参与
    assert rejudge_surface(rec, {}, 0.1, never)[0] == 0


# ---------------------------------------------------------------- 统计
def test_report_pareto_and_holes():
    from window.report_data import Piece, hole_stats, pareto, summary
    ps = [Piece("t", 1, 0.0, 1, 1, []), Piece("t", 1, 0.0, 2, 0, [("chipping", "D"), ("chipping", "D")]),
          Piece("t", 1, 0.0, 3, 0, [("splash", "A")]), Piece("t2", 2, 0.0, 2, 0, [("chipping", "D")])]
    s = summary(ps)
    assert s["pieces"] == 4 and s["ok"] == 1 and s["trays"] == 2
    par = pareto(ps, with_zone=False)
    assert par[0][1] == 2                       # 崩边：按片计，同一片两个只算一次
    hs = hole_stats(ps)
    assert hs[2] == (2, 2)


def test_hole_grid_is_bijection():
    from window.tool_common import hole_grid
    g = hole_grid()
    assert sorted(g) == list(range(1, 145))
    assert len(set(g.values())) == 144
    assert g[1] == (0, 0) and g[12] == (11, 0) and g[13] == (11, 1) and g[73] == (0, 6)


def test_camqc_alerts():
    from window.tool_camqc_trend import alerts
    base = {"n": 144, "levels": {}, "fov": {"back": {"dx": 1, "dy": 1, "dist": 1.4, "scale": 1.0, "rot_deg": 0.0},
                                            "front": {"dx": 0, "dy": 0, "dist": 0, "scale": 1.0, "rot_deg": 0.0}}}
    rows = [json.loads(json.dumps(base)) for _ in range(5)]
    assert alerts(rows, 20) == []
    last = json.loads(json.dumps(base))
    last["fov"]["back"].update(dx=25, dy=1, dist=25)
    last["cut_focus"] = 100
    msgs = alerts(rows + [last], 20)
    assert any("超过容许" in m for m in msgs) and any("移动了" in m for m in msgs) and any("切边" in m for m in msgs)


# ---------------------------------------------------------------- LabelMe → YOLO
def _img(tmp, name, w=2048, h=2048):
    p = tmp / name
    cv2.imencode(".jpg", np.full((h, w, 3), 128, np.uint8))[1].tofile(str(p))
    return p


def test_labelme2yolo_tiles(tmp_path):
    from window.tool_labelme2yolo import convert, tiles
    src = tmp_path / "lm"; src.mkdir()
    for i in range(4):
        _img(src, f"a{i}.jpg")
        shapes = [{"label": "崩边", "points": [[100, 100], [140, 160]], "shape_type": "rectangle"},
                  {"label": "点子", "points": [[1500, 1500], [1510, 1500], [1505, 1512]], "shape_type": "polygon"},
                  {"label": "脏污", "points": [[0, 0], [5, 5]], "shape_type": "rectangle"}]
        (src / f"a{i}.json").write_text(json.dumps({"shapes": shapes, "imagePath": f"a{i}.jpg"}), encoding="utf-8")
    out = tmp_path / "y"
    rep = convert(src, out, tile=1024, val=0.25, keep_empty=0.0)
    assert rep.images == 4 and rep.boxes["chipping"] == 4 and rep.boxes["splash"] == 4
    assert rep.skipped_labels["脏污"] == 4
    assert rep.split["val"] > 0 and rep.split["train"] > 0
    assert tiles(2048, 2048, 1024, 0.2) == [(x, y) for y in (0, 819, 1024) for x in (0, 819, 1024)]
    t = (out / "labels").rglob("a0_x0_y0.txt")
    lines = next(t).read_text().split("\n")
    c, cx, cy, w, h = lines[0].split()
    assert c == "2" and abs(float(cx) * 1024 - 120) < 0.01 and abs(float(w) * 1024 - 40) < 0.01
    assert "names: [splash, scratch, chipping]" in (out / "data.yaml").read_text(encoding="utf-8")


# ---------------------------------------------------------------- 模型评估
def test_model_eval_sweep():
    from window.tool_model_eval import iou, match_counts, recommend, sweep
    assert iou((0, 0, 10, 10), (0, 0, 10, 10)) == 1.0
    gt = {"a": (None, [(0, 0, 0, 10, 10), (2, 50, 50, 70, 70)]), "b": (None, [])}
    preds = {"a": [(0, 1, 1, 10, 10, 0.9), (2, 50, 50, 70, 70, 0.3), (1, 200, 200, 210, 210, 0.2)],
             "b": [(0, 5, 5, 9, 9, 0.15)]}
    m = match_counts(gt["a"][1], preds["a"], 0.25, 0.5, 3)
    assert m[0].tolist() == [1, 0, 0] and m[2].tolist() == [1, 0, 0] and m[1].tolist() == [0, 0, 0]
    r = sweep(gt, preds, 0.5)
    i = r["thr"].index(0.25)
    assert r["cls"][3]["P"][i] == 1.0 and r["cls"][3]["R"][i] == 1.0
    assert r["img"]["false"][r["thr"].index(0.1)] == 1 and r["img"]["false"][i] == 0
    t, _ = recommend(r)
    assert 0.2 <= t <= 0.3
    t2, _ = recommend(r, max_miss_rate=0.0)
    assert t2 == 0.9                        # 图 a 的 0.9 框在阈值 0.9 时仍检出（≥）


# ---------------------------------------------------------------- 对焦 / 曝光
def test_focus_peak_and_sharpness():
    from window.tool_focus import blur_sim, fit_peak, sharpness, z_of
    z = [x / 10 for x in range(-8, 9)]
    s = [100 - 50 * (v - 0.23) ** 2 for v in z]
    zp, _ = fit_peak(z, s)
    assert abs(zp - 0.23) < 1e-6
    assert fit_peak(z[:5], s[:5])[0] == z[4]           # 峰在边上
    assert z_of("z_-0.125.bmp") == -0.125 and z_of("z_+0.10.jpg") == 0.1 and z_of("pos66_z1.5.jpg") == 1.5 and z_of("pos66.jpg") is None
    rng = np.random.default_rng(0)
    g = (rng.random((300, 300)) * 255).astype(np.uint8)
    a, b, c = sharpness(g), sharpness(blur_sim(g, 0.3)), sharpness(blur_sim(g, 1.0))
    assert a > b > c


def test_exposure_verdict():
    from window.tool_exposure import metrics, verdict
    g = np.full((100, 100), 120, np.uint8)
    assert verdict(metrics(g))[0] == "ok"
    g2 = g.copy(); g2[:5] = 255
    assert verdict(metrics(g2))[0] == "err"
    assert verdict(metrics(np.full((100, 100), 30, np.uint8)))[0] == "warn"


# ---------------------------------------------------------------- 配准标定
def test_calib_judge_rules():
    from window.tool_calib_wizard import judge_camera
    rows = [{"H1_old": 30.0, "H1_new": 10.0} for _ in range(6)]
    assert judge_camera(rows, "H1")[0] == "good"
    rows[0]["H1_new"] = 200.0                     # 一个孔变差（平边检测偶尔跳）：仍可采用
    assert judge_camera(rows, "H1")[0] == "good"
    rows[1]["H1_new"] = 200.0                     # 两个孔变差（6 个里 33%）：不稳定
    assert judge_camera(rows, "H1")[0] == "unstable"
    rows = [{"H1_old": 10.0, "H1_new": 11.0} for _ in range(6)]
    assert judge_camera(rows, "H1")[0] == "same"
    rows = [{"H1_old": 10.0, "H1_new": float("nan")} for _ in range(6)]
    assert judge_camera(rows, "H1")[0] == "bad"


def test_calib_ecc_refines_shift():
    from window.tool_calib_wizard import corner_shift, refine_ecc
    yy, xx = np.mgrid[0:1024, 0:1024]
    ref = np.zeros((1024, 1024), np.uint8)
    ref[(xx - 520) ** 2 + (yy - 500) ** 2 < 400 ** 2] = 200
    ref[(xx - 520) ** 2 + (yy - 500) ** 2 < 360 ** 2] = 40
    ref[(abs(yy - 500) < 5) & (abs(xx - 520) < 200)] = 255
    Ht = np.array([[1, 0, 15.0], [0, 1, -9.0], [0, 0, 1]])
    src = cv2.warpPerspective(ref, np.linalg.inv(Ht), (1024, 1024))
    e = refine_ecc(src, ref, np.eye(3), k=0.5)
    assert corner_shift(e["H"], Ht, ref.shape) < 3.0


def test_calib_estimate_recovers_homography():
    from window.tool_calib_wizard import align_score, corner_shift, decompose, estimate
    rng = np.random.default_rng(3)
    ref = cv2.GaussianBlur((rng.random((900, 900)) * 255).astype(np.uint8), (0, 0), 2)
    ref = cv2.normalize(ref, None, 0, 255, cv2.NORM_MINMAX)
    th = np.radians(3.0)
    Ht = np.array([[np.cos(th), -np.sin(th), 12], [np.sin(th), np.cos(th), -7], [0, 0, 1]])   # src→ref
    src = cv2.warpPerspective(ref, np.linalg.inv(Ht), (900, 900))
    e = estimate(src, ref)
    assert e["inliers"] >= 40
    assert corner_shift(e["H"], Ht, ref.shape) < 2.0
    assert abs(decompose(e["H"])["rot"] - 3.0) < 0.2
    assert align_score(src, ref, e["H"]) > align_score(src, ref, np.eye(3))


# ---------------------------------------------------------------- 维护
def test_db_backup_sql_literals_roundtrip():
    from window.tool_db_backup import _lit, split_sql
    vals = ["a'b", "c;\nd", "e\\f", None, 3, 2.5, "中文；分号"]
    sql = "INSERT INTO `t` VALUES\n(" + ",".join(_lit(v) for v in vals) + ");\nSELECT 1;\n"
    st = split_sql("-- head\n" + sql)
    assert len(st) == 2 and st[0].startswith("INSERT") and "\\'" in st[0] and "\\n" in st[0]


def test_db_backup_prune(tmp_path):
    import os
    import time
    from window.tool_db_backup import list_backups, prune
    for i in range(5):
        p = tmp_path / f"xxp_db_2026010{i}_000000.zip"
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("x.sql", "")
        os.utime(p, (time.time() + i, time.time() + i))
    (tmp_path / "手动备份.zip").write_text("x")
    gone = prune(tmp_path, 2)
    assert len(gone) == 3 and len(list_backups(tmp_path)) == 2 and (tmp_path / "手动备份.zip").exists()


def test_health_runs_without_raising():
    from window.tool_health import ERR, INFO, OK, WARN, run_all, text_report
    items = run_all()
    assert items and all(i.level in (OK, WARN, ERR, INFO) for i in items)
    assert "问题" in text_report(items)


def test_log_pack_excludes_passwords(tmp_path, monkeypatch):
    monkeypatch.setenv("XXP_DB_PASSWORD", "secret123")
    from window.tool_log_pack import env_report
    assert "secret123" not in env_report()


def test_health_model_home_edition_falls_back_to_pt():
    """学习版没有 TensorRT：健康检查要和 main_twin 一样认 best.pt，不能误报“模型不存在”。"""
    import importlib.util
    from window import tool_health as TH
    if importlib.util.find_spec("tensorrt") is not None or not (TH.ROOT / "deploy/weights/best.pt").exists():
        import pytest; pytest.skip("本机有 TensorRT 或没有 best.pt")
    env = {k: v for k, v in os.environ.items() if not k.startswith("XXP_MODEL")}
    env["XXP_EDITION"] = "home"
    it = TH.check_model(env)[0]
    assert it.level == TH.OK and "best.pt" in it.detail, it


def test_ok_review_home_dirs_and_seed(tmp_path, monkeypatch):
    """学习版：复核记录放用户数据目录；安装包自带的预筛结果第一次使用时拷过去（打开就有框）。"""
    from window import ok_review_page as P
    monkeypatch.setenv("XXP_EDITION", "home")
    monkeypatch.setenv("XXP_USERDATA", str(tmp_path / "ud"))
    assert P.home_userdata() == tmp_path / "ud"
    monkeypatch.setenv("XXP_EDITION", "factory")
    assert P.home_userdata() is None


def test_ok_review_weights_fallback(tmp_path, monkeypatch):
    """找不到 v31 时退回检测模型（类别顺序相同），不再“没有框”。"""
    from window import ok_review_engine as E
    monkeypatch.delenv("AOI_DET_WEIGHTS", raising=False)
    fake = tmp_path / "m.pt"; fake.write_bytes(b"x")
    monkeypatch.setenv("XXP_MODEL_PATH", str(fake))
    w = E.find_weights()
    assert w.suffix == ".pt" and w.is_file()
    assert E.find_weights(str(fake)) == fake
