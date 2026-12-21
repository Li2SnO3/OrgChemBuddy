# OrgChemBuddy

> 有机化学路线设计与反应机理分析工具  
> 首届上海市大学生化学实验创新设计大赛 · “AI+”化学实验赛道 · 决赛作品  
> Nano-Dragon & OrgMolecule · OCB Team

OrgChemBuddy 的核心是 **「路线 → 反应机理」**：输入一条合成路线，程序逐步解析底物和产物，匹配机理图库，并给出每一步的反应类型、关键词、机理图和**匹配来源、证据等级与未验证标记**。

v3.1.0 起，前端把原来的两个入口整理成 **「快速设计」** 和 **「深度设计」**，结果以对话形式展示，可以直接继续追问。它不是替学生做实验的黑盒，而是把路线拆成可检查的步骤：每一步为什么这样反应、对应哪张机理图、匹配是否可靠，都能在界面上看到。

可信度规范 v0.1 起，`/api/mechanism/match-route`、`/api/mechanism/quick-design`、`/api/mechanism/conditions` 等响应新增 `credibility` 块（详见下文「可信度与来源」）；条件表与快速设计响应还带顶层 `safety_notice`。`confidence` 只是定性标签，不是概率。

---

## 当前版本

**v3.1.0（2026-12-01）· 决赛版**

### v3.1.0 · 决赛版

- 前端两个主按钮改为 **「快速设计」** 和 **「深度设计」**：
  - **快速设计**：AI 直接按目标/原料设计一条路线，再逐步匹配机理；输入里已经含 `→` / `>>` 时，直接按现有路线做机理匹配；
  - **深度设计**：在给定“起点 + 目标”后，用 Retro-Learn 逆合成引擎/大模型补全 2–5 步路线，再做机理匹配；适合只知道原料和目标、没有中间步骤的情况。
- 结果改为对话式展示：路线图、每步机理卡片、实验条件表依次出现在对话气泡中，可以继续追问“第 2 步为什么用这个条件”“还有别的路线吗”等问题。
- 新增「＋ 新对话」和「最近匹配」历史；历史只显示「底物 → 目标分子」，悬停看完整路线，支持单条删除。
- 实验条件参数表精简：去掉「后处理」和「表征」两列，保留步、反应类型、溶剂、温度、时间；不再显示学时/实验次数。
- 修复条件表所有步骤都套用同一默认溶剂/温度的问题：按中文反应类型匹配不同经验条件。
- 实验报告路线来源统一显示为 `Simp4Retro+OCB`；第四部分改为「注意事项」，思考题去掉括号内目的说明。
- 实验报告章节顺序改为：目的 → 原理 → 试剂仪器 → 实验步骤 → 注意事项，并删除思考题。
- 实验目的按实际路线步数和反应类型动态生成，不再所有报告同一套模板。
- 实验步骤中的「目标产物」改为「底物 → 产物」反应式，箭头标注条件与反应类型。
- 条件参数表与报告反应式增加相关试剂名（如 KMnO4、Fe/盐酸、浓硫酸-浓硝酸混酸）。
- 硝基还原机理图中的「硝基还原成氨基」替换为 Béchamp 还原（Fe/HCl）完整机理。
- 前端视觉回归初赛前版本：深蓝渐变顶栏、大标题、卡片式输入区与空状态引导。
- 恢复输入框 SMILES 红色波浪线：画结构/输入 SMILES 后点击可预览结构式，Esc 或点输入框关闭。
- 基础能力保持不变：168 张机理图、结构式渲染、条件参数表、实验预习报告、机理图内嵌预览、API Key 本地保存。

---

## 快速开始

### 1. 运行

1. 解压整个 `OrgChemBuddy` 文件夹；
2. 双击 `OrgChemBuddy.exe`；
3. 首次打开点右上角 **⚙ 设置**，填写自己的 API Key（DeepSeek 官方 / 火山方舟 / 自定义 OpenAI 兼容接口），保存后立即生效。

API Key 保存在：

```text
%LOCALAPPDATA%\OrgChemBuddy\settings.json
```

不在程序文件夹里，也不会打进分发压缩包。

### 2. 三种常用输入方式

**① 只知道目标或原料目标 → 快速设计**

```text
以苯甲醛和乙酸酐为原料，合成肉桂酸
```

**② 只知道起点和目标 → 深度设计**

```text
以苯乙烯和乙酸酐为起点，合成肉桂酸
```

