"""Deterministic parser for requests that already contain SMILES.

The drawing tool inserts SMILES directly into the input box, so a large share
of real requests look like::

    以 O=Cc1ccccc1、CC(=O)OC(C)=O 为原料，合成 O=C(O)/C=C/c1ccccc1

Running a general-purpose LLM parser on those costs several seconds and adds a
failure mode (the model can rewrite a valid SMILES).  This module handles the
strict, all-SMILES patterns without any network call and returns exactly the
same shape as ``ParsedAgentRequest``.  Anything ambiguous returns ``None`` so
the caller falls back to the LLM parser unchanged.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

try:
    from rdkit import Chem
except Exception:  # pragma: no cover
    Chem = None

_CJK = re.compile(r"[\u4e00-\u9fff]")
_SPLIT_RE = re.compile(r"\s*(?:、|,|，|;|；|和|及)\s*")
_TRAIL = "。.;； \t\r\n"

_CN_DIGITS = {
    "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}


def _canon(token: str) -> Optional[str]:
    """Canonical SMILES for a token, or None if it is not a SMILES."""
    if not token:
        return None
    token = token.strip().strip("。.;；")
    # Drop trailing constraint clauses: "…，3步以内" / ", under 4 carbons"
    token = re.split(
        r"[，,]\s*(?=\d+\s*步|不超过|少于|最多|≤|<=|\d+\s*碳|under|within|no more than)",
        token,
        maxsplit=1,
    )[0].strip()
    if not token or _CJK.search(token) or " " in token or "\t" in token:
        return None
    if Chem is None:
        return None
    try:
        mol = Chem.MolFromSmiles(token)
    except Exception:
        return None
    if mol is None:
        return None
    try:
        return Chem.MolToSmiles(mol, isomericSmiles=True)
    except Exception:
        return None


def _smiles_list(text: str) -> Optional[List[str]]:
    if not text:
        return None
    parts = [p for p in _SPLIT_RE.split(text.strip()) if p.strip()]
    if not parts:
        return None
    out: List[str] = []
    for part in parts:
        canon = _canon(part)
        if canon is None:
            return None
        out.append(canon)
    return out or None


def _carbon_limit(text: str) -> Optional[int]:
    patterns = [
        r"(?:不超过|少于|最多|≤|<=)\s*(\d+)\s*(?:个)?\s*碳",
        r"(\d+)\s*碳(?:以内|以下)",
        r"(?:under|within|≤|<=)\s*(\d+)\s*carbons?",
        r"≤\s*(\d+)\s*C\b",
        r"(\d+)\s*C\s*(?:以内|以下)",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.I)
        if m:
            try:
                n = int(m.group(1))
            except Exception:
                continue
            if 1 <= n <= 6:
                return n
    # Chinese numerals: 三碳以内 / 不超过四碳
    m = re.search(r"(?:不超过|少于|最多)?\s*([一二两三四五六])\s*(?:个)?碳", text)
    if m:
        return _CN_DIGITS.get(m.group(1))
    return None


def _step_count(text: str) -> Optional[int]:
    m = re.search(r"(\d+)\s*步", text)
    if not m:
        m = re.search(r"(\d+)[-\s]*steps?", text, re.I)
    if m:
        try:
            n = int(m.group(1))
            if 1 <= n <= 12:
                return n
        except Exception:
            return None
    return None


def _database_for(carbon: Optional[int]) -> Optional[str]:
    if carbon:
        return f"emol_under_{carbon}_carbons"
    return None


def try_parse(message: str) -> Optional[Dict[str, Any]]:
    """Return a ParsedAgentRequest-compatible dict, or None to fall back."""
    text = (message or "").strip()
    if not text:
        return None

    target: Optional[str] = None
    preferred: List[str] = []
    target_token = ""
    preferred_tokens: List[str] = []

    # Collect candidate readings in priority order, then keep the first one that
    # validates as SMILES.  A high-priority pattern that looks right but fails
    # SMILES validation (e.g. "从三碳以内…的原料出发，合成C…") must fall through
    # to the next reading instead of forcing an LLM call.
    candidates: List[Any] = []  # (target_raw, starting_raw or None)

    # 1) 以 A、B 为原料，合成 C
    m = re.search(
        r"以\s*(.+?)\s*为原料[，,;；]?\s*(?:合成|制备|制取|得到)\s*(.+?)\s*$",
        text,
    )
    if m:
        candidates.append((m.group(2), m.group(1)))

    # 2) 从 A 出发，合成 B / 从 A 合成 B
    m = re.search(
        r"从\s*(.+?)\s*(?:出发)?[，,;；]?\s*(?:合成|制备|制取|得到)\s*(.+?)\s*$",
        text,
    )
    if m:
        candidates.append((m.group(2), m.group(1)))

    # 3) 对 X 进行逆合成 / X 的逆合成分析
    m = re.search(r"(?:对\s*)?(.+?)\s*(?:进行\s*)?逆合成", text)
    if m:
        candidates.append((m.group(1), None))

    # 4) 合成 X（可带步数/碳数约束，X 必须是 SMILES）
    m = re.search(r"(?:合成|制备|制取|得到)\s*(.+?)\s*$", text)
    if m:
        candidates.append((m.group(1), None))

    # 5) 纯 SMILES
    candidates.append((text, None))

    for target_raw, start_raw in candidates:
        canon_target = _canon(target_raw)
        if not canon_target:
            continue
        if start_raw is not None:
            canon_start = _smiles_list(start_raw)
            if not canon_start:
                continue
            preferred = canon_start
            preferred_tokens = [
                p.strip(_TRAIL) for p in _SPLIT_RE.split(start_raw) if p.strip()
            ]
        target = canon_target
        target_token = target_raw.strip(_TRAIL)
        break

    if not target:
        return None

    carbon = _carbon_limit(text)
    steps = _step_count(text)
    if steps is None:
        if preferred:
            steps = 5
        elif carbon:
            steps = 3
        else:
            steps = 1

    # A bare SMILES has no language signal; the app UI is Chinese, so default to
    # zh unless the message clearly contains English words.
    has_english = re.search(r"\b[a-zA-Z]{4,}\b", text) is not None
    language = "en" if has_english and not _CJK.search(text) else "zh"

    return {
        "language": language,
        "step_count": steps,
        "top_k": None,
        "target_smiles": target,
        "target_name": target_token,
        "preferred_reactants": preferred,
        "preferred_reactant_names": preferred_tokens or [p for p in preferred],
        "database": _database_for(carbon),
        "weights": None,
        "needs_clarification": False,
        "clarification_question": None,
        "summary_of_request": text[:160],
        "parse_source": "rule",
    }
