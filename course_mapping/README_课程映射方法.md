# 把论文的课程模板库映射成示例大学《有机化学》课程

> 目标：让 Retro-Learn 的「章节限定路线」按示例大学的**教学顺序、内容范围、学时安排**来出题，而不是按北京大学的《有机化学 B》。
>
> 本文是操作手册；配套脚本都在本目录（`course_mapping/`），已用一个"示例 12 章"跑通全流程。

---

## 0. 一句话原理

论文的"课程对齐（PCK）"在代码里**只体现为一个标签**：每个反应模板记录一个
`intro_chapter`（首次出现章节）。全库 1005 个唯一模板 / 1377 个模板实例，按
PKU 课程的 9 个章节（2、4、5、6、7、8、9、10、11 章）分布。

所以"映射"= **按本校大纲重新打这个标签** + 裁剪超纲反应 + 必要时补模板，
反应 SMARTS 和打分算法完全不用动。

示意图：

```
PKU library_1270_chapter_templates.json (1005 模板, intro_chapter=PKU 章号)
        │
        ├── chapter_mapping.csv      （章节级：源章 → 目标章）
        ├── family_overrides.csv     （族级：某些反应族单独改章节，用于拆章）
        ├── excluded_families.csv    （本校不教 → 剔除）
        └── course_profile.json      （章号 ↔ 标题 ↔ 学时 ↔ 考核）
        ↓  remap_chapters.py
本校 library_<校名>_chapter_templates.json
        ├── chapter_single_step/predict.py --dataset ...   单步
        ├── RETRO_CHAPTER_DATASET=...                      多步 / 网页版
        └── apply_course_mapping.ps1                       一键换上网页版
```

---

## 1. 要映射的 5 个维度

| 维度 | 在系统里对应什么 | 用什么改 |
|---|---|---|
| ① 章节顺序与名称 | 模板的 `intro_chapter` + 网页章节面板 | `chapter_mapping.csv` + `patch_ui_chapters.py` |
| ② 内容范围（教 / 不教） | 保留哪些反应族 | `excluded_families.csv` |
| ③ 掌握程度（掌握/理解/了解） | 目前引擎不区分 | 先记在对照表的 `mastery_TODO` 列，以后可用于排序/提示 |
| ④ 学时与学期切分（一章拆两章、两章合一章） | 一章 → 多章的拆分；多章 → 一章的合并 | `family_overrides.csv`（拆分必备）+ `chapter_mapping.csv` |
| ⑤ 考核方式与起始原料要求 | 前体库 `emol_under_N_carbons`、指定起始原料、步数 | 网页输入 / `retro.cmd -pr ... -db emol_under_4_carbons` |

> 注意：**逆合成分析能力本身（怎么断键、保护基策略）不需要映射**，映射只影响"允许用哪些反应"。

---

## 2. 现有数据资产（映射对象）

| 文件 | 位置 | 内容 |
|---|---|---|
| 章节模板库 | `SimpRetro4Learn/chapter_single_step/data/library_1270_chapter_templates.json` | 1005 唯一模板 / 1377 实例；字段：`template`(SMARTS)、`intro_chapter`、`reaction_family`、`conditions`、`core_reaction_ids` |
| 核心反应表 | `SimpRetro4Learn/template_generator/Core_reactions.csv` | 279 条核心反应（与论文 Table 1 一致），带章节号 |
| 章节统计 | `SimpRetro4Learn/chapter_single_step/data/chapter_reaction_template_summary.csv` | 每章每反应族的模板数 |
| 反应族清单 | `course_mapping/反应族对照表_填写模板.csv` | 82 个反应族（这是你真正要填的表） |

PKU 课程的 13 章里，只有 9 章有反应模板（1 绪论、3 立体化学、12 糖、13 氨基酸没有反应模板，属于概念/表示类内容）。

---

## 3. 六步工作流（你需要动手的只有 Step 0–2）

### Step 0 准备材料（这是唯一必须你提供的）

