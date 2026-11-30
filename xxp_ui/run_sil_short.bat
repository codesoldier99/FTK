@echo off
cd /d D:\福特科结题\ZDevelop_Confocal\xxp_ui
set QT_QPA_PLATFORM_PLUGIN_PATH=D:\绂忕壒绉戠粨棰榎AOI\.venv\Lib\site-packages\PyQt5\Qt5\plugins\platforms
set XXP_MODE=sil
set XXP_ALGO=yolo_sil
set XXP_FAIL_CLOSED=1
set XXP_MODEL_CONF=0.25
set XXP_MODEL_IMGSZ=1280
set XXP_MODEL_PATH=d:\foctek_aoi_work\runs\detect\rA_yolo26s_det_ok148\weights\best.pt
set XXP_OFFLINE_IMAGE_ROOT=E:\9-29-右半边ok
D:\福特科结题\AOI\.venv\Scripts\python.exe -u main_sil.py > sil_console.log 2>&1
echo EXIT=%ERRORLEVEL% >> sil_console.log