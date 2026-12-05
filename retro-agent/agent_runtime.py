import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from openai import OpenAI
from pydantic import BaseModel, Field

from chem_resolution import resolve_identifier, resolve_identifier_list

# Import engine from retro-agent/engine/ (local copy, independent of retro-learn-skill)
_AGENT_ROOT = Path(__file__).resolve().parent
if str(_AGENT_ROOT) not in sys.path:
    sys.path.insert(0, str(_AGENT_ROOT))
from engine.retro_engine import (
    DEFAULT_DATABASE, DEFAULT_WEIGHTS,
    canonical_smiles, get_engine_state, run_retrosynthesis,
)
from engine.route_planner import plan_retrosynthesis

try:
    from fg_fingerprint import (
        fingerprint as fg_fingerprint,
        playbook_for as fg_playbook,
        pretty as fg_pretty,
        validate_route as fg_validate_route,
    )
except Exception:  # pragma: no cover - optional layer, must never break a run
    fg_fingerprint = None
    fg_pretty = None
    fg_playbook = None
    fg_validate_route = None

try:
    import fg_strategy
except Exception:  # pragma: no cover - strategy layer is optional
    fg_strategy = None

try:
    import mechanism_refine
except Exception:  # pragma: no cover - mechanism refinement is optional
    mechanism_refine = None

try:
    import skeleton_strategy
except Exception:  # pragma: no cover - skeleton strategy is optional
    skeleton_strategy = None

try:
    import retron_library
except Exception:  # pragma: no cover - retron layer is optional
    retron_library = None

try:
    import retron_rules
except Exception:  # pragma: no cover - direct retron rules are optional
    retron_rules = None

try:
    from fast_parse import try_parse as fast_parse_request
except Exception:  # pragma: no cover
    fast_parse_request = None

try:
    from rdkit import Chem
    from rdkit.Chem import Descriptors
except Exception:  # pragma: no cover - RDKit is a hard engine dependency
    Chem = None
    Descriptors = None

try:
    from config_store import get_llm_settings
except ImportError:  # pragma: no cover
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from config_store import get_llm_settings


PROJECT_ROOT = Path(__file__).resolve().parent
ENGINE_ROOT = PROJECT_ROOT.parent / "SimpRetro4Learn"  # submodule — data files only
DEFAULT_OUTPUT_ROOT = PROJECT_ROOT / "user_output" / "agent_runs"
CACHE_ROOT = PROJECT_ROOT / "user_output" / "cached_results"
DEFAULT_MODEL = os.getenv("OPENAI_MODEL", "gpt-5.4-mini")

# Bump when planning/route/manual generation semantics change, so old cached
# results (which lack the new fields) are never replayed for a new build.
CACHE_SCHEMA = "v3.1.0"

NO_API_KEY_MESSAGE = (
    "尚未配置 API Key。请打开设置页面（http://127.0.0.1:8000/settings）填写你的 "
    "DeepSeek / OpenAI 兼容 API Key，保存后无需重启即可使用。"
)


class ParsedAgentRequest(BaseModel):
    language: str = "zh"
    step_count: int = 1
    top_k: Optional[int] = None
    target_smiles: Optional[str] = None
    target_name: Optional[str] = None
    preferred_reactants: List[str] = Field(default_factory=list)
    preferred_reactant_names: List[str] = Field(default_factory=list)
    database: Optional[str] = None
    weights: Optional[List[float]] = None
    needs_clarification: bool = False
    clarification_question: Optional[str] = None
    summary_of_request: str = ""
    parse_source: str = "llm"


class ResolvedAgentRequest(BaseModel):
    language: str = "zh"
    step_count: int = 1
    top_k: int = 5
    target_smiles: str
    preferred_reactants: List[str] = Field(default_factory=list)
    database: str = DEFAULT_DATABASE
    weights: List[float] = Field(default_factory=lambda: list(DEFAULT_WEIGHTS))
    summary_of_request: str = ""
    resolution_notes: List[str] = Field(default_factory=list)


def _extract_json_object(text: str) -> Dict[str, Any]:
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```(?:json)?", "", stripped).strip()
        stripped = re.sub(r"```$", "", stripped).strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", stripped, flags=re.DOTALL)
        if not match:
            raise ValueError(f"Could not parse JSON from model output: {text}")
        return json.loads(match.group(0))


def _compact_planning_payload(result: Dict[str, Any]) -> Dict[str, Any]:
    data = result["data"]
    payload = {
        "mode": data["mode"],
        "target_molecule": data["target_molecule"],
        "query_constraints": data.get("query_constraints", data.get("request_params", {})),
        "constraint_summary": data.get("constraint_summary"),
    }
    if data["mode"] == "single_step":
        routes = data.get("recommended_routes") or data.get("retrosynthesis_routes", [])
        payload["recommended_routes"] = [
            {
                "route_rank": route.get("route_rank", i + 1),
                "score": route.get("score", 0),
                "all_reactants_in_stock": route.get("all_reactants_in_stock", False),
                "matched_preferred_reactants": route.get("matched_preferred_reactants", []),
                "reaction_condition": route.get("reaction_condition", []),
                "reactants": route.get("reactants", []),
            }
            for i, route in enumerate(routes)
        ]
    else:
        route = data.get("recommended_route")
        if route is None:
            payload["recommended_route"] = None
        else:
            payload["recommended_route"] = {
                "requested_steps": route.get("requested_steps", route.get("actual_steps", 0)),
                "actual_steps": route.get("actual_steps", len(route.get("steps", []))),
                "completed_requested_steps": route.get("completed_requested_steps", True),
                "matched_preferred_reactants": route.get("matched_preferred_reactants", []),
                "source": route.get("source"),
                "constraint_matched": route.get("constraint_matched"),
                "suspicions": route.get("suspicions", []),
                "final_leaf_reactants": route.get("leaf_reactants") or route.get("final_leaf_reactants", []),
                "steps": [
                    {
                        "step_number": step.get("step_number", i + 1),
                        "expanded_smiles": step.get("expanded_smiles", ""),
                        "matched_preferred_reactants": step.get("matched_preferred_reactants", []),
                        "reaction_condition": step.get("reaction_condition", []),
                        "reactants": [{"smiles": s} for s in step.get("expanded_smiles", "").split(".")],
                    }
                    for i, step in enumerate(route.get("steps", []))
                ],
            }
    return payload


def _leaf_info(smiles: str) -> Dict[str, Any]:
    """Describe one leaf reactant: real molecular weight + real stock status."""
    mw = None
    if Chem is not None and Descriptors is not None:
        try:
            mol = Chem.MolFromSmiles(smiles)
            if mol is not None:
                mw = round(Descriptors.MolWt(mol), 2)
        except Exception:
            mw = None
    in_stock = None
    try:
        state = get_engine_state()
        if state.in_stock is not None:
            in_stock = canonical_smiles(smiles) in state.in_stock
    except Exception:
        in_stock = None
    return {"smiles": smiles, "in_stock": in_stock, "molecular_weight": mw}


def _route_leaf_smiles(route: Dict[str, Any]) -> List[str]:
    return [
        item.get("smiles")
        for item in (route.get("leaf_reactants") or [])
        if isinstance(item, dict) and item.get("smiles")
    ]


