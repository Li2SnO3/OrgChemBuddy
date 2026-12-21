# OrgChemBuddy v3.1.0 输出可信度审计（Q1）

- **审计对象**：`github/OrgChemBuddy`，HEAD = `564b6dd483fe1f93c4a751064f09e55482c264f3`（v3.1.0 公开版；工作树干净）
- **审计日期**：2026-12-20
- **任务**：task-1「[Q1] 审计 OrgChemBuddy 当前输出的可信度缺口」
- **方式**：只读代码审查 + 本地探针（Python 3.13.14；RDKit 2026.09.3 仅临时装到 `%TEMP%\ocb_audit_deps`，未改仓库）。**全程未调用任何付费 LLM/模型接口**，所有「LLM 返回 X 会怎样」的结论均来自代码路径 + 按代码约定的 JSON 形状做的本地输入。
- **路径约定**：以下路径均相对 `github/OrgChemBuddy/`。
- **产出范围**：仅本文件。

## 0. 结论摘要（按严重度）

| # | 严重度 | 一句话 |
|---|---|---|
| F01 | 严重 | LLM 自选机理 id 被 `by_ids()` 无条件写成「高」置信（score=20），快速设计路径不做任何落地校验 |
| F02 | 高 | 「未匹配」被写成「机理库里没有对应图」；LLM 返回空 `mechanism_ids` 时根本不回退本地匹配 |
| F03 | 高 | LLM 给的 SMILES 只验「RDKit 能否解析」：非法 SMILES 原样输出 `ok:true`，名称↔结构矛盾、断链、终产物不符均不检查 |
| F04 | 高 | 条件表由反应类型子串命中经验表，多处化学上错误（羰基还原→Fe/盐酸、烯烃环氧化→KMnO4/重铬酸钾、酰胺脱水→NaOH/KOH 醇溶液），报告却写成「推荐试剂/后处理/表征」 |
| F05 | 高 | 快速设计的 `conditions` 是字符串，进入条件表后被逐字符以「；」拆开（`K；M；n；O；4；…`）；温度/时间回退规则默认值；match-route/深度设计路径条件直接丢失 |
| F06 | 高 | 报告「路线来源：Simp4Retro+OCB」硬编码，AI 快速设计也这么写；前端从不显示来源；深度设计的 `suspicions`/`unscored` 被丢弃 |
| F07 | 高 | 后端算了置信度但 UI 从未渲染；文档 3 处承诺显示；主界面没有「未经实验验证」免责声明，唯一提示只是条件表脚注 |
| F08 | 中 | 安全报告被写死为 `{"routes": []}`，危害库未被调用；注意事项只是通用句 + 关键词规则，还受 F05 的字符拆分影响 |
| F09 | 中 | `FAMILY_TO_MECH`/`ALIASES` 存在系统性错配：烷烃卤代→甲苯侧链氯化、磺化→硝化、傅克烷基化→酰基化、Curtius→Hofmann 降级、Hofmann 消除出现 Hofmann 降级 |
| F10 | 中 | 73 条机理图覆盖失衡；28.1% 模板（282/1005，27/82 family）无 family 级映射，高发的环氧化物开环 96 条模板整类缺映射 |
| F11 | 中 | 73 条条目与追问答复都无逐条出处：`index.json` 没有 source 字段，追问 LLM 回答无引用、无「无出处则不定论」边界 |
| F12 | 低 | 文档/设置页与实际能力不符：没有「暂无」文案、实际 6 列表写成 5 列；设置页调用 5 个不存在的 API；DeepSeek 下 `_parse_model()` 忽略已配置模型名 |

**若只做三件事**：① 取消 LLM 自选 id 的「高」置信（F01）；② 把「未匹配」文案改成中性并加本地回退（F02）；③ 修条件字符串 + 错误条件表（F04/F05）。这三条直接决定「学生会不会把模型猜测当教材结论、会不会照着错误条件做实验」。

---

## F01 · 严重｜LLM 自选机理 id 被硬编码为「高」置信，快速设计不做落地校验

- **位置**
  - `retro-agent/mechanism_lib.py:473-489`（`by_ids()`；:487 `"score": 20, "confidence": "高"`）
  - `retro-agent/mechanism_match_service.py:314-315`（match-route 的 LLM 解析分支直接用 `by_ids`）；`:589`（`quick_design` 只用 `by_ids`）；`:327-341`（置信度分档）
  - `retro-agent/mechanism_match_service.py:581-598`（quick_design 输出循环；不调用 `_guard_mechanisms`/`_is_reagent_prep`/generic 过滤；对比 `:318-325` 只在 `_match_parsed` 有）
- **问题**
  - `by_ids()` 对任意被 LLM 选中、且恰好存在于图库的 id，无条件给 `score=20`、`confidence="高"`。它不核对反应类型、官能团、关键词，也不与本地 `match_step()` 的分数对照。
  - `quick_design()` 的机理图 100% 来自第二步 `_ai_mechanism_analysis()` 让模型自选的 `mechanism_ids`（`mechanism_match_service.py:579-589`）；这一步没有任何 guard。模型把「硝化」配成 SN2 图，也会被显示为高置信。
  - `_match_parsed()` 只要 LLM JSON 里带 `mechanism_ids` 键就使用它（不管是否为空），不跑本地匹配。
  - 本地探针：`mechanism_lib.by_ids(["ozonolysis"])` → `[{'score': 20, 'confidence': '高', ...}]`；同一「苯→硝基苯、反应类型 硝化」走本地 `match_step` 只有 12 分「中」，走 LLM id `["nitration"]` 就变成 20 分「高」。
- **会怎样误导学生**
  - 学生把「模型从目录里挑的图」读成「高置信度、系统已核验的教材结论」；「模型猜测」与「教材结论」被同一个「高」字合并。
  - 「置信度」没有统计含义：它只是规则分档（`score≥20/≥10/<10` → 高/中/参考），并非概率；而 LLM 自选的 id 被直接放到最高档，等于让模型给自己打分。
- **最小修复建议**
  1. `by_ids()` 不写 `confidence`/`score`；返回 `confidence: "AI 自选·未复核"`、`score: None`，并加 `match_source: "llm"`。
  2. `quick_design()` 对 LLM 自选 id 做本地校验：至少用 `match_step()`（无 template 也可以）或 `_guard_mechanisms(reaction_type, items)` 检查相容性；不通过则标「未复核」或丢弃。
  3. 只有由本地可复核证据（family/keyword/delta 命中）产生的分数才允许标「高/中/参考」；把字段改名为 `match_level` 并写入生成规则说明。
- **可验证的验收标准**
  - 断言 `mechanism_lib.by_ids(["ozonolysis"])[0].get("confidence") != "高"`（且带 `match_source == "llm"`）。
  - 构造 `_match_parsed` 输入：LLM 返回 `reaction_type="硝化", mechanism_ids=["nitration"]` 的步骤，若本地校验分只有 12（「中」），输出不得为「高」。
  - 构造 `quick_design` 输入：LLM 返回 `reaction_type="硝化", mechanism_ids=["sn2"]`，API 响应中该步 `mechanisms[0]` 不得 `confidence=="高"`（必须标注未复核或为空）。

