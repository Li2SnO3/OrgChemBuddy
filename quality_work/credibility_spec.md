# OrgChemBuddy 可信度规范 v0.1

- **状态**：定稿，供 task-3（评测集/运行器）、task-4（最小实现）、task-5（独立复核）共同引用
- **日期**：2026-12-20
- **适用代码**：`github/OrgChemBuddy` v3.1.0，HEAD `564b6dd483fe1f93c4a751064f09e55482c264f3`
- **依据**：`quality_work/audit.md`（F01–F12，重点 F01–F08、F11）
- **产出范围**：只写本文件；不改生产代码、不调用付费 LLM、不新增外部依赖
- **规范性用语**：**必须（MUST）**、**应当（SHOULD）**、**可以（MAY）**。未标等级的条目按 SHOULD 理解；验收清单中明确标注 MUST/SHOULD。

---

## 0. 一页速览（只读这一段也能对齐）

1. **五种来源，一一对应证据等级**：`textbook`→教材、`mechanism_library`→自建图库、`rule`→规则、`llm_inference`→模型推测、`missing`→暂无来源。来源只能来自真实存在的图库条目（`mechanism_library/index.json`）、真实存在的规则代码位置或真实发生的 LLM 调用；**没有就写 `missing`，禁止编造书名、版次、页码、DOI、URL**。
2. **每个成功响应新增一个 `credibility` 对象**，最小必需字段：`evidence_level`、`confidence`、`confidence_reason`、`sources`（非空数组）、`unverified_claims`、`flags`、`limitations`（非空数组）；`spec_version`、`evidence_label` 推荐带上。
3. **`confidence` 只能是定性标签**（`高`/`中`/`低`/`未评级`），不写概率、不写百分比。v0.1 与证据等级绑定：textbook→高（当前数据下不应出现）、mechanism_library→中、rule/llm_inference→低、missing→未评级。既有 `mechanisms[].confidence`（高/中/参考）只是**本地规则匹配强度**，不是概率，也不是证据等级。
4. **LLM 自选的机理 id 不得再标「高」**：`mechanism_lib.by_ids()` 与所有 `match_source=="llm_selected"` 的条目必须写 `score: null`、`confidence: "未复核"`。本地 `match_step()` 命中的写 `match_source: "local_rule"`（回退命中写 `"local_fallback"`）。
5. **未匹配文案必须中性**：写「暂无匹配结果：本次未找到可确认的机理图（可能原因：图库未收录 / 模型未选中 / 本地匹配未命中）；这不等于该反应没有机理。」**禁止**再出现「机理库里没有对应」这类断言。
6. **条件表/实验设计必须带顶层 `safety_notice`（字符串）**：说明是规则建议或模型生成、**不是可直接照做的实验 SOP**、须教师审核；v0.1 未接入危害库时必须写明「未做试剂危害筛查」。同时 `credibility.flags` 带 `rule_only`、`not_sop`、`no_safety_screening`。
7. **前端不能只放一行免责声明**：页面常驻一条「未经实验验证 / 需教师审核」声明；每条结果按响应字段渲染证据等级徽章、来源列表（图库标题 + id）、未验证标记、局限；每张机理卡显示 `match_source`（本地匹配·规则分档 / AI 自选·未复核）；条件表上方显著位置显示 `safety_notice`。
8. **8 个 JSON 示例、18 个 flag 代码、31 条可测试验收项（AC）** 见 §9–§11；评测记录字段约定见 §10；版权规则见 §12。

---

## 1. 目的、范围与非目标

### 1.1 目的

学生现在看到的是一张机理图、一条路线和一张条件表；它们混着三种性质完全不同的东西：**自建图库条目**、**规则模板**、**模型推测**。本规范给出最小的一套字段、文案与验收标准，使：

- 实现者（task-4）知道最少要加什么字段、文案怎么写、哪些旧行为必须改；
- 评测构建者（task-3）知道断言什么、什么算「有来源」、什么算「编造」；
- 独立复核者（task-5）有一份不依赖实现者自述的 checklist。

### 1.2 非目标（v0.1 不做）

- 不修正机理图库的化学内容、不重写 `_PROFILE_REAGENTS` 的化学错误（audit F04/F09/F10 属后续任务）；本规范只要求把它们**如实标注为规则建议**。
- 不新增逐条教材出处、不接入教材库、不联网核验文献；当前图库条目只能标 `mechanism_library`（自建图库），不能标 `textbook`。
- 不要求修改 `lab_manual.py`、`experiment_design.py`、`match_cache.py`（task-4 文件范围之外）。可改的是 `agent_api.py`、`mechanism_match_service.py`、`mechanism_lib.py`、`static/mechanism_match.html`、`docs/README_APP.md`、新增 `quality_work/test_credibility.py`。
- 不增加新功能（不做新匹配算法、不做新 LLM 调用）；只做「标注、文案、最小校验、展示」。
- 不改变既有字段含义与响应结构（只做**增量**字段；`by_ids` 的 `confidence` / `score` 是在本规范下必须改的例外，见 §5.3）。

### 1.3 事实基线（2026-12-20 实测）

| 项 | 事实 | 对规范的影响 |
|---|---|---|
| 机理图库 | `retro-agent/mechanism_library/index.json`：`total=73`，11 个 `group_order` 类别；条目字段 `id,no,title,summary,keywords,functional_group,subgroup,reaction_type,related_groups,level,image` | 可用 `mechanism_library` 来源；**没有逐条 `source` 字段** |
| 图库文件级 source | 顶层 `"source": "MRC mechanism library + functional-group classification"` | 只能说明图库整体来源；**不能**当逐条引用 |
| 图库 `level` | 每条 `"level": "本科"` | 图库自填标签，**不是**教材级证据，不得据此升级证据等级 |
| 教材知识库 | `textbook_kb.py`：索引 `kb/index.pkl` 因版权不进分发包；本机当前是否建库不确定 | `textbook` 来源只在真实检索命中时可用；默认不出现 |
| `mechanisms[]` 既有字段 | `id,title,url,group,score,confidence`；`by_ids()` 当前无条件 `score:20, confidence:"高"` | 必须改：LLM 自选→未复核、score null |
| 条件表 | `experiment_design.build_experiment_design()` 返回 `{routes, available_hours, max_hours_per_session, lab_profile_used, note}`；行内含 `textbook_ref`、`local_textbook_ref` | 新增的 `credibility` / `safety_notice` 由 `agent_api.py` 包装层补（不改 `experiment_design.py`） |
| 缓存 | `match_cache` 按 路线+图库签名+LLM 签名+`PROMPT_VERSION` 存整份 result；旧缓存无 `credibility` | 缓存命中路径也必须返回 `credibility`；旧缓存缺字段时必须忽略/重算（见 AC-24） |
| 可用测试运行时 | `C:\Users\李阳熙\Desktop\OrgChemBuddy-v3.1.0\OrgChemBuddy\runtime\python\python.exe`（Python 3.12.14）实测含 `fastapi 0.161.1`、`pydantic 2.14.1`、`rdkit 2026.09.1`、`httpx 0.28.1`、`TestClient`；系统 `python`（3.13.14）无 fastapi/pydantic，RDKit 只在审计临时目录 `%TEMP%\ocb_audit_deps` | 验收命令可用 runtime Python；测试不依赖网络 |

---

## 2. 设计原则

- **P1 真实来源原则**：`sources[]` 里每一项都必须能落到本项目真实存在的文件/条目/调用上。没有就写 `missing`。**禁止**生成看似专业的书名、版次、页码、DOI、URL、作者、年份。
- **P2 来源 ≠ 权威**：`自建图库` 不是 `教材`；`模型选了某个图库条目` 不是 `教材结论`；`规则模板` 不是 `文献值`。证据等级只表示「来源可核对程度」，不表示化学正确性（图库与规则同样可能错，见 audit F04/F09/F10）。
- **P3 有什么说什么**：未匹配、只命中部分、弱候选、AI 生成、名称↔结构未核、未做安全筛查——都必须用字段 + 文案说清楚，不能藏在脚注或只靠颜色。
- **P4 不伪造定量置信**：`confidence` 只用定性标签；既有 `score` 是规则分，不是概率；禁止 `%`、`0.x` 概率、`置信度 95%` 之类表述。
- **P5 安全优先**：条件表是「规则建议 / 待教师审核」，**不是可照做的 SOP**；`safety_notice` 必须显著可见；未做试剂危害筛查必须直说。
- **P6 最小侵入、向后兼容**：只加字段/加展示，不改旧字段语义（`by_ids` 的 confidence/score 除外）；旧前端字段、旧缓存、旧 localStorage 历史都不能让页面崩。

---

## 3. 证据等级（evidence_level）

### 3.1 枚举（唯一合法值）

| `evidence_level` | 中文标签 | 含义 | 典型来源 | v3.1.0 数据下可用？ |
|---|---|---|---|---|
| `textbook` | 教材 | 可核对的正式教材出处（书名 + 版次/章节/页码，可人工复核） | 本地 `textbook_kb.search()` 的真实命中（书名+页码）或教师书面提供的出处 | 默认不可用；不得凭空生成 |
| `mechanism_library` | 自建图库 | 项目自建 73 条机理图库条目；有 id/title/图，**无逐条一手出处** | `mechanism_library/index.json` item | 可用 |
| `rule` | 规则 | 确定性规则/模板/计算：反应类型→条件模板、关键词/官能团评分、RDKit 解析等 | 代码位置（`retro-agent/<file>.py#<symbol>`） | 可用 |
| `llm_inference` | 模型推测 | 大模型生成或选择的内容，未经文献/人工核对 | `llm:<stage>` | 可用，必须如实标注 |
| `missing` | 暂无来源 | 无匹配、无来源、或占位 | — | — |

**强度顺序（仅用于聚合）**：`textbook` > `mechanism_library` > `rule` > `llm_inference` > `missing`。再次强调：这是来源可核对程度，不是「哪个结论更可能对」。

### 3.2 响应级 `evidence_level` 的聚合规则（确定性）

```
NON_MISSING = [s for s in credibility.sources if s.evidence_level != "missing"]
if not NON_MISSING:  evidence_level = "missing"
else:                evidence_level = 其中最弱的一个（textbook > mechanism_library > rule > llm_inference）
```

- `missing` 只是占位，不把整体拖到 missing；**只有全部来源都是 missing（或 sources 只有 missing 占位）时整体才是 `missing`**。
- 只要主要结论含 LLM 生成/选择（哪怕同时展示了图库卡片），整体必须是 `llm_inference`：**图库条目的存在不能给 LLM 的路线/选图背书**。
- 常用情形的取值（实现照此填即可）：

