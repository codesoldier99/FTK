@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PY=%~dp0..\..\AOI\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
set PYTHONIOENCODING=utf-8
echo Running tests_factory ...
"%PY%" -m pytest tests_factory -v -p no:cacheprovider %*
set EC=%ERRORLEVEL%
echo.
if "%EC%"=="0" (echo ALL TESTS PASSED) else (echo TESTS FAILED, exit %EC%)
pause
exit /b %EC%
