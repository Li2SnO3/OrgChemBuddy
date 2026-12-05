"""路线编辑：把「用户要求」变成对现有步骤的最小改写，并做化学层面的硬校验。

设计原则（和"重新生成一条路线"的区别）：
1. 只让模型改它该改的步骤，其它步骤要求逐字保留；
2. 服务端用 RDKit 复核：SMILES 可解析、原子守恒、步骤前后衔接、末端必须等于目标分子；
3. 校验不过 → 带上错误原因重试一次；仍不过 → 不落地，向用户说明原因。
"""

from __future__ import annotations
import re

import json
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

from rdkit import Chem
from rdkit.Chem import Descriptors

import llm_client
from agent_runtime import _leaf_info

# 占位符/伪物种：[O]、[H]、[H+]、[OH-] 等不是真实反应物，
# 只能出现在反应条件里，不能进反应式（否则 RDKit 画成孤立氧原子）。
_PSEUDO_REACTANT = re.compile(
    r"^\[?(O|H|H\+|H-|OH|OH-|O-|e-|e)\]?$", re.I
)


def is_pseudo_reactant(smiles: str) -> bool:
    s = (smiles or "").strip()
    if not s:
        return True
    if _PSEUDO_REACTANT.match(s):
        return True
    # 纯元素符号的裸原子也视为占位符（真实试剂请写完整分子）
    return False


def _purify_reactants(reactants):
    """去掉占位符，保留真实有机底物。"""
    out = []
    for s in reactants or []:
        s = (s or "").strip()
        if not s or is_pseudo_reactant(s):
            continue
        if s not in out:
            out.append(s)
    return out


SYSTEM_PROMPT = (
    "你是一位严谨的合成有机化学路线编辑助手。你要在保持其余步骤不变的前提下，"
    "按用户要求改写指定步骤，然后返回完整路线。\n"
    "硬性要求：\n"
    "1. 每一步都必须原子守恒（产物原子只能来自该步反应物），且第 k 步的产物必须是第 k+1 步的反应物之一；\n"
    "2. 最后一步的产物必须正好是目标分子；\n"
    "3. 使用真实存在、教科书中常见的反应与试剂；不确定时宁可保留原步骤并说明；\n"
    "4. 不要编造 SMILES，输出必须是合法 SMILES；\n"
    "5. 只返回 JSON，不要输出解释性文字。"
)


# ── 基础化学工具 ───────────────────────────────────────────────────


def canon(smiles: str) -> Optional[str]:
    if not smiles:
        return None
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return None
    return Chem.MolToSmiles(mol, isomericSmiles=True)


def _atoms(mol) -> Counter:
    return Counter(atom.GetSymbol() for atom in mol.GetAtoms())


def mol_weight(smiles: str) -> Optional[float]:
    mol = Chem.MolFromSmiles(smiles) if smiles else None
    return round(Descriptors.MolWt(mol), 2) if mol is not None else None


def _split_reactants(step: Dict[str, Any]) -> List[str]:
    out: List[str] = []
    for item in step.get("reactants") or []:
        if isinstance(item, dict):
            smi = item.get("smiles")
        else:
            smi = item
        if smi:
            out.append(str(smi))
    return out


# ── 校验 ───────────────────────────────────────────────────────────



# 允许的“小分子丢失”：缩合失水、脱羧、消除脱 HX、脱氨等
_LOSS_MOLECULES = [
    {"H": 2, "O": 1},          # H2O
    {"C": 1, "O": 2},          # CO2
    {"H": 1, "Cl": 1},         # HCl
    {"H": 1, "Br": 1},         # HBr
    {"H": 1, "I": 1},          # HI
    {"H": 3, "N": 1},          # NH3
    {"H": 4, "N": 2},          # N2H4 之类少见，先允许
]
_OXIDANT_RE = re.compile(
    r"jones|cro3|kmno4|kmno|mno2|h2o2|过氧化氢|naclo2|naclo|naio4|naio|"
    r"pcc|dmp|dess|os o4|oso4|mcpba|o3|臭氧|o2|氧气|agno3|k2cr2o7|重铬酸|铬酸",
    re.I,
)
_REDUCTANT_RE = re.compile(
    r"nabh4|libh4|lialh4|alh4|硼氢化|氢化铝|naBH4|h2\b|氢气|pd/c|pd-c|"
    r"zn\b|锌|fes?o4|sncl2|fe\b|铁粉|水电?合肼|n2h4",
    re.I,
)


