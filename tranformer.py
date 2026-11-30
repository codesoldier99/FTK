from ultralytics import YOLO

model = YOLO(r"D:\zycgit\ZDevelop_Confocal\xxp_ui\deploy\weights\best.pt")

model.export(
    format="engine",
    imgsz=1024,
    half=True,
    device=0,
    batch=1,
    dynamic=False
)