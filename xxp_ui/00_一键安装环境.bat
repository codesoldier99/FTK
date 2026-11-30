@echo off
chcp 65001 >nul
cd /d "%~dp0"
title FOCtek SIL - 安装环境

echo ============================================================
echo  [步骤1] 创建隔离虚拟环境 .venv_sil（不影响你电脑其它项目）
echo ============================================================

where py >nul 2>nul
if %ERRORLEVEL%==0 (
  py -3.11 -m venv .venv_sil 2>nul
  if not exist ".venv_sil\Scripts\python.exe" py -3 -m venv .venv_sil
) else (
  python -m venv .venv_sil
)

if not exist ".venv_sil\Scripts\python.exe" (
  echo [失败] 未找到 Python。请先安装 Python 3.10/3.11，并勾选 Add to PATH。
  pause
  exit /b 1
)

call .venv_sil\Scripts\activate.bat
python -m ensurepip --upgrade >nul 2>nul
python -m pip install -U pip
python -m pip install -r requirements-sil.txt
if errorlevel 1 (
  echo [失败] 依赖安装出错，请把本窗口截图发给导师。
  pause
  exit /b 1
)

echo.
echo ============================================================
echo  [步骤2] 数据库：有 Docker 则启动 MySQL:3307；否则自动用 SQLite
echo ============================================================
where docker >nul 2>nul
if %ERRORLEVEL%==0 (
  docker compose -f docker-compose.sil.yml up -d
  echo [OK] Docker MySQL 已请求启动（端口 3307）
) else (
  echo [提示] 未安装 Docker，将使用 SQLite（无需任何配置，可直接做算法实验）
)

echo.
echo ============================================================
echo  [步骤3] 准备演示数据集
echo ============================================================
python tools\import_dataset.py --demo

echo.
echo ============================================================
echo  [完成] 环境已就绪。下一步双击：  01_启动SIL.bat
echo ============================================================
pause
