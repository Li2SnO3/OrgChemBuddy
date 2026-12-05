# -*- coding: utf-8 -*-
"""本地学习档案（单机版的“学生账号”）。

- 只存在本机 config/profile.json，不上传任何服务器；
- 学号用于把对话记录/学习报告归属到某个学生；
- 允许游客模式（student_id 为空），后续可在设置页补填。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

PROJECT_ROOT = Path(__file__).resolve().parent
PROFILE_FILE = PROJECT_ROOT / "config" / "profile.json"

_DEFAULT: Dict[str, Any] = {
    "student_id": "",
    "nickname": "",
    "class_name": "",
    "school": "",
    "is_guest": True,
    "created_at": "",
    "updated_at": "",
}


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_profile() -> Dict[str, Any]:
    data = dict(_DEFAULT)
    if PROFILE_FILE.exists():
        try:
            loaded = json.loads(PROFILE_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data.update({k: loaded.get(k, v) for k, v in _DEFAULT.items()})
        except Exception:
            pass
    data["is_guest"] = not bool(str(data.get("student_id") or "").strip())
    return data


def save_profile(student_id: str = "", nickname: str = "", class_name: str = "", school: str = "") -> Dict[str, Any]:
    student_id = (student_id or "").strip()
    nickname = (nickname or "").strip()
    class_name = (class_name or "").strip()
    old = get_profile()
    data = {
        "student_id": student_id,
        "nickname": nickname,
        "class_name": class_name,
        "school": (school or "").strip(),
        "is_guest": not bool(student_id),
        "created_at": old.get("created_at") or _now(),
        "updated_at": _now(),
    }
    PROFILE_FILE.parent.mkdir(parents=True, exist_ok=True)
    PROFILE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return get_profile()


def clear_profile() -> Dict[str, Any]:
    if PROFILE_FILE.exists():
        try:
            PROFILE_FILE.unlink()
        except Exception:
            pass
    return get_profile()


def student_id() -> str:
    return str(get_profile().get("student_id") or "").strip()


def display_name() -> str:
    p = get_profile()
    return p.get("nickname") or p.get("student_id") or "游客"