def _consume(counter, molecule, times=1):
    for _ in range(times):
        need = molecule
        if all(counter.get(el, 0) >= n for el, n in need.items()):
            for el, n in need.items():
                counter[el] -= n
        else:
            return False
    return True


def _check_balance(missing, extra, conditions, step_no):
    """返回 (ok, error_message)。missing=产物比反应物多出的原子；extra=产物缺少的原子。"""
    cond = conditions or ""

    # 1) 产物缺少的原子：允许常见小分子副产物（H2O/CO2/HX/醇/胺…），
    #    但限制丢失规模，避免“把两步并成一步”这类大幅缩水通过校验。
    extra = {el: n for el, n in extra.items() if n > 0}
    if extra:
        heavy = extra.get("C", 0) + extra.get("N", 0) + extra.get("S", 0)
        bad = [
            f"{el}×{n}" for el, n in extra.items()
            if el not in {"C", "H", "O", "N", "S", "Cl", "Br", "I"}
        ]
        if bad or heavy > 3 or extra.get("H", 0) > 12 or extra.get("O", 0) > 5:
            pretty = "、".join(f"{el}×{n}" for el, n in extra.items())
            return False, (
                f"第 {step_no} 步原子不守恒（产物比反应物少了 {pretty}，"
                f"超出常规小分子副产物的范围；如果确实要多步串联，请在指令里说明“一锅法/串联”。"
            )

    # 2) 产物多出的原子：只允许来自氧化剂（O）或还原剂（H），或水解（H2O）
    #    同一批反应物/产物先按 H2O 消耗（酯/酰胺水解等）
    gain = dict(missing)
    for _ in range(2):
        if all(gain.get(el, 0) >= n for el, n in {"H": 2, "O": 1}.items()):
            gain["H"] -= 2
            gain["O"] -= 1
    gain = {el: n for el, n in gain.items() if n > 0}
    if not gain:
        return True, ""
    if set(gain) == {"O"} and gain["O"] <= 3 and _OXIDANT_RE.search(cond):
        return True, ""
    if set(gain) == {"H"} and gain["H"] <= 4 and _REDUCTANT_RE.search(cond):
        return True, ""
    pretty = "、".join(f"{el}×{n}" for el, n in gain.items())
    hint = ""
    if set(gain) == {"O"}:
        hint = "如果这是氧化反应，请把氧化剂写进 conditions（如 Jones、KMnO4、H2O2），不要靠添加 H2O2/[O] 反应物来凑原子。"
    elif set(gain) == {"H"}:
        hint = "如果这是还原反应，请把还原剂写进 conditions（如 NaBH4、LiAlH4、H2）。"
    return False, (
        f"第 {step_no} 步原子不守恒（产物多出 {pretty}，且条件里没有可提供该原子的试剂）。" + hint
    )



def _is_small_reagent_smiles(smiles: str) -> bool:
    """无碳且不是水的小分子（H2O2、NaClO2、HCl 等）应写在 conditions 而不是 reactants。

    例外：臭氧（O3）在臭氧化反应中本来就作为反应物参与，引擎也把它写成反应物，需放行。
    """
    try:
        from rdkit import Chem
        mol = Chem.MolFromSmiles(smiles or "")
        if mol is None:
            return False
        if any(a.GetSymbol() == "C" for a in mol.GetAtoms()):
            return False
        # 臭氧：3 个氧原子组成，允许作为反应物
        if mol.GetNumAtoms() == 3 and all(a.GetSymbol() == "O" for a in mol.GetAtoms()):
            return False
        return mol.GetNumAtoms() > 1
    except Exception:
        return False


