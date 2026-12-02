# CHANGELOG · aoi_defect_v31

## 2026-12-02 — 划痕框线状响应校验（可选，默认关闭）

- 新增 `scratch_ridge_filter.py`：在原始灰度图上用高斯导数 Hessian（σ=1.5 px）求框内最大亮脊响应，
  按框外 24 px 背景圈的中位数 / MAD 标准化得到 `ridge_score`；划痕框 `ridge_score < 24.9` 判为误报丢弃。
  只作用于划痕框，麻点 / 崩边不变。仅依赖 numpy + OpenCV（与 skimage 实现逐框核对，相对误差 < 1e-5）。
- 工厂 `xxp_ui/image_processor_updown.py`：设置 `XXP_SCRATCH_RIDGE=1` 启用（阈值可用 `XXP_SCRATCH_RIDGE_THR` 覆盖），
  位于 stage2 之后、`check_defect_in_region` 之前；出错时保留全部框（`XXP_FAIL_CLOSED=1` 时抛出）。
- 单测：`tests/test_scratch_ridge_filter.py`。
- 标定（v31 切图检测框 conf≥0.25 + 工厂分区微米规则，规格口径；阈值只在 9.21 上选）：

  | 集合 | 灵敏 / 特异（前） | 灵敏 / 特异（后） |
  |---|---|---|
  | 9.21 | 0.78 / 0.565 | 0.78 / 0.663 |
  | 9.29 | 0.918 / 0.756 | 0.918 / 0.756 |
  | OK heldout 174 特异 | 0.908 | 0.914 |

  注意：标定用的是 v31 `best.pt`；工厂 `best.engine` 是否同一训练产物尚未核实，启用前请在产线小批量对照。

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