def _matched_preferred(route: Dict[str, Any], preferred_canonical: set) -> List[str]:
    matched: List[str] = []
    for smiles in _route_leaf_smiles(route):
        canonical = canonical_smiles(smiles)
        if canonical and canonical in preferred_canonical and canonical not in matched:
            matched.append(canonical)
    return matched


def _carbon_count(smiles: str) -> Optional[int]:
    """Number of carbon atoms in one structure, or None if it cannot be parsed."""
    if not smiles or Chem is None:
        return None
    try:
        mol = Chem.MolFromSmiles(smiles)
    except Exception:
        return None
    if mol is None:
        return None
    return sum(1 for atom in mol.GetAtoms() if atom.GetAtomicNum() == 6)


def _route_acceptable(route: dict, preferred: list) -> bool:
    """路线是否值得展示：必须满足指定原料，且不能是多步零分噪声。"""
    from engine.retro_engine import canonical_smiles as _canon

    pref = {_canon(x) for x in (preferred or []) if _canon(x)}
    if pref:
        matched = route.get("matches_preferred_reactants") or []
        if len(matched) >= len(pref):
            return True
        # 没有标注时，按叶子原料自己判断
        leaves = {_canon(x.get("smiles", "")) for x in (route.get("leaf_reactants") or [])}
        reactants = {_canon(x.get("smiles", "")) for x in (route.get("reactants") or [])}
        return pref.issubset(leaves | reactants)

    if route.get("source") == "retron":
        return True

    for s in route.get("suspicions") or []:
        if str(s).startswith("multiple_zero_score_steps"):
            return False
    leaves = route.get("leaf_reactants") or []
    if leaves:
        stock = sum(1 for x in leaves if x.get("in_stock")) / len(leaves)
        return stock >= 0.5
    return True


def _llm_route_suspicions(target_smiles: str, steps_history: List[Dict[str, Any]]) -> List[str]:
    """Cheap structural sanity check for LLM-designed routes.

    The LLM can invent a plausible-sounding step whose product is a different
    molecule (e.g. phenylacetaldehyde + malonic acid -> cinnamic acid, which is
    actually one CH2 too short).  The engine does not score LLM routes, so
    without this check an invalid draft can become the "recommended" route.

    We check two things that catch the common failure mode:
    - the last forward product must be the requested target;
    - a step may not lose two or more carbons without a known C1 loss
      (decarboxylation/decarbonylation); such a step is flagged for review.
    """
    issues: List[str] = []
    forward = list(reversed(steps_history or []))
    if not forward:
        return ["empty_llm_route"]

    for index, step in enumerate(forward, start=1):
        reactant_smiles = [s for s in (step.get("expanded_smiles") or "").split(".") if s]
        counts = [_carbon_count(s) for s in reactant_smiles]
        product_carbons = _carbon_count(step.get("target_smiles") or "")
        if not reactant_smiles or product_carbons is None or not all(c is not None for c in counts):
            continue
        reactant_carbons = sum(counts)  # type: ignore[arg-type]

        # Only apply a carbon-balance rule to reaction classes where the
        # expected loss is known.  A blanket "lost >=2 carbons is bad" rule
        # would wrongly reject a valid Perkin reaction (loss of acetate, C2).
        reaction_text = " ".join([
            str(step.get("reaction_type") or ""),
            " ".join(str(c) for c in (step.get("reaction_condition") or [])),
        ]).lower()
        has_malonic = any(
            ("OC(=O)CC(=O)O" in s) or ("O=C(O)CC(=O)O" in s)
            for s in reactant_smiles
        )
        # Only the malonic-acid Knoevenagel/Doebner case is checked here.
        # Other C-C bond formations (e.g. Perkin with acetic anhydride) have
        # different, valid carbon losses and must not be rejected by a blanket
        # "lost >=2 carbons" rule.
        if not has_malonic:
            continue

        # Drop salts/ions (e.g. NaOAc) from the carbon sum; they are catalysts,
        # not skeleton-contributing substrates.
        substrate_counts = []
        for s in reactant_smiles:
            mol = Chem.MolFromSmiles(s) if Chem is not None else None
            if mol is None:
                continue
            if any(atom.GetFormalCharge() != 0 for atom in mol.GetAtoms()):
                continue
            substrate_counts.append(_carbon_count(s))
        if not substrate_counts or not all(c is not None for c in substrate_counts):
            continue
        substrate_carbons = sum(substrate_counts)  # type: ignore[arg-type]
        # Knoevenagel/Doebner with malonic acid loses exactly one CO2.
        if product_carbons != substrate_carbons - 1:
            issues.append(f"carbon_balance_mismatch_step_{index}")

    target_canonical = canonical_smiles(target_smiles)
    final_canonical = canonical_smiles(forward[-1].get("target_smiles") or "")
    if target_canonical and final_canonical and target_canonical != final_canonical:
        issues.append("final_product_mismatch")

    if issues:
        issues.append("llm_design_unverified")
    return issues


def _annotate_routes_with_constraint(data: Dict[str, Any], preferred_reactants: List[str]) -> None:
    """Make the recommended route honour a user-specified starting material.

    The engine may return its highest-scoring route even when that route never
    reaches the requested building block. When an LLM-designed route does reach
    it, that route becomes the recommendation and the engine routes are marked
    as unmatched instead of being presented as the plan to follow.
    """
    preferred_canonical = set()
    for smiles in preferred_reactants or []:
        canonical = canonical_smiles(smiles)
        if canonical:
            preferred_canonical.add(canonical)

    constraints = data.setdefault("query_constraints", {})
    constraints["preferred_reactants_canonical"] = sorted(preferred_canonical)

    for route in data.get("all_routes") or []:
        matched = _matched_preferred(route, preferred_canonical)
        # A structurally suspect LLM route must not sit in the
        # "满足指定原料" group, even if its leaf happens to be the requested one.
        if route.get("suspicions"):
            matched = []
        route["matches_preferred_reactants"] = matched

    if not preferred_canonical:
        data["constraint_summary"] = {"preferred_reactants": [], "satisfied": None}
        return

    recommended = data.get("recommended_route") or {}
    recommended_matches = _matched_preferred(recommended, preferred_canonical)
    if recommended_matches:
        recommended["matched_preferred_reactants"] = recommended_matches
        recommended["constraint_matched"] = True
        recommended.setdefault("source", "simpretro")
        data["constraint_summary"] = {
            "preferred_reactants": sorted(preferred_canonical),
            "satisfied": True,
            "by_source": recommended.get("source"),
        }
        return

    matching = [route for route in (data.get("all_routes") or [])
                if route.get("matches_preferred_reactants")]
    # Never promote a route whose structures failed the sanity check just
    # because it happens to use the requested starting material.
    valid_matching = [route for route in matching if not route.get("suspicions")]
    llm_match = next((route for route in valid_matching if route.get("source") == "llm"), None)
    if llm_match is None and valid_matching:
        llm_match = valid_matching[0]

    if llm_match is not None:
        steps = llm_match.get("steps_history") or []
        step_scores = [float(step.get("step_score") or 0) for step in steps]
        data["recommended_route"] = {
            "actual_steps": len(steps),
            "requested_steps": constraints.get("step_count"),
            "completed_requested_steps": True,
            "route_score": llm_match.get("route_score") or None,
            "average_step_score": round(sum(step_scores) / len(step_scores), 4) if step_scores else None,
            "stock_leaf_ratio": None,
            "matched_preferred_reactants": llm_match.get("matches_preferred_reactants") or [],
            "leaf_reactants": llm_match.get("leaf_reactants") or [],
            "steps": steps,
            "source": llm_match.get("source") or "llm",
            "constraint_matched": True,
            "suspicions": llm_match.get("suspicions") or [],
        }
        data["constraint_summary"] = {
            "preferred_reactants": sorted(preferred_canonical),
            "satisfied": True,
            "by_source": data["recommended_route"]["source"],
        }
    else:
        data["constraint_summary"] = {
            "preferred_reactants": sorted(preferred_canonical),
            "satisfied": False,
        }