---

## F02 · 高｜「未匹配」被说成「机理库里没有」，LLM 留空时不回退本地匹配

- **位置**
  - `retro-agent/static/mechanism_match.html:689`：`未匹配：机理库里没有对应这一步的机理图。`
  - `retro-agent/mechanism_match_service.py:314-315`（`if "mechanism_ids" in st: items = mechanism_lib.by_ids(...)`，空数组也照走）
  - `retro-agent/mechanism_match_service.py:589`（`quick_design` 只 `by_ids(info.get("mechanism_ids"))`，没有 `match_step` 兜底）
  - 文档同类承诺：`docs/README_APP.md:87,144,228`、`README.md:12`、`首次使用说明.txt:44,61`
- **问题**
  - 「未匹配」的真实原因至少有四种：① LLM 返回空 `mechanism_ids`（提示词明确允许「没有真正对应的条目就留空数组」）；② LLM 返回了不存在的 id（`by_ids` 静默忽略）；③ 本地 `match_step` 的 ≥5 分阈值或 `_guard_mechanisms` 被滤空；④ 图库确实没有。只有④成立时这句话才为真。
  - LLM 分支和 `quick_design` 在当前实现下根本不会调用本地 `match_step()` 做兜底；`_analyze_route_uncached` 对中文名路线也是直接 `_llm_parse` → `_match_parsed`（`mechanism_match_service.py:203-223`）。因此学生看不到「系统其实能匹配」。
  - 本地探针：LLM 形状的两步 `苯→硝基苯（mechanism_ids=["nitration"]）`、`硝基苯→苯胺（mechanism_ids=[]）` 调 `_match_parsed`，第 2 步 `mechanisms=[]`；而对同一步单独调 `mechanism_lib.match_step(step, limit=4)` 返回 `nitro_reduction`（Béchamp 还原）`score=39`。图库有图，界面却说「机理库里没有」。
- **会怎样误导学生**
  - 学生以为「教材/图库没有这个反应」而停止查证；也可能误以为系统已经完整检索过，只是「没有收录」。
  - 教师端看不出这是模型漏选，会误判为学生输入错误或图库缺失。
- **最小修复建议**
  1. 前端文案改成中性：「未匹配到机理图（可能：图库未收录 / 模型未选中 / 自动匹配未命中）」，不要断言图库没有。
  2. `_match_parsed()` 中当 `mechanism_ids` 为空、或 `by_ids` 全被过滤掉时，回退 `mechanism_lib.match_step(step, limit=4)`；响应加 `match_mode: "llm"|"local_fallback"|"none"`。
  3. `quick_design()` 每步同样跑本地 `match_step` 作为候选/兜底；只有本地也为空时才显示「图库暂无对应条目」。
  4. 同步修改 README/使用说明的「暂无」「不硬配」等表述。
- **可验证的验收标准**
  - 上述探针输入下，第 2 步返回非空 `mechanisms`（含 `nitro_reduction`），或返回 `fallback_used: true` 的本地候选；不得返回空数组并显示「机理库没有」。
  - `Select-String -Path retro-agent/static/mechanism_match.html -Pattern "机理库里没有对应"` 无结果。
  - 新单测覆盖 `mechanism_ids=[]` 与 `mechanism_ids=["not_exist_id"]` 两种情形：若本地可匹配，result 必须非空。

---

## F03 · 高｜LLM 给的 SMILES/反应步骤只验「能否被 RDKit 解析」：非法结构原样 `ok:true`，名称、衔接、终产物都不验

- **位置**
  - `retro-agent/mechanism_match_service.py:296-297`（`canonicalize_smiles(...) or st.get(...)`：非法 SMILES 回退原字符串）
  - `retro-agent/mechanism_match_service.py:559-560`、`:567`（`quick_design` 只看 `canonicalize_smiles` 与 `Chem.MolFromSmiles` 是否可解析 → `drawable`）
  - `retro-agent/mechanism_match_service.py:581-598`（直接输出，无任何一致性/连续性检查）
  - `retro-agent/mechanism_match_service.py:165-187`（`_llm_parse` 只有提示词要求，无结构校验）
  - 对比：`retro-agent/agent_runtime.py:268-336,1057-1076` 的 `_llm_route_suspicions()` 只在深度设计的 LLM 路径做很有限的检查（末产物一致 + 丙二酸碳数），快速设计不调用；`agent_api.py:451-458` 也不返回这些 flag
  - 前端破图：`retro-agent/static/mechanism_match.html:672-677,695-698`（`s.drawable===false` 才走文字兜底；`_match_parsed` 的 step 没有 `drawable` 字段，于是仍生成 `/api/structure?smiles=` 的 `<img>`）
- **问题（本地探针）**
  1. `_match_parsed([{substrate_smiles:"c1ccccc1", product_smiles:"NOT_A_SMILES(((", ...}])` → **`{"ok": true, "steps":[{..., "to_smiles":"NOT_A_SMILES(((", ...}]}`**。非法 SMILES 不报错，不剔除，直接成为输出；前端再去画就会 400 破图。
  2. `_match_parsed([{product_name:"苯甲醇", product_smiles:"COc1ccccc1"（苯甲醚）, ...}])` → `ok:true`，原样接受。代码从不把「名称」与「结构」互相验证，也不比对 LLM 两处输出是否指向同一分子。画出的结构式是苯甲醚，标题写「苯甲醇」。
  3. `quick_design()` 不检查：第 i 步 `to_smiles` 是否等于第 i+1 步 `from_smiles`；最后一步产物是否等于用户请求的目标；跨步原子/元素收支；每步 `reaction_type` 与结构变化是否一致。独立生成的 JSON steps 被串成一张「路线图」。
  4. `_ai_mechanism_analysis()` 基于这些未校验的 SMILES 再让模型选机理 id（`:463-505,579`），错误会顺着链路放大。
- **会怎样误导学生**
  - 结构式被画出来，本身就会给学生强烈的「系统已经核对过结构」的暗示；名称与结构不一致、断链、终产物不对都会被图形化包装成「一条可信的合成路线」。
  - 破图会被当成「浏览器/网络问题」，而不是「LLM 给了非法 SMILES」。
- **最小修复建议**
  1. `_match_parsed()` 遇到 canonical 失败必须记 `invalid_smiles` 并让该步带 error（或整体 `ok:false`）；不得 `or 原字符串`。给两条路径统一补 `drawable` 布尔字段并在 UI 显式展示「SMILES 非法/无法绘制」。
  2. `quick_design()` 增加硬校验：名称→SMILES 查表核对（命名的常见名可查 `common_names_zh.csv`/`name_map.csv`，查不到则标「未能验证名称与结构一致」）；相邻步骤衔接；终产物 == 请求目标；至少元素/碳数收支（可复用 `fg_validate_route`）。结果写进 `warnings[]` 并在结果顶部以红色警示。
  3. 对 `warnings` 非空的路线：UI 不得给出「路线图」式的无条件展示；报告中同样标注。
