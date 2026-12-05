# -*- coding: utf-8 -*-
"""结果增强层：只保留官能团策略与机理图；评分/安全/条件表/报告已移除。"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

try:
    import fg_strategy
except Exception:  # pragma: no cover
    fg_strategy = None

try:
    import mechanism_lib
except Exception:  # pragma: no cover
    mechanism_lib = None

USER_OUTPUT_DIR = Path(__file__).resolve().parent / "user_output"


def attach_experiment_layer(
    result: dict,
    output_dir: Path,
    available_hours: Optional[float],
    language: str,
    with_manual: bool = True,
) -> None:
    """补上官能团策略与逐步机理图。"""
    try:
        plan_data = ((result.get("planning_result") or {}).get("data")) or {}
        if not plan_data.get("retro_strategy"):
            smiles = (plan_data.get("target_molecule") or {}).get("smiles") or ""
            if smiles and fg_strategy is not None:
                plan_data["retro_strategy"] = fg_strategy.analyze(smiles)
        if plan_data.get("retro_strategy"):
            result["retro_strategy"] = plan_data["retro_strategy"]
        if plan_data.get("mechanism_refinement"):
            result["mechanism_check"] = plan_data["mechanism_refinement"]
        if plan_data.get("skeleton_analysis"):
            result["skeleton_analysis"] = plan_data["skeleton_analysis"]
        if plan_data.get("retron_analysis"):
            result["retron_analysis"] = plan_data["retron_analysis"]
    except Exception:
        pass

    try:
        result["mechanism_hits"] = mechanism_lib.match_result(result) if mechanism_lib else []
    except Exception:
        result["mechanism_hits"] = []

    result["available_hours"] = available_hours


def generate_manual_now(result: dict, output_dir: Path) -> str:
    """实验预习报告已移除。"""
    return ""