深度设计会先补全中间步骤，再逐步骤匹配机理。

**③ 已经有路线 → 直接匹配**

```text
苯 → 硝基苯 → 苯胺
```

输入含 `→` 或 `>>` 的路线后点「快速设计」，程序会直接按这条路线做机理匹配，不会再改路线。

### 3. 看结果

每一步会显示：

```text
反应类型 | 机理关键词 | 机理图 | 匹配来源与规则分档
```

- 有对应机理图：点击图片在页面内弹窗查看，`×` / `Esc` / 点背景关闭；
- 每张机理卡标注匹配语境：`本地匹配 · 中（规则分 12，非概率）` 或 `AI 自选 · 未复核`。规则分是匹配强度分档（`高/中/参考`），不是概率，也不是证据等级；
- 没有对应图：显示“暂无匹配结果：本次未找到可确认的机理图（可能原因：图库未收录 / 模型未选中 / 本地匹配未命中）；这不等于该反应没有机理。”，不硬配；
- 每次结果上方显示可信度面板：证据等级、定性可信度与理由、来源列表、未匹配/未复核等 flags、未验证项与局限，以及（快速设计时）顶部 `safety_notice`；
- 结果下方会生成实验条件参数表（规则建议 · 待教师确认，显著位置显示 `safety_notice`，不是可直接照做的实验 SOP）；
- 条件表下方可以「📄 生成实验报告」，报告支持打印/导出 PDF。

### 4. 继续追问

结果出来后可以直接在输入框继续问，例如：

```text
第 2 步为什么用这个条件？
有没有别的路线？
解释一下这一步的机理。
```

---

## 两个设计模式的区别

| | 快速设计 | 深度设计 |
|---|---|---|
| 适合输入 | 目标、原料+目标、已有路线 | 起点 + 目标，缺少中间体 |
| 路线来源 | AI 直接设计 | Retro-Learn 逆合成引擎/大模型补全 |
| 是否改路线 | 含箭头的输入不改，直接匹配 | 会补全 2–5 步中间路线 |
| 主要用途 | 快速拿到一条可讨论的路线 | 从原料和目标出发做较完整的路线推演 |
| 后续 | 可继续追问、换路线、生成条件表和报告 | 同左 |

两种模式最终都会进入同一套机理匹配流程。

---

## 机理图库

当前作品内置 **168 张**机理图，按官能团分类，覆盖：

- 烷烃与环烷烃
- 烯烃与二烯烃
- 炔烃
- 芳香烃
- 卤代烃
- 醇 / 酚 / 醚
- 醛 / 酮
- 羧酸及其衍生物
- 含氮化合物
- 含硫化合物
- 有机金属试剂

代表性条目包括：