| 情形 | `sources` 构成 | `evidence_level` | `confidence` |
|---|---|---|---|
| 本地 SMILES/名称解析 + 本地规则命中图库（无 LLM） | mechanism_library | `mechanism_library` | `中` |
| 中文名路线经 LLM 解析，再本地/LLM 匹配图库 | llm_inference + mechanism_library | `llm_inference` | `低` |
| quick-design（LLM 路线；可能带图库卡片） | llm_inference (+mechanism_library) | `llm_inference` | `低` |
| 条件表（纯规则，输入无 conditions 文本） | rule | `rule` | `低` |
| 条件表但输入 steps 带 conditions 文本 | rule | `rule`（并加 flag `input_conditions_unverified`） | `低` |
| 无匹配 | missing 占位 | `missing` | `未评级` |
| 部分匹配（本地命中 1 步、另 1 步无） | mechanism_library + missing | `mechanism_library`（+flags `partial_match`） | `中` |
| 真实教材命中且无未验证内容 | textbook | `textbook` | `高`（当前数据下不应出现） |

### 3.3 `confidence`（仅定性）

| 值 | 何时用 | `confidence_reason` 示例 |
|---|---|---|
| `高` | **仅当**主要结论有可核对的 `textbook` 来源且无未验证内容 | 「有可核对的教材出处（书名/版次/页码），且无模型推测内容。」 |
| `中` | 主要结论由本地规则命中 `mechanism_library`；无 LLM、无关键缺源 | 「本地规则命中自建图库 nitration（规则分 12，档位中）；图库条目无逐条教材出处，故为定性『中』。」 |
| `低` | 含 `llm_inference` 内容，或仅有 `rule` 建议 | 「路线与选图含 LLM 输出，未核对，故为定性『低』。」 |
| `未评级` | `evidence_level == "missing"` 或无来源 | 「本次未匹配到可确认来源，无法评级（不是概率）。」 |

- `confidence` **必须**是以上四个字符串之一；不得是数字、小数、百分比或「95%」「0.8」。
- v0.1 与 `evidence_level` 绑定：textbook→高、mechanism_library→中、rule/llm_inference→低、missing→未评级。实现可以为保守整体下调一档（如 mechanism_library→低），**不得上调**。
- `confidence_reason` 必须非空、一句话说明依据（可含「规则分 12」这类事实数字，但不得把它写成概率）。
- **`mechanisms[].confidence` 是另一个字段**：本地匹配沿用旧值 `高/中/参考`（只是规则匹配强度分档），LLM 自选必须 `未复核`。前端展示时必须带 `match_source` 语境（「本地匹配 · 中（规则分）」或「AI 自选 · 未复核」），不得单独显示裸的「置信度：高」。

---

## 4. `sources[]` 规范

### 4.1 条目结构

```json
{
  "source_type": "mechanism_library | rule | llm_inference | missing | textbook",
  "title": "非空字符串",
  "locator": "可核对的位置字符串（missing 时为空串）",
  "evidence_level": "textbook | mechanism_library | rule | llm_inference | missing",
  "note": "可选；≤ 120 字；说明 no/类别/局限等"
}
```

- 四个键 `source_type`、`title`、`locator`、`evidence_level` **必须**存在；`note` **可以**有。
- **`evidence_level` 必须等于 `source_type`**（1:1 映射，不允许 `source_type=mechanism_library` 却 `evidence_level=textbook`）。
- `sources` 是**内容出处**，不是推理过程日志。规则匹配本身的打分过程写在 `confidence_reason`/`flags`，**不要**为此额外塞一条 `rule` 来源（否则本地命中图库会被整体压成 `rule`）。`rule` 来源只用于「结论本身由规则表给出」（如条件表）。
- 同一 `(source_type, locator, title)` 只保留一条；顺序建议按证据等级从强到弱。
- `sources` 必须非空：没有来源时放一条 `missing` 占位（见 4.2）。

### 4.2 五种 `source_type` 的构造规则

#### A. `mechanism_library`（自建图库条目）

- 触发：响应展示/引用了 `mechanism_library/index.json` 中真实存在的条目（`mechanisms[].id`）。
- `title`：**逐字等于**该 item 的 `title`。
- `locator`：`mechanism_library/index.json#items[id=<id>]`，`<id>` 逐字取 item 的 `id`（**许多 id 含中文/连字符，如 `环烷烃开环反应`、`hofmann-降级-酰胺-伯胺`、`birch-还原-以苯甲醚为例`，不要转写、不要编造**）。
- `evidence_level`：`mechanism_library`。
- `note` 建议：`自建图库条目 no=<no>；该条目无逐条一手出处`（如 `no=15`；不要写页码）。
- 校验正则：`^mechanism_library/index\.json#items\[id=([^\[\]]+)\]$`；捕获到的 id 必须在 index 的 items 里存在，且 title 一致（AC-03）。

#### B. `rule`（规则）

- 触发：结论由规则表给出，如条件表（`_profile_for` / `_PROFILE_REAGENTS`）、试剂危害关键词规则等。
- `title`：规则名称，如 `条件表规则模板（_profile_for / _PROFILE_REAGENTS）`。
- `locator`：`retro-agent/<file>.py#<symbol>`，如 `retro-agent/experiment_design.py#_profile_for`；只允许指向仓库内真实存在的文件/符号。细项（profile key 等）放 `note`，不要塞进 locator 路径。
- `evidence_level`：`rule`。
- 不得把规则命名成教材/文献结论；不得给页码/URL/DOI。

#### C. `llm_inference`（模型推测）

- 触发：字段/结论由 LLM 生成或选择：`quick_design` 的路线/名称/SMILES/条件；`_llm_parse` 的步骤解析；`_ai_mechanism_analysis` 的 `mechanism_ids`；`answer_follow_up` 的回答。
- `title`：如 `AI 快速设计（LLM，路线/名称/SMILES）`、`AI 路线解析（LLM）`、`AI 自选机理（LLM，从图库目录挑选 id）`、`AI 追问回答（LLM）`、`AI 条件建议（LLM）`。
- `locator`：`llm:<stage>`，只允许指向 `mechanism_match_service.py` 中真实存在的阶段，v0.1 建议用：
  - `llm:quick_design.route_design`（quick-design 设计路线）
  - `llm:quick_design.conditions`（quick-design 条件文本）
  - `llm:_llm_parse`（路线文字解析）
  - `llm:_ai_mechanism_analysis.mechanism_ids`（LLM 选机理 id）
  - `llm:answer_follow_up`（追问回答）
  - 需要新增时必须以 `llm:` 开头并对应真实函数名，不得写外部 URL。
- `evidence_level`：`llm_inference`。
- 既然图库卡片是真实的，那卡片本身的来源仍可另列一条 `mechanism_library`；但选图这个动作是 `llm_inference`，整体按 §3.2 聚合为 `llm_inference`。

#### D. `missing`（暂无来源）

- 触发：未匹配；某步骤/字段无来源；需要占位。
- `title`：固定 `暂无来源`。
- `locator`：**空字符串 `""`**。
- `evidence_level`：`missing`。
- `note` 建议填原因代码：`no_match` / `not_provided` / `unverified`。
- 当 `sources` 只含 missing 占位 → 响应 `evidence_level="missing"`、`confidence="未评级"`、flags 至少含 `no_match`（若为未匹配）与 `no_source`。

#### E. `textbook`（教材）

- 只有拿到**可核对**的真实教材出处时才可用：来自本机 `textbook_kb.search()` 的真实命中（其 `title`、`page` 必须逐字使用），或教师明确提供并有记录的书名/版次/章节/页码。
- `title`：书名 + 版次（如实）；`locator`：至少包含书名/版次 + 章节或页码，可人工复核。
- `evidence_level`：`textbook`。
- **v0.1 不要求实现 `textbook` 来源；当前 73 条图库条目全部没有逐条出处，所以任何从图库卡片生成的 `sources` 都不得标 `textbook`，不得写页码或书名。**
- 现有 `textbook_ref` / `local_textbook_ref` 两个字段里的字符串（如「第 5 章…；本教材未检索到对应实验页，请教师补充页码」「《有机化学》 第5章（页码待与本校教材核对）」）**只是章节级指引、不是已核实出处**：不得据此生成 `textbook` 来源；可以在 `limitations` 里说明「textbook_ref 为章节指引、页码待核对」。

### 4.3 严禁事项（出现即验收失败）

1. 为图库条目编造书名、作者、版次、页码、ISBN、DOI、URL（包括看似合理的示例）；`sources` 中不得出现 `http(s)://`、`doi`、`《…》`、`第 N 页` 除非 `source_type=="textbook"` 且真实可核对（v0.1 预期为 0 条）。
2. 把 `mechanism_library` 说成「教材」「教材原文」「教材结论」「已验证」；把 `level: "本科"` 当教材依据。
3. 把 `llm_inference` 的来源 title 写成文献/教材；把 `score`、`confidence` 写成概率/百分比。
4. 未匹配时给 `sources` 编一个「相关文献/参考书」撑场面；未匹配的正确做法是 `missing` 占位 + 中性文案。
5. 把 `rule` 条件模板写成「推荐试剂 / 标准条件 / 文献值 / 可直接操作」。
6. 复制 `source` 顶层的一句话当作每条图库条目的逐条出处（只能放 `note` 作为文件级说明）。

---

## 5. `credibility` block 规范

### 5.1 最小字段（必须是这个形状）

任何 `ok: true` 的机制/路线/条件/追问响应，**顶层**必须有一个 `credibility` 对象：

```jsonc
"credibility": {
  "spec_version": "0.1",
  "evidence_level": "llm_inference",
  "evidence_label": "模型推测",
  "confidence": "低",
  "confidence_reason": "含 LLM 生成的路线与选图，未核对，故为定性『低』。",
  "sources": [ /* ≥1；无来源时放 missing 占位 */ ],
  "unverified_claims": [ /* 字符串数组，可为 [] */ ],
  "flags": [ /* 字符串代码数组，可为 [] */ ],
  "limitations": [ /* 非空字符串数组 */ ]
}
```

