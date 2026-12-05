#!/usr/bin/env python3
"""
SimpRetro result visualizer (retro-agent version).
Converts retro_result.json into an HTML page with molecular structure drawings.
Forward-synthesis direction · single-arrow layout · 60% SVG size.
Supports Chinese/English labels via --lang.

Usage:
  python visualize.py retro_result.json                    # output: retro_result_view.html
  python visualize.py retro_result.json -o custom.html
  python visualize.py retro_result.json --lang zh
"""

import argparse
import csv
import json
import os
import re
import sys

from rdkit import Chem
from rdkit.Chem import AllChem
from rdkit.Chem.Draw import rdMolDraw2D

try:
    import inventory
except Exception:
    inventory = None


_DIAZO_RE = re.compile(r"\[N\+\]#N")


def _normalize_smiles(smiles):
    """返回可用于 RDKit 绘图的 SMILES。

    重氮盐有两种写法：
      - Ar-[N+]#N（电荷在中间 N）→ RDKit 可能接受也可能拒绝；
      - Ar-N#[N+]（电荷在末端 N）→ 另一种等价写法。
    策略：先试原写法；失败再交换电荷位置；最后去掉 .[Cl-]/.[Na+] 等反离子。
    """
    s = (smiles or "").strip()
    if not s:
        return s

    def _strip_counterions(text):
        frags = [f for f in text.split(".") if f.strip()]
        if len(frags) > 1:
            carbon = [f for f in frags if "C" in f or "c" in f]
            if carbon:
                return max(carbon, key=len)
        return text

    raw = _strip_counterions(s)
    if Chem.MolFromSmiles(raw) is not None:
        return raw
    swapped = _strip_counterions(_DIAZO_RE.sub("N#[N+]", s))
    if swapped != raw and Chem.MolFromSmiles(swapped) is not None:
        return swapped
    return raw


try:
    from rdkit.Chem import AllChem as _AllChem

    _CANNIZZARO_ALC_TO_ACID = _AllChem.ReactionFromSmarts(
        "[CH2:1](-[OH])-[c:2]>>[C:1](=[O])(-[OH])-[c:2]")
    _CANNIZZARO_ACID_TO_ALC = _AllChem.ReactionFromSmarts(
        "[C:1](=[O])(-[OH])-[c:2]>>[CH2:1](-[OH])-[c:2]")
except Exception:
    _CANNIZZARO_ALC_TO_ACID = None
    _CANNIZZARO_ACID_TO_ALC = None


def _is_cannizzaro(*texts):
    blob = " ".join(str(t or "") for t in texts).lower()
    return ("cannizzaro" in blob) or ("坎尼扎罗" in blob) or ("康尼扎罗" in blob)


def _cannizzaro_co_product(smiles):
    """若产物是 Cannizzaro 的醇/酸，返回同一步联产的另一种产物 SMILES。"""
    if _CANNIZZARO_ALC_TO_ACID is None:
        return None
    mol = Chem.MolFromSmiles(smiles or "")
    if mol is None:
        return None
    for rxn in (_CANNIZZARO_ALC_TO_ACID, _CANNIZZARO_ACID_TO_ALC):
        try:
            results = rxn.RunReactants((mol,))
        except Exception:
            continue
        for group in results:
            for prod in group:
                try:
                    Chem.SanitizeMol(prod)
                    smi = Chem.MolToSmiles(prod)
                except Exception:
                    continue
                if smi and smi != smiles:
                    return smi
    return None


def smiles_to_svg_full(smiles, width=240, height=180):
    """Convert SMILES to inline SVG string, keeping ALL elements intact."""
    smiles = _normalize_smiles(smiles)
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return f'<div style="color:#999;font-size:11px;">Invalid: {smiles}</div>'
    try:
        AllChem.Compute2DCoords(mol)
    except Exception:
        pass
    drawer = rdMolDraw2D.MolDraw2DSVG(width, height)
    drawer.DrawMolecule(mol)
    drawer.FinishDrawing()
    svg = drawer.GetDrawingText()
    svg = svg.replace('<?xml version="1.0"?>', '')
    svg = svg.replace('<svg', '<svg class="mol-svg"')
    return svg


# 常见"清除剂/添加剂"：出现在 expanded_smiles 里但不是底物，路线图不画成主反应物
_ADDITIVE_CANON = {
    "CC=C(C)C",   # 2-甲基-2-丁烯：Pinnick 氧化中作次氯酸清除剂
    "CC(=C)C",    # 异丁烯：同类清除剂
    "CC(C)=C",
}


def _classify_species(smiles):
    """把参与绘图的物种分类：mol（正常分子）/ placeholder（重氮盐等）/ drop（水、离子等试剂）/ invalid。"""
    s = _normalize_smiles(smiles)
    if not s:
        return ("drop", "")
    mol = Chem.MolFromSmiles(s)
    if mol is None:
        low = s.replace(" ", "")
        if "[N+]#N" in low or "N#N" in low:
            return ("placeholder", "重氮盐")
        if "Mg" in low:
            return ("placeholder", "格氏试剂")
        if "Li" in low:
            return ("placeholder", "有机锂")
        return ("invalid", "")
    if not any(a.GetSymbol() == "C" for a in mol.GetAtoms()):
        return ("drop", "")
    # 清除剂/添加剂（如 Pinnick 氧化中的 2-甲基-2-丁烯）不是底物，不画成主反应物
    try:
        canon = Chem.MolToSmiles(mol)
    except Exception:
        canon = ""
    if canon in _ADDITIVE_CANON:
        return ("drop", "")
    return ("mol", "")


def _make_placeholder_box(label, smiles=""):
    """无有效 2D 结构的物种（如重氮盐）用占位卡片显示。"""
    return f'''<div class="mol-wrap mol-placeholder">
        <div class="ph-label">{esc(label)}</div>
        <div class="ml">ArN<sub>2</sub><sup>+</sup> 等活性物种 · 结构示意</div>
    </div>'''




def esc(text):
    """Escape HTML special characters."""
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _load_common_names():
    """Load SMILES→common_name mapping from CSV file."""
    names = {}
    csv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "common_names.csv")
    if not os.path.exists(csv_path):
        return names
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader, None)
        for row in reader:
            if len(row) >= 2:
                names[row[0].strip()] = row[1].strip()
    return names


_COMMON_NAMES = _load_common_names()