- 烷烃自由基卤代（链引发 / 链转移 / 链终止）
- 氯化 / 溴化选择性
- 臭氧解（Criegee 机理）
- 格氏试剂制备
- Hofmann 消除
- Perkin 反应
- Knoevenagel 反应
- 硝化、EAS、硝基还原、羟醛缩合等
- 第8章 KingDraw 最终版（2026-12 新增 13 条，编号 77–89）：酸催化水合、卤代醇、顺式双羟基化、KMnO4 氧化断裂、Lindlar/Na-液氨选择性还原、乙炔二聚/三聚、烯丙位卤化、炔烃 HCN 加成、端炔银/铜盐鉴别、炔钠 SN2、端炔+甲醛制炔丙醇、邻二卤代烷制炔
- 第25章 醛和酮 KingDraw（2026-12 新增 9 条，编号 90–98）：HCN 加成/氰醇、亚硫酸氢钠加成、含氮亲核试剂缩合、Beckmann 重排、频哪醇偶联、酮-烯醇互变异构、α-卤化、卤仿反应、Baeyer–Villiger 氧化
- 第28章 胺类 KingDraw（2026-12 新增 12 条，编号 99–110）：Gabriel 合成、胺烃基化、酰胺/腈还原、还原胺化、Leuckart/Eschweiler–Clarke、Curtius 重排、Schmidt 重排、Hinsberg 反应、伯胺重氮化、N-亚硝化、重氮盐取代、偶氮偶联；同时翻新旧图 20/58/71
- 第26章 羧酸 KingDraw（2026-12 新增 10 条，编号 111–120）：羧酸制备（氧化/水解/腈水解）、RMgX+CO2、HVZ α-H卤化、Kolbe 电解、Hunsdiecker、Kochi、二元酸受热、卤代酸反应、羟基酸受热、Reformatsky；并翻新旧图 07/55/64/72
- 第11章 醇·酚·醚（2026-12 新增 11 条，编号 121–131；并翻新旧图 16 张）：酚的芳环亲电取代/Friedel–Crafts、Reimer–Tiemann、Kolbe–Schmitt、酚氧化、Williamson、醚 HI 断裂/过氧化物、环氧化物酸/碱开环、FeCl₃ 显色
- 第27章 羧酸衍生物（2026-12 新增 5 条，编号 132–136；并翻新旧图 7 张）：亲核酰基取代通式、反应活性顺序、Dieckmann 缩合、Grignard/RLi → 酮 → 叔醇、酯交换
- 第10章 芳香烃（2026-12 新增 6 条，编号 137–142；并翻新旧图 10 张）：苯磺化、苯卤代、Friedel–Crafts 烷基化、萘亲电取代、萘氧化还原、苯环加成氧化
- 剩余缺口补齐（2026-12 新增 26 条，编号 143–168）：第8章炔烃硼氢化、硫酸间接水合、乙烯基醚、烯烃加聚、乙炔制法、制法汇总；第25章 Tollens–Fehling、催化加氢、酮强氧化、端炔加成；第11章醇钠、分子间成醚、酚酸性、酚成醚成酯、环氧化物制备；第10章 Haworth、萘FC酰化、蒽氧化；第26章羧酸盐成酯、β-卤代酸、α-/β-羟基酸、γ-内酯；第7章气相硝化磺化；第27章酯制备汇总；第28章胺酰基化
- 旧图统一模板翻新（2026-12）：第7章 3 张、醛酮旧 11 张、第28章相关旧图 3 张、第26章旧 4 张、第11章旧 16 张、第27章旧 7 张、第10章旧 10 张、含硫旧 1 张、有机金属旧 3 张

图库没有覆盖、模型没有选中或本地匹配没有命中的步骤，程序会显示“暂无匹配结果”，不会用无关图硬配；这不等于该反应没有机理。168 条条目均未逐条标注教材出处，只能作为「自建图库」级来源，不是教材原文。

---

## 实验条件参数表与实验报告

### 实验条件参数表

匹配完成后自动生成，列为：

```text
步 | 反应类型 | 试剂 | 溶剂 | 温度 | 时间
```

说明：

- 不再显示「后处理」「表征」两列；
- 不显示学时/实验次数；
- 条件为规则建议值（`credibility.evidence_level = "rule"`），需教师按实际情况审核，**不是可直接照做的实验 SOP**；
- 溶剂、温度等来自反应类型经验表（`_profile_for` / `_PROFILE_REAGENTS`），不是文献实测值；
- 响应顶层带 `safety_notice`，`credibility.flags` 含 `rule_only`、`not_sop`、`no_safety_screening`；输入 `steps[].conditions` 非空时另加 `input_conditions_unverified`；
- 未做试剂危害筛查，不预测产率；表上方的 `safety_notice` 必须在页面上显著可见（不是一行小字脚注）。

### 实验预习报告

条件表下方点「📄 生成实验报告」：

- 报告在页面内弹窗预览，右上角关闭 / 打印；
- 目标分子、每步产物、试剂表都用**结构式**显示，不显示 SMILES 文本；
- 不包含错误的教材章节/页码定位；
- 不估算学时；
- 可打印或导出 PDF，使用前需教师审核。

---

## 可信度与来源（可信度规范 v0.1）

### `credibility` 块

成功的 `/api/mechanism/match-route`、`/api/mechanism/quick-design`、`/api/mechanism/conditions`（以及 follow-up、complete、lab-manual 等增量响应）顶层带 `credibility`：

| 字段 | 说明 |
|---|---|
| `spec_version` | 固定 `"0.1"` |
| `evidence_level` | `textbook` / `mechanism_library` / `rule` / `llm_inference` / `missing` 五值之一；忽略 `missing` 占位后取最弱来源聚合 |
| `evidence_label` | 对应的中文标签：教材 / 自建图库 / 规则 / 模型推测 / 暂无来源 |
| `confidence` | 只能为 `高` / `中` / `低` / `未评级`，是**定性标签**，不是概率、不是百分比；v0.1 与证据等级绑定：textbook→高、mechanism_library→中、rule/llm_inference→低、missing→未评级 |
| `confidence_reason` | 一句话说明依据（如“本地规则匹配到自建图库条目 nitration（规则分 12，档位‘中’）”） |
| `sources` | 非空数组；每项 `source_type`、`title`、`locator`、`evidence_level`（= source_type）、可选 `note` |
| `unverified_claims` | 学生能读懂的未验证项（中文句子）；没有则 `[]`，含 LLM/规则内容时非空 |
| `flags` | 机器可读的小写 snake_case 标记，如 `llm_selected_mechanism`、`smiles_parse_failed`、`partial_match`、`not_sop` |
| `limitations` | 至少 1 条具体局限（来源等级 / 未验证项 / 不预测产率 / 不是 SOP 等） |

