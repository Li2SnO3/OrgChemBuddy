# -*- coding: utf-8 -*-
"""路线 → 反应机理匹配。

支持：
- 文本/中文名称路线：苯 → 硝基苯 → 苯胺
- SMILES 步骤：Cc1ccccc1>>O=C(O)c1ccccc1
- PDF（文字版）与图片（Windows OCR）先提取文字，再走同一解析
"""
from __future__ import annotations

import os
import re
import subprocess
import time
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent
VENDOR = PROJECT_ROOT / "vendor"
if str(VENDOR) not in sys.path:
    sys.path.insert(0, str(VENDOR))

import llm_client
import match_cache
import mechanism_lib
from chem_resolution import canonicalize_smiles, resolve_identifier

_ARROWS = ["->", "→", "⟶", "—>", "=>", "⇒"]

# ── 最小可信度层（credibility spec v0.1）─────────────────────────────────
CRED_SPEC_VERSION = "0.1"
EVIDENCE_LABELS: Dict[str, str] = {
    "textbook": "教材",
    "mechanism_library": "自建图库",
    "rule": "规则",
    "llm_inference": "模型推测",
    "missing": "暂无来源",
}
_EVIDENCE_RANK = {
    "textbook": 4,
    "mechanism_library": 3,
    "rule": 2,
    "llm_inference": 1,
    "missing": 0,
}
_CRED_REQUIRED_KEYS = (
    "evidence_level", "confidence", "confidence_reason", "sources",
    "unverified_claims", "flags", "limitations",
)
SAFETY_NOTICE = (
    "⚠️ 条件为规则建议或模型生成，仅供学习参考，不是可直接照做的实验 SOP；"
    "须经任课教师审核，并核对教材、试剂安全数据（SDS）与实验室条件后方可安排实验。"
    "系统不预测产率，未做试剂危害筛查。"
)


def _uniq(items: List[Any]) -> List[Any]:
    seen = set()
    out = []
    for x in items:
        if x in seen:
            continue
        seen.add(x)
        out.append(x)
    return out


def _llm_source(title: str, locator: str) -> Dict[str, Any]:
    return {
        "source_type": "llm_inference",
        "title": title,
        "locator": locator,
        "evidence_level": "llm_inference",
    }


def _missing_source(note: str = "no_match") -> Dict[str, Any]:
    return {
        "source_type": "missing",
        "title": "暂无来源",
        "locator": "",
        "evidence_level": "missing",
        "note": note,
    }


