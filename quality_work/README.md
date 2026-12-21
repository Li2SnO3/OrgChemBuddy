# OrgChemBuddy 本地机理评测 v2

在仓库根目录运行，使用安装了 retro-agent/requirements.txt 和 httpx 的 Python 环境。Node.js 可用时，单元测试还会检查主页面内联脚本和 reaction_scheme.js 的语法。

```sh
python quality_work/eval_runner.py --validate-cases
python -m unittest discover -s quality_work
python quality_work/eval_runner.py --run-local --strict --summary-only --json-out report.json
```

本地模式调用机理匹配、条件接口和模拟的快速设计。99 题包括 73 道正例、11 道负例、9 道对抗题和 6 道需真实回答记录的 unknown 题。可在本地评分的 93 题中，正例涉及 67 张不同的卡，覆盖 11 个机理组。另有单元测试逐张检查图像文件、标题检索、来源和两处模型请求中的完整目录。

- v3.1.1 阶段的历史审计档案也保存在本目录：`audit.md`（可信度审计）、`credibility_spec.md`（可信度规范 v0.1）、`verification.md`（独立复核）、`eval_README.md`（v1 评测说明，77 题阶段）。它们保留当时验收情境，不代表当前所有数字。
- 评测器按 category 评分。旧 ID 供跨版本对照，前缀不决定题目分类。新增的精确匹配模式 exact 同时检查遗漏和多余的卡。旧题的 all 和 any 语义保留。
- 本地模式仍在 JSON 中列出缺失的 6 条 unknown 记录，并报告 complete=false。严格模式只豁免明确留给在线验证的 unknown 缺项。其他缺失、重复和结构问题仍会报错。
- 如已取得完整的 99 条输出，可运行 `python quality_work/eval_runner.py --results results.jsonl --strict --json-out full-report.json`。每行包含 id 和 output。真实模型、自然语言解析及教师判定的化学正确性需要独立测量。

## 题目迁移依据

原题库以 73 张卡为基础。保留原 77 个 ID，增加 22 题。逐题说明和评分标准见 eval_cases.jsonl 的 notes、rubric。原版文件在交接包中保留。

| 旧题 ID | 更新内容 |
|---|---|
| pos-024 | 题干明确继续氧化到酸，补全“醛中间体”信息。jones-stop 另测目标要求停在醛的冲突。 |
| neg-001 | 旧探针缺少酸碱信息，保留为条件不足题。原题有酸催化信息，另列 ep-acid 并补测碱性、冲突、错误选卡。 |
| neg-002、003、004、005 | 改为第 126、75、100、96 张的精确命中。第 75 张另查单阶段提示。 |
| neg-006、008、011、012 | 改为第 89、142、93、98 张的精确命中。考查反应类型，试剂可行性与迁移方向需结合条件及构型审核。 |
| neg-007、009、010 | 保留负例。制酸总览、二羰基专属图均不适合作为这些题的直接机理依据。 |

## 复现范围

对照提交 cb7351a。在独立进程中用同一份 v2 评分器和题目运行基线与修改版。通过 --index 指定对应源码的 retro-agent/mechanism_library/index.json，评测器从该位置加载同版本模块。旧评分器按“暂无匹配”处理 8 条已有相关机理卡的题，故另行保存原评分结果。测试用于回归，样本由既有问题扩充而来，未作盲测。

## 结构图识别

参见 [OSRA 安装与小测](../docs/OSRA.md)。`osra_benchmark.py` 生成 20 张已知答案的合成图，`osra_results.json` 记录两版实测结果，`osra_browser.py` 用本地 Chromium 检查确认、取消及裁剪流程。

原生 Windows 复跑结果另见 `osra_results_windows_native.json`：20 张图 14 正确 / 4 错认 / 2 未识别。