- **可验证的验收标准**
  - 单测：`_match_parsed` 收到 `product_smiles="NOT_A_SMILES((("` 必须 `ok:false` 或该步带 error 被剔除（绝不得 `ok:true` + 原串出现在 `steps`）。
  - 单测：`product_name="苯甲醇"` 与 `product_smiles="COc1ccccc1"` 同时出现时必须产生 `warnings`（名称结构不一致 / 无法验证），不得静默通过。
  - 单测：构造两步 quick_design，步1 `to_smiles` ≠ 步2 `from_smiles`（或末产物≠请求目标），响应 `warnings` 非空；前端（DOM/静态检查）有对应警示元素。
  - 所有 `steps` 输出恒有布尔 `drawable` 字段；`drawable=false` 时页面不出现 `/api/structure?smiles=` 的 `<img>`。

---

## F04 · 高｜条件表是「反应类型子串 → 固定经验表」：多处化学上错误，报告仍写成可执行的「推荐试剂/后处理/表征」

- **位置**
  - `retro-agent/experiment_design.py:107-134` `_PROFILE_ALIASES`（首个子串命中；`:120` `"还原"`、`:121` `"氧化"` 这类泛词会截胡更具体类型）
  - `retro-agent/experiment_design.py:137-168` `_PROFILE_REAGENTS`（按 profile key 固定给试剂）
  - `:212-228` `_profile_for()`；`:547-600` 写入 step 行；`:636` note
  - `retro-agent/lab_manual.py:193-231`（「四、实验步骤」的 **推荐试剂 / 推荐溶剂 / 温度 / 时间 / 后处理 / 表征**）、`:133`（「经教师审核后带进实验室」）
  - `retro-agent/static/mechanism_match.html:730-739`（表格 + 12px note）
- **问题（本地 `_profile_for()` 探针）**
  - `reaction_type="烯烃环氧化"` → 命中 `氧化` → 推荐试剂 **「KMnO4 或 K2Cr2O7/H2SO4」**、溶剂「水（或丙酮/水）」、温度「加热回流或 0–25 °C」、时间 1–3 h、后处理抽滤/重结晶。环氧化应使用 mCPBA/过氧酸等；KMnO4/重铬酸会把烯烃氧化/裂解。这是会做坏实验的错误。
  - `reaction_type="羰基还原"` → 命中 `还原` → 推荐试剂 **「Fe/盐酸（或 Fe/NH4Cl）」**、乙醇/水、回流。羰基还原应 NaBH4/LiAlH4；Fe/HCl 是硝基还原的 Béchamp 条件。
  - `reaction_type="酰胺脱水"` → 命中 `脱水` → `elimination` → 推荐试剂 **「NaOH/KOH 醇溶液」**、乙醇、加热回流。脱水成腈应 P2O5/SOCl2 等，NaOH/KOH 是酰胺水解条件。
  - `反应类型="氧化"`、`"还原"` 作为泛词会分别给出 KMnO4/K2Cr2O7 与 Fe/盐酸；只要字符串里出现这两个字，任何具体反应都可能拿到同一组。
  - 表格「试剂」列的 `reagents_text` 不是来自该步实际条件或路线，而是 `_PROFILE_REAGENTS.get(profile["key"])` 的固定文本（`experiment_design.py:597`）。它看起来像「从路线推出的条件」，实际只是「反应类型字符串 → 固定模板」。
  - note 确实存在（`experiment_design.py:636`：「条件为规则建议值，需教师按本校教材与实验室实际情况审核；不预测产率」），但只在条件表上方一行 12px 灰字（`mechanism_match.html:732`）；同一组值在可打印报告里换成「推荐试剂/推荐溶剂/温度/时间/后处理/表征」的成文实验步骤，副标题还写「经教师审核后带进实验室」。
  - 没有任何用量/浓度/当量，没有试剂级安全信息（见 F08）。
- **会怎样误导学生**
  - 最坏情况：学生把「羰基还原：Fe/盐酸」「烯烃环氧化：KMnO4/重铬酸钾」「酰胺脱水：NaOH/KOH 醇溶液」当成可执行方案带进实验室。
  - 即使不出事，学生也会以为这些具体条件是从该路线/该反应推导出来的，而不是一条按关键词抓取的通用模板；报告版式越正式，误导越强。
- **最小修复建议**
  1. 泛词（氧化/还原/取代/加成/缩合/卤代/脱水）不再直接落表；必须先命中专属反应类型；命中不了就返回「无专属规则建议」，不要用宽泛 profile 顶上。
  2. 请化学教师复核整张 `_KNOWN_PROFILES` 与 `_PROFILE_REAGENTS`，至少改正：羰基还原→NaBH4/LiAlH4；烯烃环氧化→mCPBA 等过氧酸；酰胺脱水→P2O5/SOCl2。
  3. 报告改口径：删去/降级「推荐试剂/推荐溶剂/后处理/表征」的祈使写法，改成「规则建议值（待教师确认）」；把 note 放到每一步之前，而不是表格脚注；「实际条件（来自模型/模板）」与「规则兜底值」分栏标注来源。
  4. 每个 profile 增加 `source` 字段（经验规则/教材章节），并在表/报告中显示。
- **可验证的验收标准**
  - 表驱动单测：`_profile_for(reaction_type="烯烃环氧化")` 不得返回 `key="oxidation"` 的 KMnO4/K2Cr2O7 建议；`"羰基还原"` 不得返回 `"Fe/盐酸"`；`"酰胺脱水"` 不得返回 `"NaOH/KOH 醇溶液"`；`"氧化"`/`"还原"` 泛词应返回「无专属规则建议」。
  - 报告 HTML 中上述 profile 的「推荐试剂」文本与单测一致。
  - 若保留规则建议：报告与条件表中都能看到「规则建议/非文献值」原文（HTML 字符串断言），且不是仅在条件表脚注一处。

---

## F05 · 高｜快速设计的条件/温度/时间被逐字符拆开或丢失：`K；M；n；O；4；…`

- **位置**
  - `retro-agent/mechanism_match_service.py:572` 与 `:595`：`quick_design` 的 `conditions` 是**字符串**（`str(s.get("conditions") or "")`）
  - `retro-agent/agent_api.py:203`（conditions 端点 `"conditions": s.get("conditions") or []`，保留字符串）、`:216`；`:252`、`:261`（lab-manual 同一写法）
  - `retro-agent/experiment_design.py:231-232` `_parse_conditions(conditions)` 只接受 list：`text = " | ".join(conditions or [])` 对字符串按**字符** join
  - `retro-agent/experiment_design.py:547-549`（`text = " ".join([str(c) for c in conditions])` 同样按字符）、`:596`（`"；".join(str(c) for c in conditions)`）
  - `retro-agent/lab_manual.py:199-214`（`row["conditions"]` 直接进反应箭头）、`:240`（危害关键词判断）
  - 对照 `retro-agent/mechanism_match_service.py:311`（`_match_parsed` 的 step 一律 `reaction_condition: []`，条件彻底丢失）；`retro-agent/agent_api.py:417-424`（`complete_route` 不传 reaction_condition，也不传 reaction_template）
