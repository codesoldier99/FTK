# 光学表面瑕疵 AOI · v31 流水线交接包（aoi_defect_v31）

面向研究生接手继续开发。本目录打包 **YOLO11m 切图检测（v31）→ 镜片圆形 ROI → ResNet18 框级复判** 的源码、配置与历史实验报告。

> **硬约束**：`9.29`（`eval_929` / `eval_929_v2_reviewed`）是一盘**完整扫描外测 holdout**，**禁止用于任何训练或阈值调参**；只允许最终评测报告。请勿口误写成「金标」。

---

## 1. 项目目标（课题台账）

| 指标 | 目标 | 口径 |
|---|---|---|
| 片级灵敏度 | ≥ 99% | NG 片被判 NG 的比例 |
| 片级特异性 | ≥ 90% | OK 片被判 OK 的比例 |

片级规则（EVAL_PROTOCOL_v1）：任一**保留**预测框满足 `conf ≥ 阈值` 且面积 ≥ 9 px² → 该片判 **NG**，否则 **OK**。框级匹配：同类 IoU≥0.5 贪心。

缺陷类（检测头）：`0=splash`（麻点/飞溅）、`1=chipping`（崩边）、`2=scratch`（划伤）。

**脏污不算瑕疵**（2026-10-30 起固化）：比麻点更亮、多为灰尘；模型打在脏污上的框计为**过检（FP）**。

---

## 2. 生产推理流水线（三步）

```
2048×2048 原图
    │
    ▼
① v31 切图检测（YOLO11m，imgsz=1024，~20% 重叠）
    │  拼回整图坐标 + 按类 batched_nms(iou=0.5)
    ▼
② 镜片安全圆形 ROI（默认 cx,cy,r = 1024,1024,1024）
    │  框心落在圆外 → 直接丢弃（滤偶发工装盘外框）
    ▼
③ Stage-2 ResNet18 框级复判（三类）
    │  defect / dirt / other
    │  仅当 P(defect) ≥ defect_prob_thr（默认 0.8）且面积≥9 保留
    ▼
片级 OK / NG
```

统一入口脚本：本目录根下的 [`infer_pipeline.py`](infer_pipeline.py)。

### 2.1 为什么要切图（①）

- 原图 2048，小麻点只有 3–8 px；整图缩到 1024 训练/推理会丢细节。
- v31：在 **与推理同几何** 的 1024 切块上微调 v30（train=infer），小目标召回明显上升；9.29 完整盘外测 @conf0.25 片级灵敏可达 **1.000**。
- 代价：过检增多，特异下跌 → 必须后级过滤。

### 2.2 ROI 为什么几乎抬不动特异（②）

- 安全半径 `(1024,1024,1024)` 保证不误裁任何修正版 GT 框心。
- 实测：特异仅 **0.36 → 0.40**；历史 OK 误报片上的框**几乎全在镜片内**。
- 光学边缘半径（Hough≈984）可把特异抬到 ~0.48，但会误裁近边缘真瑕疵 → **不可用**。
- ROI 定位为**廉价安全网**，不是特异主杠杆。详见 [`docs/ROI_REPORT.md`](docs/ROI_REPORT.md)。

### 2.3 复判三类定义（③）

| 类 | 含义 | 训练来源（均不含 9.29） |
|---|---|---|
| **defect** | 真瑕疵（splash/崩边/划伤） | 数据集 v3 的 GT crop |
| **dirt** | 脏污（不算缺陷） | spot/脏污历史数据（`foctek_det_spot_okneg`） |
| **other** | 背景 / 工装盘痕迹 / 纹理反光等 | 新 OK 镜片内随机窗 + v3 空标 OK + 新 OK 上挖到的检测 FP |

阈值 `defect_prob_thr=0.8` 在 **v3val 片级 + ROI** 上选定（域内约灵敏 0.968 / 特异 0.917），**不是**在 9.29 上拧的。详见 [`docs/STAGE2_REPORT.md`](docs/STAGE2_REPORT.md)。

---

## 3. 当前指标（务必分开看两个外测）

### 3.1 9.29 完整盘外测（修正集 `eval_929_v2_reviewed`，118 NG / 25 OK）

