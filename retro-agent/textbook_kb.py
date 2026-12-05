# -*- coding: utf-8 -*-
"""教材知识库检索（后端 RAG 层）。

索引由 build/kb_rag.py 生成（教材 PDF → 逐页文本 → BM25 索引），放在本机：
  retro-agent/kb/index.pkl
索引不进分发安装包（版权原因），教师/学生用各自材料在本机建库。
"""

from __future__ import annotations

import math
import pickle
import re
from pathlib import Path
from typing import Any, Dict, List

HERE = Path(__file__).resolve().parent
INDEX_CANDIDATES = [
    HERE / "kb" / "index.pkl",
    HERE.parent / "build" / "kb_index" / "index.pkl",
]

_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-']*")
_BOOK_PRIORITY = {
    "基础有机化学(裴坚) 4th 上册": 1.35,
    "基础有机化学(裴坚) 4th 下册": 1.35,
    "有机化学实验(北大版)": 1.30,
    "有机化学实验操作技术(洪庆红)": 1.20,
    "人名反应-战略（沉译本）": 1.08,
    "Named Reactions (JJL) 6th": 1.00,
    "Organic Chemistry (Clayden) 2nd": 0.95,
    "Clayden 2nd solutions": 0.70,
    "Clayden 2nd problems": 0.65,
    "基础有机化学(裴坚) 4th 习题解析": 0.45,
}
_MIN_SCORE = 7.0
_CACHE: Dict[str, Any] = {}


def _load():
    if "index" in _CACHE:
        return _CACHE["index"]
    for path in INDEX_CANDIDATES:
        if path.exists():
            with path.open("rb") as fh:
                _CACHE["index"] = pickle.load(fh)
            _CACHE["path"] = path
            return _CACHE["index"]
    _CACHE["index"] = None
    return None


def available() -> bool:
    return _load() is not None


def info() -> Dict[str, Any]:
    index = _load()
    if index is None:
        return {"available": False, "books": 0, "chunks": 0}
    titles = sorted({doc.get("title") for doc in index["docs"] if doc.get("title")})
    return {"available": True, "books": len(titles), "chunks": index.get("n", 0),
            "titles": titles, "path": str(_CACHE.get("path", ""))}


def _tokenize(text: str) -> List[str]:
    lowered = (text or "").lower()
    tokens = [w for w in _WORD.findall(lowered) if len(w) > 1]
    for run in re.findall(r"[\u4e00-\u9fff]+", lowered):
        tokens.extend(run[i:i + 2] for i in range(len(run) - 1))
        tokens.extend(run)
    return tokens


def search(query: str, top_k: int = 3, book: str = "", snippet_chars: int = 220) -> List[Dict[str, Any]]:
    """按 BM25 检索教材片段，返回 [{'title','page','snippet','score'}]。"""
    index = _load()
    if index is None or not (query or "").strip():
        return []
    q_tokens = _tokenize(query)
    if not q_tokens:
        return []
    idf = index["idf"]
    avgdl = index["avgdl"]
    k1, b = 1.6, 0.75
    scored = []
    for i, tf in enumerate(index["tfs"]):
        doc = index["docs"][i]
        if book and doc.get("book") != book:
            continue
        dl = sum(tf.values())
        score = 0.0
        for token in q_tokens:
            freq = tf.get(token, 0)
            if not freq:
                continue
            score += idf.get(token, 0.0) * freq * (k1 + 1) / (freq + k1 * (1 - b + b * dl / max(1e-6, avgdl)))
        if score > 0:
            score *= _BOOK_PRIORITY.get(doc.get("title", ""), 0.9)
            if score >= _MIN_SCORE:
                scored.append((score, doc))
    scored.sort(key=lambda item: item[0], reverse=True)
    out = []
    for score, doc in scored[:top_k]:
        out.append({
            "title": doc.get("title", ""),
            "page": doc.get("page"),
            "snippet": (doc.get("text") or "")[:snippet_chars].replace("\n", " "),
            "score": round(score, 2),
        })
    return out


def reference_line(query: str, top_k: int = 1) -> str:
    """给实验室讲义用的一行引用文本：『《书名》第 X 页 …』。"""
    for item in search(query, top_k=top_k):
        return f"《{item['title']}》第 {item['page']} 页"
    return ""


if __name__ == "__main__":
    print(info())
    for q in ("Michael加成 反应条件", "乙酸乙酯 制备 实验步骤", "格氏试剂 制备 注意事项"):
        print("\n查询:", q)
        for item in search(q, top_k=2):
            print(f"  [{item['score']}] {item['title']} 第 {item['page']} 页")
            print("    ", item["snippet"][:150])
