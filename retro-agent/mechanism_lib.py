# -*- coding: utf-8 -*-
"""机理图库：按官能团分类浏览，并把机理图匹配到合成路线的每一步。

数据目录：
  mechanism_library/index.json   条目（标题/关键词/官能团/反应类型）
  mechanism_library/images/*.png 机理图
  data/template_families.json    反应模板 → reaction_family（用于精确匹配）
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote

PROJECT_ROOT = Path(__file__).resolve().parent
LIB_DIR = PROJECT_ROOT / "mechanism_library"
INDEX_FILE = LIB_DIR / "index.json"
FAMILY_FILE = PROJECT_ROOT / "data" / "template_families.json"

_CACHE: Dict[str, Any] = {"mtime": -1.0, "items": [], "meta": {}, "families": None}

# 反应族 → 机理图（只列高置信度的；其余靠关键词兜底）
FAMILY_TO_MECH: Dict[str, List[str]] = {
    "esterification": ["07", "16"],
    "carboxyl_derivative_hydrolysis": ["16"],
    "claisen_condensation": ["09"],
    "aldol_condensation": ["10"],
    "michael_addition": ["60"],
    "diels_alder": ["13"],
    "carbonyl_organometallic": ["08", "23"],
    "organometallic_formation": ["23"],
    "organometallic_coupling": ["23"],
    "organometallic_acid_base": ["23"],
    "organometallic_carboxylation": ["23"],
    "halide_organometallic": ["23"],
    "carbonyl_reduction": ["49", "64"],
    "carbonyl_deoxygenation": ["25", "26"],
    "ester_reduction": ["64"],
    "amide_reduction": ["64"],
    "carboxylic_acid_reduction": ["64"],
    "alcohol_oxidation": ["18", "35", "36", "39"],
    "aromatic_sidechain_oxidation": ["31"],
    "alkene_hydrogenation": ["21"],
    "alkyne_reduction": ["21"],
    "aromatic_hydrogenation": ["29"],
    "alkene_halogen_addition": ["04"],
    "alkene_hx_addition": ["04", "24"],
    "alkene_hydroboration": ["53"],
    "elimination_halide": ["03", "34"],
    "elimination_alcohol": ["45"],
    "halide_substitution": ["01", "02"],
    "alcohol_halogenation": ["41", "42"],
    "alcohol_sulfonylation": ["44"],
    "alkane_halogenation": ["30"],
    "aromatic_sidechain_halogenation": ["30"],
    "alkene_allylic_halogenation": ["30"],
    "aromatic_nitration": ["15"],
    "aromatic_halogenation": ["05", "15"],
    "aromatic_sulfonation": ["15"],
    "friedel_crafts_acylation": ["14"],
    "friedel_crafts_alkylation": ["14"],
    "nitro_reduction": ["20"],
    "bechamp_reduction": ["20"],
    "carbonyl_acetalization": ["51"],
    "acetal_hydrolysis": ["51"],
    "acid_halide_formation": ["56"],
    "acyl_halide_partial_reduction": ["59"],
    "acyl_halide_reduction": ["59"],
    "amide_formation": ["63"],
    "amide_dehydration": ["63"],
    "hofmann_rearrangement": ["58"],
    "curtius_rearrangement": ["58"],
    "amine_alkylation": ["63"],
    "amine_diazo": ["66"],
    "diazonium_substitution": ["66"],
    "aromatic_nucleophilic_substitution": ["66"],
    "alkene_epoxidation": ["04", "24"],
    "epoxide_opening": ["06"],
    "ether_synthesis": ["47", "51"],
    "decarboxylation": ["55"],
    "decarboxylative_halogenation": ["55"],
    "nitrile_hydrolysis": ["55"],
    "alkyne_electrophilic_addition": ["17", "24"],
    "alkyne": ["17"],
    "alkyne_deprotonation": ["17"],
    "alkyne_formation": ["17"],
    "cyclopropane_reaction": ["22"],
    "carbonyl_carbon_nucleophile": ["06", "10"],
    "carbonyl_alpha_alkylation": ["65"],
    "carbonyl_alpha_halogenation": ["65"],
    "carbonyl_nitrogen_addition": ["63"],
    "carboxyl_derivative_hydrolysis": ["16"],
}

# 50 个官能团 id → 机理图库的 11 个大类
FG_TO_GROUP: Dict[str, str] = {
    "carboxylic_acid": "羧酸及其衍生物", "carboxylate": "羧酸及其衍生物",
    "ester": "羧酸及其衍生物", "acid_anhydride": "羧酸及其衍生物",
    "acyl_halide": "羧酸及其衍生物", "amide": "羧酸及其衍生物",
    "nitrile": "羧酸及其衍生物",
    "aldehyde": "醛·酮", "ketone": "醛·酮", "enone": "醛·酮", "acetal": "醛·酮",
    "imine": "醛·酮", "oxime": "醛·酮", "hydrazone": "醛·酮",
    "primary_alcohol": "醇·酚·醚", "secondary_alcohol": "醇·酚·醚",
    "tertiary_alcohol": "醇·酚·醚", "phenol": "醇·酚·醚",
    "benzyl_alcohol": "醇·酚·醚", "allylic_alcohol": "醇·酚·醚",
    "ether": "醇·酚·醚", "epoxide": "醇·酚·醚",
    "tbs_ether": "醇·酚·醚", "thp_ether": "醇·酚·醚",
    "alkene": "烯烃与二烯烃", "terminal_alkene": "烯烃与二烯烃",
    "diene": "烯烃与二烯烃", "alkyne": "炔烃",
    "arene": "芳香烃", "aryl_methyl": "芳香烃",
    "aryl_halide": "卤代烃", "vinyl_halide": "卤代烃",
    "alkyl_halide_primary": "卤代烃", "alkyl_halide_secondary": "卤代烃",
    "alkyl_halide_tertiary": "卤代烃",
    "primary_amine": "含氮化合物", "secondary_amine": "含氮化合物",
    "tertiary_amine": "含氮化合物", "aniline": "含氮化合物",
    "nitro": "含氮化合物", "azide": "含氮化合物", "diazonium": "含氮化合物",
    "boc": "含氮化合物", "cbz": "含氮化合物",
    "sulfonic_acid": "含硫化合物", "sulfonamide": "含硫化合物",
    "thiol": "含硫化合物", "sulfide": "含硫化合物",
    "boronic_acid": "有机金属试剂",
}

# 这些反应族在图库里没有对应机理图，宁可不匹配，也不要张冠李戴
for _k in (
    "carbonyl_alpha_halogenation", "carbonyl_alpha_alkylation", "alkene_epoxidation",
    "epoxide_opening", "ether_synthesis", "amine_alkylation", "nitrile_hydrolysis",
    "alkyne_formation", "alkyne", "alkyne_deprotonation", "carbonyl_nitrogen_addition",
    "alkene", "alkene_hydration",
):
    FAMILY_TO_MECH.pop(_k, None)


def _load(force: bool = False) -> None:
    try:
        mtime = INDEX_FILE.stat().st_mtime
    except OSError:
        _CACHE["items"] = []
        _CACHE["meta"] = {}
        return
    if not force and mtime == _CACHE["mtime"]:
        return
    try:
        data = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
    except Exception:
        return
    items = []
    for raw in data.get("items") or []:
        image = str(raw.get("image") or "")
        if not image:
            continue
        item = dict(raw)
        item["url"] = "/mechanism-images/" + quote(image) + f"?v={int(mtime)}"
        items.append(item)
    _CACHE.update({"mtime": mtime, "items": items, "meta": data})


def load_items() -> List[Dict[str, Any]]:
    _load()
    return _CACHE["items"]


def groups() -> List[Dict[str, Any]]:
    _load()
    meta = _CACHE["meta"] or {}
    counts = meta.get("group_counts") or {}
    order = meta.get("group_order") or []
    out = []
    for g in order:
        if counts.get(g):
            out.append({"name": g, "count": counts[g]})
    return out


def library(query: str = "", group: str = "") -> Dict[str, Any]:
    q = (query or "").strip().lower()
    g = (group or "").strip()
    items = []
    for it in load_items():
        if g and it.get("functional_group") != g:
            continue
        if q:
            hay = " ".join([
                it.get("title", ""), it.get("summary", ""),
                " ".join(it.get("keywords") or []),
                " ".join(it.get("aliases") or []),
                it.get("functional_group", ""), it.get("subgroup", ""),
                it.get("reaction_type", ""),
            ]).lower()
            if q not in hay:
                continue
        items.append(it)
    return {"total": len(items), "groups": groups(), "items": items}


def _families() -> Dict[str, Any]:
    if _CACHE["families"] is not None:
        return _CACHE["families"]
    try:
        _CACHE["families"] = json.loads(FAMILY_FILE.read_text(encoding="utf-8"))
    except Exception:
        _CACHE["families"] = {}
    return _CACHE["families"]


def families_of(template: str) -> List[str]:
    meta = _families().get(template or "") or {}
    fams = meta.get("families")
    if fams:
        return list(fams)
    fam = meta.get("family")
    return [fam] if fam else []


def _fg_groups(smiles: str) -> set:
    try:
        from fg_fingerprint import fingerprint
        fp = fingerprint(smiles or "")
    except Exception:
        return set()
    return {FG_TO_GROUP[g] for g in fp if g in FG_TO_GROUP}


# 反应名/类型里的英文关键词 → 机理图（比逐字匹配可靠）
ALIASES = [
    ("esterification", ["07"]), ("fischer", ["07"]),
    ("saponification", ["16"]), ("ester hydrolysis", ["16"]),
    ("diels", ["13"]), ("grignard", ["08"]), ("wittig", ["12"]),
    ("aldol", ["10"]), ("claisen", ["09"]), ("cannizzaro", ["11"]),
    ("perkin", ["perkin_reaction"]),
    ("knoevenagel", ["knoevenagel_reaction"]), ("脑文格", ["knoevenagel_reaction"]),
    ("ozonolysis", ["ozonolysis"]), ("臭氧解", ["ozonolysis"]),
    ("臭氧化", ["ozonolysis"]), ("烯烃臭氧化", ["ozonolysis"]),
    ("烷烃卤代", ["alkane_radical_halogenation", "alkane_halogenation_selectivity"]),
    ("自由基卤代", ["alkane_radical_halogenation", "alkane_halogenation_selectivity"]),
    ("自由基取代", ["alkane_radical_halogenation", "alkane_halogenation_selectivity"]),
    ("chlorination", ["alkane_radical_halogenation", "alkane_halogenation_selectivity"]),
    ("bromination", ["alkane_radical_halogenation", "alkane_halogenation_selectivity"]),
    ("格氏试剂制备", ["grignard_preparation"]), ("grignard制备", ["grignard_preparation"]),
    ("hofmann", ["hofmann_elimination"]), ("霍夫曼", ["hofmann_elimination"]), ("季铵碱", ["hofmann_elimination"]),
    ("michael", ["60"]), ("robinson", ["61"]), ("nitration", ["15"]),
    ("friedel", ["14"]), ("hydroboration", ["53"]), ("hydrogenation", ["21"]),
    ("protection", ["51"]), ("acetal", ["51"]), ("hofmann", ["58"]),
    ("rosenmund", ["59"]), ("pinacol", ["40"]), ("fries", ["57"]),
    ("wolff", ["26"]), ("clemmensen", ["25"]), ("birch", ["29"]),
    ("béchamp", ["20"]), ("bechamp", ["20"]), ("铁/盐酸", ["20"]), ("铁粉盐酸", ["20"]),
]

GENERIC_KW = {"加成", "取代", "消除", "氧化", "还原", "水解", "缩合", "重排", "酯化", "硝化"}


def _alias_ids(text: str) -> set:
    ids = set()
    for alias, mids in ALIASES:
        if alias in text:
            ids.update(mids)
    return ids


def _kw_hit(keyword: str, text: str) -> bool:
    k = str(keyword or "").strip().lower()
    if not k:
        return False
    if k.isascii():
        # 短英文/化学式（H2、Fe、Br2）必须整词匹配，避免 H2 命中 H2SO4
        if len(k) < 3:
            return False
        return re.search(r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])", text) is not None
    return len(k) >= 2 and k in text


def _no_to_id() -> Dict[str, str]:
    mapping = {}
    for it in load_items():
        no = str(it.get("no") or "")
        if no:
            mapping[no] = it["id"]
    return mapping


def _delta_ids(step: Dict[str, Any]) -> set:
    """按“产物 vs 原料”的官能团变化推断机理图（不依赖可能标错的模板族）。"""
    try:
        from fg_fingerprint import fingerprint
    except Exception:
        return set()
    product = step.get("target_smiles") or ""
    expanded = step.get("expanded_smiles") or ""
    if not product or not expanded:
        return set()
    p = set(fingerprint(product))
    r = set()
    for smi in str(expanded).split("."):
        if smi.strip():
            r |= set(fingerprint(smi.strip()))
    ids = set()
    if "ester" in p and (("carboxylic_acid" in r) or ("carboxylate" in r)):
        ids |= {"07", "16"}
    if "carboxylic_acid" in p and "ester" in r:
        ids |= {"07", "16"}
    if "amide" in p and (("carboxylic_acid" in r) or ("acyl_halide" in r)):
        ids |= {"63"}
    if "aldehyde" in p and "primary_alcohol" in r:
        # 伯醇→醛要停在醛：PCC / Dess–Martin，而不是 Jones 的强氧化条件。
        ids |= {"36", "39"}
    if "ketone" in p and "secondary_alcohol" in r:
        ids |= {"18"}
    if "carboxylic_acid" in p and ("aldehyde" in r or "primary_alcohol" in r):
        ids |= {"19"}
    if "carboxylic_acid" in p and "arene" in r:
        ids |= {"31"}
    if "primary_amine" in p and "nitro" in r:
        ids |= {"20"}
    if "nitro" in p and "arene" in r:
        ids |= {"15"}
    if "alkene" in p and ({"alkyl_halide_primary", "alkyl_halide_secondary"} & r):
        ids |= {"03"}
    return ids


def match_step(step: Dict[str, Any], limit: int = 2) -> List[Dict[str, Any]]:
    """给一步反应挑 1–2 张机理图。"""
    if not isinstance(step, dict):
        return []
    template = step.get("reaction_template") or ""
    fams = families_of(template) if template else []
    cond = step.get("reaction_condition") or []
    if isinstance(cond, list):
        cond_text = " ".join(str(c) for c in cond)
    else:
        cond_text = str(cond)
    explicit = [str(x).strip() for x in (step.get("mechanism_keywords") or []) if str(x).strip()]
    text = " ".join([
        str(step.get("reaction_type") or ""),
        cond_text,
        " ".join(fams),
        " ".join(explicit),
    ]).lower()
    groups = _fg_groups(step.get("target_smiles") or "")
    no_map = _no_to_id()
    exact = set()
    for f in fams:
        for mid in FAMILY_TO_MECH.get(f, []):
            exact.add(no_map.get(mid, mid))
    aliases = {no_map.get(x, x) for x in _alias_ids(text)}
    delta = {no_map.get(x, x) for x in _delta_ids(step)}

    scored = []
    kw_hits = {}
    for it in load_items():
        score = 0
        if it["id"] in exact:
            score += 12
        if it["id"] in aliases:
            score += 8
        if it["id"] in delta:
            score += 10
        # AI 关键词：只认精确短语；泛化词不参与，避免“去质子化”把结果带到 E1
        soft = {"质子化", "去质子化", "催化", "反应", "中间体", "取代", "加成"}
        for ek in explicit:
            ek_l = ek.lower()
            if len(ek_l) < 2 or ek_l in soft:
                continue
            hay = " ".join([
                it.get("title", ""), it.get("subgroup", ""),
                " ".join(it.get("keywords") or []),
            ]).lower()
            if ek_l in hay:
                score += 10
                kw_hits[it["id"]] = kw_hits.get(it["id"], 0) + 1
        for kw in it.get("keywords") or []:
            if _kw_hit(kw, text):
                score += 1 if str(kw).strip() in GENERIC_KW else 3
        if it.get("functional_group") in groups:
            score += 1
        sub = (it.get("subgroup") or "").lower()
        if sub and len(sub) >= 2 and sub in text:
            score += 2
        if score >= 5:
            scored.append((score, it))
    # AI 关键词命中时，以关键词检索结果为主，不再让模板/官能团分数盖过它
    if explicit and kw_hits:
        kw_rank = [(score, it) for score, it in scored if it["id"] in kw_hits]
        if kw_rank:
            kw_rank.sort(key=lambda x: (-kw_hits.get(x[1]["id"], 0.0), -x[0], x[1]["id"]))
            return [
                {
                    "id": it["id"], "title": it["title"], "url": it["url"],
                    "group": it.get("functional_group", ""),
                    "related": it.get("related_groups", ""),
                    "score": score,
                    "match_source": "local_rule",
                }
                for score, it in kw_rank[:limit]
            ]
    scored.sort(key=lambda x: (-x[0], x[1]["id"]))
    return [
        {
            "id": it["id"], "title": it["title"], "url": it["url"],
            "group": it.get("functional_group", ""), "related": it.get("related_groups", ""),
            "score": score,
            "match_source": "local_rule",
        }
        for score, it in scored[:limit]
    ]


def match_result(result: Dict[str, Any], max_routes: int = 3, limit: int = 10) -> List[Dict[str, Any]]:
    """把机理图匹配到路线每一步，返回 [{route_rank, step, reaction_type, items}]"""
    data = ((result or {}).get("planning_result") or {}).get("data") or (result or {}).get("data") or {}
    routes = data.get("all_routes") or []
    if not routes and data.get("retrosynthesis_routes"):
        target = (data.get("target_molecule") or {}).get("smiles", "")
        routes = []
        for i, r in enumerate((data.get("retrosynthesis_routes") or [])[:max_routes], 1):
            routes.append({
                "route_rank": r.get("route_rank") or i,
                "steps_history": [{
                    "target_smiles": target,
                    "expanded_smiles": ".".join(x.get("smiles", "") for x in (r.get("reactants") or [])),
                    "reaction_condition": r.get("reaction_condition") or [],
                    "reaction_type": r.get("reaction_type") or "",
                    "reaction_template": r.get("reaction_template") or "",
                }],
            })
    if not routes and data.get("recommended_route"):
        routes = [data["recommended_route"]]
    if not routes and data.get("recommended_routes"):
        routes = data["recommended_routes"]

    out = []
    seen = set()
    for ri, route in enumerate(routes[:max_routes], 1):
        steps = route.get("steps_history") or route.get("steps") or []
        if not isinstance(steps, list):
            continue
        # steps_history 是逆推顺序，展示时反转为正向
        forward = list(reversed(steps))
        for si, step in enumerate(forward, 1):
            if not isinstance(step, dict):
                continue
            items = match_step(step)
            if not items:
                continue
            sig = (si, tuple(it["id"] for it in items))
            if sig in seen:
                continue
            seen.add(sig)
            out.append({
                "route_rank": route.get("route_rank") or ri,
                "step": si,
                "reaction_type": step.get("reaction_type") or "",
                "keywords": step.get("mechanism_keywords") or [],
                "items": items,
            })
            if len(out) >= limit:
                return out
    return out


def stats() -> Dict[str, Any]:
    return {"total": len(load_items()), "groups": len(groups())}


def catalog(limit: int = 120) -> str:
    """给 AI 的机理库目录：id｜标题｜类别｜关键词。"""
    lines = []
    for it in load_items()[:limit]:
        kws = ",".join((it.get("keywords") or [])[:6])
        lines.append(
            f"{it['id']}｜{it['title']}｜{it.get('functional_group','')}｜{kws}"
        )
    return "\n".join(lines)


def by_ids(ids: List[str]) -> List[Dict[str, Any]]:
    """严格按 AI 选中的 id 返回条目；不存在或空列表就返回空。

    可信度规范 v0.1 §5.3：AI 自选 ≠ 规则命中。不得再写 score=20 / confidence="高"，
    统一标为 match_source="llm_selected"、score=None、confidence="未复核"。
    """
    wanted = [str(x).strip() for x in (ids or []) if str(x).strip()]
    if not wanted:
        return []
    mapping = {it["id"]: it for it in load_items()}
    out = []
    for i in wanted[:2]:
        it = mapping.get(i)
        if not it:
            continue
        out.append({
            "id": it["id"], "title": it["title"], "url": it["url"],
            "group": it.get("functional_group", ""),
            "score": None, "confidence": "未复核",
            "match_source": "llm_selected",
        })
    return out


def index_source(item_id: str) -> Optional[Dict[str, Any]]:
    """按 mechanism_library/index.json 中的真实条目构造 credibility.sources 条目。

    只给出 index 里实际存在的 id / title / no；不编造书名、页码、URL 或 DOI。
    """
    for it in load_items():
        if it.get("id") == item_id:
            return {
                "source_type": "mechanism_library",
                "title": it["title"],
                "locator": "mechanism_library/index.json#items[id=" + str(it["id"]) + "]",
                "evidence_level": "mechanism_library",
                "note": "自建图库条目 no=" + str(it.get("no", "")) + "；该条目无逐条一手出处",
            }
    return None
