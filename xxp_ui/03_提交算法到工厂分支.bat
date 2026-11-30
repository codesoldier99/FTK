@echo off
chcp 65001 >nul
cd /d "%~dp0\.."
title FOCtek SIL - 提交到工厂仓库

echo ============================================================
echo  将实验室算法改动提交到 Gitee（请先征得导师同意）
echo  仓库: https://gitee.com/FOCtek/ZDevelop_Confocal
echo ============================================================
echo.
echo 建议流程:
echo   1. 新建个人分支 lab/你的姓名-算法简述
echo   2. 只提交算法相关文件（不要提交 .venv_sil / sil_data）
echo   3. 在 Gitee 提 Pull Request，由工厂负责人合并
echo.

git rev-parse --is-inside-work-tree >nul 2>nul
if errorlevel 1 (
  echo [失败] 当前不在 git 仓库中。请按手册从 Gitee 克隆完整仓库。
  pause
  exit /b 1
)

git status -sb
echo.
set /p BRANCH=请输入新分支名（例如 lab/zhangsan-yolo26）: 
if "%BRANCH%"=="" (
  echo 已取消
  pause
  exit /b 0
)

git checkout -b %BRANCH% 2>nul || git checkout %BRANCH%
echo.
echo 将暂存以下常见算法文件（可按需改）:
echo   xxp_ui/image_processor_updown.py
echo   xxp_ui/xxp_platform/
echo   xxp_ui/configs/
echo   xxp_ui/Algorithm/
echo.
set /p OK=确认 git add 上述路径? (Y/N): 
if /i not "%OK%"=="Y" (
  echo 已取消。你可手动 git add 后 commit。
  pause
  exit /b 0
)

git add xxp_ui/image_processor_updown.py xxp_ui/xxp_platform xxp_ui/configs xxp_ui/Algorithm xxp_ui/main_sil.py xxp_ui/docs xxp_ui/tools xxp_ui/requirements-sil.txt xxp_ui/docker-compose.sil.yml xxp_ui/*.bat xxp_ui/window/ui_lixian.py xxp_ui/window/login.py xxp_ui/datebase/DB.py 2>nul
git status
echo.
set /p MSG=请输入 commit 说明: 
if "%MSG%"=="" set MSG=lab: SIL algorithm update
git commit -m "%MSG%"
echo.
set /p PUSH=是否推送到 Gitee origin? (Y/N): 
if /i "%PUSH%"=="Y" (
  git push -u origin %BRANCH%
  echo.
  echo [下一步] 打开 Gitee 仓库 → Pull Requests → New → 源分支选 %BRANCH% → 目标 master
) else (
  echo 已本地 commit。稍后可执行: git push -u origin %BRANCH%
)
pause
