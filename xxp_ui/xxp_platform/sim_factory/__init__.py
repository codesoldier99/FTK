# -*- coding: utf-8 -*-
"""工厂孪生 SIL：在驱动层模拟工厂硬件，上层跑工厂原版代码。

工厂原版（不改逻辑）：
    main.py 三进程架构 / window.ui.MyWindow / window.debug_liubo_all.Debug_UI / image_processor_updown.ImageProcessor
    datebase.DB.DBController → 真实 MySQL 8.0（端口、账号、库名与工厂默认一致）

在本包里模拟（替换驱动模块）：
    gclib                       Galil 载物台 XY（GCommand：pPOSX= / XQ #MOVEX,1 / TPA / pMOVEX= …）
    zmcdll.zauxdllPython        正运动 ZMC 控制卡：Z 轴（MoveAbs / GetMpos / GetIfIdle …）+ 输出口 OP0 硬触发
    window.control.camera       海康 MVS 三相机（硬触发、曝光、取流线程、image_signal）
    window.control.light        串口光源控制器

物理模型见 world.py：梯形速度曲线、Z 缓冲运动、托盘孔位、焦面表、离焦模糊、运动模糊、曝光增益、光源、故障注入。
"""
