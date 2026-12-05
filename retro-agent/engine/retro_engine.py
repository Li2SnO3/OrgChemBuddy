"""SimpRetro retrosynthesis engine — template matching + scoring."""

import copy
import os
import re
import json
from collections import OrderedDict

import numpy as np
from tqdm import tqdm

from rdkit import Chem
from rdkit.Chem import rdMolDescriptors, Descriptors

from rdchiral.main import rdchiralRun
from rdchiral.initialization import rdchiralReaction, rdchiralReactants

try:
    from skeleton_strategy import disconnection_bonus as _skeleton_bonus
except Exception:  # pragma: no cover
    _skeleton_bonus = None

# ── Defaults ──────────────────────────────────────────────
DEFAULT_TEMPLATE_FILE = "reaction_template.json"
DEFAULT_CONDITION_FILE = "template_condition.json"
DEFAULT_DATABASE = "emol_under_0_carbons"
DEFAULT_WEIGHTS = (0.1, 0.2, 0.5, 0.0)

# ── Scoring functions ─────────────────────────────────────
def canonical_smiles(smiles):
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return None
    for atom in mol.GetAtoms():
        atom.SetAtomMapNum(0)
    return Chem.MolToSmiles(Chem.MolFromSmiles(Chem.MolToSmiles(mol)))


# ── Scoring（0–10，全部归一化） ─────────────────────────────
# 权重：原料可得性 > 复杂度下降 > 骨架策略 > 选择性 = 条件 > 断环
W_STOCK, W_COMPLEX, W_SKELETON = 0.35, 0.25, 0.15
W_SELECT, W_COND, W_RING = 0.10, 0.10, 0.05


def _mol(smiles):
    try:
        return Chem.MolFromSmiles(smiles or "")
    except Exception:
        return None


def _complexity(mol):
    """碳数 + 2×环数 + 0.5×分支数：比单纯原子数更贴近骨架复杂度。"""
    if mol is None:
        return 0.0
    carbons = sum(1 for a in mol.GetAtoms() if a.GetSymbol() == "C")
    rings = len(mol.GetRingInfo().AtomRings())
    branches = sum(1 for a in mol.GetAtoms() if a.GetDegree() >= 3)
    return carbons + 2.0 * rings + 0.5 * branches


def _stock_ratio(r_smiles, in_stock):
    """按重原子数加权：可购买片段占产品的比例。"""
    total = 0
    bought = 0
    for smi in r_smiles:
        mol = _mol(smi)
        if mol is None:
            continue
        heavy = mol.GetNumHeavyAtoms()
        total += heavy
        if canonical_smiles(smi) in in_stock:
            bought += heavy
    return (bought / total) if total else 0.0


def _complexity_gain(p_mol, r_mols):
    """产品复杂度相对“最大片段”的下降比例，归一化到 0–1。"""
    cp = _complexity(p_mol)
    if cp <= 0 or not r_mols:
        return 0.0
    biggest = max((_complexity(m) for m in r_mols), default=0.0)
    return max(0.0, min(1.0, (cp - biggest) / cp))


def _ring_open_score(p_mol, r_mols):
    p_rings = len(p_mol.GetRingInfo().AtomRings())
    r_rings = max((len(m.GetRingInfo().AtomRings()) for m in r_mols), default=0)
    return 1.0 if p_rings > r_rings else 0.0


def _skeleton_score(p_smiles, r_smiles):
    try:
        from skeleton_strategy import disconnection_bonus
        bonus = disconnection_bonus(p_smiles, r_smiles)
        return max(0.0, min(1.0, (bonus + 1.0) / 3.0))
    except Exception:
        return 0.5


def score_disconnection(p_smiles, r_smiles, in_stock, n_results=1, condition=None):
    """给一次逆合成断键打分，返回 0–10 与各分项。"""
    p_mol = _mol(p_smiles)
    r_mols = [m for m in (_mol(x) for x in r_smiles) if m is not None]
    if p_mol is None or not r_mols:
        return {"score": 0.0, "stock": 0, "complexity": 0, "skeleton": 0,
                "selectivity": 0, "condition": 0, "ring": 0}

    stock = _stock_ratio(r_smiles, in_stock)
    complex_gain = _complexity_gain(p_mol, r_mols)
    skeleton = _skeleton_score(p_smiles, r_smiles)
    selectivity = 1.0 / max(1, int(n_results))
    cond = 1.0 if condition else 0.0
    ring = _ring_open_score(p_mol, r_mols)

    score = 10.0 * (
        W_STOCK * stock
        + W_COMPLEX * complex_gain
        + W_SKELETON * skeleton
        + W_SELECT * selectivity
        + W_COND * cond
        + W_RING * ring
    )

    # 惩罚项
    sizes = [m.GetNumHeavyAtoms() for m in r_mols]
    if sizes and min(sizes) <= 1:
        score -= 1.0
    if len(r_mols) > 3:
        score -= 0.5
    p_canon = canonical_smiles(p_smiles)
    if p_canon and any(canonical_smiles(x) == p_canon for x in r_smiles):
        score -= 5.0

    score = max(0.0, min(10.0, score))
    return {
        "score": round(score, 4),
        "stock": round(stock, 3),
        "complexity": round(complex_gain, 3),
        "skeleton": round(skeleton, 3),
        "selectivity": round(selectivity, 3),
        "condition": cond,
        "ring": ring,
    }


