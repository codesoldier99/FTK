@echo off
chcp 65001 >nul
cd /d "%~dp0"
title FOCtek SIL

set AOI_PY=d:\福特科结题\AOI\.venv\Scripts\python.exe
if not exist "%AOI_PY%" (
  echo [错误] 找不到 AOI 虚拟环境: %AOI_PY%
  pause
  exit /b 1
)

REM 清除可能乱码/指向错误 venv 的旧 Qt 插件路径，由 launch_sil 按当前解释器重设
set QT_QPA_PLATFORM_PLUGIN_PATH=
set QT_PLUGIN_PATH=

echo 正在启动 SIL（自适应分辨率 / 参数配置页 / 日志）...
"%AOI_PY%" -u d:\foctek_aoi_work\launch_sil.py
set ERR=%ERRORLEVEL%
if not "%ERR%"=="0" (
  echo.
  echo [失败] 退出码 %ERR%
  echo 请查看:
  echo   d:\foctek_aoi_work\sil_launch.log
  echo   %~dp0sil_data\logs\sil_runtime.log
  pause
)
exit /b %ERR%