- **问题（本地探针，用 quick_design 形状的 step）**
  - 输入 `conditions="KMnO4，H2O，回流，3 h"`（字符串）→ 条件表输出：
    - `conditions: "K；M；n；O；4；，；H；2；O；，；回；流；，；3； ；h"`
    - `temperature: "加热回流或 0–25 °C"`（规则默认）
    - `time: "1–3 h"`（规则默认）
  - 同一条 condition 以 list 传入时则能解析出 `回流`、`3 h`。生成的 lab manual HTML 里 `<div class='rxn-cond'>` 就是被拆开的字符串；`lab_manual.py:242-253` 的 `"混酸"/"高锰酸钾"` 等关键词也因此无法命中（字符间被「；」隔开）。
  - 已复现的报告片段（两步：硝化/还原）：`浓；H；N；O；3；/；浓；H；2；S；O；4；，；0；-；5；℃；，；0；.；5； ；h` 和 `F；e；，；H；C；l；，；回；流；，；2； ；h`。
  - 温度正则只认 `°C`（U+00B0 + C），prompt 示例/AI 常用的 `℃`（U+2103）不匹配：`_parse_conditions(["0-5℃"])` 返回空 `temp`，`["0-5°C"]` 返回 `0 ~ 5 °C`。
  - match-route 返回的 step 没有 `conditions` 字段（`mechanism_match_service.py:342-351`），conditions/lab-manual 端点就写「（路线未给出，建议按教材条件）」（`experiment_design.py:596`）：即使模型给了条件，「已有路线」和「深度设计」路径也不会把它带进表；`complete_route` 也把 `reaction_template` 丢掉了（`agent_api.py:417-424`）。
- **会怎样误导学生**
  - 报告箭头上的 `浓；H；N；O；3；…` 会让学生/教师立刻觉得整个产品不可靠。
  - 更隐蔽的伤害：看到 `0–25 °C / 1–3 h` 会以为那是模型给的真实条件，实际上是规则模板兜底；流程看起来「有结果」，但模型的真实条件已经丢了。
- **最小修复建议**
  1. 在 `agent_api.py` 的 `/api/mechanism/conditions` 与 `/api/mechanism/lab-manual` 入口先做类型归一：`conditions` 若为 `str` → `[str]`（或按中文逗号/分号拆 list）；`experiment_design` 与 `_parse_conditions` 内部同样防御 `str`。
  2. `_parse_conditions` 兼容 `℃` → `°C`（`.replace("℃","°C")`）。
  3. `_match_parsed` / `complete_route` 保留原始 `reaction_condition`（不要置空、不要丢 template）；条件表区分「实际条件（来自模型/模板）」与「规则兜底」并用不同样式标注来源。
  4. 加 API 层测试：`conditions` 端点同时接受 list 与 str；报告 rxn-cond 与输入逐字一致（`℃` 可标准化）。
- **可验证的验收标准**
  - 用字符串 `conditions="KMnO4，H2O，回流，3 h"` 的 quick_design step 调 `/api/mechanism/conditions`：输出 `conditions` 不含「；」分隔的单字符（正则如 `(^|；).；.；` 不匹配）；`temperature` 为「回流」、`time` 为「3 h」等解析值，而非规则默认。
  - lab manual HTML 的 `rxn-cond` 文本等于输入条件（允许 `℃→°C` 标准化），不出现 `浓；H；N；O`。
  - list 与 str 两种输入得到同一解析结果（回归单测）。
  - match-route / complete 路径下 `conditions` 不再恒为「路线未给出」。

---

## F06 · 高｜路线来源/未评分/可疑标记在 UI 与报告中丢失：AI 快速设计被写成 `Simp4Retro+OCB`

- **位置**
  - `retro-agent/lab_manual.py:88`（`route_source = "Simp4Retro+OCB"` 硬编码）、`:97`（`<title>…Simp4Retro+OCB`）、`:141-143`（报告 meta：「路线来源：…」「知识库：论文模板+OCB机理库」）
  - `retro-agent/mechanism_match_service.py:603`（quick_design → `source: "AI 快速设计"`）；`retro-agent/agent_api.py:454`（complete_route 把 `route.source` 返回给前端）
  - `retro-agent/static/mechanism_match.html:682-703`（`render()` 不读取 `source`；全文没有任何 `source`/`d.source` 引用）
  - `retro-agent/agent_api.py:387-400`（complete_route 只按 `source != "llm"` 选第一条非 llm 路线；`suspicions`/`unscored`/`constraint_unmet` 都不看）、`:451-458`（响应没有 suspicions/unscored）
  - `retro-agent/agent_runtime.py:1057-1076`（suspicions 生成：碳数不匹配、SMILES 解析失败、末产物不符等）、`:1382-1386`（`r["source"]="llm"`、`r["unscored"]=True`）、`:1389`
  - `docs/README_APP.md:26`（把「实验报告路线来源统一显示为 Simp4Retro+OCB」当版本特性）
  - `retro-agent/mechanism_refine.py:141-147`（「每一步都有机理依据」）
- **问题**
  - `/api/mechanism/quick-design` 的 `source: "AI 快速设计"` 从未被渲染；`/api/route/complete` 的 `source` 同样未用。学生无法区分：整条 LLM 设计、模板引擎路线、还是 LLM 补全。
  - `lab_manual.generate_lab_manual()` 完全忽略传入路线的 `source`；用 AI 快速设计路线生成的报告也写「路线来源：Simp4Retro+OCB · 生成工具：Simp4Retro+OCB · 知识库：论文模板+OCB机理库」。本地探针生成的 HTML 已复现这一行。
  - 深度设计（`/api/route/complete`）走 `pipeline.run_query → RetrosynthesisAgent` 时会算 `suspicions`（`agent_runtime.py:1057-1076`）并标 `unscored`；`complete_route` 把 `route` 转为 `parsed` 时只取 SMILES/reaction_type（`:409-424`），响应也不含这些字段；有可疑点的 LLM 路线照样当正常路线展示。`complete_route` 也忽略 `constraint_unmet`，不读 `recommended_route`。
  - `mechanism_refine` 把「有匹配到机理图」说成「每一步都有机理依据」，把「有图」偷换成「路线有依据」。
- **会怎样误导学生**
  - 把一条纯 LLM 生成、未经评分的路线冒充成「Retro-Learn 引擎 + 论文模板库」的产物，抬高可信度；教师看到报告的「路线来源」会误以为有模板库兜底。
  - 学生看不到「未评分/可疑」，不知道某一步的碳数不对、终产物不符，容易照单全收。
- **最小修复建议**
  1. `lab_manual` 用真实 `route["source"]`（以及 synthetic 中的 `source`）填报告「路线来源」：`AI 快速设计`→「AI 直接设计（LLM，未评分，待审核）」；`llm`→「LLM 补全（未评分）」；`simpretro`/`mechanism-match` 等按实际；「论文模板+OCB机理库」只在确实用到模板时出现，否则写「机理图库（73 条）」。未知就写「未知」。
  2. `complete_route` 响应带 `source`、`unscored`、`suspicions`、`constraint_unmet`；有 `suspicions` 时不得静默当正常路线展示（至少顶部醒目警示；可选直接拒绝）。
  3. 前端路线图上方显示来源徽章 + 「AI 设计（未评分）」/可疑点列表；机理卡显示来源与分数（见 F07）。
  4. `mechanism_refine.coverage_text` 改「有匹配到机理图 X/Y 步」；不要写「每一步都有机理依据」。