def _prefix_lock_errors(
    chain: List[Dict[str, Any]],
    new_steps: List[Dict[str, Any]],
    target_index: Optional[int],
    allow_rewrite: bool,
) -> List[str]:
    """前缀锁定校验：target_index 之前的结构必须与旧链一致。

    - allow_rewrite=True（用户要求整条重排）→ 不锁定
    - target_index 指定（改第 N 步）→ 校验 S1..S(N-1) 结构签名一致
    - 未指定步骤 → 不强制锁定（但仍会在 changed 里报告结构变化）
    """
    if allow_rewrite or target_index is None:
        return []
    if target_index < 0 or target_index > len(chain):
        return [f"指定的步骤 S{target_index + 1} 不存在（当前路线只有 {len(chain)} 步）。"]
    if len(new_steps) < target_index + 1:
        return [f"改写后路线只剩 {len(new_steps)} 步，不足以保证 S1–S{target_index} 保留。"]
    errors: List[str] = []
    for i in range(target_index):
        old_sig = step_signature(chain[i])
        new_sig = step_signature(new_steps[i])
        if old_sig != new_sig:
            errors.append(
                f"第 {i + 1} 步的结构被改动了（前缀锁定要求 S1–S{target_index} 保持不变，"
                f"只允许修改 S{target_index + 1} 及之后）。请保留前 {target_index} 步原样，"
                f"或改用「整条换一条路线」。"
            )
            break
    return errors


def _suffix_lock_errors(
    chain: List[Dict[str, Any]],
    new_steps: List[Dict[str, Any]],
    keep_index: int,
) -> List[str]:
    """支路切换：keep_index 及其上游可重写，之后的下游必须逐字保留。

    keep_index 是正向步骤下标：保留该步产物，改它前面的合成路线；
    该步之后（S(keep_index+2)…）的结构/条件必须与旧链一致。
    """
    suffix_len = len(chain) - keep_index - 1
    if suffix_len <= 0:
        return []
    if len(new_steps) < suffix_len + 1:
        return [f"改写后路线只有 {len(new_steps)} 步，无法保留原下游 {suffix_len} 步。"]
    boundary = new_steps[len(new_steps) - suffix_len - 1]
    kept_product = canon(chain[keep_index].get("product") or "")
    new_boundary = canon(boundary.get("product") or "")
    if kept_product and new_boundary and kept_product != new_boundary:
        return [
            f"支路切换必须保留第 {keep_index + 1} 步产物 {chain[keep_index].get('product')}，"
            f"但改写后该位置变成了 {boundary.get('product')}。"
        ]
    errors: List[str] = []
    for i in range(suffix_len):
        old_sig = step_signature(chain[keep_index + 1 + i])
        new_sig = step_signature(new_steps[len(new_steps) - suffix_len + i])
        old_cond = _norm_cond((chain[keep_index + 1 + i].get("conditions") or ""))
        new_cond = _norm_cond((new_steps[len(new_steps) - suffix_len + i].get("conditions") or ""))
        if old_sig != new_sig or old_cond != new_cond:
            errors.append(
                f"第 {keep_index + 2 + i} 步的下游步骤被改动了；"
                f"支路切换只允许改到第 {keep_index + 1} 步，之后必须原样保留。"
            )
            break
    return errors


