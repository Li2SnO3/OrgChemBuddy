"""会话存储：把「多轮对话 + 路线版本」落到本地 JSON。

目录结构::

    user_output/conversations/
        <cid>/conversation.json      # 轮次、约束状态、版本索引
        <cid>/versions/v1.json       # 该版本完整的 API 结果（含 planning_result）

设计要点：
- 一条会话 = 一串 turn（用户/助手）+ 一串 version（路线快照）+ 一份 state（约束）。
- 版本里存的是 API 返回的完整结果，所以「回滚」= 换一个版本号，不需要重算。
- 全部本地文件，不联网、不上传；超过 MAX_CONVERSATIONS 时按最后更新时间清理。
"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

PROJECT_ROOT = Path(__file__).resolve().parent
ROOT = PROJECT_ROOT / "user_output" / "conversations"
MAX_CONVERSATIONS = 60

_LOCK = threading.RLock()
_ID_RE = re.compile(r"^[0-9a-f]{8}$")


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _conv_dir(cid: str) -> Path:
    return ROOT / cid


def _conv_file(cid: str) -> Path:
    return _conv_dir(cid) / "conversation.json"


def _version_file(cid: str, vid: str) -> Path:
    return _conv_dir(cid) / "versions" / f"{vid}.json"


def valid_id(cid: str) -> bool:
    return bool(cid) and bool(_ID_RE.match(cid))


# ── 读写 ─────────────────────────────────────────────────────────────


def new_conversation(
    language: str = "zh",
    chapters: Optional[List[int]] = None,
    available_hours: Optional[float] = None,
    student_id: str = "",
) -> Dict[str, Any]:
    cid = uuid4().hex[:8]
    conv = {
        "id": cid,
        "created_at": _now(),
        "updated_at": _now(),
        "language": language or "zh",
        "student_id": student_id or "",
        "turns": [],
        "versions": [],
        "current_version": None,
        "state": {
            "language": language or "zh",
            "chapters": chapters or None,
            "available_hours": available_hours,
            "target_smiles": None,
            "target_name": None,
            "step_count": None,
            "preferred_reactants": [],
            "preferred_names": [],
            "database": None,
        },
    }
    with _LOCK:
        _conv_dir(cid).mkdir(parents=True, exist_ok=True)
        save(conv)
        _prune()
    return conv


def load(cid: str) -> Optional[Dict[str, Any]]:
    if not valid_id(cid):
        return None
    path = _conv_file(cid)
    if not path.exists():
        return None
    with _LOCK:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None


def save(conv: Dict[str, Any], touch: bool = True) -> None:
    cid = conv["id"]
    if touch:
        conv["updated_at"] = _now()
    with _LOCK:
        _conv_dir(cid).mkdir(parents=True, exist_ok=True)
        tmp = _conv_file(cid).with_suffix(".tmp")
        tmp.write_text(json.dumps(conv, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(_conv_file(cid))


def _prune() -> None:
    """会话太多时清掉最久没动的（保留文件，不删用户数据目录之外的任何东西）。"""
    try:
        dirs = [d for d in ROOT.iterdir() if d.is_dir() and valid_id(d.name)]
        if len(dirs) <= MAX_CONVERSATIONS:
            return
        dirs.sort(key=lambda d: d.stat().st_mtime)
        for d in dirs[: len(dirs) - MAX_CONVERSATIONS]:
            for f in sorted(d.rglob("*"), reverse=True):
                if f.is_file():
                    f.unlink(missing_ok=True)
            for f in sorted(d.rglob("*"), reverse=True):
                if f.is_dir():
                    f.rmdir()
            d.rmdir()
    except Exception:
        pass


# ── 轮次 ─────────────────────────────────────────────────────────────


def add_turn(
    conv: Dict[str, Any],
    role: str,
    text: str,
    meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    turn = {
        "id": uuid4().hex[:8],
        "role": role,  # user | assistant
        "text": text or "",
        "ts": _now(),
        "meta": meta or {},
    }
    conv.setdefault("turns", []).append(turn)
    return turn


# ── 版本 ─────────────────────────────────────────────────────────────


def add_version(
    conv: Dict[str, Any],
    result: Dict[str, Any],
    *,
    note: str = "",
    intent: str = "",
    changed_steps: Optional[List[str]] = None,
    parent: Optional[str] = None,
) -> Dict[str, Any]:
    versions = conv.setdefault("versions", [])
    vid = f"v{len(versions) + 1}"
    entry = {
        "id": vid,
        "ts": _now(),
        "note": note,
        "intent": intent,
        "changed_steps": changed_steps or [],
        "parent": parent or (conv.get("current_version") or None),
        "mode": ((result.get("planning_result") or {}).get("data") or {}).get("mode", ""),
        "steps": _version_step_count(result),
        "summary": _version_summary(result),
    }
    path = _version_file(conv["id"], vid)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        versions.append(entry)
        conv["current_version"] = vid
    return entry


def load_version(conv: Dict[str, Any], vid: str) -> Optional[Dict[str, Any]]:
    if not valid_id(conv["id"]) or not re.match(r"^v\d+$", vid or ""):
        return None
    path = _version_file(conv["id"], vid)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def save_version(conv: Dict[str, Any], vid: str, result: Dict[str, Any]) -> None:
    """回写某个版本（例如按需补生成实验讲义之后）。"""
    if not valid_id(conv["id"]) or not re.match(r"^v\d+$", vid or ""):
        return
    path = _version_file(conv["id"], vid)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")


def current_result(conv: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    vid = conv.get("current_version")
    return load_version(conv, vid) if vid else None


def list_recent(limit: int = 6, student_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """列出最近的会话（给「继续上次 / 新对话」首页用）。"""
    try:
        repair_timestamps()
    except Exception:
        pass
    items: List[Dict[str, Any]] = []
    if not ROOT.exists():
        return items
    try:
        dirs = [d for d in ROOT.iterdir() if d.is_dir() and valid_id(d.name)]
    except Exception:
        return items
    for d in dirs:
        f = d / "conversation.json"
        if not f.exists():
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        owner = str(data.get("student_id") or "")
        if student_id is not None and owner != (student_id or ""):
            continue
        state = data.get("state") or {}
        versions = data.get("versions") or []
        last = versions[-1] if versions else {}
        items.append(
            {
                "id": data.get("id") or d.name,
                "student_id": owner,
                "updated_at": data.get("updated_at") or "",
                "target": state.get("target_name") or state.get("target_smiles") or "",
                "step_count": state.get("step_count"),
                "preferred": state.get("preferred_names") or [],
                "turns": len([t for t in (data.get("turns") or []) if t.get("role") == "user"]),
                "versions": len(versions),
                "current_version": data.get("current_version"),
                "mode": last.get("mode") or "",
                "last_note": last.get("note") or "",
                "title": data.get("title") or "",
            }
        )
    items.sort(key=lambda x: x.get("updated_at") or "", reverse=True)
    return items[: max(1, limit)]


def rename(cid: str, title: str) -> Optional[Dict[str, Any]]:
    """重命名会话（标题仅用于左侧列表显示，不改动对话内容）。"""
    conv = load(cid)
    if conv is None:
        return None
    conv["title"] = (title or "").strip()[:40]
    try:
        save(conv, touch=False)
    except Exception:
        return None
    return conv


def _version_step_count(result: Dict[str, Any]) -> int:
    data = ((result or {}).get("planning_result") or {}).get("data") or {}
    if data.get("mode") == "multi_step":
        route = data.get("recommended_route") or {}
        actual = route.get("actual_steps")
        if isinstance(actual, int) and actual:
            return actual
        raw = route.get("steps")
        if isinstance(raw, int):
            return raw
        if isinstance(raw, list):
            return len(raw)
        return len(route.get("steps_history") or [])
    routes = data.get("retrosynthesis_routes") or []
    return 1 if routes else 0


def _version_summary(result: Dict[str, Any]) -> str:
    data = ((result or {}).get("planning_result") or {}).get("data") or {}
    target = (data.get("target_molecule") or {}).get("smiles", "")
    if data.get("mode") == "multi_step":
        route = data.get("recommended_route") or {}
        raw = route.get("steps") if isinstance(route.get("steps"), list) else route.get("steps_history")
        return f"{target} · {len(raw or [])} 步"
    n = len(data.get("retrosynthesis_routes") or [])
    return f"{target} · {n} 条候选"


# ── 学习报告统计 ─────────────────────────────────────────────────────

def _all_conversations(student_id: Optional[str] = None) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    if not ROOT.exists():
        return items
    try:
        dirs = [d for d in ROOT.iterdir() if d.is_dir() and valid_id(d.name)]
    except Exception:
        return items
    for d in dirs:
        f = d / "conversation.json"
        if not f.exists():
            continue
        try:
            items.append(json.loads(f.read_text(encoding="utf-8")))
        except Exception:
            continue
    if student_id is not None:
        items = [c for c in items if str(c.get("student_id") or "") == (student_id or "")]
    return items


def report_stats(student_id: Optional[str] = None) -> Dict[str, Any]:
    """汇总某学号（None=全部）的学习数据。"""
    from collections import Counter

    try:
        repair_timestamps()
    except Exception:
        pass
    convs = _all_conversations(student_id)
    queries = 0
    targets: Counter = Counter()
    reactions: Counter = Counter()
    red = yellow = 0
    edits = 0
    day: Counter = Counter()
    hours: Counter = Counter()
    target_names: dict = {}
    conv_items = []

    for conv in convs:
        turns = conv.get("turns") or []
        user_turns = [x for x in turns if x.get("role") == "user"]
        queries += len(user_turns)
        state = conv.get("state") or {}
        target = state.get("target_name") or state.get("target_smiles") or "(未命名目标)"
        targets[target] += 1
        if state.get("target_smiles"):
            target_names[target] = state.get("target_smiles")
        versions = conv.get("versions") or []
        edits += max(0, len(versions) - 1)
        for v in versions:
            try:
                result = load_version(conv, v.get("id") or "")
            except Exception:
                result = None
            if not result:
                continue
            data = ((result.get("planning_result") or {}).get("data") or {})
            mode = data.get("mode") or ""
            if mode == "multi_step":
                route = data.get("recommended_route") or {}
                for step in (route.get("steps") or {} if isinstance(route.get("steps"), list) else []):
                    rt = re.sub(r"\s+", "", (step.get("reaction_type") or "").strip())
                    if rt:
                        reactions[rt] += 1
            safe = result.get("safety_report") or {}
            for r in safe.get("routes") or []:
                for issue in r.get("issues") or []:
                    if issue.get("level") == "red":
                        red += 1
                    elif issue.get("level") == "yellow":
                        yellow += 1
        for turn in user_turns:
            ts = turn.get("ts") or ""
            if ts:
                day[ts[:10]] += 1
                try:
                    hours[int(ts[11:13])] += 1
                except Exception:
                    pass
        conv_items.append({
            "id": conv.get("id"),
            "updated_at": conv.get("updated_at") or "",
            "target": target,
            "target_smiles": state.get("target_smiles") or "",
            "versions": len(versions),
            "queries": len(user_turns),
            "last_note": (versions[-1].get("note") if versions else ""),
        })

    conv_items.sort(key=lambda x: x.get("updated_at") or "", reverse=True)
    top_targets = [
        {"name": name, "smiles": target_names.get(name, ""), "count": n}
        for name, n in targets.most_common(10)
    ]
    return {
        "conversations": len(convs),
        "queries": queries,
        "top_targets": top_targets,
        "reactions": [{"name": k, "count": v} for k, v in reactions.most_common(15)],
        "red_issues": red,
        "yellow_issues": yellow,
        "edits": edits,
        "by_day": [{"date": k, "count": v} for k, v in sorted(day.items())[-14:]],
        "by_hour": [{"hour": h, "count": hours.get(h, 0)} for h in range(24)],
        "recent_conversations": conv_items[:20],
    }


def adopt_guest_conversations(student_id: str) -> int:
    """把游客（student_id 为空）的既有对话归属到某学号，返回收养数量。"""
    student_id = (student_id or "").strip()
    if not student_id:
        return 0
    count = 0
    try:
        dirs = [d for d in ROOT.iterdir() if d.is_dir() and valid_id(d.name)]
    except Exception:
        return 0
    for d in dirs:
        f = d / "conversation.json"
        if not f.exists():
            continue
        try:
            conv = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if str(conv.get("student_id") or ""):
            continue
        conv["student_id"] = student_id
        try:
            save(conv, touch=False)
            count += 1
        except Exception:
            pass
    return count


def migrate_conversations(old_student_id: str, new_student_id: str) -> int:
    """把一个学号名下的对话迁移到另一个学号（同一台电脑换学号时用）。"""
    old_sid = (old_student_id or "").strip()
    new_sid = (new_student_id or "").strip()
    if not old_sid or not new_sid or old_sid == new_sid:
        return 0
    count = 0
    try:
        dirs = [d for d in ROOT.iterdir() if d.is_dir() and valid_id(d.name)]
    except Exception:
        return 0
    for d in dirs:
        f = d / "conversation.json"
        if not f.exists():
            continue
        try:
            conv = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if str(conv.get("student_id") or "") != old_sid:
            continue
        conv["student_id"] = new_sid
        try:
            save(conv, touch=False)
            count += 1
        except Exception:
            pass
    return count


def repair_timestamps() -> int:
    """用 turns/versions 中的真实时间修复被误改的 created_at / updated_at。"""
    fixed = 0
    try:
        dirs = [d for d in ROOT.iterdir() if d.is_dir() and valid_id(d.name)]
    except Exception:
        return 0
    for d in dirs:
        f = d / "conversation.json"
        if not f.exists():
            continue
        try:
            conv = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        stamps = []
        for turn in conv.get("turns") or []:
            ts = turn.get("ts")
            if ts:
                stamps.append(ts)
        for ver in conv.get("versions") or []:
            ts = ver.get("ts")
            if ts:
                stamps.append(ts)
        if not stamps:
            continue
        created, updated = min(stamps), max(stamps)
        if conv.get("created_at") != created or conv.get("updated_at") != updated:
            conv["created_at"] = created
            conv["updated_at"] = updated
            try:
                save(conv, touch=False)
                fixed += 1
            except Exception:
                pass
    return fixed
