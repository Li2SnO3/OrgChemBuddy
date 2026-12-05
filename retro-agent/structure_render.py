# -*- coding: utf-8 -*-
"""结构图 / 反应式渲染 + MOL/SDF 导出（RDKit）。"""
from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Dict, List, Optional

from rdkit import Chem
from rdkit.Chem import AllChem, Draw

try:
    from PIL import Image, ImageDraw, ImageFont
except Exception:  # pragma: no cover
    Image = None


def _draw_mol(smiles: str, size=(320, 240)):
    mol = Chem.MolFromSmiles(smiles or "")
    if mol is None:
        return None
    mol = Chem.RemoveHs(mol)
    AllChem.Compute2DCoords(mol)
    try:
        return Draw.MolToImage(mol, size=size)
    except Exception:
        return None


def _compose_reaction(reactants: List[str], product: str, conditions: str, rxn_type: str, out: Path) -> bool:
    if Image is None:
        return False
    imgs = [im for im in (_draw_mol(s) for s in reactants) if im is not None]
    pimg = _draw_mol(product)
    if not imgs or pimg is None:
        return False
    h = 290
    W = 1240
    canvas = Image.new("RGB", (W, h), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 18)
    except Exception:
        font = ImageFont.load_default()
    x = 20
    plus_w = 26
    for i, im in enumerate(imgs):
        if x + im.width > 760:
            break
        canvas.paste(im, (x, 20))
        x += im.width
        if i < len(imgs) - 1:
            draw.text((x + 4, 110), "+", fill=(60, 60, 60), font=font)
            x += plus_w
    # 箭头
    ay = 130
    draw.line((x + 6, ay, 900, ay), fill=(40, 40, 40), width=3)
    draw.polygon([(900, ay), (880, ay - 8), (880, ay + 8)], fill=(40, 40, 40))
    draw.text((x + 10, ay - 78), (conditions or "")[:70], fill=(30, 30, 30), font=font)
    draw.text((x + 10, ay + 12), (rxn_type or "")[:40], fill=(120, 60, 20), font=font)
    canvas.paste(pimg, (920, 20))
    canvas.save(out)
    return True


def render_route_assets(result: Dict[str, Any], output_dir: Path) -> Dict[str, Any]:
    """为推荐路线每步渲染反应式 PNG，并导出 SDF/MOL。返回 {steps:[...], sdf_rel}。"""
    output_dir = Path(output_dir)
    asset_dir = output_dir / "assets"
    asset_dir.mkdir(parents=True, exist_ok=True)
    plan = result.get("planning_result") or {}
    data = plan.get("data") or {}
    mode = data.get("mode") or "single_step"
    routes = (data.get("all_routes") or []) if mode == "multi_step" else (data.get("retrosynthesis_routes") or [])
    if not routes:
        return {"steps": [], "sdf": ""}
    route = routes[0]
    steps = route.get("steps_history") or []
    if mode == "multi_step":
        steps = list(reversed(steps))  # 正向
    else:
        steps = [{
            "target_smiles": (data.get("target_molecule") or {}).get("smiles", ""),
            "expanded_smiles": ".".join(r.get("smiles", "") for r in (route.get("reactants") or []) if isinstance(r, dict)),
            "reaction_condition": route.get("reaction_condition", []),
            "reaction_type": route.get("reaction_type", ""),
        }]
    out_steps = []
    mol_blocks: List[str] = []
    for idx, step in enumerate(steps):
        reactants = [s for s in (step.get("expanded_smiles") or "").split(".") if s.strip()]
        product = step.get("target_smiles") or ""
        cond = "；".join(str(c) for c in (step.get("reaction_condition") or []))
        png = asset_dir / f"step_{idx + 1}_reaction.png"
        ok = _compose_reaction(reactants, product, cond, step.get("reaction_type", ""), png)
        for smi in ([product] + reactants):
            mol = Chem.MolFromSmiles(smi or "")
            if mol is None:
                continue
            mol = Chem.RemoveHs(mol)
            AllChem.Compute2DCoords(mol)
            mol.SetProp("_Name", f"step{idx + 1}_{'product' if smi == product else 'reactant'}")
            mol.SetProp("SMILES", smi)
            mol_blocks.append(Chem.MolToMolBlock(mol) + "\n$$$$\n")
        if ok:
            out_steps.append({"index": idx + 1, "png": f"assets/step_{idx + 1}_reaction.png"})
    (asset_dir / "route_molecules.sdf").write_text("".join(mol_blocks), encoding="utf-8")
    return {"steps": out_steps, "sdf": "assets/route_molecules.sdf"}
