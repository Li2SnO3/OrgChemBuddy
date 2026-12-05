"""对话服务：把一轮用户输入分派到 5 条执行路径。

new_target  换目标分子 / 首轮           → 完整查询（引擎 + 实验层）→ 新版本
revise      只改约束（步数/起点/碳数/章节）→ 重跑引擎              → 新版本
edit        改某几步 / 换路线           → 模型改写 + RDKit 校验 + 重绘 → 新版本
explain     只问问题                   → 直接回答，不动路线、不产版本
revert      回到旧版本                 → 切版本指针
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

import conversation_store as store
import profile
import llm_client
import route_edit
from pipeline import finalize_result, render_route_view, run_query
from result_layer import USER_OUTPUT_DIR

ROUTER_SYSTEM = (
    "你是逆合成教学系统的对话路由器。根据用户这句话和当前上下文，判断他想做什么，"
    "并抽取约束。只输出 JSON，不要解释。"
)

ROUTER_RULES = """\
分类（intent）：
- new_target：换了目标分子（或这是第一轮）。
- revise：只改约束——步数、起始原料、碳数上限、章节、可用学时；不要求逐步骤改动。
- edit：要求修改具体某一步/某几步，或换试剂、换条件、换一条路线。
- explain：只是提问、求解释、要学习建议、要现象/机理说明；没有要求改路线。
- revert：明确要求回到之前的某个版本（例如「回到 v2」「刚才那版」）。
- unknown：确实无法判断。

判定 edit 的关键：句子里出现「换成 / 改成 / 改用 / 替换 / 不用 / 别用 / 去掉 / 删掉 /
换一条 / 加一步」并且指向路线里的试剂、条件、步骤或整条路线。
判定 revise 的关键：只动「步数上限 / 起始原料 / 碳数 / 章节 / 学时」，不涉及具体某一步怎么做。

示例：
- 「第 2 步别用格氏试剂，换成 Wittig」→ edit，target_step=S2
- 「第 1 条路线里溴乙烷换成碘乙烷」→ edit，route_index=1
- 「整条换一条路线」→ edit，allow_rewrite=true
- 「步数改成 2」→ revise，step_count=2
- 「从甲苯出发」→ revise，preferred_names=["甲苯"]
- 「为什么第 3 步要加硫酸」→ explain
- 「回到 v2」→ revert，revert_to=v2

抽取字段（没有就留 null / 空数组，不要猜）：
- target：用户要合成的目标分子（名称或 SMILES）
- step_count：整数
- preferred_reactants / preferred_names：起始原料
- database：碳数限制对应 emol_under_3_carbons / emol_under_4_carbons / emol_under_5_carbons / emol_under_6_carbons / emol_under_0_carbons
- avoid：用户明确不想用的试剂或条件（如 格氏试剂、无水无氧、低温）
- edit_instruction：把用户要求改写成一句给化学编辑器的指令（保留「第2步」这类定位）
- target_step：要改的步骤编号，如 S2（没说就 null）
- route_index：单步模式下要改第几条候选方案（整数，没说就 null）
- allow_rewrite：用户要求「整条换一条路线」时为 true
- revert_to：形如 v2
- reply_hint：一句话说明你判断的依据
"""

ROUTER_JSON = """\
{"intent":"new_target|revise|edit|explain|revert|unknown",
 "target":null,"step_count":null,
 "preferred_reactants":[],"preferred_names":[],"database":null,"avoid":[],
 "edit_instruction":null,"target_step":null,"route_index":null,"allow_rewrite":false,
 "revert_to":null,"reply_hint":""}