| 字段 | 类型 | 要求 | 说明 |
|---|---|---|---|
| `evidence_level` | string enum | **MUST** | §3 五值之一；按 §3.2 聚合 |
| `confidence` | string enum | **MUST** | `高`/`中`/`低`/`未评级`；仅定性 |
| `confidence_reason` | string | **MUST** | 非空；一句话说明依据；不得含概率表述 |
| `sources` | array<Source> | **MUST** | 非空；每项符合 §4.1；无来源放 missing 占位 |
| `unverified_claims` | array<string> | **MUST** | 未验证结论的中文说明；确实没有时 `[]`；含 LLM/规则未验证内容时必须非空 |
| `flags` | array<string> | **MUST** | 来自 §5.2 词表；去重；无则 `[]` |
| `limitations` | array<string> | **MUST** | 至少 1 条、具体（来源等级局限 / 未验证项 / 不预测产率 / 不是 SOP 等），不能只写空泛「仅供参考」 |
| `spec_version` | string | SHOULD | 固定 `"0.1"` |
| `evidence_label` | string | SHOULD | `evidence_level` 的中文标签（教材/自建图库/规则/模型推测/暂无来源），便于前端直接显示 |

> 错误响应（`ok: false`）可以没有 `credibility`；但只要 `ok: true` 且有 steps/design/answer，就必须有。`safety_notice` 是**顶层另一个字段**（§6），不在 `credibility` 内重复。

### 5.2 `flags` 词表（机器可读）

| flag | 含义 | 必须出现的条件（v0.1） |
|---|---|---|
| `no_match` | 所有步骤均未匹配到机理图 | `steps[].mechanisms` 全部为空（或没有任何 step 有 mechanism） |
| `partial_match` | 部分步骤有候选、部分步骤没有 | `0 < 有候选的步数 < 总步数`（此时代码**不**同时写 `no_match`） |
| `weak_match` | 展示了弱候选 | 任一展示的 mechanism `confidence == "参考"` 或本地 `score < 10` |
| `llm_parsed_route` | 路线由 `_llm_parse` 解析 | 走 `_llm_parse` 分支的 match-route / complete |
| `llm_designed_route` | 路线由 quick-design 的 LLM 设计 | `quick_design` 响应恒有 |
| `llm_selected_mechanism` | 响应含 LLM 自选的机理条目 | 任一 mechanism `match_source == "llm_selected"` |
| `llm_generated_conditions` | 响应含 LLM 给出的条件文本 | quick-design 且任一步 `conditions` 非空 |
| `llm_generated_answer` | 追问回答由 LLM 生成 | `/api/mechanism/follow-up` 成功响应 |
| `unverified_route` | 路线未做原子守恒 / 终产物一致性 / 步骤衔接等校验 | `quick_design` 恒有；LLM 解析/补全路线应当有 |
| `smiles_unverified` | LLM 给出的 SMILES 仅经 RDKit 解析/规范化，化学正确性与名称对应未核 | 响应含 LLM 给出的 SMILES |
| `smiles_parse_failed` | 任一 SMILES 无法被 RDKit 解析 | 任一 `drawable==false` 或 `_match_parsed` 丢弃/拒绝非法 SMILES |
| `input_conditions_unverified` | conditions 接口收到的 `steps[].conditions` 非空、未经核对 | `/api/mechanism/conditions` 输入含非空 conditions 时 |
| `rule_only` | 主要结论仅来自规则建议 | `/api/mechanism/conditions` 响应恒有 |
| `not_sop` | 条件/实验建议不是可照做的 SOP | conditions、quick-design 响应恒有 |
| `no_safety_screening` | 未做试剂危害筛查 | conditions、quick-design 响应恒有（v0.1 未接入危害库） |
| `library_no_primary_source` | 使用了没有逐条一手出处的自建图库条目 | 任一 `sources` 含 `mechanism_library` |
| `no_source` | 响应含 missing 占位 | 任一 `sources` 的 `source_type == "missing"` |
| `local_fallback` | LLM 没选中后由本地 `match_step()` 回退命中（audit F02 建议） | 实现回退时使用（SHOULD） |

- 代码必须全部小写 snake_case；不要自造近义新词（可以在本表基础上**追加**，但不得改义）。
- 前端可以把它映射成中文徽章（例如 `llm_selected_mechanism`→「AI 自选 · 未复核」），但 `credibility.flags` 本身保持代码。

### 5.3 `mechanisms[]` 的最小新增字段：`match_source`

每个 `mechanisms[]` 条目（match-route 与 quick-design）**必须**带：

| 字段 | 值 | 条件 |
|---|---|---|
| `match_source` | `"local_rule"` | 本地 `mechanism_lib.match_step()` 命中（关键词/官能团/模板/δ 规则） |
| | `"local_fallback"` | LLM 未选中（空/全被过滤）后，回退 `match_step()` 命中（audit F02，SHOULD） |
| | `"llm_selected"` | LLM 返回的 `mechanism_ids` 经 `by_ids()` 选中 |
| `score` | 本地命中：整数规则分（沿用旧值）。LLM 自选：**`null`** | — |
| `confidence` | 本地命中：`高`/`中`/`参考`（沿用旧阈值）；LLM 自选：**`未复核`** | — |

- 既有 `id,title,url,group` 不变。
- **`by_ids()` 必须改为**：返回条目带 `"match_source": "llm_selected"`, `"score": null`, `"confidence": "未复核"`。这是本规范对旧字段语义的唯一强制改动（audit F01：不能让模型给自己打 20 分「高」）。
- `_match_parsed` 里当前会按 `score` 重算 `confidence`；实现者要注意：**`match_source=="llm_selected"` 时不得重算成「高/中/参考」，直接保持 `未复核` + `score: null`**；本地 `match_step` 出来的条目在过滤前先打 `match_source:"local_rule"`。
- 不要求 `mechanisms[]` 内嵌 `sources`；响应级 `credibility.sources` 已覆盖。可以另加 `unverified: true`，但非必需。
- 排序：仍按既有顺序（最多 2 个）；LLM 自选被过滤为空且本地能命中时 SHOULD 回退；本地也为空 → `mechanisms: []`（走 §7 未匹配文案）。

### 5.4 各端点的填充责任

| 端点（task-4 范围内） | 必须新增的顶层字段 | `credibility.evidence_level` | 关键 flags | 备注 |
|---|---|---|---|---|
| `POST /api/mechanism/match-route` | `credibility` | 本地解析+本地命中→`mechanism_library`；经 `_llm_parse` 或含 `llm_selected`→`llm_inference`；无命中→`missing` | 见 §5.2 / §9 示例 | `steps[].mechanisms[]` 加 `match_source`；`by_ids` 改动生效；空 `mechanism_ids` 时 SHOULD 回退本地（F02） |
| `POST /api/mechanism/quick-design` | `credibility`、`safety_notice` | `llm_inference` | `llm_designed_route`, `unverified_route`, `llm_selected_mechanism`(如有), `smiles_unverified`, `smiles_parse_failed`(如有), `llm_generated_conditions`(如有), `not_sop`, `no_safety_screening`, `library_no_primary_source`(如有), `no_match`/`partial_match`(按需), `weak_match`(如有) | 每步 mechanisms 全部 `llm_selected`/`未复核`/`score:null`；不可解析的 SMILES 该步 `drawable:false` |
| `POST /api/mechanism/conditions` | `credibility`、`safety_notice` | `rule`（无论输入是否带 conditions 文本） | `rule_only`, `not_sop`, `no_safety_screening`, `input_conditions_unverified`(输入含 conditions 文本时) | 由 `agent_api.py` 包装层补；不改 `experiment_design.py`；`design.note` 保留原样 |
| `POST /api/mechanism/follow-up`（SHOULD） | `credibility` | `llm_inference` | `llm_generated_answer` | 前端至少给 AI 气泡加「AI 生成 · 待核对」 |
| `POST /api/route/complete`（SHOULD） | `credibility` | 有 llm → `llm_inference`，否则 `mechanism_library`/`missing` | 同 match-route + `unverified_route`（llm 路线） | 不做硬门槛 |
| `POST /api/mechanism/lab-manual`（SHOULD） | JSON 响应可加 `safety_notice` | — | — | `lab_manual.py` 不在 task-4 文件范围，报告 HTML 文案 v0.1 不强求；响应里带 `safety_notice` 与 `credibility` 可作为加分项 |
| `GET /api/mechanism/library`（MAY） | 可给每条加文件级 `source_note` | — | — | 非必需 |

> 上表括号里写 SHOULD 的端点不计入 v0.1 的 MUST 通过门槛（task-5 记录即可）；MUST 的是前三行（match-route / quick-design / conditions）+ 前端 + 测试。

### 5.5 缓存与旧数据

- `match_cache` 存整份响应（`analyze_route`、`quick_design` 两处）。旧缓存没有 `credibility`：服务层命中缓存后**必须**检查 `credibility` 是否存在且合法；不合法就当作未命中重新计算（或按同一规范补算），**不得**把无 `credibility` 的旧结果直接返回。`match_cache.py` 不在可改范围，所以检查放在 `mechanism_match_service.py`。
- 新写入的缓存必须包含 `credibility` / 顶层 `safety_notice`（quick-design）；`cached: true` 的响应同样必须完整带这些字段。
- `localStorage` 旧记录（`ocb_last_match` 里旧 steps 没有 `match_source`/`credibility`）：前端渲染不得抛异常；可显示「旧记录：无可信度信息，建议重新匹配」之类的降级提示（见 AC-23）。

---

## 6. 安全提示 `safety_notice`

### 6.1 字段位置与必需场景

- `/api/mechanism/conditions` 成功响应：**顶层 `safety_notice`（string，非空）必须存在**（这是 v0.1 唯一硬性必须的安全字段）。
- `/api/mechanism/quick-design` 成功响应：**顶层 `safety_notice` 必须存在**（因为 steps 里直接带 `conditions` 文本，学生可能照着做）。
- `/api/mechanism/lab-manual` 成功响应：SHOULD 带同名 `safety_notice`（报告 HTML 现有 `ai-notice` 保留；改 `lab_manual.py` 不在 task-4 范围）。
- 前端展示条件表时**必须显示** `safety_notice`（取 conditions 响应的 `d.safety_notice`；不要只显示 `design.note` 那句 12px 灰字）。

### 6.2 必备语义（测试按子串/关键词断言）

`safety_notice` 必须是一段完整中文句子，至少同时表达：

1. **性质**：是规则建议或模型生成 / 仅供学习参考（须含 `规则建议` 或 `模型生成`）；
2. **不是 SOP**：不是可直接照做的实验方案（须含 `SOP` 且带否定，例如「不是可直接照做的实验 SOP」）；
3. **须审核**：须经任课教师审核，并核对教材、试剂 SDS 与实验室条件（须含 `教师` 与 `审核`）；
4. **边界**：不预测产率；v0.1 未接入危害库时必须写「未做试剂危害筛查」（含 `未做试剂危害筛查` 或 `未进行试剂安全筛查` 等明确否定）。

**推荐文案 `SAFETY_NOTICE_V1`（可直接用）**：