class RetrosynthesisAgent:
    def __init__(
        self,
        model: Optional[str] = None,
        output_root: Path = DEFAULT_OUTPUT_ROOT,
    ) -> None:
        # 每次请求都重新读取本地配置：在设置页改 Key / 换模型后无需重启服务
        llm = get_llm_settings()
        api_key = llm.get("api_key") or ""
        if not api_key:
            raise ValueError(NO_API_KEY_MESSAGE)

        base_url = llm.get("base_url") or ""
        if base_url:
            self.client = OpenAI(api_key=api_key, base_url=base_url)
        else:
            self.client = OpenAI(api_key=api_key)

        self.model = model or llm.get("model") or DEFAULT_MODEL
        self.output_root = output_root
        self.base_url = base_url

        # Template → reaction_type labels.
        # The curated base file is generated from the course template library
        # (reaction_family) and covers every core template, so a fresh install
        # never needs a per-query LLM classification call.  The runtime cache
        # (LLM-labelled, grows over time) only fills templates the base does not
        # know — the base wins on conflicts so the UI language stays consistent.
        self.template_type_map: Dict[str, str] = {}
        self._template_cache_path = PROJECT_ROOT / "template_reaction_types.json"
        self._template_base_path = PROJECT_ROOT / "template_reaction_types_base.json"
        self._template_cache_dirty = False
        if self._template_cache_path.exists():
            try:
                self.template_type_map.update(
                    json.loads(self._template_cache_path.read_text(encoding="utf-8"))
                )
            except Exception:
                pass
        if self._template_base_path.exists():
            try:
                self.template_type_map.update(
                    json.loads(self._template_base_path.read_text(encoding="utf-8"))
                )
            except Exception:
                pass

    def _uses_deepseek_chat_api(self) -> bool:
        model_name = (self.model or "").lower()
        base_url = self.base_url.lower()
        return "deepseek" in model_name or "deepseek.com" in base_url

    def _llm_text(self, prompt: str) -> str:
        if self._uses_deepseek_chat_api():
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "user", "content": prompt},
                ],
                stream=False,
            )
            return response.choices[0].message.content or ""

        response = self.client.responses.create(
            model=self.model,
            input=prompt,
        )
        return response.output_text

    def _llm_json(self, prompt: str) -> Dict[str, Any]:
        if self._uses_deepseek_chat_api():
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": "Return valid json only.",
                    },
                    {
                        "role": "user",
                        "content": prompt,
                    },
                ],
                response_format={"type": "json_object"},
                stream=False,
            )
            content = response.choices[0].message.content or "{}"
            return _extract_json_object(content)

        return _extract_json_object(self._llm_text(prompt))

    def parse_user_request(self, user_message: str) -> ParsedAgentRequest:
        prompt = f"""
You are a chemistry agent request parser.
Extract a single JSON object from the user's request for a retrosynthesis assistant.

Scenario detection rules (check the user's wording):
- **Default / Scenario A**: If the user only provides a molecule name or SMILES (with no explicit step count, starting material, or carbon constraint), treat it as a SINGLE-STEP retrosynthesis. Set step_count=1 and preferred_reactants=[]. Examples: "retrosynthesis for acetone", "CC(=O)C", "analyze stilbene". This is the most common case.
- **Scenario B**: If the user explicitly asks for multi-step (e.g. "3-step", "multi-step", "多步") with NO starting material and NO carbon constraint, set step_count=N and preferred_reactants=[].
- **Scenario C**: If the user specifies a starting material (e.g. "from toluene", "starting from benzene", "合成…从…") OR a carbon-count constraint (e.g. "≤4C", "不超过4碳", "from 3-carbon building blocks"), set step_count=5 (default unless user specifies) and put the starting material SMILES in preferred_reactants. This is a multi-step retrosynthesis with constraints.
  - **When starting material is specified WITHOUT carbon constraint**: set database to "emol_under_0_carbons" (unrestricted). The starting material acts as the stock constraint — the engine will prioritize routes that reach it.
  - **When carbon constraint is specified WITHOUT starting material**: set database to the matching emol DB below.
  - **When BOTH starting material AND carbon constraint are specified**: set database to the matching emol DB. Both constraints apply.

- **Scenario B** (multi-step, NO starting material, NO carbon constraint): set step_count=3, database="emol_under_0_carbons" (unrestricted). Multi-step search needs the full stock DB to find viable routes.

Carbon-count constraint mapping (only applies when user explicitly specifies a carbon limit):
- Detect phrases like "≤4C", "4碳以内", "不超过4碳", "from ≤4 carbon", "under 4 carbons", "三碳以内" etc.
- Map to the `database` field using this table:

| Max carbons | database value              |
|-------------|---------------------------|
| ≤3C         | emol_under_3_carbons      |
| ≤4C         | emol_under_4_carbons      |
| ≤5C         | emol_under_5_carbons      |
| ≤6C         | emol_under_6_carbons      |
| Unrestricted / 不限制 | emol_under_0_carbons |

- When a carbon constraint is detected, also set step_count=3 (multi-step) unless the user explicitly says single-step.

Top-K extraction:
- If the user specifies "top N", "top-N", "top_k=N" or similar (e.g. "top 5", "top-3"), set top_k=N.
- If the user does not specify, set top_k=null (engine default applies).

Disproportionation / two-product requests (IMPORTANT):
- If the user asks for a reaction that yields TWO products from one substrate (e.g. Cannizzaro disproportionation: aldehyde → alcohol + carboxylic acid; wording like "合成 A 和 B" / "歧化" / "一锅双产物"), do NOT set needs_clarification.
- Choose the FIRST named product as target_smiles (for Cannizzaro, prefer the alcohol if both are named);
- If a starting material is named (e.g. "从呋喃甲醛出发"), put it in preferred_reactants and use Scenario C (multi-step with starting material);
- For Cannizzaro/disproportionation, ALSO add sodium hydroxide to preferred_reactants (SMILES "[Na+].[OH-]"), because the base is consumed stoichiometrically and this forces the base-consuming Cannizzaro route instead of a reduction route;
- Record the other product in summary_of_request as "co-product: <name> (same step)", so the UI can mention it.

Name-to-SMILES resolution:
- If the user provides a molecule name (e.g. "stilbene", "toluene", "aspirin", "acetone"), convert it to SMILES using your chemical knowledge. Put the SMILES in target_smiles (for target) or preferred_reactants (for starting materials). Also record the original name in target_name / preferred_reactant_names.
- **Stereochemistry preservation (CRITICAL)**: Use ISOMERIC SMILES whenever the molecule has known stereochemistry. Use your organic chemistry knowledge to decide:
  - If the molecule name describes a specific isomer (e.g. "trans-stilbene", "L-alanine", "(R)-ibuprofen") → include / \\ @ @@ markers.
  - If the common name conventionally refers to a specific stereoisomer in chemistry (e.g. "stilbene" is trans/E by default, "glucose" is D-glucose) → include the markers.
  - If the molecule genuinely has NO stereochemistry (e.g. acetone, toluene, aspirin, benzene) → use non-isomeric SMILES.
  - Do NOT fabricate stereochemistry for achiral molecules.
- If the user gives an explicit SMILES string, use it directly.
- Only set needs_clarification=true if you truly cannot identify the molecule.

Other:
- Return JSON only.
- If the request language is Chinese, set language to "zh"; otherwise use "en".
- weights should be null unless the user explicitly specifies them.

JSON schema:
{{
  "language": "zh or en",
  "step_count": 1,
  "top_k": "integer or null",
  "target_smiles": "string (canonical SMILES) or null",
  "target_name": "original name if user gave a name, or null",
  "preferred_reactants": ["canonical SMILES", "..."],
  "preferred_reactant_names": ["original name", "..."] (use "" if unknown; never null),
  "database": "string or null (e.g. emol_under_4_carbons)",
  "weights": [0.1, 0.2, 0.5, 0.0] or null,
  "needs_clarification": false,
  "clarification_question": "string or null",
  "summary_of_request": "short summary"
}}

User request:
{user_message}
""".strip()
        parsed = self._llm_json(prompt)
        if isinstance(parsed, dict):
            # LLM 偶尔把名字写成 null；统一清洗，避免 Pydantic 校验直接 500。
            _reactants = parsed.get("preferred_reactants")
            _reactants = _reactants if isinstance(_reactants, list) else []
            _clean_reactants = [
                s.strip() for s in _reactants
                if isinstance(s, str) and s.strip()
            ]
            _names = parsed.get("preferred_reactant_names")
            _names = _names if isinstance(_names, list) else []
            _clean_names = [
                s.strip() if isinstance(s, str) else ""
                for s in _names
            ]
            _clean_names = (_clean_names + [""] * len(_clean_reactants))[:len(_clean_reactants)]
            for _i, _smi in enumerate(_clean_reactants):
                if not _clean_names[_i]:
                    _clean_names[_i] = _smi
            parsed["preferred_reactants"] = _clean_reactants
            parsed["preferred_reactant_names"] = _clean_names
        return ParsedAgentRequest.model_validate(parsed)

    def resolve_request(self, parsed_request: ParsedAgentRequest) -> ResolvedAgentRequest:
        if parsed_request.needs_clarification:
            question = parsed_request.clarification_question or "Please provide the target molecule as a SMILES string."
            raise ValueError(question)

        # LLM now resolves names to SMILES directly; use its output first
        if parsed_request.target_smiles:
            target_smiles = parsed_request.target_smiles
            target_source = "llm"
        elif parsed_request.target_name:
            target_smiles, target_source = resolve_identifier(parsed_request.target_name)
            if target_smiles is None:
                raise ValueError(
                    "I could not reliably resolve the target molecule to a structure. Please provide the target molecule as a SMILES string."
                )
        else:
            raise ValueError("Please provide the target molecule as a SMILES string or a resolvable molecule name.")

        # ── RDKit canonicalization with stereochemistry preservation ──
        # Canonicalize to catch any SMILES issues; use isomericSmiles=True to
        # preserve E/Z and chiral markers that the LLM included.
        from rdkit import Chem
        mol = Chem.MolFromSmiles(target_smiles)
        if mol is not None:
            target_smiles = Chem.MolToSmiles(mol, isomericSmiles=True)

        preferred_inputs = list(parsed_request.preferred_reactants)
        preferred_reactants, unresolved_preferred = resolve_identifier_list(preferred_inputs)
        if unresolved_preferred:
            unresolved_display = ", ".join(unresolved_preferred)
            raise ValueError(
                f"I could not reliably resolve these preferred reactants: {unresolved_display}. Please provide their SMILES strings."
            )

        resolution_notes = [f"target_source={target_source}"]
        return ResolvedAgentRequest(
            language=parsed_request.language or "zh",
            step_count=max(1, parsed_request.step_count),
            top_k=parsed_request.top_k or 5,
            target_smiles=target_smiles,
            preferred_reactants=preferred_reactants,
            database=parsed_request.database or DEFAULT_DATABASE,
            weights=parsed_request.weights or list(DEFAULT_WEIGHTS),
            summary_of_request=parsed_request.summary_of_request,
            resolution_notes=resolution_notes,
        )

    def _prepare_output_dir(self) -> Path:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        run_id = uuid4().hex[:8]
        output_dir = self.output_root / f"{timestamp}_{run_id}"
        output_dir.mkdir(parents=True, exist_ok=True)
        return output_dir

    def explain_results(self, user_message: str, resolved_request: ResolvedAgentRequest, planning_result: Dict[str, Any]) -> str:
        payload = _compact_planning_payload(planning_result)
        lang_dir = "Chinese" if resolved_request.language == "zh" else "English"
        # Only pass essential request info, not full dump
        req_summary = {
            "target_smiles": resolved_request.target_smiles,
            "step_count": resolved_request.step_count,
            "preferred_reactants": resolved_request.preferred_reactants,
            "database": resolved_request.database,
            "summary": resolved_request.summary_of_request,
        }
        prompt = f"""
You are a helpful retrosynthesis agent.
Write the answer in {lang_dir}.

## Output Structure

### 1. Target Information
Start with the target molecule:
- Name (if known from common_names or the user's request)
- SMILES string
- Molecular weight (if available in planning_result)

### 2. Result Summary
- If mode is single_step: summarize the routes in order (up to 3). For each route, briefly state the reaction type and reactants.
- If mode is multi_step: present the routes step-by-step. Show each step's reactants → conditions → product.

### 3. Key Observations
- Preferred reactant matches: if the user specified starting materials, report whether any routes reached them.
- Stock status: mention whether reactants are in-stock or need synthesis.
- If no viable routes were found, say so clearly.

### 4. Disclaimer
End with this exact warning (translated to {lang_dir} if needed):
"⚠️ 以上路线为计算辅助建议，未经实验验证，实际合成前需经专业人员审核。"
Or in English: "⚠️ The routes above are computational suggestions, not experimentally validated. Expert review is required before experimental use."

## Style Rules
- Use markdown headings (##) and bullets for readability.
- Keep the answer practical and concise — avoid repeating raw data verbatim.
- Do NOT fabricate information not present in the planning result.
- Reaction type labels: only name known types (oxidation, reduction, elimination, Diels-Alder, Wittig, Grignard, etc.). If uncertain, omit the type label.
- A route that does not reach the user-specified starting material must never be presented as the recommended route. When `constraint_summary.satisfied` is true and `by_source` is `llm`, present the LLM-designed route as the recommended plan and briefly say that the engine routes do not reach that starting material.
- If the recommended route is LLM-designed, describe it as a model-designed draft that needs teacher review; do not mention numeric scores or a "score" field.
- If `query_constraints.preferred_reactants` is non-empty, explicitly state whether the recommended route uses it.
- If `recommended_route.suspicions` contains items, name them as reliability concerns (e.g. "sulfonation_desulfonation_detour") instead of ignoring them.

Original user request:
{user_message}

Request summary:
{json.dumps(req_summary, indent=2, ensure_ascii=False)}

Planning result summary:
{json.dumps(payload, indent=2, ensure_ascii=False)}
""".strip()
        return self._llm_text(prompt).strip()

    def _assign_reaction_types(self, planning_result: Dict[str, Any]) -> None:
        """Two-phase reaction type assignment: cache lookup + LLM fallback.

        Phase 1: O(1) template cache lookup (template_reaction_types.json).
        Phase 2: For cache misses, sends concrete SMILES + conditions to LLM
                 in a single batch call. Results are saved back to the cache
                 so future runs skip LLM.

        Mutates planning_result in-place.
        """
        data = planning_result.get("data", {})
        mode = data.get("mode", "single_step")
        target_smiles = data.get("target_molecule", {}).get("smiles", "")

        # ── Collect unique step groups (reactants, product, conditions) ──
        # Each group maps to one or more step dicts that share the same transformation.
        StepGroup = Dict[str, Any]  # {reactants, product, conditions, templates, step_refs}
        groups: Dict[tuple, StepGroup] = {}

        def _add_step(reactants, product, conditions, template, step_ref):
            key = (
                tuple(sorted(reactants)),
                product,
                tuple(sorted(str(c) for c in (conditions or []))),
            )
            if key not in groups:
                groups[key] = {
                    "reactants": reactants,
                    "product": product,
                    "conditions": conditions or [],
                    "templates": set(),
                    "step_refs": [],
                }
            groups[key]["templates"].add(template.strip() if template else "")
            groups[key]["step_refs"].append(step_ref)

        if mode == "single_step":
            for route in data.get("retrosynthesis_routes", []):
                _add_step(
                    [r["smiles"] for r in route.get("reactants", [])],
                    target_smiles,
                    route.get("reaction_condition", []),
                    route.get("reaction_template", ""),
                    route,
                )
        else:
            rec = data.get("recommended_route")
            if rec:
                for step in rec.get("steps", []):
                    _add_step(
                        [s.strip() for s in step.get("expanded_smiles", "").split(".") if s.strip()],
                        step.get("target_smiles", ""),
                        step.get("reaction_condition", []),
                        step.get("reaction_template", ""),
                        step,
                    )
            for route in data.get("all_routes", []):
                for step in route.get("steps_history", []):
                    _add_step(
                        [s.strip() for s in step.get("expanded_smiles", "").split(".") if s.strip()],
                        step.get("target_smiles", ""),
                        step.get("reaction_condition", []),
                        step.get("reaction_template", ""),
                        step,
                    )

        if not groups:
            return

        # ── Phase 1: Cache lookup ──
        missed_groups = []  # list of (group_key, group)
        for key, group in groups.items():
            # Steps that already carry a label (e.g. an LLM-designed route or a
            # guided route) need no classification at all.
            if group["step_refs"] and all(
                (ref.get("reaction_type") or "").strip() for ref in group["step_refs"]
            ):
                continue
            # Try each template in this group against the cache
            cached_type = ""
            for tmpl in group["templates"]:
                if tmpl and tmpl in self.template_type_map:
                    ct = self.template_type_map[tmpl]
                    if ct and ct != "Other":
                        cached_type = ct
                        break
            if cached_type:
                for ref in group["step_refs"]:
                    ref["reaction_type"] = cached_type
            else:
                missed_groups.append((key, group))

        if not missed_groups:
            return  # All cache hits — done

        # ── Phase 2: LLM classify cache misses ──
        group_keys = [k for k, _ in missed_groups]
        steps_text_parts = []
        for i, (key, group) in enumerate(missed_groups):
            r_str = " + ".join(group["reactants"])
            c_str = ", ".join(group["conditions"]) if group["conditions"] else "(none)"
            steps_text_parts.append(f"Step {i}: {r_str}  ->  {group['product']}  |  Conditions: {c_str}")

        prompt = f"""You are an expert organic chemist. Identify the reaction type for each step below.

For each step you are given: Reactants -> Product | Conditions

Classify each reaction concisely. Use specific subtypes when the mechanism is clear:
- "Cross-coupling (Gilman cuprate)" for organocopper + organic halide -> coupled product
- "Diels-Alder cycloaddition" for conjugated diene + dienophile -> cyclohexene derivative
- "Fischer esterification" for acid + alcohol -> ester (+ H2O), esp. with H+
- "Hydrolysis" for ester/amide/nitrile + H2O -> acid + alcohol/amine
- "Oxidation" for gain of O or loss of H
- "Reduction" for gain of H or loss of O
- "Elimination" for C=C formation with loss of H2O/HX
- "Substitution (SN2)" for bimolecular nucleophilic substitution
- "Grignard addition" for RMgX + carbonyl -> alcohol
- "Wittig reaction" for Ph3P=CR2 + carbonyl -> alkene
- "Aldol condensation" for enolate + carbonyl -> unsaturated carbonyl
- "Catalytic hydrogenation" for H2 + C=C with Pd/Pt/Ni
- "Halogenation" for Br2/Cl2 addition across C=C
- "Alkylation" for introduction of alkyl group
- Other specific types as appropriate

Return JSON only:
{{"classifications": [{{"step_id": 0, "reaction_type": "Cross-coupling (Gilman cuprate)"}}, ...]}}

Reaction steps:
{chr(10).join(steps_text_parts)}"""

        try:
            result = self._llm_json(prompt)
            for c in result.get("classifications", []):
                idx = c.get("step_id", -1)
                rxn_type = c.get("reaction_type", "")
                if isinstance(idx, int) and 0 <= idx < len(group_keys):
                    key = group_keys[idx]
                    group = groups[key]
                    # Inject into all steps sharing this group
                    for ref in group["step_refs"]:
                        ref["reaction_type"] = rxn_type
                    # Save to cache for each template in this group
                    for tmpl in group["templates"]:
                        if tmpl and rxn_type:
                            self.template_type_map[tmpl] = rxn_type
                            self._template_cache_dirty = True
        except Exception:
            pass  # LLM call failed — steps remain unclassified, fall back to hard-coded

        # Persist cache if it was updated
        if self._template_cache_dirty:
            try:
                self._template_cache_path.write_text(
                    json.dumps(self.template_type_map, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
                self._template_cache_dirty = False
            except Exception:
                pass

    @staticmethod
    def _is_multi_step_scenario(resolved_request) -> bool:
        """Check if the request is Scenario B or C (multi-step)."""
        return resolved_request.step_count > 1

    def _llm_design_routes(self, target_smiles: str, target_name: str,
                           preferred_smiles_list: list, preferred_names: list,
                           step_count: int, language: str,
                           strategy: Optional[dict] = None) -> list:
        """Retro-Learn+LLM designed synthetic routes (always called for Scenario B/C).

        Returns a list of route dicts compatible with planning_result['data']['all_routes'].
        """
        target_label = target_name or target_smiles
        lang_hint = "Chinese" if language == "zh" else "English"

        if preferred_smiles_list:
            starting_label = ", ".join(preferred_names) if preferred_names else ", ".join(preferred_smiles_list)
            starting_line = f"Starting material(s): {starting_label} ({', '.join(preferred_smiles_list)})"
        else:
            starting_line = ("Starting materials: any commercially available building blocks "
                             "(choose practical, common reagents)")

        # ── Functional-group reference ──
        # Give the model the same coarse-grained view a chemist uses: which
        # groups are present, and which textbook transformations operate on
        # them.  This keeps the model inside the course reaction palette instead
        # of inventing exotic steps, and it is also the key used by the step
        # validator below.
        fg_block = ""
        target_fg: Dict[str, int] = {}
        starting_fg: Dict[str, int] = {}
        if fg_fingerprint is not None:
            try:
                target_fg = fg_fingerprint(target_smiles)
                for smi in preferred_smiles_list or []:
                    for gid, count in (fg_fingerprint(smi) or {}).items():
                        starting_fg[gid] = starting_fg.get(gid, 0) + count
            except Exception:
                target_fg, starting_fg = {}, {}
        if target_fg or starting_fg:
            lines = []
            if target_fg:
                lines.append(f"Target functional groups: {fg_pretty(target_fg)}")
            if starting_fg:
                lines.append(f"Starting-material functional groups: {fg_pretty(starting_fg)}")
            try:
                play = fg_playbook(set(target_fg) | set(starting_fg), limit=10)
            except Exception:
                play = []
            if play:
                lines.append("Reference textbook transformations (prefer these):")
                lines.extend(play)
            fg_block = "\n".join(lines)

        strategy_block = ""
        if strategy:
            try:
                strategy_block = fg_strategy.prompt_block(strategy)
            except Exception:
                strategy_block = ""

        prompt = f"""You are an expert synthetic organic chemist. Design exactly 1 practical synthetic route.

Target molecule: {target_label} ({target_smiles})
{starting_line}
Maximum steps: {step_count}
{strategy_block}
{fg_block}

Functional-group rules (must follow):
- Every step must consume or form at least one functional group, or form/break a ring.
- Follow the retrosynthetic strategy block first: each step should realize one listed strategy when possible.
- Use only standard textbook transformations from the reference list when they apply.
- Do not use a reagent that would destroy a functional group that has to survive to the final product.
- Every intermediate must be written as a valid, canonical SMILES.

For each route, describe the forward synthesis step-by-step. For each step, provide:
- Reactants (canonical SMILES)
- Product (canonical SMILES)
- Reaction conditions (reagents, solvent, temperature)
- Reaction type/name

Return JSON only:
{{
  "routes": [
    {{
      "summary": "brief description of the route strategy",
      "steps": [
        {{
          "step_number": 1,
          "reactants": ["Cc1ccccc1"],
          "product": "O=Cc1ccccc1",
          "conditions": "KMnO4, H2SO4, heat",
          "reaction_type": "Oxidation"
        }},
        ...
      ]
    }}
  ]
}}

Write the response in {lang_hint}. Use standard organic chemistry knowledge — avoid exotic or untested transformations.
""".strip()

        try:
            result = self._llm_json(prompt)
            routes = result.get("routes", [])
        except Exception:
            return []

        # Convert LLM output to planning_result route format
        converted = []
        for rank, route in enumerate(routes[:1], start=1):  # always exactly 1 route
            steps_data = route.get("steps", [])
            if not steps_data:
                continue

            leaf_reactants = []
            seen_leaves = set()
            forward_steps = []
            all_intermediates = set()
            invalid_steps = []

            for i, step in enumerate(steps_data):
                step_num = i + 1
                raw_reactants = step.get("reactants", []) or []
                raw_product = step.get("product", "") or ""
                conditions_raw = step.get("conditions", "")
                rxn_type = step.get("reaction_type", "")

                # Canonicalize every SMILES before it participates in graph
                # bookkeeping.  String comparison used to treat a differently
                # written intermediate as an external starting material.
                reactants = []
                for r in raw_reactants:
                    canon = canonical_smiles(r) if isinstance(r, str) and r else None
                    if canon is None:
                        invalid_steps.append(step_num)
                        canon = r if isinstance(r, str) else ""
                    if canon and canon not in reactants:
                        reactants.append(canon)
                product = canonical_smiles(raw_product) if raw_product else None
                if product is None:
                    invalid_steps.append(step_num)
                    product = raw_product

                # Split conditions string into list
                if isinstance(conditions_raw, str):
                    conditions = [c.strip() for c in conditions_raw.split(",") if c.strip()]
                elif isinstance(conditions_raw, list):
                    conditions = [str(c).strip() for c in conditions_raw if str(c).strip()]
                else:
                    conditions = []

                # Track which reactants are external (not produced by earlier steps)
                for r in reactants:
                    if r not in all_intermediates and r not in seen_leaves:
                        seen_leaves.add(r)
                        leaf_reactants.append(_leaf_info(r))

                all_intermediates.add(product)

                forward_steps.append({
                    "target_smiles": product,
                    "expanded_smiles": ".".join(reactants),
                    "reaction_template": "",
                    "reaction_condition": conditions,
                    "step_score": 0,
                    "reaction_type": rxn_type,
                })

            # Engine stores steps in retrosynthetic order (step 1 = last forward step).
            # visualize.py reverses for display. So we reverse forward_steps and renumber.
            steps_history = list(reversed(forward_steps))
            for i, s in enumerate(steps_history):
                s["step_number"] = i + 1

            suspicions = _llm_route_suspicions(target_smiles, steps_history)
            if invalid_steps:
                bad = "、".join(str(n) for n in sorted(set(invalid_steps)))
                suspicions.append(f"第{bad}步 SMILES 无法解析（结构校验）")
            if fg_validate_route is not None:
                try:
                    suspicions.extend(fg_validate_route(steps_history, target_smiles))
                except Exception:
                    pass
            # De-duplicate while preserving order.
            suspicions = list(dict.fromkeys(suspicions))

            converted.append({
                "route_rank": rank + 900,
                "route_score": 0,
                "steps": len(steps_data),
                "source": "Retro-Learn+LLM designed",
                "leaf_reactants": leaf_reactants,
                "steps_history": steps_history,
                "suspicions": suspicions,
                "fg_context": {
                    "target": fg_pretty(target_fg) if target_fg else "无",
                    "starting": fg_pretty(starting_fg) if starting_fg else "无",
                },
            })

        return converted

    def _offline_summary(self, resolved_request: ResolvedAgentRequest,
                         planning_result: Dict[str, Any]) -> str:
        """Deterministic markdown summary — no LLM call.

        The chat UI builds its own reply from structured data and never renders
        this field, so spending a full model round-trip here only added latency.
        """
        data = planning_result.get("data") or {}
        target = (data.get("target_molecule") or {}).get("smiles") or resolved_request.target_smiles
        lines = [f"### 目标分子\n`{target}`"]
        if data.get("mode") == "single_step":
            lines.append("### 单步切断方案")
            for route in (data.get("retrosynthesis_routes") or [])[:3]:
                reactants = " + ".join(
                    r.get("smiles", "") for r in (route.get("reactants") or [])
                )
                cond = ", ".join(route.get("reaction_condition") or []) or "标准条件"
                lines.append(f"- {reactants} → 目标（{cond}）")
        else:
            rec = data.get("recommended_route") or {}
            lines.append("### 合成路线")
            for step in rec.get("steps") or []:
                lines.append(
                    f"- 第 {step.get('step_number')} 步："
                    f"`{step.get('expanded_smiles')}` → `{step.get('target_smiles')}`"
                )
        lines.append("")
        lines.append("⚠️ 以上路线为计算辅助建议，未经实验验证，实际合成前需经专业人员审核。")
        return "\n".join(lines)

    def run(self, user_message: str, guided_route: Optional[dict] = None) -> Dict[str, Any]:
        parsed_request = None
        if fast_parse_request is not None:
            try:
                rule_parsed = fast_parse_request(user_message)
            except Exception:
                rule_parsed = None
            if rule_parsed:
                try:
                    parsed_request = ParsedAgentRequest.model_validate(rule_parsed)
                except Exception:
                    parsed_request = None
        if parsed_request is None:
            parsed_request = self.parse_user_request(user_message)
        output_dir = self._prepare_output_dir()
        (output_dir / "parsed_request.json").write_text(
            json.dumps(parsed_request.model_dump(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        try:
            resolved_request = self.resolve_request(parsed_request)
        except ValueError as exc:
            clarification = {
                "status": "needs_clarification",
                "message": str(exc),
                "reply_markdown": str(exc),
                "parsed_request": parsed_request.model_dump(),
                "output_dir": str(output_dir),
            }
            (output_dir / "agent_result.json").write_text(
                json.dumps(clarification, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            return clarification

        (output_dir / "resolved_request.json").write_text(
            json.dumps(resolved_request.model_dump(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        # ── 官能团逆合成策略（先定断键策略，再让引擎执行） ──
        strategy = None
        if fg_strategy is not None:
            try:
                strategy = fg_strategy.analyze(
                    resolved_request.target_smiles,
                    parsed_request.target_name or "",
                )
            except Exception:
                strategy = None
        retron = None
        if retron_library is not None:
            try:
                retron = retron_library.analyze(resolved_request.target_smiles)
            except Exception:
                retron = None
        _fam = list((retron or {}).get("families") or [])
        for _f in (strategy or {}).get("preferred_families") or []:
            if _f not in _fam:
                _fam.append(_f)
        strategy_families = _fam[:14] or None
        skeleton = None
        if skeleton_strategy is not None:
            try:
                skeleton = skeleton_strategy.analyze(resolved_request.target_smiles)
            except Exception:
                skeleton = None

        # ── Check cache by target SMILES + scenario key ──
        cache_key = self._cache_key(resolved_request)
        cached = self._load_cache(cache_key)
        if cached is not None:
            # Copy cached files into this run's output dir for frontend serving
            for fname in ("planning_result.json", "route_view.html", "agent_reply.md"):
                src = CACHE_ROOT / cache_key / fname
                if src.exists():
                    shutil.copy2(str(src), str(output_dir / fname))
            # Return cached result with new output_dir
            cached["output_dir"] = str(output_dir)
            cached["cached"] = True
            cached["parsed_request"] = parsed_request.model_dump()
            cached["resolved_request"] = resolved_request.model_dump()
            # Update viz_html path to new output dir
            if cached.get("viz_html"):
                viz_new = output_dir / "route_view.html"
                cached["viz_html"] = str(viz_new) if viz_new.exists() else None
            (output_dir / "agent_result.json").write_text(
                json.dumps(cached, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            return cached

        # ── Run engine (cache miss) ──
        preferred = resolved_request.preferred_reactants
        if resolved_request.step_count == 1:
            planning_result = run_retrosynthesis(
                smiles=resolved_request.target_smiles,
                database_name=resolved_request.database,
                weights=resolved_request.weights,
                preferred_reactants=preferred,
                top_k=5,
                family_filter=strategy_families,
                base_dir=str(ENGINE_ROOT),
                show_progress=False,
            )
            if strategy_families and not (
                planning_result.get("data", {}).get("retrosynthesis_routes") or []
            ):
                planning_result = run_retrosynthesis(
                    smiles=resolved_request.target_smiles,
                    database_name=resolved_request.database,
                    weights=resolved_request.weights,
                    preferred_reactants=preferred,
                    top_k=5,
                    family_filter=None,
                    base_dir=str(ENGINE_ROOT),
                    show_progress=False,
                )
                planning_result.setdefault("data", {})["strategy_fallback"] = True
        elif preferred:
            # Scenario C: multi-step with preferred reactant
            # Direct beam search with default 5 steps (no incremental trial)
            target_steps = resolved_request.step_count if resolved_request.step_count > 1 else 5
            planning_result = plan_retrosynthesis(
                smiles=resolved_request.target_smiles,
                steps=target_steps,
                first_step_families=strategy_families,
                database_name=resolved_request.database,
                weights=resolved_request.weights,
                preferred_reactants=preferred,
                base_dir=str(ENGINE_ROOT),
                beam_width=8,
                per_step_top_k=3,
            )
        else:
            planning_result = plan_retrosynthesis(
                smiles=resolved_request.target_smiles,
                steps=resolved_request.step_count,
                first_step_families=strategy_families,
                database_name=resolved_request.database,
                weights=resolved_request.weights,
                preferred_reactants=preferred,
                base_dir=str(ENGINE_ROOT),
                beam_width=8,
                per_step_top_k=3,
            )
        # ── retron 直连：模板库覆盖不好的经典反应，直接给断键方案 ──
        if retron and retron_rules is not None:
            try:
                _rr = retron_rules.build_routes(resolved_request.target_smiles, retron)
            except Exception:
                _rr = []
            if _rr:
                _data = planning_result.setdefault("data", {})
                _target = resolved_request.target_smiles
                for _r in _rr:
                    _smis = list(_r["reactants"])
                    _step = {
                        "step_number": 1,
                        "target_smiles": _target,
                        "expanded_smiles": ".".join(_smis),
                        "reaction_condition": list(_r.get("condition") or []),
                        "reaction_type": _r.get("reaction_type", ""),
                        "reaction_template": "",
                        "step_score": float(_r.get("score") or 0),
                    }
                    _leaves = [{"smiles": s, "in_stock": True} for s in _smis]
                    _multi_route = {
                        "route_rank": 1,
                        "route_score": float(_r.get("score") or 0),
                        "steps": 1,
                        "steps_history": [_step],
                        "leaf_reactants": _leaves,
                        "source": "retron",
                        "reaction_type": _r.get("reaction_type", ""),
                        "suspicions": [],
                    }
                    _single_route = {
                        "route_rank": 1,
                        "score": float(_r.get("score") or 0),
                        "reaction_template": "retron",
                        "reaction_condition": list(_r.get("condition") or []),
                        "reaction_type": _r.get("reaction_type", ""),
                        "reactants": [{"smiles": s, "in_stock": True, "molecular_weight": None} for s in _smis],
                        "all_reactants_in_stock": False,
                    }
                    if resolved_request.step_count == 1:
                        _data["mode"] = "single_step"
                        _data["retrosynthesis_routes"] = [_single_route] + list(_data.get("retrosynthesis_routes") or [])
                    else:
                        _data["all_routes"] = [_multi_route] + list(_data.get("all_routes") or [])
                        if not _data.get("all_routes"):
                            _data["mode"] = "multi_step"

        # ── 先淘汰不满足指定原料 / 明显噪声的路线 ──
        _pdata = planning_result.setdefault("data", {})
        _routes = _pdata.get("all_routes") or _pdata.get("retrosynthesis_routes") or []
        if _routes:
            _routes = [r for r in _routes if _route_acceptable(r, preferred)]
            if _pdata.get("all_routes") is not None:
                _pdata["all_routes"] = _routes
            if _pdata.get("retrosynthesis_routes") is not None:
                _pdata["retrosynthesis_routes"] = _routes
            if not _routes:
                _pdata["constraint_unmet"] = bool(preferred)

        # ── 机理图精修：先让 Retro-Learn 出候选，再用机理库选最扎实的一条 ──
        try:
            if mechanism_refine is not None:
                mechanism_refine.refine(planning_result)
        except Exception:
            pass
        _pdata = planning_result.setdefault("data", {})
        for _k in ("retrosynthesis_routes", "all_routes"):
            if _pdata.get(_k):
                _pdata[_k] = _pdata[_k][:1]
        if strategy:
            try:
                planning_result.setdefault("data", {})["retro_strategy"] = strategy
            except Exception:
                pass
        if skeleton:
            try:
                planning_result.setdefault("data", {})["skeleton_analysis"] = skeleton
            except Exception:
                pass
        if retron:
            try:
                planning_result.setdefault("data", {})["retron_analysis"] = retron
            except Exception:
                pass

        # ── Assign reaction types (cache lookup + LLM fallback) ──
        self._assign_reaction_types(planning_result)

        # ── Scenario B/C LLM supplement: always generate 1 LLM route ──
        _has_engine_routes = bool(
            ((planning_result.get("data") or {}).get("all_routes")
             or (planning_result.get("data") or {}).get("retrosynthesis_routes"))
        )
        if guided_route or not _has_engine_routes:  # 引擎无路线时，单步也允许大模型兜底
            if guided_route:
                # Use externally provided guided route instead of internal LLM generation
                llm_routes = [guided_route]
            else:
                llm_routes = self._llm_design_routes(
                    target_smiles=resolved_request.target_smiles,
                    target_name=parsed_request.target_name or "",
                    preferred_smiles_list=preferred,
                    preferred_names=parsed_request.preferred_reactant_names,
                    step_count=resolved_request.step_count,
                    language=resolved_request.language,
                    strategy=strategy,
                )
            if llm_routes:
                data = planning_result.setdefault("data", {})
                existing = data.get("all_routes", [])

                # Tag engine routes with source
                for r in existing:
                    r.setdefault("source", "simpretro")

                # Ensure LLM routes have source marker and a sortable score.
                # They are not engine-scored: keep 0 only for ordering/ranking
                # and mark them unscored so every presentation can say
                # "LLM 设计（未评分）" instead of showing a meaningless 0.
                for r in llm_routes:
                    r["source"] = "llm"
                    r["unscored"] = True
                    if r.get("route_score") is None:
                        r["route_score"] = 0

                # 不做评分排序：引擎路线保持原顺序，大模型路线附在后面
                combined = (list(existing) + list(llm_routes))[:1]  # 只输出 1 条路线
                for i, r in enumerate(combined):
                    r["route_rank"] = i + 1
                data["all_routes"] = combined
                if resolved_request.step_count == 1:
                    # 单步兜底路线改用多步渲染格式（steps_history）
                    data["mode"] = "multi_step"

                # Update message
                planning_result["message"] = (
                    f"Engine found {len(existing)} route(s); "
                    f"LLM designed {len(llm_routes)} additional route(s)."
                )

            # ── Constraint handling: a route must actually reach the user's
            # specified starting material before it may be recommended. ──
            data = planning_result.setdefault("data", {})
            data["query_constraints"] = {
                "target_smiles": resolved_request.target_smiles,
                "step_count": resolved_request.step_count,
                "preferred_reactants": list(resolved_request.preferred_reactants),
                "database": resolved_request.database,
            }
            _annotate_routes_with_constraint(data, resolved_request.preferred_reactants)

            # LLM 路线也要做约束确认 + 机理精修
            try:
                _pref = set((data.get("query_constraints") or {}).get("preferred_reactants_canonical") or [])
                _routes = data.get("all_routes") or []
                if _routes:
                    _chosen = _routes[0]
                    _ok = (not _pref) or (
                        len(_chosen.get("matches_preferred_reactants") or []) >= len(_pref)
                    )
                    data["constraint_unmet"] = (not _ok) if _pref else False
                    if _pref and _ok and _chosen.get("source") == "llm":
                        summary = data.setdefault("constraint_summary", {})
                        summary["satisfied"] = True
                        summary["by_source"] = "llm"
                if mechanism_refine is not None:
                    mechanism_refine.refine(planning_result)
            except Exception:
                pass

        (output_dir / "planning_result.json").write_text(
            json.dumps(planning_result, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        # Generate visualization HTML
        viz_html_path = output_dir / "route_view.html"
        try:
            subprocess.run(
                [sys.executable, str(PROJECT_ROOT / "visualize.py"),
                 str(output_dir / "planning_result.json"),
                 "-o", str(viz_html_path),
                 "--lang", resolved_request.language],
                check=True, capture_output=True,
                cwd=str(PROJECT_ROOT),
            )
        except Exception:
            viz_html_path = None

        explanation = self._offline_summary(resolved_request, planning_result)
        (output_dir / "agent_reply.md").write_text(explanation, encoding="utf-8")

        result = {
            "status": "success",
            "message": "Agent run completed.",
            "reply_markdown": explanation,
            "parsed_request": parsed_request.model_dump(),
            "resolved_request": resolved_request.model_dump(),
            "planning_result": planning_result,
            "output_dir": str(output_dir),
            "viz_html": str(viz_html_path) if viz_html_path and viz_html_path.exists() else None,
            "cached": False,
        }
        (output_dir / "agent_result.json").write_text(
            json.dumps(result, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        # ── Save to cache ──
        self._save_cache(cache_key, output_dir)

        return result

    # ── Cache helpers ──

    @staticmethod
    def _cache_key(resolved_request: ResolvedAgentRequest) -> str:
        """Build a deterministic cache key from target SMILES + scenario params."""
        from hashlib import md5
        smiles = resolved_request.target_smiles
        step = resolved_request.step_count
        db = resolved_request.database or "default"
        preferred = sorted(resolved_request.preferred_reactants)
        raw = f"{smiles}|{step}|{db}|{','.join(preferred)}|{CACHE_SCHEMA}"
        digest = md5(raw.encode()).hexdigest()[:8]
        # Use SMILES as readable prefix (sanitize for filesystem)
        safe_smiles = re.sub(r'[\\/:*?"<>|\s]', '_', smiles)[:40]
        return f"{safe_smiles}_{step}step_{db}_{digest}"

    @staticmethod
    def _load_cache(cache_key: str) -> Optional[Dict[str, Any]]:
        """Load cached result if available."""
        cache_dir = CACHE_ROOT / cache_key
        result_file = cache_dir / "agent_result.json"
        if not result_file.exists():
            return None
        try:
            data = json.loads(result_file.read_text(encoding="utf-8"))
            if data.get("status") == "success":
                return data
        except Exception:
            pass
        return None

    @staticmethod
    def _save_cache(cache_key: str, output_dir: Path) -> None:
        """Copy key output files to cache directory."""
        cache_dir = CACHE_ROOT / cache_key
        cache_dir.mkdir(parents=True, exist_ok=True)
        for fname in ("planning_result.json", "route_view.html", "agent_reply.md", "agent_result.json"):
            src = output_dir / fname
            if src.exists():
                shutil.copy2(str(src), str(cache_dir / fname))