| 配置 | conf | 灵敏度 | 特异性 |
|---|---|---|---|
| v31 切图 | 0.25 | **1.000** | 0.360 |
| v31 切图 + ROI | 0.25 | **1.000** | 0.400 |
| v31 切图 + ROI + stage2 | 0.25 | 0.949 | 0.400 |
| v31 切图 | 0.5 | 0.864 | 0.680 |
| v31 切图 + ROI + stage2 | 0.5 | 0.712 | 0.720 |

**解读**：在 9.29 上，stage2 **几乎抬不动特异性**（过检框的 defect 概率中位约 0.97，被当成真瑕疵）；灵敏还会从 1.0 掉到 ~0.95。根因是 **域差**（完整盘成像/脏污外观 ≠ v3+新 OK 训练域），不是脚本 bug。台账双指标在此盘上**仍未同时达标**。

### 3.2 新采集 OK heldout（174 片，焦面去重后划分，未参与调阈）

| 配置 | conf | 特异性 |
|---|---|---|
| v31 切图 | 0.25 | 0.718 |
| v31 + ROI + stage2 | 0.25 | **0.954** |
| v31 + ROI + stage2 | 0.5 | **0.960** |

**解读**：同域新料上，复判**显著有效**，特异已超过台账 90%。产线新料可优先试用 `v31+ROI+stage2`；9.29 完整盘继续作协议外测单独报告域差。

更多数字见 [`docs/NEXT_STEP_REPORT_20261030.md`](docs/NEXT_STEP_REPORT_20261030.md)、[`docs/STAGE2_REPORT.md`](docs/STAGE2_REPORT.md)。

---

## 4. 目录结构

```
aoi_defect_v31/
  README.md                 # 本说明
  CHANGELOG.md              # 版本与报告索引
  requirements.txt
  infer_pipeline.py         # ★ 生产三步推理入口
  configs/
    roi_params.json         # 安全圆 (1024,1024,1024)
    threshold.json          # defect_prob_thr 等
  detect/
    aoi_lib.py              # 评测协议（IoU 匹配、片级灵敏/特异）
    build_tiles_v31.py      # 从 v3 构建 1024 切图训练集（不含 9.29）
    train_v31.py            # YOLO11m v31 微调脚本
    cache_preds.py          # 整图/切图预测缓存（评测用）
    compare_all.py          # 多模型对比
    official_val.py         # ultralytics 官方 val 包装
  roi/
    roi_filter.py           # 圆形 ROI 过滤 API
    run_roi_eval.py         # ROI 扫半径评测
    roi_params.json
  stage2/
    run_stage2_pipeline.py  # 复判：备 OK / 做 crop / 挖 FP / 训练 / 评测
    retune_and_eval929.py   # 在 v3val 调阈后报告 9.29（不训 9.29）
    eval_newok.py           # 新 OK heldout 特异评测
    threshold.json
  docs/                     # 历史报告原文
  weights/README.md         # 权重放置说明（权重不进 git）
```

**本仓库不提交**：数据集、BMP/JPG 语料、`runs/`、`.pt` 权重（体积过大）。

---

## 5. 本机环境（RitchiePC）

| 项 | 路径 / 版本 |
|---|---|
| Python | 3.11（venv） |
| 解释器 | `D:\福特科结题\AOI\.venv\Scripts\python.exe` |
| 主要依赖 | `torch`（CUDA）、`ultralytics`、`opencv-python`、`torchvision`、`numpy` |
| 工作盘 | **只用 D:**；不要写到 E:（E 为移动硬盘） |
| 检测权重 | `D:\光学表面瑕疵检测_runs\yolo11m_defect_v31_tile\weights\best.pt` |
| 复判权重 | `D:\foctek_aoi_work\stage2_review_20261103\weights\best.pt` |
| 9.29 外测（只评测） | `D:\foctek_aoi_work\eval_929_v2_reviewed` |
| 训练集 v3 | `D:\光学表面瑕疵检测数据集_v3` |
| 新 OK 库 | `D:\光学表面瑕疵检测数据集_ok`（建议用各 session 下「焦面」） |
| 实验工作区 | `D:\foctek_aoi_work\` |

激活示例：

```powershell
D:\福特科结题\AOI\.venv\Scripts\Activate.ps1
python -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```

---

## 6. 命令示例

### 6.1 单张 / 目录推理（推荐入口）

```powershell
cd D:\福特科结题\ZDevelop_Confocal\aoi_defect_v31
$py = "D:\福特科结题\AOI\.venv\Scripts\python.exe"

