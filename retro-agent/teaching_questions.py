# -*- coding: utf-8 -*-
"""PCK 启发式提问（Teaching Questions）。

把“路线评价”变成“导师式提问”：结合安全检测结果、实验条件表、
学时预算与课程章节，生成面向本科生的追问，引导学生自己做判断。

重要约束：所有问题都只针对「实验条件表第一条（选中的推荐路线）」，
安全提示也取与该路线同一 rank 的安全报告；旧版取全局第一条 red 路线，
会把引擎另一条路线的错误安到推荐路线上（肉桂酸测试里就出现了
“Perkin/臭氧解路线”的思考题引用 KMnO4 氧化二烯的问题）。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

_CHAPTER_HINT = {
    2: "烷烃与自由基卤代", 4: "卤代烃与有机金属试剂", 5: "烯烃/炔烃与加成",
    6: "芳香烃与亲电取代", 7: "醇/酚/醚", 8: "环氧化物开环",
    9: "醛酮/羧酸及其衍生物", 10: "胺与含氮化合物", 11: "杂环",
}


def _first(items: List[Dict[str, Any]], level: Optional[str] = None) -> Optional[Dict[str, Any]]:
    for item in items:
        if level is None or item.get("level") == level:
            return item
    return None


def _step_label(issue: Dict[str, Any]) -> str:
    """安全报告里 multi-step 的问题同时带逆推步号与正向步号，这里用正向步号。"""
    if issue.get("route_level") or issue.get("step_forward") == 0:
        return "路线级"
    step = issue.get("step_forward") or issue.get("step") or "?"
    return f"第 {step} 步"


def build_teaching_questions(
    result: Dict[str, Any],
    safety_report: Optional[Dict[str, Any]] = None,
    experiment_design: Optional[Dict[str, Any]] = None,
    lab: Optional[Dict[str, Any]] = None,
    available_hours: Optional[float] = None,
    lang: str = "zh",
) -> Dict[str, Any]:
    """生成本次查询的启发式问题（3–6 条）。"""
    safety_report = safety_report or {}
    experiment_design = experiment_design or {}
    lab = lab or {}
    questions: List[str] = []

    data = (result.get("planning_result") or {}).get("data") or {}
    constraints = data.get("query_constraints") or {}
    preferred_smiles = constraints.get("preferred_reactants") or []

    design_routes = experiment_design.get("routes") or []
    best_design = design_routes[0] if design_routes else {}

    # 只取与推荐路线同一条的安全报告；找不到时再退回第一条
    safety_routes = safety_report.get("routes") or []
    best_rank = best_design.get("rank")
    selected_safety = next((r for r in safety_routes if r.get("rank") == best_rank), None)
    if selected_safety is None and safety_routes:
        selected_safety = safety_routes[0]
    issues = (selected_safety or {}).get("issues") or []
    red = _first(issues, "red")
    yellow = _first(issues, "yellow")

    # 1) 安全红线 / 隐患 → 引导思考“为什么不行、怎么改”（只针对推荐路线）
    issue = red or yellow
    if issue:
        step_label = _step_label(issue)
        if issue.get("route_level"):
            questions.append(
                f"同学，先看这条路线本身：{issue.get('message', '')}"
                f"你觉得这条路线能回答“从指定起始原料出发”的问题吗？"
                f"如果不能，你会换成哪条路线，为什么？"
            )
        elif red:
            questions.append(
                f"同学，先看{step_label}：{issue.get('message', '')}"
                f"你觉得直接按这个条件做，瓶子里首先会发生什么反应？"
                f"如果先做保护基（{issue.get('suggestion', '保护后再试')}），路线要增加哪一步？"
            )
        else:
            questions.append(
                f"{step_label}的条件有一个隐患：{issue.get('message', '')}"
                f"你会怎样通过控制温度、当量或换试剂来避免它？"
            )

    # 2) 起始原料约束 → 推荐路线是否真的用到了指定原料
    if preferred_smiles and best_design.get("matches_preferred_reactants") == []:
        questions.append(
            f"你指定从「{', '.join(preferred_smiles)}」出发，但这条推荐路线并没有用到它。"
            f"你会怎么修改路线设计，或者怎样向同学解释“路线没到达指定原料”意味着什么？"
        )

    # 3) 设备/实验室条件 → 引导“我们实验室能不能做”
    equipment_gaps = best_design.get("equipment_gaps") or []
    if equipment_gaps:
        questions.append(
            f"这条路线需要「{equipment_gaps[0]}」，但咱们实验室档案里没有这项设备。"
            f"你能想到哪些替代方法（例如换还原剂、换保护基策略、分步操作）？"
        )

    # 4) 学时预算 → 引导“怎么安排实验”
    total_hours = best_design.get("total_hours")
    if available_hours and total_hours:
        if total_hours > float(available_hours):
            questions.append(
                f"你这次只有 {available_hours:g} 学时，而这条 {len(best_design.get('steps') or [])} 步路线预计要 "
                f"{total_hours:g} 学时。你会先做哪一步？剩下的怎么拆到下一次实验？"
            )
        else:
            questions.append(
                f"这条路线预计 {total_hours:g} 学时，在你 {available_hours:g} 学时的预算内。"
                f"如果中途某一步失败，你的备选方案是什么？"
            )

    # 5) 课程/机理 → 引导回扣教材
    chapters: List[int] = []
    for row in best_design.get("steps") or []:
        chapter = row.get("chapter")
        if chapter and chapter not in chapters:
            chapters.append(chapter)
    if chapters:
        chapter = chapters[0]
        rxn = (best_design.get("steps") or [{}])[0].get("reaction_type") or "该步反应"
        questions.append(
            f"这条路线第 1 步用到了第 {chapter} 章的「{rxn}」（{_CHAPTER_HINT.get(chapter, '相关章节')}）。"
            f"你还记得它的反应机理吗？为什么这一步要放在路线开头而不是最后？"
        )

    # 6) 横向对比 → 引导“选哪条路线、为什么”
    if len(design_routes) >= 2:
        first, second = design_routes[0], design_routes[1]
        diff = "步数更少" if len(first.get("steps", [])) < len(second.get("steps", [])) else "步骤更多"
        hint = (issue or {}).get("message", "条件更苛刻")[:40]
        constraint_note = ""
        if preferred_smiles and second.get("matches_preferred_reactants") == []:
            constraint_note = "而且路线 B 没有到达你指定的起始原料；"
        questions.append(
            f"路线 A（{len(first.get('steps', []))} 步，约 {first.get('total_hours', '?')} 学时）比路线 B（{len(second.get('steps', []))} 步，"
            f"约 {second.get('total_hours', '?')} 学时）{diff}，但路线 A 存在：{hint}…。{constraint_note}"
            f"如果是你给同学推荐，会选哪条？理由是什么？"
        )

    # 7) 后处理/表征理解
    if best_design.get("steps"):
        row = best_design["steps"][0]
        if row.get("workup"):
            questions.append(
                f"按条件表，第 1 步反应完后要做：{row['workup'].split('，')[0]}…。"
                f"你觉得这一步为什么必要？如果省略，对产物纯度和产率会有什么影响？"
            )

    # 高危试剂：把"保护基"模板问题替换为防护/替代提问
    try:
        _has_hazard = any(
            it.get("code") == "HAZARD_REAGENT"
            for r in (safety_report.get("routes") or [])
            for it in (r.get("issues") or [])
        )
        if _has_hazard:
            for i, qtext in enumerate(questions):
                if "如果先做保护基" in qtext:
                    head = qtext.split("你觉得")[0]
                    questions[i] = (
                        head + "对照实验室条件，你会采取哪些防护措施？"
                        "有没有更安全的替代试剂，既能完成同样转化、又能降低风险？"
                    )
                    break
    except Exception:
        pass

    return {
        "questions": questions[:6],
        "note": "以上问题由规则根据本次推荐路线自动生成，用于引导学生思考；教师可自行增删。",
    }