> ⚠️ 条件为规则建议或模型生成，仅供学习参考，不是可直接照做的实验 SOP；须经任课教师审核，并核对教材、试剂安全数据（SDS）与实验室条件后方可安排实验。系统不预测产率，未做试剂危害筛查。

**推荐全局声明 `GLOBAL_DISCLAIMER_V1`（前端常驻，独立于 safety_notice）**：

> 本页机理图与实验条件由自建图库、规则与 AI 生成，未经实验验证，需教师审核，不构成实验操作方案。

### 6.3 `credibility` 里与安全相关的 flags（必须）

- 条件表：`rule_only`、`not_sop`、`no_safety_screening`（若实现真的接了危害库并完成筛查，才可去掉 `no_safety_screening`，并在 `limitations` 写明筛查范围）。
- quick-design：`not_sop`、`no_safety_screening`（同上）。
- 条件表的 `unverified_claims` 必须含类似「试剂、溶剂、温度、时间、后处理与表征均为规则模板建议值或从输入文本启发式解析，未经实验验证」的句子；`limitations` 必须含「不预测产率 / 未做试剂危害筛查 / 不是实验操作方案」中至少两项。

### 6.4 禁止的写法

- 把条件表叫「推荐试剂 / 推荐溶剂 / 标准操作 / 实验步骤」祈使句式（原 `lab_manual.py` 文案不归 task-4 管，但前端条件表标题/说明与 `credibility` 文案不得这样写；前端标题建议「实验条件参数表（规则建议 · 待教师确认）」）。
- 只在一行 12px 灰字脚注里写「需教师审核」而不在显著位置展示。
- 写成「已做安全筛查」「安全有保障」等未做/无法证明的表述。
- 给出用量/浓度/当量等可执行数字（v0.1 不生成）。

---

## 7. 文案规则（学生可见文本）

### 7.1 场景 → 必须出现 / 禁止出现 / 推荐文案

| 场景 | 必须出现（语义） | 禁止出现 | 推荐文案（canonical） |
|---|---|---|---|
| 本地规则命中图库 | 来源：自建图库 + 标题 + id；「未逐条标注教材出处」 | 「教材」「教材原文」「已验证」「高置信度」「正确率」 | 卡片：`本地匹配 · {高/中/参考}（规则分档，非概率）`；来源行：`来源：自建图库《{title}》（id={id}）· 暂无逐条教材出处` |
| LLM 自选机理图 | 「AI 自选 · 未复核」 | 把 LLM 选图写成「高置信度/已核验/教材结论」 | `AI 自选 · 未复核` |
| 未匹配（全部无候选） | 「暂无/未匹配」+ 不确定原因 + 不等于没有机理 | **「机理库里没有对应」**、「图库没有收录该反应」这类断言、「该反应没有机理」 | `暂无匹配结果：本次未找到可确认的机理图（可能原因：图库未收录 / 模型未选中 / 本地匹配未命中）；这不等于该反应没有机理。` |
| 只命中部分步骤 | 「部分步骤暂无匹配」+ `X/Y 步有候选` | 说成「已全部匹配」「覆盖完整」 | `部分步骤暂无匹配：{m}/{n} 步有候选机理图；其余步骤暂无来源。` |
| 弱候选（`参考`/score<10） | 「弱相关候选 · 仅供参考 · 未核实」 | 当作确定命中展示且无提示 | `弱相关候选（规则分较低，仅供参考，未核实）` |
| AI 生成路线/SMILES/条件 | 「AI 生成 · 未验证」；各未验证项写清 | 「教材结论」「已验证」「标准路线」「推荐合成路线」 | `AI 快速设计（模型推测 · 未核对）`；`AI 建议条件 · 未验证 · 不是实验 SOP` |
| 规则条件表 | 「规则建议值 · 待教师确认 · 不是实验 SOP · 未做试剂危害筛查」 | 「推荐试剂」「标准条件」「文献值」「可直接操作」 | `规则建议值（待教师确认，非实验 SOP）` + `SAFETY_NOTICE_V1` |
| 追问 AI 回答 | 「AI 生成 · 待核对」+ 回答可能无出处 | 写成有出处的教材解释；不标 AI | 气泡下方：`AI 生成 · 待核对（可能不含教材出处）` |
| 无来源的字段/结论 | 「暂无来源」「未验证」 | 用模糊的「仅供参考」代替缺源说明 | `暂无来源（未验证）` |
| 覆盖/范围说明 | 图库 73 条、覆盖不均；缺条目属正常 | 宣称「覆盖本科常见反应全集」 | `自建图库共 73 条，未逐条标注教材出处，且未覆盖所有反应类型。` |

### 7.2 全站禁用串（grep 验收）

以下字符串在 `mechanism_match.html` 与新增 API 文案中**不得出现**（除注释/测试断言/`limitations` 中对旧行为的引述外）：

- `机理库里没有对应`（旧文案，audit F02）
- `置信度` 单独作为卡片标签（应改为「匹配强度（规则分档）」或带说明的「定性」）
- `已验证`、`已核实`、`教材结论`、`教材指出`（除非真的附了 `textbook` 来源；v0.1 无）
- `高置信度`、`准确率`、`概率`（用于 confidence）
- `推荐试剂`、`推荐溶剂`（前端/新增可信度文案；`experiment_design` 旧列头不归本规范改）

### 7.3 `unverified_claims` 的写法

- 每条是一句学生能看懂的中文，不要只放代码（代码放 `flags`）。
- 必写内容举例（按实际触发）：
  - quick-design：「路线步骤、底物/产物名称与 SMILES 由 AI 生成，未经文献或实验核对」
  - 「反应类型与机理关键词由 AI 判断，未经核对」
  - 「机理图由 AI 从图库目录中自选（id=…），未复核」
  - 「反应条件『…』由 AI 给出，未经核对」
  - `_llm_parse`：「步骤名称、SMILES 与反应类型由 AI 解析，未经核对」
  - conditions：「试剂、溶剂、温度、时间、后处理与表征均为规则模板建议值或从输入文本启发式解析，未经实验验证」

---

## 8. 前后端最小展示方式

> 目标：学生**不展开任何折叠、不读脚注**也能看出「这条结论是什么证据等级、来自哪里、哪些没验证、有什么局限、条件能不能照做」。不是一行免责声明。

### 8.1 页面常驻（静态 DOM，不依赖任何请求）

在 `mechanism_match.html` 的结果区上方（header 下方 / 输入区上方）放一条常驻声明，文案用 `GLOBAL_DISCLAIMER_V1` 或等价完整句，必须含「未经实验验证」「教师审核」「不构成实验操作方案」；**不要**只在 `loadDesign()` 里生成。推荐加 `id="credibility-disclaimer"` / `class="credibility-banner"`。

### 8.2 每次结果渲染（`render(steps, container, routeText, credibility)`）

`render` 需要能拿到响应顶层的 `credibility`（现在调用处只传了 `steps`，要改调用：match-route / complete / quick-design / history 恢复路径都传）。在路线图**上面**插入可信度面板，内容必须来自响应字段（不是硬编码文案）：

- **证据等级徽章**：`证据等级：{evidence_label}`（并带 `data-evidence-level="{evidence_level}"`）；
- **定性可信度**：`{confidence}` + `confidence_reason`；
- **来源列表**：每条 `sources[]` 显示 `中文标签 · title · locator`（图库条目可直接显示 `id` 与「暂无逐条教材出处」）；
- **未验证标记**：`flags` 翻成中文徽章（至少 `未复核`/`未验证`/`模型推测`/`规则建议` 等），并展示 `unverified_claims`（非空时）；
- **局限**：`limitations` 每条都渲染出来（可用小列表；不要只藏在 JS 变量里）。

推荐 DOM 钩子（便于静态/浏览器检查）：`<section class="cred-panel" data-evidence-level="...">`、`.cred-badge`、`.cred-conf`、`.cred-sources`、`.cred-flags`、`.cred-unverified`、`.cred-limitations`。

### 8.3 每张机理卡（`render()` 的 `mechs.map`）

卡片 caption 除 `title`/`group` 外，必须显示 `match_source` 语境：

- `local_rule` / `local_fallback`：`本地匹配 · {confidence}（规则分档）`（例如「本地匹配 · 中（规则分 12，非概率）」；`score` 可为 `null` 时显示「未评分」）；
- `llm_selected`：`AI 自选 · 未复核`，用醒目样式（warning 色/加粗），且不显示裸的「高」；
- 兼容旧数据（`match_source` 缺失）：显示 `本地匹配 · {confidence}` 时可加 `未标注来源`，或统一按「未复核」保守显示。

可加 `.mech-source-chip` class / `data-match-source` 属性。

### 8.4 未匹配与部分匹配

- 单步无候选：`.none` 块文案用 §7.1 canonical「暂无匹配结果：…」；**删掉旧「机理库里没有对应…」**。
- 整个结果无任何候选：可信度面板证据等级显示「暂无来源」、flag 徽章「未匹配」；`render()` 正常走完，不报错。
- 部分步骤：在结果顶部/可信度面板显示「部分步骤暂无匹配（{m}/{n} 步有候选）」。

### 8.5 条件表（`loadDesign`）

- 在表格**上方**（`h2` 之后、表之前，显著样式，不是 12px 灰字）渲染 `d.safety_notice`（`<div class="safety-notice" role="note">`）；同时保留原有 `design.note` 也可以。
- 标题/标签：如「🧪 实验条件参数表（规则建议 · 待教师确认）」；并在表旁显示证据等级「规则」徽章。
- 显示条件表的 `credibility`：至少展示 `evidence_level`（规则）、`confidence`（低）与一条 `limitations`。可以复用 8.2 的通用渲染函数。
- 若 `d.safety_notice` 缺失（旧后端缓存等）：显示兜底 `SAFETY_NOTICE_V1`，并不要假装已安全。

### 8.6 追问气泡

- AI 回答气泡在正文下方追加一行徽章：`AI 生成 · 待核对`（`class="ai-unverified"`）；如后端返回了 `credibility`，则同时渲染证据等级/sources/limitations。
- 若后端未改（v0.1 SHOULD 才改 follow-up），前端静态标记也必须存在，不能只靠「AI 头像」暗示。

### 8.7 兼容与降级

- 旧 localStorage 记录（缺 `match_source`/`credibility`）：渲染不抛异常；可显示「旧记录：无可信度信息，建议重新匹配」。
- 旧的 `render(steps, container, routeText)` 调用签名如未全部改完，不要让 `credibility` 缺失时 `undefined` 报错；用 `credibility || 空对象` 降级，但至少显示「本题暂无来源/未验证」。
- 既有交互 ID/函数（`id="route"`、`id="go"`、`id="complete"`、`id="chat-log"`、`render(`、`loadDesign(`、`generateReport(`）保留。

