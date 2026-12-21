# -*- coding: utf-8 -*-
"""AIGC 实验讲义生成（Lab Manual Generator）。

根据路线、实验条件参数表、安全检测报告和启发式问题，生成一份
可直接打印的实验预习报告（HTML，含打印样式；副标题：路线与条件设计）。

说明：内容由规则模板 + 逆合成引擎输出组装而成，属“AI 生成内容”，
需教师审核后使用；不预测产率。
"""

from __future__ import annotations

import html
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

_LEVEL_LABEL = {"red": "高风险", "yellow": "需注意", "green": "正常"}
_LEVEL_COLOR = {"red": "#c53030", "yellow": "#975a16", "green": "#2f855a"}


def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _structure_html(smiles: Any, structures: Dict[str, str]) -> str:
    smi = str(smiles or "").strip()
    uri = structures.get(smi) if smi else ""
    if uri:
        return f"<img class='mol-img' src='{uri}' alt='结构式'>"
    return "<span class='mol-missing'>（结构式暂缺）</span>"


def _route_summary(result: Dict[str, Any]) -> Dict[str, Any]:
    plan = result.get("planning_result") or {}
    data = plan.get("data") or {}
    target = data.get("target_molecule") or {}
    mode = data.get("mode") or "single_step"
    routes = (data.get("all_routes") or []) if mode == "multi_step" else (data.get("retrosynthesis_routes") or [])
    best = routes[0] if routes else {}
    return {
        "target_smiles": target.get("smiles", ""),
        "target_mw": target.get("molecular_weight", ""),
        "mode": mode,
        "best": best,
    }


