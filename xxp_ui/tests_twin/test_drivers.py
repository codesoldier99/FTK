"""仿真驱动：Galil / ZMC / 光源 的命令语义与运动学。"""
import math
import time

import pytest

from xxp_platform.sim_factory.world import Axis, _Seg


def test_trapezoid_profile_duration_and_endpoints():
    s = _Seg(0.0, 0.0, 10.0, v=20.0, a=200.0).plan()        # 加速 0.1 s / 1 mm，匀速 8 mm
    assert s.dur == pytest.approx(0.1 + 8.0 / 20.0 + 0.1)
    assert s.at(0) == 0 and s.at(s.dur) == 10
    assert s.at(0.05) == pytest.approx(0.5 * 200 * 0.05 ** 2)
    t = _Seg(0.0, 5.0, 4.9, v=20.0, a=200.0).plan()         # 短行程：三角形
    assert t.dur == pytest.approx(2 * math.sqrt(0.1 / 200))
    xs = [t.at(k * t.dur / 50) for k in range(51)]
    assert all(b <= a + 1e-12 for a, b in zip(xs, xs[1:]))   # 单调


def test_galil_commands_like_factory(make_world):
    w = make_world(time_scale=0.05)
    from xxp_platform.sim_factory import gclib_sim

    g = gclib_sim.py()
    with pytest.raises(gclib_sim.GclibError):
        g.GCommand("TPA")                                    # 未连接
    g.GOpen("10.0.0.100 --direct -s ALL")
    g.GCommand("pPOSX=10.5")
    g.GCommand("XQ  # MOVEX,1")                             # 工厂写法：两个空格 + '# '
    assert g.GCommand("pMOVEX=").strip() == "1.0000"
    t0 = time.perf_counter()
    while float(g.GCommand("pMOVEX=")):
        pass
    el = time.perf_counter() - t0
    phys = abs(10.5 - w.hole_centers()[-1][0])
    expect = (phys / 20.0 + 20.0 / 200.0) * 0.05             # 梯形：D/v + v/a，乘时间倍率
    assert el == pytest.approx(expect, rel=0.25, abs=0.01)
    res = g.GCommand("TPA")
    assert res.split(":")[-1].strip() == str(round(10.5 * 6400))   # 工厂解析方式
    assert round(float(res)) / 6400 == 10.5
    with pytest.raises(gclib_sim.GclibError):
        g.GCommand("BG Z")                                   # 未知命令 → '?'
    g.GCommand("XQ#HOMEY")
    while float(g.GCommand("pMOVEY=")):
        pass
    assert float(g.GCommand("TPB")) == 0


def test_galil_soft_limit_and_xq_latency(make_world):
    w = make_world(time_scale=0.05)
    w.cfg["stage"]["xq_latency_ms"] = 200
    from xxp_platform.sim_factory import gclib_sim

    g = gclib_sim.py()
    g.GOpen("10.0.0.100")
    g.GCommand("pPOSX=80")                                   # 超出 ±55 mm
    g.GCommand("XQ #MOVEX,1")
    assert g.GCommand("pMOVEX=").strip() == "0.0000"         # 程序还没启动：工厂 xy_status 会误判已到位
    time.sleep(0.2 * 0.05 + 0.05)
    while float(g.GCommand("pMOVEX=")):
        pass
    assert round(float(g.GCommand("TPA")) / 6400, 3) == 55.0
    assert w.x.limit_hits == 1


def test_zmc_buffered_moves_idle_and_mpos_formula(make_world):
    w = make_world(time_scale=0.05)
    from xxp_platform.sim_factory import zaux_sim

    z = zaux_sim.ZAUXDLL()
    assert z.ZAux_Direct_Single_MoveAbs(0, 1000) != 0       # 未连接
    assert z.ZAux_OpenEth("192.168.0.99") != 0
    assert z.ZAux_OpenEth("192.168.0.11") == 0
    z.ZAux_Direct_SetUnits(0, 40)
    z.ZAux_Direct_SetSpeed(0, 1000)
    z.ZAux_Direct_Single_MoveAbs(0, 6.444 * 1000)
    z.ZAux_Direct_Single_MoveAbs(0, 6.018 * 1000)           # 进缓冲，排在后面
    assert z.ZAux_Direct_GetIfIdle(0)[1].value == 0
    seen_top = 0.0
    while z.ZAux_Direct_GetIfIdle(0)[1].value == 0:
        seen_top = max(seen_top, z.ZAux_Direct_GetMpos(0)[1].value)
    ret, v = z.ZAux_Direct_GetMpos(0)
    assert ret == 0 and v.value * 40 / 40000 == pytest.approx(6.018, abs=1e-4)   # 工厂 get_z_pos 公式
    assert seen_top > 6200                                     # 先往 6.444 走过，再回到 6.018（轮询可能错过最高点）
    z.ZAux_Direct_Single_Vmove(0, 1)
    time.sleep(0.02)
    z.ZAux_Direct_Rapidstop(0)
    p = z.ZAux_Direct_GetMpos(0)[1].value
    time.sleep(0.02)
    assert z.ZAux_Direct_GetMpos(0)[1].value == pytest.approx(p) and z.ZAux_Direct_GetIfIdle(0)[1].value == -1
    assert z.ZAux_Direct_SomethingNotImplemented(1, 2) == 0   # 未实现函数返回 0 并记日志


def test_output_rising_edge_triggers_once(make_world):
    w = make_world()
    from xxp_platform.sim_factory import zaux_sim

    z = zaux_sim.ZAUXDLL()
    z.ZAux_OpenEth("192.168.0.11")
    n = w.trigger_count
    z.ZAux_Direct_SetOp(0, 1)
    z.ZAux_Direct_SetOp(0, 1)
    z.ZAux_Direct_SetOp(0, 0)
    z.ZAux_Direct_SetOp(1, 1)                                 # 别的口不触发
    assert w.trigger_count == n + 1


def test_light_protocol(make_world):
    w = make_world()
    from xxp_platform.sim_factory import light_sim

    L = light_sim.lightControllor()
    L.light15control(0)
    L.light60control(0)
    assert not w.lights_on()
    assert L.light.written[-2:] == [b"$20100027", b"$20300025"]
    L.light60control(1)
    assert w.lights["light60"] and w.lights_on()
    w.cfg["light"]["fault"] = True
    assert not w.lights_on()


def test_focus_table_csv_matches_factory_reader(make_world):
    import pandas as pd

    w = make_world()
    df = pd.read_csv(w.focus_csv, header=None)                # 工厂 xy_scan1_thread 的读法
    a, b = df.iloc[:, 1].tolist(), df.iloc[:, 2].tolist()
    assert len(a) == len(b) == 144
    assert a[0] == pytest.approx(6.018) and b[0] == pytest.approx(6.444)
