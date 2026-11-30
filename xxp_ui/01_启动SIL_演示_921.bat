@echo off
setlocal EnableExtensions
chcp 65001 >nul
set "ROOT=D:\福特科结题\ZDevelop_Confocal\xxp_ui"
cd /d "%ROOT%" || (echo [ERR] cannot cd & pause & exit /b 1)
title FOCtek SIL DEMO - 01_启动SIL_演示_921.bat
if not exist "%ROOT%\sil_data\logs" mkdir "%ROOT%\sil_data\logs"
set "LOG=%ROOT%\sil_data\logs\launch_921.log"
echo ==== FOCtek SIL launch 921 ==== > "%LOG%"
echo TIME=%DATE% %TIME%>> "%LOG%"

echo [INFO] stopping previous SIL if any...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process -Filter \"name='python.exe'\" | Where-Object { $_.CommandLine -match 'main_sil\\.py' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >> "%LOG%" 2>&1
timeout /t 2 /nobreak >nul

set "PY="
if exist "D:\福特科结题\AOI\.venv\Scripts\python.exe" set "PY=D:\福特科结题\AOI\.venv\Scripts\python.exe"
if not defined PY if exist "%ROOT%\.venv_sil\Scripts\python.exe" set "PY=%ROOT%\.venv_sil\Scripts\python.exe"
if not defined PY (echo [ERR] no venv>> "%LOG%" & echo [ERR] no venv & pause & exit /b 1)
echo PY=%PY%>> "%LOG%"

set XXP_MODE=sil
set XXP_ALGO=aoi_v31
set XXP_STAGE2=1
set XXP_SIL_INLINE=1
set XXP_FAIL_CLOSED=1
set XXP_DRAW_FILTERED=1
set XXP_UI_MAXIMIZE=1
set XXP_DEMO_BATCH=9.21
set XXP_SIL_BATCH=9.21
set KMP_DUPLICATE_LIB_OK=TRUE
set "PATH=D:\福特科结题\AOI\.venv\Scripts;%PATH%"
set AOI_DET_WEIGHTS=D:\光学表面瑕疵检测_runs\yolo11m_defect_v31_tile\weights\best.pt
set AOI_S2_WEIGHTS=D:\foctek_aoi_work\stage2_review_20261103\weights\best.pt
set AOI_DET_CONF=0.25
set AOI_S2_THR=0.8
set AOI_S2_AUTO_NG=0.95
set AOI_S2_REVIEW_LO=0.7
set XXP_MODEL_PATH=%AOI_DET_WEIGHTS%
set XXP_MODEL_CONF=0.25
set "XXP_OFFLINE_IMAGE_ROOT=%ROOT%\sil_data\demo_batches\batch_921_20260921"
set QT_QPA_PLATFORM_PLUGIN_PATH=
set QT_PLUGIN_PATH=

if not exist "%XXP_OFFLINE_IMAGE_ROOT%" (echo [ERR] batch missing %XXP_OFFLINE_IMAGE_ROOT% & pause & exit /b 1)

echo ============================================================
echo  FOCtek SIL 演示 — 备选批次 9.21（今晚主演示请用 929）
echo  登录: admin / 123456
echo  数据: %XXP_OFFLINE_IMAGE_ROOT%
echo  日志: %LOG%
echo  点「开始检测」；点绿/红孔在主界面看图；「返回盘面」或 Esc
echo ============================================================
echo launching...>> "%LOG%"
"%PY%" -u "%ROOT%\main_sil.py" >> "%LOG%" 2>&1
set "EC=%ERRORLEVEL%"
echo EXIT=%EC%>> "%LOG%"
if not "%EC%"=="0" (
  echo [ERR] exit %EC%
  powershell -NoProfile -Command "Get-Content -LiteralPath '%LOG%' -Tail 50"
  pause
  exit /b %EC%
)
endlocal