- **可验证的验收标准**
  - 用 `source="AI 快速设计"` 的 steps 调 `/api/mechanism/lab-manual`，HTML 不得含「路线来源：Simp4Retro+OCB」。
  - 构造带 `suspicions=["final_product_mismatch"]` 的 route 走 `complete_route`：JSON `suspicions` 非空，且页面/报告可见警示；或该 route 被拒。
  - `Select-String —Path retro-agent/static/mechanism_match.html —Pattern "source"` 有渲染；页面/报告能读到「AI 快速设计」等来源字样。
  - `grep "每一步都有机理依据" retro-agent/mechanism_refine.py` 无结果。

---

## F07 · 高｜「置信度」与「未经验证」在界面上不可见，文档 3 处却承诺显示；免责声明只在条件表脚注和报告底部

- **位置**
  - `retro-agent/static/mechanism_match.html:55-58`（定义了 `.conf/.conf.high/.conf.mid/.conf.low` 样式，但全文没有任何 `confidence` 的引用；`render()` :684-703 的卡片 caption 只有 `m.title`、`m.group`）
  - `:582-584`（追问回答 `bubble.textContent=d.answer` 直接落气泡）、`:890-900`（刷新后从 localStorage 恢复也只 `render` 旧 steps）
  - `:732`（全文唯一的不确定提示：条件表的 `design-note`，「条件为规则建议值，需教师审核」）；`:741`（条件表生成失败时连这句也没有）
  - 承诺显示：`docs/README_APP.md:7,83`、`README.md:12`、`首次使用说明.txt:8`
  - 实测：`mechanism_match.html` 中 `置信度|confidence|未经|仅供参考|免责|AI 生成` 命中数 = **0**
  - `retro-agent/mechanism_match_service.py:420-460`（`answer_follow_up`：只给模型 `route_text` + steps 里的机理**标题**；提示词「只根据给出的路线和步骤回答，不要编造不存在的步骤；需要解释机理时按电子转移/中间体讲清楚」——没有引用要求、没有「无图/无出处就说不知道」）
- **问题**
  - 后端确实算出了 `confidence`（高/中/参考），但没有任何前端渲染路径；文档与《首次使用说明》把它写作核心卖点。用户永远看不到。
  - 主页面没有「路线/机理为 AI 或规则生成、未经实验验证、需教师审核」的常驻声明；「规则建议值」那句只在条件表上方且只在条件表成功生成时出现；追问的 LLM 回答没有出处引用、没有不确定性说明，可直接生成与图库无关的机理解释。
- **会怎样误导学生**
  - 用户以为系统提供了置信度/核验，实际看不到任何可信度信息；「有图/有回答」被默认等同「有依据」。
  - 学生把 AI 气泡里的机理解释当成有出处的教材结论，甚至引用进作业/报告。
- **最小修复建议**
  1. `render()` 的机理卡 caption 渲染 `conf` 徽章 + 来源标签（LLM 自选·未复核 / 本地匹配 + 分数）；或在结果顶部集中显示。
  2. 在结果区顶部、追问气泡、报告中固定显示「AI/规则生成，未经实验验证，需教师审核」——不是仅条件表 note。
  3. 追问提示词加：只基于已给机理图/步骤；图库没有就明说；引用条目 id；回答尾部标注「AI 生成，待核对」。
  4. 先改文案再宣称：`docs/README_APP.md:7,83`、`README.md:12`、`首次使用说明.txt:8` 与 UI 对齐。
- **可验证的验收标准**
  - `Select-String -Path retro-agent/static/mechanism_match.html -Pattern "confidence"` 至少出现在渲染模板中（非仅 CSS）。
  - DOM/可达性快照（或静态检查 `render` 输出字符串）中每个机理卡有「高/中/参考」或「未复核」徽章 + 来源；
  - 页面（不含条件表）存在「未经实验验证 / AI 生成 / 需教师审核」字样；
  - 三份文档中对 UI 的描述与实现一致（人工 checklist 逐条签核）。

---

## F08 · 中｜安全筛查被硬编码为空：`safety_report={"routes": []}`，危害库在路线流程里从未被调用

- **位置**
  - `retro-agent/agent_api.py:339`：`safety_report={"routes": []}`（写死空）
  - `retro-agent/safety_check.py:377` `build_safety_report()` 存在，但当前 agent_api 流程里没有调用点（全局 grep 仅定义 + `__main__`）
  - `retro-agent/data/reagents_hazard.csv`（含强腐蚀/致癌/强氧化/CAS/SDS 提示）在 mechanism 流程里未被引用；`retro-agent/hazard_db.py` 也未被 import 使用
  - `retro-agent/lab_manual.py:78-85`（`safety_routes=[]` → 无 safety_route）、`:233-260`（注意事项 = 通用两句 + 按 reaction_type/conditions 关键词的规则）
  - `retro-agent/lab_manual.py:240,242-253`（`cond = str(row.get("conditions") or "")`，受 F05 字符拆分影响，`"混酸"/"高锰酸钾"` 等关键词会因被「；」隔开而漏判）
- **问题（本地探针）**
  - 生成两步（硝化/还原）预习报告，「五、注意事项」只有 4 条：两条通用安全句 + 「涉及浓硫酸-浓硝酸混酸…」+「涉及还原/加氢…」；没有按实际试剂（浓硫酸、重铬酸钾、高锰酸钾、Fe/HCl 等）从 `reagents_hazard.csv` 拉取 CAS、危害级别、储存/废液要求。
  - `build_safety_report` 未被调用；即使被调用，`safety_report={"routes": []}` 也让它读不到任何东西。
  - 报告副标题写「课前完成，经教师审核后带进实验室」（`lab_manual.py:133`），底部有「AI 自动生成…必须经任课教师审核后可用于教学；不系统预测产率」（`:266`），但**没有任何一句说明「未做/已做试剂安全筛查」**。
- **会怎样误导学生**
  - 学生看到一份带「五、注意事项」章节的正式预习报告，会以为系统已针对这条路线核查过安全风险；实际只有通用守则 + 关键词泛化句；具体危险试剂可能没有任何对应提示（例如 profile 里推荐的重铬酸钾、KMnO4）。
  - 风险更高的是 F04 的错误试剂推荐（Fe/盐酸、KMnO4）叠加本项：报告既不安全，也没有真正的 hazard 级提示。
- **最小修复建议**
  1. `agent_api.py:339` 改为调用 `safety_check.build_safety_report(design_or_synthetic)`（传入真实 route），或至少按每步 `reagents` + `_PROFILE_REAGENTS` 查 `reagents_hazard.csv`，把 hazard 行输出到报告。
  2. 在报告显著位置写「本报告已完成/未完成试剂危害筛查（范围：…）」；没有 safety 数据时明确写「未进行试剂安全筛查」。
  3. 修 F05，让条件文本关键词可命中；危害判断同时按 reaction_type × 实际 profile 试剂 双通道。
  4. 报告中列出具体危险试剂条目（如 重铬酸钾：致癌；浓硫酸：强腐蚀）与废液要求。
