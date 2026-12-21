# -*- coding: utf-8 -*-
"""实验条件参数表（Experiment Pre-design）。

把“逆合成路线”翻译成本科生能直接照着做的实验预设计：
每一步的推荐溶剂、温度、时间、后处理、表征、安全等级、预计学时，
并与本校实验室档案（试剂库存/设备/单次学时上限）对照，给出
“能不能做、缺什么、几学时完成”的结论。

数据来源：路线自带的反应条件 + 常见反应类型经验表 + 实验室档案。
不预测产率；所有条件均为建议值，需教师审核。
"""

from __future__ import annotations

import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from config_store import get_lab_profile
except ImportError:  # pragma: no cover
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from config_store import get_lab_profile

try:
    from textbook_kb import search as kb_search
except Exception:  # 教材索引未建立时静默降级
    kb_search = None

# 反应类型 → 实验参数经验表（关键词匹配，按顺序取第一个命中）
_KNOWN_PROFILES: List[Tuple[str, Dict[str, Any]]] = [
    ("perkin", dict(solvent="乙酸酐（过量，兼作溶剂）", temp="150–170 °C", time="2–3 h",
                    workup="趁热倒入冰水中搅拌析出，抽滤，水洗，乙醇/水重结晶",
                    characterization="TLC、熔点、IR（羧酸 O–H / C=O）", hours=3.0)),
    ("臭氧", dict(solvent="二氯甲烷/甲醇（无水）", temp="-78 °C", time="1–2 h",
                 workup="低温下加 Me2S（或 Zn/乙酸）淬灭，升至室温，萃取，干燥，浓缩",
                 characterization="TLC、IR、1H NMR（醛基 ~1700 cm⁻¹ / 9–10 ppm）", hours=3.0)),
    ("esterification", dict(solvent="乙醇/甲苯（带水）", temp="回流（约 78–110 °C）", time="2–3 h",
                            workup="冷却后倒入冰水，分液/抽滤，饱和 NaHCO3 洗，干燥，重结晶或减压蒸馏",
                            characterization="TLC、熔点、IR（酯 C=O ~1730 cm⁻¹）", hours=2.5)),
    ("fischer", dict(solvent="乙醇（过量）", temp="回流", time="2–3 h",
                     workup="倒入冰水析出，抽滤，水洗至中性，乙醇重结晶",
                     characterization="TLC、熔点、IR", hours=2.5)),
    ("hydrolysis", dict(solvent="水/乙醇混合", temp="回流或室温", time="1–3 h",
                        workup="调 pH 至中性/酸性，萃取，干燥，浓缩", characterization="TLC、IR", hours=2.0)),
    ("alcohol_oxidation_aldehyde", dict(solvent="无水二氯甲烷（DCM）", temp="0 °C → 室温", time="1–3 h",
                                        workup="加乙醚稀释，硅藻土抽滤，滤液水洗/干燥，浓缩，柱层析",
                                        characterization="TLC、IR（醛 C=O 约 1720 cm⁻¹）", hours=2.5)),
    ("alcohol_oxidation_ketone", dict(solvent="丙酮（Jones 试剂）或无水二氯甲烷（PCC）", temp="0–25 °C", time="0.5–2 h",
                                      workup="异丙醇淬灭过量氧化剂，硅藻土抽滤，萃取，干燥，浓缩",
                                      characterization="TLC、IR（酮 C=O 约 1715 cm⁻¹）", hours=2.0)),
    ("oxidation", dict(solvent="水（或丙酮/水）", temp="加热回流或 0–25 °C", time="1–3 h",
                       workup="抽滤除去氧化剂残渣，调 pH，萃取/重结晶", characterization="TLC、熔点、IR", hours=3.0)),
    ("hydrogenation", dict(solvent="乙醇/乙酸乙酯", temp="室温～40 °C，H2 常压/加压", time="2–6 h",
                           workup="硅藻土抽滤除催化剂，浓缩，重结晶", characterization="TLC、熔点、IR", hours=2.5)),
    ("reduction", dict(solvent="乙醇/水", temp="回流或室温", time="1–3 h",
                       workup="抽滤除金属/加碱调 pH，萃取，干燥，浓缩", characterization="TLC、熔点、IR", hours=2.0)),
    ("grignard", dict(solvent="无水 THF/乙醚", temp="0 °C → 室温（必要时 -78 °C）", time="2–4 h",
                      workup="0 °C 下缓慢淬灭（饱和 NH4Cl），分液，干燥，浓缩，柱层析",
                      characterization="TLC、IR、1H NMR（可选）", hours=3.0)),
    ("grignard_addition", dict(solvent="无水乙醚或 THF", temp="0 °C → 室温", time="1–3 h",
                               workup="0 °C 下缓慢加入饱和 NH4Cl 淬灭，分液，干燥，浓缩，柱层析/蒸馏",
                               characterization="TLC、IR（C=O 消失）、1H NMR（可选）", hours=2.5)),
    ("organolithium", dict(solvent="无水 THF/乙醚", temp="-78 °C → 0 °C", time="1–2 h",
                           workup="低温淬灭（饱和 NH4Cl/水），萃取，干燥，浓缩，柱层析",
                           characterization="TLC、1H NMR（可选）", hours=2.5)),
    ("aldol", dict(solvent="乙醇/水或 THF", temp="0–25 °C 或回流", time="1–3 h",
                   workup="酸化/淬灭，萃取，干燥，浓缩，重结晶/柱层析", characterization="TLC、熔点、IR", hours=2.5)),
    ("claisen", dict(solvent="乙醇/THF", temp="回流", time="2–4 h",
                     workup="酸化，萃取，干燥，浓缩，重结晶", characterization="TLC、熔点、IR", hours=2.5)),
    ("michael", dict(solvent="乙醇/THF", temp="室温或回流", time="2–6 h",
                     workup="萃取，干燥，浓缩，柱层析", characterization="TLC、IR、NMR（可选）", hours=3.0)),
    ("diels", dict(solvent="甲苯/二甲苯", temp="加热回流", time="3–8 h",
                   workup="冷却结晶或柱层析", characterization="TLC、熔点、IR", hours=3.5)),
    ("halogenation", dict(solvent="二氯甲烷/乙酸", temp="0–25 °C 或回流", time="1–3 h",
                          workup="水洗、NaHCO3 洗、干燥、浓缩、柱层析",
                          characterization="TLC、IR", hours=2.0)),
    ("substitution", dict(solvent="丙酮/乙醇/DMF", temp="回流", time="2–4 h",
                          workup="加水析出或萃取，干燥，重结晶/柱层析", characterization="TLC、熔点、IR", hours=2.0)),
    ("alcohol_bromination", dict(solvent="浓氢溴酸/水（或 PBr3/乙醚）", temp="回流", time="1–3 h",
                                 workup="冷却，分液，饱和食盐水洗，干燥，蒸馏", characterization="TLC、IR、1H NMR", hours=2.5)),
    ("alcohol_chlorination", dict(solvent="二氯甲烷/吡啶（或 SOCl2 过量）", temp="0–25 °C", time="1–3 h",
                                  workup="减压除去多余 SOCl2，萃取，干燥，蒸馏", characterization="TLC、IR、1H NMR", hours=2.5)),
    ("elimination", dict(solvent="乙醇", temp="加热回流", time="1–2 h",
                         workup="蒸馏收集产物，洗涤，干燥", characterization="TLC、IR", hours=1.5)),
    ("acid_dehydration", dict(solvent="浓 H₂SO₄ 或 H₃PO₄（催化）", temp="170 °C 或回流", time="1–2 h",
                             workup="蒸出烯烃，洗涤，干燥，蒸馏", characterization="TLC、IR（C=C）", hours=1.5)),
    ("hydride_reduction", dict(solvent="THF 或乙醚（LiAlH₄）；甲醇/乙醇（NaBH₄）", temp="0 °C → 室温", time="1–3 h",
                               workup="冰浴缓慢加水/稀酸淬灭，萃取，干燥，浓缩", characterization="TLC、IR（C=O 消失）", hours=2.0)),
    ("acetal", dict(solvent="甲苯（带水）", temp="回流", time="2–4 h",
                    workup="冷却，萃取，干燥，浓缩", characterization="TLC、IR", hours=2.0)),
    ("deprotection", dict(solvent="水/酸或 TBAF/THF", temp="室温～回流", time="1–3 h",
                          workup="调 pH、萃取、干燥、浓缩", characterization="TLC、IR", hours=2.0)),
    ("protection", dict(solvent="二氯甲烷/THF", temp="0–25 °C", time="1–3 h",
                        workup="水洗、干燥、浓缩", characterization="TLC、IR", hours=2.0)),
    ("nitration", dict(solvent="浓硫酸-浓硝酸混酸", temp="0–25 °C", time="0.5–2 h",
                       workup="倒入冰水，分液，洗涤，重结晶", characterization="TLC、熔点", hours=1.5)),
    ("sulfonation", dict(solvent="浓硫酸（或发烟硫酸）", temp="加热", time="1–2 h",
                         workup="倒入冰水，抽滤/分液", characterization="TLC、IR", hours=1.5)),
    ("friedel", dict(solvent="二氯甲烷/硝基苯", temp="0–25 °C 或回流", time="2–4 h",
                     workup="倒入冰水/酸水，分液，洗涤，干燥，重结晶", characterization="TLC、熔点、IR", hours=2.0)),
    ("wittig", dict(solvent="THF/二氯甲烷", temp="0 °C → 室温", time="1–3 h",
                    workup="水洗，萃取，干燥，柱层析", characterization="TLC、IR", hours=2.0)),
    ("diazonium", dict(solvent="水/冰水", temp="0–5 °C", time="0.5–1 h",
                       workup="直接进行下一步或过滤偶联产物", characterization="TLC、熔点", hours=1.5)),
    ("knoevenagel", dict(solvent="乙醇/苯（带水）", temp="室温～回流", time="2–4 h",
                         workup="冷却结晶/萃取，干燥，重结晶或柱层析", characterization="TLC、熔点、IR", hours=2.5)),
    ("condensation", dict(solvent="乙醇/甲苯（带水）", temp="室温～回流", time="2–4 h",
                          workup="酸化/淬灭，萃取，干燥，浓缩，重结晶", characterization="TLC、熔点、IR", hours=2.5)),
]
_DEFAULT_PROFILE = dict(
    solvent="乙醇/乙酸乙酯/水（按经验选择）", temp="室温或回流（以该步实际条件为准）", time="1–3 h",
    workup="反应结束后：淬灭 → 萃取 → 干燥 → 浓缩 → 重结晶或柱层析",
    characterization="TLC、熔点、IR", hours=2.0,
)

