# -*- coding: utf-8 -*-
"""高危试剂库（本地 CSV，可教师维护）。"""
from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any, Dict, List

CSV_PATH = Path(__file__).resolve().parent / "data" / "reagents_hazard.csv"

_HIGH_LEVELS = {"剧毒", "易爆", "强腐蚀", "强氧化"}
_CACHE: List[Dict[str, Any]] = []


def _load() -> List[Dict[str, Any]]:
    global _CACHE
    if _CACHE:
        return _CACHE
    items: List[Dict[str, Any]] = []
    if not CSV_PATH.exists():
        return items
    with CSV_PATH.open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            aliases = [a.strip() for a in (row.get("aliases") or "").split("|") if a.strip()]
            patterns = []
            for key in [((row.get("name") or "").strip())] + aliases:
                if not key:
                    continue
                if re.search(r"[A-Za-z0-9]", key):
                    patterns.append(re.compile(r"(?<![A-Za-z0-9])" + re.escape(key) + r"(?![A-Za-z0-9])", re.I))
                else:
                    patterns.append(re.compile(re.escape(key)))
            items.append({
                "name": (row.get("name") or "").strip(),
                "aliases": aliases,
                "patterns": patterns,
                "cas": (row.get("cas") or "").strip(),
                "level": (row.get("level") or "").strip(),
                "sds_tip": (row.get("sds_tip") or "").strip(),
                "price_ref": (row.get("price_ref") or "").strip(),
            })
    _CACHE = items
    return items


def find_hazards(text: str) -> List[Dict[str, Any]]:
    """在条件文本中匹配高危试剂（词边界匹配，避免 H2 命中 H2SO4）。"""
    text = text or ""
    found: List[Dict[str, Any]] = []
    seen = set()
    for item in _load():
        for rx in item.get("patterns") or []:
            if rx.search(text):
                if item["name"] not in seen:
                    seen.add(item["name"])
                    found.append(dict(item))
                break
    return found


def hazard_level_issue(hz: Dict[str, Any]) -> str:
    return "red" if hz.get("level") in _HIGH_LEVELS else "yellow"