def validate_chain(
    steps: List[Dict[str, Any]],
    target_smiles: str,
    step_limit: Optional[int] = None,
) -> Tuple[List[str], List[str]]:
    """返回 (errors, warnings)。steps 为正向顺序（S1 最靠近起始原料）。"""
    errors: List[str] = []
    warnings: List[str] = []

    if not steps:
        return ["模型没有返回任何步骤。"], warnings
    if step_limit and len(steps) > step_limit:
        errors.append(f"步数 {len(steps)} 超过上限 {step_limit}。")

    target = canon(target_smiles)
    parsed: List[Tuple[Dict[str, Any], Any, List[Any]]] = []
    for idx, step in enumerate(steps, start=1):
        reactants = _split_reactants(step)
        product = str(step.get("product") or "").strip()
        if not reactants:
            errors.append(f"第 {idx} 步缺少反应物。")
            continue
        if not product:
            errors.append(f"第 {idx} 步缺少产物。")
            continue
        r_mols, bad = [], []
        for smi in reactants:
            mol = Chem.MolFromSmiles(smi)
            if mol is None:
                bad.append(smi)
            elif _is_small_reagent_smiles(smi):
                errors.append(
                    f"第 {idx} 步的反应物「{smi}」是小分子试剂；"
                    f"氧化剂/还原剂/无机试剂请写进 conditions，不要作为反应物（否则反应式会画出孤立原子）。"
                )
                continue
            else:
                r_mols.append(mol)
        p_mol = Chem.MolFromSmiles(product)
        if bad:
            errors.append(f"第 {idx} 步反应物不是合法 SMILES：{', '.join(bad)}")
            continue
        if p_mol is None:
            errors.append(f"第 {idx} 步产物不是合法 SMILES：{product}")
            continue
        parsed.append((step, p_mol, r_mols))

        # 原子守恒：产物原子必须能被反应物覆盖（允许缩合失水等）
        p_atoms = _atoms(p_mol)
        r_atoms: Counter = Counter()
        for mol in r_mols:
            r_atoms.update(_atoms(mol))
        missing = {el: n - r_atoms.get(el, 0) for el, n in p_atoms.items() if n > r_atoms.get(el, 0)}
        extra = {el: r_atoms.get(el, 0) - n for el, n in p_atoms.items() if r_atoms.get(el, 0) > n}
        if missing or extra:
            _ok, _msg = _check_balance(missing, extra, str(step.get("conditions") or ""), idx)
            if not _ok:
                errors.append(_msg)

    # 末端必须是目标
    if parsed:
        last_product = canon(steps[-1].get("product", ""))
        if target and last_product != target:
            errors.append(f"最后一步产物（{last_product}）不是目标分子（{target}）。")

    # 步骤衔接
    for i in range(len(parsed) - 1):
        product = canon(parsed[i][0].get("product", ""))
        next_reactants = {canon(s) for s in _split_reactants(parsed[i + 1][0])}
        if product not in next_reactants:
            errors.append(
                f"第 {i + 1} 步产物（{product}）不是第 {i + 2} 步的反应物，路线断链。"
            )

    # 提示项
    for idx, step in enumerate(steps, start=1):
        if not (step.get("conditions") or "").strip():
            warnings.append(f"第 {idx} 步没有给出反应条件。")

    return errors, warnings


def step_signature(step: Dict[str, Any]) -> Tuple:
    """只比结构（反应物 + 产物），条件文本的措辞差异不算改动。"""
    reactants = tuple(sorted(canon(s) or s for s in _split_reactants(step)))
    product = canon(step.get("product") or "") or (step.get("product") or "")
    return (reactants, product)


def _norm_cond(text: str) -> str:
    return " ".join((text or "").replace("，", ",").split()).lower()


def diff_steps(old: List[Dict[str, Any]], new: List[Dict[str, Any]]) -> List[str]:
    """返回发生变化的步骤编号（S1..Sn，按新路线长度对齐）。"""
    changed: List[str] = []
    for idx in range(max(len(old), len(new))):
        old_sig = step_signature(old[idx]) if idx < len(old) else None
        new_sig = step_signature(new[idx]) if idx < len(new) else None
        if old_sig != new_sig:
            changed.append(f"S{idx + 1}")
    return changed