# 中文反应类型 → 经验表 key（顺序很关键：先匹配更具体的类型）
_PROFILE_ALIASES = [
    ("perkin", "perkin"),
    ("臭氧", "臭氧"), ("臭氧化", "臭氧"), ("臭氧解", "臭氧"),
    ("knoevenagel", "knoevenagel"), ("脑文格", "knoevenagel"),
    ("格氏", "grignard"), ("grignard", "grignard"),
    ("有机锂", "organolithium"),
    ("硝化", "nitration"), ("磺化", "sulfonation"),
    ("傅克", "friedel"), ("friedel", "friedel"),
    ("自由基卤代", "halogenation"), ("卤代", "halogenation"),
    ("氯化", "halogenation"), ("溴化", "halogenation"),
    ("fischer", "fischer"), ("酯化", "esterification"),
    ("水解", "hydrolysis"),
    ("催化氢化", "hydrogenation"), ("加氢", "hydrogenation"),
    ("还原", "reduction"),
    ("氧化", "oxidation"),
    ("羟醛", "aldol"), ("aldol", "aldol"),
    ("claisen", "claisen"), ("michael", "michael"), ("diels", "diels"),
    ("wittig", "wittig"), ("维蒂希", "wittig"),
    ("消除", "elimination"), ("脱水", "elimination"),
    ("醇的取代（溴代）", "alcohol_bromination"), ("醇的取代（氯代）", "alcohol_chlorination"),
    ("醇的溴代", "alcohol_bromination"), ("醇的氯代", "alcohol_chlorination"),
    ("醇的取代", "alcohol_bromination"), ("醇卤代", "alcohol_bromination"), ("醇的卤代", "alcohol_bromination"),
    ("亲核取代", "substitution"), ("取代", "substitution"),
    ("缩醛", "acetal"), ("缩酮", "acetal"),
    ("脱保护", "deprotection"), ("保护基", "protection"),
    ("重氮", "diazonium"), ("偶联", "coupling"),
    ("缩合", "condensation"), ("加成", "addition"), ("水合", "hydration"),
]

