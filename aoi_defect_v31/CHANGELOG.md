# CHANGELOG · aoi_defect_v31

## 2026-11-03 — 初次交接打包

- 从 RitchiePC 工作区整理 v31 切图检测 + 镜片 ROI + Stage-2 复判源码进入本目录。
- 新增生产入口 `infer_pipeline.py`（三步串联）。
- 复制历史报告至 `docs/`：
  - `NEXT_STEP_REPORT_20261030.md`
  - `ROI_REPORT.md`
  - `STAGE2_REPORT.md`
- **不**提交数据集与 `.pt` 权重；路径见 `weights/README.md` 与主 README。
- 明确：9.29 为完整盘外测 holdout，禁止训练。

### 指标快照（交接日）

- 9.29 @0.25：v31 灵敏 1.000 / 特异 0.360；+ROI 1.000 / 0.400；+ROI+stage2 0.949 / 0.400
- 新 OK heldout 174 @0.25：+ROI+stage2 特异 0.954