# 待办 README：结构式图像识别 & 路线试剂成本估算

> 进展 · 结构式识别已接入本地 OSRA，详见 [安装和评测记录](OSRA.md)。路线试剂成本仍在调研。下文保留原始设计与接口草案。
> 日期：2026-12-21。对应需求截图：“二、图像识别”与“成本估算”。

## 0. 摘要

| 功能 | 现在 | 结论 |
|---|---|---|
| 结构式图片 → SMILES → 填入输入框 | 已有独立「识别结构式」入口，原 OCR 入口改名为「提取文字 / PDF」 | 本地 OSRA + RDKit，用户确认后插入；已做 Windows 原生 20 张合成图复测（14/4/2），真实照片与教材截图仍待验证 |
| 路线试剂成本估算 | 完全没有 | 先接**泰坦探索平台的官方商品查询技能包**；浏览器搜价只作兜底 |

**建议顺序：**
1. 先把官方的泰坦技能包流程确认下来（需要先得到你的确认：下载会为账号自动申请 API Key）。
2. 做成本估算的数据结构和一版“按 1 mmol 目标估算”的展示。
3. 图像识别按你指定的 **OSRA** 做 10–20 张结构小测；先做“OSRA 识别→预览确认→填入”完整闭环。

---

## 1. 原始代码落点（开发前）

- 前端输入框：`retro-agent/static/mechanism_match.html`
  - `#route`：路线/目标输入 textarea。
  - `#draw` + `jsme_draw.html`：现有“画结构”，提交后调用 `_insertSmilesAtCursor(smiles)`，已经能把 SMILES 插入光标位置并触发预览。
  - `#pick` → `#file`（`accept=".pdf,image/*"`）：目前绑定 `fetch('/api/mechanism/extract', {body: FormData})`，把返回的 `d.text` 写进 `#route`，**只做 OCR 文本提取**。
  - `_insertSmilesAtCursor` 已经存在，图像识别可直接复用；不要另造一套插 SMILES 的逻辑。
- 后端入口：`retro-agent/agent_api.py`
  - `POST /api/mechanism/extract`：读上传的临时文件；PDF 走 `extract_pdf_text`，图片走 `extract_image_text`；返回 `{ok,text,chars}`。
  - `extract_image_text` 在 `mechanism_match_service.py` 中调用 `ocr.ps1`（Windows 本机 OCR），只拿文字。
- 路线输出：`mechanism_match_service.quick_design` / `analyze_route`
  - 步骤里有 `from` / `to` / `from_smiles` / `to_smiles` / `conditions` / `reaction_type`。
  - `conditions` 是自由文本（如“浓HNO₃/浓H₂SO₄，0-5℃”）；**不能直接当试剂清单用**。成本估算前应新增结构化的试剂量抽取（名称/SMILES/CAS/角色/当量）。

---

## 2. 待办 A：结构式图片 → SMILES → 填输入框

### 目标

学生拍课本或试卷上的一个结构式（或截图），上传后识别出 SMILES，显示“原图小图 + 识别结构预览 + SMILES”，用户点确认后插入 `#route` 输入框。**不自动发送请求**。

### 推荐流程

