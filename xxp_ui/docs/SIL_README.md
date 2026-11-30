# xxp_ui 软件在环 (SIL) 使用说明

借鉴 [dac-3d_system_v3.0](https://github.com/codesoldier99/dac-3d_system_v3.0) 的分层思路，在**不改工厂产线入口 `main.py` 行为**的前提下，为实验室提供可复现的 SIL 环境。

## 架构

```
Layer 4  应用层     ui_lixian（与工厂同款 UI / 144 位盘）
Layer 3  服务层     ImageProcessor(YOLO) 或 MockImageProcessor
Layer 2  队列总线   multiprocessing.Queue（与现网一致）
Layer 1  HAL        SimCamera / SimMotion / SimLight
Layer 0  数据       Docker MySQL:3307 或工厂 MySQL:3306
```

| 入口 | 用途 |
|------|------|
| `main.py` | 工厂真实硬件（不变） |
| `main_sil.py` / `START_SIL.bat` | 实验室 SIL |
| `tools/sil_headless_run.py` | 无界面管线冒烟 |

## 环境隔离（不影响其它课题）

1. **Python**：项目内 `.venv_sil`（`START_SIL.bat` 自动创建）
2. **MySQL**：`docker-compose.sil.yml` 映射 **3307**，不占用本机 3306
3. **路径/权重/库账号**：`configs/system.sil.yaml` + 环境变量 `XXP_*`

## 一键启动

```bat
START_SIL.bat
```

登录：`admin` / `123456` → 选离线原图目录（默认 `sil_data/fixtures`）→ 开始检测。

## 算法迭代

- 无 GPU：`configs/system.sil.yaml` 中 `algo: mock`
- 有权重：`algo: yolo`，设置 `model.path` 指向 `.pt`
- 换算法：改 `image_processor_updown.py` 或新增 `xxp_platform/services/*`，用 headless 回归

## 测试

```bat
.venv_sil\Scripts\activate
pytest tests_sil -q
python tools\sil_headless_run.py
```