### 来源类型（`sources[].source_type` / `evidence_level`）

| 值 | 中文 | locator 规则 |
|---|---|---|
| `textbook` | 教材 | 仅真实可核对的教材出处（书名 + 版次 + 章节/页码）；v0.1 当前数据下不出现 |
| `mechanism_library` | 自建图库 | `mechanism_library/index.json#items[id=<真实 id>]`，`title` 逐字等于 index 条目的 `title`，`note` 写条目 `no`。168 条均无逐条一手出处 |
| `rule` | 规则 | `retro-agent/<file>.py#<symbol>`（如 `retro-agent/experiment_design.py#_profile_for`） |
| `llm_inference` | 模型推测 | `llm:<stage>`（如 `llm:quick_design.route_design`、`llm:_llm_parse`、`llm:quick_design.conditions`、`llm:_ai_mechanism_analysis.mechanism_ids`、`llm:answer_follow_up`） |
| `missing` | 暂无来源 | `title="暂无来源"`、`locator=""`、`note="no_match"` 等；没有来源时放这个占位 |

**不编造出处**：`sources` 不写书名、版次、页码、DOI、URL；`textbook` 来源为 0（当前没有可核对的逐条教材出处）。`textbook_ref` / `local_textbook_ref` 只是章节级指引，不当作已核实来源。

### `mechanisms[].match_source`

- `local_rule`：本地 `match_step()` 命中（关键词/官能团/反应类型规则）；`score` 为整数规则分，`confidence` 沿用 `高/中/参考`（规则匹配强度，不是证据等级）；
- `local_fallback`：LLM 未选中（或选中后被过滤）时由本地规则回退命中；
- `llm_selected`：LLM 从图库目录挑选的 id。**统一 `score: null`、`confidence: "未复核"`**，不再给「高」。

### 安全提示 `safety_notice`

`/api/mechanism/conditions` 与 `/api/mechanism/quick-design` 成功响应顶层带 `safety_notice`，含义：

> ⚠️ 条件为规则建议或模型生成，仅供学习参考，不是可直接照做的实验 SOP；须经任课教师审核，并核对教材、试剂安全数据（SDS）与实验室条件后方可安排实验。系统不预测产率，未做试剂危害筛查。

`credibility.flags` 必须含 `not_sop`、`no_safety_screening`；条件表还含 `rule_only`。v0.1 未接入危害库，**未做试剂危害筛查**。

### 前端展示

- 页面常驻声明：「本页机理图与实验条件由自建图库、规则与 AI 生成，未经实验验证，需教师审核，不构成实验操作方案。」（`#credibility-disclaimer`）
- 每次结果：可信度面板显示证据等级、定性可信度 + 理由、来源（title + locator）、flags 徽章、`unverified_claims`、`limitations`（`.cred-panel` / `.cred-badge` / `.cred-sources` / `.cred-flags` / `.cred-unverified` / `.cred-limitations`）；
- 每张机理卡：`本地匹配 · 中（规则分 12，非概率）` 或 `AI 自选 · 未复核`（`.mech-source-chip`）；
- 条件表：标题「实验条件参数表（规则建议 · 待教师确认）」，表格上方显著位置显示 `safety_notice`（`.safety-notice`），并显示规则级 `credibility`；
- 追问回答：气泡下方固定标注「AI 生成 · 待核对」；若后端返回 `credibility` 同时渲染；
- 旧 `localStorage` 记录或旧版响应缺 `credibility` 时，页面降级显示「旧记录/旧版响应：没有可信度信息，建议重新匹配」，不抛异常。

### 缓存

匹配结果缓存命中时同样带完整 `credibility`（quick-design 还必须有 `safety_notice`）；旧缓存没有或不合法时按未命中重新计算，不把旧结果直接返回。

