# -*- coding: utf-8 -*-
"""按当前路线让 LLM 现场生成 3 道有机化学多选题（恰好 2 个正确项）。"""
from __future__ import annotations

import json
from typing import Any, Dict, List

from llm_client import chat_json

SYSTEM = """你是有机化学实验课教师，负责把“导师式提问”升级为紧扣当前路线的多选题。

硬性要求：
1. 共 3 题，分别覆盖：①化学选择性/安全风险 ②反应机理 ③后处理或路线取舍。
2. 每题 4 个选项，恰好 2 个正确；正确项位置要分散，不要总放在 A、B。
3. 干扰项必须是学生常犯的“专业错误”（例如低温慢加就能避免强氧化剂攻击双键、过量试剂抵消水分、弃去有机相、只比较 AI 推荐顺序），不能出现“AI 说能就行”“凭感觉”这类一眼假的凑数项。
4. 题干必须引用当前路线的具体试剂、步骤、风险或条件；不能编造未给出的试剂、数据或收率。
5. 解析只解释化学原理，不超过 80 字。

只输出 JSON：
{"items":[{"question":"题干","options":["选项A","选项B","选项C","选项D"],"answers":[0,2],"explain":"解析"}]}
"""


def _normalize_answers(raw: Any) -> List[int]:
    if not isinstance(raw, (list, tuple)):
        return []
    out: List[int] = []
    for item in raw:
        if isinstance(item, str):
            s = item.strip().upper()
            if s in ("A", "B", "C", "D"):
                out.append("ABCD".index(s))
                continue
            if s.isdigit():
                out.append(int(s))
        elif isinstance(item, (int, float)):
            out.append(int(item))
    return sorted({x for x in out if 0 <= x <= 3})


def build_quiz(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    context = {
        "原导师式提问": payload.get("questions") or [],
        "推荐路线步骤": payload.get("steps") or [],
        "安全检测": payload.get("safety") or [],
    }
    data = chat_json(
        SYSTEM,
        json.dumps(context, ensure_ascii=False),
        temperature=0.4,
        timeout=150,
        max_tokens=2000,
        extra_body={"thinking": {"type": "disabled"}},
    )
    items: List[Dict[str, Any]] = []
    for raw in data.get("items") or []:
        if not isinstance(raw, dict):
            continue
        q = str(raw.get("question") or "").strip()
        options = [str(x).strip() for x in (raw.get("options") or [])]
        answers = _normalize_answers(raw.get("answers"))
        if not q or len(options) != 4 or len(answers) != 2:
            continue
        items.append(
            {
                "question": q,
                "options": options,
                "answers": answers,
                "explain": str(raw.get("explain") or "").strip(),
            }
        )
    if len(items) < 2:
        raise ValueError("模型返回的题目数量或格式不合格")
    return items[:3]
