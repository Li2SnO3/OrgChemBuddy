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
        "\n每步给 3-6 个中文机理关键词。再从下面的机理库目录中选 0-2 个 id 填入 mechanism_ids；"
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
        return _match_parsed(parsed)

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
        return _match_parsed(parsed)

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
    if "制备" not in title:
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
    # 非臭氧的烯烃氧化裂解（如 KMnO4/HNO3 到二羧酸）没有对应机理图，
    # 不能拿臭氧解图硬配。
    if "烯烃氧化裂解" in rtype and "臭氧" not in rtype:
        return []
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


def _match_parsed(parsed: List[Dict[str, Any]]) -> Dict[str, Any]:
    out = []
    for idx, st in enumerate(parsed, 1):
        sa = canonicalize_smiles(st.get("substrate_smiles") or "") or st.get("substrate_smiles") or ""
        sb = canonicalize_smiles(st.get("product_smiles") or "") or st.get("product_smiles") or ""
        if not sa or not sb:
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
            "reaction_condition": [],
            "reaction_template": "",
        }
        if "mechanism_ids" in st:
            items = mechanism_lib.by_ids(st.get("mechanism_ids") or [])
        else:
            items = mechanism_lib.match_step(step, limit=4)
        # 1) 试剂制备图不是路线步骤本身，先剔除
        items = [it for it in items if not _is_reagent_prep(it, rtype)]
        # 2) 有具体机理时，不再把“通用机理”放在前面
        specific = [it for it in items if not _is_generic_mechanism(it)]
        if specific:
            items = specific
        # 3) 按反应类型做硬过滤，防止“羟醛缩合配成 Michael”这类张冠李戴
        items = _guard_mechanisms(rtype, items)
        mechs = []
        for it in items[:2]:
            score = int(it.get("score") or 0)
            generic = _is_generic_mechanism(it)
            if generic:
                conf = "参考"
            elif score >= 20:
                conf = "高"
            elif score >= 10:
                conf = "中"
            else:
                conf = "参考"
            mechs.append({
                "id": it["id"], "title": it["title"], "url": it["url"],
                "group": it.get("group", ""), "score": score, "confidence": conf,
            })
        out.append({
            "index": idx,
            "from": st.get("substrate_name") or sa,
            "to": st.get("product_name") or sb,
            "from_smiles": sa,
            "to_smiles": sb,
            "reaction_type": rtype,
            "keywords": kws,
            "mechanisms": mechs,
        })
    if not out:
        return {"ok": False, "error": "没有解析出有效步骤。"}
    return {"ok": True, "steps": out}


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
    if cached is not None:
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
        return {"ok": True, "answer": (answer or "").strip()}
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
        "给出 3-6 个具体关键词（机理名/中间体/关键电子转移），"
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
    from rdkit import Chem

    text = (text or "").strip()
    if not text:
        return {"ok": False, "error": "请先输入目标或起点+目标。"}

    try:
        cached = match_cache.get("quick-design||" + text)
        if cached is not None:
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
        fs = canonicalize_smiles(str(s.get("from_smiles") or "")) or ""
        ts = canonicalize_smiles(str(s.get("to_smiles") or "")) or ""
        if not frm and fs:
            frm = fs
        if not to and ts:
            to = ts
        if not frm or not to:
            continue
        drawable = bool(fs and ts and Chem.MolFromSmiles(fs) and Chem.MolFromSmiles(ts))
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
        # 只有 AI 从目录中选中的 id 才展示；没有就是未匹配
        mechs = mechanism_lib.by_ids(info.get("mechanism_ids") or [])
        out_steps.append({
            "index": d["index"], "from": d["from"], "to": d["to"],
            "from_smiles": d["from_smiles"], "to_smiles": d["to_smiles"],
            "drawable": d["drawable"],
            "reaction_type": rtype,
            "conditions": d["conditions"],
            "keywords": kws,
            "mechanisms": mechs,
        })

    route_text = "\n".join(f"{s['from']} → {s['to']}" for s in out_steps)
    result = {
        "ok": True, "steps": out_steps, "route_text": route_text,
        "source": "AI 快速设计", "cached": False,
    }
    try:
        match_cache.put("quick-design||" + text, {**result, "cached": False})
    except Exception:
        pass
    return result