1. 上传/粘贴图片（PNG/JPG/WebP；可选“裁剪到结构式”）。
2. 预处理：裁掉题目文字/箭头，只留单个结构；灰度、放大、去噪；低清图给出“请拍清楚一些”。
3. 结构识别后端：**OSRA（Optical Structure Recognition Application，按 2026-12-21 指定）**
   - GitHub 源码镜像：<https://github.com/metamolecular/osra>（README：OSRA source from NCI，GPL-2.0；仓库是 2.0.0 源码镜像）。
   - NCI 项目页：<https://cactus.nci.nih.gov/osra/>（含依赖、编译、用法、下载）。
   - NCI 在线界面：<https://cactus.nci.nih.gov/cgi-bin/osra/index.cgi>（页面标注 Powered by OSRA 2.1.4；先下载图片再上传，已移除直接提交 URL；识别后可用 JSME 编辑，再 Get SMILES）。
   - 社区维护的 OSRA II 发布在 SourceForge：<https://sourceforge.net/projects/osra/>；NCI 页面说明 NCI 最后开发的版本是 OSRA 1.4.0，OSRA II 不由 NCI 支持或背书（以页面说明为准）。
   - 本地命令行：最常用 `osra [-r <dpi>] <image>`，输出 SMILES；`-f smi` 指定格式，`-p` 打印 confidence，`-c` 输出结构包围盒，`-i` 自适应阈值，`-j` 低质量文档，`-u <rounds>` unpaper 预处理，`-w <file>` 写文件；`--help` 看完整选项。1.4.0+ 还支持反应识别（`-f rxn|rsmi|cmlr`），**第一版先只做单个中性结构**。
   - 输入建议：电脑生成 2D 结构约 72 dpi 即可；扫描件推荐 300 dpi（150 dpi 也可但更差）；支持 PNG/JPEG/GIF/TIFF/PDF/PS 等 ImageMagick/GraphicsMagick 可读格式。
   - 依赖较重：GraphicsMagick、POTRACE、GOCR/JOCR（官方推荐 patched 0.50pre）、OCRAD、TCLAP、OpenBabel。Windows 可找 NCI/SourceForge 的预编译 binary；先做小测再决定怎么装。
   - 已知限制（官方 README/页面）：光学识别**不完美，输出可能就是错的，需要懂化学结构的人校对**；同位素/某些元素符号（例如 I 像单键）不识别；噪声大/低清会出垃圾。NCI 在线版适合 PoC 和人工核对，**不是稳定程序 API**。
   - 备选 fallback（仅当 OSRA 明显不够用时）：vision LLM（Qwen-VL / GPT-4o 等）。但会传图，需先告知用户并得到同意，不能静默上传。
4. 用 RDKit 验证：`Chem.MolFromSmiles` 成功才能进下一步；失败或空结果就报错并保留原图，**绝不猜一个 SMILES**。
5. 规范化：`Chem.MolToSmiles(mol, isomericSmiles=True)`；保留手性/双键构型，但给用户标注“请核对立体化学（楔形线/虚线）”。
6. 在前端展示：
   - 原图缩略图；
   - 识别出的 SMILES（可编辑）；
   - 用现有 `/api/structure`（或同等的 SMILES→SVG 渲染）显示结构预览；
   - “确认插入” / “重新识别” / “手动画”。
7. 用户确认后调用 `_insertSmilesAtCursor(smiles)`，插入 `#route` 光标处；如果输入框非空，不要覆盖整段文本。

### 接口草案（名字可改）

```http
POST /api/mechanism/image-to-structure
Content-Type: multipart/form-data

file=<image>
```

```json
{
  "ok": true,
  "smiles": "CC(=O)O",
  "confidence": 0.93,
  "model": "osra",
  "warnings": ["请核对立体化学"],
  "image_quality": "ok"
}
```

- 模型不可用/识别失败：`{ok:false,error:"..."}`，不要填任何东西。
- 如检测到多个结构/反应式：返回 `candidates[]`，让用户选，或提示“请裁剪成单个结构”。
- 新接口独立，不要改坏现有 `/api/mechanism/extract` 的文本 OCR 行为。

### 实现与验证