"""

EXPLAIN_SYSTEM = (
    "你是有机化学教学助手。只依据给出的路线与实验信息回答，不要编造新路线或新数据。"
    "回答要具体：引用步骤编号、试剂、条件，并说明原因。若用户想改路线，提醒他说"
    "「把第 N 步改成……」。用中文，300 字以内，可用简短 markdown 列表。"
)


# ── 工具 ───────────────────────────────────────────────────────────


def _now_stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _recent_turns(conv: Dict[str, Any], limit: int = 4) -> str:
    turns = [t for t in conv.get("turns") or [] if t.get("role") in ("user", "assistant")]
    lines = []
    for turn in turns[-limit:]:
        who = "用户" if turn["role"] == "user" else "助手"
        text = (turn.get("text") or "").replace("\n", " ").strip()
        lines.append(f"{who}：{text[:160]}")
    return "\n".join(lines) if lines else "（无）"


def _state_lines(state: Dict[str, Any]) -> str:
    bits = []
    if state.get("target_name") or state.get("target_smiles"):
        bits.append(f"目标={state.get('target_name') or state.get('target_smiles')}")
    if state.get("step_count"):
        bits.append(f"步数上限={state['step_count']}")
    if state.get("preferred_names"):
        bits.append(f"起始原料={'、'.join(state['preferred_names'])}")
    elif state.get("preferred_reactants"):
        bits.append(f"起始原料={'、'.join(state['preferred_reactants'])}")
    if state.get("database") and state["database"] != "emol_under_0_carbons":
        bits.append(f"碳数库={state['database']}")
    if state.get("chapters"):
        bits.append(f"章节={state['chapters']}")
    if state.get("available_hours"):
        bits.append(f"学时={state['available_hours']}")
    if state.get("avoid"):
        bits.append(f"避用={'、'.join(state['avoid'])}")
    return "；".join(bits) if bits else "（尚未确定）"


def _carbon_hint(database: Optional[str]) -> Optional[str]:
    mapping = {
        "emol_under_3_carbons": "只使用不超过 3 个碳的原料",
        "emol_under_4_carbons": "只使用不超过 4 个碳的原料",
        "emol_under_5_carbons": "只使用不超过 5 个碳的原料",
        "emol_under_6_carbons": "只使用不超过 6 个碳的原料",
    }
    return mapping.get(database or "")


def compose_message(state: Dict[str, Any]) -> str:
    """把结构化约束拼成引擎那套自然语言（解析器就是靠这句话工作的）。"""
    target = state.get("target_name") or state.get("target_smiles") or ""
    steps = int(state.get("step_count") or 1)
    names = state.get("preferred_names") or []
    smiles = state.get("preferred_reactants") or []
    carbon = _carbon_hint(state.get("database"))

    if names and not smiles:
        smiles = _resolve_names(names)
        if smiles:
            state["preferred_reactants"] = list(smiles)

    if names or smiles:
        label = "、".join(names) if names else "、".join(smiles)
        hint = f"（SMILES: {', '.join(smiles)}）" if smiles else ""
        msg = f"从 {label}{hint} 出发，合成 {target}"
        if steps:
            msg += f"，{steps} 步以内"
    elif steps > 1:
        msg = f"{steps} 步以内合成 {target}"
    else:
        msg = f"对 {target} 进行逆合成分析"
    if carbon:
        msg += f"（{carbon}）"
    if state.get("avoid"):
        msg += f"，不要使用 {'、'.join(state['avoid'])}"
    return msg


def _resolve_names(names: List[str]) -> List[str]:
    """把「甲苯」这类名字解析成 SMILES；失败就算了，让解析器自己想办法。"""
    try:
        from chem_resolution import resolve_identifier_list

        resolved, _unresolved = resolve_identifier_list(list(names))
        return [s for s in resolved if s]
    except Exception:
        return []


def _version_entry(conv: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    vid = conv.get("current_version")
    for v in conv.get("versions") or []:
        if v.get("id") == vid:
            return v
    return None


def _summarize(result: Dict[str, Any]) -> Dict[str, Any]:
    data = ((result or {}).get("planning_result") or {}).get("data") or {}
    mode = data.get("mode")
    if mode == "multi_step":
        route = data.get("recommended_route") or {}
        raw = route.get("steps")
        steps = raw if isinstance(raw, list) else (route.get("steps_history") or [])
        leaves = route.get("leaf_reactants") or []
        in_stock = sum(1 for l in leaves if l.get("in_stock"))
        return {
            "mode": mode,
            "steps": len(steps),
            "routes": len(data.get("all_routes") or []),
            "leaves": len(leaves),
            "in_stock": in_stock,
        }
    routes = data.get("retrosynthesis_routes") or []
    return {
        "mode": mode or "single_step",
        "steps": 1,
        "routes": len(routes),
        "leaves": len([r for r in (routes[0].get("reactants") if routes else []) or []]),
        "in_stock": None,
    }


# ── 规则前置判定（比让模型猜更稳，也更省一次调用） ─────────────────

_REVERT_RE = re.compile(r"(?:回到|退回|撤销|返回|上一版|上个版本|刚才那版)\s*(v\d+)?", re.I)
_STEP_REF_RE = re.compile(r"第\s*(\d+)\s*(步|条)")
_STEP_COUNT_RE = re.compile(r"(?:改成|改为|只要|只需|限制到|限制为|最多|变成)?\s*(\d+)\s*步(?:以内|内)?")
_EDIT_VERB_RE = re.compile(
    r"换成|改成|改用|替换|不要用|不用|别用|去掉|删掉|换一条|换个|重新设计|加一步|多一步|少一步|改条件"
)
_QUESTION_RE = re.compile(r"为什么|为啥|怎么|如何|是否|能不能|可以吗|吗？|吗\?|解释|原理|机理|原因|区别|？|\?")
_START_RE = re.compile(r"从\s*([^\s，,。；;]{1,24}?)\s*(?:出发|开始|起始原料)")
_CARBON_RE = re.compile(r"(?:不超过|少于|小于|至多|≤|<=)\s*(\d+)\s*个?\s*碳")


def prefilter(message: str) -> Optional[Dict[str, Any]]:
    """高置信度的规则判定；命中就跳过模型路由，避免把「改第2步」误判成提问。"""
    msg = message.strip()

    m = _REVERT_RE.search(msg)
    if m:
        return {"intent": "revert", "revert_to": m.group(1)}

    # 问句优先：带「为什么/怎么/吗/？」且没有明确的改写动词 → 只回答，不动路线
    if _QUESTION_RE.search(msg) and not _EDIT_VERB_RE.search(msg):
        return {"intent": "explain", "reply_hint": "规则命中：提问"}

    m = _STEP_REF_RE.search(msg)
    if m:
        n = int(m.group(1))
        hint = {"intent": "edit", "target_step": f"S{n}", "reply_hint": "规则命中：指定步骤"}
        if m.group(2) == "条":
            hint["route_index"] = n
            hint["target_step"] = None
        return hint

    # 「从甲苯出发，2 步」这类同时含起点和步数的，两个字段都要抓
    m = _START_RE.search(msg)
    if m:
        hint = {"intent": "revise", "preferred_names": [m.group(1)], "reply_hint": "规则命中：起始原料"}
        sc = _STEP_COUNT_RE.search(msg)
        if sc:
            hint["step_count"] = int(sc.group(1))
        cb = _CARBON_RE.search(msg)
        if cb:
            hint["database"] = f"emol_under_{int(cb.group(1))}_carbons"
        return hint

    if _STEP_COUNT_RE.search(msg) and "第" not in msg:
        n = int(_STEP_COUNT_RE.search(msg).group(1))
        return {"intent": "revise", "step_count": n, "reply_hint": "规则命中：步数约束"}

    m = _CARBON_RE.search(msg)
    if m:
        n = int(m.group(1))
        return {"intent": "revise", "database": f"emol_under_{n}_carbons", "reply_hint": "规则命中：碳数上限"}

    if _EDIT_VERB_RE.search(msg):
        hint: Dict[str, Any] = {"intent": "edit", "reply_hint": "规则命中：改写指令"}
        if re.search(r"换一条|换条|重新设计|整条|另一条", msg):
            hint["allow_rewrite"] = True
        return hint

    return None


# ── 路由 ───────────────────────────────────────────────────────────


def classify(conv: Dict[str, Any], message: str) -> Dict[str, Any]:
    forced = prefilter(message)
    if forced is not None:
        return forced

    current = store.current_result(conv)
    chain_text = "（尚未生成路线）"
    target = conv["state"].get("target_smiles") or ""
    if current:
        mode, chain, target = route_edit.chain_from_result(current)
        chain_text = route_edit.describe_chain(chain)

    prompt = (
        f"目标分子：{target or '未确定'}\n"
        f"当前路线（正向）：\n{chain_text}\n\n"
        f"当前约束：{_state_lines(conv['state'])}\n"
        f"已有版本：{', '.join(v['id'] for v in conv.get('versions') or []) or '无'}\n"
        f"最近对话：\n{_recent_turns(conv)}\n\n"
        f"本轮用户输入：{message}\n\n"
        f"{ROUTER_RULES}\n输出 JSON：\n{ROUTER_JSON}"
    )
    try:
        data = llm_client.chat_json(ROUTER_SYSTEM, prompt, temperature=0.0, timeout=90)
    except llm_client.LLMError as exc:
        return {"intent": "error", "reply": str(exc)}
    intent = str(data.get("intent") or "unknown").strip()
    if intent not in {"new_target", "revise", "edit", "explain", "revert", "unknown"}:
        intent = "unknown"
    data["intent"] = intent
    return data


# ── 各分支 ─────────────────────────────────────────────────────────


def _search(conv: Dict[str, Any], message: str, *, intent: str) -> Dict[str, Any]:
    """new_target / revise 共用：跑一次完整查询并落地新版本。"""
    state = conv["state"]
    chapters = state.get("chapters") or None
    hours = state.get("available_hours")
    result = run_query(
        message,
        chapters=chapters,
        available_hours=hours,
        lang=state.get("language") or "zh",
    )

    if result.get("status") != "success":
        reply = result.get("message") or "无法解析这个请求，请补充目标分子（SMILES 或名称）。"
        return {"intent": intent, "reply": reply, "result": None}

    resolved = result.get("resolved_request") or {}
    parsed = result.get("parsed_request") or {}
    new_pref = resolved.get("preferred_reactants") or []
    new_names = parsed.get("preferred_reactant_names") or []
    state.update(
        {
            "target_smiles": resolved.get("target_smiles") or state.get("target_smiles"),
            "target_name": parsed.get("target_name") or state.get("target_name"),
            "step_count": resolved.get("step_count") or state.get("step_count"),
            "preferred_reactants": new_pref or state.get("preferred_reactants") or [],
            "preferred_names": new_names or state.get("preferred_names") or [],
            "database": resolved.get("database") or state.get("database"),
        }
    )
    if not new_pref:
        # 解析器没抓住起点约束：清掉名字，避免界面一直显示一个没生效的约束
        state["preferred_reactants"] = []
        state["preferred_names"] = []

    summary = _summarize(result)
    if summary["mode"] == "multi_step":
        note = f"{summary['steps']} 步路线" + (f"（{summary['routes']} 条候选）" if summary["routes"] > 1 else "")
        body = (
            f"已生成 **{note}**，共 {summary['routes']} 条候选。"
            f"\n- 步数：{summary['steps']}"
            f"\n- 起始原料在库：{summary['in_stock']}/{summary['leaves']}"
        )
        if state.get("preferred_names"):
            body += f"\n- 指定起点：{'、'.join(state['preferred_names'])}"
    else:
        body = f"已生成 **{summary['routes']} 条单步切断方案**："
        data = result["planning_result"]["data"]
        for i, route in enumerate((data.get("retrosynthesis_routes") or [])[:3], start=1):
            reactants = " + ".join(r.get("smiles", "") for r in route.get("reactants") or [])
            cond = ", ".join(route.get("reaction_condition") or []) or "标准条件"
            body += f"\n{i}. {reactants} → 目标（{cond}）"

    body += "\n\n可以继续追问，例如「第 2 步换一种方法」「步数改成 2」「解释一下第 1 步」。"
    return {"intent": intent, "reply": body, "result": result}



# ── 化学选择性硬拦截（不依赖模型自觉）────────────────────────────
_JONES_RE = re.compile(r"jones|cro3|cr\(vi\)|k2cr2o7|na2cr2o7|高锰酸|kmno4|重铬酸|铬酸|三氧化铬", re.I)
_PEROXIDE_RE = re.compile(r"h2o2|过氧化氢|过氧", re.I)
_ENAL_SMARTS = "[CX3H1](=O)-[CX3]=[CX3]"
_ALKENE_SMARTS = "[CX3;!a]=[CX3;!a]"


def _chain_has_pattern(chain, smarts):
    try:
        from rdkit import Chem
        patt = Chem.MolFromSmarts(smarts)
        if patt is None:
            return False
        for step in chain:
            smis = list(step.get("reactants") or []) + [step.get("product") or ""]
            for s in smis:
                mol = Chem.MolFromSmiles(s or "")
                if mol is not None and mol.HasSubstructMatch(patt):
                    return True
    except Exception:
        pass
    return False


def _chemoselectivity_guard(chain, message: str):
    """返回拒绝文案或 None。"""
    text = message or ""
    if _JONES_RE.search(text) and _chain_has_pattern(chain, _ENAL_SMARTS):
        return (
            "这次改动**没有执行**：当前路线里含共轭醛（醛基 + C=C），"
            "而 Jones/Cr(VI)/KMnO4 类强氧化剂会同时进攻共轭双键（环氧化或氧化裂解），"
            "无法选择性地只把醛氧化成酸。\n\n"
            "如果确实要走氧化，建议用 **Pinnick 条件（NaClO2 + NaH2PO4 + 2-甲基-2-丁烯）**；"
            "或者先保护双键、分步氧化。路线保持原样。"
        )
    if _PEROXIDE_RE.search(text) and _chain_has_pattern(chain, _ALKENE_SMARTS):
        return (
            "这次改动**没有执行**：底物/中间体含 C=C，而 H2O2/过氧试剂可能对双键发生环氧化"
            "（类拜耳–维利格/过氧酸路径），会破坏共轭体系或产生环氧化物副产物。\n\n"
            "如果只想氧化醛，建议改用 **Pinnick（NaClO2 体系）**；"
            "如果目标是环氧化，请明确说“用 mCPBA 环氧化”，并确认这是你要的反应。路线保持原样。"
        )
    return None


def _edit(conv: Dict[str, Any], message: str, route: Dict[str, Any]) -> Dict[str, Any]:
    state = conv["state"]
    current = store.current_result(conv)
    if not current:
        return _search(conv, message, intent="new_target")

    mode, chain, target = route_edit.chain_from_result(current, int(route.get("route_index") or 1))
    branch_prefix = route.get("branch_prefix_index")
    if branch_prefix is not None:
        branch_prefix = int(branch_prefix)
        if branch_prefix < 0 or branch_prefix >= len(chain):
            return {
                "intent": "branch_switch",
                "reply": f"当前路线只有 {len(chain)} 步，找不到第 {branch_prefix + 1} 步；请重新选择步骤。",
                "result": None,
            }
    _refusal = _chemoselectivity_guard(chain, message or "")
    if _refusal:
        return {"intent": "edit", "reply": _refusal, "result": None}
    instruction = (route.get("edit_instruction") or message or "").strip()
    target_step = route.get("target_step")
    if branch_prefix is not None:
        target_step = f"S{branch_prefix + 1}"
    if target_step and target_step.lower() not in instruction.lower():
        instruction = f"{instruction}（只改 {target_step}）"

    allow_rewrite = bool(route.get("allow_rewrite"))
    preferred_for_edit = list(state.get("preferred_reactants") or [])
    avoid = state.get("avoid") or []
    if avoid:
        instruction += f"；不要使用 {'、'.join(avoid)}"

    step_limit = state.get("step_count") if mode == "multi_step" else None
    try:
        edited = route_edit.generate_edit(
            target,
            chain,
            instruction,
            step_limit=step_limit,
            preferred=preferred_for_edit,
            allow_rewrite=allow_rewrite,
            target_step=target_step,
            branch_prefix_index=branch_prefix,
        )
    except llm_client.LLMError as exc:
        return {"intent": "edit", "reply": f"改写失败：{exc}", "result": None}

    if not edited["ok"]:
        errors = "\n".join(f"- {e}" for e in edited["errors"])
        if branch_prefix is not None and any("只更换催化剂" in e for e in edited["errors"]):
            _old = chain[branch_prefix].get("product")
            return {
                "intent": "branch_switch",
                "reply": (
                    "这次**没有改成真正的支路**：模型只是把原来的反应换了一个催化剂/条件，"
                    f"第 {branch_prefix + 1} 步的产物仍然是 `{_old}`，下游还是同一条路。\n\n"
                    "支路切换要求从这一步的底物出发，换成一个**不同的中间体**，或改走一条不同的下游路线。"
                    "例如：不要先酯化，改成先还原成 PABA，再酯化。"
                ),
                "result": None,
            }
        _prefix_locked = any("前缀锁定" in e or "结构被改动了" in e for e in edited["errors"])
        if _prefix_locked:
            _step_hint = target_step or "该步骤"
            reply = (
                f"这次改动**没有应用**（前缀锁定保护）：你要求只改 **{_step_hint}**，"
                "但模型在改写时同时改动了前序步骤的结构。\n"
                f"{errors}\n\n"
                f"如果确实需要调整前序步骤，请明确说「改第 1 步」或「整条换一条路线」；"
                f"否则我可以再试一次，严格只改 {_step_hint}。"
            )
        else:
            reply = (
                "这次改写没有通过化学校验，**没有**覆盖原路线：\n"
                f"{errors}\n\n"
                "可以换个说法（例如指定新的试剂/条件），或者让我重新检索整条路线。"
            )
        return {"intent": "edit", "reply": reply, "result": None}

    # 禁止擅自把多步合并成一步（除非用户明确说“串联/一锅法”或选择“换一条路线”）
    try:
        import re as _re
    except Exception:
        _re = None
    wants_merge = bool(_re and _re.search(r"串联|一锅|合并|一步法|缩成一步|改成一步", message))
    if (
        mode == "multi_step"
        and branch_prefix is None
        and not allow_rewrite
        and not wants_merge
        and len(edited["steps"]) < len(chain)
    ):
        return {
            "intent": "edit",
            "reply": (
                f"这次改写把路线从 {len(chain)} 步压缩成了 {len(edited['steps'])} 步，"
                "为了保证每一步化学上可执行，系统没有采用。\n\n"
                "如果确实想合并步骤，请明确说「把第 2、3 步做成一锅法/串联反应」。"
            ),
            "result": None,
        }

    if not edited["changed"]:
        reason = edited.get("reason") or "模型没有给出可用的替换方案。"
        reply = (
            "这次**没有改动**任何步骤，路线保持原样：\n"
            f"> {reason}\n\n"
            "如果确实想换，可以指定得更具体（例如「第 2 步用 Pinnick（NaClO2）氧化」），"
            "或者说「整条换一条路线」让我重新设计。"
        )
        return {"intent": "edit", "reply": reply, "result": None}

    planning = route_edit.apply_to_planning(
        current["planning_result"], mode, edited["steps"], target, route_index=int(route.get("route_index") or 1)
    )
    out_dir = USER_OUTPUT_DIR / "agent_edits" / f"{_now_stamp()}_{uuid4().hex[:6]}"
    out_dir.mkdir(parents=True, exist_ok=True)
    planning_path = out_dir / "planning_result.json"
    planning_path.write_text(json.dumps(planning, indent=2, ensure_ascii=False), encoding="utf-8")
    view_path = out_dir / "route_view.html"
    render_route_view(planning_path, view_path, state.get("language") or "zh")

    result = json.loads(json.dumps(current, ensure_ascii=False))
    result["planning_result"] = planning
    result["output_dir"] = str(out_dir)
    result["viz_html"] = str(view_path) if view_path.exists() else None
    result["llm_edited"] = True
    result["cached"] = False
    result.pop("lab_manual_url", None)  # 旧版本的讲义已过期，按需重新生成
    result = finalize_result(
        result,
        out_dir,
        available_hours=state.get("available_hours"),
        lang=state.get("language") or "zh",
        with_manual=False,
    )

    changed = edited["changed"]
    note = edited["reason"] or f"改写 {', '.join(changed) or '路线'}"
    intent = "branch_switch" if branch_prefix is not None else "edit"
    entry = store.add_version(
        conv,
        result,
        note=note,
        intent=intent,
        changed_steps=changed,
        parent=conv.get("current_version"),
    )

    pretty_changed = "、".join(changed) if changed else "整条路线"
    requested = route.get("target_step")
    extra = [s for s in changed if requested and s != requested]
    if mode == "single_step":
        reply = f"已按你的要求改写 **第 {int(route.get('route_index') or 1)} 条候选方案**。"
    elif branch_prefix is not None:
        _substrate = " + ".join(str(s) for s in (chain[branch_prefix].get("reactants") or []))
        reply = (
            f"已保留第 {branch_prefix + 1} 步的底物 `{_substrate}`"
            f"（S1–S{branch_prefix} 不变），跳过原来的「{chain[branch_prefix].get('reaction_type') or '这一步'}」，"
            f"改走下游支路（{pretty_changed}）。"
        )
    elif requested and requested in changed:
        reply = f"已按你的要求改写 **{requested}**。"
    else:
        reply = f"已按你的要求改写 **{pretty_changed}**。"
    if extra:
        reply += f"（{('、'.join(extra))} 因为要维持原子守恒与前后衔接，一并调整了）"
    elif requested and requested in changed and len(changed) == 1 and mode == "multi_step":
        reply += "其余步骤原样保留。"
    if edited["reason"]:
        reply += f"\n\n**改动**：{edited['reason']}"
    reply += "\n\n**校验**：✓ SMILES 合法　✓ 原子守恒　✓ 步骤衔接　✓ 末端产物 = 目标分子"
    _locked = int(edited.get("locked_prefix") or 0)
    if _locked:
        reply += f"\n\n🔒 **前缀锁定**：S1–S{_locked} 结构保持不变，只调整 S{_locked + 1} 及之后（若需整条重排，请说「整条换一条路线」）。"
    if branch_prefix is not None:
        reply += f"\n\n🔒 **支路锁定**：S1–S{branch_prefix} 保持不变；从第 {branch_prefix + 1} 步开始改走另一条下游路线。"
    for w in edited.get("warnings") or []:
        reply += f"\n⚠️ {w}"
    reply += "\n\n注：AI 改写的步骤已标注「AI 设计」，实验前需教师审核。"
    return {
        "intent": intent,
        "reply": reply,
        "result": result,
        "version": entry,
        "changed_steps": changed,
        "checks": {"errors": [], "warnings": edited.get("warnings") or []},
    }


def _explain(conv: Dict[str, Any], message: str) -> Dict[str, Any]:
    current = store.current_result(conv)
    if not current:
        return {"intent": "explain", "reply": "还没有生成路线。先说一个目标分子（名称或 SMILES）吧。", "result": None}
    mode, chain, target = route_edit.chain_from_result(current)
    data = current["planning_result"]["data"]
    mw = (data.get("target_molecule") or {}).get("molecular_weight")

    context = (
        f"目标分子：{target}（分子量 {mw}）\n"
        f"路线：\n{route_edit.describe_chain(chain)}\n"
        f"最近对话：\n{_recent_turns(conv)}\n"
    )
    prompt = f"{context}\n用户问题：{message}\n\n请回答。"
    try:
        answer = llm_client.chat(EXPLAIN_SYSTEM, prompt, temperature=0.3, timeout=120)
    except llm_client.LLMError as exc:
        return {"intent": "explain", "reply": str(exc), "result": None}
    return {"intent": "explain", "reply": answer.strip(), "result": None}


def _revert(conv: Dict[str, Any], route: Dict[str, Any]) -> Dict[str, Any]:
    target_vid = route.get("revert_to")
    versions = conv.get("versions") or []
    if not target_vid and len(versions) >= 2:
        # 没说版本号 → 回退到上一版
        target_vid = versions[-2]["id"]
    result = store.load_version(conv, target_vid) if target_vid else None
    if not result:
        return {"intent": "revert", "reply": f"找不到版本 {target_vid}。", "result": None}
    conv["current_version"] = target_vid
    entry = next((v for v in versions if v["id"] == target_vid), None)
    return {
        "intent": "revert",
        "reply": f"已回到 **{target_vid}**（{entry.get('note') if entry else ''}）。路线已切回该版本，可以继续在此基础上改。",
        "result": result,
        "version": entry,
    }


# ── 入口 ───────────────────────────────────────────────────────────


def generate_manual(cid: str) -> Dict[str, Any]:
    """按需生成当前版本的实验预习报告（对话改完路线后调用）。"""
    conv = store.load(cid)
    if not conv:
        return {"ok": False, "error": "会话不存在或已过期。"}
    result = store.current_result(conv)
    if not result:
        return {"ok": False, "error": "当前还没有路线。"}
    out_dir = Path(result.get("output_dir") or "")
    if not out_dir.exists():
        return {"ok": False, "error": "路线的输出目录已不存在。"}
    from result_layer import generate_manual_now

    url = generate_manual_now(result, out_dir)
    if not url:
        return {"ok": False, "error": "讲义生成失败，请稍后再试。"}
    store.save_version(conv, conv["current_version"], result)
    return {"ok": True, "lab_manual_url": url, "current_version": conv["current_version"]}


_BRANCH_RE = re.compile(
    r"保留第\s*(\d+)\s*步的底物.*?(?:不要做|跳过).*?(?:改走|另一条|重新规划)",
    re.S,
)


def _branch_prefix_step(message: str) -> Optional[int]:
    """返回保留下来的前缀步数：第 N 步的底物即 S(N) 的反应物，前缀是 S1–S(N-1)。"""
    m = _BRANCH_RE.search(message or "")
    if not m:
        return None
    try:
        return max(1, int(m.group(1))) - 1
    except Exception:
        return None


def handle(
    conversation_id: Optional[str],
    message: str,
    *,
    chapters: Optional[List[int]] = None,
    available_hours: Optional[float] = None,
    lang: str = "zh",
) -> Dict[str, Any]:
    started = time.time()
    conv = store.load(conversation_id) if conversation_id else None
    if conv is not None and not conv.get("student_id"):
        conv["student_id"] = profile.student_id()
        store.save(conv, touch=False)
    if conv is None:
        conv = store.new_conversation(language=lang, chapters=chapters, available_hours=available_hours, student_id=profile.student_id())
    else:
        if chapters is not None:
            conv["state"]["chapters"] = chapters or None
        if available_hours is not None:
            conv["state"]["available_hours"] = available_hours

    store.add_turn(conv, "user", message)

    if not conv.get("versions"):
        payload = _search(conv, message, intent="new_target")
        route = {"intent": "new_target"}
    else:
        branch_prefix = _branch_prefix_step(message)
        if branch_prefix is not None:
            route = {"intent": "branch_switch", "branch_prefix_index": branch_prefix}
        else:
            route = classify(conv, message)
        intent = route.get("intent")
        if intent == "error":
            payload = {"intent": "error", "reply": route.get("reply", ""), "result": None}
        elif intent == "new_target":
            # 目标变了就整条重来；目标没变则只是约束变化
            payload = _search(conv, message, intent="new_target")
        elif intent == "revise":
            _merge_state(conv, route)
            payload = _search(conv, compose_message(conv["state"]), intent="revise")
        elif intent in ("edit", "branch_switch"):
            payload = _edit(conv, message, route)
        elif intent == "revert":
            payload = _revert(conv, route)
        elif intent == "explain":
            payload = _explain(conv, message)
        else:
            payload = {
                "intent": "unknown",
                "reply": "我没太确定你想做什么。可以直接说：换目标分子 / 改第几步 / 步数改成几 / 解释某一步。",
                "result": None,
            }

    result = payload.get("result")
    entry = payload.get("version")
    if entry is None and result is not None and payload.get("intent") in ("new_target", "revise"):
        entry = store.add_version(
            conv,
            result,
            note=_note_for(payload.get("intent"), conv),
            intent=payload.get("intent") or "",
            parent=conv.get("current_version"),
        )

    reply = payload.get("reply") or ""
    store.add_turn(
        conv,
        "assistant",
        reply,
        meta={
            "intent": payload.get("intent"),
            "version": (entry or {}).get("id") if entry else None,
            "changed_steps": payload.get("changed_steps") or [],
        },
    )
    store.save(conv)

    return {
        "conversation_id": conv["id"],
        "intent": payload.get("intent"),
        "reply": reply,
        "result": result,
        "version": entry,
        "versions": conv.get("versions") or [],
        "current_version": conv.get("current_version"),
        "changed_steps": payload.get("changed_steps") or [],
        "checks": payload.get("checks") or {},
        "state": conv.get("state"),
        "elapsed_ms": int((time.time() - started) * 1000),
    }


def _merge_state(conv: Dict[str, Any], route: Dict[str, Any]) -> None:
    state = conv["state"]
    if route.get("step_count"):
        try:
            state["step_count"] = max(1, int(route["step_count"]))
        except Exception:
            pass
    if route.get("preferred_reactants"):
        state["preferred_reactants"] = list(route["preferred_reactants"])
    if route.get("preferred_names"):
        state["preferred_names"] = list(route["preferred_names"])
    elif route.get("preferred_reactants"):
        state["preferred_names"] = []
    if route.get("database"):
        state["database"] = route["database"]
    if route.get("avoid"):
        state["avoid"] = list(route["avoid"])
    if route.get("target"):
        state["target_name"] = route["target"]


def _note_for(intent: Optional[str], conv: Dict[str, Any]) -> str:
    state = conv["state"]
    bits = []
    if state.get("target_smiles"):
        bits.append(state["target_smiles"])
    if state.get("step_count"):
        bits.append(f"{state['step_count']} 步内")
    if state.get("preferred_names"):
        bits.append("起点 " + "、".join(state["preferred_names"]))
    return " · ".join(bits) or "初次生成"
