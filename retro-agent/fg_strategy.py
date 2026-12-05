# -*- coding: utf-8 -*-
"""官能团逆合成策略层。

设计原则：
- 复用 functional_groups.json 的 50 个官能团（与路线校验同一套 SMARTS）；
- 只对“逆合成把手”类官能团给出策略（羧酸、酯、醛酮、醇、胺、硝基……）；
- 策略只负责“先断哪类键 / 先做哪种官能团转化”，具体断键仍由模板引擎执行；
- 输出的 preferred_families 供引擎做首步模板族过滤，并由大模型提示词复用。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

DICT_PATH = Path(__file__).resolve().with_name("functional_groups.json")

# 每个官能团 1–3 条逆合成策略；families 必须是模板库里真实存在的反应族
RULES: Dict[str, List[Dict[str, Any]]] = {
    "carboxylic_acid": [
        {"type": "FGI", "name": "羧酸 → 酯 / 酰胺", "families": ["esterification", "amide_formation"],
         "hint": "先把羧酸转化成酯或酰胺，再按酯/酰胺的酰基–杂原子键拆。"},
        {"type": "断键", "name": "α-位官能化", "families": ["carbonyl_alpha_alkylation", "carbonyl_alpha_halogenation"],
         "hint": "经 α-卤代酸或丙二酸酯路线构建羧酸。"},
    ],
    "ester": [
        {"type": "断键", "name": "酰氧键断开", "families": ["esterification", "carboxyl_derivative_hydrolysis"],
         "hint": "酯 → 羧酸 + 醇，是最直接的逆合成断点。"},
        {"type": "断键", "name": "Claisen 缩合", "families": ["claisen_condensation"],
         "hint": "β-酮酯可由两分子酯缩合得到。"},
    ],
    "amide": [
        {"type": "FGI", "name": "酰胺 → 酰氯/酸 + 胺", "families": ["amide_formation", "amide_dehydration"],
         "hint": "沿 C–N 键拆成酰基组分和胺。"},
        {"type": "重排", "name": "Hofmann 降级", "families": ["hofmann_rearrangement"],
         "hint": "少一个碳的伯胺可由酰胺 Hofmann 降级得到。"},
    ],
    "acyl_halide": [
        {"type": "FGI", "name": "酰卤 → 羧酸", "families": ["acid_halide_formation"],
         "hint": "酰卤通常由羧酸与 SOCl₂/PCl₃ 制备。"},
    ],
    "aldehyde": [
        {"type": "氧化还原", "name": "醇氧化 / 羰基还原", "families": ["alcohol_oxidation", "carbonyl_reduction"],
         "hint": "伯醇氧化得醛；酯/酰氯还原也可得醛。"},
        {"type": "断键", "name": "羰基亲核加成", "families": ["carbonyl_organometallic", "carbonyl_carbon_nucleophile"],
         "hint": "把与羰基碳相连的 C–C 键拆开，回到有机金属试剂 + 羰基。"},
    ],
    "ketone": [
        {"type": "断键", "name": "羰基两侧 C–C 断开", "families": ["carbonyl_organometallic", "carbonyl_carbon_nucleophile"],
         "hint": "酮可由有机金属试剂对羰基加成，或由烯醇负离子烷基化得到。"},
        {"type": "氧化还原", "name": "仲醇氧化", "families": ["alcohol_oxidation"],
         "hint": "仲醇氧化是酮最常用的逆合成来源。"},
        {"type": "缩合", "name": "羟醛 / Claisen 缩合", "families": ["aldol_condensation", "claisen_condensation"],
         "hint": "α,β-不饱和酮或 β-二羰基化合物经缩合构建。"},
    ],
    "enone": [
        {"type": "断键", "name": "Michael 加成逆", "families": ["michael_addition"],
         "hint": "α,β-不饱和羰基可由亲核试剂对烯酮共轭加成得到。"},
        {"type": "缩合", "name": "羟醛缩合脱水", "families": ["aldol_condensation"],
         "hint": "醛酮缩合并脱水生成 α,β-不饱和羰基。"},
    ],
    "primary_alcohol": [
        {"type": "断键", "name": "Grignard / 氢化物加成逆", "families": ["carbonyl_organometallic", "carbonyl_reduction"],
         "hint": "伯醇可由甲醛与有机金属试剂加成，或由醛/酯还原得到。"},
        {"type": "FGI", "name": "卤代烃水解逆", "families": ["alcohol_halogenation"],
         "hint": "伯醇常由卤代烃水解或由烯烃硼氢化-氧化得到。"},
    ],
    "secondary_alcohol": [
        {"type": "断键", "name": "羰基加成逆", "families": ["carbonyl_organometallic", "carbonyl_reduction"],
         "hint": "仲醇可由酮与有机金属试剂加成，或由酮还原得到。"},
        {"type": "氧化还原", "name": "酮氧化逆", "families": ["alcohol_oxidation"],
         "hint": "仲醇与酮互为氧化还原对。"},
    ],
    "phenol": [
        {"type": "FGI", "name": "芳环官能团化", "families": ["aromatic_sulfonation", "diazonium_substitution", "aromatic_nucleophilic_substitution"],
         "hint": "酚可由苯磺酸碱熔、氯苯水解或重氮盐水解制备。"},
    ],
    "ether": [
        {"type": "断键", "name": "Williamson 醚合成逆", "families": ["ether_synthesis"],
         "hint": "醚 → 醇/酚 + 卤代烃（或环氧化物开环）。"},
        {"type": "开环", "name": "环氧开环逆", "families": ["epoxide_opening", "ether_epoxide"],
         "hint": "环氧开环是构建 β-官能团醚的常用断点。"},
    ],
    "epoxide": [
        {"type": "FGI", "name": "烯烃环氧化逆", "families": ["alkene_epoxidation"],
         "hint": "环氧化物多由烯烃环氧化得到。"},
        {"type": "开环", "name": "开环产物逆推", "families": ["epoxide_opening"],
         "hint": "按开环后的 β-官能团产物反推环氧化物。"},
    ],
    "alkene": [
        {"type": "加成逆", "name": "卤素 / 氢加成逆", "families": ["alkene_halogen_addition", "alkene_hydrogenation", "alkene_hx_addition"],
         "hint": "邻二卤代物脱卤、烷烃脱氢可回到烯烃。"},
        {"type": "消除", "name": "卤代烃 / 醇消除", "families": ["elimination_halide", "elimination_alcohol"],
         "hint": "E1/E2 消除是构建 C=C 的经典方法。"},
    ],
    "alkyne": [
        {"type": "消除", "name": "二卤代物消除", "families": ["alkyne_formation", "elimination_halide"],
         "hint": "炔烃常由邻二卤代烷或卤代烯消除得到。"},
        {"type": "加成逆", "name": "亲电加成逆", "families": ["alkyne_electrophilic_addition"],
         "hint": "炔烃加水/加卤化氢的产物可反推到炔烃。"},
    ],
    "arene": [
        {"type": "取代", "name": "芳环亲电取代逆", "families": ["aromatic_nitration", "aromatic_halogenation", "aromatic_sulfonation", "friedel_crafts_acylation", "friedel_crafts_alkylation"],
         "hint": "硝基、卤素、磺酸基、酰基、烷基都可由芳环亲电取代引入。"},
    ],
    "aryl_halide": [
        {"type": "取代", "name": "芳环卤代逆", "families": ["aromatic_halogenation", "diazonium_substitution"],
         "hint": "芳卤可由芳环直接卤代，或经重氮盐 Sandmeyer 反应得到。"},
    ],
    "alkyl_halide_primary": [
        {"type": "FGI", "name": "醇卤代逆", "families": ["alcohol_halogenation", "alkane_halogenation"],
         "hint": "卤代烃可由醇与 HX/SOCl₂/PBr₃ 反应得到。"},
        {"type": "取代", "name": "亲核取代逆", "families": ["halide_substitution", "elimination_halide"],
         "hint": "SN1/SN2 产物可反推到卤代烃 + 亲核试剂。"},
    ],
    "alkyl_halide_secondary": [
        {"type": "FGI", "name": "醇卤代逆", "families": ["alcohol_halogenation"],
         "hint": "仲卤代烃多由仲醇卤代得到。"},
        {"type": "消除", "name": "消除逆", "families": ["elimination_halide"],
         "hint": "也可由烯烃加成 HX 得到。"},
    ],
    "primary_amine": [
        {"type": "取代", "name": "氨解 / 还原胺化逆", "families": ["amine_alkylation", "carbonyl_nitrogen_addition"],
         "hint": "伯胺可由卤代烃氨解、醛酮还原胺化或酰胺还原得到。"},
        {"type": "还原", "name": "硝基还原逆", "families": ["nitro_reduction"],
         "hint": "芳胺常由芳环硝化再还原得到。"},
    ],
    "nitro": [
        {"type": "取代", "name": "芳环硝化逆", "families": ["aromatic_nitration"],
         "hint": "硝基由混酸对芳环亲电取代引入。"},
    ],
    "nitrile": [
        {"type": "FGI", "name": "酰胺脱水逆", "families": ["amide_dehydration"],
         "hint": "腈可由酰胺脱水得到。"},
        {"type": "取代", "name": "氰化逆", "families": ["halide_substitution"],
         "hint": "卤代烃与氰化物 SN2 是构建腈的常用方法。"},
    ],
    "sulfonic_acid": [
        {"type": "取代", "name": "芳环磺化逆", "families": ["aromatic_sulfonation"],
         "hint": "磺酸由芳环与浓硫酸/发烟硫酸磺化得到。"},
    ],
    "acetal": [
        {"type": "保护", "name": "羰基缩醛化逆", "families": ["carbonyl_acetalization", "acetal_hydrolysis"],
         "hint": "缩醛/缩酮是羰基保护基，逆推时先脱保护回到醛酮。"},
    ],
    "diene": [
        {"type": "环加成", "name": "Diels–Alder 逆", "families": ["diels_alder"],
         "hint": "共轭二烯参与 [4+2] 环加成，是构建六元环的首选。"},
    ],
}

# 策略展示顺序（按教材章节）
SPECIAL_ORDER = [
    "carboxylic_acid", "ester", "amide", "acyl_halide", "aldehyde", "ketone",
    "enone", "primary_alcohol", "secondary_alcohol", "phenol", "ether",
    "epoxide", "alkene", "alkyne", "arene", "aryl_halide",
    "alkyl_halide_primary", "alkyl_halide_secondary",
    "primary_amine", "nitro", "nitrile", "sulfonic_acid", "acetal", "diene",
]


def _load_groups() -> Dict[str, Dict[str, Any]]:
    try:
        raw = json.loads(DICT_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return {g["id"]: g for g in raw.get("groups") or [] if g.get("id")}


_GROUPS = _load_groups()


def analyze(smiles: str, target_name: str = "") -> Dict[str, Any]:
    """识别特殊官能团并给出逆合成策略。"""
    result: Dict[str, Any] = {
        "target_smiles": smiles or "",
        "target_name": target_name or "",
        "functional_groups": [],
        "special_groups": [],
        "strategies": [],
        "preferred_families": [],
        "summary": "",
    }
    try:
        from fg_fingerprint import fingerprint
        fp = fingerprint(smiles or "")
    except Exception:
        fp = {}

    groups = []
    for gid, count in (fp or {}).items():
        meta = _GROUPS.get(gid) or {}
        groups.append({
            "id": gid,
            "zh": meta.get("zh") or gid,
            "count": count,
            "chapter": meta.get("chapter"),
            "special": gid in RULES,
        })
    groups.sort(key=lambda g: (not g["special"], SPECIAL_ORDER.index(g["id"]) if g["id"] in SPECIAL_ORDER else 99, -g["count"]))
    result["functional_groups"] = groups

    specials = [g for g in groups if g["special"]]
    result["special_groups"] = specials

    strategies = []
    families: List[str] = []

    def add_families(items):
        for fam in items:
            if fam and fam not in families:
                families.append(fam)

    for g in specials:
        for rule in RULES.get(g["id"], [])[:2]:
            strategies.append({
                "fg": g["id"],
                "fg_zh": g["zh"],
                "count": g["count"],
                "chapter": g["chapter"],
                "type": rule["type"],
                "name": rule["name"],
                "hint": rule["hint"],
                "families": list(rule["families"]),
            })
            add_families(rule["families"])
            if len(strategies) >= 6:
                break
        if len(strategies) >= 6:
            break

    # 没有特殊官能团时，按骨架/芳环给一条兜底策略
    if not strategies:
        fallback = []
        if any(g["id"] in ("arene", "aryl_methyl") for g in groups):
            fallback = [{"type": "取代", "name": "芳环亲电取代", "families": ["aromatic_nitration", "friedel_crafts_acylation"],
                         "hint": "目标以芳环为骨架，优先考虑芳环上的取代/官能团化。"}]
        if any(g["id"] in ("alkene", "diene") for g in groups):
            fallback.append({"type": "加成", "name": "C=C 加成/环加成", "families": ["diels_alder", "alkene_halogen_addition"],
                             "hint": "含 C=C，可考虑加成或 Diels–Alder 构建环系。"})
        for rule in fallback:
            strategies.append({"fg": "", "fg_zh": "骨架", "count": 0, "chapter": None, **rule})
            add_families(rule["families"])

    result["strategies"] = strategies
    result["preferred_families"] = families[:14]

    if specials:
        names = "、".join(g["zh"] for g in specials[:5])
        result["summary"] = (
            "目标分子含 %s；按官能团逆合成分析，优先尝试：%s。"
            % (names, "；".join(s["fg_zh"] + "：" + s["name"] for s in strategies[:4]))
        )
    elif strategies:
        result["summary"] = "未识别到特殊官能团，按骨架策略：" + "；".join(s["name"] for s in strategies)
    else:
        result["summary"] = "未识别到可用的官能团策略，回退到模板库全量检索。"

    return result


def prompt_block(strategy: Dict[str, Any]) -> str:
    """给大模型提示词用的策略说明。"""
    if not strategy:
        return ""
    strategies = strategy.get("strategies") or []
    if not strategies:
        return ""
    lines = ["Retrosynthetic strategy (functional-group driven, follow in order):"]
    for s in strategies[:6]:
        fg = s.get("fg_zh") or s.get("fg") or "骨架"
        lines.append(f"- {fg}: {s.get('type')} — {s.get('name')}. {s.get('hint')}")
        if s.get("families"):
            lines.append(f"  preferred reaction families: {', '.join(s['families'])}")
    return "\n".join(lines)