- [x] 本地小测覆盖 20 张合成图，另测双分子及反应箭头。Windows 可执行文件在兼容环境下运行。已知错误包括氧被当成碳、立体信息丢失。
- [x] Windows 原生复跑同一批 20 张标准合成图：14 正确 / 4 错认 / 2 未识别；结果见 `quality_work/osra_results_windows_native.json`。线上 NCI 未使用。
- [ ] 课本照片、教材截图和真实拍照样本复测（准确率和耗时）。
- [x] Windows 可选安装脚本、命令行参数及原始分数说明已加入。
- [x] 实现 `image_to_smiles` 服务（OSRA CLI/接口→RDKit 验证→canonical→confidence/warnings）。
- [x] 新增 `/api/mechanism/image-to-structure`；返回 `confidence/warnings`。
- [x] 前端：在现有 `#pick` 旁加“识别结构式”入口，不走 OCR 文本分支；预览必须由用户确认。
- [x] 保留“重试/手动画/裁剪”入口；低置信度默认不选“确认插入”。
- [x] 临时图片处理后清理，图片不写入日志、不转发第三方。
- [x] 更新 `docs/README_APP.md` 的功能说明，写清楚“识别结果可能错，需人工确认”。

### 验收标准（第一版）

- 一个清晰、单个、常见有机分子结构图，能返回合法 SMILES，且和标准答案 canonical 一致。
- 失败时明确说失败，不给出虚假 SMILES，不自动提交路线查询。
- 插入后 `#route` 中能出现 SMILES，并出现现有结构预览；用户不改也可以手动删除。
- 不改动现有“上传图片 / PDF”的 OCR 文字提取流程。
- 至少覆盖：简单官能团、环状结构、带电原子、一个手性/几何异构标记的提醒。

---

## 3. 待办 B：路线试剂成本估算（泰坦探索平台）

### 目标

对系统给出的一条路线，逐 step 列出试剂/原料、对应品牌规格价格、用量假设、单价、小计和路线总计，输出类似：

> “理论可行；按 1 mmol 目标、当前泰坦探索价估算：原料 A ¥x，试剂 B ¥y，合计约 ¥z（2026-12-21，不含运费/税，不是采购报价）。”

**阶段 1 只读价格，不自动下单、不询价、不买。**

### 泰坦调研结论（2026-12-21，浏览器实测）

- 平台：**泰坦科技探索平台** `https://www.tansoole.com/`（学校课题组常用；当前浏览器已经有登录态）。
- 搜索：主页搜索框支持中文名、CAS、MDL、分子式、探索编号、原始编号、型号；结构式搜索单独在 `/structure/toStructure.htm`。
- 搜索 `乙酸乙酯`：`https://www.tansoole.com/search/search.htm?gloabSearchVo.queryString=乙酸乙酯`
  - 返回“共 15466 条”，分页约 310 页；一页里很多 SKU。
  - 每条都有：探索编号、原始编号、品牌、规格（如 100ml / 500ml / 2.5L）、参数/指标（纯度等）、等级、**市场价**、**探索价**、货期、购买状态。
  - 例：`017166828`，原编号 23272Y，Adamas，100ml，Water≤20 ppm, 99.9%+，电池级，探索价 **¥376.20**，市场价 **¥396.00**，货期 7–10 个工作日。
  - 也有“特价 ¥1.00/¥6.00”等促销；库存有“现货/可预订”；有易制毒/危险化学品等标签。
- **关键坑：网页里的价格不是普通文本。**
  - 搜索页/详情页 DOM 里是自定义字体 glyph，例：
    - `<span class="fontd6d755b9 price">ĺƳĕŵħŁ</span>`
    - CSS：`.fontd6d755b9 { font-family: d6d755b9; }`
    - `@font-face` 指向 `/font/<hash>/font/tansoole.woff` 动态字体。
  - `innerText` / `textContent` 拿到的是乱码；但浏览器**截图显示的是真实价格**（如 ¥376.20）。
  - 结论：**不要做纯 DOM 文本抓取**。优先走官方技能包/API；没有 API 时，浏览器截图+OCR/人工校验只做兜底。
- **官方 AI 技能包**：`https://www.tansoole.com/search/skill-list.htm`
  - 页面上写：`AI 智联商品与订单`、`商品查询与下单技能包 v3.2.2`（45K，更新 2026-12-08）。
  - 能力：**商品搜索、详情与库存价格查询、创建订单、订单状态跟踪**（页面文案：按名称、SKU、类目检索商品，读取价格、库存、规格与上下架状态）。
  - 下载按钮会提示“是否确认授权并开通技能包下载”；登录后下载 zip，“内含专属 Key，请勿外传”；下载请求是 `/user/skill/downloadZip.htm`（通过隐藏 iframe）。
  - **本次只看了页面，没有点下载、没有申请/读取 API Key。** 这条需要你点头/登录后再做；取得 Key 后放本地设置或环境变量，**不要写进仓库/README/日志**。