1. 示例大学《有机化学》**教学大纲 / 课程标准**（扫描件、Word、PDF 都行）：章节名、每章知识点、学时、掌握要求；
2. 用的**教材**（书名 / 版次 / 作者），最好有目录；
3. 近 2–3 年**期末试卷 / 习题集**（用来验证映射效果，也是论文盲评那一套做法）；
4. 课程结构：一学期还是两学期；理论/实验学时；面向哪些专业。

### Step 1 写课程档案 `course_profile.json`

照 `course_profile.example.json` 改：章节号、标题、学时、每章的核心反应点。
示例是"12 章 + 应用型本科常见顺序"，**只是占位，必须按你们大纲改**。

### Step 2 填《反应族对照表》（82 行，Excel 打开）

文件：`course_mapping/反应族对照表_填写模板.csv`

| 列 | 怎么填 |
|---|---|
| `reaction_family` | **不要改**（引擎标识） |
| `template_count` / `suggested_target_chapter` | 只读参考：模板数、按示例映射推算的目标章节 |
| `target_chapter_TODO` | 本校大纲里该族**首次出现**的章节号；留空 = 用 suggested |
| `target_title_TODO` | 该章标题（可留空） |
| `mastery_TODO` | 掌握 / 理解 / 了解 |
| `include_TODO` | 填 `否` 表示本校不教该族 → 剔除 |
| `notes_TODO` | 教材对应位置、特殊说明 |

### Step 3 一键转成映射文件

```powershell
cd C:\Users\李阳熙\Documents\deepseek-harness\default-workspace\Retro-Learn
.\.venv\Scripts\python.exe course_mapping\worksheet_to_mapping.py `
  --worksheet course_mapping\反应族对照表_填写模板.csv `
  --out-dir  course_mapping\filled
```

产出：`chapter_mapping_filled.csv`、`family_overrides_filled.csv`、`excluded_families.csv`。

### Step 4 生成本校章节库 + 映射报告

```powershell
.\.venv\Scripts\python.exe course_mapping\remap_chapters.py `
  --library  SimpRetro4Learn\chapter_single_step\data\library_1270_chapter_templates.json `
  --mapping  course_mapping\filled\chapter_mapping_filled.csv `
  --overrides course_mapping\filled\family_overrides_filled.csv `
  --exclude-families course_mapping\filled\excluded_families.csv `
  --profile  course_mapping\filled\course_profile.json `
  --out      course_mapping\library_SSIPU_chapter_templates.json `
  --report   course_mapping\mapping_report.md `
  --report-csv course_mapping\mapping_report.csv
```

报告里有每章模板数、累计数、来源章节、主要反应族，以及需要人工确认的问题（拆章、空章、拼写错误等）。

### Step 5 用你们自己的题验证（关键一步）

单步（指定章节）：

```powershell
cd SimpRetro4Learn\chapter_single_step
..\..\.venv\Scripts\python.exe predict.py -p "目标SMILES" -c 6,7,8 `
  --dataset ..\..\course_mapping\library_SSIPU_chapter_templates.json
```

多步 / 网页：

```powershell
# 仅本进程生效
$env:RETRO_CHAPTER_DATASET="C:\...\course_mapping\library_SSIPU_chapter_templates.json"
```

验证标准（建议照论文方法来一遍）：
- 每章抽 3–5 道期末合成题，看"限定到该章为止"能否搜出**课程内**路线；
- 记录成功率、路线步数、是否出现超纲反应；
- 若某章搜不到，先判断是"模板缺"还是"前体库不含指定起始原料"（后者是参数问题，不是映射问题）。

### Step 6 换上网页版（一键）

```powershell
.\apply_course_mapping.ps1 `
  -Dataset course_mapping\library_SSIPU_chapter_templates.json `
  -Profile course_mapping\course_profile.json