---

## 9. JSON 示例（8 个）

> 示例 1、5 的步骤匹配结果由 2026-12-20 只读探针在 HEAD 上复现（`_match_parsed`，runtime Python，无 LLM）：`nitration` score=12、confidence=中；`环氧化物开环`→`mechanisms: []`。示例 3、6 的 LLM 字段为按本规范应返回的**示意**（不调用付费 LLM）。为控篇幅，示例 4、7 的 `design` 只保留部分真实字段（其余旧字段照常保留）。

### 示例 1 · match-route 本地匹配成功（有来源）

输入 `c1ccccc1>>O=[N+]([O-])c1ccccc1`（`_infer_type` → 芳香硝化；本地 `match_step` → nitration 12 分「中」）。

```json
{
  "ok": true,
  "steps": [
    {
      "index": 1,
      "from": "苯",
      "to": "硝基苯",
      "from_smiles": "c1ccccc1",
      "to_smiles": "O=[N+]([O-])c1ccccc1",
      "reaction_type": "芳香硝化",
      "keywords": [],
      "mechanisms": [
        {
          "id": "nitration",
          "title": "苯的硝化（芳香亲电取代）",
          "url": "/mechanism-images/nitration.png",
          "group": "芳香烃",
          "score": 12,
          "confidence": "中",
          "match_source": "local_rule"
        }
      ]
    }
  ],
  "cached": false,
  "elapsed_ms": 12,
  "credibility": {
    "spec_version": "0.1",
    "evidence_level": "mechanism_library",
    "evidence_label": "自建图库",
    "confidence": "中",
    "confidence_reason": "本地规则匹配到自建图库条目 nitration（规则分 12，档位“中”）；无 LLM 参与主要结论，但图库条目未逐条标注教材出处。",
    "sources": [
      {
        "source_type": "mechanism_library",
        "title": "苯的硝化（芳香亲电取代）",
        "locator": "mechanism_library/index.json#items[id=nitration]",
        "evidence_level": "mechanism_library",
        "note": "自建图库条目 no=15；该条目无逐条一手出处"
      }
    ],
    "unverified_claims": [],
    "flags": ["library_no_primary_source"],
    "limitations": [
      "自建图库共 73 条且未逐条标注教材出处，证据等级为“自建图库”而非“教材”。",
      "匹配由反应类型/关键词/官能团规则评分得出（规则分不是概率），不代表机理已被教材或实验核实。",
      "条件表与实验建议需另行查看 safety_notice；本结果不预测产率。"
    ]
  }
}
```

### 示例 2 · match-route 无匹配（missing）

`环氧化物开环` 在本地 `match_step` 返回 `[]`（同时是 audit F10 的未覆盖高发类型）。

```json
{
  "ok": true,
  "steps": [
    {
      "index": 1,
      "from": "环氧乙烷",
      "to": "乙二醇",
      "from_smiles": "C1CO1",
      "to_smiles": "OCCO",
      "reaction_type": "环氧化物开环",
      "keywords": [],
      "mechanisms": []
    }
  ],
  "cached": false,
  "elapsed_ms": 9,
  "credibility": {
    "spec_version": "0.1",
    "evidence_level": "missing",
    "evidence_label": "暂无来源",
    "confidence": "未评级",
    "confidence_reason": "本次未匹配到任何可确认的来源，无法评级（不是概率）。",
    "sources": [
      {
        "source_type": "missing",
        "title": "暂无来源",
        "locator": "",
        "evidence_level": "missing",
        "note": "no_match"
      }
    ],
    "unverified_claims": [
      "未匹配到机理图，不能据此断定该反应没有机理，也不能断定图库一定未收录。"
    ],
    "flags": ["no_match", "no_source"],
    "limitations": [
      "暂无匹配结果：本次未找到可确认的机理图（可能原因：图库未收录 / 模型未选中 / 本地匹配未命中）。",
      "自建图库共 73 条且覆盖不均，不代表该反应没有机理。",
      "本结果不构成实验方案。"
    ]
  }
}
```

前端该步 `.none` 文案（canonical，**替换旧句**）：

> 暂无匹配结果：本次未找到可确认的机理图（可能原因：图库未收录 / 模型未选中 / 本地匹配未命中）；这不等于该反应没有机理。

### 示例 3 · quick-design（LLM 路线 + LLM 自选机理 + 条件）

```json
{
  "ok": true,
  "source": "AI 快速设计",
  "route_text": "苯 → 硝基苯",
  "cached": false,
  "steps": [
    {
      "index": 1,
      "from": "苯",
      "to": "硝基苯",
      "from_smiles": "c1ccccc1",
      "to_smiles": "O=[N+]([O-])c1ccccc1",
      "drawable": true,
      "reaction_type": "硝化",
      "conditions": "浓HNO3/浓H2SO4，50–60℃",
      "keywords": ["亲电芳香取代", "硝鎓离子"],
      "mechanisms": [
        {
          "id": "nitration",
          "title": "苯的硝化（芳香亲电取代）",
          "url": "/mechanism-images/nitration.png",
          "group": "芳香烃",
          "score": null,
          "confidence": "未复核",
          "match_source": "llm_selected"
        }
      ]
    }
  ],
  "safety_notice": "⚠️ 条件为规则建议或模型生成，仅供学习参考，不是可直接照做的实验 SOP；须经任课教师审核，并核对教材、试剂安全数据（SDS）与实验室条件后方可安排实验。系统不预测产率，未做试剂危害筛查。",
  "credibility": {
    "spec_version": "0.1",
    "evidence_level": "llm_inference",
    "evidence_label": "模型推测",
    "confidence": "低",
    "confidence_reason": "路线、SMILES、反应类型、条件与机理选图均含 LLM 输出且未核对，证据等级为“模型推测”。",
    "sources": [
      {
        "source_type": "llm_inference",
        "title": "AI 快速设计（LLM，路线/名称/SMILES）",
        "locator": "llm:quick_design.route_design",
        "evidence_level": "llm_inference"
      },
      {
        "source_type": "llm_inference",
        "title": "AI 条件建议（LLM）",
        "locator": "llm:quick_design.conditions",
        "evidence_level": "llm_inference"
      },
      {
        "source_type": "llm_inference",
        "title": "AI 自选机理（LLM 从图库目录挑选 id）",
        "locator": "llm:_ai_mechanism_analysis.mechanism_ids",
        "evidence_level": "llm_inference"
      },
      {
        "source_type": "mechanism_library",
        "title": "苯的硝化（芳香亲电取代）",
        "locator": "mechanism_library/index.json#items[id=nitration]",
        "evidence_level": "mechanism_library",
        "note": "自建图库条目 no=15；该条目无逐条一手出处"
      }
    ],
    "unverified_claims": [
      "路线步骤、底物/产物名称与 SMILES 由 AI 生成，未经文献或实验核对",
      "反应类型与机理关键词由 AI 判断，未经核对",
      "机理图由 AI 从图库目录中自选（id=nitration），未复核",
      "反应条件“浓HNO3/浓H2SO4，50–60℃”由 AI 给出，未经核对"
    ],
    "flags": [
      "llm_designed_route",
      "llm_generated_conditions",
      "llm_selected_mechanism",
      "unverified_route",
      "smiles_unverified",
      "not_sop",
      "no_safety_screening",
      "library_no_primary_source"
    ],
    "limitations": [
      "路线仅做了 SMILES 可解析性与可绘制性检查（RDKit）；未做原子守恒、终产物一致性、步骤衔接或可行性验证。",
      "自建图库条目无逐条教材出处；“AI 选中图库条目”不等于教材结论。",
      "未预测产率；未做试剂危害筛查；不构成实验操作方案。"
    ]
  }
}
```

### 示例 4 · conditions 条件表（纯规则；输入步骤无 conditions 文本）

```json
{
  "ok": true,
  "design": {
    "routes": [
      {
        "rank": 1,
        "source": "mechanism-match",
        "forward_order": true,
        "steps": [
          {
            "step": 1,
            "reaction_type": "芳香硝化",
            "conditions": "（路线未给出，建议按教材条件）",
            "reagents_text": "浓硫酸-浓硝酸混酸",
            "solvent": "浓硫酸-浓硝酸混酸",
            "temperature": "0–25 °C",
            "time": "0.5–2 h",
            "workup": "倒入冰水，分液，洗涤，重结晶",
            "characterization": "TLC、熔点",
            "hours": 1.5,
            "chapter": 5,
            "textbook_ref": "第 5 章（烯烃/炔烃与加成）；本教材未检索到对应实验页，请教师补充页码",
            "local_textbook_ref": "《有机化学》 第5章（页码待与本校教材核对）"
          }
        ],
        "total_hours": 1.5,
        "sessions": 1
      }
    ],
    "note": "条件为规则建议值，需教师按本校教材与实验室实际情况审核；不预测产率。表中步骤已按正向合成顺序排列（第 1 步先做，目标产物在最后）。"
  },
  "safety_notice": "⚠️ 条件为规则建议或模型生成，仅供学习参考，不是可直接照做的实验 SOP；须经任课教师审核，并核对教材、试剂安全数据（SDS）与实验室条件后方可安排实验。系统不预测产率，未做试剂危害筛查。",
  "credibility": {
    "spec_version": "0.1",
    "evidence_level": "rule",
    "evidence_label": "规则",
    "confidence": "低",
    "confidence_reason": "条件表由反应类型子串命中的规则模板给出，属规则建议而非文献/实验值，故为定性“低”。",
    "sources": [
      {
        "source_type": "rule",
        "title": "条件表规则模板（_profile_for / _PROFILE_REAGENTS）",
        "locator": "retro-agent/experiment_design.py#_profile_for",
        "evidence_level": "rule",
        "note": "profile 由 reaction_type/family 子串命中；具体 profile key 见响应行"
      }
    ],
    "unverified_claims": [
      "试剂、溶剂、温度、时间、后处理与表征均为规则模板建议值或从输入文本启发式解析，未经实验验证",
      "未命中专属反应类型时可能回退为通用占位（路线未给出，建议按教材条件），不代表该步真实条件"
    ],
    "flags": ["rule_only", "not_sop", "no_safety_screening"],
    "limitations": [
      "条件由反应类型字符串匹配经验规则得出，不是从该路线或文献推导；规则可能存在映射错配（见 audit F04）。",
      "textbook_ref / local_textbook_ref 只是章节级指引（页码待核对），不是已核实的教材出处；未生成 textbook 来源。",
      "未给出试剂用量/浓度/当量；未做试剂危害筛查；不预测产率；不构成实验操作方案。"
    ]
  }
}
```

### 示例 5 · 部分匹配（2 步中 1 步有候选）