# ── 路线描述（给模型看的紧凑文本） ─────────────────────────────────


def chain_from_result(
    result: Dict[str, Any], route_index: int = 1
) -> Tuple[str, List[Dict[str, Any]], str]:
    """从当前版本结果中取出 (mode, 正向步骤列表[dict], target_smiles)。

    route_index 只对单步模式有意义：1 = 第 1 条候选切断方案。
    """
    data = ((result or {}).get("planning_result") or {}).get("data") or {}
    target = ((data.get("target_molecule") or {}).get("smiles")) or ""
    mode = data.get("mode") or "single_step"

    if mode == "multi_step":
        route = data.get("recommended_route") or {}
        raw_steps = route.get("steps")
        steps_history = raw_steps if isinstance(raw_steps, list) else (route.get("steps_history") or [])
        if not steps_history:
            all_routes = data.get("all_routes") or []
            steps_history = (all_routes[0].get("steps_history") if all_routes else []) or []
        chain = []
        for step in reversed(steps_history):
            chain.append(
                {
                    "reactants": _purify_reactants(
                        [r.strip() for r in str(step.get("expanded_smiles") or "").split(".") if r.strip()]
                    ),
                    "product": step.get("target_smiles") or "",
                    "conditions": ", ".join(step.get("reaction_condition") or []),
                    "reaction_type": step.get("reaction_type") or "",
                }
            )
        return mode, chain, target

    routes = data.get("retrosynthesis_routes") or []
    idx = max(0, min(int(route_index or 1) - 1, max(len(routes) - 1, 0)))
    route = routes[idx] if routes else {}
    chain = [
        {
            "reactants": _split_reactants(route),
            "product": target,
            "conditions": ", ".join(route.get("reaction_condition") or []),
            "reaction_type": route.get("reaction_type") or "",
        }
    ]
    return mode, chain, target


def describe_chain(chain: List[Dict[str, Any]]) -> str:
    lines = []
    for idx, step in enumerate(chain, start=1):
        cond = step.get("conditions") or "（未注明条件）"
        rtype = step.get("reaction_type") or ""
        lines.append(
            f"S{idx}: {' + '.join(step.get('reactants') or [])} "
            f"--[{cond}{(' / ' + rtype) if rtype else ''}]--> {step.get('product')}"
        )
    return "\n".join(lines)


# ── LLM 改写 ───────────────────────────────────────────────────────


