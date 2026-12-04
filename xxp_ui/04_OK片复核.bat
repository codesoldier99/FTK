@echo off
setlocal EnableExtensions
chcp 65001 >nul
rem OK 片复核（单独启动，不需要登录 SIL）。路径全部相对本文件，D 盘 / E 盘 / 学生电脑都可用。
cd /d "%~dp0" || (echo [ERR] cannot cd & pause & exit /b 1)
title FOCtek AOI - OK片复核

set "PY="
if exist "%~dp0..\..\AOI\.venv\Scripts\python.exe" set "PY=%~dp0..\..\AOI\.venv\Scripts\python.exe"
if not defined PY if exist "%~dp0.venv_sil\Scripts\python.exe" set "PY=%~dp0.venv_sil\Scripts\python.exe"
if not defined PY set "PY=python"
echo PY=%PY%

set KMP_DUPLICATE_LIB_OK=TRUE
set QT_QPA_PLATFORM_PLUGIN_PATH=
set QT_PLUGIN_PATH=
"%PY%" -m window.ok_review_page
if errorlevel 1 (
  echo.
  echo [ERR] 启动失败。看图标注只需要 PyQt5 opencv-python numpy；运行预筛还需要 torch ultralytics。
  pause
)
endlocal
