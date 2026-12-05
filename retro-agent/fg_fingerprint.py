"""Functional-group fingerprints for route design, grounding and validation.

Why this module exists
--------------------
The template engine can only say "this bond can be disconnected".  It cannot
say "this substrate will actually do that reaction, and the other groups will
survive".  A compact, deterministic functional-group (FG) layer fills that gap:

- give the LLM a *reference palette* of textbook transformations that match the
  target / starting-material FGs (so it stops inventing exotic chemistry);
- check every proposed step for a real FG change (a step that changes nothing
  is almost always a hallucinated or mis-typed step);
- flag conditions that would destroy a group the route claims to keep.

Everything here is pure RDKit + JSON: no network, no LLM, no side effects.
"""

from __future__ import annotations

import json
import re
import threading
from collections import Counter
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

try:
    from rdkit import Chem
    from rdkit.Chem import rdMolDescriptors
except Exception:  # pragma: no cover - RDKit is a hard dependency of the engine
    Chem = None
    rdMolDescriptors = None

DICT_PATH = Path(__file__).resolve().with_name("functional_groups.json")
_MAX_COUNT = 4          # cap per group so a polymer-ish molecule cannot explode
_MAX_CACHE = 2048

_LOCK = threading.Lock()
_INDEX: Optional["FunctionalGroupIndex"] = None