- 这次登录态下看到“探索价”（账号相关）；未登录状态/不同地区/不同账号价格是否一样，未验证。
- 详情页 URL 形态：`/upload/detail/reagent01/<hash>/<date>/<file>.html?v=...`，带有 `v=` 缓存参数。

### 推荐获取价格的顺序

1. **首选：泰坦官方技能包**
   - 先跟你确认是否允许下载（会自动给账号申请 API Key）。
   - 解压后只读其工具说明/接口，不打印 Key；把 Key 写入本机配置（同 API Key 的保存方式）。
   - 用官方商品搜索/详情接口按 **CAS 或名称**查 SKU、价格、库存、规格。
   - 如果官方接口返回的是数值价格 → 最稳，直接缓存结构化结果。
2. **兜底：浏览器自动化**
   - 用登录后的浏览器搜索（`/search/search.htm?gloabSearchVo.queryString=...`）。
   - 截屏价格区域 + OCR 或视觉读价；必须让用户/人工校验关键结果。
   - 只用读操作，不要自动点击“加入购物车/申请报价单/立即下单”。
3. **最后：人工维护价格表**
   - 对学校常用试剂（20–50 个）维护 `名/CAS → SKU/规格/价格/日期`。
   - 页面没有/识别失败 → 显示“价格未知”，不能按 0 处理。

### 成本计算模型（第一版）

**基准规模建议**：先按 **1 mmol 目标产物**估算（UI 明示），以后再支持自定义规模。成本只做“理论采购成本估算”。

对每一步：

1. 把 `conditions` 和步骤底物整理成结构化 `reagents[]`：
   - 字段：`name`、`role`（reactant / reagent / catalyst / solvent）、`smiles` 或 `cas`、`equiv`（当量，若未知默认待人工确认）、`amount_mol`。
   - 例：`浓HNO3/浓H2SO4` 需拆成 `HNO3`（反应物）+ `H2SO4`（催化剂/介质），不能整串当商品搜。
2. 按 `CAS → 名称` 匹配商品；没有 CAS 时用中文名 / SMILES→常用名，保留 `search_terms` 和匹配置信度。
3. 对候选 SKU 过滤：
   - 等级/纯度：默认匹配“实验/分析纯 AR/≥95–99%”即可，不用最贵的光谱级；
   - 有库存/可预订优先；货期显示；
   - 不自动选 1 元特价这种不稳定价格，展示但标 `promo`。
4. 包装归一化 + 采购包装向上取整：
   - 先算所需质量：`m = n × M / purity`（液体用密度换算体积）；
   - 搜 `100ml/500ml/2.5L/25g/500g` 等包装 → 买几瓶 = `ceil(need / pack_size)`；
   - **按整包价格**累加（不是简单拿每毫升单价乘一下），并标注“按整包向上取整”。
5. 输出：
   - 每步：试剂、所选 SKU（探索编号/原编号/品牌/规格/纯度）、单价、所需包装数、小计、货期、数据时间。
   - 路线总计；价格区间（可选：最便宜 SKU vs 常用等级 SKU）。
   - 缺失项：`价格未知`，并计入 `unpriced_count`。
   - 免责声明：**不是采购报价；不含运费、税、损耗、废液处理；价格随账号/地区/促销/库存变化。**

### 接口 / 数据形状草案

