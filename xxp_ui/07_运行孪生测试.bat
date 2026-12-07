@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PY=%~dp0.venv_twin\Scripts\python.exe"
if not exist "%PY%" (echo [ERR] 没有 .venv_twin & pause & exit /b 1)
set PYTHONIOENCODING=utf-8
set "PYTHONPYCACHEPREFIX=%~dp0sil_data\twin\pycache"
"%PY%" tools\sil_mysql.py start
echo Running tests_twin ...  （整机一整盘的测试约 10 分钟；只跑快的加参数  -m "not twin_e2e"）
"%PY%" -m pytest tests_twin -v -p no:cacheprovider %*
set EC=%ERRORLEVEL%
echo.
if "%EC%"=="0" (echo ALL TESTS PASSED) else (echo TESTS FAILED, exit %EC%)
pause
exit /b %EC%
