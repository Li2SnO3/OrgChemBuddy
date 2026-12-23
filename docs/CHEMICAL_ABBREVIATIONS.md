# 有机化学缩写与基团字典

在教材里看到 `Bn`、`Bz` 或 `Ph` 时，可在离线图册里搜索缩写、中文名或英文名，查看结构和连接点。苄基 `Bn` 通过亚甲基连接，苯甲酰基 `Bz` 通过羰基碳连接，苯基 `Ph` 直接通过芳环上的碳连接。

## 数据与来源

[字典数据](../retro-agent/data/chemical_abbreviations.json)共 128 条，其中 94 条来自用户提供的《本书词汇缩写对照表》第 299–304 页，34 条为项目补充。每个义项单独计数，别名不重复计数。`page` 为空表示项目补充。112 条附有 RDKit 可绘制的结构或片段，其余条目保留文字释义。原始扫描件未打包。书名、作者和版本待补录。

以下差异已在词条中注明，外部核对仅覆盖部分条目。

- 第 300 页的 `DCE` 按原图保留 1,1-二氯乙烷，另列 1,2-二氯乙烷供选择。[PubChem · 1,2-二氯乙烷](https://pubchem.ncbi.nlm.nih.gov/compound/87695156)
- 第 301 页的 `DMF` 按中文名和结构图收录为 N,N-二甲基甲酰胺，原表英文名对应另一条 `DMAc`。[NIST · DMF](https://webbook.nist.gov/cgi/cbook.cgi?ID=68-12-2)、[NIST · DMAc](https://webbook.nist.gov/cgi/cbook.cgi?InChI=FXHOOIRPVKKKFG-UHFFFAOYSA-N)
- 第 301 页的 `DMAD` 图中写有 `EtOOC` 和 `COOEt`，与中英文名称不符。按名称收录丁炔二酸二甲酯。[NIST · DMAD](https://webbook.nist.gov/cgi/cbook.cgi?ID=762-42-5)

## 本地使用

在仓库根目录使用装有 RDKit 的 Python 运行。第一条命令生成可独立打开的 HTML，后续更新数据后需重新导出。

```sh
python scripts/export_chemical_glossary.py glossary.html
python retro-agent/condensed_formula.py "Ar"
python retro-agent/condensed_formula.py "EtOOCCH₃"
python retro-agent/condensed_formula.py "RCH(COOC₂H₅)₂"
python -m unittest discover -s quality_work -p "test_chemical_abbreviations.py"
```

| 输入 | 结果 |
| --- | --- |
| `Ar` | 同时列出芳基与氩气，不能自动选成苯基 |
| `Ms`、`MS` | 分别查到甲磺酰基、分子筛，保留大小写 |
| `CH₃COOEt`、`EtOOCCH₃` | 都得到乙酸乙酯，规范 SMILES 为 `CCOC(C)=O` |
| `RCH(COOC₂H₅)₂` | 通式草图 `*C(C(=O)OCC)C(=O)OCC`，两个酯基接在同一个碳上 |
| `R₁COOR₂` | 通式草图 `[1*]C(=O)O[2*]`，保留两端编号 |
| `C4H10O` | 连接关系不明，提示补写结构 |

## 连接规则与当前范围

[查询模块](../retro-agent/chemical_abbreviations.py)的 `lookup` 返回所有匹配义项。`terminal` 只接受含义明确、方向适合的单价基团或占位符。`side` 表示标签位于主链左侧、右侧或两侧均可。试剂、溶剂、条件等只供查询。`Phth` 带两个连接位点，暂不用于单价端基拼接。

[手写支链模块](../retro-agent/molecule_branches.py)已使用 `add_terminal` 拼接识别出的标签。片段中的 `[*:1]` 标明接入位置，拼接时移除，调用方将相邻原子以单键接入主链。无映射号的 `*` 保留作 R 基。`[1*]` 和 `[2*]` 使用 RDKit 的同位素字段保存占位符编号，仅作本项目的草图标记。`R′` 目前只供查阅。

[简式解析器](../retro-agent/condensed_formula.py)的 `parse_formula` 处理单个简式，支持明确的键级、括号支链及同一原子上的 2 至 4 个重复支链。暂不支持任意聚合物重复单元、立体化学或通用带电简式。含占位符的结果须先明确取代基，才能按具体分子使用。

目前可从命令行或 Python 调用简式解析器。网页和文字 OCR 的衔接见[后续计划](TODO_STRUCTURE_RECOGNITION.md)。RDKit 校验可检查结构能否解析及价态等问题，图像识别效果仍需对照原图单独评估。