# ── Engine ────────────────────────────────────────────────
class _EngineState:
    """Hold loaded engine data (replaces global vars)."""
    def __init__(self):
        self.in_stock = None
        self.templates_raw = None
        self.template_list = None
        self.tpl_condition = None

_engine = _EngineState()

# Loading 1005 rdchiral templates + the stock list takes ~0.35 s, and a beam
# search calls run_retrosynthesis dozens of times.  Cache the parsed objects by
# data-file identity so only the first call of a process pays that cost.
_ENGINE_DATA_CACHE: "OrderedDict[tuple, tuple]" = OrderedDict()
_ENGINE_DATA_MAX = 4

# Identical sub-targets are expanded more than once across beam states; memoize
# the finished single-step answer.  Deep-copied on hit because callers annotate
# the returned route dicts in place.
_SINGLE_STEP_CACHE: "OrderedDict[tuple, dict]" = OrderedDict()
_SINGLE_STEP_MAX = 512


def _file_stamp(path):
    try:
        stat = os.stat(path)
        return (int(stat.st_size), int(stat.st_mtime))
    except OSError:
        return (0, 0)


def _engine_data_key(base_dir, template_file, condition_file, database_name,
                     preferred_reactants):
    tpl_path = os.path.join(base_dir, template_file)
    cond_path = os.path.join(base_dir, condition_file)
    if database_name in ('emol_under_0_carbons', 'unrestricted'):
        stock_path = os.path.join(base_dir, "emolecules.txt")
        if not os.path.exists(stock_path):
            stock_path = os.path.join(base_dir, "emol_under_6_carbons.txt")
    else:
        stock_path = os.path.join(base_dir, database_name + '.txt')
    return (
        os.path.abspath(base_dir),
        template_file,
        _file_stamp(tpl_path),
        condition_file,
        _file_stamp(cond_path),
        database_name,
        _file_stamp(stock_path),
        tuple(sorted(preferred_reactants or [])),
    )

# Full-stock cache for the "unrestricted" database: canonicalizing the stock
# list on every sub-step of a multi-step search is far too slow, so keep the
# canonical set keyed by the file's identity.
_FULL_STOCK_CACHE = {"key": None, "stock": None}
_FAMILY_CACHE = {"key": None, "map": {}}