```

它会：切换引擎数据集 → 改写网页右侧章节面板（先备份 `.orig_course`）→ 自动重启服务。

想还原论文原版：

```powershell
.\reset_course_mapping.ps1
```

---

## 4. 示例映射跑通的结果（供对照，不是你们学校的最终版）

示例假设：12 章、一学期、应用型本科顺序；把 PKU 第 4 章拆出 Grignard 加成到醛酮章、把第 9 章拆成醛酮 + 羧酸衍生物两章、把酯化归入羧酸衍生物章。

| 本校章 | 标题 | 唯一模板 | 实例 | 累计 | 主要来源 |
|---|---|---|---|---|---|
| 2 | 烷烃与环烷烃 | 25 | 28 | 25 | PKU 2 |
| 3 | 烯烃、炔烃与二烯烃 | 324 | 334 | 349 | PKU 4/5 |
| 4 | 芳香烃 | 34 | 49 | 383 | PKU 6 |
| 5 | 卤代烃与有机金属试剂 | 113 | 129 | 496 | PKU 4 |
| 6 | 醇、酚、醚 | 162 | 317 | 658 | PKU 7/8 |
| 7 | 醛、酮 | 209 | 368 | 867 | PKU 4/9 |
| 8 | 羧酸及其衍生物 | 73 | 87 | 940 | PKU 4/7/9 |
| 9 | 含氮化合物 | 45 | 45 | 985 | PKU 10 |
| 10 | 杂环化合物 | 20 | 20 | 1005 | PKU 11 |

- 保留 1005/1005 唯一模板、1377/1377 实例，无丢失；
- 网页章节面板效果截图：`course_mapping/ui_course_mapping_demo.png`；
- 实测：`CCOC(=O)CC` 限定第 6–8 章 → 酯化路线排第 1（36.7 秒，含 LLM 解释）。

> 这个示例已经 `reset`，当前系统仍是论文原版；你填好真实大纲后再 `apply` 一次即可。

---

## 5. 覆盖缺口：现有库没有的内容怎么办

现有 82 个反应族覆盖了本科有机化学的主要合成反应，但**以下内容没有对应模板**（映射时只能跳过）：

- 糖类、氨基酸 / 蛋白质、核酸（论文原库第 12/13 章本身就没有模板）
- 波谱解析（IR/NMR/MS）、立体化学、反应机理题
- 萜类 / 甾族 / 高分子 / 有机氟等专题
- 部分周环反应（Diels-Alder 有 247 个模板，其他如 Cope 重排没有）
- 有机合成策略（逆合成分析本身）——这个不需要模板，由 LLM/教师讲

补缺口有 3 条路，按成本从低到高：

1. **不补，靠 LLM 路线补充**：章节模式目前会禁用 LLM 补充路线
   （`retro-agent/agent_runtime_chapter.py` 里有说明）；如果你们希望"章节内引擎路线 + 1 条 LLM 参考路线"，
   改这个文件里的注释段即可（我可以改）。
2. **手工加模板**：一个反应对应一条 `template`（retrosynthetic SMARTS）+ `intro_chapter` + `reaction_family`，
   直接往本校库 JSON 的 `templates` 列表里加记录，`remap` 后即可生效。适合 5–20 个反应的小补充。
3. **跑模板生成流程**：`SimpRetro4Learn/template_generator/generate_templates.py`，
   需要装 `torch + rxnmapper + transformers`（约 2–3 GB），从 `Core_reactions.csv` 重新生成。
   适合大规模重建（比如你们教材有一套完全不同的核心反应表）。

---

## 6. 注意事项 / 常见坑

1. `library_version` 必须保持 `"library_1270"` —— `predict.py` 和 `chapter_engine.py` 靠它做兼容检查，`remap` 已自动保留。
2. 章节号只能是 **1–14**（`predict.py` 的 `AVAILABLE_CHAPTERS` 硬限制）。如果本校章节超过 14，需要合并章节或改这个常量。
3. 一个反应族在引擎里**只能属于一个 `intro_chapter`**。"同一族在两章都出现"需要把模板记录复制成两条（可以，但统计会重复计数）。
4. 章节模式是**非累积**的：勾选第 5–7 章 = 只用这三章的模板，不会自动包含第 2–4 章（`predict.py` 文档里写明）。网页上想"到第 7 章为止"就把 2–7 都勾上。
5. 章节视图有缓存，但缓存键包含数据集指纹（`chapter_engine.py` 已改），换库后不会用到旧视图。
6. 改网页章节面板前会自动备份 `index.html.orig_course` / `index_CN.html.orig_course`，`reset_course_mapping.ps1` 可完全还原。
7. 论文原版库与本校库**并存**：本校库是新文件，不会覆盖原库；随时可切换。
8. 如果以后上游库更新，用同一套 `chapter_mapping` + `family_overrides` 重新 `remap` 即可。

---

## 7. 常用命令速查

```powershell
# 0) 导出/刷新反应族对照表（82 行）
.\.venv\Scripts\python.exe course_mapping\export_family_worksheet.py `
  --library SimpRetro4Learn\chapter_single_step\data\library_1270_chapter_templates.json `
  --mapping course_mapping\chapter_mapping.example.csv `
  --overrides course_mapping\family_overrides.example.csv `
  --out course_mapping\反应族对照表_填写模板.csv