# 经验表 key → 该反应类型常用的无机/有机试剂（用于条件表与报告反应式）
_PROFILE_REAGENTS = {
    "perkin": "乙酸酐、无水乙酸钠/乙酸钾",
    "臭氧": "O3，后处理 Me2S 或 Zn",
    "esterification": "浓硫酸（催化）",
    "fischer": "浓硫酸（催化）",
    "hydrolysis": "NaOH 或 HCl（按目标）",
    "alcohol_oxidation_aldehyde": "PCC（氯铬酸吡啶盐）或 Dess–Martin 高碘烷（无水 DCM）",
    "alcohol_oxidation_ketone": "Jones 试剂（CrO3/H2SO4/丙酮）或 PCC",
    "oxidation": "KMnO4 或 K2Cr2O7/H2SO4",
    "hydrogenation": "H2/Pd-C",
    "reduction": "Fe/盐酸（或 Fe/NH4Cl）",
    "grignard": "Mg、无水乙醚",
    "grignard_addition": "RMgX（如 C₂H₅MgBr）/ 无水乙醚或 THF",
    "organolithium": "n-BuLi",
    "aldol": "NaOH/KOH（催化）",
    "claisen": "NaOEt",
    "michael": "碱（NaOEt/DBU）",
    "diels": "加热",
    "halogenation": "Cl2/Br2（光照或加热）",
    "substitution": "NaOH/KOH 或 NaCN",
    "alcohol_bromination": "HBr（或 PBr3）",
    "alcohol_chlorination": "SOCl2（或 PCl3）",
    "elimination": "NaOH/KOH 醇溶液",
    "acid_dehydration": "浓 H₂SO₄ 或 H₃PO₄，加热",
    "hydride_reduction": "NaBH₄（醛酮）或 LiAlH₄（酯、羧酸、酰胺）",
    "acetal": "对甲苯磺酸（催化）",
    "deprotection": "HCl 或 TBAF",
    "protection": "TMSCl/咪唑 或 Ac2O",
    "nitration": "浓硫酸-浓硝酸混酸",
    "sulfonation": "浓硫酸/发烟硫酸",
    "friedel": "AlCl3（催化）",
    "wittig": "Ph3P=CHR 叶立德",
    "diazonium": "NaNO2/HCl",
    "knoevenagel": "哌啶/吡啶（催化）",
    "condensation": "NaOH/哌啶（催化）",
    "default": "（路线未给出，按教材条件）",
}

_REAGENT_ZH = [
    ("kmno4", "高锰酸钾"), ("k2cr2o7", "重铬酸钾"), ("na2cr2o7", "重铬酸钠"), ("cro3", "三氧化铬"),
    ("h2so4", "硫酸"), ("hcl", "盐酸"), ("naoh", "氢氧化钠"), ("koh", "氢氧化钾"),
    ("fe", "铁粉"), ("nh4cl", "氯化铵"), ("pd/c", "钯碳"), ("h2", "氢气"),
    ("nabh4", "硼氢化钠"), ("lialh4", "氢化铝锂"), ("et2o", "乙醚"), ("thf", "四氢呋喃"),
    ("ch2cl2", "二氯甲烷"), ("dcm", "二氯甲烷"), ("etoac", "乙酸乙酯"), ("ac2o", "乙酸酐"),
    ("etmgbr", "乙基溴化镁"), ("mecn", "乙腈"), ("dmf", "N,N-二甲基甲酰胺"), ("tfa", "三氟乙酸"),
    ("hno3", "硝酸"), ("br2", "溴"), ("cl2", "氯"), ("i2", "碘"), ("nbs", "NBS"),
    ("nabh3cn", "氰基硼氢化钠"), ("ticl3", "三氯化钛"), ("zn", "锌"), ("sncl2", "氯化亚锡"),
]


