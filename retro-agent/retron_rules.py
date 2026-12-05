# -*- coding: utf-8 -*-
"""retron 直连规则：对少数“模板库覆盖不好”的经典反应，直接给出断键方案。

目前支持：
- β-羟基羰基 → 羟醛加成（两分子羰基）
- 酚的多溴代 → 苯酚 + Br2（Br2/H2O）
- 酰胺 → 羧酸 + 胺/氨（需活化）
"""
from __future__ import annotations

from typing import Any, Dict, List

try:
    from rdkit import Chem
except Exception:  # pragma: no cover
    Chem = None

ALDOL = "[OX2H1]-[CX4:1]-[CX4:2]-[CX3]=[OX1]"


def _smiles(mol) -> str:
    try:
        return Chem.MolToSmiles(mol)
    except Exception:
        return ""


def _aldol(smiles: str) -> List[Dict[str, Any]]:
    mol = Chem.MolFromSmiles(smiles)
    patt = Chem.MolFromSmarts(ALDOL)
    if mol is None or patt is None or not mol.HasSubstructMatch(patt):
        return []
    match = mol.GetSubstructMatch(patt)
    if len(match) < 4:
        return []
    o_idx, c1, c2, c3 = match[0], match[1], match[2], match[3]
    em = Chem.RWMol(mol)
    try:
        em.RemoveBond(c1, c2)
        frags = Chem.GetMolFrags(em, asMols=True, sanitizeFrags=False)
    except Exception:
        return []

    alcohol = None
    carbonyl = None
    for frag in frags:
        try:
            if frag.HasSubstructMatch(Chem.MolFromSmarts("[OX2H1]")):
                alcohol = frag
            elif frag.HasSubstructMatch(Chem.MolFromSmarts("[CX3]=[OX1]")):
                carbonyl = frag
        except Exception:
            continue
    if alcohol is None or carbonyl is None:
        return []

    # 把醇片段氧化成羰基：C–OH → C=O
    try:
        rw = Chem.RWMol(alcohol)
        for atom in rw.GetAtoms():
            if atom.GetSymbol() == "O" and atom.GetTotalNumHs() >= 1:
                nbrs = atom.GetNeighbors()
                if not nbrs:
                    continue
                c = nbrs[0]
                b = rw.GetBondBetweenAtoms(atom.GetIdx(), c.GetIdx())
                if b is None:
                    continue
                b.SetBondType(Chem.BondType.DOUBLE)
                atom.SetNumExplicitHs(0)
                atom.SetNoImplicit(True)
                break
        Chem.SanitizeMol(rw)
        ox = _smiles(rw)
    except Exception:
        return []
    car = _smiles(carbonyl)
    if not ox or not car:
        return []
    return [{
        "reactants": [car, ox],
        "condition": ["稀 NaOH 或 NaOEt，低温"],
        "reaction_type": "羟醛加成（Aldol）",
        "source": "retron",
        "score": 7.5,
    }]


def _phenol_bromide(smiles: str) -> List[Dict[str, Any]]:
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return []
    # 只处理“苯酚 + 若干 Br”这种简单目标
    if not mol.HasSubstructMatch(Chem.MolFromSmarts("[c][OX2H1]")):
        return []
    br = sum(1 for a in mol.GetAtoms() if a.GetSymbol() == "Br")
    if br < 1 or br > 3:
        return []
    allowed = {"C", "O", "Br"}
    if any(a.GetSymbol() not in allowed for a in mol.GetAtoms()):
        return []
    if any(a.GetIsAromatic() is False for a in mol.GetAtoms() if a.GetSymbol() == "C"):
        return []
    return [{
        "reactants": ["Oc1ccccc1", "BrBr"],
        "condition": ["Br2, H2O, 室温"],
        "reaction_type": "芳环亲电取代（溴代）",
        "source": "retron",
        "score": 7.2,
    }]


def _amide(smiles: str) -> List[Dict[str, Any]]:
    mol = Chem.MolFromSmiles(smiles)
    patt = Chem.MolFromSmarts("[CX3:1](=[OX1:2])-[NX3:3]")
    if mol is None or patt is None or not mol.HasSubstructMatch(patt):
        return []
    match = mol.GetSubstructMatch(patt)
    c, o, n = match[0], match[1], match[2]
    em = Chem.RWMol(mol)
    try:
        em.RemoveBond(c, n)
        frags_idx = Chem.GetMolFrags(em, asMols=False)
        frags = Chem.GetMolFrags(em, asMols=True, sanitizeFrags=False)
    except Exception:
        return []
    acid = None
    amine = None
    for idxs, frag in zip(frags_idx, frags):
        if c in idxs:
            acid = frag
        elif n in idxs:
            amine = frag
    if acid is None or amine is None:
        return []
    # 酸片段补 OH，胺片段补 H
    try:
        rw = Chem.RWMol(acid)
        oxy = Chem.Atom(8)
        oxy.SetNumExplicitHs(1)
        oi = rw.AddAtom(oxy)
        # 找到原来的羰基碳，接上 OH
        carbonyl_c = None
        for atom in rw.GetAtoms():
            if atom.GetSymbol() == "C" and any(
                b.GetBondType() == Chem.BondType.DOUBLE and b.GetOtherAtom(atom).GetSymbol() == "O"
                for b in atom.GetBonds()
            ):
                carbonyl_c = atom.GetIdx()
                break
        if carbonyl_c is None:
            return []
        rw.AddBond(carbonyl_c, oi, Chem.BondType.SINGLE)
        Chem.SanitizeMol(rw)
        acid_smi = _smiles(rw)
    except Exception:
        return []
    try:
        rw = Chem.RWMol(amine)
        for atom in rw.GetAtoms():
            if atom.GetSymbol() == "N":
                atom.SetNumExplicitHs(atom.GetTotalNumHs() + 1)
                atom.SetNoImplicit(True)
        Chem.SanitizeMol(rw)
        amine_smi = _smiles(rw)
    except Exception:
        return []
    if not acid_smi or not amine_smi:
        return []
    return [{
        "reactants": [acid_smi, amine_smi],
        "condition": ["SOCl2 或 DCC/EDC 活化，再与氨/胺反应"],
        "reaction_type": "酰胺化",
        "source": "retron",
        "score": 7.0,
    }]


def build_routes(smiles: str, retron: Dict[str, Any] | None) -> List[Dict[str, Any]]:
    if Chem is None or not smiles:
        return []
    rules = {
        "aldol_beta_hydroxy": _aldol,
        "phenol": _phenol_bromide,
        "amide": _amide,
    }
    out = []
    for item in (retron or {}).get("retrons") or []:
        fn = rules.get(item.get("id"))
        if not fn:
            continue
        try:
            out.extend(fn(smiles))
        except Exception:
            continue
    return out
