# 课程章节映射报告

- 生成时间：2026-10-23T22:12:06
- 源模板库：`SimpRetro4Learn\chapter_single_step\data\library_1270_chapter_templates.json`
- 章节映射：`course_mapping\example_run\chapter_mapping_filled.csv`
- 反应族覆盖：`course_mapping\example_run\family_overrides_filled.csv`
- 课程信息：`course_mapping\course_profile.example.json`

## 汇总

- 保留唯一模板：**1005** / 原 1005
- 保留模板实例：**1377** / 原 1377
- 目标章节数：9

| 目标章 | 章节标题 | 唯一模板 | 模板实例 | 累计唯一模板 | 来源章节 | 主要反应族 |
|---|---|---|---|---|---|---|
| 2 | 烷烃与环烷烃 | 25 | 28 | 25 | 2 | alkane_halogenation(25) |
| 3 | 烯烃、炔烃与二烯烃 | 324 | 334 | 349 | 4,5 | diels_alder(247)、alkene_halogen_addition(21)、alkene_oxidation(16)、alkyne_reduction(7)、alkyne_formation(6) |
| 4 | 芳香烃 | 34 | 49 | 383 | 6 | aromatic_hydrogenation(11)、aromatic_sidechain_halogenation(5)、aromatic_sulfonation(5)、friedel_crafts_alkylation(3)、aromatic_halogenation(3) |
| 5 | 卤代烃与有机金属试剂 | 113 | 129 | 496 | 4 | organometallic_coupling(60)、elimination_halide(20)、organometallic_formation(15)、halide_substitution(8)、organometallic_acid_base(4) |
| 6 | 醇、酚、醚 | 162 | 317 | 658 | 7,8 | epoxide_opening(96)、ether_synthesis(30)、alcohol_oxidation(13)、alcohol_halogenation(12)、elimination_alcohol(9) |
| 7 | 醛、酮 | 209 | 368 | 867 | 4,9 | carbonyl_organometallic(58)、carbonyl_deoxygenation(23)、carbonyl_alpha_alkylation(22)、carbonyl_alpha_halogenation(18)、carbonyl_nitrogen_addition(17) |
| 8 | 羧酸及其衍生物 | 73 | 87 | 940 | 4,7,9 | esterification(11)、amine_or_amide(9)、decarboxylation(8)、acyl_halide_partial_reduction(6)、carboxyl_derivative_hydrolysis(5) |
| 9 | 含氮化合物 | 45 | 45 | 985 | 10 | amine_alkylation(11)、elimination_amine(9)、diazonium_substitution(6)、curtius_rearrangement(5)、amine_diazo(5) |
| 10 | 杂环化合物 | 20 | 20 | 1005 | 11 | heterocycle(20) |

## 说明

该库可直接喂给 `chapter_single_step/predict.py --dataset <本文件>`（单步、按章节限定），也可以通过 `RETRO_CHAPTER_DATASET` 环境变量交给 retro-agent 的章节模式使用。
