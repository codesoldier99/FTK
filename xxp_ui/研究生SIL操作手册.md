# FOCtek 共焦 AOI（xxp_ui）软件在环 SIL — 研究生傻瓜式操作手册

> 目标：在**实验室电脑**上用与工厂**同一套界面和检测流程**迭代算法，**不必进洁净车间**；验证通过后再把代码提交回工厂仓库。

---

## 0. 本机已验证（导师机）

在 Windows 上已实测：

- `python tools\sil_headless_run.py` → `PASS=True`
- `01_启动SIL.bat` / `main_sil.py` → 登录窗口 `MainWindow` 可弹出  
- 无 Docker 时自动使用 SQLite：`sil_data\xxp_sil.db`
- 演示数据：`sil_data\fixtures\pos*_surface*_*`

若你克隆后脚本有更新，以仓库内最新 bat / 本手册为准。

---

## 0.1 你将得到什么

| 能力 | 说明 |
|------|------|
| 与工厂同款 UI | 144 孔盘、登录、检测按钮、结果写库 |
| 无硬件可跑 | 相机/运动/光源由 HAL 模拟；图像从本地文件夹回放 |
| 环境隔离 | 只用项目内 `.venv_sil`，不污染你本机其它课题的 Python |
| 数据库 | 有 Docker → MySQL 端口 **3307**；没有 → 自动 **SQLite** |
| 提交工厂 | 个人分支 + Pull Request，不直接改 `master` |

一键脚本（都在 `xxp_ui` 目录下）：

1. `00_一键安装环境.bat`
2. `01_启动SIL.bat`
3. `02_导入数据集.bat`
4. `03_提交算法到工厂分支.bat`

---

## 1. 从 Gitee 下载代码（第一次）

### 1.1 安装前提（只需一次）

1. 安装 **Git**：https://git-scm.com/download/win  
2. 安装 **Python 3.10 或 3.11**（推荐 3.11）：安装时勾选 **Add python.exe to PATH**  
3. （可选）安装 **Docker Desktop**：只有当你想和工厂一样用 MySQL 时才需要；**不装也能做算法实验**（自动 SQLite）

### 1.2 克隆仓库（完整克隆，不要只用网页打包 zip）

打开 **PowerShell** 或 **Git Bash**，执行：

```bash
# 建议放在非中文、路径较短的目录，例如 D:\lab
cd /d D:\lab

git clone https://gitee.com/FOCtek/ZDevelop_Confocal.git
cd ZDevelop_Confocal\xxp_ui
```

若仓库是私有的，按导师给的 Gitee 账号登录后再 clone；或使用 SSH：

```bash
git clone git@gitee.com:FOCtek/ZDevelop_Confocal.git
```

### 1.3 确认目录长这样

进入 `xxp_ui` 后应能看到：

```
00_一键安装环境.bat
01_启动SIL.bat
02_导入数据集.bat
03_提交算法到工厂分支.bat
main_sil.py
main.py                 ← 工厂真机入口，实验室勿用
configs\system.sil.yaml
xxp_platform\
```

---

## 2. 一键安装环境

1. 双击 **`00_一键安装环境.bat`**
2. 等待出现 `[完成] 环境已就绪`
3. 会自动：
   - 创建 `.venv_sil`（只服务本项目）
   - 安装 SIL 依赖
   - 尝试启动 Docker MySQL（没有 Docker 会跳过）
   - 生成演示数据集到 `sil_data\fixtures`

常见问题：

| 现象 | 处理 |
|------|------|
| 提示找不到 Python | 重装 Python 并勾选 PATH，新开一个终端再试 |
| pip 很慢/失败 | 换网络，或让导师提供镜像；也可手动：`.venv_sil\Scripts\activate` 后 `pip install -r requirements-sil.txt` |
| Docker 报错 | 忽略即可，系统会用 SQLite |

---

## 3. 数据集如何拷贝 / 导入

### 3.1 推荐：工厂导出的「平铺命名」

