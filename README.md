# OrgChemBuddy

**v3.2.1 · 2026-12-23 · Windows 桌面版**
OCB Team（Nano-Dragon & OrgMolecule）

OrgChemBuddy 帮助本科生复习有机反应和预习实验。把教材路线按“底物 → 中间体 → 产物”录入，即可逐步查阅反应机理、结构变化和条件依据。

## 下载与升级

[下载 Windows x64 便携版](https://github.com/Li2SnO3/OrgChemBuddy/releases/download/v3.2.1/OrgChemBuddy-v3.2.1.zip) · [版本说明与 SHA-256](https://github.com/Li2SnO3/OrgChemBuddy/releases/tag/v3.2.1)

退出旧程序和本地服务，将 ZIP 解压到新目录，双击 OrgChemBuddy.exe。若已有桌面快捷方式，请运行「创建桌面快捷方式.cmd」更新指向。用户配置和历史记录保存在本机用户目录。公开包包含 Python 和 OSRA，完整章节引擎需按下文另行获取 SimpRetro4Learn。

## v3.2.1 更新

- 在路线图中逐个框选分子，松开后自动识别。右侧 JSME 画板与 SMILES 同步，可局部修改、撤回上一个分子，再用「加入并继续 →」组装路线。
- 内置 OSRA 的 Windows 包支持本机识别。可选本机视觉辅助需另备模型，手写结构仍可能错认。含未定义 R 基的草图仅供修正。
- 新增 128 条有机化学缩写与基团字典，112 条带图。手写支链模块已使用字典。简式解析器目前通过命令行或 Python 调用，尚未接入网页 OCR。

打开包内 chemical-glossary.html 可离线搜索中英文名称、别名及结构。参阅[字典与简式示例](docs/CHEMICAL_ABBREVIATIONS.md)、[框选操作与识别局限](docs/OSRA.md)和[更新日志](CHANGELOG.md)。

旧版 OSRA 在 20 张合成图中识别正确 14 张、错认 4 张、未识别 2 张。这组结果不能代表新版手写图片准确率。请对照原图检查原子、键级和取代基。

## 核心能力

- **快速设计 / 深度设计**：快速设计按已有路线逐步匹配机理。深度设计从起点和终点规划中间步骤。
- **路线—机理联动**：每一步显示反应类型、机理图与匹配置信度；没有对应图时明确提示“未匹配”，不硬配。
- **实验条件参数表**：按反应类型匹配试剂、溶剂、温度、时间。
- **实验预习报告**：结构式、实验步骤、条件与注意事项，一键生成、可打印 / 导出 PDF。
- **历史与追问**：匹配记录自动入库，可回看、单条删除，也可继续追问某一步的依据。
- **多入口输入**：目标分子、起点 + 目标、已有路线、图片 / PDF 均可进入。
- **结构式图片识别（v3.2.1）**：上传 / 拖拽 / 粘贴结构截图，本地 OSRA 1.4.0 识别 + RDKit 校验，框选重识与手动修正，确认后插入。
- **桌面端体验**：C# WinForms + WebView2，本机启动，不依赖浏览器。

## 技术架构

```text
WebView2 / WinForms 桌面入口
        │
        ▼
FastAPI (retro-agent/agent_api.py)
        │
        ├── 路线设计：LLM 候选 + 可选 Retro-Learn / SimpRetro4Learn 引擎
        ├── 结构识别：本地 OSRA 1.4.0 + RDKit 校验
        ├── 机理匹配：关键词 + 规则 + 自建机理图库（168 张）
        ├── 结构绘制：SMILES → 结构式渲染
        ├── 条件表：反应类型 → 条件库
        ├── 预习报告：模板 + 结构式 + 条件
        └── 历史 / 缓存 / 设置（本地）
```

`architecture.svg` 提供架构示意。

## 仓库结构

```text
desktop-src/        C# WinForms + WebView2 桌面源码与构建脚本
retro-agent/        FastAPI 后端、前端静态页面、机理图库、路线引擎适配
course_mapping/     课程映射、章节模板与教学配置文件
mobile/             Android 客户端连接页与说明
android/            Android WebView 壳 / APK 构建工程
docs/               使用说明、版本记录
scripts/            可选第三方引擎获取脚本
*.ps1 / *.cmd       便携版启动、停止、快捷方式脚本
VERSION.txt         版本记录
CHANGELOG.md        历次 变更日志
quality_work/       本地评测集、OSRA 小测与单元测试
docs/OSRA.md        OSRA 安装、接口与逐图准确率
```

## 本地运行（开发）

> 推荐 Windows 10/11，Python 3.11 / 3.12。

```powershell
cd retro-agent
python -m pip install -r requirements.txt
python -m uvicorn agent_api:app --host 127.0.0.1 --port 8000
```

浏览器打开：

```text
http://127.0.0.1:8000/mechanism-match
```

首次使用先在 `/settings` 配置兼容 OpenAI 接口的 API Key；Key 只保存在本机，**不要提交到仓库**。

如需本地「识别结构式」，Windows 下可在仓库根目录运行 `python scripts/setup_osra.py`（会校验并解包 OSRA 1.4.0 到 `runtime/osra/`）；或自行安装 OSRA 并以 `ORGCHEMBUDDY_OSRA` 指定路径。详见 [docs/OSRA.md](docs/OSRA.md)。

### 可选：路线引擎数据

完整路线补全 / 章节引擎依赖 `SimpRetro4Learn`。由于上游仓库当前未附许可证，本仓库不直接分发其代码与数据；可自行从上游获取并放到仓库根目录：

```powershell
git clone https://github.com/wzhstat/SimpRetro4Learn.git SimpRetro4Learn
```

上游：<https://github.com/wzhstat/SimpRetro4Learn>

### 构建桌面端

见 `desktop-src/` 与 `desktop-src/build.ps1`；需要 .NET Framework / csc 与 WebView2 SDK。便携版发布包见 [GitHub Releases](https://github.com/Li2SnO3/OrgChemBuddy/releases)，运行环境不要求用户安装 Python。

## Android 手机端

`android/` 是把 OrgChemBuddy 装进 Android 的 **WebView 客户端**，不是离线单机版：路线生成、机理匹配和条件表仍由 FastAPI 后端提供。

1. 电脑上运行根目录的 `启动手机服务.cmd`（让后端监听局域网 `0.0.0.0:8000`）；
2. 手机和电脑连接同一 Wi-Fi，在 APK 中填写 `http://<电脑IPv4>:8000`；
3. 也可以填写已部署的公网 HTTPS 后端地址。

APK 由 GitHub Actions 云端构建，签名 Secrets 保存在仓库设置中；最新包见 [Android Release](https://github.com/Li2SnO3/OrgChemBuddy/releases)。详见 `mobile/README.md`。需要独立离线版时，必须重写 Python 后端，不能直接套用纯 H5 的打包流程。

## AI 使用边界

- AI 只给出路线候选、机理关键词和文字草稿；**不替代教师审核**。
- 结构式识别使用本地 OSRA 1.4.0，绝不上传第三方；20 张已知答案合成图仅 14 张完全正确，**必须对照原图确认原子、键级、立体化学**，只有人工点「确认插入」才会进入输入框。
- 结构式由绘图引擎生成，机理图来自自建图库，条件表来自规则库；没有匹配结果时明确显示“未匹配”。
- **不预测产率**，不给出实验安全许可；高危实验必须由教师按实验室规范审核。
- 实验预习报告底部固定标注 AI 生成声明。
- 详细说明见 docs/首次使用说明.txt。

## 数据与隐私

- API Key、历史记录、缓存均保存在本机用户目录，不随仓库提交。
- 仓库不包含真实学生个人信息、未公开实验数据或比赛评审材料。
- 机理图库用于非商业教学演示；其版权与授权见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。若你是版权方并希望调整，请开 Issue。


## 许可证

代码采用 **MIT License**（见 [LICENSE](LICENSE)）；第三方素材与组件见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。代码版权归 OCB 团队所有；`SimpRetro4Learn`、`pypdf`、RDKit 等第三方组件遵循各自许可证。

## 致谢

- 北京大学 Retro-Learn / SimpRetro4Learn 团队的开源工作
- RDKit、pypdf、FastAPI、WebView2
- KingDraw 提供的化学结构式绘制工具（机理图的结构式主要由 KingDraw 绘制）