def generate_lab_manual(
    result: Dict[str, Any],
    safety_report: Optional[Dict[str, Any]] = None,
    experiment_design: Optional[Dict[str, Any]] = None,
    teaching_questions: Optional[Dict[str, Any]] = None,
    output_path: Optional[Path] = None,
    lab: Optional[Dict[str, Any]] = None,
    assets: Optional[Dict[str, Any]] = None,
    asset_base_url: str = "",
    structures: Optional[Dict[str, str]] = None,
) -> Optional[Path]:
    """生成实验讲义 HTML，返回文件路径（失败返回 None）。"""
    if not output_path:
        return None
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    safety_report = safety_report or {}
    assets = assets or {}
    experiment_design = experiment_design or {}
    teaching_questions = teaching_questions or {}
    lab = lab or {}
    structures = structures or {}

    summary = _route_summary(result)
    design_routes = experiment_design.get("routes") or []
    design_route = design_routes[0] if design_routes else {}
    design_rank = design_route.get("rank")
    safety_routes = safety_report.get("routes") or []
    # 安全提示必须与推荐路线同一条路线；旧版取“第一条非绿路线”，
    # 会把另一条候选路线的问题贴到本讲义上。
    safety_route = next((r for r in safety_routes if r.get("rank") == design_rank), None)
    if safety_route is None:
        safety_route = next((r for r in safety_routes if r.get("level") != "green"), None)
    if safety_route is None and safety_routes:
        safety_route = safety_routes[0]

    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    route_source = "Simp4Retro+OCB"
    plan_data = (result.get("planning_result") or {}).get("data") or {}
    preferred = ((plan_data.get("query_constraints") or {}).get("preferred_reactants") or [])
    matched_preferred = design_route.get("matches_preferred_reactants") or []
    preferred_names = (result.get("parsed_request") or {}).get("preferred_reactant_names") or []
    preferred_display = preferred_names if preferred_names else preferred

    parts: List[str] = []
    parts.append("<!DOCTYPE html><html lang='zh-CN'><head><meta charset='UTF-8'>")
    parts.append("<title>实验预习报告 - Simp4Retro+OCB</title><style>")
    parts.append("""
    body{font-family:-apple-system,'Microsoft YaHei',sans-serif;max-width:900px;margin:24px auto;padding:0 24px;color:#1a202c;line-height:1.75;background:#fff}
    h1{font-size:1.5rem;color:#1a365d;border-bottom:3px solid #3182ce;padding-bottom:8px}
    h2{font-size:1.15rem;color:#2a4a7f;margin-top:26px;border-left:4px solid #3182ce;padding-left:10px}
    .meta{font-size:.86rem;color:#718096;background:#f5f7fa;border-radius:8px;padding:10px 14px;line-height:1.9}
    .subtitle{font-size:.95rem;color:#2a4a7f;font-weight:600;margin:-4px 0 10px}
    .ai-banner{background:#fffbea;border:1px solid #f6e05e;border-radius:8px;padding:10px 14px;margin:12px 0;font-size:.9rem;color:#975a16}
    table{width:100%;border-collapse:collapse;margin:10px 0;font-size:.9rem}
    th,td{border:1px solid #e2e8f0;padding:7px 9px;text-align:left;vertical-align:top}
    th{background:#ebf8ff;color:#2a4a7f;font-weight:600}
    .red{color:#c53030;font-weight:600}.yellow{color:#975a16;font-weight:600}.green{color:#2f855a;font-weight:600}
    .step{background:#fbfdff;border:1px solid #e2e8f0;border-radius:10px;padding:12px 16px;margin:12px 0}
    .step-title{font-weight:700;color:#2a4a7f;margin-bottom:6px}
    .tag{display:inline-block;border-radius:99px;padding:1px 9px;font-size:.75rem;font-weight:700;margin-right:6px}
    .tag-red{background:#fed7d7;color:#c53030}.tag-yellow{background:#fefcbf;color:#975a16}.tag-green{background:#c6f6d5;color:#2f855a}
    ul,ol{padding-left:22px} li{margin:4px 0}
    .footer{margin-top:28px;font-size:.82rem;color:#718096;border-top:1px solid #e2e8f0;padding-top:10px;text-align:center}
    .ai-notice{text-align:center;font-size:.8rem;color:#975a16;line-height:1.6;margin-top:6px;max-width:100%}
    @page{size:A4;margin:0}
    @media print{body{margin:0;padding:10mm} h2{page-break-after:avoid}}
    .mol-img{display:inline-block;max-width:140px;max-height:100px;background:#fff;border:1px solid #e2e8f0;border-radius:8px;padding:3px;vertical-align:middle}
    .mol-missing{color:#718096}
    td .mol-img{max-width:100px;max-height:75px}
    """)
    # 反应式的 markup / CSS 与主路线页（static/reaction_scheme.js）共用同一套。
    try:
        parts.append((Path(__file__).resolve().parent / "static" / "reaction_scheme.css").read_text(encoding="utf-8"))
    except OSError:
        pass
    parts.append("</style></head><body>")

    parts.append(f"<h1>有机化学实验预习报告</h1>")
    parts.append("<div class='subtitle'>路线与条件设计 · 课前完成，经教师审核后带进实验室</div>")
    constraint_line = ""
    if preferred:
        match_text = "路线已使用" if matched_preferred else "路线未使用，需教师注意"
        constraint_line = f"指定起始原料：<b>{_esc('、'.join(preferred_display))}</b>（{match_text}）<br>"
    parts.append(
        "<div class='meta'>"
        f"目标分子：{_structure_html(summary['target_smiles'], structures)}（分子量 {_esc(summary['target_mw'])}）<br>"
        f"路线来源：{_esc(route_source)} · 共 {len(design_route.get('steps') or [])} 步<br>"
        f"{constraint_line}"
        f"生成时间：{generated_at} · 生成工具：Simp4Retro+OCB · 知识库：论文模板+OCB机理库"
        "</div>"
    )
    steps = design_route.get("steps") or []
    rtypes: List[str] = []
    for row in steps:
        rt = str(row.get("reaction_type") or "").strip()
        if rt and rt not in rtypes:
            rtypes.append(rt)
    n_steps = len(steps)
    rtype_text = "、".join(rtypes[:4]) if rtypes else "本路线涉及的反应"
    if len(rtypes) > 4:
        rtype_text += " 等"

    parts.append("<h2>一、实验目的</h2><ul>")
    parts.append(f"<li>以目标分子（见上方结构式）为目标，完成一条 {n_steps} 步合成路线。</li>")
    parts.append(f"<li>掌握 {_esc(rtype_text)} 的操作要点、条件控制与后处理。</li>")
    parts.append("</ul>")

    parts.append("<h2>二、实验原理</h2><ul>")
    seen = set()
    for row in design_route.get("steps") or []:
        label = row.get("reaction_type") or "反应"
        chapter = row.get("chapter") or ""
        key = (label, chapter)
        if key in seen:
            continue
        seen.add(key)
        parts.append(f"<li>第 {row.get('step')} 步：{_esc(label)}</li>")
    parts.append("</ul>")

    parts.append("<h2>三、试剂与仪器</h2>")
    parts.append("<table><tr><th>类别</th><th>分子结构</th><th>状态 / 说明</th></tr>")
    reagent_rows = {}
    for row in design_route.get("steps") or []:
        for reagent in row.get("reagents") or []:
            reagent_rows.setdefault(reagent["name"], reagent["status"])
    if reagent_rows:
        for name, status in reagent_rows.items():
            cls = "red" if status in ("禁用", "需采购") else ""
            shown = "未登记（请核对库存）" if status == "未登记" else status
            parts.append(f"<tr><td>试剂</td><td>{_structure_html(name, structures) if name in structures else _esc(name)}</td><td class='{cls}'>{_esc(shown)}</td></tr>")
    else:
        parts.append("<tr><td>试剂</td><td>见各步反应条件</td><td>建议教师按本校试剂柜核对</td></tr>")
    for row in design_route.get("steps") or []:
        for equip in row.get("equipment_needed") or []:
            gap = equip in (design_route.get("equipment_gaps") or [])
            parts.append(f"<tr><td>仪器</td><td>{_esc(equip)}</td><td class='{'red' if gap else 'green'}'>{'缺失' if gap else '可用/需确认'}</td></tr>")
    parts.append("</table>")

    parts.append("<h2>四、实验步骤</h2>")
    for row in design_route.get("steps") or []:
        parts.append("<div class='step'>")
        parts.append(f"<div class='step-title'>第 {row.get('step')} 步 · {_esc(row.get('reaction_type') or '反应')}</div>")
        substrate = row.get("substrate_smiles") or ""
        product = row.get("product_smiles") or ""
        cond = str(row.get("conditions") or "").strip()
        reagent_text = str(row.get("reagents_text") or "").strip()
        if not cond or "路线未给出" in cond:
            cond = "；".join(x for x in [
                reagent_text,
                str(row.get("solvent") or "").strip(),
                str(row.get("temperature") or "").strip(),
                str(row.get("time") or "").strip(),
            ] if x)
        if substrate:
            parts.append(
                "<div class='rxn-scheme'>"
                f"<div class='rxn-mol'>{_structure_html(substrate, structures)}</div>"
                "<div class='rxn-arrow'>"
                f"<div class='rxn-cond'>{_esc(cond)}</div>"
                "<div class='rxn-line'></div>"
                f"<div class='rxn-type'>{_esc(row.get('reaction_type') or '')}</div>"
                "</div>"
                f"<div class='rxn-mol'>{_structure_html(product, structures)}</div>"
                "</div>"
            )
        else:
            parts.append(f"<div class='rxn-scheme'><div class='rxn-mol'>{_structure_html(product, structures)}</div></div>")
        csrc = str(row.get("condition_source") or "reaction_type_rule")
        if csrc == "mechanism_card":
            parts.append(
                "<div class='cond-source' data-card-id='" + _esc(row.get("condition_card_id") or "") + "'>"
                "条件依据：机理卡《" + _esc(row.get("condition_card_title") or "") + "》</div>"
            )
        elif csrc == "unmapped_card":
            parts.append(
                "<div class='cond-source warn' data-card-id='" + _esc(row.get("condition_card_id") or "") + "'>"
                "条件依据：未绑定（命中的机理卡暂无对应条件模板，下面为反应类型通用建议）</div>"
            )
        else:
            parts.append("<div class='cond-source warn'>条件依据：未绑定机理卡（以下为反应类型通用建议，需教师审核）</div>")
        parts.append("<ul>")
        if reagent_text:
            parts.append(f"<li><b>推荐试剂：</b>{_esc(reagent_text)}</li>")
        _ast = next((a for a in (assets.get("steps") or []) if int(a.get("index", 0)) == int(row.get("step") or 0)), None)
        if _ast:
            parts.append(f"<div style='margin:8px 0'><img src='{_esc(asset_base_url)}/{_esc(_ast.get('png',''))}' style='max-width:100%;border:1px solid #e2e8f0;border-radius:8px'></div>")
        parts.append(f"<li><b>推荐溶剂：</b>{_esc(row.get('solvent'))}　<b>温度：</b>{_esc(row.get('temperature'))}　<b>时间：</b>{_esc(row.get('time'))}</li>")
        parts.append(f"<li><b>后处理：</b>{_esc(row.get('workup'))}</li>")
        parts.append(f"<li><b>表征：</b>{_esc(row.get('characterization'))}</li>")
        parts.append("</ul></div>")

    parts.append("<h2>五、注意事项</h2>")
    notes: List[str] = [
        "所有操作在通风橱内进行，佩戴护目镜和丁腈手套；",
        "实验前核对试剂 MSDS、浓度与用量，废液分类回收；",
    ]
    for row in design_route.get("steps") or []:
        rtype = str(row.get("reaction_type") or "")
        cond = str(row.get("conditions") or "")
        step_no = row.get("step")
        if any(k in rtype + cond for k in ("硝化", "磺化", "傅克", "混酸")):
            notes.append(f"第 {step_no} 步涉及浓硫酸-浓硝酸混酸/浓硫酸：强腐蚀且放热，冰浴或控温下缓慢加料。")
        if any(k in rtype + cond for k in ("卤代", "氯化", "溴化", "氯气", "溴")):
            notes.append(f"第 {step_no} 步涉及卤素/卤化氢：注意腐蚀性和刺激性气体，保持通风。")
        if any(k in rtype + cond for k in ("氧化", "高锰酸钾", "重铬酸", "过氧化氢")):
            notes.append(f"第 {step_no} 步涉及强氧化剂：避免与有机物/还原性物质混放，按量取用。")
        if any(k in rtype + cond for k in ("还原", "氢气", "钯碳", "氢化")):
            notes.append(f"第 {step_no} 步涉及还原/加氢：注意易燃气体、催化剂和金属粉，远离明火。")
        if any(k in rtype + cond for k in ("格氏", "有机锂", "无水", "THF")):
            notes.append(f"第 {step_no} 步涉及无水/无氧条件：仪器干燥，惰性气体保护，低温淬灭。")
        if any(k in cond for k in ("回流", "加热", "°C")):
            notes.append(f"第 {step_no} 步需控温/加热：检查冷凝水、搅拌和防倒吸。")
    # 去重但保持顺序
    seen_notes = set()
    notes = [n for n in notes if not (n in seen_notes or seen_notes.add(n))]
    parts.append("<ul>")
    for note in notes:
        parts.append(f"<li>{_esc(note)}</li>")
    parts.append("</ul>")

    if assets.get("sdf"):
        parts.append("<p style='font-size:.9rem'>⬇ 可编辑分子文件：<a href='" + _esc(asset_base_url) + "/" + _esc(assets.get("sdf")) + "'>下载 MOL/SDF（可用 ChemDraw / KingDraw 打开编辑）</a></p>")

    parts.append("<div class='footer'>Simp4Retro+OCB · 实验预习报告 · 生成时间 " + generated_at + "</div>")
    parts.append("<div class='ai-notice'>⚠️ 本讲义由 AI（规则引擎 + 大模型接口）自动生成，所有条件均为建议值，必须经任课教师审核后方可用于教学；系统不预测产率。</div>")
    parts.append("</body></html>")

    output_path.write_text("".join(parts), encoding="utf-8")
    return output_path


if __name__ == "__main__":  # 简易自测
    demo_result = {"planning_result": {"data": {"mode": "multi_step", "target_molecule": {"smiles": "CCOC(=O)c1ccc(N)cc1", "molecular_weight": 165.08},
        "all_routes": [{"route_rank": 1, "route_score": 2.5, "steps_history": [
            {"step_number": 1, "target_smiles": "CCOC(=O)c1ccc(N)cc1", "expanded_smiles": "CCOC(=O)c1ccc([N+](=O)[O-])cc1",
             "reaction_condition": ["Fe, NH4Cl, H2O-EtOH, reflux"], "reaction_type": "Reduction", "reaction_template": ""},
        ]}]}}}
    from experiment_design import build_experiment_design
    design = build_experiment_design(demo_result, available_hours=4)
    path = generate_lab_manual(demo_result, {"routes": [{"issues": []}]}, design, {"questions": ["示例问题"]},
                               output_path=Path("lab_manual_test.html"))
    print("written:", path, path.exists() if path else False)