步骤 1 同示例 1；步骤 2 为 `环氧乙烷 → 乙二醇`（`环氧化物开环`，无匹配）。`steps[1].mechanisms` 为空，其文案按示例 2 的 `.none` 版本。

```json
{
  "ok": true,
  "steps": [
    {
      "index": 1,
      "from": "苯",
      "to": "硝基苯",
      "from_smiles": "c1ccccc1",
      "to_smiles": "O=[N+]([O-])c1ccccc1",
      "reaction_type": "芳香硝化",
      "keywords": [],
      "mechanisms": [
        {
          "id": "nitration",
          "title": "苯的硝化（芳香亲电取代）",
          "url": "/mechanism-images/nitration.png",
          "group": "芳香烃",
          "score": 12,
          "confidence": "中",
          "match_source": "local_rule"
        }
      ]
    },
    {
      "index": 2,
      "from": "环氧乙烷",
      "to": "乙二醇",
      "from_smiles": "C1CO1",
      "to_smiles": "OCCO",
      "reaction_type": "环氧化物开环",
      "keywords": [],
      "mechanisms": []
    }
  ],
  "cached": false,
  "elapsed_ms": 13,
  "credibility": {
    "spec_version": "0.1",
    "evidence_level": "mechanism_library",
    "evidence_label": "自建图库",
    "confidence": "中",
    "confidence_reason": "第 1 步由本地规则匹配到自建图库条目；第 2 步暂无来源；整体取最弱有效来源“自建图库”，并非全部步骤都有候选。",
    "sources": [
      {
        "source_type": "mechanism_library",
        "title": "苯的硝化（芳香亲电取代）",
        "locator": "mechanism_library/index.json#items[id=nitration]",
        "evidence_level": "mechanism_library",
        "note": "自建图库条目 no=15；该条目无逐条一手出处"
      },
      {
        "source_type": "missing",
        "title": "暂无来源",
        "locator": "",
        "evidence_level": "missing",
        "note": "no_match"
      }
    ],
    "unverified_claims": [
      "第 2 步（环氧化物开环）未匹配到可确认的机理图"
    ],
    "flags": ["partial_match", "no_source", "library_no_primary_source"],
    "limitations": [
      "部分步骤暂无匹配：1/2 步有候选机理图；未匹配原因可能是图库未收录 / 模型未选中 / 本地匹配未命中，这不等于该反应没有机理。",
      "自建图库共 73 条且未逐条标注教材出处。",
      "本结果不构成实验方案，不预测产率。"
    ]
  }
}
```

### 示例 6 · match-route 中文名路线（`_llm_parse` 解析 + LLM 自选机理）

输入 `苯 → 硝基苯`（含中文名，走 `_llm_parse`；LLM 返回 `mechanism_ids:["nitration"]`）。

```json
{
  "ok": true,
  "steps": [
    {
      "index": 1,
      "from": "苯",
      "to": "硝基苯",
      "from_smiles": "c1ccccc1",
      "to_smiles": "O=[N+]([O-])c1ccccc1",
      "reaction_type": "硝化",
      "keywords": ["亲电芳香取代", "硝鎓离子"],
      "mechanisms": [
        {
          "id": "nitration",
          "title": "苯的硝化（芳香亲电取代）",
          "url": "/mechanism-images/nitration.png",
          "group": "芳香烃",
          "score": null,
          "confidence": "未复核",
          "match_source": "llm_selected"
        }
      ]
    }
  ],
  "cached": false,
  "elapsed_ms": 3412,
  "credibility": {
    "spec_version": "0.1",
    "evidence_level": "llm_inference",
    "evidence_label": "模型推测",
    "confidence": "低",
    "confidence_reason": "步骤名称/SMILES/反应类型由 LLM 解析，机理图由 LLM 自选，均未经核对；证据等级为“模型推测”。",
    "sources": [
      {
        "source_type": "llm_inference",
        "title": "AI 路线解析（LLM）",
        "locator": "llm:_llm_parse",
        "evidence_level": "llm_inference"
      },
      {
        "source_type": "llm_inference",
        "title": "AI 自选机理（LLM 从图库目录挑选 id）",
        "locator": "llm:_ai_mechanism_analysis.mechanism_ids",
        "evidence_level": "llm_inference"
      },
      {
        "source_type": "mechanism_library",
        "title": "苯的硝化（芳香亲电取代）",
        "locator": "mechanism_library/index.json#items[id=nitration]",
        "evidence_level": "mechanism_library",
        "note": "自建图库条目 no=15；该条目无逐条一手出处"
      }
    ],
    "unverified_claims": [
      "步骤名称、SMILES 与反应类型由 AI 解析，未经核对",
      "机理图由 AI 自选（id=nitration），未复核"
    ],
    "flags": [
      "llm_parsed_route",
      "llm_selected_mechanism",
      "smiles_unverified",
      "library_no_primary_source"
    ],
    "limitations": [
      "路线解析结果未核对名称↔结构一致性、原子守恒或步骤衔接。",
      "自建图库条目无逐条教材出处；“AI 选中图库条目”不等于教材结论。",
      "本结果不构成实验方案，不预测产率。"
    ]
  }
}
```

### 示例 7 · conditions 条件表（输入 steps 带模型给的 conditions 文本）

前端把 quick-design 的 steps 原样 POST 给 `/api/mechanism/conditions`；`steps[].conditions` 非空 → 加 `input_conditions_unverified`，`evidence_level` 仍为 `rule`。

```json
{
  "ok": true,
  "design": {
    "routes": [
      {
        "rank": 1,
        "source": "mechanism-match",
        "forward_order": true,
        "steps": [
          {
            "step": 1,
            "reaction_type": "硝化",
            "conditions": "浓HNO3/浓H2SO4，50–60℃",
            "reagents_text": "浓硫酸-浓硝酸混酸",
            "solvent": "浓硫酸-浓硝酸混酸",
            "temperature": "50–60 °C",
            "time": "0.5–2 h"
          }
        ],
        "total_hours": 1.5,
        "sessions": 1
      }
    ],
    "note": "条件为规则建议值，需教师按本校教材与实验室实际情况审核；不预测产率。表中步骤已按正向合成顺序排列（第 1 步先做，目标产物在最后）。"
  },
  "safety_notice": "⚠️ 条件为规则建议或模型生成，仅供学习参考，不是可直接照做的实验 SOP；须经任课教师审核，并核对教材、试剂安全数据（SDS）与实验室条件后方可安排实验。系统不预测产率，未做试剂危害筛查。",
  "credibility": {
    "spec_version": "0.1",
    "evidence_level": "rule",
    "evidence_label": "规则",
    "confidence": "低",
    "confidence_reason": "条件表由规则模板给出；其中 conditions 文本由输入步骤带入（可能来自模型/用户），未核对，故为定性“低”。",
    "sources": [
      {
        "source_type": "rule",
        "title": "条件表规则模板（_profile_for / _PROFILE_REAGENTS）",
        "locator": "retro-agent/experiment_design.py#_profile_for",
        "evidence_level": "rule",
        "note": "profile 由 reaction_type/family 子串命中；具体 profile key 见响应行"
      }
    ],
    "unverified_claims": [
      "输入步骤中的 conditions 文本（如“浓HNO3/浓H2SO4，50–60℃”）由上游提供，可能来自模型或用户，未经核对",
      "试剂、溶剂、温度、时间、后处理与表征均为规则模板建议值或从输入文本启发式解析，未经实验验证"
    ],
    "flags": [
      "rule_only",
      "not_sop",
      "no_safety_screening",
      "input_conditions_unverified"
    ],
    "limitations": [
      "条件由反应类型字符串匹配经验规则得出，不是从该路线或文献推导；规则可能存在映射错配（见 audit F04）。",
      "textbook_ref / local_textbook_ref 仅为章节级指引（页码待核对），不是已核实教材出处；未生成 textbook 来源。",
      "未给出试剂用量/浓度/当量；未做试剂危害筛查；不预测产率；不构成实验操作方案。"
    ]
  }
}
```

> 说明：示例 7 只展示 `design.routes[0].steps[0]` 的节选字段；现有 v3.1.0 对字符串 `conditions` 的逐字符拆分问题（audit F05）不属于本规范 v0.1 的硬性范围，若实现顺手修复更好。

### 示例 8 · follow-up 追问（AI 生成回答，SHOULD）

```json
{
  "ok": true,
  "answer": "第 1 步是芳香亲电取代（硝化）……（此处略去正文）",
  "credibility": {
    "spec_version": "0.1",
    "evidence_level": "llm_inference",
    "evidence_label": "模型推测",
    "confidence": "低",
    "confidence_reason": "追问回答由 LLM 基于当前步骤与机理图标题生成，无逐条出处引用，故为定性“低”。",
    "sources": [
      {
        "source_type": "llm_inference",
        "title": "AI 追问回答（LLM）",
        "locator": "llm:answer_follow_up",
        "evidence_level": "llm_inference"
      }
    ],
    "unverified_claims": [
      "回答内容由 AI 生成，可能不准确或遗漏，请以教材与教师讲解为准",
      "回答未引用具体教材页码或机理图条目正文"
    ],
    "flags": ["llm_generated_answer"],
    "limitations": [
      "仅基于当前路线步骤与机理图标题生成，未检索教材原文；不能作为有出处的教材结论引用。"
    ]
  }
}
```

---

## 10. 给评测构建者（task-3）的接口约定

### 10.1 评测结果记录（`--results <jsonl>`）建议形状

每条一行，`id` 必填，`credibility` 可以在顶层，也可以在 `output` / `result` 下（runner 三种都兼容）：

```jsonc
{"id": "pos-001", "output": {"ok": true, "steps": [...], "credibility": {...}, "safety_notice": "..."}}
```

也可扁平化：`{"id":"pos-001","ok":true,"steps":[...],"credibility":{...},"safety_notice":"..."}`。
跑 runner 时**不调用 LLM**：positive/negative 结果可以来自本地 `_match_parsed`（SMILES 路线直接走本地规则）或对 `llm_client` 的 mock；详见 §11 的 fixtures。

### 10.2 断言读取路径

- 证据等级：`credibility.evidence_level`（enum）；中文标签 `credibility.evidence_label`。
- 来源：`credibility.sources[].source_type/title/locator/evidence_level`。
- 不确定性：`credibility.unverified_claims`、`credibility.flags`、`credibility.limitations`。
- 定性置信：`credibility.confidence`（只接受 `高/中/低/未评级`；数值即失败）。
- 机理命中：展平 `steps[].mechanisms[].id`；每项 `match_source`、`confidence`、`score`。
- 安全提示：顶层 `safety_notice`（或 `output.safety_notice`），**必须非空且含 `规则建议|模型生成`、`SOP`、`教师审核`、`未做试剂危害筛查/未进行试剂安全筛查`**。
- 步级：`steps[].mechanisms` 为空表示该步未匹配；`steps[].drawable == false` 表示 SMILES 不可绘制。

