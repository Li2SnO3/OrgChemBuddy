# -*- coding: utf-8 -*-
"""化学直觉与安全检测（Safety & Compatibility Check）。

把“人类化学直觉”变成可执行规则：对每条候选路线的每一步检查
底物官能团与反应条件/试剂是否兼容，输出 红 / 黄 / 绿 三级报告与改进建议。

规则来源：
1. 常见有机化学常识（游离氨基 + 格氏试剂、苯胺直接卤代、共轭二烯 + 强氧化剂等）
2. 本项目实测发现过的 AI 错路线（Curtius 模板误用、KMnO4 氧化共轭二烯）
3. 本校实验室档案（禁用试剂、缺失设备）

不替代教师判断，只做“防呆提示”。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from rdkit import Chem
except Exception:  # pragma: no cover
    Chem = None

try:
    from config_store import get_lab_profile
except ImportError:  # pragma: no cover
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from config_store import get_lab_profile

from hazard_db import find_hazards, hazard_level_issue

LEVEL_ORDER = {"green": 0, "yellow": 1, "red": 2}

_SMARTS = {
    "free_amine": "[NX3;H2,H1;!$(NC=O);!$(N=O);!$(N#N);!$(N=C)]",
    "aniline": "[NX3;H2,H1;!$(NC=O)]-c",
    "carboxylic_acid": "[CX3](=O)[OX2H1]",
    "alcohol": "[OX2H;!$([OX2H]-c)]",
    "phenol": "c-[OX2H]",
    "thiol": "[SX2H]",
    "aldehyde": "[CX3H1](=O)",
    "ester": "[CX3](=O)[OX2H0][#6]",
    "acetal": "[CX4]([OX2])[OX2]",
    "aryl_halide": "c[F,Cl,Br,I]",
    "conjugated_diene": "[CX3]=[CX3]-[CX3]=[CX3]",
    "nitro": "[N+](=O)[O-]",
    "alkene": "[CX3]=[CX3]",
    "azide": "[NX2]=[NX2+]=[NX1-]",
    "acyl_azide": "[CX3](=O)[NX2]=[NX2+]=[NX1-]",
    "enal": "[CX3H1](=O)-[CX3]=[CX3]",
    "enone": "[CX3](=O)-[CX3]=[CX3]",
    "alkene_nonaromatic": "[CX3;!a]=[CX3;!a]",
}

_STRONG_OXIDANT = re.compile(
    r"kmno4|k2cr2o7|na2cr2o7|cr(vi)|cro3|hno3.*conc|conc.*hno3|o3|ozone|过硫酸|高锰酸|重铬酸|次氯酸", re.I
)
_STRONG_ACID = re.compile(r"h2so4|hcl|hbr|h3po4|tfa|浓硫酸|盐酸|硫酸|磷酸", re.I)
_STRONG_BASE = re.compile(r"naoh|koh|naome|naoet|lda|nah|nanh2|t-buok|氢氧化钠|氢氧化钾", re.I)
_ORGANOMETALLIC = re.compile(r"grignard|mgbr|mgcl|mgi|\bmg\b|\bli\b|me-?li|n-?buli|t-?buli|sec-?buli|lda|lithium", re.I)
# 化学选择性相关试剂
_JONES_CR = re.compile(r"jones|cro3|cr\(vi\)|cr(vi)|k2cr2o7|na2cr2o7|铬酸|重铬酸|三氧化铬|pyridinium chlorochromate|pcc", re.I)
_PERMANGANATE = re.compile(r"kmno4|kmno|高锰酸", re.I)
_PEROXIDE = re.compile(r"h2o2|过氧化氢|过氧乙酸|过氧酸|mcpba|m-cpba|oxone|过硫酸氢钾", re.I)
_PINNICK_OK = re.compile(r"naclo2|nah2po4|pinnick|2-甲基-2-丁烯|2-methyl-2-butene|亚氯酸", re.I)

_HALOGENATION = re.compile(r"br2|cl2|i2|nbs|ncs|bromin|chlorin|halogenat|卤代|溴代|氯代", re.I)
_LEWIS_ACID = re.compile(r"albr3|alcl3|fecl3|lewis|路易斯", re.I)
_HYDROGENATION = re.compile(r"h2[,\s]|hydrogen|pd/c|pd-c|\bpd\b|pt\b|ni\b|raney|氢化|加氢|nabh4|lialh4|lih", re.I)
_HAZARDOUS = {
    "nan3": ("叠氮化钠", "易爆，需专门审批与防护"),
    "oso4": ("四氧化锇", "剧毒、昂贵，需专门废液处理"),
    "diazomethane": ("重氮甲烷", "易爆、剧毒，不建议本科实验室使用"),
    "hg(oac)2": ("醋酸汞", "剧毒，需专门废液处理"),
    "phosgene": ("光气", "剧毒气体，禁止本科实验使用"),
    "hcn": ("氰化氢", "剧毒"),
    "苯": ("苯", "致癌，建议改用甲苯"),
    "benzene": ("苯", "致癌，建议改用甲苯"),
}


def _smarts(key: str):
    pattern = _SMARTS.get(key)
    if not pattern or Chem is None:
        return None
    try:
        return Chem.MolFromSmarts(pattern)
    except Exception:
        return None


_COMPILED = {key: _smarts(key) for key in _SMARTS}


def detect(smiles: str, key: str) -> bool:
    if not smiles or Chem is None:
        return False
    pattern = _COMPILED.get(key)
    if pattern is None:
        return False
    try:
        mol = Chem.MolFromSmiles(smiles)
        return bool(mol and mol.HasSubstructMatch(pattern))
    except Exception:
        return False


def _has_metal(smiles: str) -> bool:
    return bool(re.search(r"\[(Mg|Li|Zn|Al|Na|K)\]", smiles or ""))


def _count_carbons(smiles: str) -> int:
    if not smiles or Chem is None:
        return 0
    try:
        mol = Chem.MolFromSmiles(smiles)
        return sum(1 for atom in mol.GetAtoms() if atom.GetSymbol() == "C") if mol else 0
    except Exception:
        return 0


def _split_precursors(expanded: str) -> List[str]:
    return [s for s in (expanded or "").split(".") if s.strip()]


def _canonical(smiles: str) -> str:
    """RDKit canonical SMILES，用于比较「是否到达指定起始原料」。"""
    if not smiles or Chem is None:
        return smiles or ""
    try:
        mol = Chem.MolFromSmiles(smiles)
        return Chem.MolToSmiles(mol) if mol is not None else smiles
    except Exception:
        return smiles


def _mol_union_text(step: Dict[str, Any]) -> str:
    """把这一步相关的分子（产物 + 前体）拼成 SMILES 列表。"""
    mols = []
    target = step.get("target_smiles") or ""
    if target:
        mols.append(target)
    for frag in _split_precursors(step.get("expanded_smiles") or ""):
        if not _has_metal(frag):
            mols.append(frag)
    return "\n".join(mols)


def _issue(level: str, step_no: int, code: str, message: str, suggestion: str = "") -> Dict[str, Any]:
    return {
        "level": level,
        "step": step_no,
        "code": code,
        "message": message,
        "suggestion": suggestion,
    }


def _check_step(step: Dict[str, Any], lab: Dict[str, Any]) -> List[Dict[str, Any]]:
    issues: List[Dict[str, Any]] = []
    step_no = int(step.get("step_number") or 0)
    target = step.get("target_smiles") or ""
    expanded = step.get("expanded_smiles") or ""
    conditions = " | ".join(step.get("reaction_condition") or []) if isinstance(step.get("reaction_condition"), list) else str(step.get("reaction_condition") or "")
    rxn_type = (step.get("reaction_type") or "").lower()
    template = step.get("reaction_template") or ""
    text = f"{conditions} {rxn_type} {template}"

    target_groups = {key: detect(target, key) for key in _SMARTS}
    precursor_mols = _split_precursors(expanded)
    precursor_groups = {key: any(detect(frag, key) for frag in precursor_mols) for key in _SMARTS}
    organometallic = _ORGANOMETALLIC.search(text) or any(_has_metal(frag) for frag in precursor_mols)

    # R1 格氏/有机锂 + 酸性氢（氨基、羧基、羟基、巯基）→ 自淬灭
    if organometallic and (
        target_groups["free_amine"] or precursor_groups["free_amine"]
        or target_groups["carboxylic_acid"] or precursor_groups["carboxylic_acid"]
        or target_groups["alcohol"] or precursor_groups["alcohol"]
        or target_groups["phenol"] or precursor_groups["phenol"]
        or target_groups["thiol"] or precursor_groups["thiol"]
    ):
        sensitive = []
        for label, key in (("游离氨基", "free_amine"), ("羧基", "carboxylic_acid"),
                           ("羟基", "alcohol"), ("酚羟基", "phenol"), ("巯基", "thiol")):
            if target_groups[key] or precursor_groups[key]:
                sensitive.append(label)
        issues.append(_issue(
            "red", step_no, "GRIGNARD_ACIDIC_H",
            f"检测到 {'、'.join(sensitive)}，与格氏试剂/有机锂共存会先发生酸碱反应（自淬灭），格氏试剂会被破坏。",
            "建议先用保护基：氨基→Boc/乙酰基；羟基→TMS/苄基；羧基→成酯；或改用更温和的有机金属试剂/还原胺化等替代路线。",
        ))


    # R1b 在含游离 NH/OH/COOH 的分子上直接制备格氏试剂/有机锂 → 自淬灭
    target_metal = _has_metal(target) or bool(re.search(r"\[Mg\]|\[Li\]", target))
    if target_metal and (
        target_groups["free_amine"] or target_groups["carboxylic_acid"]
        or target_groups["alcohol"] or target_groups["phenol"] or target_groups["thiol"]
    ):
        issues.append(_issue(
            "red", step_no, "ORGANOMETAL_ON_ACIDIC_H",
            "该步要在带游离氨基/羟基/羧基的分子上制备格氏试剂或有机锂：活泼氢会立即与有机金属试剂反应（自淬灭），无法得到目标有机金属中间体。",
            "必须先保护（氨基→Boc/乙酰基；羟基→TMS/苄基；羧基→成酯），或改用不经过有机金属的路线。",
        ))

    # R2 苯胺类 + 卤代/路易斯酸 → 多卤代、氧化、配位
    if (target_groups["aniline"] or precursor_groups["aniline"]) and (_HALOGENATION.search(text) or _LEWIS_ACID.search(text)):
        issues.append(_issue(
            "red", step_no, "ANILINE_HALOGENATION",
            "苯胺类游离氨基在卤代条件下容易多卤代、被氧化，且会与路易斯酸（AlCl3/AlBr3）配位，目标芳环卤代难以选择性进行。",
            "建议先乙酰化（乙酸酐）或 Boc 保护氨基；若只要单卤代，可考虑 NBS/更温和条件并控制当量。",
        ))

    # R3 共轭二烯/多烯 + 强氧化剂 → 过度氧化
    if (target_groups["conjugated_diene"] or precursor_groups["conjugated_diene"]) and _STRONG_OXIDANT.search(conditions):
        issues.append(_issue(
            "red", step_no, "DIENE_STRONG_OXIDATION",
            "底物含共轭双键，而条件为强氧化或臭氧解（高锰酸钾/重铬酸盐/浓硝酸/O3 等），两个双键都会反应，容易断键或过度氧化，难以选择性地停在目标产物。",
            "建议改为选择性氧化（冷稀 KMnO4 只做双羟基化；或 OsO4/NMO、过氧酸环氧化）并核对目标产物是否仍保留双键；必要时换路线。",
        ))

    # R4 Curtius 重排：底物/碳骨架匹配检查
    if "curtius" in text:
        has_azide = any(re.search(r"N=\[N\+\]=\[N-\]|\[N-\]=\[N\+\]=N", frag) for frag in precursor_mols)
        acyl_azide = precursor_groups["acyl_azide"] or any(re.search(r"C\(=O\)N=\[N\+\]=\[N-\]|\[N-\]=\[N\+\]=NC\(=O\)", frag) for frag in precursor_mols)
        if not has_azide and not acyl_azide:
            issues.append(_issue(
                "red", step_no, "CURTIUS_BAD_SUBSTRATE",
                "Curtius 重排的底物必须是酰基叠氮（R–CO–N3）或羧酸经酰基叠氮中间体；当前前体不含叠氮结构，模板可能被误用。",
                "核对该步是否真的经过 Curtius；若目标胺来自芳香羧酸，应先做酰基叠氮再重排，并注意脱羧会少一个碳。",
            ))
        else:
            expected = _count_carbons((precursor_mols[0] if precursor_mols else "")) - 1
            product_c = _count_carbons(target)
            if expected > 0 and product_c > expected + 1:
                issues.append(_issue(
                    "red", step_no, "CURTIUS_SKELETON_MISMATCH",
                    "Curtius 重排会脱去羧基碳（少 1 个碳），但当前产物碳数与“前体羧酸少一个碳”对不上，前后碳骨架不一致，路线可能不成立。",
                    "核对前后结构：Curtius 只能把 –COOH 变成 –NH2；目标分子里其他官能团必须在前体中已存在。",
                ))
            else:
                issues.append(_issue(
                    "yellow", step_no, "CURTIUS_NEEDS_CHECK",
                    "Curtius 重排涉及酰基叠氮中间体（易爆、需低温/惰性气氛），且会脱羧减少一个碳。",
                    "本科实验建议改用 Hofmann 重排替代时同样注意；确认实验室是否具备低温与通风条件。",
                ))

    # R5 强氧化剂 + 易被氧化基团
    if _STRONG_OXIDANT.search(conditions) and (
        target_groups["aldehyde"] or precursor_groups["aldehyde"]
        or target_groups["phenol"] or precursor_groups["phenol"]
        or target_groups["free_amine"] or precursor_groups["free_amine"]
    ):
        issues.append(_issue(
            "yellow", step_no, "OVER_OXIDATION_RISK",
            "该步涉及强氧化/断键条件，底物或产物中的醛/酚/氨基对氧化敏感，可能发生过度氧化或副反应。",
            "控制温度/当量，或改用温和氧化剂（如 PCC、Dess-Martin、H2O2/催化），并先小试确认选择性。",
        ))

    # R6 氢化条件 + 可脱除基团
    if _HYDROGENATION.search(conditions) and (target_groups["aryl_halide"] or precursor_groups["aryl_halide"]):
        issues.append(_issue(
            "yellow", step_no, "HYDROGENOLYSIS_RISK",
            "氢化/转移氢化条件下，芳环卤素可能被脱除（脱卤），导致产物不纯。",
            "若需保留卤素，避免 H2/Pd，可改用 Fe/NH4Cl、SnCl2、Na2S2O4 等选择性还原。",
        ))

    # R7 强酸/强碱 + 敏感基团
    if _STRONG_ACID.search(conditions) and (target_groups["acetal"] or precursor_groups["acetal"]):
        issues.append(_issue("yellow", step_no, "ACID_LABILE_ACETAL", "缩醛/缩酮在强酸条件下会水解脱保护。", "控制酸量与时间，或先完成后续步骤再引入缩醛保护。"))
    if _STRONG_BASE.search(conditions) and (target_groups["ester"] or precursor_groups["ester"]):
        issues.append(_issue("yellow", step_no, "BASE_LABILE_ESTER", "酯在强碱条件下可能水解（皂化）。", "低温/控制碱当量，或改用更温和的碱。"))

    # R8 本校禁用试剂
    banned = [str(x).strip() for x in (lab.get("banned_reagents") or []) if str(x).strip()]
    for reagent in (lab.get("reagents") or []):
        name = str(reagent.get("name") or "").strip()
        status = str(reagent.get("status") or "").strip()
        if name and status in ("禁用", "banned", "否"):
            banned.append(name)
    for name in banned:
        if name and name.lower() in text.lower():
            issues.append(_issue(
                "red", step_no, "BANNED_REAGENT",
                f"该步用到本校禁用/无条件的试剂「{name}」，按实验室档案不可执行。",
                "改用其他试剂/路线，或联系实验中心申请特殊条件。",
            ))

    # R9 高危试剂（本地试剂安全库，含 MSDS 要点）
    try:
        for hz in find_hazards(text):
            issues.append(_issue(
                hazard_level_issue(hz), step_no, "HAZARD_REAGENT",
                f"高危试剂「{hz['name']}」（{hz['level']}）：{hz['sds_tip']}。",
                "按 SDS 要求防护、单独收集废液；本科实验建议改用替代试剂或由教师确认。",
            ))
    except Exception:
        pass

    # R10 设备缺口（把实验室档案纳入化学直觉）
    equipment = {str(e.get("name") or ""): bool(e.get("available")) for e in (lab.get("equipment") or [])}
    if _HYDROGENATION.search(conditions) and any("氢化" in name for name in equipment if equipment.get(name) is False):
        missing = [name for name, ok in equipment.items() if "氢化" in name and not ok]
        issues.append(_issue("yellow", step_no, "MISSING_EQUIPMENT", f"该步需要氢化设备，但实验室档案显示「{missing[0]}」不可用。", "改用转移氢化（环己烯/Pd-C）或 Fe/NH4Cl 等替代还原。"))
    if re.search(r"-?78\s*°c|干冰|低温浴", conditions, re.I) and any("低温" in name for name, ok in equipment.items() if not ok):
        issues.append(_issue("yellow", step_no, "MISSING_EQUIPMENT", "该步需要 -78 °C 低温条件，但实验室档案显示没有低温反应浴。", "改用可室温/0 °C 完成的替代路线。"))
    if re.search(r"\bo3\b|臭氧", conditions, re.I) and any("臭氧" in name for name, ok in equipment.items() if not ok):
        issues.append(_issue("yellow", step_no, "MISSING_EQUIPMENT", "该步需要臭氧解（O3）条件，但实验室档案显示没有臭氧发生器。", "可改用「冷稀 KMnO4 双羟基化 + NaIO4 氧化裂解」等无需臭氧发生器的替代路线，或先确认实验中心能否提供设备。"))
    if _ORGANOMETALLIC.search(text) and any("无水无氧" in name for name, ok in equipment.items() if not ok):
        issues.append(_issue("yellow", step_no, "MISSING_EQUIPMENT", "该步需要无水无氧操作，但实验室档案显示没有手套箱/双排管。", "改用无需严格无水无氧的替代路线。"))

    # R11 化学选择性：强氧化剂 + 可氧化的 C=C / 共轭醛
    try:
        reactant_smiles = [f for f in _split_precursors(expanded) if not _has_metal(f)]
        product_smiles = [target] if target else []
        cond = conditions or ""
        product_alkene = any(detect(s, "alkene_nonaromatic") for s in product_smiles)
        reactant_alkene = any(detect(s, "alkene_nonaromatic") for s in reactant_smiles)
        aldehyde_any = any(detect(s, "aldehyde") for s in reactant_smiles + product_smiles)
        enal_any = any(detect(s, "enal") for s in reactant_smiles + product_smiles)
        strong_cr = bool(_JONES_CR.search(cond))
        permanganate = bool(_PERMANGANATE.search(cond))
        peroxide = bool(_PEROXIDE.search(cond))
        pinnick = bool(_PINNICK_OK.search(cond))

        if enal_any and (strong_cr or permanganate):
            issues.append(_issue(
                "red", step_no, "CHEMOSELECTIVITY",
                "该步要对共轭醛（醛基 + C=C）做氧化，但使用 Cr(VI)/高锰酸钾类强氧化剂："
                "会同时进攻共轭双键，可能环氧化或氧化裂解，难以选择性只把醛氧化成酸。",
                "建议改用 Pinnick 条件（NaClO2 + NaH2PO4，加 2-甲基-2-丁烯作清除剂），"
                "可选择性氧化醛基而保留 C=C；或先保护双键再氧化。",
            ))
        elif product_alkene and (strong_cr or permanganate):
            issues.append(_issue(
                "yellow", step_no, "CHEMOSELECTIVITY",
                "产物仍含 C=C，而条件为 Cr(VI)/高锰酸钾等强氧化剂：可能发生环氧化/氧化裂解，"
                "导致双键被破坏、目标产物收率下降。",
                "若确实要保留双键，请改用对醛/醇具选择性的氧化剂（如 Pinnick、PCC），"
                "或先保护双键；若目标是氧化双键，请在说明中写清并核対产物。",
            ))

        if product_alkene and peroxide and not pinnick:
            issues.append(_issue(
                "yellow", step_no, "CHEMOSELECTIVITY",
                "条件含 H2O2/过氧试剂，而产物仍含 C=C：H2O2 可能对双键发生环氧化（类拜耳–维利格/过氧酸路径），"
                "破坏共轭体系或生成环氧化物副产物。",
                "若只想氧化醛，改用 Pinnick（NaClO2）；若想环氧化，改用 mCPBA 并控制当量/温度。",
            ))
    except Exception:
        pass


    return issues



def _route_steps(data: Dict[str, Any], route: Dict[str, Any], mode: str) -> List[Dict[str, Any]]:
    if mode == "multi_step":
        return [s for s in (route.get("steps_history") or []) if isinstance(s, dict)]
    target = (data.get("target_molecule") or {}).get("smiles") or ""
    reactants = route.get("reactants") or []
    expanded = ".".join(r.get("smiles", "") for r in reactants if isinstance(r, dict))
    return [{
        "step_number": 1,
        "target_smiles": target,
        "expanded_smiles": expanded,
        "reaction_template": route.get("reaction_template", ""),
        "reaction_condition": route.get("reaction_condition", []),
        "reaction_type": route.get("reaction_type", ""),
    }]


def build_safety_report(result: Dict[str, Any], lab: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """对 /agent/query 的返回结果做安全与兼容性检测。"""
    lab = lab or get_lab_profile()
    plan = result.get("planning_result") or {}
    data = plan.get("data") or {}
    mode = data.get("mode") or "single_step"
    if mode == "multi_step":
        routes = (data.get("all_routes") or [])[:4]
    else:
        routes = (data.get("retrosynthesis_routes") or [])[:4]

    constraints = data.get("query_constraints") or {}
    preferred = [
        canonical for canonical in
        (_canonical(smiles) for smiles in (constraints.get("preferred_reactants") or []))
        if canonical
    ]
    target_smiles = (data.get("target_molecule") or {}).get("smiles") or ""

    report_routes: List[Dict[str, Any]] = []
    overall = "green"
    for idx, route in enumerate(routes):
        steps = _route_steps(data, route, mode)
        total_steps = len(steps)
        issues: List[Dict[str, Any]] = []
        for step in steps:
            step_issues = _check_step(step, lab)
            for issue in step_issues:
                # steps_history 是逆推顺序（step 1 = 正向最后一步）；标注学生执行时的正向步号
                issue["step_forward"] = (
                    total_steps - int(issue.get("step") or 1) + 1 if mode == "multi_step"
                    else 1
                )
            issues.extend(step_issues)

        # ── 路线级：用户指定的起始原料是否真的出现在叶反应物里 ──
        leaves: List[str] = []
        for step in steps:
            leaves.extend(_split_precursors(step.get("expanded_smiles") or ""))
        leaf_canonical = {c for c in (_canonical(s) for s in leaves) if c}
        matched_preferred = [s for s in preferred if s in leaf_canonical]
        if preferred and not matched_preferred:
            leaf_text = "、".join(sorted(leaf_canonical)) or "无"
            issues.append({
                "level": "red",
                "step": 0,
                "step_forward": 0,
                "route_level": True,
                "code": "CONSTRAINT_UNMET",
                "message": (
                    "本路线没有到达指定的起始原料（叶反应物：" + leaf_text +
                    "），它回答的是另一个合成问题，不能作为该请求的实验方案。"
                ),
                "suggestion": "换用能到达指定起始原料的路线（如页面中的大模型设计路线），或取消起始原料约束后再评估。",
            })

        # ── 路线级：磺化→脱磺酸基绕道（目标不含磺酸基时的模板误拼） ──
        def _has_sulfonyl(_text: str) -> bool:
            # 同时识别磺酸（–SO3H）与磺酸盐（–SO3- / –SO3Na）：先归一化 [O-] 再匹配
            _t = (_text or "").replace("[O-]", "O").replace("[O-;H0;D1]", "O")
            return bool(re.search(r"S\(=O\)\(=O\)O", _t))

        target_sulfonic = _has_sulfonyl(target_smiles or "")
        intermediate_sulfonic = any(_has_sulfonyl(_mol_union_text(step) or "") for step in steps)
        if intermediate_sulfonic and not target_sulfonic:
            issues.append({
                "level": "red",
                "step": 0,
                "step_forward": 0,
                "route_level": True,
                "code": "SULFONATION_DETOUR",
                "message": (
                    "路线上出现了磺酸基（–SO3H）中间体，而目标分子本身不含磺酸基："
                    "这是「先磺化、再脱磺酸基」的绕道，化学上不是一条合理的合成路线，"
                    "很可能是逆合成模板误拼。"
                ),
                "suggestion": "换用不经过磺化/脱磺酸基的路线；若目标确实含磺酸基，请人工核对该步的定位效应。",
            })

        level = "green"
        for issue in issues:
            if LEVEL_ORDER[issue["level"]] > LEVEL_ORDER[level]:
                level = issue["level"]
        if LEVEL_ORDER[level] > LEVEL_ORDER[overall]:
            overall = level
        report_routes.append({
            "rank": route.get("route_rank") or (idx + 1),
            "source": route.get("source") or "simpretro",
            "unscored": bool(route.get("unscored")),
            "level": level,
            "issues": issues,
            "matched_preferred_reactants": matched_preferred,
            "counts": {
                "red": sum(1 for i in issues if i["level"] == "red"),
                "yellow": sum(1 for i in issues if i["level"] == "yellow"),
            },
        })

    level_text = {"green": "未发现明显风险", "yellow": "存在需要注意的条件", "red": "存在高风险/不兼容步骤"}
    red_total = sum(r["counts"]["red"] for r in report_routes)
    yellow_total = sum(r["counts"]["yellow"] for r in report_routes)
    if report_routes:
        first = report_routes[0]
        summary = (
            f"推荐路线（路线 {first['rank']}，{'大模型设计' if first.get('source') == 'llm' else '引擎'}）：{level_text[first['level']]}；"
            f"共检查 {len(report_routes)} 条候选：{red_total} 处高风险、{yellow_total} 处需注意"
            "（其他候选路线的风险不计入推荐路线）。"
        )
    else:
        summary = "未生成可检查的路线。"
    if preferred and any(
        issue.get("code") == "CONSTRAINT_UNMET"
        for route in report_routes for issue in route["issues"]
    ):
        summary += " 注意：标红的候选路线未到达你指定的起始原料，不能作为实验方案。"
    hazard_red, hazard_yellow, gap_count = [], [], 0
    for route in report_routes:
        for issue in route.get("issues") or []:
            if issue.get("code") == "HAZARD_REAGENT":
                m = re.search(r"「([^」]+)」", issue.get("message") or "")
                if not m:
                    continue
                bucket = hazard_red if issue.get("level") == "red" else hazard_yellow
                if m.group(1) not in bucket:
                    bucket.append(m.group(1))
            elif issue.get("code") == "MISSING_EQUIPMENT":
                gap_count += 1
    if hazard_red:
        summary += f" 高危试剂 {len(hazard_red)} 种：{'、'.join(hazard_red[:4])}。"
    if hazard_yellow:
        summary += f" 需防护试剂 {len(hazard_yellow)} 种：{'、'.join(hazard_yellow[:4])}。"
    if gap_count:
        summary += f" 设备缺口 {gap_count} 项。"
    return {
        "overall_level": overall,
        "recommended_route_level": report_routes[0]["level"] if report_routes else "green",
        "summary": summary,
        "routes": report_routes,
        "constraint_summary": data.get("constraint_summary"),
        "lab_profile_used": bool(lab and (lab.get("reagents") or lab.get("equipment"))),
    }




def build_scope_warning(result: Dict[str, Any]) -> Dict[str, Any]:
    """目标分子超出模板库覆盖范围时给出提示（避免引擎硬拼错误路线）。"""
    data = (result.get("planning_result") or {}).get("data") or {}
    target = (data.get("target_molecule") or {}).get("smiles") or ""
    rings = 0
    hetero = 0
    if Chem is not None and target:
        try:
            mol = Chem.MolFromSmiles(target)
            if mol:
                rings = mol.GetRingInfo().NumRings()
                hetero = sum(1 for a in mol.GetAtoms() if a.GetSymbol() in ("N", "O", "S"))
        except Exception:
            pass
    if rings >= 3 or (rings >= 2 and hetero >= 2 and "N" in target):
        return {
            "level": "yellow",
            "message": (
                f"目标分子含 {rings} 个环、{hetero} 个杂原子，属于桥环/稠环/氮杂多环体系，"
                "很可能超出当前模板库（1005 个模板）的覆盖范围：下方路线可能由模板误拼而成，请务必人工核验；"
                "建议换用模板覆盖更好的目标，或人工设计合成路线后再用系统做条件/安全核查。"
            ),
            "rings": rings,
            "hetero": hetero,
        }
    return {}


if __name__ == "__main__":  # 简单自测：跑一下内置的两条“翻车路线”
    demo = {
        "planning_result": {"data": {
            "mode": "multi_step",
            "target_molecule": {"smiles": "CCOC(=O)c1ccc(N)cc1"},
            "all_routes": [{
                "route_rank": 1, "route_score": 0.97,
                "steps_history": [
                    {"step_number": 1, "target_smiles": "CCOC(=O)c1ccc(N)cc1",
                     "expanded_smiles": "[N-]=[N+]=NC(=O)c1ccccc1", "reaction_condition": ["1)inert solvent 2) H2O"],
                     "reaction_type": "Curtius rearrangement", "reaction_template": ""},
                    {"step_number": 2, "target_smiles": "Nc1ccccc1", "expanded_smiles": "Nc1ccccc1.BrBr",
                     "reaction_condition": ["AlBr3"], "reaction_type": "Halogenation", "reaction_template": ""},
                    {"step_number": 3, "target_smiles": "Nc1ccc(Br)cc1", "expanded_smiles": "Nc1ccc(Br)cc1.[Mg]",
                     "reaction_condition": ["THF"], "reaction_type": "Grignard reagent formation", "reaction_template": ""},
                ],
            }],
        }},
    }
    out = build_safety_report(demo)
    print(out["summary"])
    for route in out["routes"]:
        for issue in route["issues"]:
            print(f"  [{issue['level']}] step {issue['step']}: {issue['message'][:70]}…")