从工厂工控机或共享盘拷贝图像到 U 盘，文件名类似：

```
pos1_surface1_焦后.bmp
pos1_surface1_焦面.bmp
pos1_surface1_焦前.bmp
pos1_surface2_焦后.bmp
pos1_surface2_焦面.bmp
pos1_surface2_焦前.bmp
pos2_surface1_焦后.bmp
...
```

规则（务必记住）：

- `posN`：孔位号（1–144）
- `surface1` / `surface2`：上/下表面
- 每个表面必须有 **焦后、焦面、焦前** 三张

### 3.2 也支持：三个子文件夹

```
某次扫描\
  焦后\  xxx.bmp
  焦前\  xxx.bmp
  焦面\  xxx.bmp
```

导入脚本会尽量转换成上面的平铺命名（排序对齐；建议还是用平铺更稳）。

### 3.3 傻瓜导入

1. 双击 **`02_导入数据集.bat`**
2. 粘贴源文件夹完整路径，回车  
   - 直接回车 = 只用演示数据
3. 图像会出现在：`xxp_ui\sil_data\fixtures\`

命令行等价：

```bat
.venv_sil\Scripts\activate
python tools\import_dataset.py --clear "D:\从工厂拷来的文件夹"
```

### 3.4 权重文件（要跑真 YOLO 时）

1. 从工厂拷贝：`deploy\weights\ld_best.pt`（或导师指定的 `.pt`）  
   放到本机：`xxp_ui\deploy\weights\ld_best.pt`
2. 编辑 `configs\system.sil.yaml`：

```yaml
algo: yolo
model:
  key: old
  path: deploy/weights/ld_best.pt