class FunctionalGroupIndex:
    def __init__(self, path: Path = DICT_PATH) -> None:
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.version = raw.get("version", 1)
        self._groups: List[dict] = []
        self._patterns: List[Tuple[str, object]] = []
        self._by_id: Dict[str, dict] = {}
        self._playbook: List[dict] = raw.get("playbook") or []
        self._incompatible: List[dict] = raw.get("incompatible") or []
        for g in raw.get("groups") or []:
            gid = g.get("id")
            smarts = g.get("smarts")
            if not gid or not smarts:
                continue
            try:
                patt = Chem.MolFromSmarts(smarts)
            except Exception:
                patt = None
            if patt is None:
                continue
            self._groups.append(g)
            self._patterns.append((gid, patt))
            self._by_id[gid] = g

        # compile condition regexes once
        for rule in self._incompatible:
            try:
                rule["_re"] = re.compile(rule.get("reagent") or "", re.I)
            except re.error:
                rule["_re"] = None

        self._cache: Dict[str, Dict[str, int]] = {}

    # ── basics ────────────────────────────────────────────────────
    def group(self, gid: str) -> dict:
        return self._by_id.get(gid) or {"id": gid, "zh": gid, "en": gid}

    def label(self, gid: str) -> str:
        return self.group(gid).get("zh") or gid

    def fingerprint(self, smiles: str) -> Dict[str, int]:
        """Return {group_id: count} for one molecule (empty on parse failure)."""
        if not smiles or Chem is None:
            return {}
        mol = Chem.MolFromSmiles(smiles)
        if mol is None:
            return {}
        key = Chem.MolToSmiles(mol, isomericSmiles=True)
        cached = self._cache.get(key)
        if cached is not None:
            return dict(cached)

        found: Dict[str, int] = {}
        for gid, patt in self._patterns:
            try:
                matches = mol.GetSubstructMatches(patt, uniquify=True)
            except Exception:
                continue
            n = len(matches)
            if n:
                found[gid] = min(n, _MAX_COUNT)
        if len(self._cache) > _MAX_CACHE:
            self._cache.clear()
        self._cache[key] = found
        return dict(found)

    def fingerprint_many(self, smiles_list: Iterable[str]) -> Dict[str, int]:
        total: Counter = Counter()
        for smi in smiles_list:
            total.update(self.fingerprint(smi))
        return dict(total)

    def pretty(self, counts: Dict[str, int]) -> str:
        if not counts:
            return "无"
        parts = [f"{self.label(k)}({v})" for k, v in sorted(counts.items(), key=lambda x: -x[1])]
        return "、".join(parts)

    # ── route context ─────────────────────────────────────────────
    def playbook_for(self, fg_ids: Iterable[str], limit: int = 12) -> List[str]:
        """Textbook transformations relevant to the FGs present."""
        present = set(fg_ids)
        if not present:
            return []
        scored: List[Tuple[int, dict]] = []
        for entry in self._playbook:
            subs = set(entry.get("substrates") or [])
            hit = len(subs & present)
            if hit:
                scored.append((hit, entry))
        scored.sort(key=lambda x: (-x[0], -int(x[1].get("chapter") or 0)))
        lines = []
        for _, entry in scored[:limit]:
            names = " + ".join(self.label(s) for s in entry.get("substrates") or [])
            product = entry.get("product") or ""
            product = " + ".join(
                self.label(tok.strip()) if tok.strip() in self._by_id else tok.strip()
                for tok in product.split("+")
            )
            cond = entry.get("conditions") or ""
            lines.append(f"- {names} → {product}（{entry.get('reaction')}；{cond}）")
        return lines

    # ── step validation ───────────────────────────────────────────
    def delta(self, reactant_smiles: Iterable[str], product_smiles: str) -> Dict[str, Dict[str, int]]:
        left = self.fingerprint_many(reactant_smiles)
        right = self.fingerprint(product_smiles)
        consumed: Dict[str, int] = {}
        formed: Dict[str, int] = {}
        for gid in set(left) | set(right):
            diff = right.get(gid, 0) - left.get(gid, 0)
            if diff < 0:
                consumed[gid] = -diff
            elif diff > 0:
                formed[gid] = diff
        return {"consumed": consumed, "formed": formed}

    def _ring_count(self, smiles: str) -> int:
        mol = Chem.MolFromSmiles(smiles) if smiles else None
        if mol is None or rdMolDescriptors is None:
            return 0
        try:
            return int(rdMolDescriptors.CalcNumRings(mol))
        except Exception:
            return 0

    def _has_stereo(self, smiles: str) -> bool:
        mol = Chem.MolFromSmiles(smiles) if smiles else None
        if mol is None:
            return False
        try:
            return "/" in Chem.MolToSmiles(mol) or "@" in Chem.MolToSmiles(mol)
        except Exception:
            return False

    def validate_step(
        self,
        reactant_smiles: Iterable[str],
        product_smiles: str,
        conditions: Iterable[str] | str | None = None,
        reaction_type: str = "",
    ) -> Dict[str, object]:
        """Check one forward step.

        Returns {"delta": {...}, "issues": [code, ...]}.
        The check is deliberately conservative: it only reports high-confidence
        problems, because a false accusation is worse than a missed warning here.
        """
        reactants = [s for s in (reactant_smiles or []) if s]
        issues: List[str] = []
        if not reactants or not product_smiles:
            return {"delta": {"consumed": {}, "formed": {}}, "issues": ["fg_unparsable"]}

        delta = self.delta(reactants, product_smiles)
        consumed, formed = delta["consumed"], delta["formed"]

        # A step that changes no FG, no ring and no stereo is usually not a
        # real transformation (it is the classic "LLM restated the molecule").
        left_rings = sum(self._ring_count(s) for s in reactants)
        right_rings = self._ring_count(product_smiles)
        stereo = any(self._has_stereo(s) for s in reactants) or self._has_stereo(product_smiles)
        if not consumed and not formed and left_rings == right_rings and not stereo:
            issues.append("fg_no_change")

        # Reagent / FG incompatibility: only when the group survives the step.
        text = " ".join(conditions) if isinstance(conditions, (list, tuple)) else str(conditions or "")
        if text:
            right = self.fingerprint(product_smiles)
            left = self.fingerprint_many(reactants)
            for rule in self._incompatible:
                rx = rule.get("_re")
                if rx is None or not rx.search(text):
                    continue
                for gid in rule.get("groups") or []:
                    if gid in right and gid in left:
                        issues.append(f"fg_incompatible:{gid}")
                        break

        return {"delta": delta, "issues": issues}

    def validate_route(
        self,
        steps_history: List[dict],
        target_smiles: str,
    ) -> List[str]:
        """Validate a route in the engine's retrosynthetic storage order.

        Each step has ``target_smiles`` (the step's product) and
        ``expanded_smiles`` (dot-joined reactants).  Returns issue codes with a
        step number, suitable for appending to ``route['suspicions']``.
        """
        issues: List[str] = []
        for step in steps_history or []:
            try:
                step_no = int(step.get("step_number") or 0)
            except Exception:
                step_no = 0
            reactants = [s for s in (step.get("expanded_smiles") or "").split(".") if s]
            product = step.get("target_smiles") or ""
            result = self.validate_step(
                reactants,
                product,
                step.get("reaction_condition") or [],
                step.get("reaction_type") or "",
            )
            delta = result.get("delta") or {}
            step["fg_delta"] = {
                "consumed": [self.label(k) for k in (delta.get("consumed") or {})],
                "formed": [self.label(k) for k in (delta.get("formed") or {})],
            }
            for issue in result.get("issues") or []:
                if issue == "fg_unparsable":
                    continue
                if issue == "fg_no_change":
                    where = f"第{step_no}步" if step_no else "某一步"
                    issues.append(f"{where}未见官能团变化（疑似无效步骤）")
                elif issue.startswith("fg_incompatible:"):
                    gid = issue.split(":", 1)[1]
                    where = f"第{step_no}步" if step_no else "某一步"
                    issues.append(f"{where}条件会破坏{self.label(gid)}（条件-官能团冲突）")
                else:
                    issues.append(f"{issue}_step_{step_no}" if step_no else issue)
        return issues


def get_index() -> FunctionalGroupIndex:
    global _INDEX
    if _INDEX is None:
        with _LOCK:
            if _INDEX is None:
                _INDEX = FunctionalGroupIndex()
    return _INDEX


# ── convenience wrappers (used by agent_runtime) ──────────────────
def fingerprint(smiles: str) -> Dict[str, int]:
    return get_index().fingerprint(smiles)


def pretty(counts: Dict[str, int]) -> str:
    return get_index().pretty(counts)


def playbook_for(fg_ids: Iterable[str], limit: int = 12) -> List[str]:
    return get_index().playbook_for(fg_ids, limit=limit)


def validate_route(steps_history: List[dict], target_smiles: str) -> List[str]:
    return get_index().validate_route(steps_history, target_smiles)