def _norm(text: str) -> str:
    return (text or "").lower()


_TYPE_ZH = [
    ("perkin", "Perkin 缩合（肉桂酸制备）"), ("臭氧", "臭氧解/氧化裂解"),
    ("retro diels", "Diels-Alder 反应"), ("diels", "Diels-Alder 反应"),
    ("fischer", "Fischer 酯化"), ("esterification", "酯化反应"),
    ("hydrolysis", "水解反应"), ("oxidation", "氧化反应"), ("reduction", "还原反应"),
    ("hydrogenation", "催化加氢"), ("grignard", "Grignard 反应"),
    ("organolithium", "有机锂反应"), ("aldol", "羟醛缩合（Aldol）"),
    ("claisen", "Claisen 缩合"), ("michael", "Michael 加成"), ("conjugate", "1,4-共轭加成"),
    ("halogenation", "卤代反应"), ("substitution", "取代反应"), ("elimination", "消除反应"),
    ("protection", "保护基引入"), ("deprotection", "脱保护"), ("wittig", "Wittig 反应"),
    ("nitration", "硝化反应"), ("sulfonation", "磺化反应"), ("friedel", "Friedel-Crafts 反应"),
    ("acetal", "缩醛/缩酮化"), ("diazonium", "重氮化"), ("curtius", "Curtius 重排"),
    ("coupling", "偶联反应"), ("alkylation", "烷基化反应"), ("condensation", "缩合反应"),
    ("addition", "加成反应"), ("hydration", "水合反应"),
]


def _zh_type(text: str) -> str:
    """把英文反应类型翻译成中文（未知类型保留原文）。"""
    lowered = _norm(text)
    for key, zh in _TYPE_ZH:
        if key in lowered:
            return zh
    return text


def _alcohol_oxidation_kind(product_smiles: Any) -> str:
    """按产物官能团判断醇氧化的去向：aldehyde / ketone / acid。"""
    smi = str(product_smiles or "").strip()
    if not smi:
        return ""
    try:
        from fg_fingerprint import fingerprint
        groups = set(fingerprint(smi))
    except Exception:
        return ""
    if "aldehyde" in groups:
        return "aldehyde"
    if "ketone" in groups:
        return "ketone"
    if "carboxylic_acid" in groups:
        return "acid"
    return ""


def _step_mechanisms(step: Dict[str, Any]) -> List[Dict[str, Any]]:
    mechs = step.get("mechanisms") or []
    if not isinstance(mechs, list):
        return []
    return [m for m in mechs if isinstance(m, dict)]


def _profile_from_mechanism(step: Dict[str, Any], mechs: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """优先按匹配到的机理卡读取 condition_profile；无绑定则返回 None。"""
    if not mechs:
        return None
    try:
        from mechanism_lib import load_items
        cards = {str(it.get("id")): it for it in load_items()}
    except Exception:
        cards = {}
    for m in mechs:
        mid = str(m.get("id") or "")
        card = cards.get(mid) or {}
        key = str(card.get("condition_profile") or m.get("condition_profile") or "").strip()
        if key == "alcohol_oxidation_dynamic":
            kind = _alcohol_oxidation_kind(step.get("target_smiles"))
            key = {"aldehyde": "alcohol_oxidation_aldehyde", "ketone": "alcohol_oxidation_ketone"}.get(kind, "")
        if not key:
            continue
        for keyword, profile in _KNOWN_PROFILES:
            if keyword == key:
                title = str(card.get("title") or m.get("title") or "")
                return dict(profile, matched=title or key, key=key,
                            condition_source="mechanism_card",
                            condition_card_id=mid, condition_card_title=title,
                            condition_profile=key)
    return None


def _profile_for(step: Dict[str, Any], family: str = "") -> Dict[str, Any]:
    text = " ".join([
        _norm(step.get("reaction_type", "")),
        _norm(family),
        _norm(" ".join(step.get("reaction_condition") or [])),
        _norm(step.get("reaction_template", "")),
    ])
    mechs = _step_mechanisms(step)
    first = mechs[0] if mechs else {}
    fallback_meta = {
        "condition_source": "unmapped_card" if mechs else "reaction_type_rule",
        "condition_card_id": str(first.get("id") or ""),
        "condition_card_title": str(first.get("title") or ""),
        "condition_profile": "",
    }
    from_card = _profile_from_mechanism(step, mechs)
    if from_card:
        return from_card
    # 醇氧化必须按产物区分：伯醇→醛用 PCC/DMP（无水，避免过氧化成酸），
    # 仲醇→酮可用 Jones/PCC；原来的强氧化/回流条件只适用于伯醇→羧酸。
    if "醇氧化" in text or "醇的氧化" in text or "alcohol oxidation" in text:
        kind = _alcohol_oxidation_kind(step.get("target_smiles"))
        key = {"aldehyde": "alcohol_oxidation_aldehyde", "ketone": "alcohol_oxidation_ketone"}.get(kind)
        if key:
            for keyword, profile in _KNOWN_PROFILES:
                if keyword == key:
                    return dict(profile, matched="醇氧化", key=key, **fallback_meta)
    # 先按中文反应类型匹配；否则中文类型永远落到默认经验表，导致所有步骤条件相同。
    for zh, key in _PROFILE_ALIASES:
        if zh in text:
            for keyword, profile in _KNOWN_PROFILES:
                if keyword == key:
                    return dict(profile, matched=zh, key=key, **fallback_meta)
    for keyword, profile in _KNOWN_PROFILES:
        if keyword in text:
            return dict(profile, matched=keyword, key=keyword, **fallback_meta)
    return dict(_DEFAULT_PROFILE, matched="default", key="default", **fallback_meta)


def _parse_conditions(conditions: List[str]) -> Dict[str, str]:
    text = " | ".join(conditions or [])
    temp = ""
    m = re.search(r"(-?\d+)\s*(?:–|-|~|to)\s*(-?\d+)\s*°C", text)
    if m:
        temp = f"{m.group(1)} ~ {m.group(2)} °C"
    else:
        m = re.search(r"(-?\d+)\s*°C", text)
        if m:
            temp = f"{m.group(1)} °C"
    if not temp and re.search(r"reflux|回流", text, re.I):
        temp = "回流"
    if not temp and re.search(r"\brt\b|室温|room temp", text, re.I):
        temp = "室温"
    duration = ""
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:h|hr|hour|小时)", text, re.I)
    if m:
        duration = f"{m.group(1)} h"
    else:
        m = re.search(r"(\d+)\s*(?:min|分钟)", text, re.I)
        if m:
            duration = f"{m.group(1)} min"
    return {"temp": temp, "duration": duration}