```

没有权重时请保持：

```yaml
algo: mock
```

`mock` 用轻量传统算法跑通 UI/入库流程，适合先熟悉系统；换 YOLO 只改配置即可。

---

## 4. 一键启动 SIL（本机跑起来）

1. 双击 **`01_启动SIL.bat`**
2. 登录界面：
   - 用户名：`admin`
   - 密码：`123456`
3. 进入主界面后，点 **开始检测**  
   - 数据集已自动绑定 `sil_data\fixtures`，一般**不用再选文件夹**
4. 观察 144 孔盘状态变化；结果写入：
   - SQLite：`sil_data\xxp_sil.db`，或
   - MySQL：`127.0.0.1:3307` / 库 `xxp` / 用户 `xxp` / 密码 `xxp_sil`
5. 检测结果图：`sil_data\results\`

### 4.1 不会开界面时先做无头自检

```bat
.venv_sil\Scripts\activate
python tools\sil_headless_run.py
```

出现 `PASS=True` 说明检测链路正常。

### 4.2 实验室不要点的东西

- 不要用 `main.py`（会去连工厂运动卡/相机 IP）
- 不要在 SIL 里点依赖真实硬件的「在线扫描」联调功能（离线模式已默认）

---

## 5. 如何改算法（迭代）

### 5.1 推荐改动位置

| 目的 | 文件 |
|------|------|
| YOLO/SAHI/判据 | `image_processor_updown.py` |
| 无 GPU 的 mock 判据 | `xxp_platform\services\mock_image_processor.py` |
| 配准融合 | `Algorithm\Regis_Fusion\` |
| 路径/模型/库 | `configs\system.sil.yaml` |
| HAL 模拟相机 | `xxp_platform\hal\sim\` |

### 5.2 推荐工作流

1. `algo: mock` 先保证 UI/库/流程通  
2. 导入真实离线图（`02_导入数据集.bat`）  
3. 换成 `algo: yolo` + 权重  
4. 改阈值 / 模型 / 区域判据  
5. 每次改完用 `01_启动SIL.bat` 或 `sil_headless_run.py` 回归  
6. 记录：孔位、漏检/过杀、截图、结果路径

### 5.3 环境变量（进阶）

`configs\system.sil.yaml` 会写入环境变量，也可手工设置：

| 变量 | 含义 |
|------|------|
| `XXP_MODE=sil` | 启用 SIL UI |
| `XXP_ALGO=mock/yolo` | 检测后端 |
| `XXP_MODEL_PATH=` | 权重路径 |
| `XXP_OFFLINE_IMAGE_ROOT=` | 离线图像目录 |
| `XXP_RESULT_ROOT=` | 结果输出目录 |
| `XXP_FAIL_CLOSED=1` | 无模型时禁止随机 OK |

---

## 6. 测试完如何提交到工厂代码

**原则：不直接推 `master`，走个人分支 + PR。**

### 6.1 一键辅助

双击 **`03_提交算法到工厂分支.bat`**，按提示：

1. 输入分支名，例如：`lab/zhangsan-yolo26-tile`
2. 确认 `git add` 算法相关路径
3. 填写 commit 说明
4. 选择是否 `git push`

然后打开：

https://gitee.com/FOCtek/ZDevelop_Confocal  

创建 **Pull Request**：源分支 = 你的 `lab/...`，目标 = `master`（或工厂指定分支）。  
在 PR 描述里写清：数据集、指标对比、是否需现场复测。

### 6.2 不要提交这些

```
.venv_sil/
sil_data/
*.pt / *.engine（大权重用网盘/工厂通道）
__pycache__/
*.log
```

### 6.3 手动命令（等价）

```bash
cd D:\lab\ZDevelop_Confocal
git checkout -b lab/你的名字-简述
git add xxp_ui/image_processor_updown.py xxp_ui/xxp_platform xxp_ui/configs xxp_ui/Algorithm
git commit -m "lab: 改进麻点召回，SIL 验证通过"
git push -u origin lab/你的名字-简述
```

---

## 7. 工厂部署（给对接同学）

工厂机继续用：

```bat
python main.py
```

合并 PR 后，把验证过的权重放到工厂 `deploy\weights\`，按 `configs\system.factory.yaml` 核对路径与 MySQL。  
SIL 改动若只动算法与配置，一般**不需要**洁净室就能完成大部分验证；最终指标仍建议在工厂抽检。

---

## 8. 故障速查

| 问题 | 处理 |
|------|------|
| 登录后点检测没反应 | 看控制台；先 `python tools\sil_headless_run.py` |
| 数据库连接失败 | 正常会自动 SQLite；看是否打印 `SQLite backend` |
| 一直 0/144 | 检查 `sil_data\fixtures` 是否有完整 6 张/样 |
| 模型未加载全判 NG | `fail_closed` 正常；请放置 `.pt` 或改用 `algo: mock` |
| 中文路径读图失败 | 本系统已用 `imdecode`；仍建议路径尽量短 |
| Qt platform plugin windows | `01_启动SIL.bat` 已自动设置插件路径；仍失败则重装：`pip install -U PyQt5 PyQt5-Qt5` |
| 想纯净重装 | 删掉 `.venv_sil` 文件夹，再跑 `00_一键安装环境.bat` |
| Python 版本 | 推荐 **3.10 / 3.11**；3.12 一般可用；过新版本若缺轮子请降级 |

---

## 9. 最短路径（打印贴工位）

```
① git clone https://gitee.com/FOCtek/ZDevelop_Confocal.git
② 进入 xxp_ui
③ 双击 00_一键安装环境.bat
④ （可选）双击 02_导入数据集.bat 导入工厂图像
⑤ 双击 01_启动SIL.bat → admin/123456 → 开始检测
⑥ 改算法 → 再启动验证
⑦ 双击 03_提交算法到工厂分支.bat → Gitee 提 PR
```

---

## 10. 联系与文档

- 架构说明：`docs\ARCHITECTURE_SIL.md`
- SIL 简版：`docs\SIL_README.md`
- 问题反馈：导师 / 工厂软件对接人（附：操作系统、截图、`sil_headless_run.py` 输出）
