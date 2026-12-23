"""Case-sensitive, offline abbreviation lookup and single-attachment fragments."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from rdkit import Chem


@dataclass(frozen=True)
class Entry:
    token: str
    kind: str
    zh: str
    en: str
    page: int | None
    aliases: tuple[str, ...] = ()
    smiles: str = ""
    side: str = ""
    example: str = ""
    note: str = ""


_TABLE = str.maketrans("₀₁₂₃₄₅₆₇₈₉‐‑–−（）", "0123456789----()")


def normalize(text: str) -> str:
    # Do not case-fold or turn superscript charges into counts.
    return text.strip().translate(_TABLE)


def _load():
    path = Path(__file__).with_name("data") / "chemical_abbreviations.json"
    index = {}
    entries = []
    for row in json.loads(path.read_text(encoding="utf-8")):
        row["aliases"] = tuple(row.get("aliases", ()))
        item = Entry(**row)
        entries.append(item)
        for name in (item.token, *item.aliases):
            index.setdefault(normalize(name), []).append(item)
    return tuple(entries), {name: tuple(items) for name, items in index.items()}


ENTRIES, _INDEX = _load()
SPELLINGS = tuple(sorted(_INDEX, key=len, reverse=True))


def lookup(label: str) -> tuple[Entry, ...]:
    """Preserve all senses, including Ar and DCE."""
    return _INDEX.get(normalize(label), ())


def terminal(label: str, side: str) -> Entry:
    """Side means the label's position relative to the chain."""
    if side not in ("left", "right"):
        raise ValueError("连接方向须为 left 或 right")
    matches = lookup(label)
    if len(matches) != 1:
        raise ValueError(f"{label} 有多种含义，请明确结构" if matches else f"未收录 {label}")
    entry = matches[0]
    if entry.kind not in ("group", "placeholder"):
        raise ValueError(f"{label}（{entry.zh}）不能作为单价端基")
    if entry.side not in ("both", side):
        raise ValueError(f"请核对 {label} 的书写方向")
    return entry


def add_terminal(mol: Chem.RWMol, label: str, side: str) -> int:
    """Copy a fragment and return the atom to bond to. Keep unlabeled R dummies."""
    entry = terminal(label, side)
    fragment = Chem.RWMol(Chem.MolFromSmiles(entry.smiles))
    port, = [a for a in fragment.GetAtoms() if a.GetAtomMapNum() == 1]
    atom, = port.GetNeighbors()
    anchor, idx = atom.GetIdx(), port.GetIdx()
    fragment.RemoveAtom(idx)
    offset = mol.GetNumAtoms()
    mol.InsertMol(fragment)
    return offset + anchor - int(anchor > idx)