_REAGENT_PATTERNS = [
    (r"\bkmno4\b", "高锰酸钾"), (r"\bk2cr2o7\b", "重铬酸钾"), (r"\bna2cr2o7\b", "重铬酸钠"),
    (r"\bcro3\b", "三氧化铬"), (r"\bh2so4\b|硫酸", "硫酸"), (r"\bhcl\b|盐酸", "盐酸"),
    (r"\bnaoh\b|氢氧化钠", "氢氧化钠"), (r"\bkoh\b|氢氧化钾", "氢氧化钾"),
    (r"\bfe\b|铁粉", "铁粉"), (r"\bnh4cl\b|氯化铵", "氯化铵"), (r"pd/c", "钯碳"),
    (r"(?<![a-z0-9])h2(?![a-z0-9])|氢气", "氢气"), (r"\bnabh4\b", "硼氢化钠"),
    (r"\blialh4\b", "氢化铝锂"), (r"\bet2o\b", "乙醚"), (r"\bthf\b", "四氢呋喃"),
    (r"\bdcm\b|ch2cl2|二氯甲烷", "二氯甲烷"), (r"\betoac\b", "乙酸乙酯"),
    (r"\bac2o\b|乙酸酐", "乙酸酐"), (r"\bhno3\b", "硝酸"), (r"\bbr2\b|溴素", "溴"),
    (r"\bcl2\b", "氯气"), (r"\bi2\b", "碘"), (r"\bnbs\b", "NBS"),
    (r"\bzn\b|锌粉", "锌"), (r"\bsncl2\b", "氯化亚锡"), (r"\betmgbr\b", "乙基溴化镁"),
    (r"\bmecn\b|乙腈", "乙腈"), (r"\bdmf\b", "N,N-二甲基甲酰胺"), (r"\btfa\b", "三氟乙酸"),
    (r"\bnaoac\b|乙酸钠|醋酸钠", "乙酸钠"), (r"\bo3\b|臭氧", "臭氧"),
    (r"\bme2s\b|二甲硫醚|甲硫醚", "二甲硫醚"), (r"\bnaio4\b|高碘酸钠", "高碘酸钠"),
    (r"\bh2o2\b|双氧水|过氧化氢", "过氧化氢"), (r"\bna2so4\b|硫酸钠", "无水硫酸钠"),
]


def _reagents_in_text(text: str) -> List[str]:
    found: List[str] = []
    lowered = _norm(text)
    for pattern, zh in _REAGENT_PATTERNS:
        if re.search(pattern, lowered) and zh not in found:
            found.append(zh)
    return found


# 常见教学原料：SMILES → 中文名（用于把路线里的 leaf 反应物补进试剂表）
_SMILES_NAMES_RAW = {
    "C=Cc1ccccc1": "苯乙烯",
    "CC(=O)OC(C)=O": "乙酸酐",
    "O=Cc1ccccc1": "苯甲醛",
    "O=C(O)/C=C/c1ccccc1": "肉桂酸",
    "CC(=O)O": "乙酸",
    "CC/C=C/c1ccccc1": "1-丙烯基苯",
    "C=C/C=C/c1ccccc1": "1-苯基-1,3-丁二烯",
    "BrBr": "溴",
    "O=S(=O)(O)O": "硫酸",
    "[O]=[Mn](=[O])(=[O])[O-]": "高锰酸钾",
}
try:  # 用 RDKit 归一化键，保证不同写法的同一分子能命中
    from rdkit import Chem as _Chem
except Exception:  # pragma: no cover
    _Chem = None

_SMILES_NAMES: Dict[str, str] = {}
if _Chem is not None:
    for _smiles, _name in _SMILES_NAMES_RAW.items():
        try:
            _mol = _Chem.MolFromSmiles(_smiles)
        except Exception:
            _mol = None
        if _mol is not None:
            _SMILES_NAMES[_Chem.MolToSmiles(_mol)] = _name
if not _SMILES_NAMES:
    _SMILES_NAMES = dict(_SMILES_NAMES_RAW)

_CHAPTER_HINT = {
    2: "烷烃与自由基卤代", 4: "卤代烃与有机金属试剂", 5: "烯烃/炔烃与加成",
    6: "芳香烃与亲电取代", 7: "醇/酚/醚", 8: "环氧化物开环",
    9: "醛酮/羧酸及其衍生物", 10: "胺与含氮化合物", 11: "杂环",
}