def _family_index():
    """template SMARTS → {family, chapter}（data/template_families.json）"""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "data", "template_families.json")
    try:
        stat = os.stat(path)
        key = (stat.st_size, int(stat.st_mtime))
    except OSError:
        return {}
    if _FAMILY_CACHE.get("key") == key:
        return _FAMILY_CACHE.get("map") or {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = {}
    _FAMILY_CACHE["key"] = key
    _FAMILY_CACHE["map"] = data
    return data


def _load_full_stock(base_dir):
    """Load the full commercial building-block list for the unrestricted DB.

    `emol_under_0_carbons` means "no carbon-count restriction", not "no stock
    knowledge": it must still know which building blocks are purchasable,
    otherwise ASScore is dead and every leaf reactant is reported as
    not-in-stock. Prefer the eMolecules stock file, then the largest
    carbon-limited subset.
    """
    path = ""
    for name in ("emolecules.txt", "emol_under_6_carbons.txt"):
        candidate = os.path.join(base_dir, name)
        if os.path.exists(candidate):
            path = candidate
            break
    if not path:
        return set()
    try:
        stat = os.stat(path)
        key = (os.path.abspath(path), stat.st_size, int(stat.st_mtime))
    except OSError:
        key = (path, 0, 0)
    if _FULL_STOCK_CACHE.get("key") == key:
        return set(_FULL_STOCK_CACHE["stock"])
    stock = set()
    with open(path, 'r', encoding='utf-8') as f:
        for line in f:
            smiles = line.strip()
            if not smiles:
                continue
            canonical = canonical_smiles(smiles)
            if canonical:
                stock.add(canonical)
    _FULL_STOCK_CACHE["key"] = key
    _FULL_STOCK_CACHE["stock"] = stock
    return set(stock)


def _load_engine_data(database_name, template_file, condition_file,
                       preferred_reactants, base_dir, show_progress=False):
    """Load stock DB, templates, and conditions into the engine state.

    Parsed objects are cached by data-file identity.  The cache is bounded so a
    chapter-view directory does not leak memory when the course library changes.
    """
    key = _engine_data_key(base_dir, template_file, condition_file,
                           database_name, preferred_reactants)
    cached = _ENGINE_DATA_CACHE.get(key)
    if cached is not None:
        _ENGINE_DATA_CACHE.move_to_end(key)
        in_stock, templates_raw, template_list, tpl_condition = cached
        _engine.in_stock = in_stock
        _engine.templates_raw = templates_raw
        _engine.template_list = template_list
        _engine.tpl_condition = tpl_condition
        return

    # Database
    if database_name in ('emol_under_0_carbons', 'unrestricted'):
        # Unrestricted = no carbon limit, but the commercial stock list still
        # applies (previously an empty set made every leaf look unavailable and
        # silently disabled ASScore).
        in_stock = _load_full_stock(base_dir)
        for s in preferred_reactants or []:
            canonical = canonical_smiles(s)
            if canonical:
                in_stock.add(canonical)
    else:
        db_path = os.path.join(base_dir, database_name + '.txt')
        if not os.path.exists(db_path):
            raise FileNotFoundError(f"Stock database not found: {db_path}")
        with open(db_path, 'r', encoding='utf-8') as f:
            in_stock = set(f.read().splitlines())

        if preferred_reactants:
            in_stock.update(preferred_reactants)

        in_stock = set(canonical_smiles(s) for s in in_stock if canonical_smiles(s) is not None)

    # Templates (deduplicate: reaction_template.json contains 1377 records but
    # only 1005 unique SMARTS, so ~27% of every match loop was pure waste).
    tpl_path = os.path.join(base_dir, template_file)
    if not os.path.exists(tpl_path):
        raise FileNotFoundError(f"Template file not found: {tpl_path}")
    with open(tpl_path, 'r', encoding='utf-8') as f:
        templates_raw_all = json.load(f)

    templates_raw = []
    template_list = []
    seen_templates = set()
    for tpl in tqdm(templates_raw_all, desc="Init templates", disable=not show_progress):
        if tpl in seen_templates:
            continue
        seen_templates.add(tpl)
        templates_raw.append(tpl)
        template_list.append(rdchiralReaction(tpl))

    # Conditions
    cond_path = os.path.join(base_dir, condition_file)
    if not os.path.exists(cond_path):
        raise FileNotFoundError(f"Condition file not found: {cond_path}")
    with open(cond_path, 'r', encoding='utf-8') as f:
        tpl_condition = json.load(f)

    _ENGINE_DATA_CACHE[key] = (in_stock, templates_raw, template_list, tpl_condition)
    while len(_ENGINE_DATA_CACHE) > _ENGINE_DATA_MAX:
        _ENGINE_DATA_CACHE.popitem(last=False)

    _engine.in_stock = in_stock
    _engine.templates_raw = templates_raw
    _engine.template_list = template_list
    _engine.tpl_condition = tpl_condition

def _format_single_step(target_smiles, results):
    """Format single-step results into the standard JSON structure."""
    target_mol = Chem.MolFromSmiles(target_smiles)
    target_mw = Descriptors.MolWt(target_mol) if target_mol else None

    output = {
        "target_molecule": {
            "smiles": target_smiles,
            "molecular_weight": round(target_mw, 2) if target_mw else None,
            "in_stock": target_smiles in _engine.in_stock
        },
        "retrosynthesis_routes": []
    }

    if not results:
        return output

    for rank, (reactants_smiles_str, data) in enumerate(results.items(), start=1):
        reactants_list = []
        for r_smiles in reactants_smiles_str.split('.'):
            r_mol = Chem.MolFromSmiles(r_smiles)
            r_mw = Descriptors.MolWt(r_mol) if r_mol else None
            reactants_list.append({
                "smiles": r_smiles,
                "molecular_weight": round(r_mw, 2) if r_mw else None,
                "in_stock": r_smiles in _engine.in_stock
            })

        route = {
            "route_rank": rank,
            "score": round(data['Score'], 4),
            "reaction_template": data['Template'],
            "reaction_condition": data['Condition'],
            "all_reactants_in_stock": all(r['in_stock'] for r in reactants_list),
            "reactants": reactants_list
        }
        output["retrosynthesis_routes"].append(route)

    return output

def run_retrosynthesis(smiles, database_name=None, template_file=None,
                        condition_file=None, weights=None,
                        preferred_reactants=None, top_k=5, family_filter=None,
                        base_dir=None, show_progress=True):
    """Run single-step retrosynthesis on a target molecule."""
    if database_name is None:
        database_name = DEFAULT_DATABASE
    if template_file is None:
        template_file = DEFAULT_TEMPLATE_FILE
    if condition_file is None:
        condition_file = DEFAULT_CONDITION_FILE
    if weights is None:
        weights = DEFAULT_WEIGHTS
    if preferred_reactants is None:
        preferred_reactants = []
    if base_dir is None:
        base_dir = os.path.dirname(os.path.abspath(__file__))

    # Validate
    if not Chem.MolFromSmiles(smiles):
        return {"status": "error", "message": f"Invalid SMILES: {smiles}", "data": None}

    # Memoize finished single-step answers: beam search expands the same leaf
    # from several states, and repeated queries hit the same intermediates.
    memo_key = (
        _engine_data_key(base_dir, template_file, condition_file,
                         database_name, preferred_reactants),
        smiles,
        tuple(weights),
        int(top_k),
        tuple(sorted(family_filter or [])),
    )
    cached = _SINGLE_STEP_CACHE.get(memo_key)
    if cached is not None:
        _SINGLE_STEP_CACHE.move_to_end(memo_key)
        return copy.deepcopy(cached)

    # Load
    _load_engine_data(database_name, template_file, condition_file,
                       preferred_reactants, base_dir, show_progress=show_progress)

    w1, w2, w3, w4 = weights
    if show_progress:
        print(f"[Config] Weights: w1={w1}, w2={w2}, w3={w3}, w4={w4}")

    results = {}
    result_set = set()

    # If target SMILES has no stereochemistry, strip bond stereo before matching
    # so that non-isomeric targets (e.g., C=CC) match isomeric templates (e.g., /C=C/).
    _has_stereo = any(c in smiles for c in ('/', '\\', '@'))
    if not _has_stereo:
        mol_stripped = Chem.MolFromSmiles(smiles)
        if mol_stripped:
            for bond in mol_stripped.GetBonds():
                bond.SetStereo(Chem.rdchem.BondStereo.STEREONONE)
            match_smiles = Chem.MolToSmiles(mol_stripped)
        else:
            match_smiles = smiles
    else:
        match_smiles = smiles

    p_mol_rdchiral = rdchiralReactants(match_smiles)
    p_mol = Chem.MolFromSmiles(match_smiles)

    pairs = list(zip(_engine.template_list, _engine.templates_raw))
    if family_filter:
        fam_index = _family_index()
        allowed = set(family_filter)
        pairs = [
            (tpl, raw) for tpl, raw in pairs
            if set((fam_index.get(raw) or {}).get("families") or []) & allowed
        ]

    for idx, (template, template_raw) in enumerate(pairs):
        mapped_curr_results = rdchiralRun(template, p_mol_rdchiral, keep_mapnums=True)
        for r in mapped_curr_results:
            canonical_r = canonical_smiles(r)
            canonical_r_dict = {r_: canonical_smiles(r_) for r_ in r.split('.')}

            if canonical_r in result_set:
                continue
            result_set.add(canonical_r)

            parts = score_disconnection(
                match_smiles, r.split('.'), _engine.in_stock,
                n_results=len(mapped_curr_results),
                condition=_engine.tpl_condition.get(template_raw),
            )
            score = parts["score"]

            results[canonical_r] = {
                'Score': score,
                'Template': template_raw,
                'Template_id': idx,
                'Condition': _engine.tpl_condition.get(template_raw, None),
                'ScoreParts': parts,
            }

            results = dict(sorted(results.items(),
                                   key=lambda x: x[1]['Score'], reverse=True))

    # Keep top-k
    results = dict(list(results.items())[:top_k])

    formatted = _format_single_step(smiles, results)
    payload = {
        "status": "success",
        "message": f"Retrosynthesis completed. {len(formatted['retrosynthesis_routes'])} route(s).",
        "data": {**formatted, "mode": "single_step"}
    }
    _SINGLE_STEP_CACHE[memo_key] = copy.deepcopy(payload)
    while len(_SINGLE_STEP_CACHE) > _SINGLE_STEP_MAX:
        _SINGLE_STEP_CACHE.popitem(last=False)
    return payload

# ── Helper: expose engine state for route_planner ─────────
def get_engine_state():
    """Return the loaded engine state (in_stock, templates, conditions)."""
    return _engine