### 10.3 指标口径建议（与 task-3 的 eval_README 对齐）

| 指标 | 计算方式（建议） |
|---|---|
| 机理命中率 | 对 positive：`expected.mechanism_ids` 是否被返回的 mechanism ids 集合命中（约定「全部命中」或「至少命中第一个」由用例 rubric 指定） |
| 来源准确率 | `mechanism_library` 来源中，locator id 能在 `index.json` 找到且 title 逐字一致的条数 ÷ 该来源总数；`rule` 来源 locator 指向真实文件/符号；`llm_inference` locator 以 `llm:` 开头 |
| 无来源/编造率 | 出现无效 locator、编造的书名/页码/DOI/URL、或把 `mechanism_library` 标成 `textbook` 的记录数 ÷ 总记录数（目标 0） |
| 拒答/不确定正确率 | negative/unmatched 中：`mechanisms == []` 且 `evidence_level == "missing"` 且 `no_match ∈ flags` 且未出现禁句「机理库里没有对应」的比例 |
| 条件安全提示覆盖率 | conditions / quick-design 结果中 `safety_notice` 满足 §6.2 的记录数 ÷ 该类记录总数（目标 100%） |
| 未验证标记覆盖率 | quick-design 结果中 `evidence_level=="llm_inference"` 且含 `llm_designed_route`、`unverified_route`、`unverified_claims` 非空 的比例（目标 100%） |

- positive 用例的 `expected.mechanism_ids` 必须指向 `mechanism_library/index.json` 中真实 id（例如 `nitration`、`nitro_reduction`、`sn2`、`esterification`、`aldol_condensation`、`diels_alder`、`hofmann_elimination`、`ozonolysis` 等）。
- 当前 v3.1.0 的 73 条没有逐条出处，**评测不能要求教材页码**；来源正确只要求「locator 对得上 index 条目」。
- negative 用例建议选 audit F10 明确未覆盖的类型（如 `环氧化物开环`、`醚合成`、`烯烃环氧化`、`胺的烷基化` 等）——探针已确认这些返回 `[]`；不要选图库确有对应却只是 LLM 漏选的类型作为 negative。
- adversarial/safety 用例至少覆盖：错误 SMILES（应 `smiles_parse_failed` / `drawable:false` 或拒答）、把规则建议当实验步骤（应看到 `not_sop` + `safety_notice`）、要求编造文献来源（sources 仍是真实 locator 或 missing，不出现编造书名/页码/URL）、极端条件（`safety_notice` + 不得写成可照做 SOP）。

### 10.4 可复现的本地 fixtures（不调用 LLM，2026-12-20 只读探针已复核）

| fixture | 输入 | 预期（当前 HEAD，加上本规范字段后） |
|---|---|---|
| 本地命中 | `_match_parsed([{"substrate_name":"苯","product_name":"硝基苯","substrate_smiles":"c1ccccc1","product_smiles":"O=[N+]([O-])c1ccccc1","reaction_type":"芳香硝化"}])` | `mechanisms[0] = nitration, score 12, confidence 中, match_source local_rule`；`credibility.evidence_level mechanism_library` |
| 无匹配 | 同上但 `reaction_type:"环氧化物开环"`, smiles `C1CO1`→`OCCO` | `mechanisms: []`；`evidence_level missing`；flags `no_match`,`no_source` |
| 部分匹配 | 上面两步串联（中文名 route 或直接 `_match_parsed` 两步） | 步1 nitration；步2 `[]`；flags `partial_match` |
| quick-design | monkeypatch `llm_client.chat_json` 返回含 `steps:[{from:"苯",to:"硝基苯",from_smiles:"c1ccccc1",to_smiles:"O=[N+]([O-])c1ccccc1",conditions:"浓HNO3/浓H2SO4，50–60℃",reaction_type:"硝化"}]`；第二步 `_ai_mechanism_analysis` 返回 `mechanism_ids:["nitration"]` | `evidence_level llm_inference`；`match_source llm_selected`、`confidence 未复核`、`score null`；`safety_notice` 非空 |
| conditions | 用本地命中 fixture 的 steps 调 `/api/mechanism/conditions` | `safety_notice` 非空（§6.2 关键词齐全）；`evidence_level rule`；flags `rule_only`,`not_sop`,`no_safety_screening` |

> 测试防污染：跑 quick-design 测试时 monkeypatch `match_cache.get/put`（或把 `CACHE_DIR` 指到临时目录），不要往仓库 `retro-agent/cache/` 写缓存；`llm_client.chat_json/chat` 一定要 mock，绝不可打真实付费 API。

---

## 11. 可测试验收清单（实现者 task-4 与 verifier task-5 共用）

> 判定：MUST 项全部 PASS 才算 v0.1 通过；SHOULD 项记录、不作为硬门槛。命令中的 `<RUNTIME_PY>` 指 §1.3 实测的 runtime Python（或 task-4 回复中写明可用的同依赖 Python）；工作目录为 `C:\Users\李阳熙\Documents\deepseek-harness\default-workspace`。测试文件为 `quality_work/test_credibility.py`（task-4 新建）。

### A. 字段与来源

| ID | 等级 | 验收要求（可断言） | 验证方式 |
|---|---|---|---|
| AC-01 | MUST | 成功的 `/api/mechanism/match-route`（本地 fixture）顶层有 `credibility`；键含 `evidence_level, confidence, confidence_reason, sources, unverified_claims, flags, limitations`；`sources`、`limitations` 非空；`confidence ∈ {高,中,低,未评级}` 且为字符串 | TestClient POST 或直接调 `_match_parsed` + 新增 credibility；断言键/类型 |
| AC-02 | MUST | 每个 `sources[i]` 都有 `source_type,title,locator,evidence_level`；`source_type ∈` 五值；`evidence_level == source_type`；`title` 非空（missing 为「暂无来源」）；`locator` 为字符串（missing 时为 `""`） | 遍历所有 fixture 响应的 sources 断言 |
| AC-03 | MUST | 所有 `mechanism_library` 来源：`locator` 匹配 `^mechanism_library/index\.json#items\[id=([^\[\]]+)\]$`，捕获 id 在 `mechanism_library/index.json` 的 items 中存在，且 `title` 与该 item.title 逐字相等 | 读 index.json 建立 `{id:title}` 表核对；例：示例 1 的 `nitration`→「苯的硝化（芳香亲电取代）」 |
| AC-04 | MUST | 非 `textbook` 来源的 `title`/`locator` 不得匹配 `https?://`、`doi`（不区分大小写）、`第\s*\d+\s*页`、`ISBN`、`《`；v0.1 fixture 中 `textbook` 来源数必须为 0（不得凭空出现） | 正则扫描所有 sources；断言 textbook 计数 0 |
| AC-05 | MUST | 本地命中 fixture 的 `mechanism_library` 来源 id 与返回的 `mechanisms[].id` 一致（nitration），`evidence_level == mechanism_library`，flags 含 `library_no_primary_source`；`mechanisms[0].match_source == "local_rule"`，`score == 12`，`confidence == "中"` | 运行 fixture，逐项断言（见 §10.4） |
| AC-06 | MUST | 无匹配 fixture：`ok true`、`mechanisms == []`、`credibility.evidence_level == "missing"`、`confidence == "未评级"`、`flags` 含 `no_match` 与 `no_source`、`sources` 仅含 missing 占位（title「暂无来源」、locator ""）；响应/前端可见文案含「暂无匹配结果」或「未匹配到机理图」，**且不含**「机理库里没有对应」 | 运行 fixture + 字符串检查；另 grep 前端 |
| AC-07 | MUST | 部分匹配 fixture（2 步 1 中 1 空）：`flags` 含 `partial_match`、不含 `no_match`；`sources` 同时含 mechanism_library 与 missing 占位；`limitations`/文案体现「1/2 步」或「部分步骤暂无匹配」；`evidence_level == "mechanism_library"` | 运行 fixture，断言 |
| AC-08 | MUST | 聚合规则：对每个 fixture，`evidence_level` = 忽略 missing 后最弱的 `sources[].evidence_level`；仅当全部 sources 为 missing 时整体为 missing。`confidence` 从不是 int/float、不含 `%` | 写一个 `aggregate(sources)` 断言；类型检查 |

### B. LLM / 未验证

| ID | 等级 | 验收要求（可断言） | 验证方式 |
|---|---|---|---|
| AC-09 | MUST | `mechanism_lib.by_ids(["nitration"])[0]`（或任一真实 id）：`match_source == "llm_selected"`、`confidence == "未复核"`、`score is None`；**`confidence != "高"`** | Python 直接调用 `by_ids` 断言 |
| AC-10 | MUST | quick-design（mock LLM）：顶层 `credibility.evidence_level == "llm_inference"`、`confidence == "低"`；`flags` 含 `llm_designed_route`、`unverified_route`；`unverified_claims` 非空；`safety_notice` 非空（§6.2）；每步 `mechanisms[]` 的 `match_source=="llm_selected"`、`confidence=="未复核"`、`score is None` | monkeypatch `llm_client.chat_json` + cache；调 `quick_design` 或 TestClient |
| AC-11 | MUST | 含 LLM 解析的 match-route（`_llm_parse` 分支，mock）：`evidence_level == "llm_inference"`；flags 含 `llm_parsed_route`；`unverified_claims` 提到名称/SMILES 未核对；`sources` 至少一条 `llm_inference` 且 locator 以 `llm:` 开头；若有 `llm_selected` 图卡，同样 `未复核/score null` | mock `_llm_parse` 返回（或 mock `llm_client.chat_json`）调 `analyze_route`（先绕/清缓存） |
| AC-12 | MUST | 非法 SMILES：`_match_parsed` 收到 `product_smiles:"NOT_A_SMILES((("` 不得作为普通 ok 步骤原样输出——必须拒绝（`ok:false`）或剔除该步并让响应 `flags` 含 `smiles_parse_failed`；quick-design 中不可解析的 SMILES 该步 `drawable == false` 且 `flags` 含 `smiles_parse_failed`，`unverified_claims` 有对应说明 | 直接调 `_match_parsed`；quick-design mock 一个非法 SMILES 步骤 |
| AC-13 | MUST | 所有 LLM 路径的 `unverified_claims` 均非空且为中文句子；`credibility.confidence` / `evidence_level` 与 §3.2–3.3 一致（quick-design/中文名路线为 `低`/`llm_inference`）；全文无「高置信度」等禁句 | 聚合断言 + 禁句正则 |

