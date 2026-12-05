# -*- coding: utf-8 -*-
"""Retron 识别层：先判断目标“最后一步该形成哪类键”，再限制模板族。

与官能团层的区别：官能团说“有什么”，retron 说“该怎么断”。
只做识别与族推荐，不直接改结构。
"""
from __future__ import annotations

from typing import Any, Dict, List

try:
    from rdkit import Chem
except Exception:  # pragma: no cover
    Chem = None

# (id, 名称, SMARTS, 推荐反应族, 一句话断键说明)
RETRONS = [
    ("aldol_beta_hydroxy", "β-羟基羰基（羟醛加成）",
     "[OX2H1]-[CX4]-[CX4]-[CX3]=[OX1]", ["aldol_condensation"],
     "断 α–β C–C，回到两分子羰基"),
    ("enone", "α,β-不饱和羰基",
     "[CX3]=[CX3]-[CX3]=[OX1]", ["aldol_condensation", "michael_addition"],
     "断 C=C 或逆 Michael"),
    ("dicarbonyl_13", "1,3-二羰基",
     "[CX3](=[OX1])-[CX4]-[CX3](=[OX1])", ["claisen_condensation"],
     "断酯缩合形成的 C–C"),
    ("ester", "酯", "[CX3](=[OX1])-[OX2]-[#6]",
     ["esterification", "carboxyl_derivative_hydrolysis"], "断酰氧键"),
    ("amide", "酰胺", "[CX3](=[OX1])-[NX3]",
     ["amide_formation", "amide_dehydration"], "断 C–N，需先活化羧酸"),
    ("acyl_halide", "酰卤", "[CX3](=[OX1])[F,Cl,Br,I]",
     ["acid_halide_formation"], "羧酸 + SOCl2/PCl3"),
    ("anhydride", "酸酐", "[CX3](=[OX1])[OX2][CX3](=[OX1])",
     ["acid_halide_formation"], "羧酸脱水/酰卤 + 羧酸盐"),
    ("carboxylic_acid", "羧酸", "[CX3](=[OX1])[OX2H1]",
     ["esterification", "amide_formation"], "先转酯/酰胺或还原"),
    ("nitrile", "腈", "[CX2]#N",
     ["amide_dehydration", "halide_substitution"], "酰胺脱水或氰化"),
    ("nitro", "硝基", "[NX3+](=[OX1])[O-]",
     ["aromatic_nitration"], "芳环硝化"),
    ("sulfonic_acid", "磺酸", "[SX4](=[OX1])(=[OX1])[OX2H1]",
     ["aromatic_sulfonation"], "芳环磺化"),
    ("epoxide", "环氧化物", "[OX2r3]",
     ["epoxide_opening", "alkene_epoxidation"], "开环或烯烃环氧化逆"),
    ("phenol", "酚", "[c][OX2H1]",
     ["aromatic_halogenation", "diazonium_substitution", "aromatic_sulfonation"],
     "芳环官能团化/重氮盐水解"),
    ("aryl_halide", "芳卤", "[c][F,Cl,Br,I]",
     ["aromatic_halogenation", "diazonium_substitution"], "芳环卤代/Sandmeyer"),
    ("aldehyde", "醛", "[CX3H1](=[OX1])",
     ["alcohol_oxidation", "carbonyl_reduction"], "醇氧化/酯还原"),
    ("ketone", "酮", "[CX3](=[OX1])([#6])[#6]",
     ["carbonyl_organometallic", "alcohol_oxidation", "aldol_condensation"],
     "羰基加成/仲醇氧化/缩合"),
    ("tertiary_alcohol", "叔醇", "[CX4]([#6])([#6])[OX2H1]",
     ["carbonyl_organometallic"], "Grignard + 酮"),
    ("secondary_alcohol", "仲醇", "[CX4H1]([#6])[OX2H1]",
     ["carbonyl_organometallic", "carbonyl_reduction"], "Grignard/酮还原"),
    ("primary_alcohol", "伯醇", "[CX4H2][OX2H1]",
     ["carbonyl_reduction", "alcohol_halogenation"], "醛/酯还原或卤代逆"),
    ("ether", "醚", "[#6]-[OX2]-[#6]",
     ["ether_synthesis"], "Williamson 逆"),
    ("alkyl_halide", "卤代烃", "[CX4][F,Cl,Br,I]",
     ["halide_substitution", "alcohol_halogenation", "elimination_halide"],
     "醇卤代/取代逆"),
    ("alkyne", "炔烃", "[CX2]#[CX2]",
     ["alkyne_formation", "elimination_halide"], "二卤代物消除"),
    ("diene", "共轭二烯", "[CX3]=[CX3]-[CX3]=[CX3]",
     ["diels_alder"], "Diels-Alder 逆"),
    ("alkene", "烯烃", "[CX3]=[CX3]",
     ["alkene_halogen_addition", "elimination_halide", "alkene_hydrogenation"],
     "加成逆/消除"),
    ("amine", "胺", "[NX3;H2,H1,H0][#6]",
     ["amine_alkylation", "nitro_reduction"], "氨解/硝基还原"),
    ("arene", "芳环", "c1ccccc1",
     ["aromatic_nitration", "friedel_crafts_acylation", "aromatic_halogenation"],
     "芳环亲电取代"),
]

_COMPILED = []
if Chem is not None:
    for rid, name, smarts, families, hint in RETRONS:
        try:
            patt = Chem.MolFromSmarts(smarts)
        except Exception:
            patt = None
        if patt is not None:
            _COMPILED.append((rid, name, patt, families, hint))


def analyze(smiles: str) -> Dict[str, Any]:
    mol = None
    if Chem is not None and smiles:
        try:
            mol = Chem.MolFromSmiles(smiles)
        except Exception:
            mol = None
    found = []
    if mol is not None:
        for rid, name, patt, families, hint in _COMPILED:
            try:
                if mol.HasSubstructMatch(patt):
                    found.append({
                        "id": rid, "name": name, "families": list(families),
                        "hint": hint,
                    })
            except Exception:
                continue
            if len(found) >= 3:
                break

    # 只用最具体的那一个 retron 的反应族，避免通用官能团把范围放得太宽
    families = list(found[0]["families"]) if found else []

    if found:
        text = "；".join(f"{x['name']}（{x['hint']}）" for x in found)
        summary = "识别到的 retron：" + text + "。"
    else:
        summary = "未识别到明确 retron，回退到模板全库。"

    return {
        "retrons": found,
        "families": families[:12],
        "summary": summary,
    }