```json
{
  "ok": true,
  "as_of": "2026-12-21T01:20:00+08:00",
  "currency": "CNY",
  "scale": {"target": "1 mmol", "basis": "理论化学计量"},
  "steps": [
    {
      "step": 1,
      "reagents": [
        {
          "name": "乙酸乙酯",
          "role": "reactant",
          "cas": "141-78-6",
          "smiles": "CC(=O)OCC",
          "equiv": 1.0,
          "needed": "1 mmol",
          "status": "priced",
          "offers": [{
            "source": "tansoole",
            "search_no": "017166828",
            "brand": "Adamas",
            "pack": "100ml",
            "purity": "99.9%+",
            "price": 376.20,
            "market_price": 396.00,
            "lead_time": "7-10个工作日",
            "url": "https://www.tansoole.com/upload/detail/..."
          }],
          "chosen": "017166828",
          "packs": 1,
          "subtotal": 376.20
        }
      ],
      "subtotal": 376.20
    }
  ],
  "total": 376.20,
  "unpriced_count": 0,
  "notes": ["价格来自泰坦探索平台，探索价可能随账号/促销变化。"]
}
```

### TODO

- [ ] 跟用户确认：是否允许下载泰坦“商品查询与下单技能包”并生成本机 API Key；只做查询，不做下单。
- [ ] 读技能包说明，记录：查询接口、价格字段（探索价/市场价）、库存、规格、鉴权方式、调用限额。
- [ ] 新建 `reagent_price_service.py`（或等价模块），对外提供 `lookup_reagent(name/cas/smiles)` 和 `estimate_route_cost(route)`。
- [ ] 设计结构化 `reagents[]`：从 `quick_design` 的 `conditions` 抽取还是让 LLM 输出结构化；失败保留原文本并标“无法估价”。
- [ ] 价格缓存：按 SKU + 日期存本地，默认 24h 或 7 天过期；显示 `as_of`；在线失败时用过期缓存并标注“缓存价”。
- [ ] 包装换算（质量→体积/摩尔→整包）、等级筛选、特价/缺货过滤。
- [ ] 前端在路线输出区加“试剂成本估算”按钮和折叠表：逐步、合计、未知项、数据时间、免责声明。
- [ ] 缺失/无法匹配的试剂显示“未匹配”，不要当 0；不能把“价格”写成“成交价”。
- [ ] 不实现自动加购物车/下单/付款（至少这一阶段不做；官方技能包虽支持下单也不能默认调用）。
- [ ] 把隐私、登录态、API Key 保存位置写进设置说明，不提交仓库。
- [ ] 测试：已知价格的 5–10 个常用试剂 + 一条 2–3 步路线；验证总价=Σpacks×price；未知项处理正确。

### 验收标准（第一版）

- 给定一条路线，能输出每一步和总计的 CNY 估算；带 `as_of`、来源、SKU、规格、单价、包装数。
- 所有价格来自实际查询/缓存，不手填假数；无匹配显示“未知”且 `unpriced_count>0`。
- 1 mmol 假设在 UI 上可见；不声称含运费/税/损耗。
- 不点击购买/下单/报价，不申请订单。
- 连接失败时优雅降级（错误提示 / 缓存），不能显示成 0 或胡编。

---

## 4. 优先级 / 路线图

- **P0**：与用户确认泰坦官方技能包（下载 + API Key），只读价格接口；明确账户权限。
- **P0**：成本估算模块（先结构化 `reagents[]`，再 lookup，再包装/总价）；先用 1 mmol 基准。
- **P0**：结构式识别按 **OSRA** 推进（用户指定）；先跑 NCI 在线 PoC + 本地二元小测，做 15–20 张测试集。
- **P1**：图像识别前端闭环 + 图片预处理 + 用户确认。
- **P1**：缓存/价格历史、人工价格表兜底。
- **P0**：metadata 清理（22/23 的 summary、23 的 aliases、统一别名与易错点；见 §7.1）。
- **P1**：4 张横向对比卡（氧化/还原、鉴别、取代/消除、人名重排对照；见 §7.2）。
- **P1**：第24章立体化学概念卡（见 §7.3）。
- **P2**：逐条补 `scope` / `selectivity` / `exceptions` 字段（见 §7.4）。
- **P3**：关键步骤的弧形电子转移箭头 / 过渡态示意（见 §7.5）。
- **P1**：路线视觉升级——统一每步反应式、简单步骤 MCS 键变化高亮、CoordGen/A4 打印打磨（见 §8）。
- **后续**：路线按成本排序（不只看理论可行）；原料/试剂价格区间；图像识别支持反应式/多结构。