def _precursor_name(smiles: str) -> str:
    """将路线中的原料/中间体 SMILES 翻译成中文名；未知返回空串。"""
    if not smiles:
        return ""
    key = smiles
    if _Chem is not None:
        try:
            mol = _Chem.MolFromSmiles(smiles)
            if mol is not None:
                key = _Chem.MolToSmiles(mol)
        except Exception:
            pass
    return _SMILES_NAMES.get(key, "")


_CHAPTER_HINT_BY_TYPE = [
    (("Vilsmeier", "甲酰化", "formyl"), 5),
    (("Pinnick", "醛氧化", "氧化为羧酸"), 11),
    (("Cannizzaro", "坎尼扎罗", "康尼扎罗"), 11),
    (("羟醛", "aldol", "Perkin", "肉桂酸"), 11),
    (("Grignard", "格氏", "有机金属"), None),  # 制备→7，加成→11，在函数内细分
    (("重氮", "偶合", "diazonium", "azo"), 14),
    (("酯化", "酰化", "酯交换", "Fischer", "酰卤", "酰胺化"), 13),
    (("水解", "皂化", "脱保护"), 13),
    (("还原", "加氢", "氢化"), 11),
    (("氧化", "高锰酸钾", "KMnO4", "Jones"), 8),
    (("消除", "脱水", "E1", "E2"), 7),
    (("取代", "SN1", "SN2", "卤代"), 7),
    (("环氧化物", "开环", "环氧"), 9),
    (("Diels", "双烯", "环加成"), 4),
    (("傅克", "Friedel", "亲电取代", "硝化", "磺化"), 5),
    ((" Wittig", "Wittig", "烯烃"), 4),
]


def _infer_chapter_from_type(reaction_type: str) -> int:
    t = str(reaction_type or "")
    for keys, ch in _CHAPTER_HINT_BY_TYPE:
        if any(k.lower() in t.lower() for k in keys):
            if ch is not None:
                return ch
            return 7 if ("制备" in t) else 11
    return 0


def build_course_info() -> Dict[str, Any]:
    """当前知识库里的课程信息（本校教材名 + 章节名映射）。"""
    try:
        from config_store import get_active_dataset
        import json as _json
        data = _json.loads(Path(get_active_dataset()).read_text(encoding="utf-8"))
        course = data.get("course") or {}
        return {
            "university": str(course.get("university") or ""),
            "textbook": str(course.get("textbook") or ""),
            "chapter_titles": course.get("chapter_titles") or {},
        }
    except Exception:
        return {}


def _local_textbook_ref(chapter: int, reaction_type: str, course: Dict[str, Any]) -> str:
    """本校教材章节引用（不编造页码）。"""
    if not chapter:
        chapter = _infer_chapter_from_type(reaction_type)
    if not chapter:
        return ""
    title = ""
    titles = (course or {}).get("chapter_titles") or {}
    try:
        title = str(titles.get(str(chapter)) or titles.get(chapter) or "")
    except Exception:
        title = ""
    textbook = str((course or {}).get("textbook") or "《有机化学》")
    # 从"王全瑞 主编《有机化学》（第二版），化学工业出版社，2019" 里抽取书名
    short = "《有机化学》（王全瑞 第二版）" if "王全瑞" in textbook else textbook
    ch_text = f"第{chapter}章" + (f" {title}" if title else "")
    return f"{short} {ch_text}（页码待与本校教材核对）"


def _textbook_reference(target_name: str, reaction_type: str, conditions: List[str],
                        chapter: int, *, is_target_step: bool = True) -> str:
    """把教材引用收敛到「讲这个实验的那一页」。

    旧实现把『反应类型 + 条件』直接丢给 BM25，命中的常是无关的理论页。
    这里只在「生成目标产物的最后一步」用目标分子名检索实验教材页；
    其余步骤回退到反应类型/章节指引，避免整条路线都引用同一页。
    教材索引来自扫描版 PDF，片段常带 OCR 噪声，因此只给出书名+页码。
    """
    rxn_zh = _zh_type(reaction_type or "").strip()
    if kb_search is not None:
        queries: List[str] = []
        if is_target_step and target_name:
            queries.append(f"{target_name} 制备 实验")
            queries.append(f"{target_name} {rxn_zh} 制备")
        if rxn_zh:
            queries.append(f"{rxn_zh} 实验 条件")
            queries.append(f"{rxn_zh} 反应")
        for query in queries:
            try:
                hits = kb_search(query, top_k=3)
            except Exception:
                hits = []
            for hit in hits:
                if is_target_step and target_name:
                    snippet = str(hit.get("snippet") or "")
                    if target_name not in snippet:
                        continue
                # 书名+页码；若片段干净（汉字足够、无明显 OCR 噪声）再附 20 字内原文摘要
                raw = " ".join(str(hit.get("snippet") or "").split())
                clean = re.sub(r"[^\u4e00-\u9fff0-9A-Za-z，。、；：（）()\-]", "", raw)[:20]
                ref = f"《{hit['title']}》第 {hit['page']} 页（非本校教材，仅供知识出处）"
                has_key = ((target_name and target_name in raw) or (rxn_zh and rxn_zh in raw))
                noise = re.search(r"[A-Za-z]{4,}|买验|\d{3,}|[\u4e00-\u9fff]\d[\u4e00-\u9fff]", raw)
                if has_key and not noise and raw.count("实验") < 3 and len(re.findall(r"[\u4e00-\u9fff]", clean)) >= 6:
                    ref += f"：{clean}…"
                return ref
        if chapter:
            hint = _CHAPTER_HINT.get(int(chapter), "")
            chapter_text = f"第 {chapter} 章{('（' + hint + '）') if hint else ''}"
            return f"{chapter_text}；本教材未检索到对应实验页，请教师补充页码"
        return "未检索到对应教材页，请教师补充"
    if chapter:
        hint = _CHAPTER_HINT.get(int(chapter), "")
        return f"第 {chapter} 章{('（' + hint + '）') if hint else ''}"
    return ""



