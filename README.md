# 工业锅炉智能优化平台

Industrial Boiler Intelligent Optimization Platform

面向多锅炉运行分析的 Django + Vue 平台，支持中文、英语和俄语。包括数据接入与回放、3D 工艺总览、锅炉状态与报警、ANN 预测、多目标优化、简化 MPC、知识图谱及运维助手。

![浙江燃煤锅炉工艺总览](docs/research/2026-12-09/cutaway-3d/v2/zhejiang_boiler_2025-shown.png)

## 从源码运行

开发环境为 Windows、Python 3.13、Node.js 22 或更新版本及 pnpm。安装依赖并构建前端。

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend run build
```

首次运行完整模型与验证前，从原始来源恢复 SteamGen 仿真数据。脚本按固定来源清单下载、处理和校验数据，并保留清单原文。

```powershell
.\.venv\Scripts\python.exe scripts/prepare_public_data.py --restore
.\.venv\Scripts\python.exe backend/manage.py migrate
.\Start-Demo.ps1
```

若 DaISy 原站暂时不可达，把留存的 `steamgen.dat.gz` 和 `steamgen.txt` 放进 `data/raw/steamgen/`，再用 `scripts/prepare_public_data.py --offline --restore` 校验并生成处理文件。

本地入口为 [http://127.0.0.1:8000/v2/](http://127.0.0.1:8000/v2/)。全新安装默认使用 SQLite，按页面提示创建管理员。三个公开历史数据源的 CSV、清单和准备脚本见 [data/public_ingestion](data/public_ingestion)。MySQL 安装、数据接入及后续运维见下列手册。

- [安装手册](docs/handbook/安装手册.md)
- [操作员手册](docs/handbook/操作员手册.md)
- [管理员手册](docs/handbook/管理员手册.md)
- [工厂接入指南](docs/handbook/工厂接入指南.md)
- [数据来源、处理与许可](data/README.md)

## 本机验证

```powershell
pnpm --dir frontend exec playwright install chromium
.\.venv\Scripts\python.exe scripts/verify_system.py
```

统一验证使用独立 SQLite 和随机回环端口。[3D 交互与验收记录](docs/research/2026-12-09/cutaway-3d/说明.md)保存了本地开发时的交互结果和截图。

## 数据与验证范围

公开历史数据来自不同设备和设施。3D 剖切、流向与火焰是工艺示意，部分流速由燃烧水平推断。优化和简化 MPC 验证基于公开数据及仿真条件。接入实际工厂前，需要按现场设备、测点和权限完成验证。

SustainGym Cogen 数据适用其 [CC BY-NC-SA 4.0 许可](data/raw/cogen/LICENSE)。SteamGen 的来源与引用见 [数据清单](sources/public_data_manifest.json)。课程原件、论文全文、视频、业务库和私有配置保存在本地归档。