## 5. 不做什么（Non-goals）

- 不做“点一下直接下单/付款”；任何购买动作必须人确认。
- 不把 price 当报价；不保证库存/货期。
- 不把无法识别的结构猜成 SMILES；不自动提交错误结构。
- 不把 API Key、账号、cookies 写进 README、日志、仓库。
- 不把未登录/另一个地区看到的价格当统一价格；显示来源与时间。

## 6. 调研记录（2026-12-21）

- 首页 `https://www.tansoole.com/`（搜索框 placeholder 写着支持：探索编号、原始编号、中文名、分子式、CAS号、MDL号、型号）。
- `乙酸乙酯` 搜索结果 `https://www.tansoole.com/search/search.htm?gloabSearchVo.queryString=%E4%B9%99%E9%85%B8%E4%B9%99%E9%85%AF`，页面“共 15466 条”。
- 示例商品 `017166828` 详情页：Adamas，100ml，Water≤20 ppm, 99.9%+，电池级；探索价 ¥376.20；市场价 ¥396.00；货期 7–10 个工作日。
- 价格 DOM：`span.fontd6d755b9.price`（另有 `fontdd7ed066` 等动态 class）；`@font-face` woff URL 含动态 hash；文本值如 `ĺƳĕŵħŁ`，不能直接 numparse。
- 官方技能入口 `https://www.tansoole.com/search/skill-list.htm`：
  - 商品查询与下单技能包 v3.2.2，45K，更新 2026-12-08；含商品搜索、详情与库存价格查询、创建订单、订单状态跟踪。
  - 下载前二次确认“是否确认授权并开通技能包下载”；zip 有专属 Key，页面写明“请勿外传”。
  - 本次没有点击下载（因此没有申请/读取 Key）。
- OSRA（用户指定，2026-12-21 查阅）：
  - GitHub：`https://github.com/metamolecular/osra` — README 说明为 NCI OSRA source；GPL-2.0；包含 C++ 源码和 `osra --help`。
  - NCI 官网：`https://cactus.nci.nih.gov/osra/` — 描述、依赖（GraphicsMagick/POTRACE/GOCR/JOCR/OCRAD/TCLAP/OpenBabel）、命令行用法、下载。
  - NCI 在线版：`https://cactus.nci.nih.gov/cgi-bin/osra/index.cgi` — 页面显示 Powered by OSRA 2.1.4；先下载图片再上传（无 URL 直传）；识别后可 JSME 编辑；“Get SMILES”。
  - 官方明确说 OSRA 输出“might, and probably will, contain errors”，需要人 curation；低清/噪声/同位素/部分元素符号是已知弱点。
  - 1.4.0+ 支持反应识别；但第一版只处理单个结构，不做反应式。

---

## 7. 后续知识库建设 backlog（7.1 已完成；其余待开工）

> 这是“机理库 168 条之后”的内容建设方向；不改本轮 OSRA / 成本估算的 P0。

### 7.1 数据清理（最急、也最简单）——2026-12-21 已完成

