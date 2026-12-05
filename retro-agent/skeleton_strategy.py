# -*- coding: utf-8 -*-
"""骨架优先的逆合成策略层。

不替代 1005 条反应模板，只回答两个问题：
1. 这个分子属于哪类骨架（链 / 苯环 / 碳环 / 杂环）；
2. 这次断键是不是“沿对称轴、支链根部、环”拆，能拿多少骨架分。

引擎仍用模板执行断键，这里给候选加一个骨架分，让“一层层拆”的路线排在前面。
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List, Optional

try:
    from rdkit import Chem
except Exception:  # pragma: no cover
    Chem = None


def _mol(smiles: str):
    if Chem is None or not smiles:
        return None
    try:
        return Chem.MolFromSmiles(smiles)
    except Exception:
        return None


def _ring_stats(mol) -> Dict[str, int]:
    rings = mol.GetRingInfo().AtomRings()
    aromatic = 0
    hetero = 0
    benzene = 0
    for ring in rings:
        atoms = [mol.GetAtomWithIdx(i) for i in ring]
        if all(a.GetIsAromatic() for a in atoms):
            aromatic += 1
        if any(a.GetSymbol() != "C" for a in atoms):
            hetero += 1
        if len(ring) == 6 and all(a.GetSymbol() == "C" and a.GetIsAromatic() for a in atoms):
            benzene += 1
    return {
        "total": len(rings),
        "aromatic": aromatic,
        "hetero": hetero,
        "carbocyclic": len(rings) - hetero,
        "benzene": benzene,
    }


def classify(smiles: str) -> Dict[str, Any]:
    mol = _mol(smiles)
    if mol is None:
        return {"type": "未知", "rings": {}, "text": "结构无法解析"}
    st = _ring_stats(mol)
    if st["total"] == 0:
        kind = "链状"
    elif st["hetero"] > 0:
        kind = "杂环"
    elif st["benzene"] and st["benzene"] == st["total"]:
        kind = "苯环"
    elif st["aromatic"] and st["aromatic"] < st["total"]:
        kind = "芳环/脂环混合"
    else:
        kind = "碳环"
    return {"type": kind, "rings": st, "heavy_atoms": mol.GetNumHeavyAtoms()}


def symmetry(smiles: str) -> Dict[str, Any]:
    mol = _mol(smiles)
    if mol is None:
        return {"score": 0, "groups": 0, "text": ""}
    try:
        ranks = list(Chem.CanonicalRankAtoms(mol, breakTies=False))
    except Exception:
        return {"score": 0, "groups": 0, "text": ""}
    counts = Counter(ranks)
    groups = [c for c in counts.values() if c > 1]
    score = sum(c * (c - 1) // 2 for c in groups)
    return {
        "score": score,
        "groups": len(groups),
        "max_group": max(groups) if groups else 1,
        "text": (f"{len(groups)} 组等价原子" if groups else "无明显对称性"),
    }


def branches(smiles: str) -> Dict[str, Any]:
    mol = _mol(smiles)
    if mol is None:
        return {"points": 0, "symmetric": 0}
    points = 0
    symmetric = 0
    try:
        ranks = list(Chem.CanonicalRankAtoms(mol, breakTies=False))
    except Exception:
        ranks = []
    for atom in mol.GetAtoms():
        if atom.GetDegree() < 3:
            continue
        points += 1
        if not ranks:
            continue
        neighbor_ranks = [ranks[n.GetIdx()] for n in atom.GetNeighbors()]
        if len(neighbor_ranks) != len(set(neighbor_ranks)):
            symmetric += 1
    return {"points": points, "symmetric": symmetric}


def _ring_count(smiles: str) -> int:
    mol = _mol(smiles)
    return len(mol.GetRingInfo().AtomRings()) if mol else 0


def disconnection_bonus(product: str, precursors: List[str]) -> float:
    """给一次断键打骨架分：对称、均衡、断环、支链修剪、官能团修饰。"""
    p = _mol(product)
    frags = [m for m in (_mol(x) for x in precursors) if m is not None]
    if p is None or not frags:
        return 0.0
    sizes = [m.GetNumHeavyAtoms() for m in frags]
    total = sum(sizes) or 1
    bonus = 0.0

    # 1) 片段均衡：切成大小相近的两半
    if len(sizes) >= 2:
        balance = 1.0 - (max(sizes) - min(sizes)) / total
        bonus += 0.5 * max(0.0, balance)

    # 2) 对称：两个片段完全相同（收敛式拆法）
    try:
        cans = [Chem.MolToSmiles(m) for m in frags]
        if len(cans) >= 2 and len(set(cans)) < len(cans):
            bonus += 0.6
        elif len(sizes) >= 2 and len(set(sizes)) == 1:
            bonus += 0.3
    except Exception:
        pass

    # 3) 断环：目标有环、原料环数减少
    p_rings = len(p.GetRingInfo().AtomRings())
    r_rings = sum(len(m.GetRingInfo().AtomRings()) for m in frags)
    if p_rings > r_rings:
        bonus += 0.4

    # 4) 支链修剪：目标有支链，且拆出小片段
    br = branches(product)
    if br["points"] and min(sizes) <= 3:
        bonus += 0.2

    # 5) 官能团修饰/去修饰：重原子总数不变（只改官能团，不动骨架）
    if sum(sizes) == p.GetNumHeavyAtoms():
        bonus += 0.35

    # 6) 惩罚一次只掉一个原子
    if min(sizes) <= 1:
        bonus -= 0.6
    return max(-1.0, min(2.0, bonus))


def analyze(smiles: str) -> Dict[str, Any]:
    mol = _mol(smiles)
    if mol is None:
        return {"type": "未知", "text": "结构无法解析"}
    cls = classify(smiles)
    sym = symmetry(smiles)
    br = branches(smiles)
    st = cls["rings"]
    bits = [f"骨架：{cls['type']}"]
    if st.get("total"):
        bits.append(
            f"环：{st['total']} 个（芳香 {st['aromatic']} / 杂环 {st['hetero']} / 苯环 {st['benzene']}）"
        )
    bits.append(f"对称性：{sym['text']}")
    bits.append(f"支链：{br['points']} 个分支点，其中 {br['symmetric']} 组对称支链")
    if cls["type"] == "苯环":
        bits.append("策略：优先沿取代基/对称轴断键，再做官能团互变")
    elif cls["type"] == "杂环":
        bits.append("策略：优先开环或拆杂原子键，再修饰侧链")
    elif cls["type"] == "碳环":
        bits.append("策略：优先断环（Diels-Alder/开环），再处理取代基")
    else:
        bits.append("策略：优先在支链根部或对称位置断键，再逐层去官能团")
    return {
        "type": cls["type"],
        "rings": st,
        "symmetry": sym,
        "branches": br,
        "heavy_atoms": cls.get("heavy_atoms"),
        "text": "；".join(bits) + "。",
    }