- **可验证的验收标准**
  - 断言 `agent_api` 调用 `lab_manual.generate_lab_manual` 时传入的 `safety_report["routes"]` 非空（monkeypatch/spy）。
  - 生成报告 HTML 含至少一条来自 `reagents_hazard.csv` 的试剂级提示（如「重铬酸钾 / 致癌」或「浓硫酸 / 强腐蚀」）并含「安全筛查」字样。
  - 空 safety 数据时报告必须出现「未做安全筛查」字样。

---

## F09 · 中｜`FAMILY_TO_MECH` / `ALIASES` 系统性错配，会把别的反应的机理图当命中

- **位置**
  - `retro-agent/mechanism_lib.py:25-95` `FAMILY_TO_MECH`，其中：
    - `:56` `alkane_halogenation → ["30"]`（30 =「苯的侧链反应：自由基取代（甲苯氯化）」，不是烷烃卤代 68/69）
    - `:60` `aromatic_halogenation → ["05","15"]`（15 =「苯的硝化」）
    - `:61` `aromatic_sulfonation → ["15"]`（磺化 → 硝化图）
    - `:63` `friedel_crafts_alkylation → ["14"]`（酰基化图）
    - `:72` `amide_dehydration → ["63"]`（酰胺的制备，方向相反）
    - `:74` `curtius_rearrangement → ["58"]`（Hofmann 降级）
    - `:85` `alkyne_electrophilic_addition → ["17","24"]`（17 =「炔烃水合」）
  - `retro-agent/mechanism_lib.py:240` 与 `:243`：`("hofmann", ["hofmann_elimination"])`（71）和 `("hofmann", ["58"])`（Hofmann 降级）同时存在，`_alias_ids()`（`:252-257`）取并集 → 「Hofmann 消除」同时命中两个图
  - 使用方：`retro-agent/mechanism_refine.py:57-80`（用 `match_step` 给候选路线打分排序）、`mechanism_lib.match_result()`、以及任何带 `reaction_template` 的 `match_step` 调用
  - `retro-agent/mechanism_refine.py:141-147`（「每一步都有机理依据」）
- **问题（本地 `match_step` 探针，用每个 family 的首个模板 + 真实 rtype）**
  - `alkane_halogenation`（甲烷氯化）→ 首选 `苯的侧链反应-自由基取代-甲苯氯化` 12 分，高于真正的 `烷烃自由基卤代` 11 分与 `选择性` 11 分；
  - `aromatic_sulfonation`（苯磺化）→ 仅 `nitration 苯的硝化` 13 分；
  - `friedel_crafts_alkylation` → `fc_acylation Friedel-Crafts 酰基化` 24 分；
  - `amide_dehydration` → `酰胺的制备` 18 分（随后 `_match_parsed` 的「脱水」guard 可能滤掉 → 「未匹配」）；
  - `curtius_rearrangement` → `hofmann-降级-酰胺-伯胺` 12 分；
  - `reaction_type="Hofmann 消除"` → 结果 `[hofmann_elimination 13, hofmann-降级-酰胺-伯胺 11]`；`"Hofmann 消除"` 字样（带空格）时甚至 **hofmann-降级 11 排第一**、hofmann_elimination 10 排第二。
  - 说明：v3.1.0 的可见 `_match_parsed` 路径强制 `reaction_template=""`（`mechanism_match_service.py:312`），所以 family→mech 目前主要经 `mechanism_refine` 的路线排序与旧 `match_result` 生效；`ALIASES` 冲突则在 `match_step` 返回里直接出现。一旦把 template 接回匹配主链（或修 `_match_parsed` 保留 template），上述错配会直接显示给学生。
- **会怎样误导学生**
  - 页面/评分给出张冠李戴的机理图；「有图 = 有依据」的评分把这些图算成路线加分。
  - Hofmann 消除 vs Hofmann 降级只差一个字，学生很难发现第二个结果是错的。
- **最小修复建议**
  1. 逐条复核 `FAMILY_TO_MECH`；一个 family 没有真正对应机理时删掉映射（宁可空）：至少先删除 `aromatic_sulfonation`、`friedel_crafts_alkylation`、`amide_dehydration`、`curtius_rearrangement`、`alkyne_electrophilic_addition` 中错的那部分，并重选 `alkane_halogenation` 的 30。
  2. ALIASES 去重并按反应名区分：`hofmann`→只指 71；酰胺重排才指 58。把 `"hofmann"` 这类短关键字改用更具体的中英文短语并按反应类型消歧。
  3. 对 `match_step` 加「相关性 gate」（family 的官能团/产物类型必须沾边），并加 fixture 单测。
  4. `coverage_text` 改为「有匹配机理图 X/Y 步」。
- **可验证的验收标准**
  - fixture 单测：`alkane_halogenation`（对应模板 + `烷烃卤代`）首选必须 68/69 而不是 30；`aromatic_sulfonation` 不得返回 `nitration`；`friedel_crafts_alkylation` 不得返回 `fc_acylation`；`curtius_rearrangement` 不得返回 `hofmann-降级-酰胺-伯胺`；`reaction_type='Hofmann 消除'` 结果不得含 `hofmann-降级-酰胺-伯胺`。
  - `FAMILY_TO_MECH` 全表逐条签核清单（教师/作者）并留档。

---

## F10 · 中｜73 条图库覆盖严重失衡：28.1% 模板无 family 级映射，整类常见反应缺图

- **位置**
  - `retro-agent/mechanism_library/index.json:18-30`（`group_counts`：含氮 2 / 含硫 1 / 炔烃 1 / 有机金属 3 / 烷烃 3 / 卤代 4，vs 醇·酚·醚 16 / 醛·酮 12 / 羧酸 11 / 芳香 10）
  - `retro-agent/mechanism_lib.py:126-132`（主动 pop 掉 `epoxide_opening`、`ether_synthesis`、`amine_alkylation`、`nitrile_hydrolysis`、`alkyne_formation`、`carbonyl_alpha_halogenation` 等）
  - `retro-agent/mechanism_lib.py:25-95`（剩余映射）
  - `retro-agent/mechanism_match_service.py:317`（`match_step(..., limit=4)`，只有 ≥5 分才入列）；`:327-337`（<10 分也作为「参考」展示）
  - `retro-agent/mechanism_lib.py:462-470` `catalog(limit: int = 80)`（只把前 80 条给 AI；当前 73 条刚好全给，图库增长后会静默截断）
  - `retro-agent/static/mechanism_match.html:689`（未匹配文案，见 F02）；`static/mechanisms.html` 图库页没有「覆盖/未覆盖」清单