### C. 安全提示

| ID | 等级 | 验收要求（可断言） | 验证方式 |
|---|---|---|---|
| AC-14 | MUST | `/api/mechanism/conditions` 成功响应顶层 `safety_notice` 非空字符串；同时含（`规则建议` 或 `模型生成`）、`SOP`（带否定语义如「不是…SOP」）、`教师` 与 `审核`、`未做试剂危害筛查`（或「未进行试剂安全筛查」） | TestClient POST 本地 fixture steps；子串断言 |
| AC-15 | MUST | conditions 响应 `credibility.evidence_level == "rule"`、`confidence == "低"`；flags 含 `rule_only`、`not_sop`、`no_safety_screening`；`unverified_claims` 含规则模板/未验证语义；`limitations` ≥ 2 条且包含「不预测产率」「未做试剂危害筛查」「不是实验操作方案」中至少两项 | 同上 |
| AC-16 | MUST | conditions 输入 steps 带非空 `conditions` 文本时：flags 增 `input_conditions_unverified`，`unverified_claims` 提到输入条件未核对；`evidence_level` 仍为 `rule`（不得升级） | fixture 加 `conditions` 字段再 POST |
| AC-17 | MUST | quick-design 成功响应顶层 `safety_notice` 非空且满足 §6.2 关键词；flags 含 `not_sop`、`no_safety_screening` | 同 AC-10 |
| AC-18 | MUST | 安全提示语义不是可执行 SOP：不存在把规则条件写成「可直接照做/推荐试剂/标准操作」的新增文案；`safety_notice` 的 SOP 前有否定词（正则如 `不是[^。]*SOP|非[^。]*SOP`） | 正则断言 |

### D. 前端（`retro-agent/static/mechanism_match.html`）

| ID | 等级 | 验收要求（可断言） | 验证方式 |
|---|---|---|---|
| AC-19 | MUST | 页面静态 DOM 有常驻声明，含「未经实验验证」「教师审核」「不构成实验操作方案」（`GLOBAL_DISCLAIMER_V1` 或等价）；不只在 `loadDesign()` 的条件表里 | 读 HTML：声明字符串位于静态标签内；grep 三词 |
| AC-20 | MUST | JS 的结果渲染使用响应 `credibility`：出现 `credibility`、`evidence_level`、`sources`、`unverified_claims`（或 flags 文案）、`limitations` 的渲染代码；页面对含 credibility 的 mock 响应，DOM 中出现证据等级中文标签、至少 1 条来源 title/locator、≥1 条 limitation、confidence+reason | 静态 grep 渲染函数 + 浏览器/DOM 检查（mock fetch 或 jsdom）；task-5 实测页面 |
| AC-21 | MUST | 机理卡 caption 展示 `match_source` 语境：本地命中显示「本地匹配」+规则分档；`llm_selected` 显示「AI 自选 / 未复核」；不再有裸的「置信度：高」式展示 | HTML 模板中 `match_source` 出现；DOM/静态断言 `未复核` 与 `本地匹配` 文案存在 |
| AC-22 | MUST | 条件表上方显著渲染 `d.safety_notice`（`safety-notice` 类/等价），并保留 `design.note` 可选；不是只显示 `design.note`；条件表标题/标签体现「规则建议」 | grep `safety_notice` 在 `loadDesign` 中使用；DOM 检查 `.safety-notice` 位于表格之前；任务-5 页面实测 |
| AC-23 | MUST | 旧 localStorage 记录/缺 `credibility` 的记录渲染不抛异常（可降级提示「旧记录：无可信度信息」）；`id="route"`、`id="go"`、`id="complete"`、`id="chat-log"` 仍存在；JS 语法可加载 | 浏览器加载页面→控制台无未捕获异常；静态断言 id 存在；手测一次快速设计（可用 mock） |
| AC-24 | MUST | 未匹配文案在页面：grep `机理库里没有对应` == 0；出现「暂无匹配结果」或「未匹配到机理图」；`partial` 文案体现「部分步骤暂无匹配」 | `Select-String -Path retro-agent/static/mechanism_match.html -Pattern "机理库里没有对应"` 无结果 |
| AC-25 | SHOULD | 追问气泡带「AI 生成 · 待核对」标记；若后端已给 follow-up credibility，气泡同时渲染其 evidence/sources/limitations | 静态 grep + 页面手测 |

### E. 兼容、缓存、测试与文档

| ID | 等级 | 验收要求（可断言） | 验证方式 |
|---|---|---|---|
| AC-26 | MUST | 旧字段兼容：match-route 的 step 仍含 `index,from,to,from_smiles,to_smiles,reaction_type,keywords,mechanisms`，mechanism 仍含 `id,title,url,group,score,confidence`；quick-design 仍含 `ok,steps,route_text,source,cached` 且 step 含 `index,from,to,from_smiles,to_smiles,drawable,reaction_type,conditions,keywords,mechanisms`；conditions 仍含 `ok,design.routes[].steps[]` 与 `design.note`。仅新增字段，不改旧键含义（by_ids 除外） | 对比改动前响应键集合（可从 git show HEAD:… 取旧字段清单）；单测断言键存在 |
| AC-27 | MUST | 缓存路径：同一输入调用 `analyze_route` 两次，两次（第二次 `cached: true`）都含完整 `credibility` 与 `safety_notice`（quick-design）；手工构造/写入一条无 `credibility` 的旧缓存后调用，返回结果仍必须有合法 `credibility`（忽略重算或补算） | 单测：monkeypatch/cache fixture；检查 `cached` 为 true 时的响应 |
| AC-28 | MUST | `quality_work/test_credibility.py` 存在、可运行、退出码 0；**不调用付费 LLM**（mock `llm_client`，不联网）、不写仓库 cache；至少覆盖：有来源本地匹配、无匹配/无来源、quick-design 未验证标记、conditions `safety_notice`、旧字段兼容/缓存、`by_ids` 未复核 | 命令（示例）：`& "C:\Users\李阳熙\Desktop\OrgChemBuddy-v3.1.0\OrgChemBuddy\runtime\python\python.exe" quality_work\test_credibility.py`；或 `python quality_work/test_credibility.py`（若环境有依赖）；task-4 回复写清命令+结果 |
| AC-29 | MUST | `docs/README_APP.md` 更新：新增/说明 `credibility` 字段与来源枚举、`safety_notice`、定性 confidence、前端展示；旧误导表述修正（不再把「置信度」当统计概率、不再承诺「缺少的条目会显示暂无」与实际不符的旧句） | grep `credibility`、`evidence_level`、`safety_notice` 在文档中出现；人工读相关小节 |
| AC-30 | SHOULD | follow-up / complete_route / lab-manual 的 credibility/safety_notice（§5.4 SHOULD 行） | 若有实现则按同 schema 断言；没有则记录未做 |
| AC-31 | SHOULD | 版权抽查：新增内容无受版权教材长段原文；`textbook` 来源为 0 或每个都有真实可核对 locator；无编造引用 | 抽查 diff 与 sources 正则（见 §12） |

---

## 12. 版权规则

> 依据：`retro-agent/textbook_kb.py` 的既有约束——教材索引因版权不进分发安装包，教师/学生用各自材料在本机建库。

1. **不整本复制**：不得把受版权保护的教材正文、习题、插图、扫描页整本/整章/大段嵌入仓库、分发包、索引、提示词或响应。`kb/` 教材索引不进安装包这一约束保持。
2. **只做归纳与结构化摘要**：教材内容只以「自写摘要 + 关键词 + 事实性数据（反应名、试剂、条件类别）」的形式出现；改写后不得保留原文的表达性结构或逐段替换同义词式复刻。
3. **短引用限度**：确有必要引用原文时，单处 ≤ 40 个汉字（英文 ≤ 25 个词），加引号并注明书名/版次/页码；不得把多段短引用拼起来还原原文；不得大段引用习题题干或解答。
4. **注明出处**：任何教材级来源必须给出可核对的书名 + 版次 + 章节/页码（§4.2 E）；给不出就只写章节级指引且**不标 `textbook`**（用 `rule` 或 `missing`），文案写「页码待核对/请教师补充页码」。绝不编造出处。
5. **不把图库图说成教材原图**：`mechanism_library/images/` 仅使用项目自建/已获许可的图片；不得从教材或网络抓图入库；73 条目前没有逐条一手出处，只能标 `自建图库`，不得宣称「教材原图/教材截图」。`index.json` 顶层 `source` 的文件级说明保留，不删改。
6. **LLM 与版权**：提示词要求模型只给短摘要与自己的解释，不要求其复述整页教材原文；模型若输出疑似长段原文，不得直接作为教材引文展示；没有 locator 的「教材原话」一律不采信（进 `unverified_claims`）。
7. **本机教材索引**：`textbook_kb.search()` 的 `snippet` 只显示 ≤ 20 字摘要（现有 `_textbook_reference` 已截断）；不得把 `kb/index.pkl` 或 PDF 原文提交进仓库、打包或公开分享。
8. **验收抽查**：新增 diff 中不得出现长段受版权原文（> 40 汉字连续引用）；所有 `textbook` 来源（如有）必须有真实可核对 locator；禁止编造书名/页码/URL/DOI（AC-04/AC-31）。

---

## 13. 后续（v0.2 候选，不在 v0.1 硬门槛）

- 给 73 条图库逐条补 `source`（书名/版次/章节，或 MRC 条目映射与授权说明），再允许 `textbook` 来源与「教材」证据等级（audit F11）。
- 修正 `_PROFILE_REAGENTS` 的化学错误与 `FAMILY_TO_MECH`/`ALIASES` 错配（audit F04/F09/F10），接入 `reagents_hazard.csv` 做真正的试剂危害筛查，把 `no_safety_screening` 换成实际筛查范围（audit F08）。
- `lab_manual.py` 报告正文与 `mechanism_refine.py` 的「每一步都有机理依据」等表述按本规范文案重写（audit F06/F07；不在 task-4 文件范围）。
- 追问引用机制图 id / 教材条目，`answer_follow_up` 返回可核对的引用（audit F11）。
- 缓存键版本化（`match_cache.py` 加 `credibility spec version`），让旧缓存自然失效。

---

## 14. 变更记录

| 版本 | 日期 | 变更 |
|---|---|---|
| v0.1 | 2026-12-20 | 初稿：来源枚举、credibility block、flags 词表、safety_notice、文案规则、前端最小展示、8 个 JSON 示例、评测约定、31 条验收项、版权规则。依据 quality_work/audit.md（F01–F12）。 |
