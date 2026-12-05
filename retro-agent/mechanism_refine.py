# -*- coding: utf-8 -*-
"""机理图驱动的路线精修层。

Retro-Learn 先产生候选路线；这里逐步匹配机理图，按“机理覆盖度”挑选
最扎实的一条，并把校验结果写回 data["mechanism_refinement"]。
只改变“选哪条”，不改变模板引擎的断键结果。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

import mechanism_lib


def _relevant(item: Dict[str, Any], groups: set) -> bool:
    """机理图的官能团（或关联官能团）是否与产物对得上。"""
    g = item.get("group") or ""
    if g and g in groups:
        return True
    rel = item.get("related") or ""
    for part in re.split(r"[/、,，]", rel):
        part = part.strip()
        if not part or part in ("—", "-", "无"):
            continue
        if any(part in x or x in part for x in groups):
            return True
    return False


def _route_steps(route: Dict[str, Any], target: str) -> List[Dict[str, Any]]:
    steps = route.get("steps_history") or route.get("steps") or []
    if isinstance(steps, list) and steps:
        return list(reversed(steps))
    react = ".".join(x.get("smiles", "") for x in (route.get("reactants") or []) if isinstance(x, dict))
    if not react:
        return []
    return [{
        "target_smiles": target,
        "expanded_smiles": react,
        "reaction_condition": route.get("reaction_condition") or [],
        "reaction_type": route.get("reaction_type") or "",
        "reaction_template": route.get("reaction_template") or "",
    }]


def _stock_ratio(route: Dict[str, Any]) -> float:
    leaves = route.get("leaf_reactants") or []
    if leaves:
        return sum(1 for x in leaves if x.get("in_stock")) / len(leaves)
    reactants = route.get("reactants") or []
    if reactants:
        return sum(1 for x in reactants if x.get("in_stock")) / len(reactants)
    return 0.0


def evaluate(route: Dict[str, Any], target: str) -> Dict[str, Any]:
    steps = _route_steps(route, target)
    covered = strong = 0
    missing: List[int] = []
    labels: List[Dict[str, Any]] = []
    for idx, step in enumerate(steps, 1):
        items = mechanism_lib.match_step(step, limit=1)
        groups = set()
        try:
            groups = mechanism_lib._fg_groups(step.get("target_smiles") or "")
        except Exception:
            groups = set()
        if items:
            item = items[0]
            score = int(item.get("score") or 0)
            ok = score >= 5 and (_relevant(item, groups) or score >= 15)
            if ok:
                covered += 1
                if score >= 10 and _relevant(item, groups):
                    strong += 1
                labels.append({"step": idx, "title": item["title"], "score": score})
                continue
        missing.append(idx)
        labels.append({"step": idx, "title": "", "score": 0})

    total = len(steps) or 1
    stock = _stock_ratio(route)
    engine_score = sum(float(s.get("step_score") or 0) for s in steps) / max(1, len(steps))
    fitness = (
        100.0 * covered / total          # 机理覆盖率优先
        + 10.0 * strong / total          # 强匹配（模板族/官能团变化直接对上）
        + 5.0 * stock                    # 原料可得性
        - 0.5 * max(0, len(steps) - 3)   # 过长路线轻微惩罚
    )
    return {
        "fitness": round(fitness, 2),
        "covered": covered,
        "strong": strong,
        "total": len(steps),
        "missing_steps": missing,
        "stock": round(stock, 2),
        "engine_score": round(engine_score, 3),
        "retron": 1 if route.get("source") == "retron" else 0,
        "steps": labels,
    }


def refine(planning_result: Dict[str, Any]) -> Dict[str, Any]:
    data = planning_result.setdefault("data", {})
    routes = data.get("all_routes") or data.get("retrosynthesis_routes") or []
    target = (data.get("target_molecule") or {}).get("smiles", "")
    if not routes:
        data["mechanism_refinement"] = {
            "covered": 0, "strong": 0, "total": 0, "missing_steps": [],
            "coverage_text": "未生成候选路线，无法做机理校验。",
            "chosen_rank": None,
        }
        return data["mechanism_refinement"]

    scored = []
    for idx, route in enumerate(routes):
        detail = evaluate(route, target)
        detail["_route"] = route
        detail["_order"] = idx
        scored.append(detail)

    # 机理覆盖 → 强匹配 → 原料可得 → 步数少
    scored.sort(key=lambda x: (
        -x["retron"],
        -(x["covered"] / max(1, x["total"])),
        -(x["strong"] / max(1, x["total"])),
        -x["stock"],
        x["total"],
        -x["engine_score"],
        x["_order"],
    ))
    best = scored[0]
    chosen = best["_route"]

    if data.get("all_routes"):
        data["all_routes"] = [chosen]
    if data.get("retrosynthesis_routes"):
        data["retrosynthesis_routes"] = [chosen]

    text = f"机理校验：{best['covered']}/{best['total']} 步有对应机理图"
    if best["strong"]:
        text += f"（强匹配 {best['strong']} 步）"
    if best["missing_steps"]:
        text += "；第 " + "、".join(str(x) for x in best["missing_steps"]) + " 步暂无机理图"
    else:
        text += "；每一步都有机理依据"

    refinement = {
        "covered": best["covered"],
        "strong": best["strong"],
        "total": best["total"],
        "missing_steps": best["missing_steps"],
        "stock": best["stock"],
        "steps": best["steps"],
        "coverage_text": text,
        "chosen_rank": chosen.get("route_rank") or 1,
    }
    data["mechanism_refinement"] = refinement
    return refinement
