# -*- coding: utf-8 -*-
"""库存标注：实验室档案（实验室有/无/禁用/未登记）+ 商业可购（引擎 in_stock）。

- 实验室库存来自设置页④实验室档案：reagents 列表（name/status）与 solvents_in_stock；
- 可购性来自引擎的商业试剂库（leaf_reactants[].in_stock），只对分子/SMILES 有效；
- 试剂名（条件文本中的名称）无法判断商业可购，只标实验室状态。
"""
from __future__ import annotations

import csv
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from config_store import get_lab_profile
except Exception:  # pragma: no cover
    get_lab_profile = None

_HERE = Path(__file__).resolve().parent

_NAMES_ZH: Dict[str, str] = {}
_NAMES_EN: Dict[str, str] = {}


def _load_names() -> None:
    global _NAMES_ZH, _NAMES_EN
    if _NAMES_ZH:
        return
    for fname, target in (("common_names_zh.csv", _NAMES_ZH), ("common_names.csv", _NAMES_EN)):
        path = _HERE / fname
        if not path.exists():
            continue
        try:
            with path.open("r", encoding="utf-8") as fh:
                reader = csv.reader(fh)
                next(reader, None)
                for row in reader:
                    if len(row) >= 2:
                        target[row[0].strip()] = row[1].strip()
        except Exception:
            pass


def _lab() -> Dict[str, Any]:
    if get_lab_profile is None:
        return {}
    try:
        return get_lab_profile() or {}
    except Exception:
        return {}


def _reagent_status() -> Dict[str, str]:
    lab = _lab()
    out: Dict[str, str] = {}
    for item in lab.get("reagents") or []:
        if isinstance(item, dict) and item.get("name"):
            status = str(item.get("status") or "有").strip()
            out[str(item["name"]).strip()] = "禁用" if status in ("禁用", "banned", "否") else status
    for name in lab.get("solvents_in_stock") or []:
        name = str(name).strip()
        if name:
            out.setdefault(name, "有")
    return out


def _common_name(smiles: str) -> str:
    _load_names()
    return _NAMES_ZH.get(smiles) or _NAMES_EN.get(smiles) or ""


def lookup_smiles(smiles: str) -> Dict[str, Any]:
    """返回 {name, lab_status}。lab_status: 有/需采购/禁用/未登记。"""
    name = _common_name(smiles)
    status_map = _reagent_status()
    lab_status = "未登记"
    for key in (name, smiles):
        if key and key in status_map:
            lab_status = status_map[key]
            break
    return {"name": name, "lab_status": lab_status}


# 常见试剂/溶剂别名（条件文本里常用分子式/英文缩写，实验室档案用中文名）
_ALIASES = {
    "h2so4": "浓硫酸", "硫酸": "浓硫酸", "conc. h2so4": "浓硫酸",
    "kmno4": "高锰酸钾", "k2cr2o7": "重铬酸钾", "cro3": "三氧化铬", "cr(vi)": "三氧化铬",
    "hno3": "硝酸", "hcl": "盐酸", "naoh": "氢氧化钠", "koh": "氢氧化钾",
    "h2o2": "过氧化氢", "naocl": "次氯酸钠", "naclo2": "亚氯酸钠", "naio4": "高碘酸钠",
    "ch2cl2": "二氯甲烷", "dcm": "二氯甲烷", "chcl3": "三氯甲烷",
    "thf": "四氢呋喃", "dmf": "N,N-二甲基甲酰胺", "dmso": "二甲基亚砜",
    "etoac": "乙酸乙酯", "ea": "乙酸乙酯", "et2o": "乙醚", "ether": "乙醚",
    "meoh": "甲醇", "etoh": "乙醇", "etoH": "乙醇", "et2o": "乙醚",
    "ac2o": "乙酸酐", "aco2": "乙酸酐", "ch3coona": "乙酸钠", "naoac": "乙酸钠",
    "pyridine": "吡啶", "et3n": "三乙胺", "tea": "三乙胺", "dipea": "二异丙基乙胺",
    "pocl3": "三氯氧磷", "socl2": "氯化亚砜", "pcl3": "三氯化磷",
    "nah2po4": "磷酸二氢钠", "na2hpo4": "磷酸氢二钠", "nahco3": "碳酸氢钠",
    "na2co3": "碳酸钠", "k2co3": "碳酸钾", "cs2co3": "碳酸铯", "tbuok": "叔丁醇钾",
    "nah": "氢化钠", "lda": "二异丙基氨基锂", "n-buli": "正丁基锂", "n-buLi": "正丁基锂",
    "nabh4": "硼氢化钠", "lialh4": "氢化铝锂", "pd/c": "钯碳", "pd-c": "钯碳",
    "mcpba": "间氯过氧苯甲酸", "h2so4": "浓硫酸", "h2o": "水",
}


def _alias_hits(text: str, status_map: Dict[str, str]) -> List[Dict[str, str]]:
    lowered = (text or "").lower()
    hits: List[Dict[str, str]] = []
    seen = set()
    for alias, lab_name in _ALIASES.items():
        if lab_name in status_map and lab_name not in seen and alias.lower() in lowered:
            seen.add(lab_name)
            hits.append({"name": lab_name, "status": status_map[lab_name]})
    return hits


def lookup_text(text: str) -> List[Dict[str, str]]:
    """在一段条件文本里找出实验室档案中的试剂/溶剂名及其状态。"""
    text = text or ""
    status_map = _reagent_status()
    found: List[Dict[str, str]] = []
    seen = set()
    for name, status in sorted(status_map.items(), key=lambda kv: -len(kv[0])):
        if len(name) < 2:
            continue
        if name in text and name not in seen:
            seen.add(name)
            found.append({"name": name, "status": status})
    for hit in _alias_hits(text, status_map):
        if hit["name"] not in seen:
            seen.add(hit["name"])
            found.append(hit)
    return found


def summarize_text(text: str) -> str:
    """给路线图/条件表用的一行库存摘要（仅实验室档案）。"""
    found = lookup_text(text)
    if not found:
        return "未登记"
    yes = sum(1 for x in found if x["status"] == "有")
    need = [x["name"] for x in found if x["status"] not in ("有", "禁用")]
    ban = [x["name"] for x in found if x["status"] == "禁用"]
    parts = [f"实验室有 {yes}/{len(found)}"]
    if need:
        parts.append("缺：" + "、".join(need[:3]))
    if ban:
        parts.append("禁用：" + "、".join(ban[:2]))
    return " · ".join(parts)


def reagent_status_list(names: List[str]) -> List[Dict[str, str]]:
    status_map = _reagent_status()
    out = []
    for name in names:
        name = str(name or "").strip()
        if not name:
            continue
        out.append({"name": name, "status": status_map.get(name, "未登记")})
    return out