def _lab_lookup(lab: Dict[str, Any]) -> Tuple[Dict[str, str], Dict[str, bool], List[str]]:
    reagent_status = {str(r.get("name")): str(r.get("status") or "有") for r in (lab.get("reagents") or [])}
    equipment = {str(e.get("name")): bool(e.get("available")) for e in (lab.get("equipment") or [])}
    solvents = [str(s) for s in (lab.get("solvents_in_stock") or [])]
    return reagent_status, equipment, solvents


def _equipment_needed(text: str) -> List[str]:
    needed = []
    if re.search(r"h2[,\s]|hydrogen|氢化|加氢", text, re.I):
        needed.append("高压氢化釜")
    if re.search(r"\bo3\b|臭氧", text, re.I):
        needed.append("臭氧发生器")
    if re.search(r"-?\s*78\s*°c|低温浴|干冰", text, re.I):
        needed.append("低温反应浴(-78°C)")
    if re.search(r"buli|lda|grignard|无水|thf|有机锂", text, re.I):
        needed.append("无水无氧操作箱/双排管")
    if re.search(r"微波", text):
        needed.append("微波反应器")
    if re.search(r"柱层析|过柱|硅胶", text, re.I):
        needed.append("柱层析装置")
    return needed


def _route_steps(data: Dict[str, Any], route: Dict[str, Any], mode: str) -> List[Dict[str, Any]]:
    if mode == "multi_step":
        return [s for s in (route.get("steps_history") or []) if isinstance(s, dict)]
    target = (data.get("target_molecule") or {}).get("smiles") or ""
    reactants = route.get("reactants") or []
    return [{
        "step_number": 1,
        "target_smiles": target,
        "expanded_smiles": ".".join(r.get("smiles", "") for r in reactants if isinstance(r, dict)),
        "reaction_template": route.get("reaction_template", ""),
        "reaction_condition": route.get("reaction_condition", []),
        "reaction_type": route.get("reaction_type", ""),
    }]


def _template_family(template: str, library_index: Dict[str, Dict[str, Any]]) -> str:
    info = library_index.get(template) or {}
    return str(info.get("reaction_family") or "")


def build_library_index() -> Dict[str, Dict[str, Any]]:
    """模板 → {family, chapter} 索引（来自当前知识库）。"""
    try:
        from config_store import get_active_dataset
        import json
        path = Path(get_active_dataset())
        data = json.loads(path.read_text(encoding="utf-8"))
        index = {}
        for rec in data.get("templates") or []:
            tpl = rec.get("template")
            if tpl:
                index[tpl] = {
                    "reaction_family": rec.get("reaction_family") or "",
                    "chapter": int(rec.get("intro_chapter") or 0),
                }
        return index
    except Exception:
        return {}