def _edit_prompt(
    target: str,
    chain: List[Dict[str, Any]],
    instruction: str,
    step_limit: Optional[int],
    allow_rewrite: bool,
    preferred: List[str],
    keep_downstream_index: Optional[int] = None,
    branch_prefix_index: Optional[int] = None,
) -> str:
    if branch_prefix_index is not None:
        keep_rule = (
            f"这是“从这一步的底物改走”：S1–S{branch_prefix_index} 必须逐字保留；"
            f"从 S{branch_prefix_index + 1} 开始允许重排，用户想跳过 S{branch_prefix_index + 1} 的原反应，"
            f"从它的底物出发改走另一条下游路线到目标分子。"
            f"不允许只更换催化剂/条件而仍然得到原中间体；第 {branch_prefix_index + 1} 步必须换成不同的中间体，"
            f"或者改走一条不同的下游路线（可以增加/减少下游步数）。"
        )
    elif keep_downstream_index is not None:
        keep_rule = (
            f"这是“改走另一条支路”：保留第 {keep_downstream_index + 1} 步的产物作为汇合中间体，"
            f"只重写 S1–S{keep_downstream_index + 1} 的合成路线；"
            f"S{keep_downstream_index + 2} 及之后的下游步骤必须逐字保留（反应物、产物、条件都不许改）。"
            f"第 {keep_downstream_index + 1} 步的产物必须仍然是原中间体。"
        )
    else:
        keep_rule = (
            "允许整条重排（用户明确要求换一条路线）。"
            if allow_rewrite
            else "除用户要求改动的步骤外，其余步骤必须逐字保留（反应物、产物、条件都不许改）。"
        )
    return (
        f"目标分子：{target}\n"
        f"当前路线（正向顺序，S1 最靠近起始原料，最后一步产物 = 目标分子）：\n"
        f"{describe_chain(chain)}\n\n"
        f"步数上限：{step_limit or '不限'}\n"
        f"指定起始原料：{', '.join(preferred) if preferred else '未指定'}\n"
        f"{keep_rule}\n\n"
        f"用户要求：{instruction}\n\n"
        "注意：如果只改中间某一步会导致原子不守恒或前后接不上，应当同时调整必需的相邻步骤，"
        "并在 changed 里如实列出所有被改动的步骤；能不改的步骤一定要原样保留。\n"
        "reactants 只放构成产物骨架的有机底物（碳骨架来源）；KMnO4、NaOH、H2SO4、DCC、"
        "催化剂、溶剂等试剂一律写进 conditions，不要放进 reactants。"
        "禁止使用 [O]、[H]、[H+]、[OH-] 这类占位符作为 reactants；氧化/还原请写真实试剂。\n\n"
        "氧化条件要注意化学选择性：含 C=C 的底物（尤其共轭醛）不要用 Jones/KMnO4/浓硝酸等强氧化剂，"
        "优先用 Pinctick/Pinnick 条件（NaClO2 + NaH2PO4 + 2-甲基-2-丁烯）氧化醛基；"
        "H2O2 对 C=C 有环氧化风险，不要用来氧化含双键底物的醛。\n"
        "返回 JSON（不要 markdown 代码块）：\n"
        '{"steps":[{"reactants":["SMILES", "..."],"product":"SMILES",'
        '"conditions":"试剂, 溶剂, 温度","reaction_type":"反应类型"}],'
        '"reason":"一句话说明改了什么","changed":["S2"]}\n'
        "steps 必须是从起始原料到目标分子的完整正向序列。"
    )