- **数据（本地统计 `data/template_families.json` × `FAMILY_TO_MECH`）**
  - 1005 个模板、82 个 family；`FAMILY_TO_MECH` 仅覆盖 56/82 个 family，对应 723/1005 模板（71.9%）；**282/1005（28.1%）个模板所属 family 无直接机理映射**。
  - 未映射高发（模板数）：`epoxide_opening` 96、`ether_synthesis` 30、`carbonyl_alpha_alkylation` 22、`heterocycle` 20、`carbonyl_alpha_halogenation` 18、`carbonyl_nitrogen_addition` 17、`alkene_oxidation` 16、`amine_alkylation` 11、`elimination_amine` 9、`amine_or_amide` 9、`alkyne_formation` 6、`nitrile_hydrolysis` 4、`alkene_hydration` 3、`alkyne_deprotonation` 1 等 26 个。
  - 用只带 `reaction_type` 的 step 探测（即 `_match_parsed` 在没有 template 时的真实形态）：`环氧化物开环`、`醚合成`、`烯烃环氧化`、`胺的烷基化`、`羰基 α-卤代`、`炔烃生成`、`腈水解`、`芳环加氢` 全部 `[]`；`烯烃水合` 只命中 `alkyne_hydration`（5 分，错的）→ 若照常展示就是假阳性。
  - 分布失衡：11 类里有 4 类只有 1–2 条；含氮 2（硝基还原、Hofmann 消除）、含硫 1、炔烃 1、有机金属 3 是整个类别级别的薄。
- **会怎样误导学生**
  - 学生会以为「这个反应没有机理」；反过来，任何一个 5 分的弱命中（如把炔烃水合图配给烯烃水合）都会被当成命中。
  - 含氮/含硫/炔烃/有机金属章节的路线更频繁落到 LLM 自选或空白；教师若把「73 张覆盖本科常见反应」当真（`docs/README_APP.md:119`），会高估覆盖。
- **最小修复建议**
  1. 提供并展示「覆盖清单」：按反应类型/family 列已收录/未收录；结果处显示「该反应类型未收录」而不是「机理库没有」。
  2. 对最高频未映射 family 优先补图（epoxide_opening 96、ether_synthesis 30 等），再写入 `FAMILY_TO_MECH`；暂不能补的显式标「暂无专属机理」。
  3. `catalog` 全量给 AI（或分页/截断时提示）；不要固定 limit 80 静默漏条目。
  4. 弱分（<10）的候选不要默认展示为图卡；至少标「弱相关/仅参考」，或在 5 分入口设更高门槛。
- **可验证的验收标准**
  - 脚本生成覆盖报表：基线 723/1005（71.9%）映射率；处理 top-5 未映射 family 后 ≥90%，或在 `mechanisms.html` 把这些类型列为「未收录」。
  - 对上文 8 个类型调 `_match_parsed`：返回 `[]` + 「该反应类型未收录」标识，且 `烯烃水合` 不得命中 `alkyne_hydration`。
  - `catalog()` 返回条数 == `len(load_items())`（或文档写明 limit 行为，图库增长后 AI 仍能看到全部 id）。

---

## F11 · 中｜73 条机理条目与追问回答都没有逐条出处：没有书/版次/章节/页码，`source` 只有文件级一句

- **位置**
  - `retro-agent/mechanism_library/index.json:2-3`：`"source": "MRC mechanism library + functional-group classification"`（仅文件级）；首条 item 字段见 `:32-53`（`id,no,title,summary,keywords,functional_group,subgroup,reaction_type,related_groups,level,image`），**没有 source/reference/url/doi**；每条 `"level": "本科"`（如 :51）也无依据说明
  - `retro-agent/mechanism_lib.py:176-193`（`library()` 只回传 item 原字段）、`:462-470`（`catalog()` 给 AI 只有 id|标题|类别|关键词，不含 summary、不含来源）
  - `retro-agent/mechanism_match_service.py:420-460`（`answer_follow_up`：只给模型 route + steps 中的机理**标题**；没有要求引用，没有条目正文/来源；提示词还鼓励「按电子转移/中间体讲清楚」）
  - `retro-agent/static/mechanisms.html`（图库页只展示标题/摘要，无出处栏；`static/mechanism_match.html:684-689` 的机理卡也只有 title/group）
- **问题**
  - 73 条 summary 没有逐条标出来源（教材版本、章节、页码或 MRC 原始文件/链接），学生无法核对某条到底是教材原文、还是编者改写。
  - 追问是自由生成（temperature 0.2），无参考文献/无机理图 id 引用，也不要求「图库/步骤没有依据就拒答或声明不确定」。UI 只用「AI」头像区分，没有「AI 生成、非教材原文」。
  - 「MRC mechanism library」在项目中无版本号/获取日期/条目映射表，无法追溯哪条对应哪个 MRC 条目。
- **会怎样误导学生**
  - 学生把图库/助教的话当作教材原文引用，写作业、写预习报告、答辩时给不出处；教师无法核对教材版本。
  - 「AI 说的」与「教材说的」混成同一层权威，追问越多越像「有出处的解释」。
- **最小修复建议**
  1. `index.json` 每个 item 加 `source`（书名/版本/章节/页码，或 MRC 文件/URL/授权说明）与 `verified_by`/`verified_at`；UI 图库条目与机理弹窗显示。
  2. `catalog()` 给 AI 时附 id + summary；追问 prompt 要求引用 id，并声明「无出处/不能确认时直说不确定」。
  3. 没来源的条目标「编者整理·未标出处」，不要装成教材结论。
  4. 图库页面增加「出处」列。
- **可验证的验收标准**
  - schema 检查：73/73 items 有非空 `source`（或显式 `source_unverified: true`）；图库页/弹窗显示该字段。
  - 抽查 3 条，source 能在所标教材/页面查到。
  - 追问答复带至少 1 个 `mechanism id` 引用，或明确「无法从当前资料确认」。

---

## F12 · 低｜文档/设置页与 v3.1.0 实际能力不一致：「暂无」不存在、实际 6 列写成 5 列、设置页调用 5 个不存在的 API、模型名被悄然覆盖

- **位置**
  - `docs/README_APP.md:87,144,228`、`首次使用说明.txt:44,61` 都说缺图会显示「暂无」；`static/mechanism_match.html` 全文无「暂无」文案（唯一「暂无匹配记录」是历史边栏 :857）
  - `docs/README_APP.md:24,155-156` 说条件表是 `步 | 反应类型 | 溶剂 | 温度 | 时间`（5 列），实际 `mechanism_match.html:734` 是 6 列（含「试剂」）
  - `retro-agent/static/settings.html:257,307,321,336,422` 调 `/api/knowledge-bases`、`/api/knowledge-bases/activate|reset|import`、`/api/lab-profile`；`retro-agent/settings_api.py:50-98` 只有 `GET/POST /api/settings` 与 `POST /api/settings/test`，`agent_api.py` 也无这些路由 → 设置页的「知识库」「实验室档案」区块在 v3.1.0 不可用（加载即 404 报错）
  - `retro-agent/settings_api.py:32-38,44`：`_settings_payload` 的 `knowledge_base`（`active_name: "机理图库"`、计数 0、is_default true）与 `lab_profile: {}` 是硬编码占位；`settings.html:410-412` 把「`{}` 已加载」当成功提示
  - `retro-agent/mechanism_match_service.py:151-162` `_parse_model()`：只要 `base_url`/`model` 含 deepseek，就强制 `deepseek-chat`（仅可用 `ORGCHEMBUDDY_MATCH_MODEL` 覆盖）；**忽略用户在设置页配置的 DeepSeek 模型名**（默认配置是 `deepseek-v4-pro`，见 `config_store.py:56-61,207-213`）