def build_experiment_design(
    result: Dict[str, Any],
    lab: Optional[Dict[str, Any]] = None,
    available_hours: Optional[float] = None,
    library_index: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    lab = lab or get_lab_profile()
    library_index = library_index or build_library_index()
    course_info = build_course_info()
    reagent_status, equipment, solvents = _lab_lookup(lab)
    parsed_request = result.get("parsed_request") or {}
    target_name = str(parsed_request.get("target_name") or "")
    max_hours = float(lab.get("max_hours_per_session") or 4)
    default_hours = float(lab.get("hours_per_step_default") or 2.0)

    plan = result.get("planning_result") or {}
    data = plan.get("data") or {}
    mode = data.get("mode") or "single_step"
    routes = (data.get("all_routes") or [])[:3] if mode == "multi_step" else (data.get("retrosynthesis_routes") or [])[:3]

    out_routes = []
    for idx, route in enumerate(routes):
        steps = _route_steps(data, route, mode)
        if mode == "multi_step":
            # 引擎/LLM 的 steps_history 是逆推顺序（step 1 = 正向最后一步）。
            # 实验预设计必须按学生实际执行顺序给出：起始原料在前、目标产物在后。
            steps = list(reversed(steps))
        step_rows = []
        total_hours = 0.0
        equipment_gaps: List[str] = []
        purchase_list: List[str] = []
        for si, step in enumerate(steps):
            family = _template_family(step.get("reaction_template", ""), library_index)
            profile = _profile_for(step, family)
            conditions = step.get("reaction_condition") or []
            parsed = _parse_conditions(conditions)
            text = " ".join([str(c) for c in conditions]) + " " + (step.get("reaction_type") or "") + " " + family

            reagents = _reagents_in_text(text)
            # 把该步真正的反应物（起始原料/中间体）也补进试剂表：
            # 旧实现只从条件文本正则提取，导致讲义里看不到苯乙烯、乙酸酐等关键原料。
            precursor_names: List[str] = []
            for smiles in (step.get("expanded_smiles") or "").split("."):
                smiles = smiles.strip()
                if not smiles:
                    continue
                name = _precursor_name(smiles) or smiles
                if name not in precursor_names:
                    precursor_names.append(name)
            reagents = precursor_names + [r for r in reagents if r not in precursor_names]
            status_list = []
            for reagent in reagents:
                status = reagent_status.get(reagent)
                if status is None:
                    status = "未登记"
                status_list.append({"name": reagent, "status": status})
                if status == "需采购" and reagent not in purchase_list:
                    purchase_list.append(reagent)

            needed_equipment = _equipment_needed(text)
            for equip in needed_equipment:
                available = equipment.get(equip)
                if available is False and equip not in equipment_gaps:
                    equipment_gaps.append(equip)

            hours = float(profile.get("hours") or default_hours)
            total_hours += hours
            chapter = (library_index.get(step.get("reaction_template", "")) or {}).get("chapter", 0)
            if not chapter:
                chapter = _infer_chapter_from_type(str(step.get("reaction_type", "")))
            textbook_ref = _textbook_reference(
                target_name=target_name,
                reaction_type=str(step.get("reaction_type", "")),
                conditions=[str(c) for c in conditions],
                chapter=chapter,
                is_target_step=(si == len(steps) - 1),
            )
            step_rows.append({
                "step": si + 1,
                "retro_step": step.get("step_number"),
                "substrate_smiles": step.get("expanded_smiles", ""),
                "product_smiles": step.get("target_smiles", ""),
                "reaction_type": _zh_type(step.get("reaction_type", "") or profile.get("matched", "")),
                "conditions": "；".join(str(c) for c in conditions) or "（路线未给出，建议按教材条件）",
                "condition_source": profile.get("condition_source") or "reaction_type_rule",
                "condition_profile": profile.get("key") or "",
                "condition_card_id": profile.get("condition_card_id") or "",
                "condition_card_title": profile.get("condition_card_title") or "",
                "reagents_text": _PROFILE_REAGENTS.get(profile.get("key") or "", ""),
                "solvent": profile.get("solvent", ""),
                "temperature": parsed.get("temp") or profile.get("temp", ""),
                "time": parsed.get("duration") or profile.get("time", ""),
                "workup": profile.get("workup", ""),
                "characterization": profile.get("characterization", ""),
                "hours": round(hours, 1),
                "reagents": status_list,
                "equipment_needed": needed_equipment,
                "chapter": chapter,
                "textbook_ref": textbook_ref,
                "local_textbook_ref": _local_textbook_ref(chapter, str(step.get("reaction_type", "")), course_info),
            })

        sessions = max(1, math.ceil(total_hours / max_hours)) if max_hours > 0 else 1
        within_available = True
        if available_hours is not None and available_hours > 0:
            within_available = total_hours <= float(available_hours) + 1e-6
        out_routes.append({
            "rank": route.get("route_rank") or (idx + 1),
            "score": route.get("route_score") if mode == "multi_step" else route.get("score"),
            "source": route.get("source") or "simpretro",
            "unscored": bool(route.get("unscored")),
            "matches_preferred_reactants": route.get("matches_preferred_reactants") or [],
            "constraint_matched": route.get("constraint_matched"),
            "forward_order": mode == "multi_step",
            "steps": step_rows,
            "total_hours": round(total_hours, 1),
            "sessions": sessions,
            "within_available": within_available,
            "equipment_gaps": equipment_gaps,
            "purchase_list": purchase_list,
        })

    return {
        "routes": out_routes,
        "available_hours": available_hours,
        "max_hours_per_session": max_hours,
        "lab_profile_used": bool(reagent_status or equipment),
        "note": "条件为规则建议值，需教师按本校教材与实验室实际情况审核；不预测产率。表中步骤已按正向合成顺序排列（第 1 步先做，目标产物在最后）。",
    }


if __name__ == "__main__":  # 简易自测
    demo = {"planning_result": {"data": {"mode": "multi_step", "target_molecule": {"smiles": "CCOC(=O)c1ccc(N)cc1"},
        "all_routes": [{"route_rank": 1, "route_score": 2.5, "steps_history": [
            {"step_number": 1, "target_smiles": "CCOC(=O)c1ccc(N)cc1",
             "expanded_smiles": "CCOC(=O)c1ccc([N+](=O)[O-])cc1",
             "reaction_condition": ["Fe, NH4Cl, H2O-EtOH, reflux"], "reaction_type": "Reduction", "reaction_template": ""},
            {"step_number": 2, "target_smiles": "CCOC(=O)c1ccc([N+](=O)[O-])cc1",
             "expanded_smiles": "CCO.O=C(O)c1ccc([N+](=O)[O-])cc1",
             "reaction_condition": ["H2SO4, reflux"], "reaction_type": "Fischer esterification", "reaction_template": ""},
            {"step_number": 3, "target_smiles": "O=C(O)c1ccc([N+](=O)[O-])cc1",
             "expanded_smiles": "Cc1ccc([N+](=O)[O-])cc1.[O]=[Mn](=[O])(=[O])[O-]",
             "reaction_condition": ["KMnO4, heating"], "reaction_type": "Oxidation", "reaction_template": ""},
        ]}]}}}
    out = build_experiment_design(demo, available_hours=4)
    for route in out["routes"]:
        print(f"路线 {route['rank']}: 总学时 {route['total_hours']}，需 {route['sessions']} 次实验，学时够={route['within_available']}")
        for row in route["steps"]:
            print(f"  step{row['step']} {row['reaction_type']}: {row['solvent']} / {row['temperature']} / {row['time']} / {row['hours']}h")
        print("  设备缺口:", route["equipment_gaps"], "采购:", route["purchase_list"])