def generate_edit(
    target: str,
    chain: List[Dict[str, Any]],
    instruction: str,
    *,
    step_limit: Optional[int] = None,
    preferred: Optional[List[str]] = None,
    allow_rewrite: bool = False,
    target_step: Optional[str] = None,
    keep_downstream_index: Optional[int] = None,
    branch_prefix_index: Optional[int] = None,
    max_retries: int = 1,
) -> Dict[str, Any]:
    """调用模型改写，返回 {steps, reason, changed, errors, warnings, ok}。"""
    preferred = preferred or []
    prompt = _edit_prompt(
        target, chain, instruction, step_limit, allow_rewrite, preferred,
        keep_downstream_index=keep_downstream_index,
        branch_prefix_index=branch_prefix_index,
    )
    errors: List[str] = []
    target_index: Optional[int] = None
    if target_step and target_step.upper().startswith("S"):
        try:
            target_index = int(target_step[1:]) - 1
        except ValueError:
            target_index = None

    for attempt in range(max_retries + 1):
        payload = prompt
        if errors:
            payload += (
                "\n\n上一次输出没有通过校验，请修正后重新输出：\n- "
                + "\n- ".join(errors)
            )
        data = llm_client.chat_json(SYSTEM_PROMPT, payload, temperature=0.15)
        steps = data.get("steps") or []
        normalized: List[Dict[str, Any]] = []
        for step in steps:
            normalized.append(
                {
                    "reactants": _purify_reactants(
                        [canon(s) or s for s in _split_reactants(step)]
                    ),
                    "product": canon(step.get("product") or "") or (step.get("product") or ""),
                    "conditions": str(step.get("conditions") or "").strip(),
                    "reaction_type": str(step.get("reaction_type") or "").strip(),
                }
            )
        errors, warnings = validate_chain(normalized, target, step_limit)
        if errors:
            continue
        # 支路切换不能只换催化剂/条件：第 N 步必须得到不同的中间体
        if (
            branch_prefix_index is not None
            and branch_prefix_index < len(chain) - 1
            and 0 <= branch_prefix_index < len(chain)
        ):
            _old_product = canon(chain[branch_prefix_index].get("product") or "")
            _new_product = (
                canon(normalized[branch_prefix_index].get("product") or "")
                if branch_prefix_index < len(normalized) else None
            )
            if _old_product and _new_product and _old_product == _new_product:
                errors.append(
                    f"支路切换不能只更换催化剂/条件：第 {branch_prefix_index + 1} 步产物仍然是 "
                    f"{_old_product}。请换成不同的中间体，或改走一条不同的下游路线。"
                )
                continue
        # 支路切换：下游结构没变时，把条件/类型还原成旧值，兑现“下游逐字保留”
        if keep_downstream_index is not None:
            _suffix_len = len(chain) - keep_downstream_index - 1
            for _i in range(max(0, _suffix_len)):
                _old = chain[keep_downstream_index + 1 + _i]
                _new = normalized[len(normalized) - _suffix_len + _i]
                if step_signature(_old) == step_signature(_new):
                    _new["conditions"] = _old.get("conditions") or ""
                    _new["reaction_type"] = _old.get("reaction_type") or _new.get("reaction_type") or ""
        lock_errors = (
            _suffix_lock_errors(chain, normalized, keep_downstream_index)
            if keep_downstream_index is not None
            else _prefix_lock_errors(chain, normalized, target_index, allow_rewrite)
        )
        if lock_errors:
            errors.extend(lock_errors)
            continue

        # 结构没变的步骤，把条件/类型还原成原文，兑现「其余步骤原样保留」
        for idx, step in enumerate(normalized):
            if idx >= len(chain) or idx == target_index:
                continue
            if step_signature(step) == step_signature(chain[idx]):
                step["conditions"] = chain[idx].get("conditions") or ""
                step["reaction_type"] = chain[idx].get("reaction_type") or step["reaction_type"]

        changed = diff_steps(chain, normalized)
        if (
            target_index is not None
            and 0 <= target_index < len(normalized)
            and 0 <= target_index < len(chain)
            and _norm_cond(normalized[target_index].get("conditions", ""))
            != _norm_cond(chain[target_index].get("conditions", ""))
            and f"S{target_index + 1}" not in changed
        ):
            changed.append(f"S{target_index + 1}")

        return {
            "ok": True,
            "steps": normalized,
            "reason": str(data.get("reason") or "").strip(),
            "changed": sorted(changed, key=lambda s: int(s[1:]) if s[1:].isdigit() else 0),
            "warnings": warnings,
            "errors": [],
            "locked_prefix": (target_index or 0) if not allow_rewrite else 0,
        }

    return {
        "ok": False,
        "steps": [],
        "reason": "",
        "changed": [],
        "warnings": [],
        "errors": errors,
    }


# ── 写回 planning_result ───────────────────────────────────────────