### v0.1 未做 / 已知局限

- 168 条图库条目没有逐条教材出处，证据等级只能到「自建图库」，不是教材结论；
- 反应类型 → 条件模板是规则，可能存在映射错配；不做产率预测，也未接入危害库筛查；
- quick-design 的路线与 SMILES 只做 RDKit 可解析性/可绘制性检查（`drawable`、`smiles_parse_failed`），未做原子守恒、终产物一致性、步骤衔接或名称↔结构核验；
- `flag` 与 `unverified_claims` 是提示，不是安全认证。

---

## 历史记录

左侧「最近匹配」：

- 显示「底物 → 目标分子」；
- 鼠标悬停显示完整路线；
- 点击载入并重新匹配；
- 悬停出现「×」，可删除单条；
- 「＋ 新对话」清空当前对话，开始新一轮。

历史保存在本机匹配缓存中，点「清缓存」会同时清空历史。

---

## 安全与数据

- API Key 在用户目录，不在程序目录；
- 分发压缩包不包含 `settings.json`、历史对话、`user_output` 或缓存；
- 旧版 `retro-agent/config/settings.json` 会在首次启动时自动迁移并删除；
- 报告文件生成在 `retro-agent/user_output/lab_manuals/`，不会打进安装包；
- 所有路线和条件均为计算辅助建议，未经实验验证，使用前须教师审核。

---

## 目录结构

```text
OrgChemBuddy/
├── OrgChemBuddy.exe      桌面入口（C# WinForms + WebView2）
├── runtime/                   内置 Python 运行时
├── retro-agent/               后端、静态页面、机理图库
│   ├── agent_api.py           FastAPI 入口
│   ├── mechanism_match_service.py  路线解析、快速设计、机理匹配
│   ├── mechanism_lib.py       机理图库检索
│   ├── mechanism_library/     168 张机理图与 index.json
│   ├── experiment_design.py   实验条件参数表
│   ├── lab_manual.py          实验预习报告
│   ├── static/                前端页面
│   └── user_output/           运行生成报告（不打包）
├── SimpRetro4Learn/           课程对齐模板库
├── desktop-src/               桌面端源码与编译脚本
├── VERSION.txt
├── README.md
└── 首次使用说明.txt
```

---

## 已知限制

1. **路线由 AI/引擎生成，不保证最优**：快速设计和深度设计的路线都需要教师或学生自己判断合理性。
2. **机理图库不是全集**：168 张图覆盖本科常见反应且未逐条标注教材出处（只能算「自建图库」级来源）；未匹配时显示“暂无匹配结果”，不代表该反应没有机理。
3. **条件表是规则建议**：溶剂/温度/时间不是文献值，不是可直接照做的实验 SOP；响应带 `safety_notice`，未做试剂危害筛查，须教师审核。
4. **SMILES 可能失败**：AI 给不出合法 SMILES 时，界面按名称显示并标记“结构不可绘制”。
5. **快速设计依赖模型输出**：需要配置可用的 OpenAI 兼容接口；模型返回异常时会提示换一种描述。
6. **可信度层是最小实现**：`confidence` 是定性标签（不是概率）；quick-design 的 SMILES 只做了 RDKit 解析检查，AI 自选机理一律标“未复核”，未做原子守恒/终产物一致性/步骤衔接验证。

---

## 版本记录（简）

- **v3.1.0**：决赛版；快速设计/深度设计双模式；对话式输出；76 张机理图库；条件参数表与实验预习报告；前端重做；返回状态修复。
- **v2.18.9**：快速设计/深度设计双模式；对话式结果与追问；条件表去掉后处理/表征；历史与报告体验整理。
- **v2.18.8**：76 张机理图；历史边栏；条件参数表；实验预习报告；API Key 迁移；报告结构式化。
- **v2.18.6**：路线 → 机理匹配主流程；机理匹配硬过滤；图片/PDF 路线导入。
- **v2.18.5**：从路线生成转向路线机理核对；retron/骨架策略；匹配缓存。

更早版本见 `VERSION.txt`。

---

## 团队与致谢

- OCB Team
- 队长：李阳熙；队友：王锦涛、刘越
- 指导教师：朱剑明
- 基于开源 Retro-Learn / SimpRetro4Learn 逆合成引擎与课程模板库
- 上游项目：<https://github.com/xiaolixl/OrgChemBuddy>  
  引擎与模板：<https://github.com/xiaolixl/Retro-Learn>
