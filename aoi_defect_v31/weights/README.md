# 权重文件（不进 Git）

请将下列文件复制到本目录（或设置环境变量），供 `infer_pipeline.py` 加载。

## 检测器（YOLO11m v31 切图）

| 项 | 值 |
|---|---|
| RitchiePC 源路径 | `D:\光学表面瑕疵检测_runs\yolo11m_defect_v31_tile\weights\best.pt` |
| 建议放到本目录 | `weights/yolo11m_defect_v31_tile_best.pt` |
| 环境变量 | `AOI_DET_WEIGHTS` |

## Stage-2 复判（ResNet18，三类）

| 项 | 值 |
|---|---|
| RitchiePC 源路径 | `D:\foctek_aoi_work\stage2_review_20261103\weights\best.pt` |
| 建议放到本目录 | `weights/stage2_resnet18_best.pt` |
| 环境变量 | `AOI_S2_WEIGHTS` |
| checkpoint 内容 | `{"model": state_dict, ...}`，`fc` 输出维=3，类序 `defect, dirt, other` |

## PowerShell 拷贝示例

```powershell
Copy-Item "D:\光学表面瑕疵检测_runs\yolo11m_defect_v31_tile\weights\best.pt" `
  ".\yolo11m_defect_v31_tile_best.pt"
Copy-Item "D:\foctek_aoi_work\stage2_review_20261103\weights\best.pt" `
  ".\stage2_resnet18_best.pt"
```

加载优先级：`--det_weights` / `--s2_weights` 参数 > 环境变量 > 本目录上述文件名 > RitchiePC 默认绝对路径。