# 1) 对照表 → 映射文件
.\.venv\Scripts\python.exe course_mapping\worksheet_to_mapping.py `
  --worksheet course_mapping\反应族对照表_填写模板.csv --out-dir course_mapping\filled

# 2) 映射文件 → 本校章节库 + 报告
.\.venv\Scripts\python.exe course_mapping\remap_chapters.py `
  --library SimpRetro4Learn\chapter_single_step\data\library_1270_chapter_templates.json `
  --mapping course_mapping\filled\chapter_mapping_filled.csv `
  --overrides course_mapping\filled\family_overrides_filled.csv `
  --exclude-families course_mapping\filled\excluded_families.csv `
  --profile course_mapping\filled\course_profile.json `
  --out course_mapping\library_SSIPU_chapter_templates.json `
  --report course_mapping\mapping_report.md --report-csv course_mapping\mapping_report.csv

# 3) 单步验证（指定章节）
cd SimpRetro4Learn\chapter_single_step
..\..\.venv\Scripts\python.exe predict.py -p "CCOC(=O)CC" -c 6,7,8 `
  --dataset ..\..\course_mapping\library_SSIPU_chapter_templates.json

# 4) 应用到网页版 / 还原原版
.\apply_course_mapping.ps1 -Dataset course_mapping\library_SSIPU_chapter_templates.json -Profile course_mapping\course_profile.json
.\reset_course_mapping.ps1
```

---

## 8. 本目录文件清单

| 文件 | 作用 |
|---|---|
| `README_课程映射方法.md` | 本文 |
| `course_profile.example.json` | 课程档案模板（12 章示例，待改成真实大纲） |
| `chapter_mapping.example.csv` | 章节级映射示例 |
| `family_overrides.example.csv` | 反应族级覆盖示例（拆章用） |
| `反应族对照表_填写模板.csv` | **你要填的表**（82 行） |
| `export_family_worksheet.py` | 生成/刷新对照表 |
| `worksheet_to_mapping.py` | 填好的表 → 三个映射文件 |
| `remap_chapters.py` | 生成本校章节库 + 报告 |
| `patch_ui_chapters.py` | 改写/还原网页版章节面板 |
| `library_SSIPU_draft_chapter_templates.json` | 示例映射产物（可直接打开查看格式） |
| `mapping_report.md` / `mapping_report.csv` | 示例映射报告 |
| `example_run/` | 从工作表到成品的完整示例产物 |
| `ui_course_mapping_demo.png` | 应用示例映射后的网页截图 |

---

## 9. 我需要你提供的（拿到就能正式做）

1. **教学大纲/课程标准**（章节、知识点、学时、掌握要求）——PDF/Word/照片都行；
2. **教材**名+版次+目录；
3. **近 2–3 年期末合成题**（或习题集里带合成路线设计的题）；
4. 课程是**一学期还是两学期**、学分学时、面向专业。

拿到后我会：填 82 族对照表 → 生成正式章节库 → 用你们的题做验证报告（成功率/超纲率）→ 应用到网页版 → 需要时同步更新 Codex 技能的章节说明。
