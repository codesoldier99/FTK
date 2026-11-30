from ultralytics import YOLO

# 修正路径，加 r
model = YOLO(r"D:\zycgit\ZDevelop_Confocal\xxp_ui\deploy\weights\ld_best.pt")

# FP16导出TensorRT engine
result = model.export(
    format="engine",
    device=0,
    imgsz=2048,
    half=True,
    workspace=4,
    # dynamic=True # 需要动态输入打开这个
)
print("导出完成，输出文件：", result)