# 单张
& $py .\infer_pipeline.py --image "D:\foctek_aoi_work\eval_929_v2_reviewed\images\val\032.jpg"

# 目录 + 写出 JSON
& $py .\infer_pipeline.py `
  --image_dir "D:\foctek_aoi_work\eval_929_v2_reviewed\images\val" `
  --det_conf 0.25 `
  --out_json "D:\foctek_aoi_work\infer_v31_roi_s2.json"
```

也可把权重拷到 `weights/` 后按 [`weights/README.md`](weights/README.md) 命名，或设环境变量 `AOI_DET_WEIGHTS` / `AOI_S2_WEIGHTS`。

### 6.2 重建切图数据并训练 v31（不含 9.29）

```powershell
& $py .\detect\build_tiles_v31.py
& $py .\detect\train_v31.py
```

脚本内默认路径指向 RitchiePC 上的 v3 与 runs 目录；换机器请改脚本顶部常量。

### 6.3 复跑 ROI / stage2 评测

```powershell
# ROI 扫半径（依赖已有 pred_cache；见脚本内路径）
& $py .\roi\run_roi_eval.py

# stage2 全流程（备数据+训练+评测，耗时长）
& $py .\stage2\run_stage2_pipeline.py

# 已有权重时：v3val 调阈 + 报告 9.29
& $py .\stage2\retune_and_eval929.py

# 新 OK heldout 特异
& $py .\stage2\eval_newok.py
```

> `stage2/*.py`、`detect/cache_preds.py` 等仍含 RitchiePC 绝对路径（`D:\foctek_aoi_work\...`）。接手后优先改路径常量，或继续在本机 D: 上跑。

---

## 7. 研究生可接着做的方向（按优先级）

1. **难负样本 / 脏污外观对齐 9.29 过检**  
   从**其它批次**（勿用 9.29 本身）采集「亮脏污、纹理、近边缘反光」crop，扩充 `dirt`/`other`，再训 stage2。目标是让 9.29 OK 误报框的 `P(defect)` 降下来。

2. **域适应 / 风格对齐**  
   在不泄漏 9.29 标签的前提下，用无标注完整盘风格图做特征对齐、或检测侧轻量校准；阈值仍只在内部验证集上选。

3. **扩大 OK 外测**  
   25 张 OK 时，错 1 张特异就抖 ~4pp。新 OK 已有 heldout 174，可继续扩报告集（仍不拿 9.29 训）。

4. **产线标定 ROI**  
   换夹具后重测圆心半径；保持「不误裁真瑕疵边缘」的安全裕度。

5. **暂缓**  
   单纯加大检测骨干、把脏污再塞回 YOLO 第四类（v32 已证明召回不足）、或 Weight-Space 改权重——对当前 9.29 特异瓶颈不对症。

---

## 8. 相关文档索引

| 文档 | 内容 |
|---|---|
| [`docs/NEXT_STEP_REPORT_20261030.md`](docs/NEXT_STEP_REPORT_20261030.md) | v30/v31/v32 对比、切图收益、与台账差距 |
| [`docs/ROI_REPORT.md`](docs/ROI_REPORT.md) | ROI 标定与灵敏/特异表 |
| [`docs/STAGE2_REPORT.md`](docs/STAGE2_REPORT.md) | 复判数据、训练、9.29 vs 新 OK 指标 |
| [`CHANGELOG.md`](CHANGELOG.md) | 本交接包变更记录 |

原始实验目录（未进 git）：`D:\foctek_aoi_work\next_20261030\`、`roi_lens_20261103\`、`stage2_review_20261103\`。

---

## 9. 许可与协作

仓库：<https://gitee.com/FOCtek/ZDevelop_Confocal>  
建议在分支 `feature/aoi-defect-v31` 上继续开发，合并前开 PR / Merge Request，并在 MR 描述中写明：**是否触碰 9.29 训练（必须为否）**、外测数字对照表。