def _dedupe_sources(sources: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen = set()
    out = []
    for s in sources:
        if not isinstance(s, dict):
            continue
        key = (s.get("source_type"), s.get("locator"), s.get("title"))
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
    return out


def aggregate_evidence_level(sources: List[Dict[str, Any]]) -> str:
    """§3.2：忽略 missing 后取最弱来源；全部 missing（或没有来源）→ missing。"""
    levels = [
        str(s.get("evidence_level") or "")
        for s in (sources or [])
        if isinstance(s, dict) and s.get("evidence_level") not in (None, "", "missing")
    ]
    if not levels:
        return "missing"
    return min(levels, key=lambda lv: _EVIDENCE_RANK.get(lv, 0))


def _confidence_for(level: str) -> str:
    """v0.1：confidence 只能是定性标签，并与 evidence_level 绑定（不得上调）。"""
    if level == "textbook":
        return "高"
    if level == "mechanism_library":
        return "中"
    if level in ("rule", "llm_inference"):
        return "低"
    return "未评级"


def _make_credibility(
    sources: List[Dict[str, Any]],
    flags: List[str],
    unverified_claims: List[str],
    limitations: List[str],
    confidence_reason: str,
) -> Dict[str, Any]:
    sources = _dedupe_sources(list(sources or []))
    if not sources:
        sources = [_missing_source("not_provided")]
    level = aggregate_evidence_level(sources)
    return {
        "spec_version": CRED_SPEC_VERSION,
        "evidence_level": level,
        "evidence_label": EVIDENCE_LABELS.get(level, ""),
        "confidence": _confidence_for(level),
        "confidence_reason": str(confidence_reason or "").strip() or "由来源等级确定（定性标签，不是概率）。",
        "sources": sources,
        "unverified_claims": _uniq([str(x) for x in (unverified_claims or []) if str(x).strip()]),
        "flags": _uniq([str(x) for x in (flags or []) if str(x).strip()]),
        "limitations": _uniq([str(x) for x in (limitations or []) if str(x).strip()])
        or ["来源等级与未验证项以响应字段为准；本结果不构成实验方案。"],
    }


def _has_valid_credibility(result: Any) -> bool:
    """缓存命中前的合法性检查：旧缓存（无 credibility）必须当作未命中重算。"""
    if not isinstance(result, dict):
        return False
    cred = result.get("credibility")
    if not isinstance(cred, dict):
        return False
    if any(k not in cred for k in _CRED_REQUIRED_KEYS):
        return False
    if cred.get("confidence") not in ("高", "中", "低", "未评级"):
        return False
    if not isinstance(cred.get("sources"), list) or not cred.get("sources"):
        return False
    if not isinstance(cred.get("limitations"), list) or not cred.get("limitations"):
        return False
    if not isinstance(cred.get("evidence_level"), str) or not cred.get("evidence_level"):
        return False
    return True


def _format_mech(it: Dict[str, Any], match_source: Optional[str] = None) -> Dict[str, Any]:
    """把检索条目规范成 mechanisms[]：

    - LLM 自选：score=None、confidence="未复核"、match_source="llm_selected"；
    - 本地规则：沿用旧规则分档（高/中/参考），match_source 为 local_rule / local_fallback。
    """
    ms = match_source or it.get("match_source") or "local_rule"
    if ms == "llm_selected":
        return {
            "id": it["id"], "title": it["title"], "url": it["url"],
            "group": it.get("group", ""),
            "score": None, "confidence": "未复核",
            "match_source": "llm_selected",
        }
    score = int(it.get("score") or 0)
    if _is_generic_mechanism(it):
        conf = "参考"
    elif score >= 20:
        conf = "高"
    elif score >= 10:
        conf = "中"
    else:
        conf = "参考"
    return {
        "id": it["id"], "title": it["title"], "url": it["url"],
        "group": it.get("group", ""), "score": score, "confidence": conf,
        "match_source": ms,
    }


def _prepare_step_items(items: List[Dict[str, Any]], rtype: str) -> List[Dict[str, Any]]:
    """与旧逻辑一致的三道过滤：试剂制备图 → 通用机理让位 → 反应类型硬过滤。"""
    if len(items) == 1 and items[0].get("structure_match"):
        return items
    named = mechanism_lib.named_card(rtype)
    if named and any(it["id"] == named for it in items):
        return [it for it in items if it["id"] == named]
    items = [it for it in (items or []) if not _is_reagent_prep(it, rtype)]
    specific = [it for it in items if not _is_generic_mechanism(it)]
    if specific:
        items = specific
    return _guard_mechanisms(rtype, items)


_ALDEHYDE_SAFE_ALCOHOL_OXIDATION = {
    "pcc-氧化-氯铬酸吡啶盐",
    "dess-martin-氧化-dmp",
    "swern-氧化-dmso-草酰氯",
}


def _is_aldehyde_smiles(smiles: str) -> bool:
    try:
        from fg_fingerprint import fingerprint
        return "aldehyde" in set(fingerprint(smiles or ""))
    except Exception:
        return False


def _aldehyde_safe_mechs(mechs: List[Dict[str, Any]], target_smiles: str,
                         expanded_smiles: str, rtype: str) -> Tuple[List[Dict[str, Any]], bool]:
    """伯醇→醛不能用 Jones 卡冒充“停在醛”；没有 PCC/DMP 时改为本地安全候选。"""
    if "醇氧化" not in str(rtype or "") or not _is_aldehyde_smiles(target_smiles or ""):
        return mechs, False
    safe = [m for m in (mechs or []) if m.get("id") in _ALDEHYDE_SAFE_ALCOHOL_OXIDATION]
    if safe:
        return safe, False
    fb = mechanism_lib.match_step({
        "target_smiles": target_smiles or "",
        "expanded_smiles": expanded_smiles or "",
        "reaction_type": rtype or "",
    }, limit=4)
    fb_safe = [it for it in _prepare_step_items(fb, rtype)
               if it.get("id") in _ALDEHYDE_SAFE_ALCOHOL_OXIDATION][:2]
    if not fb_safe:
        return [], False
    return [_format_mech(it, "local_fallback") for it in fb_safe], True


def _step_mechanisms(step: Dict[str, Any], ids: Optional[List[str]]) -> Tuple[List[Dict[str, Any]], str]:
    """两个入口使用相同的选卡、回退和来源标记。None 表示纯本地匹配。"""
    rtype = step["reaction_type"]
    if isinstance(ids, str):
        ids = ids.replace("，", ",").split(",")
    selected = _prepare_step_items(mechanism_lib.by_ids(ids or []), rtype)
    items = mechanism_lib.match_step(step, limit=4, selected=selected)
    items = _prepare_step_items(items, rtype)
    mechs = []
    for item in items[:2]:
        source = item.get("match_source")
        if ids is not None and source != "llm_selected":
            source = "local_fallback"
        mechs.append(_format_mech(item, source))

    target = step["target_smiles"]
    substrate = step["expanded_smiles"]
    context = " ".join([rtype, *step["mechanism_keywords"], str(step["reaction_condition"])]).lower()
    if _is_aldehyde_smiles(target) and "jones" in context:
        from fg_fingerprint import fingerprint
        if "primary_alcohol" in fingerprint(substrate):
            warning = "Jones 氧化中伯醇生成的醛通常会继续氧化，请核对醛是中间体还是目标产物。"
            if "中间体" not in context:
                return [], warning
            return [m for m in mechs if m["id"] == "alcohol_oxidation"], warning

    mechs, _ = _aldehyde_safe_mechs(mechs, target, substrate, rtype)
    if any(m["id"] == "epoxidation_hydrolysis" for m in mechs):
        from fg_fingerprint import fingerprint
        if "epoxide" in fingerprint(target):
            return mechs, "本步产物为环氧化物，仅参考图中环氧化阶段，后续水解另列。"
    return mechs, ""


def _norm(text: str) -> str:
    t = text or ""
    for a in _ARROWS:
        t = t.replace(a, "→")
    t = t.replace("\r", "\n")
    return t


def _clean_token(tok: str) -> str:
    tok = tok.strip().strip("。；;，,、 ")
    tok = re.sub(r"^(第?\s*\d+\s*[步.、)）:：-]*)", "", tok).strip()
    return tok


def split_steps(text: str) -> List[Tuple[str, str]]:
    t = _norm(text)
    # 复制按钮用两个空格分隔步骤；上传/粘贴时也可能出现多个空格。
    # 先按“换行或 2+ 空格”切成一节一节，避免把 A→B 的 B 和下一节 A 错配成一步。
    chunks = [x.strip() for x in re.split(r"\n+| {2,}", t) if x.strip()]
    steps: List[Tuple[str, str]] = []

    for chunk in chunks:
        if ">>" in chunk:
            parts = chunk.split(">>")
        elif "→" in chunk:
            parts = chunk.split("→")
        else:
            continue
        parts = [_clean_token(p) for p in parts if _clean_token(p)]
        for a, b in zip(parts, parts[1:]):
            steps.append((a, b))

    if steps:
        return steps

    # 没有换行/箭头分隔时，尝试整段按箭头拆
    parts = [_clean_token(p) for p in t.split("→") if _clean_token(p)]
    return list(zip(parts, parts[1:]))


def _infer_type(sub_smiles: str, prod_smiles: str) -> str:
    try:
        from fg_fingerprint import fingerprint
    except Exception:
        return ""
    r = set(fingerprint(sub_smiles))
    p = set(fingerprint(prod_smiles))
    # 格氏试剂制备：产物含 Mg（底物里通常也含 Mg 单质）
    if "Mg" in prod_smiles:
        return "格氏试剂制备"
    # Hofmann 消除：季铵底物 + 产物烯烃
    if "alkene" in p:
        try:
            from rdkit import Chem
            _m = Chem.MolFromSmiles(sub_smiles)
            _patt = Chem.MolFromSmarts("[N+;D4]")
            if _m is not None and _patt is not None and _m.HasSubstructMatch(_patt):
                return "Hofmann消除"
        except Exception:
            pass
    # Perkin/缩合：底物同时有醛和酸酐，产物是 α,β-不饱和酸/羧酸
    if "aldehyde" in r and "acid_anhydride" in r:
        return "Perkin缩合（羟醛缩合脱水）"
    # 酸酐参与的酰化/缩合，不要误判成“醛氧化”
    if "acid_anhydride" in r and "carboxylic_acid" in p:
        return "缩合反应"
    if "nitro" in p and "nitro" not in r:
        return "芳香硝化"
    if "nitro" in r and ({"primary_amine", "aniline"} & p):
        return "硝基还原"
    if ("primary_alcohol" in r or "secondary_alcohol" in r) and (
        "ketone" in p or "aldehyde" in p
    ):
        return "醇氧化"
    if "alkene" in r and "epoxide" in p and "epoxide" not in r:
        return "烯烃环氧化"
    if "alkene" in r and "alkene" not in p:
        if {"aldehyde", "ketone"} & p:
            return "臭氧解/氧化裂解"
        if "carboxylic_acid" in p:
            return "烯烃氧化裂解"
        return "烯烃加成/还原"
    if "alkene" in p and "alkene" not in r and ({"aldehyde", "ketone"} & r):
        # 活泼亚甲基（1,3-二羰基） + 醛/酮 → Knoevenagel
        try:
            from rdkit import Chem
            _m = Chem.MolFromSmiles(sub_smiles)
            _patt = Chem.MolFromSmarts("[CX4;H2]([CX3](=O))[CX3](=O)")
            if _m is not None and _patt is not None and _m.HasSubstructMatch(_patt):
                return "Knoevenagel缩合"
        except Exception:
            pass
        return "缩合反应"
    if not r and ({"alkyl_halide_primary", "alkyl_halide_secondary", "alkyl_halide_tertiary"} & p):
        return "烷烃自由基卤代"
    if "aldehyde" in r and "carboxylic_acid" in p:
        return "醛氧化"
    if "carboxylic_acid" in p and "carboxylic_acid" not in r:
        return "氧化（生成羧酸）"
    if "carboxylic_acid" in r and "ester" in p:
        return "酯化"
    if "ester" in r and "carboxylic_acid" in p:
        return "酯水解"
    if ({"alkyl_halide_primary", "alkyl_halide_secondary"} & r) and (
        "primary_alcohol" in p or "secondary_alcohol" in p
    ):
        return "卤代烃水解"
    if "alkene" in r and "alkene" not in p and ({"aldehyde", "ketone"} & p):
        return "臭氧解/氧化裂解"
    if "alkene" in r and "alkene" not in p and "carboxylic_acid" in p:
        return "氧化裂解"
    if "alkene" in r and "alkene" not in p:
        return "烯烃加成/还原"
    if "alkene" in p and "alkene" not in r:
        return "消除"
    if "ketone" in p and {"secondary_alcohol"} & r:
        return "醇氧化"
    return ""


def _parse_model() -> Optional[str]:
    try:
        from config_store import get_llm_settings

        cfg = get_llm_settings()
        base = (cfg.get("base_url") or "").lower()
        model = (cfg.get("model") or "").lower()
        if "deepseek" in base or "deepseek" in model:
            return os.environ.get("ORGCHEMBUDDY_MATCH_MODEL", "deepseek-chat")
    except Exception:
        pass
    return None


def _llm_parse(route_text: str) -> List[Dict[str, Any]]:
    prompt = (
        "把下面这条有机合成路线拆成步骤。每步给出底物、产物的中文名和 SMILES，"
        "以及反应类型。只输出 JSON："
        '{"steps":[{"substrate_name":"","product_name":"","substrate_smiles":"",'
        '"product_smiles":"","reaction_type":"","mechanism_keywords":["SN2","亲核取代"],'
        '"mechanism_ids":[]}]}'
        "\n每步给 3-6 个中文机理关键词，保留原题明确给出的酸碱条件、试剂名及中间体信息，未知条件不要补猜。再从下面的机理库目录中选 0-2 个 id 填入 mechanism_ids；"
        "没有真正对应的条目就留空数组，绝对不要硬选。\n"
        "机理库目录（id｜标题｜类别｜关键词）：\n" + mechanism_lib.catalog() + "\n"
        "解析规则：\n"
        "1. 如果写成「以 A 和 B 为原料，合成 C」，这是**一步**：substrate_smiles 必须包含 A 和 B 两个组分，"
        "不能只保留 A，也不能把它拆成多条路线。\n"
        "2. 不要在没有卤代烃/有机金属/钯催化证据时，把普通加成或缩合标成 Heck/偶联反应。\n"
        "3. 不确定反应类型时，reaction_type 留空，不要猜。\n\n"
        "路线：" + route_text
    )
    data = llm_client.chat_json(
        "你是严谨的有机化学路线解析器，只输出合法 JSON。",
        prompt, timeout=120, model=_parse_model(),
    )
    steps = data.get("steps") or []
    return [s for s in steps if isinstance(s, dict)]


def _analyze_route_uncached(route_text: str) -> Dict[str, Any]:
    raw_steps = split_steps(route_text)
    if not raw_steps:
        # 可能是一段自然语言描述，直接交给大模型拆
        try:
            parsed = _llm_parse(route_text)
        except Exception as exc:
            return {"ok": False, "error": f"无法识别路线：{exc}"}
        return _match_parsed(parsed, llm_parsed=True)

    # 先尝试本地解析（SMILES 或本地名称库）
    resolved: List[Dict[str, Any]] = []
    unresolved = []
    def _resolve(tok: str):
        # 中文名不走 PubChem（每个会卡约 5 秒），直接交给大模型
        if re.search(r"[\u4e00-\u9fff]", tok):
            return None
        s, _ = resolve_identifier(tok)
        return s

    for a, b in raw_steps:
        sa = _resolve(a)
        sb = _resolve(b)
        if sa is None or sb is None:
            unresolved.append((a, b))
        resolved.append({"a": a, "b": b, "sa": sa, "sb": sb})

    if unresolved:
        try:
            parsed = _llm_parse(route_text)
        except Exception as exc:
            names = "、".join(f"{a}→{b}" for a, b in unresolved)
            return {"ok": False, "error": f"这些名称无法解析成结构：{names}（{exc}）"}
        return _match_parsed(parsed, llm_parsed=True)

    parsed = []
    for item in resolved:
        parsed.append({
            "substrate_name": item["a"],
            "product_name": item["b"],
            "substrate_smiles": item["sa"],
            "product_smiles": item["sb"],
            "reaction_type": _infer_type(item["sa"], item["sb"]),
        })
    return _match_parsed(parsed)


def _is_reagent_prep(item: Dict[str, Any], reaction_type: str) -> bool:
    """排除“酸酐的制备”这类试剂制备图：它们不是路线步骤本身的机理。"""
    title = str(item.get("title") or "")
    if "制备" not in title or item.get("id") in {"epoxide_preparation", "carboxylic_acid_preparation"}:
        return False
    rtype = (reaction_type or "").lower()
    return not any(w in rtype for w in ("制备", "合成酸酐", "酰卤化", "成酐"))


def _is_generic_mechanism(item: Dict[str, Any]) -> bool:
    title = str(item.get("title") or "")
    return "通用" in title or "通式" in title


# 反应类型 → 允许的机理关键词；只做“防张冠李戴”的硬过滤，
# 命中后仍由 mechanism_lib 的分数和置信度排序。
_MECH_GUARDS = [
    (("perkin", "羟醛", "aldol"), ("aldol", "羟醛", "perkin")),
    (("knoevenagel", "脑文格"), ("knoevenagel", "脑文格")),
    (("缩合",), ("aldol", "羟醛", "claisen", "knoevenagel", "缩合")),
    (("heck", "钯催化", "交叉偶联", "羧化", "羰基化"), ("heck",)),
    (("臭氧", "臭氧解", "氧化裂解"), ("臭氧", "ozonolysis", "氧化裂解")),
    (("烷烃卤代", "自由基卤代", "自由基取代", "chlorination", "bromination"),
     ("烷烃", "自由基", "卤代", "chlorination", "bromination")),
    (("格氏试剂制备", "grignard制备"), ("制备", "preparation")),
    (("hofmann消除", "霍夫曼消除", "季铵碱"), ("消除", "elimination")),
    (("hofmann降级", "霍夫曼降级", "hofmann重排"), ("降级", "degradation", "重排")),
    (("hofmann", "霍夫曼"), ("hofmann", "霍夫曼")),
    (("michael", "迈克尔"), ("michael", "迈克尔")),
    (("硝化", "nitration", "亲电芳香", "eas"), ("硝化", "nitration", "eas", "亲电芳香")),
    (("还原", "reduction", "hydrogenation", "加氢"), ("还原", "reduction", "加氢", "hydrogenation")),
    (("氧化", "oxidation"), ("氧化", "oxidation")),
    (("酯化", "esterification"), ("酯化", "esterification")),
    (("脱水", "dehydration", "消除", "elimination"), ("消除", "elimination", "脱水")),
    (("取代", "substitution", "sn1", "sn2"), ("取代", "substitution", "sn1", "sn2")),
]


def _guard_mechanisms(reaction_type: str, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rtype = (reaction_type or "").lower()
    # 专属卡的标题常省略 SN2、加氢等上位反应名。
    if "环氧" in rtype and "开环" in rtype:
        return [it for it in items if it["id"] in {"epoxide_acid_opening", "epoxide_base_opening"}]
    if "烯烃氧化裂解" in rtype and "臭氧" not in rtype:
        return [it for it in items if it["id"] == "kmno4_oxidative_cleavage"]
    if rtype in {"苯加氢", "芳环加氢", "苯环加氢"}:
        return [it for it in items if it["id"] == "benzene_addition_oxidation"]
    if "williamson" in rtype or "威廉" in rtype:
        return [it for it in items if it["id"] == "williamson_ether_synthesis"]
    if "sn2" in rtype and any(it["id"] == "williamson_ether_synthesis" for it in items):
        return [it for it in items if it["id"] == "williamson_ether_synthesis"]
    for triggers, allowed in _MECH_GUARDS:
        if not any(t in rtype for t in triggers):
            continue
        kept = [
            it for it in items
            if any(a in (str(it.get("title") or "") + " " + str(it.get("id") or "")).lower() for a in allowed)
        ]
        # 有匹配规则时，不再返回明显不属于该反应类型的图
        return kept
    return items


def _match_credibility(
    steps: List[Dict[str, Any]],
    llm_parsed: bool = False,
    smiles_parse_failed: int = 0,
) -> Dict[str, Any]:
    """match-route 响应的 credibility block（spec §5.2–§5.4）。"""
    sources: List[Dict[str, Any]] = []
    flags: List[str] = []
    claims: List[str] = []
    limitations: List[str] = []

    total = len(steps)
    matched_steps = [s for s in steps if s.get("mechanisms")]
    matched = len(matched_steps)
    all_mechs = [m for s in steps for m in (s.get("mechanisms") or [])]
    llm_selected = [m for m in all_mechs if m.get("match_source") == "llm_selected"]
    fallback_mechs = [m for m in all_mechs if m.get("match_source") == "local_fallback"]
    local_mechs = [m for m in all_mechs if m.get("match_source") != "llm_selected"]
    library_ids: List[str] = []
    for m in all_mechs:
        mid = m.get("id")
        if mid and mid not in library_ids:
            library_ids.append(mid)

    if llm_parsed:
        sources.append(_llm_source("AI 路线解析（LLM）", "llm:_llm_parse"))
    if llm_selected:
        sources.append(_llm_source(
            "AI 自选机理（LLM 从图库目录挑选 id）",
            "llm:_ai_mechanism_analysis.mechanism_ids",
        ))
    for mid in library_ids:
        src = mechanism_lib.index_source(mid)
        if src:
            sources.append(src)
    has_missing = matched < total
    if has_missing:
        sources.append(_missing_source("no_match"))
    if not sources:
        sources.append(_missing_source("no_match"))

    # flags（§5.2）
    if llm_parsed:
        flags += ["llm_parsed_route", "smiles_unverified"]
    if llm_selected:
        flags.append("llm_selected_mechanism")
    weak = False
    for m in all_mechs:
        if m.get("match_source") == "llm_selected":
            continue
        if m.get("confidence") == "参考" or (
            m.get("score") is not None and int(m.get("score") or 0) < 10
        ):
            weak = True
    if weak:
        flags.append("weak_match")
    if smiles_parse_failed:
        flags.append("smiles_parse_failed")
    if fallback_mechs:
        flags.append("local_fallback")
    if library_ids:
        flags.append("library_no_primary_source")
    if matched == 0:
        flags.append("no_match")
    elif matched < total:
        flags.append("partial_match")
    if has_missing:
        flags.append("no_source")

    # unverified_claims（§7.3）
    if llm_parsed:
        claims.append("步骤名称、SMILES 与反应类型由 AI 解析，未经核对")
    if llm_selected:
        ids = "、".join(str(m.get("id")) for m in llm_selected)
        claims.append("机理图由 AI 自选（id=" + ids + "），未复核")
    if smiles_parse_failed:
        claims.append(
            "有 " + str(smiles_parse_failed) + " 个步骤的 SMILES 无法被 RDKit 解析，已剔除，未纳入匹配"
        )
    if fallback_mechs:
        claims.append("部分步骤 LLM 未选中机理（或选中被过滤），由本地规则回退匹配，未复核")
    if weak:
        claims.append("含弱相关候选（规则分较低，仅供参考，未核实）")
    if matched == 0:
        claims.append("未匹配到机理图，不能据此断定该反应没有机理，也不能断定图库一定未收录。")
    elif matched < total:
        miss = [s for s in steps if not s.get("mechanisms")]
        labels = "、".join(
            "第 " + str(s.get("index")) + " 步（" + str(s.get("reaction_type") or "未标注类型") + "）"
            for s in miss[:4]
        )
        claims.append(labels + "未匹配到可确认的机理图")

    # limitations
    if llm_parsed:
        limitations.append("路线解析结果未核对名称↔结构一致性、原子守恒或步骤衔接。")
    limitations.extend(f"第 {s['index']} 步：{s['mechanism_note']}" for s in steps if s.get("mechanism_note"))
    if library_ids:
        limitations.append(f"自建图库共 {len(mechanism_lib.load_items())} 条且未逐条标注教材出处，证据等级为“自建图库”而非“教材”。")
        limitations.append("匹配由反应类型/关键词/官能团规则评分得出（规则分不是概率），不代表机理已被教材或实验核实。")
    if llm_selected:
        limitations.append("自建图库条目无逐条教材出处；“AI 选中图库条目”不等于教材结论。")
    if matched == 0:
        limitations.append("暂无匹配结果：本次未找到可确认的机理图（可能原因：图库未收录 / 模型未选中 / 本地匹配未命中）。")
        limitations.append(f"自建图库共 {len(mechanism_lib.load_items())} 条且覆盖不均，不代表该反应没有机理。")
        limitations.append("本结果不构成实验方案。")
    elif matched < total:
        limitations.append(
            "部分步骤暂无匹配：" + str(matched) + "/" + str(total) +
            " 步有候选机理图；未匹配原因可能是图库未收录 / 模型未选中 / 本地匹配未命中，这不等于该反应没有机理。"
        )
        limitations.append(f"自建图库共 {len(mechanism_lib.load_items())} 条且未逐条标注教材出处。")
        limitations.append("本结果不构成实验方案，不预测产率。")
    else:
        limitations.append("条件表与实验建议需另行查看 safety_notice；本结果不预测产率。")

    # 定性 confidence_reason（不是概率）
    level = aggregate_evidence_level(sources)
    if level == "missing":
        reason = "本次未匹配到任何可确认的来源，无法评级（不是概率）。"
    elif level == "llm_inference":
        parts = []
        if llm_parsed:
            parts.append("步骤名称/SMILES/反应类型由 LLM 解析")
        if llm_selected:
            parts.append("机理图由 LLM 自选")
        if not parts:
            parts.append("响应含 LLM 生成或选择的内容")
        reason = "、".join(parts) + "，均未经核对；证据等级为“模型推测”，故为定性“低”。"
    else:
        detail = "、".join(
            str(m.get("id")) + "（规则分 " + str(m.get("score")) + "，档位“" + str(m.get("confidence")) + "”）"
            for m in local_mechs[:3]
        )
        if matched < total:
            idxs = "、".join(str(s.get("index")) for s in matched_steps)
            reason = (
                "第 " + idxs + " 步由本地规则匹配到自建图库条目；其余步骤暂无来源；"
                "整体取最弱有效来源“自建图库”，并非全部步骤都有候选。"
            )
        else:
            reason = (
                "本地规则匹配到自建图库条目 " + detail +
                "；无 LLM 参与主要结论，但图库条目未逐条标注教材出处。"
            )

    return _make_credibility(sources, flags, claims, limitations, reason)


def _match_parsed(parsed: List[Dict[str, Any]], llm_parsed: bool = False) -> Dict[str, Any]:
    out: List[Dict[str, Any]] = []
    smiles_parse_failed = 0
    for st in parsed:
        if not isinstance(st, dict):
            continue
        sa_raw = str(st.get("substrate_smiles") or "").strip()
        sb_raw = str(st.get("product_smiles") or "").strip()
        sa = canonicalize_smiles(sa_raw) if sa_raw else None
        sb = canonicalize_smiles(sb_raw) if sb_raw else None
        if not sa or not sb:
            # 非法 SMILES 不能原样当正常步骤输出（audit F03 / AC-12）：剔除并记 flag
            if (sa_raw and not sa) or (sb_raw and not sb):
                smiles_parse_failed += 1
            continue
        rtype = (st.get("reaction_type") or "").strip() or _infer_type(sa, sb)
        raw_kw = st.get("mechanism_keywords") or []
        if isinstance(raw_kw, str):
            kws = [x.strip() for x in raw_kw.replace("，", ",").split(",") if x.strip()]
        else:
            kws = [str(x).strip() for x in raw_kw if str(x).strip()]
        step = {
            "target_smiles": sb,
            "expanded_smiles": sa,
            "reaction_type": rtype,
            "mechanism_keywords": kws,
            "reaction_condition": st.get("conditions") or st.get("reaction_condition") or [],
            "reaction_template": st.get("reaction_template") or "",
        }
        mechs, note = _step_mechanisms(step, st.get("mechanism_ids"))
        out.append({
            "index": len(out) + 1,
            "from": st.get("substrate_name") or sa,
            "to": st.get("product_name") or sb,
            "from_smiles": sa,
            "to_smiles": sb,
            "reaction_type": rtype,
            "keywords": kws,
            "mechanisms": mechs,
            **({"mechanism_note": note} if note else {}),
        })
    if not out:
        err = "没有解析出有效步骤。"
        res: Dict[str, Any] = {"ok": False, "error": err}
        if smiles_parse_failed:
            res["error"] = "没有解析出有效步骤：SMILES 无法被 RDKit 解析。"
            res["flags"] = ["smiles_parse_failed"]
        return res
    return {
        "ok": True,
        "steps": out,
        "credibility": _match_credibility(
            out, llm_parsed=llm_parsed, smiles_parse_failed=smiles_parse_failed
        ),
    }


def _quick_design_credibility(steps: List[Dict[str, Any]]) -> Dict[str, Any]:
    """quick-design 响应的 credibility block（spec §5.2–§5.4 / 示例 3）。"""
    sources: List[Dict[str, Any]] = [
        _llm_source("AI 快速设计（LLM，路线/名称/SMILES）", "llm:quick_design.route_design")
    ]
    flags: List[str] = ["llm_designed_route", "unverified_route", "not_sop", "no_safety_screening"]
    claims: List[str] = [
        "路线步骤、底物/产物名称与 SMILES 由 AI 生成，未经文献或实验核对",
        "反应类型与机理关键词由 AI 判断，未经核对",
    ]
    limitations: List[str] = []
    total = len(steps)
    matched_steps = [s for s in steps if s.get("mechanisms")]
    matched = len(matched_steps)
    all_mechs = [m for s in steps for m in (s.get("mechanisms") or [])]
    llm_selected = [m for m in all_mechs if m.get("match_source") == "llm_selected"]
    fallback_mechs = [m for m in all_mechs if m.get("match_source") == "local_fallback"]
    local_mechs = [m for m in all_mechs if m.get("match_source") != "llm_selected"]

    conditions = [str(s.get("conditions") or "").strip() for s in steps if str(s.get("conditions") or "").strip()]
    if conditions:
        sources.append(_llm_source("AI 条件建议（LLM）", "llm:quick_design.conditions"))
        flags.append("llm_generated_conditions")
        for cond in conditions:
            claims.append("反应条件“" + cond + "”由 AI 给出，未经核对")

    if llm_selected:
        sources.append(_llm_source(
            "AI 自选机理（LLM 从图库目录挑选 id）",
            "llm:_ai_mechanism_analysis.mechanism_ids",
        ))
        flags.append("llm_selected_mechanism")
        for m in llm_selected:
            claims.append("机理图由 AI 从图库目录中自选（id=" + str(m.get("id")) + "），未复核")

    library_ids: List[str] = []
    for m in all_mechs:
        mid = m.get("id")
        if mid and mid not in library_ids:
            library_ids.append(mid)
    for mid in library_ids:
        src = mechanism_lib.index_source(mid)
        if src:
            sources.append(src)
    if library_ids:
        flags.append("library_no_primary_source")

    has_missing = matched < total
    if has_missing:
        sources.append(_missing_source("no_match"))
        flags.append("no_source")
    if any(str(s.get("from_smiles") or "").strip() or str(s.get("to_smiles") or "").strip() for s in steps):
        flags.append("smiles_unverified")
    bad_steps = [s for s in steps if not s.get("drawable")]
    if bad_steps:
        flags.append("smiles_parse_failed")
        for s in bad_steps:
            claims.append(
                "第 " + str(s.get("index")) + " 步的 SMILES 无法被 RDKit 解析或缺失（drawable=false），结构不可绘制"
            )
    if fallback_mechs:
        flags.append("local_fallback")
        claims.append("部分步骤 LLM 未选中机理（或选中被过滤），由本地规则回退匹配，未复核")
    weak = any(
        m.get("confidence") == "参考" or (m.get("score") is not None and int(m.get("score") or 0) < 10)
        for m in local_mechs
    )
    if weak:
        flags.append("weak_match")
        claims.append("含弱相关候选（规则分较低，仅供参考，未核实）")
    if matched == 0:
        flags.append("no_match")
        claims.append("未匹配到机理图，不能据此断定该反应没有机理，也不能断定图库一定未收录。")
    elif matched < total:
        flags.append("partial_match")
        miss = [s for s in steps if not s.get("mechanisms")]
        labels = "、".join(
            "第 " + str(s.get("index")) + " 步（" + str(s.get("reaction_type") or "未标注类型") + "）"
            for s in miss[:4]
        )
        claims.append(labels + "未匹配到可确认的机理图")

    limitations.append(
        "路线仅做了 SMILES 可解析性与可绘制性检查（RDKit）；未做原子守恒、终产物一致性、步骤衔接或可行性验证。"
    )
    limitations.append("名称与 SMILES 的对应关系未核对；SMILES 可解析不代表化学上正确。")
    if library_ids:
        limitations.append("自建图库条目无逐条教材出处；“AI 选中图库条目”不等于教材结论。")
    limitations.extend(f"第 {s['index']} 步：{s['mechanism_note']}" for s in steps if s.get("mechanism_note"))
    if bad_steps:
        limitations.append("部分步骤的 SMILES 不可解析或缺失（drawable=false），不能据此绘制结构。")
    if matched == 0:
        limitations.append("暂无匹配结果：本次未找到可确认的机理图（可能原因：图库未收录 / 模型未选中 / 本地匹配未命中）。")
    elif matched < total:
        limitations.append("部分步骤暂无匹配：" + str(matched) + "/" + str(total) + " 步有候选机理图；其余步骤暂无来源。")
    limitations.append("未预测产率；未做试剂危害筛查；不构成实验操作方案。")

    reason = "路线、SMILES、反应类型、条件与机理选图均含 LLM 输出且未核对，证据等级为“模型推测”，故为定性“低”。"
    return _make_credibility(sources, flags, claims, limitations, reason)


def conditions_credibility(input_conditions: Optional[List[str]] = None) -> Dict[str, Any]:
    """conditions / lab-manual 等「规则条件表」响应的 credibility（spec 示例 4 / 7）。"""
    texts = [str(x).strip() for x in (input_conditions or []) if str(x).strip()]
    sources = [{
        "source_type": "rule",
        "title": "条件表规则模板（_profile_for / _PROFILE_REAGENTS）",
        "locator": "retro-agent/experiment_design.py#_profile_for",
        "evidence_level": "rule",
        "note": "优先取选中机理卡的 condition_profile；未绑定则回退 reaction_type/family 子串规则；具体来源见响应行 condition_source",
    }]
    claims = [
        "试剂、溶剂、温度、时间、后处理与表征为经验模板建议值，或从输入文本启发式解析，未经实验验证",
        "未绑定 condition_profile 的步骤会回退为反应类型规则/通用占位，不代表该步真实条件",
    ]
    flags = ["rule_only", "not_sop", "no_safety_screening"]
    if texts:
        flags.append("input_conditions_unverified")
        sample = texts[0][:60]
        claims.insert(0, "输入步骤中的 conditions 文本（如“" + sample + "”）由上游提供，可能来自模型或用户，未经核对")
        reason = "条件表优先按选中机理卡的 condition_profile 取模板，未绑定则按反应类型规则回退；其中 conditions 文本可能来自模型/用户，均未核对，故为定性“低”。"
    else:
        reason = "条件表优先按选中机理卡的 condition_profile 取模板，未绑定则回退反应类型规则；均属规则建议而非文献/实验值，故为定性“低”。"
    limitations = [
        "条件模板来自人工整理的规则表；机理卡绑定也是启发式，不是从该路线或文献推导，可能错配。",
        "textbook_ref / local_textbook_ref 只是章节级指引（页码待核对），不是已核实的教材出处；未生成 textbook 来源。",
        "未给出试剂用量/浓度/当量；未做试剂危害筛查；不预测产率；不构成实验操作方案。",
    ]
    return _make_credibility(sources, flags, claims, limitations, reason)


def _followup_credibility() -> Dict[str, Any]:
    """answer_follow_up 成功响应的 credibility（spec 示例 8，SHOULD）。"""
    return _make_credibility(
        [_llm_source("AI 追问回答（LLM）", "llm:answer_follow_up")],
        ["llm_generated_answer"],
        [
            "回答内容由 AI 生成，可能不准确或遗漏，请以教材与教师讲解为准",
            "回答未引用具体教材页码或机理图条目正文",
        ],
        ["仅基于当前路线步骤与机理图标题生成，未检索教材原文；不能作为有出处的教材结论引用。"],
        "追问回答由 LLM 基于当前步骤与机理图标题生成，无逐条出处引用，故为定性“低”。",
    )


def add_llm_route_source(
    result: Dict[str, Any],
    title: str = "AI 路线补全（LLM）",
    locator: str = "llm:complete_route",
) -> Dict[str, Any]:
    """/api/route/complete：当路线来自 LLM 补全时，补 llm_inference 来源并重算证据等级（SHOULD）。"""
    cred = result.get("credibility")
    if not isinstance(result, dict) or not isinstance(cred, dict):
        return result
    sources = list(cred.get("sources") or [])
    if not any(s.get("locator") == locator for s in sources):
        sources.insert(0, _llm_source(title, locator))
    claims = list(cred.get("unverified_claims") or [])
    claim = "路线补全结果由 LLM 生成或改写，步骤名称、SMILES 与反应类型未经核对"
    if claim not in claims:
        claims.insert(0, claim)
    flags = list(cred.get("flags") or [])
    for f in ("unverified_route", "smiles_unverified"):
        if f not in flags:
            flags.append(f)
    limitations = list(cred.get("limitations") or [])
    lim = "补全路线未核对名称↔结构一致性、原子守恒、步骤衔接与终产物。"
    if lim not in limitations:
        limitations.insert(0, lim)
    out = dict(result)
    out["credibility"] = _make_credibility(
        sources, flags, claims, limitations,
        "路线补全含 LLM 输出，步骤与选图未经核对；证据等级为“模型推测”，故为定性“低”。",
    )
    return out


def extract_pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except Exception as exc:
        raise RuntimeError("缺少 PDF 解析库") from exc
    reader = PdfReader(str(path))
    chunks = []
    for page in reader.pages[:10]:
        try:
            chunks.append(page.extract_text() or "")
        except Exception:
            continue
    return "\n".join(chunks)


def extract_image_text(path: Path) -> str:
    script = PROJECT_ROOT / "ocr.ps1"
    if not script.exists():
        raise RuntimeError("缺少 OCR 脚本 ocr.ps1")
    proc = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
         "-File", str(script), "-Path", str(path)],
        capture_output=True, timeout=60,
    )
    def _decode(raw):
        raw = raw or b""
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw.decode("gbk", "ignore")

    out = _decode(proc.stdout)
    err = _decode(proc.stderr)
    if proc.returncode != 0:
        raise RuntimeError((err or "OCR 失败").strip()[:300])
    text = out.strip()
    if not text:
        raise RuntimeError("OCR 未返回文字：" + err[:200])
    # OCR 常把箭头识别成“一”，并把汉字拆开
    import re as _re
    text = _re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text)
    if "→" not in text and text.count("一") >= 2:
        text = text.replace("一", "→")
    return text


