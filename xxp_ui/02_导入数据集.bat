@echo off
chcp 65001 >nul
cd /d "%~dp0"
title FOCtek SIL - 导入数据集

if not exist ".venv_sil\Scripts\python.exe" (
  echo 请先双击 00_一键安装环境.bat
  pause
  exit /b 1
)
call .venv_sil\Scripts\activate.bat

echo ============================================================
echo  导入离线数据集到 sil_data\fixtures
echo  支持:
echo    1) 平铺命名: pos1_surface1_焦面.bmp / 焦前 / 焦后
echo    2) 分目录: 焦后\ 焦前\ 焦面\
echo ============================================================
echo.
set /p SRC=请输入源文件夹完整路径（直接回车=仅生成演示数据）: 

if "%SRC%"=="" (
  python tools\import_dataset.py --demo --clear
) else (
  python tools\import_dataset.py --clear "%SRC%"
)

echo.
echo 导入完成。可双击 01_启动SIL.bat 开始测试。
pause