def _load_common_names_zh():
    """Load SMILES→中文常用名 mapping (common_names_zh.csv)."""
    names = {}
    csv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "common_names_zh.csv")
    if not os.path.exists(csv_path):
        return names
    with open(csv_path, "r", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        next(reader, None)
        for row in reader:
            if len(row) >= 2:
                names[row[0].strip()] = row[1].strip()
    return names


_COMMON_NAMES_ZH = _load_common_names_zh()
_ACTIVE_LANG = "en"


def _localized_name(name_en):
    """中文界面下把英文常用名换成「中文（English）」形式。"""
    if not name_en:
        return name_en
    if _ACTIVE_LANG == "zh":
        for smiles, zh in _COMMON_NAMES_ZH.items():
            if _COMMON_NAMES.get(smiles) == name_en:
                return f"{zh}（{name_en}）"
    return name_en



def _common_name(smiles):
    """Return common name for a SMILES, or empty string if unknown."""
    if not smiles:
        return ""
    if smiles in _COMMON_NAMES:
        return _COMMON_NAMES[smiles]
    try:
        mol = Chem.MolFromSmiles(smiles)
        if mol is not None:
            cansmi = Chem.MolToSmiles(mol)
            if cansmi in _COMMON_NAMES:
                return _COMMON_NAMES[cansmi]
    except Exception:
        pass
    return ""


def classify_reaction(template_str, condition_list, reaction_type=None):
    """Infer a short reaction type label.

    Prefers LLM-provided reaction_type if available; falls back to hard-coded
    rule-based classification from SMARTS template and conditions.
    """
    if reaction_type:
        return reaction_type
    t = template_str or ""
    conds = condition_list or []

    if t.count(">>") == 1:
        parts = t.split(">>")
        if len(parts) == 2:
            prod_side = parts[1]
            if prod_side.count(".") >= 1 and ("C=" in prod_side or "c1" in prod_side):
                cc_count = sum(1 for f in prod_side.split(".") if "C=" in f or "c1" in f)
                if cc_count >= 2:
                    return "Retro Diels-Alder"

    has_halogen_prod = any(h in t.split(">>")[-1] for h in ["Br-", "Cl-", "I-", "F-"])
    has_alkene_prod = "C=" in t.split(">>")[-1]
    if has_halogen_prod and has_alkene_prod:
        return "Elimination"

    if any(h in t for h in [">>Br-[Br", ">>Cl-[Cl", ">>BrBr", ">>ClCl"]):
        return "Halogenation"

    if "=[O" in t and ("OH" in t or "[OH" in t):
        return "Oxidation"

    if "=[O" in t and (">>[CH" in t or ">>[CH2" in t):
        cs = " ".join(conds)
        if "Zn(Hg)" in cs or "N2H4" in cs:
            return "Reduction"
        return "Reduction"

    cs = " ".join(conds)
    if "H2O" in cs or "NaOH" in cs.split(",") or "OH-" in cs:
        if "OH" in t or "O-" in t:
            return "Hydrolysis"

    if conds:
        c0 = conds[0] if isinstance(conds, list) else conds
        if "KMnO4" in c0 or "CrO3" in c0 or "CuCrO4" in c0:
            return "Oxidation"
        if "Zn(Hg)" in c0 or "N2H4" in c0:
            return "Reduction"
        if "H2" in c0 and ("Pd" in c0 or "Ni" in c0 or "Pt" in c0):
            return "Catalytic hydrogenation"

    return ""


# ── 反应类型中文化（--lang zh 时用于卡片与小结） ──
_RXN_ZH = {
    "retro diels-alder": "Diels-Alder 反应（环加成）",
    "diels-alder": "Diels-Alder 反应（环加成）",
    "elimination": "消除反应",
    "halogenation": "卤代反应",
    "oxidation": "氧化反应",
    "reduction": "还原反应",
    "hydrolysis": "水解反应",
    "catalytic hydrogenation": "催化加氢",
    "aldol condensation": "羟醛缩合（Aldol）",
    "claisen condensation": "Claisen 缩合",
    "conjugate addition": "1,4-共轭加成（Michael 加成）",
    "michael addition": "Michael 加成",
    "gilman cuprate formation": "Gilman 铜试剂制备",
    "grignard": "Grignard 反应",
    "grignard addition": "Grignard 加成",
    "wittig": "Wittig 反应",
    "esterification": "酯化反应",
    "amidation": "酰胺化反应",
    "acylation": "酰化反应",
    "protection": "保护基引入",
    "deprotection": "脱保护",
    "substitution": "取代反应",
    "nucleophilic substitution": "亲核取代",
    "coupling": "偶联反应",
    "cross-coupling": "交叉偶联",
    "hydrogenation": "加氢反应",
    "nitration": "硝化反应",
    "sulfonation": "磺化反应",
    "friedel-crafts acylation": "Friedel-Crafts 酰基化",
    "friedel-crafts alkylation": "Friedel-Crafts 烷基化",
    "enamine formation": "烯胺生成",
    "acetalization": "缩醛/缩酮化",
    "decarboxylation": "脱羧反应",
    "rearrangement": "重排反应",
    "addition": "加成反应",
    "epoxidation": "环氧化",
    "hydration": "水合反应",
    "dehydration": "脱水反应",
    "condensation": "缩合反应",
    "nitro reduction": "硝基还原",
    "oxidative cleavage": "氧化裂解",
    "hydroboration": "硼氢化-氧化",
    "oxymercuration": "羟汞化-脱汞",
    "halogen addition": "卤素加成",
    "hydrohalogenation": "卤化氢加成",
    "ester hydrolysis": "酯水解",
    "amide hydrolysis": "酰胺水解",
    "nitrile hydrolysis": "腈水解",
    "acetal formation": "缩醛/缩酮生成",
    "imine formation": "亚胺生成",
    "reductive amination": "还原胺化",
    "diazotization": "重氮化",
    "sandmeyer": "Sandmeyer 反应",
    "alkylation": "烷基化反应",
    "condensation": "缩合反应",
    "alkylation": "烷基化反应",
}


def _localize_rxn(label, lang="en"):
    """把英文反应类型标签翻译成中文（未知类型保留原文）。"""
    if not label or lang != "zh":
        return label
    key = label.strip().lower()
    if key in _RXN_ZH:
        return _RXN_ZH[key]
    for en, zh in _RXN_ZH.items():
        if en in key:
            return zh
    return label


def _rxn_type_class(label):
    ll = label.lower()
    if "diels-alder" in ll:
        return "rxn-type-da"
    if "esterification" in ll or "amidation" in ll or "acylation" in ll:
        return "rxn-type-ester"
    if "coupling" in ll or "cross-coupling" in ll:
        return "rxn-type-coupling"
    if "elimination" in ll or "dehydrohalogenation" in ll:
        return "rxn-type-elim"
    if "reduct" in ll or "hydrogenation" in ll:
        return "rxn-type-red"
    if "oxid" in ll:
        return "rxn-type-ox"
    if "halogen" in ll or "bromin" in ll or "chlorin" in ll or "iodin" in ll:
        return "rxn-type-hal"
    if "hydrolysis" in ll:
        return "rxn-type-hydro"
    if "substitution" in ll or "sn1" in ll or "sn2" in ll:
        return "rxn-type-sub"
    if "addition" in ll or "grignard" in ll or "wittig" in ll or "aldol" in ll:
        return "rxn-type-add"
    if "alkylation" in ll:
        return "rxn-type-alk"
    return "rxn-type-default"


def _dedup_conditions(cond_list):
    """Deduplicate reaction conditions, preserving order."""
    if not cond_list:
        return ""
    seen = set()
    unique = []
    for c in cond_list:
        c = str(c).strip()
        if c and c not in seen:
            seen.add(c)
            unique.append(c)
    return ", ".join(unique)


def _split_cond_lines(conditions):
    """把条件拆成最多两行短文本，避免长条件把箭头撑爆。

    返回 (lines, full_text)。lines 为 1-2 个短字符串；full_text 用于 title 提示。
    """
    full = (conditions or "").strip()
    if not full:
        return [], ""
    parts = [p.strip() for p in re.split(r"[,，;；]|\s/\s", full) if p and p.strip()]
    reagents, solvents, temps, times, workups = [], [], [], [], []
    for p in parts:
        low = p.lower()
        if re.search(r"°c|℃|回流|室温|reflux|\b\d+\s*~\s*\d+\s*°?c", p, re.I):
            temps.append(p)
        elif re.search(r"\b\d+(\.\d+)?\s*(h|min|小时|分钟)\b", p, re.I):
            times.append(p)
        elif re.search(r"萃取|洗涤|干燥|浓缩|重结晶|柱层析|淬灭|水解|过滤|蒸馏", p):
            workups.append(p)
        elif re.search(r"ch2cl2|dcm|meoh|etoh|thf|dmf|et2o|etoac|chcl3|丙酮|乙醇|甲醇|二氯甲烷|乙酸乙酯|石油醚|乙醚|四氢呋喃|二甲基甲酰胺|甲苯|水", low):
            solvents.append(p)
        else:
            reagents.append(p)

    def _join(items, prefix, limit=3):
        if not items:
            return ""
        shown = items[:limit]
        text = "、".join(shown)
        if len(items) > limit:
            text += f" 等{len(items)}项"
        return f"{prefix}{text}"

    line1 = _join(reagents, "试剂：")
    bits = [_join(solvents, "溶剂："), " ".join(temps), " ".join(times), _join(workups, "") ]
    line2 = " · ".join(b for b in bits if b)
    lines = [x for x in (line1, line2) if x]
    if not lines:
        lines = [full]
    return lines[:2], full


def _make_cond_bar(conditions):
    """路线图步骤中不再显示条件文字行（用户要求删除；完整条件见路线小结与预习报告）。"""
    return ""


def _make_arrow_section(conditions, rxn_label, rxn_cls):
    """Build the single-arrow HTML with structured conditions above."""
    lines, full = _split_cond_lines(conditions)
    if lines:
        cond_html = "".join(
            f'<span class="cond-line" title="{esc(full)}">{esc(line)}</span>' for line in lines
        )
    else:
        cond_html = '<span class="cond-line"></span>'
    return f'''<div class="arrow-section">
        <span class="cond-box">{cond_html}</span>
        <span class="rxn-type {rxn_cls}">{esc(rxn_label)}</span>
        <span class="arrow-line"></span>
    </div>'''


def _make_mol_box(svg, smiles, name="", stock=None, stock_label="In Stock",
                  lab_status=None, purchasable=None, middle=False):
    """Build a molecule display box, with common name and inventory tags."""
    tags = ""
    if middle:
        mid_label = "中间体" if _ACTIVE_LANG == "zh" else "intermediate"
        tags += f'<span class="stock-mid">{esc(mid_label)}</span>'
    else:
        if lab_status:
            lab_cls = {"有": "stock-lab-yes", "禁用": "stock-lab-ban", "未登记": "stock-lab-unk"}.get(lab_status, "stock-lab-no")
            lab_text = f"实验室{lab_status}" if _ACTIVE_LANG == "zh" else f"Lab: {lab_status}"
            tags += f'<span class="stock-lab {lab_cls}">{esc(lab_text)}</span>'
        if purchasable is not None:
            if purchasable:
                tags += '<span class="stock-buy stock-buy-yes">可购</span>' if _ACTIVE_LANG == "zh" else '<span class="stock-buy stock-buy-yes">buyable</span>'
            else:
                tags += '<span class="stock-buy stock-buy-no">不可购</span>' if _ACTIVE_LANG == "zh" else '<span class="stock-buy stock-buy-no">not buyable</span>'
    disp_smiles = _normalize_smiles(smiles)
    name_html = f'<span class="hl">{esc(name)}</span><br>' if name else ""
    cname = _localized_name(_common_name(disp_smiles))
    cname_html = f'<br><span class="cname">{esc(cname)}</span>' if cname else ""
    return f'''<div class="mol-wrap">
        {svg}
        <div class="ml">{name_html}{esc(disp_smiles)}{cname_html} {tags}</div>
    </div>'''


def _make_target_mol_box(svg, smiles, name="", mw="", target_label="target"):
    """Build a target molecule display box with distinctive label."""
    name_html = f'<span class="hl">{esc(_localized_name(name))}</span><br>' if name else ""
    mw_label = "分子量" if _ACTIVE_LANG == "zh" else "MW"
    mw_html = f'<br>{mw_label}: {esc(mw)}' if mw else ""
    disp_smiles = _normalize_smiles(smiles)
    return f'''<div class="mol-wrap mol-target">
        {svg}
        <div class="ml">{name_html}{esc(disp_smiles)}{mw_html}
            <span class="target-label">{esc(target_label)}</span>
        </div>
    </div>'''


def _add_summary(parts, data, display_routes, L):
    """Generate route-by-route summary below the route cards."""
    all_routes = data["data"].get("all_routes", [])
    engine_count = len(all_routes)
    target = data["data"]["target_molecule"]
    zh = L.get("lang") == "zh"

    parts.append('<div class="info-box">')
    parts.append(f'<strong>{esc(L.get("summary_title", "Route Summary"))}</strong><br><br>')

    if not display_routes:
        parts.append(esc(L["no_route"]))
    else:
        for i, route in enumerate(display_routes):
            score = route.get("route_score", 0)
            steps = route.get("steps", len(route.get("steps_history", [])))
            source = route.get("source", "simpretro")
            source_label = L.get("source_llm") if source == "llm" else L.get("source_engine")
            rank = i + 1
            is_best = False
            best_mark = f'（{L["best_route"]}）' if (is_best and zh) else (f' ({L["best_route"]})' if is_best else "")

            steps_hist = route.get("steps_history", [])
            if not steps_hist:
                # 单步路线没有 steps_history：用路线自身字段合成一条“步骤”
                single_type = route.get("reaction_type") or classify_reaction(
                    route.get("reaction_template", ""),
                    route.get("reaction_condition", []),
                )
                single_cond = _dedup_conditions(route.get("reaction_condition", []))
                steps_hist = [{
                    "reaction_type": single_type,
                    "reaction_condition": [single_cond] if single_cond else [],
                }]
            steps = max(int(route.get("steps") or 0), len(steps_hist))
            rxn_types = []
            conditions = []
            for step in reversed(steps_hist):
                rt = step.get("reaction_type", "")
                if rt and rt not in rxn_types:
                    rxn_types.append(rt)
                cond = _dedup_conditions(step.get("reaction_condition", []))
                if cond:
                    conditions.append(cond)

            if zh:
                parts.append(f'<b>{esc(source_label)} 路线 {rank}{best_mark}（共 {steps} 步）</b><br>')
                parts.append(f'这条路线正向合成共 {len(steps_hist)} 步。')
                if conditions:
                    parts.append(f'关键反应条件：{" → ".join(esc(c) for c in conditions)}。')
                if rxn_types:
                    localized = [_localize_rxn(t, "zh") for t in rxn_types]
                    parts.append(f'用到的反应类型：{"、".join(esc(t) for t in localized)}。')
                leaves = route.get("leaf_reactants", [])
                if leaves:
                    in_stock = [l for l in leaves if l.get("in_stock")]
                    parts.append(f'起始原料：{len(in_stock)}/{len(leaves)} 在库中。')
                parts.append('<br><br>')
            else:
                if source == "llm":
                    parts.append(f'<b>{source_label} {L["route"]} {rank}{best_mark} '
                                 f'({steps} {L.get("steps_suffix", "step(s)")})</b><br>')
                else:
                    parts.append(f'<b>{source_label} {L["route"]} {rank}{best_mark} '
                                 f'({steps} {L.get("steps_suffix", "step(s)")})</b><br>')
                parts.append(f'{len(steps_hist)} {L.get("step_label", "forward steps")}. ')
                if conditions:
                    parts.append(f'{L.get("key_reactions", "Key reactions")}: {" → ".join(esc(c) for c in conditions)}. ')
                if rxn_types:
                    parts.append(f'{L.get("rxn_types_label", "Reaction types")}: {", ".join(esc(t) for t in rxn_types)}. ')
                leaves = route.get("leaf_reactants", [])
                if leaves:
                    in_stock = [l for l in leaves if l.get("in_stock")]
                    parts.append(f'{len(in_stock)}/{len(leaves)} {L.get("stock_suffix", "leaf reactant(s) in stock")}.')
                parts.append('<br><br>')

    # Footer line
    parts.append('<span style="font-size:10px;color:#888">')
    if zh:
        parts.append(f'{esc(L.get("target_label", "目标分子"))}：{esc(target["smiles"])} · 分子量：{esc(str(target.get("molecular_weight", "")))}')
        if engine_count > 0:
            parts.append(f' · {esc(L.get("engine_label", "引擎共返回"))} {engine_count} {esc(L.get("total_routes", "条路线"))}')
    else:
        parts.append(f'{L.get("target_label", "Target")}: {esc(target["smiles"])} · MW: {esc(str(target.get("molecular_weight", "")))}')
        if engine_count > 0:
            parts.append(f' · {L.get("engine_label", "Engine")}: {engine_count} {L.get("total_routes", "route(s)")}')
    parts.append('</span>')
    if zh and L.get("reading_tips"):
        parts.append(f'<br><span style="font-size:10px;color:#888">{esc(L.get("reading_tips"))}</span>')
    parts.append('</div>')


def generate_flowchart_html(data, output_path, lang="en"):
    """Generate a flowchart-style HTML visualization with forward-direction single-arrow layout."""
    # Language-specific labels
    LABELS = {
        "en": {
            "lang": "en",
            "title": "Synthetic Route Analysis",
            "route": "Route",
            "best_route": "Recommended route",
            "step": "Step",
            "target": "target",
            "in_stock": "In Stock",
            "steps_suffix": "step(s)",
            "footer": "This result is a heuristic suggestion, not an experimentally validated protocol. Retro-Learn Retrosynthesis Engine",
            "no_route": "No viable route found.",
            "summary_title": "Route Summary",
            "best_tag": "Recommended",
            "source_llm": "Retro-Learn + LLM designed",
            "source_engine": "Retro-Learn",
            "step_label": "forward steps",
            "key_reactions": "Key reactions",
            "rxn_types_label": "Reaction types",
            "stock_suffix": "leaf reactant(s) in stock",
            "target_label": "Target",
            "engine_label": "Engine",
            "total_routes": "route(s)",
            "reading_tips": "",
        },
        "zh": {
            "lang": "zh",
            "title": "合成路线分析",
            "route": "路线",
            "best_route": "推荐路线",
            "step": "步骤",
            "target": "目标",
            "in_stock": "有库存",
            "steps_suffix": "步",
            "footer": "以上路线为计算辅助建议，未经实验验证。Retro-Learn 逆合成引擎",
            "no_route": "未找到可行路线。",
            "summary_title": "路线小结（给本科生看的版本）",
            "best_tag": "推荐",
            "source_llm": "Retro-Learn + 大模型设计",
            "source_engine": "Retro-Learn 引擎",
            "step_label": "步（正向合成）",
            "key_reactions": "关键反应条件",
            "rxn_types_label": "用到的反应类型",
            "stock_suffix": "起始原料在库中",
            "target_label": "目标分子",
            "engine_label": "引擎共返回",
            "total_routes": "条路线",
            "reading_tips": "读图提示：eq = 当量；THF = 四氢呋喃；rt = 室温；reflux = 回流；sat. = 饱和溶液；CuI = 碘化亚铜；EtMgBr = 乙基溴化镁。",
        },
    }
    globals()["_ACTIVE_LANG"] = lang
    L = LABELS.get(lang, LABELS["en"])

    target = data["data"]["target_molecule"]
    mode = data["data"].get("mode", "single_step")
    target_svg = smiles_to_svg_full(target["smiles"], 200, 160)
    target_name = _common_name(target["smiles"]) or ""
    target_mw = target.get("molecular_weight", "")

    # Build HTML using string concatenation (NOT f-string for CSS) to avoid {} conflicts
    parts = []

    # --- HTML header + CSS (plain string, no f-string!) ---
    parts.append(f'<!DOCTYPE html>\n<html lang="{lang}">\n<head>')
    parts.append('<meta charset="UTF-8">')
    parts.append('<title>Retro-Learn Retrosynthesis Result</title>')
    parts.append('<style>')
    parts.append('  * { margin: 0; padding: 0; box-sizing: border-box; }')
    parts.append("  body { font-family: -apple-system, 'Segoe UI', sans-serif; background: #f8f8f6; color: #2c2c2a; padding: 24px; max-width: 850px; margin: 0 auto; }")
    parts.append('  h1 { font-size: 18px; font-weight: 500; margin-bottom: 20px; color: #26215C; }')
    parts.append('  .target-card { background: #EEEDFE; border: 1.5px solid #534AB7; border-radius: 12px; padding: 14px; text-align: center; margin-bottom: 20px; }')
    parts.append('  .target-card .label { font-size: 13px; font-weight: 500; color: #26215C; margin-bottom: 2px; }')
    parts.append("  .target-card .smiles { font-family: 'Courier New', monospace; font-size: 12px; color: #534AB7; }")
    parts.append('  .target-card .mw { font-size: 11px; color: #3C3489; }')
    parts.append('  .target-card .mol-container { display: flex; justify-content: center; margin: 6px 0; }')
    parts.append('  .target-card .mol-svg { max-width: 140px; height: auto; }')
    parts.append('')
    parts.append('  .route-card { background: #fff; border-radius: 10px; padding: 16px 20px; margin-bottom: 16px; border: 1.5px solid; }')
    parts.append('  .route-best { background: #e1f5ee; border-color: #0F6E56; }')
    parts.append('  .route-normal { background: #f1efe8; border-color: #b4b2a9; }')
    parts.append('  .route-header { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; flex-wrap: wrap; }')
    parts.append('  .route-badge { display: inline-block; padding: 2px 8px; border-radius: 5px; font-size: 11px; font-weight: 500; color: #fff; }')
    parts.append('  .route-best .route-badge { background: #0F6E56; }')
    parts.append('  .route-normal .route-badge { background: #5F5E5A; }')
    parts.append('  .route-score { font-size: 12px; font-weight: 500; }')
    parts.append('  .route-best .route-score { color: #04342C; }')
    parts.append('  .route-normal .route-score { color: #444441; }')
    parts.append('  .best-tag { display: inline-block; padding: 2px 8px; border-radius: 8px; background: rgba(29,158,117,0.15); font-size: 10px; font-weight: 500; color: #0F6E56; }')
    parts.append('  .source-tag { display: inline-block; padding: 2px 8px; border-radius: 8px; background: rgba(83,74,183,0.12); font-size: 10px; font-weight: 500; color: #534AB7; }')
    parts.append('')
    parts.append('  /* Single-arrow reaction step */')
    parts.append('  .step { display: flex; align-items: center; justify-content: center; gap: 0; padding: 6px 0; flex-wrap: nowrap; overflow: hidden; }')
    parts.append('  .step-cond-bar { display: flex; justify-content: center; width: 100%; padding: 2px 4px 0; }')
    parts.append('  .step-cond-bar .cond-box { display: flex; flex-direction: column; gap: 1px; max-width: 96%; }')
    parts.append('  .step-cond-bar .cond-line { font-size: 10px; font-weight: 500; color: #3C3489; text-align: center; line-height: 1.5; white-space: normal; overflow: visible; word-break: normal; overflow-wrap: break-word; display: block; max-width: 100%; }')
    parts.append('  .reactants { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; justify-content: center; }')
    parts.append('  .mol-wrap { display: flex; flex-direction: column; align-items: center; }')
    parts.append('  .mol-wrap .mol-svg { max-width: 100px; height: auto; }')
    parts.append('  .mol-wrap .ml { font-size: 10px; color: #5F5E5A; text-align: center; margin-top: 2px; line-height: 1.3; }')
    parts.append('  .mol-wrap .ml .hl { font-weight: 500; color: #26215C; }')
    parts.append('  .mol-wrap .ml .stock-in, .stock-in { display: inline-block; padding: 1px 5px; border-radius: 3px; font-size: 9px; background: #e1f5ee; color: #085041; }')
    parts.append('  .mol-wrap .ml .stock-out, .stock-out { display: inline-block; padding: 1px 5px; border-radius: 3px; font-size: 9px; background: #fcebeb; color: #791f1f; }')
    parts.append('  .mol-wrap .ml .cname, .cname { font-size: 9px; color: #6b6b6b; font-style: italic; }')
    parts.append('  .plus { font-size: 14px; color: #888; margin: 0 2px; }')
    parts.append('')
    parts.append('  /* Arrow with conditions above */')
    parts.append('  .arrow-section { display: flex; flex-direction: column; align-items: center; flex: 1 1 auto; min-width: 140px; max-width: 46%; }')
    parts.append('  .arrow-section .cond-box { display: flex; flex-direction: column; gap: 1px; width: 100%; overflow: visible; }')
    parts.append('  .arrow-section .cond-line { font-size: 10px; font-weight: 500; color: #3C3489; text-align: center; line-height: 1.4; white-space: normal; overflow: visible; text-overflow: clip; max-width: 100%; display: block; word-break: break-word; }')
    parts.append('  .arrow-section .rxn-type { font-size: 9px; margin-top: 2px; padding: 1px 5px; border-radius: 3px; font-weight: 500; display: inline-block; }')
    parts.append('  .arrow-section .arrow-line { display: block; width: 100%; height: 2px; background: #534AB7; margin: 4px 0; position: relative; }')
    parts.append("  .arrow-section .arrow-line::after { content: ''; position: absolute; right: -2px; top: -5px; border-left: 8px solid #534AB7; border-top: 6px solid transparent; border-bottom: 6px solid transparent; }")
    parts.append('')
    parts.append('  .rxn-type-elim { background: #e8f4fd; color: #1a5c8a; }')
    parts.append('  .rxn-type-red { background: #e8fde8; color: #1a6b1a; }')
    parts.append('  .rxn-type-ox { background: #fde8e8; color: #8a1a1a; }')
    parts.append('  .rxn-type-hal { background: #f3e8fd; color: #5c1a8a; }')
    parts.append('  .rxn-type-da { background: #fffbe0; color: #6b5a00; }')
    parts.append('  .rxn-type-ester { background: #fde8f3; color: #8a1a5c; }')
    parts.append('  .rxn-type-coupling { background: #fff0e0; color: #8a4a1a; }')
    parts.append('  .rxn-type-hydro { background: #e0f8f8; color: #1a6b6b; }')
    parts.append('  .rxn-type-sub { background: #e0f0f8; color: #1a4a6b; }')
    parts.append('  .rxn-type-add { background: #e8fde4; color: #2a6b1a; }')
    parts.append('  .rxn-type-alk { background: #f0e8fd; color: #4a1a8a; }')
    parts.append('  .rxn-type-default { background: #f0f0f0; color: #555; }')
    parts.append('')
    parts.append('  .step-chain { display: block; padding: 4px 0; }')
    parts.append('  .step-row { display: block; margin-bottom: 4px; }')
    parts.append('  .step-label { font-size: 10px; color: #aaa; margin: 10px 0 2px 0; padding-left: 6px; letter-spacing: 0.3px; }')
    parts.append('  .step-label:first-child { margin-top: 4px; }')
    parts.append('  .branch-btn { margin-left: 10px; border: 1px solid #bee3f8; background: #eef7ff; color: #2b6cb0; border-radius: 99px; padding: 2px 9px; font-size: 10.5px; cursor: pointer; font-family: inherit; }')
    parts.append('  .branch-btn:hover { background: #d9edff; border-color: #3182ce; }')
    parts.append('  .chain-mol { display: flex; flex-direction: column; align-items: center; }')
    parts.append('  .chain-mol .mol-svg { max-width: 90px; height: auto; }')
    parts.append('  .chain-mol .cl { font-size: 9px; color: #5F5E5A; text-align: center; margin-top: 1px; line-height: 1.2; }')
    parts.append('  .chain-mol .cl .cname { font-size: 8px; color: #6b6b6b; font-style: italic; }')
    parts.append('')
    parts.append('  .info-line { font-size: 11px; color: #555; margin-top: 6px; line-height: 1.6; }')
    parts.append('  .footer { font-size: 11px; color: #999; text-align: center; margin-top: 20px; padding: 12px; border-top: 1px solid #eee; }')
    parts.append('  .info-box { background: #EEEDFE; border: 1.5px solid #534AB7; border-radius: 10px; padding: 14px 18px; margin-top: 16px; font-size: 12px; line-height: 1.8; }')
    parts.append('  .source-sr { display: inline-block; padding: 1px 6px; border-radius: 4px; font-size: 9px; font-weight: 500; color: #4338CA; background: #e8e6ff; border: 1px solid #534AB7; }')
    parts.append('  .source-llm { display: inline-block; padding: 1px 6px; border-radius: 4px; font-size: 9px; font-weight: 500; color: #856404; background: #fff3cd; border: 1px solid #ffc107; }')
    parts.append('')
    parts.append('  /* Target molecule distinctive styling */')
    parts.append('  .mol-target { position: relative; }')
    parts.append('  .mol-target .mol-svg { border: 2px solid #4338CA; border-radius: 6px; background: #EEEDFE; }')
    parts.append('  .target-label { display: inline-block; margin-left: 6px; padding: 2px 8px; border-radius: 4px; font-size: 10px; font-weight: 600; color: #fff; background: #4338CA; letter-spacing: 0.5px; vertical-align: middle; }')
    parts.append('  .group-title { font-size: 13.5px; font-weight: 600; color: #2A4A7F; margin: 16px 0 4px; }')
    parts.append('  .group-empty { font-size: 11.5px; color: #975A16; background: #FFFFF0; border: 1px solid #F6E05E; border-radius: 8px; padding: 8px 12px; margin: 6px 0 10px; }')
    parts.append('  .constraint-ok { font-size: 10px; color: #276749; background: #F0FFF4; border: 1px solid #9AE6B4; border-radius: 10px; padding: 1px 7px; }')
    parts.append('  .constraint-warn { font-size: 10px; color: #975A16; background: #FFFFF0; border: 1px solid #F6E05E; border-radius: 10px; padding: 1px 7px; }')
    parts.append('  .ref-group { margin-top: 18px; }')
    parts.append('  .ref-group summary { cursor: pointer; font-size: 13px; font-weight: 600; color: #4A5568; padding: 9px 12px; background: #F7FAFC; border: 1px dashed #CBD5E0; border-radius: 8px; list-style: none; }')
    parts.append('  .stock-lab, .stock-buy, .stock-mid { font-size: 9px; border-radius: 8px; padding: 0px 5px; margin-left: 3px; }')
    parts.append('  .stock-lab-yes { background:#F0FFF4; color:#276749; border:1px solid #9AE6B4; }')
    parts.append('  .stock-lab-no { background:#FFFAF0; color:#975A16; border:1px solid #F6E05E; }')
    parts.append('  .stock-lab-ban { background:#FFF5F5; color:#C53030; border:1px solid #FEB2B2; }')
    parts.append('  .stock-lab-unk { background:#F7FAFC; color:#718096; border:1px solid #E2E8F0; }')
    parts.append('  .stock-buy-yes { background:#EBF8FF; color:#2B6CB0; border:1px solid #90CDF4; }')
    parts.append('  .stock-buy-no { background:#F7FAFC; color:#A0AEC0; border:1px solid #E2E8F0; }')
    parts.append('  .stock-mid { background:#EDF2F7; color:#4A5568; border:1px solid #CBD5E0; }')
    parts.append('  .stock-line { font-size: 10.5px; color: #4A5568; background: #F7FAFC; border: 1px dashed #CBD5E0; border-radius: 8px; padding: 4px 9px; margin: 4px 0 10px; }')
    parts.append('  .mol-placeholder { background: #F7FAFC; border: 1px dashed #A0AEC0; border-radius: 10px; padding: 10px 8px; min-width: 130px; }')
    parts.append("  .mol-placeholder .ph-label { font-size: 16px; font-weight: 700; color: #2D3748; text-align: center; margin-bottom: 4px; }")
    parts.append('</style>')
    parts.append('</head>')
    parts.append('<body>')
    parts.append(f'<h1>{esc(L["title"])}</h1>')

    # --- Target card ---
    parts.append(f'<div class="target-card">')
    parts.append(f'  {_make_target_mol_box(target_svg, target["smiles"], target_name, str(target_mw), target_label=L["target"])}')
    parts.append(f'</div>')

    display_routes = []  # populated below, used by _add_summary

    if mode == "single_step":
        routes = data["data"].get("retrosynthesis_routes", [])
        display_routes = routes
        for route in routes:
            rank = route["route_rank"]
            score = route["score"]
            is_best = False
            card_cls = "route-normal"
            cond = _dedup_conditions(route.get("reaction_condition", []))
            rxn_label = classify_reaction(route.get("reaction_template", ""), route.get("reaction_condition", []), route.get("reaction_type"))
            rxn_cls = _rxn_type_class(rxn_label)
            rxn_display = _localize_rxn(rxn_label, lang)

            parts.append(f'<div class="route-card {card_cls}">')
            parts.append(f'  <div class="route-header">')
            parts.append(f'    <span class="route-badge">{esc(L["route"])} {rank}</span>')
            if is_best:
                parts.append(f'    <span class="best-tag">{esc(L.get("best_tag", "Best"))}</span>')
            source = route.get("source", "")
            if source == "llm":
                parts.append(f'    <span class="source-llm">{esc(L.get("source_llm", "Retro-Learn + LLM designed"))}</span>')
            elif source:
                parts.append(f'    <span class="source-sr">{esc(L.get("source_engine", "Retro-Learn"))}</span>')
            else:
                parts.append(f'    <span class="source-sr">{esc(L.get("source_engine", "Retro-Learn"))}</span>')
            # 评分不展示给学生：只保留路线、条件与步骤
            parts.append(f'  </div>')
            _cond_bar = _make_cond_bar(cond)
            if _cond_bar:
                parts.append(f'  {_cond_bar}')
            parts.append(f'  <div class="step">')

            # Reactants on the left (forward direction)
            parts.append(f'    <div class="reactants">')
            _lab_yes = 0
            _buy_yes = 0
            _leaf_total = 0
            _first = True
            for ri, reactant in enumerate(route.get("reactants", [])):
                _smi = reactant.get("smiles", "")
                _kind, _label = _classify_species(_smi)
                if _kind == "drop":
                    continue
                try:
                    _inv = inventory.lookup_smiles(_smi)
                except Exception:
                    _inv = {"lab_status": "未登记"}
                if not _first:
                    parts.append(f'      <span class="plus">+</span>')
                _first = False
                if _kind == "placeholder":
                    parts.append(f'      {_make_placeholder_box(_label, _smi)}')
                    continue
                _leaf_total += 1
                if _inv.get("lab_status") == "有":
                    _lab_yes += 1
                if reactant.get("in_stock"):
                    _buy_yes += 1
                r_svg = smiles_to_svg_full(_smi, 200, 160)
                _rname = "重氮盐" if "[N+]#N" in _smi else ""
                parts.append(f'      {_make_mol_box(r_svg, _smi, _rname, stock=reactant.get("in_stock"), stock_label=L["in_stock"], lab_status=_inv.get("lab_status"), purchasable=reactant.get("in_stock"))}')
            if _first:
                parts.append(f'      <span class="cond-only">试剂见箭头条件</span>')
            parts.append(f'    </div>')

            # Single arrow with conditions on top
            parts.append(f'    {_make_arrow_section([], rxn_display, rxn_cls)}')

            # Target on the right — with target label
            parts.append(f'    {_make_target_mol_box(target_svg, target["smiles"], target_name, str(target_mw), target_label=L["target"])}')
            if _is_cannizzaro(rxn_display, rxn_label, cond):
                _co = _cannizzaro_co_product(target["smiles"])
                if _co:
                    parts.append('    <span class="plus">+</span>')
                    parts.append('    ' + _make_mol_box(smiles_to_svg_full(_co, 200, 160), _co, "联产产物（歧化）"))

            parts.append(f'  </div>')
            parts.append(f'</div>')

    else:
        # Multi-step — show up to 3 routes from all_routes
        all_routes = data["data"].get("all_routes", [])
        recommended = data["data"].get("recommended_route")
        if not all_routes and recommended:
            all_routes = [{
                "route_rank": 1,
                "route_score": recommended.get("route_score", 0),
                "steps": recommended.get("actual_steps", 0),
                "leaf_reactants": recommended.get("leaf_reactants", []),
                "steps_history": recommended.get("steps", []),
            }]

        # Routes already sorted by agent_runtime: engine(>3) → LLM → engine(≤3)
        # Show up to 3 engine routes + all LLM routes
        display_routes = all_routes[:]
        # Cap engine routes at 3 (LLM routes are always shown)
        engine_count = 0
        capped = []
        for r in display_routes:
            if r.get("source") == "llm":
                capped.append(r)
            elif engine_count < 3:
                capped.append(r)
                engine_count += 1
        display_routes = capped

        # LLM drafts that fail the structural sanity check are not shown as
        # usable routes; keep a single banner so the failure is still visible.
        _struct_prefixes = ("carbon_balance_mismatch", "final_product_mismatch", "llm_design_unverified")
        _rejected_llm = [
            r for r in display_routes
            if r.get("source") == "llm"
            and any(str(x).startswith(_struct_prefixes) for x in (r.get("suspicions") or []))
        ]
        if _rejected_llm:
            display_routes = [r for r in display_routes if r not in _rejected_llm]

        # v2.13.2：按「是否满足用户指定起始原料」分组
        _constraints = ((data.get("data") or {}).get("query_constraints") or {})
        _preferred = _constraints.get("preferred_reactants_canonical") or []
        _preferred_n = len(_preferred)

        def _route_met(r):
            if not _preferred_n:
                return True
            m = r.get("matches_preferred_reactants") or r.get("matched_preferred_reactants") or []
            return len(m) >= _preferred_n

        _matched = [r for r in display_routes if _route_met(r)]
        _unmatched = [r for r in display_routes if not _route_met(r)]
        if _preferred_n:
            display_routes = _matched + _unmatched
        _matched_count = len(_matched)

        # Find best route (highest score) among displayed（有指定原料时只在满足组内评优）
        # A route with failed structural checks is never eligible for "best".
        _best_pool = [r for r in (_matched if _preferred_n else display_routes)
                      if not r.get("suspicions")]
        best_route = _best_pool[0] if _best_pool else None
        best_score = max((r.get("route_score", 0) for r in _best_pool), default=0)

        shown = 0
        _in_ref = False
        if _preferred_n:
            parts.append(f'<div class="group-title">✅ 按你指定的原料设计 <span style="font-weight:400;color:#718096">（满足全部 {_preferred_n} 个指定原料）</span></div>')
        if _rejected_llm:
            _reject_issues = sorted({
                str(x) for r in _rejected_llm for x in (r.get("suspicions") or [])
                if str(x).startswith(_struct_prefixes)
            })
            parts.append(
                '<p style="margin:10px 0 14px;padding:10px 12px;border-radius:8px;'
                'background:#fffaf0;border:1px solid #f6ad55;color:#7b341e;font-size:11px;line-height:1.6;">'
                f'⚠ 大模型草案未通过结构核对（{esc("、".join(_reject_issues))}），已从路线列表中隐藏。'
                '这通常表示该步的原料与产物碳数不守恒（例如多/少一个 CH₂）。'
                '请改用下面通过结构核对的引擎路线，或换一种起始原料/反应类型重新生成。</p>'
            )
        display_routes = display_routes[:1]
        for route in display_routes:
            steps_history = route.get("steps_history", [])
            rank = shown + 1
            score = route.get("route_score", 0)
            step_count = route.get("steps", len(steps_history))
            source = route.get("source", "simpretro")
            is_best = False
            if _preferred_n:
                # 有指定原料时：满足组内第一条通过结构核对的路线 = 推荐
                is_best = False
            else:
                is_best = False
            card_cls = "route-normal"

            chain_parts = []
            # Build stock lookup from leaf_reactants
            leaves = route.get("leaf_reactants", [])
            stock_lookup = {}
            for leaf in leaves:
                try:
                    mol = Chem.MolFromSmiles(leaf["smiles"])
                    if mol:
                        stock_lookup[Chem.MolToSmiles(mol)] = leaf.get("in_stock", False)
                except Exception:
                    pass

            # Render each step in forward order (reactants → product)
            _prev_products = set()
            for si, step in enumerate(reversed(steps_history)):
                target_smi = step.get("target_smiles", "")
                expanded = step.get("expanded_smiles", "")
                cond = _dedup_conditions(step.get("reaction_condition", []))
                rxn_label = classify_reaction(step.get("reaction_template", ""),
                                              step.get("reaction_condition", []),
                                              step.get("reaction_type"))
                rxn_cls = _rxn_type_class(rxn_label)
                rxn_display = _localize_rxn(rxn_label, lang)
                is_last_step = (si == len(steps_history) - 1)

                reactants = [r.strip() for r in expanded.split(".") if r.strip()]

                step_num = si + 1
                chain_parts.append(f'<div class="step-row">')
                chain_parts.append(f'<div class="step-label">{esc(L["step"])} {step_num}</div>')
                if not is_last_step:
                    chain_parts.append(
                        f'<button class="branch-btn" type="button" '
                        f'data-step="{step_num}" data-substrate="{esc(expanded)}" '
                        f'data-rxn="{esc(rxn_display)}" '
                        f'title="保留这一步的底物，跳过这个反应，改走另一条下游路线">'
                        f'从这一步的底物改走</button>'
                    )
                _cond_bar = _make_cond_bar(cond)
                if _cond_bar:
                    chain_parts.append(_cond_bar)
                chain_parts.append('<div class="step">')

                # Reactant group
                chain_parts.append('<div class="reactants">')
                _first = True
                for ri, reactant in enumerate(reactants):
                    _kind, _label = _classify_species(reactant)
                    if _kind == "drop":
                        continue
                    if not _first:
                        chain_parts.append('<span class="plus">+</span>')
                    _first = False
                    if _kind == "invalid":
                        chain_parts.append(_make_placeholder_box("结构未规范化", reactant))
                        continue
                    stock = None
                    try:
                        mol = Chem.MolFromSmiles(reactant)
                        if mol:
                            stock = stock_lookup.get(Chem.MolToSmiles(mol))
                    except Exception:
                        pass
                    _canon = ""
                    try:
                        if mol:
                            _canon = Chem.MolToSmiles(mol)
                    except Exception:
                        pass
                    is_mid = bool(_canon and _canon in _prev_products)
                    try:
                        inv_info = inventory.lookup_smiles(reactant)
                    except Exception:
                        inv_info = {"lab_status": "未登记"}
                    if _kind == "placeholder":
                        chain_parts.append(_make_placeholder_box(_label, reactant))
                        continue
                    r_svg = smiles_to_svg_full(reactant, 180, 140)
                    _rname = "重氮盐" if "[N+]#N" in reactant else ""
                    chain_parts.append(_make_mol_box(r_svg, reactant, _rname, stock=stock, stock_label=L["in_stock"],
                                                     lab_status=inv_info.get("lab_status"),
                                                     purchasable=stock, middle=is_mid))
                if _first:
                    chain_parts.append('<span class="cond-only">试剂见箭头条件</span>')
                chain_parts.append('</div>')

                # Arrow + conditions
                chain_parts.append(_make_arrow_section([], rxn_display, rxn_cls))

                # Product（无效结构如重氮盐用占位卡片）
                _pkind, _plabel = _classify_species(target_smi)
                if _pkind in ("placeholder", "invalid"):
                    chain_parts.append(_make_placeholder_box(_plabel or "活性中间体", target_smi))
                elif is_last_step:
                    tgt_svg = smiles_to_svg_full(target_smi, 200, 160)
                    chain_parts.append(_make_target_mol_box(tgt_svg, target_smi, target_name, str(target_mw), target_label=L["target"]))
                    if _is_cannizzaro(rxn_display, step.get("reaction_type"), " ".join(step.get("reaction_condition") or [])):
                        _co = _cannizzaro_co_product(target_smi)
                        if _co:
                            chain_parts.append('<span class="plus">+</span>')
                            chain_parts.append(_make_mol_box(smiles_to_svg_full(_co, 180, 140), _co, "联产产物（歧化）"))
                else:
                    tgt_svg = smiles_to_svg_full(target_smi, 200, 160)
                    chain_parts.append(_make_mol_box(tgt_svg, target_smi))

                chain_parts.append('</div>')
                chain_parts.append('</div>')
                try:
                    _pmol = Chem.MolFromSmiles(target_smi)
                    if _pmol:
                        _prev_products.add(Chem.MolToSmiles(_pmol))
                except Exception:
                    pass

            badge_text = f'{L["route"]} {rank}'
            route_source = route.get("source", "")
            parts.append(f'<div class="route-card {card_cls}">')
            parts.append(f'  <div class="route-header">')
            parts.append(f'    <span class="route-badge">{esc(badge_text)}</span>')
            if is_best:
                parts.append(f'    <span class="best-tag">{esc(L.get("best_tag", "Best"))}</span>')
            if route_source == "llm":
                parts.append(f'    <span class="source-llm">{esc(L.get("source_llm", "Retro-Learn + LLM designed"))}</span>')
            elif route_source:
                parts.append(f'    <span class="source-sr">{esc(L.get("source_engine", "Retro-Learn"))}</span>')
            else:
                parts.append(f'    <span class="source-sr">{esc(L.get("source_engine", "Retro-Learn"))}</span>')
            if _preferred_n:
                if shown < _matched_count:
                    parts.append('    <span class="constraint-ok">✓ 满足指定原料</span>')
                else:
                    parts.append('    <span class="constraint-warn">⚠ 未满足指定原料</span>')
            if route_source == "llm":
                parts.append(f'    <span class="route-score">{step_count} {esc(L["steps_suffix"])}</span>')
            else:
                parts.append(f'    <span class="route-score">{step_count} {esc(L["steps_suffix"])}</span>')
            parts.append(f'  </div>')
            if route.get("suspicions"):
                issues = "、".join(str(x) for x in route.get("suspicions", []))
                parts.append(
                    '<div style="margin:6px 0 10px;padding:8px 10px;border-radius:8px;'
                    'background:#fff5f5;border:1px solid #feb2b2;color:#822727;font-size:11px;line-height:1.5;">'
                    f'⚠ 结构核对未通过（{esc(issues)}）：该路线的原料与产物碳数不守恒，'
                    '产物可能比目标多/少一个碳。仅作草案展示，请勿直接照做。</div>'
                )
            parts.append(f'  <div class="step-chain">')
            parts.append(f'    {" ".join(chain_parts)}')
            parts.append(f'  </div>')
            parts.append(f'</div>')
            shown += 1

        if shown == 0:
            parts.append(f'<p style="color:#888;text-align:center;margin-top:24px;">{esc(L["no_route"])}</p>')

    # ---- Summary section ----
    # 路线小结面板已按需求移除

    parts.append(f'<div class="footer">{esc(L["footer"])}</div>')
    parts.append(
        "<script>"
        "document.querySelectorAll('.branch-btn').forEach(function(b){"
        "  b.addEventListener('click',function(){"
        "    try{ window.parent.postMessage({type:'ocb-branch',step:Number(b.dataset.step),"
        "substrate:b.dataset.substrate,rxn:b.dataset.rxn},'*'); }catch(e){}"
        "  });"
        "});"
        "</script>"
    )
    parts.append('</body></html>')

    html = "\n".join(parts)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Visualization saved to: {output_path}")


def main():
    parser = argparse.ArgumentParser(description="SimpRetro result visualizer")
    parser.add_argument("input", help="Path to retro_result.json")
    parser.add_argument("-o", "--output", default=None, help="Output HTML path (default: <input>_view.html)")
    parser.add_argument("--lang", default="en", choices=["en", "zh"], help="Language for labels (default: en)")
    args = parser.parse_args()

    if not os.path.exists(args.input):
        print(f"Error: file not found: {args.input}")
        return 1

    with open(args.input, "r", encoding="utf-8") as f:
        data = json.load(f)

    output = args.output or os.path.splitext(args.input)[0] + "_view.html"
    generate_flowchart_html(data, output, lang=args.lang)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