def analyze_route(route_text: str) -> Dict[str, Any]:
    """带缓存的入口：同一条路线第二次直接返回。"""
    started = time.time()
    cached = match_cache.get(route_text)
    # 旧缓存没有 credibility / 不合法 → 当作未命中重算（spec §5.5 / AC-27）
    if cached is not None and _has_valid_credibility(cached):
        out = dict(cached)
        out["cached"] = True
        out["elapsed_ms"] = int((time.time() - started) * 1000)
        return out
    result = _analyze_route_uncached(route_text)
    result["cached"] = False
    result["elapsed_ms"] = int((time.time() - started) * 1000)
    if result.get("ok"):
        match_cache.put(route_text, result)
    return result


def answer_follow_up(
    question: str,
    route_text: str = "",
    steps: Optional[List[Dict[str, Any]]] = None,
    history: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """基于上一次路线结果回答追问，保持多轮上下文。"""
    steps = steps or []
    lines = [f"当前路线：{route_text or '（未提供）'}"]
    for i, s in enumerate(steps, 1):
        mechs = "、".join(
            str(m.get("title") or "") for m in (s.get("mechanisms") or []) if m.get("title")
        )
        lines.append(
            f"第{i}步：{s.get('from','')} → {s.get('to','')}；"
            f"反应类型：{s.get('reaction_type','')}；"
            f"机理关键词：{'、'.join(s.get('keywords') or [])}；"
            f"已匹配机理图：{mechs or '无'}"
        )
    hist_lines = []
    for h in (history or [])[-6:]:
        role = "用户" if h.get("role") == "user" else "助手"
        hist_lines.append(f"{role}：{str(h.get('content') or '')[:400]}")
    prompt = "\n".join(lines)
    if hist_lines:
        prompt += "\n\n之前的追问：\n" + "\n".join(hist_lines)
    prompt += f"\n\n用户这次的问题：{question}"

    try:
        answer = llm_client.chat(
            "你是有机化学机理助教。只根据给出的路线和步骤回答，"
            "不要编造不存在的步骤；需要解释机理时按电子转移/中间体讲清楚；"
            "回答用中文，简洁分点。",
            prompt,
            temperature=0.2,
            timeout=120,
            model=_parse_model(),
        )
        return {
            "ok": True,
            "answer": (answer or "").strip(),
            "credibility": _followup_credibility(),
        }
    except Exception as exc:
        return {"ok": False, "error": f"追问失败：{exc}"}


def _ai_mechanism_analysis(steps: List[Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
    """第二步 AI：只看路线，逐步分析反应机理并提炼检索关键词。"""
    lines = []
    for s in steps:
        lines.append(
            f"第{s['index']}步：{s['from']} → {s['to']}；"
            f"SMILES：{s.get('from_smiles') or '（无）'} → {s.get('to_smiles') or '（无）'}；"
            f"条件：{s.get('conditions') or '（未给）'}；设计时标注：{s.get('reaction_type') or '（无）'}"
        )
    prompt = (
        "下面是一条已经设计好的合成路线。请逐步判断每一步的真实反应机理，"
        "给出 3-6 个具体关键词（机理名/中间体/关键电子转移），保留步骤中的酸碱条件与试剂名，"
        "然后从机理库目录中选出真正对应的 0-2 个 id。"
        "没有对应条目就必须留空数组，绝对不要硬选相近的图。只输出 JSON：\n"
        '{"steps":[{"index":1,"reaction_type":"硝化","mechanism_keywords":["亲电芳香取代","硝鎓离子"],"mechanism_ids":[]}]}\n'
        "机理库目录（id｜标题｜类别｜关键词）：\n" + mechanism_lib.catalog() + "\n\n"
        + "\n".join(lines)
    )
    try:
        data = llm_client.chat_json(
            "你是反应机理专家，只输出合法 JSON。", prompt,
            model=_parse_model(), timeout=120,
        )
        out: Dict[int, Dict[str, Any]] = {}
        for item in data.get("steps") or []:
            try:
                idx = int(item.get("index"))
            except Exception:
                continue
            kws = item.get("mechanism_keywords") or []
            if isinstance(kws, str):
                kws = [x.strip() for x in kws.replace("，", ",").split(",") if x.strip()]
            ids = item.get("mechanism_ids") or []
            if isinstance(ids, str):
                ids = [x.strip() for x in ids.replace("，", ",").split(",") if x.strip()]
            out[idx] = {
                "reaction_type": str(item.get("reaction_type") or "").strip(),
                "mechanism_keywords": [str(x).strip() for x in kws if str(x).strip()],
                "mechanism_ids": [str(x).strip() for x in ids if str(x).strip()],
            }
        return out
    except Exception:
        return {}


def quick_design(text: str) -> Dict[str, Any]:
    """快速设计：AI 设计路线 → 画图校验 → AI 分析机理关键词 → 机理库检索。"""
    text = (text or "").strip()
    if not text:
        return {"ok": False, "error": "请先输入目标或起点+目标。"}

    try:
        cached = match_cache.get("quick-design||" + text)
        # 旧缓存没有 credibility / safety_notice → 当作未命中重算（spec §5.5 / AC-27）
        if (
            cached is not None
            and _has_valid_credibility(cached)
            and str(cached.get("safety_notice") or "").strip()
        ):
            out = dict(cached)
            out["cached"] = True
            return out
    except Exception:
        pass

    design_prompt = f"""你是有机合成化学家，像正常对话一样根据用户请求直接设计一条合成路线。
用户请求：{text}

要求：
- 最多 6 步，从可获得的原料到目标产物；
- 每步给出底物、产物的中文名和 SMILES；
- SMILES 必须尽量正确；确实给不出合法 SMILES 时留空，但名称必须填写；
- 给出反应条件，并标注你设计时认为的反应类型；
- 只输出 JSON。

JSON 格式：
{{"steps":[
  {{"from":"苯","to":"硝基苯","from_smiles":"c1ccccc1","to_smiles":"O=[N+]([O-])c1ccccc1",
    "conditions":"浓HNO3/浓H2SO4，0-5℃","reaction_type":"硝化"}}
]}}"""

    try:
        data = llm_client.chat_json(
            "你只输出合法 JSON，不要解释。", design_prompt,
            model=_parse_model(), timeout=150,
        )
    except Exception as exc:
        return {"ok": False, "error": f"AI 路线设计失败：{exc}"}

    raw_steps = data.get("steps") or []
    if not isinstance(raw_steps, list) or not raw_steps:
        return {"ok": False, "error": "AI 没有返回有效步骤，请换一种描述。"}

    drafts = []
    for i, s in enumerate(raw_steps[:8], 1):
        if not isinstance(s, dict):
            continue
        frm = str(s.get("from") or "").strip()
        to = str(s.get("to") or "").strip()
        raw_fs = str(s.get("from_smiles") or "").strip()
        raw_ts = str(s.get("to_smiles") or "").strip()
        canon_fs = canonicalize_smiles(raw_fs) if raw_fs else None
        canon_ts = canonicalize_smiles(raw_ts) if raw_ts else None
        # 非法 SMILES 保留原串供展示，但 drawable=False；不再把它当可绘制结构（audit F03）
        fs = canon_fs or raw_fs
        ts = canon_ts or raw_ts
        if not frm and canon_fs:
            frm = canon_fs
        if not to and canon_ts:
            to = canon_ts
        if not frm or not to:
            continue
        drawable = bool(canon_fs and canon_ts)
        drafts.append({
            "index": i, "from": frm, "to": to,
            "from_smiles": fs, "to_smiles": ts, "drawable": drawable,
            "reaction_type": str(s.get("reaction_type") or "").strip(),
            "conditions": str(s.get("conditions") or ""),
        })

    if not drafts:
        return {"ok": False, "error": "AI 返回的步骤缺少结构或名称。"}

    # 第二步 AI：逐步分析机理、提炼关键词
    analysis = _ai_mechanism_analysis(drafts)

    out_steps = []
    for d in drafts:
        info = analysis.get(d["index"], {})
        kws = info.get("mechanism_keywords") or []
        rtype = info.get("reaction_type") or d["reaction_type"]
        if not rtype and d["drawable"]:
            rtype = _infer_type(d["from_smiles"], d["to_smiles"])
        mechs, note = _step_mechanisms({
            "target_smiles": d["to_smiles"] if d["drawable"] else "",
            "expanded_smiles": d["from_smiles"] if d["drawable"] else "",
            "reaction_type": rtype,
            "mechanism_keywords": kws,
            "reaction_condition": d["conditions"],
        }, info.get("mechanism_ids") or [])
        out_steps.append({
            "index": d["index"], "from": d["from"], "to": d["to"],
            "from_smiles": d["from_smiles"], "to_smiles": d["to_smiles"],
            "drawable": d["drawable"],
            "reaction_type": rtype,
            "conditions": d["conditions"],
            "keywords": kws,
            "mechanisms": mechs,
            **({"mechanism_note": note} if note else {}),
        })

    route_text = "\n".join(f"{s['from']} → {s['to']}" for s in out_steps)
    result = {
        "ok": True, "steps": out_steps, "route_text": route_text,
        "source": "AI 快速设计", "cached": False,
        "safety_notice": SAFETY_NOTICE,
        "credibility": _quick_design_credibility(out_steps),
    }
    try:
        match_cache.put("quick-design||" + text, {**result, "cached": False})
    except Exception:
        pass
    return result
