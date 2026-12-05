# -*- coding: utf-8 -*-
"""教材驱动的习题库：检索教材片段 → LLM 出单选题。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

import textbook_kb
from llm_client import chat_json

PROFILE = Path(__file__).resolve().parent.parent / "course_mapping" / "course_profile_OCB.json"

SYSTEM = """你是本科有机化学教师，负责根据给定教材片段出练习题。

硬性要求：
1. 共 5 道单选题，覆盖：概念辨析、反应机理、反应条件/试剂选择、鉴别或分离、常见错误。
2. 每题 4 个选项，只有 1 个正确；正确项位置要分散（A/B/C/D 都要出现）。
3. 干扰项必须似是而非，来自学生常见错误（例如混淆亲电/亲核、忽略保护基、条件写反）。
4. 题干尽量引用片段中的具体反应、试剂或条件；不得编造片段中没有的页码、数据或人名。
5. 解析只讲化学原理，不超过 80 字。
6. 只输出 JSON：
{"items":[{"question":"题干","options":["A","B","C","D"],"answer":0,"explain":"解析"}]}
"""


def chapters() -> List[Dict[str, Any]]:
    try:
        data = json.loads(PROFILE.read_text(encoding="utf-8"))
    except Exception:
        return []
    out = []
    for ch in data.get("chapters") or []:
        if ch.get("title"):
            out.append({"chapter": ch.get("chapter"), "title": ch.get("title"), "hours": ch.get("hours")})
    return out


def _chapter_title(chapter: int) -> str:
    for ch in chapters():
        if int(ch.get("chapter") or 0) == int(chapter):
            return str(ch.get("title") or "")
    return ""


def _snippets(chapter: int) -> List[Dict[str, Any]]:
    title = _chapter_title(chapter)
    queries = [
        f"{title} 反应 机理",
        f"{title} 典型反应 条件 试剂",
        f"{title} 鉴别 分离 性质",
    ]
    seen = {}
    for q in queries:
        for item in textbook_kb.search(q, top_k=4, snippet_chars=700):
            key = (item.get("title"), item.get("page"))
            if key not in seen or item.get("score", 0) > seen[key].get("score", 0):
                seen[key] = item
    items = sorted(seen.values(), key=lambda x: x.get("score", 0), reverse=True)[:8]
    return items


def generate(chapter: int, count: int = 5) -> Dict[str, Any]:
    snippets = _snippets(chapter)
    if not snippets:
        raise RuntimeError("教材库未建立或没有检索到本章内容；请先在设置页导入教材并建库。")
    title = _chapter_title(chapter) or f"第 {chapter} 章"
    payload = {
        "章节": title,
        "教材片段": [
            {"书名": s.get("title"), "页码": s.get("page"), "片段": s.get("snippet")}
            for s in snippets
        ],
    }
    system = SYSTEM.replace("共 5 道单选题", f"共 {count} 道单选题")
    data = chat_json(
        system,
        json.dumps(payload, ensure_ascii=False),
        temperature=0.45,
        timeout=180,
        max_tokens=2400,
        extra_body={"thinking": {"type": "disabled"}},
    )
    items: List[Dict[str, Any]] = []
    for raw in data.get("items") or []:
        if not isinstance(raw, dict):
            continue
        q = str(raw.get("question") or "").strip()
        options = [str(x).strip() for x in (raw.get("options") or [])]
        answer = raw.get("answer")
        if isinstance(answer, str) and answer.strip().upper() in "ABCD":
            answer = "ABCD".index(answer.strip().upper())
        if not isinstance(answer, int) or not (0 <= answer <= 3):
            continue
        if not q or len(options) != 4:
            continue
        items.append(
            {
                "question": q,
                "options": options,
                "answer": answer,
                "explain": str(raw.get("explain") or "").strip(),
            }
        )
    if len(items) < 3:
        raise RuntimeError("模型返回的题目数量或格式不合格，请重试。")
    sources = []
    for s in snippets[:4]:
        sources.append({"title": s.get("title"), "page": s.get("page")})
    return {"items": items[:5], "sources": sources, "chapter": title}