- [x] 补空 summary：`22 环烷烃开环反应`、`23 格氏试剂的反应范围（常见亲电试剂）`（`summary` 空值已清零）。
- [x] `23` 的 id 仍是旧的 `格式试剂`（错字）：**保留 id 兼容，不改 id**；加 `aliases`（含 `格式试剂`、`格氏试剂反应范围`、`Grignard reaction scope` 等）。显示标题已经正确。
- [x] 统一补英文别名 / 中文别名：**168/168 条**均有 `aliases`；HVZ、Clemmensen、Huang–Minlon、Williamson、Hinsberg、Bechamp、DMP、Friedel-Crafts 等均可检索。
- [x] 搜索接入：`mechanism_lib.library(q)` 的 hay 加入 `aliases`；机理图库页面 `mechanisms.html` 的客户端过滤也加入 `aliases`。
- [ ] 给条目补“典型底物、限制条件、易错点”——已拆到 §7.4，另行推进（不在 7.1 的数据清理范围）。
- [x] 验收：`summary` 无空值；`aliases` 168 条全覆盖；旧错字 alias 可命中；实测搜索 `HVZ`→113、`Clemmensen`→25、`Huang-Minlon`→26、`Williamson`→126、`Hinsberg`→106、`格式试剂`→23。

### 7.2 横向对比卡（比再加单反应更有用）

目标：把分散在各卡的“怎么选”做成 4 张对比速查卡，均回链到已有详细机理卡。

- [ ] **醛酮氧化剂 / 还原剂选择**：Jones、PCC、Swern、DMP、NaBH₄、LiAlH₄、H₂/Ni、Clemmensen、Huang–Minlon 各自能氧化/还原什么、在什么条件下停止、对 C=C/酯/酰胺等是否影响。
- [ ] **鉴别反应速查**：Tollens、Fehling、FeCl₃、溴水、KMnO₄、炔银/炔亚铜、Hinsberg、碘仿、2,4-DNP 等适用底物、现象和干扰。
- [ ] **取代 / 消除试剂对比**：HX、SOCl₂、PBr₃、TsCl、Lucas 的立体化学（翻转/保持）与适用醇级数。
- [ ] **人名重排 / 缩合 / 还原对照**：走什么重排、少不少碳、是否同分异构、典型底物与易错点。
- [ ] 验收：4 张卡各自独立可搜；每张至少链接 3–5 张已有单卡；内容与单卡不矛盾。

### 7.3 第24章立体化学——概念卡（独立于机理卡）

第24章不是反应机理章，不硬塞进机理库；单独做一组概念卡：

- [ ] R/S、E/Z、手性、对映体 / 非对映体、meso、外消旋、内消旋。
- [ ] 构象与优势构象。
- [ ] 和已有 SN1/SN2/E1/E2 卡回链：翻转/保持、反式共平面、外消旋化等立体化学结果。
- [ ] 验收：形成第24章的概念卡清单；每条有图、有例子、有边界条件；支撑“整本讲义知识覆盖”。

### 7.4 每条卡补“边界条件”结构字段

现在 note 里有零散信息，但没结构化。建议逐张卡补三个短字段：

```json
"boundary": {
  "scope": "典型底物 / 不能用的底物",
  "selectivity": "区域选择性、立体选择性、化学选择性",
  "exceptions": "常见反例 / 易错点"
}
```

例子：

- NaBH₄：只还原醛酮，不还原酯/羧酸/酰胺。
- Friedel–Crafts：易重排、多烷基化。
- 稀 HNO₃ 硝化苯酚：邻位为主。

- [ ] 先做 20 张高频卡，再逐批扩展到全库；**逐条核对化学，不批量编造；没把握的字段留空**。
- [ ] 前端/匹配层可按 `exceptions` 检索；搜索结果能展示“易错点”。
- [ ] 验收：字段可解析、可搜索；抽查 20 张无化学错误。

### 7.5 进阶：关键步骤的弧形电子箭头 / 过渡态

- 现在多为物种序列 + caption，下一步可给关键步加弧形电子箭头或过渡态示意；工作量较大，排最后。
- 重点优先：SN/E、亲核加成、迁移重排、芳香亲电取代。
- [ ] 先做 2–3 张样卡，验证箭头避让/字号/可读性，再决定是否全库升级。
- [ ] 验收：箭头起止原子正确、电子/电荷守恒、不压字、不截断。

---

## 8. 路线视觉升级 backlog（8.1 首版已实现；8.2 / 8.3 未开工）

