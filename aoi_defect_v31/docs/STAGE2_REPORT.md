# Stage-2 复判分类器报告（2026-11-03，Asia/Taipei）

## 硬约束
- 9.29（eval_929 / eval_929_v2_reviewed）**未参与** stage-2 训练或阈值调参；仅最终评测。
- 脏污不算瑕疵；stage-2 目标是压过检。
- 工作仅在 D:。

## 1. 新 OK 库存（焦面）
- 源：D:\光学表面瑕疵检测数据集_ok（8 session × 焦前/焦后/焦面，焦面共 2304 张 BMP）
- **选用焦面**：与 uild_v3_and_train.py / v3 注入 OK 惯例一致。
- 去重 stem：1728；其中 Oct27 已进 v3：576
- **新 OK 主池（排除已进 v3 的 stem）**：1152 片（对应用户「约 1000」）
- 划分：{"train_neg": 806, "val_neg": 172, "heldout_ok_eval": 174} → train_neg / val_neg / heldout_ok_eval = 70/15/15
- Oct28 对 Oct27 stem 的重拍：标为 mine_extra，不进 heldout
- 清单：D:\foctek_aoi_work\ok_pool_20261103\manifest.csv

## 2. Stage-2 数据集（无 9.29 泄漏）
三类：defect / dirt / other

| split | defect | dirt | other |
|---|---|---|---|
| train | 8000 | 2120 | 4364 |
| val | 1350 | 474 | 903 |

- **defect**：v3 train/val GT 框 crop（pad=1.35，resize=160）
- **dirt**：octek_det_spot_okneg class3=spot（源自 E:\datasets_spot 历史拷贝；与 9.29 图哈希不一致，可用）
- **other**：新 OK 随机镜片块 + v3 空标 OK 块 + v31 在新 OK train/val_neg 上挖到的 FP（350/80 张，conf≥0.20）

## 3. 训练
- ResNet18（ImageNet 初始化），加权 CE，12 epoch，batch 96，RTX 4070 Laptop 8GB
- best val acc：**0.9391**
- crop-val 混淆矩阵：{"labels": ["defect", "dirt", "other"], "cm": [[1257, 79, 14], [22, 438, 14], [16, 21, 866]], "acc": 0.9391272460579392}
- 权重：D:\foctek_aoi_work\stage2_review_20261103\weights\best.pt
- 阈值：先在 crop-val 上得到 F1 阈 0.875（过严）；**改在 v3val 片级 + ROI 上重扫**（不看 9.29）→ defect_prob_thr=0.8（det_conf 参考 0.35；v3val sens/spec≈0.968/0.917）

## 4. 9.29 修正集（118 NG / 25 OK）— 永久外测
| 配置 | conf | 灵敏度 | 特异性 | FP/OK | FN/NG |
|---|---|---|---|---|---|
| v31_tile | 0.25 | 1.000 | 0.360 | 16/25 | 0/118 |
| v31_tile+ROI | 0.25 | 1.000 | 0.400 | 15/25 | 0/118 |
| v31_tile+stage2 | 0.25 | 0.949 | 0.360 | 16/25 | 6/118 |
| v31_tile+ROI+stage2 | 0.25 | 0.949 | 0.400 | 15/25 | 6/118 |
| v31_tile+stage2_argmax | 0.25 | 0.958 | 0.360 | 16/25 | 5/118 |
| v31_tile+ROI+stage2_argmax | 0.25 | 0.958 | 0.400 | 15/25 | 5/118 |
| v31_tile | 0.5 | 0.864 | 0.680 | 8/25 | 16/118 |
| v31_tile+ROI | 0.5 | 0.864 | 0.680 | 8/25 | 16/118 |
| v31_tile+stage2 | 0.5 | 0.712 | 0.720 | 7/25 | 34/118 |
| v31_tile+ROI+stage2 | 0.5 | 0.712 | 0.720 | 7/25 | 34/118 |
| v31_tile+stage2_argmax | 0.5 | 0.754 | 0.720 | 7/25 | 29/118 |
| v31_tile+ROI+stage2_argmax | 0.5 | 0.754 | 0.720 | 7/25 | 29/118 |

**解读：** stage2 在 9.29 上**几乎抬不动特异性**（@0.25：0.36→0.36/0.40），却掉灵敏（1.000→0.949）。根因：9.29 OK 误报框的 stage2 defect_p 中位数约 **0.97**（37 框中 32 被判 defect，仅 5 判 dirt）——分类器把该域过检当成真瑕疵。这是 **9.29 域 vs 训练域（v3+spot+新OK）** 的差距，不是实现 bug。

## 5. 新 OK heldout（174 片，外部特异，不参与调阈）
| 配置 | conf | 特异性 | TN/N |
|---|---|---|---|
| v31_tile | 0.25 | 0.718 | 125/174 |
| v31_tile+ROI | 0.25 | 0.724 | 126/174 |
| v31_tile+stage2 | 0.25 | 0.954 | 166/174 |
| v31_tile+ROI+stage2 | 0.25 | 0.954 | 166/174 |
| v31_tile+stage2_argmax | 0.25 | 0.931 | 162/174 |
| v31_tile+ROI+stage2_argmax | 0.25 | 0.931 | 162/174 |
| v31_tile | 0.5 | 0.874 | 152/174 |
| v31_tile+ROI | 0.5 | 0.874 | 152/174 |
| v31_tile+stage2 | 0.5 | 0.960 | 167/174 |
| v31_tile+ROI+stage2 | 0.5 | 0.960 | 167/174 |
| v31_tile+stage2_argmax | 0.5 | 0.948 | 165/174 |
| v31_tile+ROI+stage2_argmax | 0.5 | 0.948 | 165/174 |

**解读：** 同域上 stage2 **显著有效**：@0.25 特异 **0.718 → 0.954**；@0.5 **0.874 → 0.960**。说明「v31 切图 + stage2」在新采集 OK 分布上已接近台账特异 90%+。

## 6. 是否接近台账（灵敏≥0.99 / 特异≥0.90）
| 场景 | 结论 |
|---|---|
| 新 OK 外测特异 | **已达/超过 90%**（+stage2 @0.25 → 0.954） |
| 9.29 同时达标 | **仍未**；特异卡在 ~0.36–0.44，且 stage2 无效 |
| v3val（域内） | thr 扫描可见 ~0.97/0.90 量级，但非 9.29 |

## 7. 缺口与下一步（按重要性）
1. **针对 9.29 风格过检补难负样（不能用 9.29 本身）**：从其它历史批次/工装盘/脏污盘采「长得像 9.29 FP」的 crop 扩 dirt/other；或人工从新 OK 中筛「亮脏污」加强 dirt。
2. **部署双轨口径**：产线新料用 v31+ROI+stage2（新 OK 特异已好看）；9.29 继续作协议金标，单独报告域差。
3. **继续扩 OK 外测**（已有 174 heldout，可把 mine_extra/更多 session 纳入报告集，仍不碰 9.29 训练）。
4. ROI 仍作廉价安全网；不要指望单独抬 9.29。
5. 暂缓更大检测骨干 / WSP 改权重。

## 8. 脚本与产物
- 流水线：stage2_review_20261103\run_stage2_pipeline.py
- 重调阈值+9.29：
etune_and_eval929.py
- 新 OK 评测：eval_newok.py
- 进度：PROGRESS.md
- JSON：TRAIN_SUMMARY.json、EVAL_929.json、EVAL_NEWOK.json、	hreshold.json、crop_counts.json
- OK 池：D:\foctek_aoi_work\ok_pool_20261103\