def _leaf_list(steps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    leaves: List[Dict[str, Any]] = []
    seen = set()
    intermediates = set()
    for step in steps:
        for smi in step.get("reactants") or []:
            key = canon(smi) or smi
            if key not in intermediates and key not in seen:
                seen.add(key)
                leaves.append(_leaf_info(smi))
        intermediates.add(canon(step.get("product") or "") or step.get("product"))
    return leaves


def build_chain_route(steps: List[Dict[str, Any]], rank: int = 1) -> Dict[str, Any]:
    """把正向步骤列表转成引擎/可视化兼容的 all_routes 结构（retro 顺序的 steps_history）。"""
    forward = []
    for step in steps:
        forward.append(
            {
                "target_smiles": step["product"],
                "expanded_smiles": ".".join(_purify_reactants(step["reactants"])),
                "reaction_template": "",
                "reaction_condition": [
                    c.strip() for c in step["conditions"].split(",") if c.strip()
                ],
                "step_score": 0,
                "reaction_type": step.get("reaction_type") or "",
            }
        )
    steps_history = list(reversed(forward))
    for i, s in enumerate(steps_history):
        s["step_number"] = i + 1
    leaves = _leaf_list(steps)
    return {
        "route_rank": rank,
        "route_score": 0,
        "steps": len(steps),  # 引擎约定：all_routes 里是步数（int），明细在 steps_history
        "source": "llm",
        "unscored": True,
        "llm_edited": True,
        "leaf_reactants": leaves,
        "steps_history": steps_history,
        "matched_preferred_reactants": [],
        "stock_leaf_ratio": (
            round(sum(1 for l in leaves if l.get("in_stock")) / len(leaves), 3) if leaves else None
        ),
    }


def build_single_route(
    step: Dict[str, Any], target: str, rank: int = 1
) -> Dict[str, Any]:
    reactants = []
    for smi in _purify_reactants(step.get("reactants") or []):
        info = _leaf_info(smi)
        reactants.append(info)
    return {
        "route_rank": rank,
        "score": 0.0,
        "reaction_template": "",
        "reaction_condition": [
            c.strip() for c in (step.get("conditions") or "").split(",") if c.strip()
        ],
        "all_reactants_in_stock": all(bool(r.get("in_stock")) for r in reactants) if reactants else False,
        "reactants": reactants,
        "reaction_type": step.get("reaction_type") or "",
        "source": "llm",
        "unscored": True,
        "llm_edited": True,
    }


def apply_to_planning(
    planning: Dict[str, Any],
    mode: str,
    steps: List[Dict[str, Any]],
    target: str,
    route_index: int = 1,
) -> Dict[str, Any]:
    """把改写结果写进 planning_result（深拷贝后修改，不改原版本）。"""
    data = json.loads(json.dumps(planning, ensure_ascii=False))["data"]
    if mode == "multi_step":
        route = build_chain_route(steps, rank=1)
        # recommended_route 的约定与引擎一致："steps" 存的是明细列表
        recommended = dict(route)
        recommended["steps"] = route["steps_history"]
        old_recommended = data.get("recommended_route") or {}
        recommended["requested_steps"] = old_recommended.get("requested_steps") or old_recommended.get(
            "actual_steps"
        ) or len(steps)
        recommended["actual_steps"] = len(steps)
        recommended["completed_requested_steps"] = True
        recommended["average_step_score"] = None
        data["recommended_route"] = recommended

        all_routes = data.get("all_routes") or []
        if all_routes:
            route["route_rank"] = all_routes[0].get("route_rank", 1)
            all_routes[0] = route
        else:
            all_routes = [route]
        data["all_routes"] = all_routes
    else:
        route = build_single_route(steps[0], target, rank=1)
        routes = data.get("retrosynthesis_routes") or []
        idx = max(0, min(int(route_index or 1) - 1, max(len(routes) - 1, 0)))
        if routes:
            route["route_rank"] = routes[idx].get("route_rank", idx + 1)
            routes[idx] = route
        else:
            routes = [route]
        data["retrosynthesis_routes"] = routes

    data["llm_edited"] = True

    # The edited route replaced the previous LLM route, so its constraint
    # annotations must be recomputed.  Without this it has no
    # matches_preferred_reactants field and visualize.py files it under
    # "other reference routes" even though it uses the requested starting material.
    try:
        from agent_runtime import _annotate_routes_with_constraint
        preferred = (data.get("query_constraints") or {}).get("preferred_reactants") or []
        _annotate_routes_with_constraint(data, preferred)
    except Exception:
        pass
    return {"status": "success", "message": "路线已按对话要求修改。", "data": data}
