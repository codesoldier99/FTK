# xxp_ui 重塑架构（SIL + 工厂双入口）

## 设计原则（借鉴 dac-3d_system_v3.0）

1. **分层**：UI / 服务 / HAL，硬件可替换  
2. **双入口**：`main.py`（工厂）与 `main_sil.py`（实验室）共享 UI 与消息契约  
3. **环境隔离**：`.venv_sil` + Docker MySQL:3307 或自动 SQLite，不抢占本机 3306 / 全局 Python  
4. **fail-closed**：无模型不得随机判 OK  

## 目录

```
xxp_platform/
  hal/            # 接口 + Sim* + factory
  services/       # mock 检测、feeder、sqlite
  runtime/        # bootstrap / 环境变量
configs/
  system.sil.yaml
  system.factory.yaml
  schema_sil.sql
main_sil.py
START_SIL.bat
docker-compose.sil.yml
tests_sil/
```

## 与工厂代码的关系

| 模块 | 工厂 | SIL |
|------|------|-----|
| UI | `ui.py` | `ui_lixian`（同款界面，离线默认） |
| Debug | `debug_liubo_all` + 真硬件 | `debug_liubo_lixian` / OfflineScan |
| 检测 | `image_processor_updown` | 同左，或 `MockImageProcessor` |
| DB | MySQL localhost:3306 | MySQL:3307 或 SQLite |
| 路径 | `E:\ftkpic` / `D:\zycgit` | `XXP_*` 环境变量 |

对 `DB.py` / `login.py` / `image_processor_updown.py` 仅做**环境变量兼容**，工厂未设 `XXP_*` 时行为与原来一致。