> 对应“改进二：让生成的路线活起来（视觉升级）”。目前 RDKit 结构渲染已有基础；以下三项是把主路线页、实验预习报告和打印稿统一到“文献图”水平。
>
> **进展（2026-12-21）**：8.1 首版已落地——新增共享 `static/reaction_scheme.css`，主路线页由 `static/reaction_scheme.js` 接管 `routeFlow`，显示每步“结构 + 条件箭头 + 产物”；实验预习报告的 `rxn-scheme` 改为读取同一份 CSS。主页面旧的 `.step-struct` 重复块已隐藏；无效 SMILES 有“结构不可绘制”回退。尚未做：报告端多组分 `+` 拆分、8.2、8.3。

### 8.1 统一每步反应式（最值得）

- [ ] 抽出一个共享的反应式渲染层，**主路线页和实验预习报告共用同一套**“结构 + 箭头 + 条件 + 产物”组件。
- [ ] 每步至少画：底物结构 →（箭头上写条件/反应类型）→ 产物结构；能拿到多个共反应物时用“+”连接，不要硬拆自由文本 `conditions` 冒充结构。
- [ ] 主路线页现在的简单“分子图 + →”序列升级为上述反应式；实验预习报告现有的 `rxn-scheme` 作为雏形改造，不再各画各的。
- [ ] 无效 SMILES 保留文本回退，不画错结构；画不出的步骤明确标“结构不可绘制”。
- [ ] 验收：同一路线在主页面和报告里为同一套排版/同一种条件标注；既有路线图信息不丢失；截图可看出底物、条件、产物。

### 8.2 只对简单步骤做键变化高亮

- [ ] 用 RDKit MCS（最大公共子结构）找底物/产物的共同骨架，映射原子，标出断键/成键（如红/绿线或变化位点）。
- [ ] **只对映射明确、单底物/单产物的简单步骤启用**；MCS 不唯一、重排、多组分、氧化还原难映射、某些基团变化时，直接退回普通反应式，**不强行画高亮**。
- [ ] 高亮是可选增强，不改变原结构/文字的判读；保留图例或提示。
- [ ] 验收：简单取代/加成等步骤能标出变化键且位置正确；模糊步骤不出现误导性高亮。

### 8.3 最后调打印样式（打磨，不是新功能）

- [ ] RDKit 统一用 **CoordGen**（`SetPreferCoordGen(True)`），统一键长、字号、线宽、原子颜色和分子框大小。
- [ ] 调整 A4 分页：标题/小节不孤行，反应式不跨页，图与条件同页，页边距/页脚统一。
- [ ] 基于现有“打印 / 导出 PDF”按钮和打印 CSS 打磨，不另写服务端 PDF 引擎。
- [ ] 验收：A4 打印/另存 PDF 时无结构截断、无文字压线、反应式与条件不拆页；页面观感接近课程讲义/文献图。

---

## 9. 机理卡 ↔ 实验条件映射（2026-12-21 已补）

- `mechanism_library/index.json` 的 168 条均加 `condition_profile` 字段；当前 **43 条**绑定到明确条件模板，其余为空字符串（显式未绑定，不再冒充已有映射）。
- 条件表 / 实验预习报告会从 `steps[].mechanisms[].id` 读取命中机理卡的 `condition_profile`；没有绑定时回退到 reaction_type 规则，响应里 `condition_source` 标为 `unmapped_card` / `reaction_type_rule`，报告和条件表显示“未绑定”。
- 新增 `alcohol_oxidation_dynamic`：PCC / DMP 卡对伯醇→醛、仲醇→酮按产物官能团选对应条件；伯醇→醛优先匹配 PCC / DMP（DMP 或 PCC），不再拿 Jones 卡充数。
- 条件表 UI 与实验预习报告均显示“条件依据：机理卡《…》”或“未绑定（通用规则）”。
- `match_cache.PROMPT_VERSION` 升至 v5，避免旧缓存绕过新的伯醇→醛机理卡选择。