- **问题/影响**
  - 文档承诺的 UI/列/状态与实际不符；演示、答辩、验收时会被问住，也会让用户怀疑其他文档描述。
  - 设置页的「实验室档案 → 条件表按库存/设备核对」链路失效（后端无 API）；`_settings_payload.lab_profile={}` 会让教师以为档案是空的，或保存时 404。条件表里「未登记/设备缺口/采购清单」随之基本无意义。
  - 设置页显示的模型名 ≠ 匹配实际使用的模型；换模型复现/改进结果会在无提示下失败，输出不可复现。
- **最小修复建议**
  1. 修文本：README/首次使用说明删除「暂无」「置信度」「5 列」等不实描述，使用真实文案与真实列。
  2. 设置页：删除/隐藏 `knowledge-bases*`、`lab-profile` 区块，或补实现对应 API 并让 `_settings_payload` 返回真实数据。
  3. `_parse_model()` 优先用 `get_llm_settings()["model"]`；环境变量只作显式覆盖；把实际使用的 model 记入结果/缓存键（缓存键已经含 llm_sig）。
- **可验证的验收标准**
  - 路由枚举脚本：`settings.html` 中所有 `/api/...` fetch 路径都能在 FastAPI 路由表匹配（当前 5 个缺失 → 0 个缺失）。
  - `GET /api/settings` 的 `knowledge_base` 不再返回 `active_name:"机理图库"` + 全 0 的占位；或对应 UI 区块被移除。
  - 设置 `model="deepseek-chat-x"` 后 `_parse_model()` 返回同值（除显式 env 覆盖）。

---

## 附录 A：本地探针输出（未调用 LLM，可复现）

环境：Python 3.13.14；RDKit 2026.09.3（临时目录）；`PYTHONDONTWRITEBYTECODE=1`；`sys.path` 加入 `%TEMP%\ocb_audit_deps`。以下为原样摘录（节选）。

```text
=== _match_parsed: LLM 形状 steps（step1 mechanism_ids=["nitration"], step2=[]）===
step 1 硝化 conf: [('nitration', '高', 20)]
step 2 硝基还原 conf: []
local match_step step2: [('nitro_reduction', 'Béchamp 还原（Fe/HCl 还原', 39), ('birch-还原-以苯甲醚为例', ..., 12), ...]

=== _match_parsed: 非法 SMILES ===
{"ok": true, "steps": [{"index": 1, "from": "苯", "to": "硝基苯",
  "from_smiles": "c1ccccc1", "to_smiles": "NOT_A_SMILES(((", "reaction_type": "", "keywords": [], "mechanisms": []}]}

=== _match_parsed: 名称=苯甲醇 / SMILES=COc1ccccc1（苯甲醚）===
{"ok": true, "steps": [{"index": 1, "from": "苯", "to": "苯甲醇",
  "from_smiles": "c1ccccc1", "to_smiles": "COc1ccccc1", "reaction_type": "", "keywords": [], "mechanisms": []}]}

=== by_ids(["ozonolysis"]) ===
[{'id': 'ozonolysis', ..., 'score': 20, 'confidence': '高'}]

=== 本地 match_step（带 template family）抽查 ===
[alkane_halogenation]  -> 甲苯氯化 12（正确图烷烃自由基卤代仅 11）
[aromatic_sulfonation] -> nitration 苯的硝化 13
[friedel_crafts_alkylation] -> fc_acylation Friedel-Crafts 酰基化 24
[amide_dehydration]    -> 酰胺的制备 18
[curtius_rearrangement] -> hofmann-降级-酰胺-伯胺 12
[Hofmann 消除]          -> hofmann_elimination 13, hofmann-降级-酰胺-伯胺 11
[Hofmann 消除（带空格）] -> hofmann-降级-酰胺-伯胺 11, hofmann_elimination 10

=== _profile_for 抽查 ===
烯烃环氧化 -> key=oxidation  reagents=KMnO4 或 K2Cr2O7/H2SO4
羰基还原   -> key=reduction  reagents=Fe/盐酸（或 Fe/NH4Cl）
酰胺脱水   -> key=elimination reagents=NaOH/KOH 醇溶液
醚合成     -> key=default    reagents=（路线未给出，按教材条件）

=== 字符串 conditions（quick-design 形状）→ experiment_design ===
输入 conditions: "KMnO4，H2O，回流，3 h"
  conditions:    "K；M；n；O；4；，；H；2；O；，；回；流；，；3； ；h"
  reagents_text: "KMnO4 或 K2Cr2O7/H2SO4"
  temperature:   "加热回流或 0–25 °C"   time: "1–3 h"
同一条件以 list 传入：
  conditions:    "KMnO4, H2O, reflux, 3 h"
  temperature:   "回流"                 time: "3 h"

=== _parse_conditions ===
"0-5℃" -> {'temp': '', 'duration': ''}      # U+2103 不匹配
"0-5°C" -> {'temp': '0 ~ 5 °C', 'duration': ''}

=== lab manual（quick-design 形状路线）===
rxn-cond: 浓；H；N；O；3；/；浓；H；2；S；O；4；，；0；-；5；℃；，；0；.；5； ；h
路线来源：Simp4Retro+OCB · 共 2 步 · 生成工具：Simp4Retro+OCB · 知识库：论文模板+OCB机理库
注意事项仅 4 条：2 条通用 + 混酸 + 还原/加氢（无试剂级 hazard 信息）

=== 覆盖统计 ===
families 82, mapped 56, templates covered 723/1005 = 71.9%; 未映射 282 (28.1%)
未映射 top: epoxide_opening 96, ether_synthesis 30, carbonyl_alpha_alkylation 22,
  heterocycle 20, carbonyl_alpha_halogenation 18, carbonyl_nitrogen_addition 17, ...
index.json group_counts: 含氮 2 / 含硫 1 / 炔烃 1 / 金属 3 / 醇酚醚 16 / 醛酮 12 / 羧酸 11 / 芳香 10
```

## 附录 B：审计限制

1. 环境没有可用 API Key，**未实际调用 LLM**：所有涉及模型输出的判断来自对 `prompt` 契约/解析代码的静态审查 + 按契约形状构造的本地输入。真实模型输出分布可能不同，但代码路径上的缺陷（`by_ids` 写死高分、回退缺失、字符串 join、硬编码来源等）与模型具体说什么无关。
2. 没有真实的用户会话/使用日志可查（`retro-agent/user_output/` 与 `cache/` 不存在）；以上影响评估基于界面与后端代码路径。
3. RDKit 是临时安装到 `%TEMP%` 的（2026.09.3），未写仓库；`git status` 保持干净。
4. 行号对应 HEAD `564b6dd`；任何后续修改需以新行号复核。
