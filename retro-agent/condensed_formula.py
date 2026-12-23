"""Offline parser for a bounded subset of linear condensed structural formulae.

Only explicitly indicated connectivity is used. No SMILES/name fallback.
"""
from __future__ import annotations

import re

from rdkit import Chem

from chemical_abbreviations import SPELLINGS, add_terminal, lookup, normalize

# Symbol, explicit hydrogens, available bond order. Require all slots to be used.
_UNITS = {
    "CH2": ("C", 2, 2), "CH": ("C", 1, 3),
    "C": ("C", 0, 4), "NH": ("N", 1, 2), "N": ("N", 0, 3),
    "O": ("O", 0, 2), "S": ("S", 0, 2),
}
_LABELS = {"CH3": "Me", "H3C": "Me", "C2H5": "Et"}
_WORDS = sorted(set(SPELLINGS) | _UNITS.keys() | _LABELS.keys(), key=len, reverse=True)
_BONDS = {"-": 1, "=": 2, "#": 3, "≡": 3}
_ORDERS = {1: Chem.BondType.SINGLE, 2: Chem.BondType.DOUBLE, 3: Chem.BondType.TRIPLE}


class _Parser:
    def __init__(self, text):
        self.text = text
        self.pos = 0
        self.mol = Chem.RWMol()
        self.remaining = {}

    def fail(self, reason):
        raise ValueError(f"第 {min(self.pos + 1, len(self.text))} 个字符附近，{reason}")

    def peek(self):
        return self.text[self.pos:self.pos + 1]

    def connect(self, first, second, order):
        for idx in (first, second):
            self.remaining[idx] -= order
            if self.remaining[idx] < 0:
                self.fail("连接数过多，请核对支链和键级")
        self.mol.AddBond(first, second, _ORDERS[order])

    def unit(self, side):
        tail = self.text[self.pos:]
        for word in _WORDS:
            if tail.startswith(word):
                # Leave OH intact in EtOH, MeOH and ROH.
                if word in ("EtO", "MeO", "RO") and tail[len(word):] == "H":
                    continue
                break
        else:
            self.fail("无法识别该符号，请核对简式")
        if word in _UNITS:
            symbol, h, slots = _UNITS[word]
            atom = Chem.Atom(symbol)
            atom.SetNoImplicit(True)
            atom.SetNumExplicitHs(h)
            idx = self.mol.AddAtom(atom)
        else:
            try:
                idx = add_terminal(self.mol, _LABELS.get(word, word), side)
            except ValueError as exc:
                self.fail(str(exc))
            slots = 1
        if self.mol.GetNumAtoms() > 180:
            self.fail("结构超过 180 个原子")
        self.remaining[idx] = slots
        self.pos += len(word)
        return idx

    def chain(self, parent=None, depth=0):
        if depth > 8:
            self.fail("括号嵌套过深")
        prev = parent
        leading = []
        while self.peek() and self.peek() != ")":
            if self.peek() == "(":
                self.pos += 1
                start = self.pos
                if prev is None:
                    # (CH3)3C... branches point to the following atom.
                    leading.append(self.unit("left"))
                else:
                    self.chain(prev, depth + 1)
                if self.peek() != ")":
                    self.fail("请核对右括号")
                end = self.pos
                self.pos += 1
                count = re.match(r"[0-9]+", self.text[self.pos:])
                if count:
                    n = count.group()
                    if n not in ("2", "3", "4"):
                        self.fail("这里只支持同一原子上的 2 至 4 个重复支链")
                    for _ in range(int(n) - 1):
                        self.pos = start
                        if prev is None:
                            leading.append(self.unit("left"))
                        else:
                            self.chain(prev, depth + 1)
                        assert self.pos == end
                    self.pos = end + 1 + len(n)
                continue
            order = _BONDS.get(self.peek())
            if order:
                if prev is None:
                    self.fail("键前缺少原子")
                self.pos += 1
            idx = self.unit("left" if prev is None and not leading else "right")
            if prev is not None:
                self.connect(prev, idx, order or 1)
            for branch in leading:
                self.connect(branch, idx, 1)
            leading.clear()
            prev = idx
        if prev == parent or leading:
            self.fail("缺少主链或支链")


def parse_formula(text: str) -> str:
    """Return a canonical structure or an editable wildcard draft, never guess an isomer."""
    if not isinstance(text, str) or len(text) > 256:
        raise ValueError("请输入 256 个字符以内的单个简式")
    text = normalize(text)
    if not text or lookup(text):
        raise ValueError("需要完整结构简式，单个缩写请查字典")
    if re.fullmatch(r"C[2-9][0-9]*H[0-9]+(?:[A-Z][a-z]?[0-9]*)*", text) and not text.startswith("C2H5"):
        raise ValueError("请写出连接关系，不能仅由分子式确定结构")
    # Internal ester group before a numbered substituent, not terminal COOR.
    text = re.sub(r"COO(?=R[12](?![0-9]))", "C(=O)O-", text)
    parser = _Parser(text)
    parser.chain()
    if parser.peek():
        parser.fail("多余的右括号")
    if any(parser.remaining.values()):
        raise ValueError("连接数不完整，请核对氢数、括号和键级")
    Chem.SanitizeMol(parser.mol)
    return Chem.MolToSmiles(parser.mol)


if __name__ == "__main__":
    import argparse
    cli = argparse.ArgumentParser(description="离线查询化学缩写或解析单个简式")
    cli.add_argument("text")
    arg = cli.parse_args().text
    entries = lookup(arg)
    if entries:
        for item in entries:
            print(item.token, item.zh, item.en, item.smiles, item.note)
    else:
        try:
            result = parse_formula(arg)
        except ValueError as error:
            cli.error(str(error))
        print("通式草图" if "*" in result else "SMILES", result)
