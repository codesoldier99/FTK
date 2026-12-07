@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title FOCtek 工厂孪生 SIL
set "PY=%~dp0.venv_twin\Scripts\python.exe"
if not exist "%PY%" (
  echo [ERR] 没有找到 .venv_twin（Python 3.12）。见 docs\工厂孪生SIL说明_20261207.md 的“安装”一节。
  pause
  exit /b 1
)
set PYTHONIOENCODING=utf-8
set "PYTHONPYCACHEPREFIX=%~dp0sil_data\twin\pycache"
set KMP_DUPLICATE_LIB_OK=TRUE
rem 物理时长倍率：1 = 真实时间（和工厂一样慢），0.2 = 运动/曝光快 5 倍
if "%XXP_TWIN_TIME_SCALE%"=="" set XXP_TWIN_TIME_SCALE=1.0
echo ============================================================
echo  工厂孪生 SIL：工厂界面 + 工厂运动控制/扫描 + 工厂检测进程
echo  硬件（载物台 XY、Z 轴、三相机、光源）为仿真；数据库为本机 MySQL 3306
echo  登录：操作员直接进入，管理员 admin / 123456
echo  点“开始检测”扫一整盘；“设备仿真监视”窗口看 XYZ / 曝光 / 触发，可注入故障
echo ============================================================
"%PY%" -u main_twin.py %*
set EC=%ERRORLEVEL%
if not "%EC%"=="0" pause
exit /b %EC%
