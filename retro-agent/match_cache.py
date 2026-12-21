# -*- coding: utf-8 -*-
"""机理匹配结果缓存。

- 键：规范化路线 + 机理图库版本 + 当前模型/接口
- 存储：retro-agent/cache/mechanism_match/<sha256>.json
- 默认 TTL 7 天，最多 500 条；图库 index.json 变化会自动换键
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, Optional

PROJECT_ROOT = Path(__file__).resolve().parent
CACHE_DIR = PROJECT_ROOT / "cache" / "mechanism_match"
TTL_SECONDS = int(os.environ.get("ORGCHEMBUDDY_MATCH_CACHE_TTL", str(7 * 24 * 3600)))
MAX_ENTRIES = 500
# v5: 醇氧化按产物选择机理卡（伯醇→醛优先 PCC/DMP），并让条件表读卡片 condition_profile。
PROMPT_VERSION = "v5"

_MEM: Dict[str, Dict[str, Any]] = {}
_MEM_MAX = 100


def _library_sig() -> str:
    index = PROJECT_ROOT / "mechanism_library" / "index.json"
    try:
        st = index.stat()
        return f"{st.st_mtime_ns}:{st.st_size}"
    except Exception:
        return "no-library"


def _llm_sig() -> str:
    try:
        from config_store import get_llm_settings

        cfg = get_llm_settings()
        return f"{(cfg.get('base_url') or '').strip()}|{(cfg.get('model') or '').strip()}"
    except Exception:
        return "no-llm"


def normalize_text(text: str) -> str:
    t = re.sub(r"\s+", " ", (text or "").strip())
    try:
        from mechanism_match_service import split_steps

        steps = split_steps(t)
        if steps:
            return "|".join(f"{a}→{b}" for a, b in steps)
    except Exception:
        pass
    return t


def make_key(text: str) -> str:
    raw = f"{normalize_text(text)}||{_library_sig()}||{_llm_sig()}||{PROMPT_VERSION}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _path(key: str) -> Path:
    return CACHE_DIR / f"{key}.json"


def get(text: str) -> Optional[Dict[str, Any]]:
    key = make_key(text)
    if key in _MEM:
        return _MEM[key]
    path = _path(key)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if time.time() - float(data.get("created_at", 0)) > TTL_SECONDS:
            path.unlink(missing_ok=True)
            return None
        result = data.get("result")
        if not isinstance(result, dict):
            return None
        _remember(key, result)
        return result
    except Exception:
        return None


def _result_label(result: Dict[str, Any]) -> str:
    steps = (result or {}).get("steps") or []
    if not isinstance(steps, list) or not steps:
        return ""
    first = steps[0] if isinstance(steps[0], dict) else {}
    last = steps[-1] if isinstance(steps[-1], dict) else {}
    a = str(first.get("from") or first.get("from_smiles") or "").strip()
    b = str(last.get("to") or last.get("to_smiles") or "").strip()
    return f"{a}→{b}" if a and b else ""


def put(text: str, result: Dict[str, Any], label: Optional[str] = None) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        _prune()
        key = make_key(text)
        payload = {
            "created_at": time.time(),
            "text": normalize_text(text)[:500],
            "load_text": (text or "").strip()[:4000],
            "label": (label or _result_label(result))[:120],
            "result": result,
        }
        tmp = _path(key).with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, _path(key))
        _remember(key, result)
    except Exception:
        pass


def _remember(key: str, result: Dict[str, Any]) -> None:
    if len(_MEM) >= _MEM_MAX:
        _MEM.clear()
    _MEM[key] = result


def _prune() -> None:
    files = sorted(CACHE_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime)
    now = time.time()
    for p in files:
        try:
            if now - p.stat().st_mtime > TTL_SECONDS:
                p.unlink()
        except Exception:
            pass
    files = sorted(CACHE_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime)
    for p in files[: max(0, len(files) - MAX_ENTRIES)]:
        try:
            p.unlink()
        except Exception:
            pass


def stats() -> Dict[str, Any]:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    files = list(CACHE_DIR.glob("*.json"))
    size = 0
    for p in files:
        try:
            size += p.stat().st_size
        except Exception:
            pass
    return {
        "entries": len(files),
        "size_bytes": size,
        "ttl_seconds": TTL_SECONDS,
        "max_entries": MAX_ENTRIES,
        "memory_entries": len(_MEM),
        "library_signature": _library_sig(),
    }


def delete_entry(entry_id: str) -> bool:
    """删除一条历史记录（同时清掉内存缓存）。"""
    import re as _re

    if not _re.fullmatch(r"[0-9a-f]{64}", (entry_id or "").strip()):
        return False
    path = _path((entry_id or "").strip())
    if not path.exists():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        text = str(data.get("text") or "")
        if text:
            _MEM.pop(make_key(text), None)
    except Exception:
        pass
    try:
        path.unlink()
        return True
    except Exception:
        return False


def history(limit: int = 40) -> Dict[str, Any]:
    """最近匹配过的路线（直接复用缓存条目，不额外建数据库）。"""
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        files = sorted(CACHE_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    except Exception:
        files = []
    now = time.time()
    items = []
    seen = set()
    for p in files:
        if len(items) >= max(1, min(100, int(limit or 40))):
            break
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            created = float(data.get("created_at") or 0)
            if created and now - created > TTL_SECONDS:
                continue
            text = str(data.get("text") or "").strip()
            if not text or text in seen:
                continue
            seen.add(text)
            result = data.get("result") if isinstance(data.get("result"), dict) else {}
            label = str(data.get("label") or _result_label(result)).strip()
            n_steps = len(result.get("steps") or []) if isinstance(result, dict) else 0
            items.append({
                "id": p.stem,
                "text": text,
                "load_text": str(data.get("load_text") or "").strip(),
                "label": label,
                "steps": n_steps,
                "created_at": created,
                "time": time.strftime("%m-%d %H:%M", time.localtime(created or p.stat().st_mtime)),
            })
        except Exception:
            continue
    return {"items": items, "total": len(items)}



def clear() -> int:
    _MEM.clear()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    n = 0
    for p in CACHE_DIR.glob("*.json"):
        try:
            p.unlink()
            n += 1
        except Exception:
            pass
    return n
