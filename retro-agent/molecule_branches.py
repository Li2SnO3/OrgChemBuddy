"""Conservative visual hints for a simple horizontal zigzag with vertical branches.

These are stroke measurements. They do not establish atom identities, a molecular
graph, or bond orders. Only offer an editable hypothesis for one manually selected molecule.
"""
import json
from PIL import Image, ImageFilter
import numpy as np
from rdkit import Chem

from chemical_abbreviations import add_terminal


def _ink(im, radius, contrast):
    background = np.asarray(im.filter(ImageFilter.BoxBlur(radius)), dtype=int)
    return np.asarray(im, dtype=int) < background - contrast


def _long_component(mask):
    """Keep a single wide connected shape, ignoring disconnected handwriting."""
    h, w = mask.shape
    bits = np.pad(mask, 1).astype("uint8").ravel()
    stride = w + 2
    neighbors = [dy*stride + dx for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dx or dy]
    chain = None
    for start in np.flatnonzero(bits).tolist():
        if not bits[start]:
            continue
        bits[start] = 0
        cells = [start]
        for point in cells:
            for delta in neighbors:
                pos = point + delta
                if bits[pos]:
                    cells.append(pos)
                    bits[pos] = 0
        if len(cells) < w * .28:
            continue
        y, x = np.divmod(cells, stride)
        if np.ptp(x) > .28*w and np.ptp(y) > .16*h:
            if chain is not None:
                return None
            chain = cells
    if chain is None:
        return None
    bits[chain] = 1
    return bits.reshape(h + 2, w + 2)[1:-1, 1:-1]


def junctions(image):
    """Look for vertical ink runs joining a common baseline near one end."""
    im = image.copy()
    im.thumbnail((384, 320))
    w, h = im.size
    if min(w, h) < 80:
        return []
    ink = _ink(im, max(5, w//24), 50)
    mask = _long_component(np.asarray(Image.fromarray(ink).filter(ImageFilter.MaxFilter(5))))
    if mask is None:
        return []
    edges = np.diff(np.pad(mask.T.astype(np.int8), ((0, 0), (1, 1))), axis=1)
    columns, tops = np.where(edges == 1)
    lengths = np.where(edges == -1)[1] - tops
    # Merge nearby strokes, including possible double bonds.
    runs = []
    for x, y, height in zip(columns.tolist(), tops.tolist(), lengths.tolist()):
        if not .12*w < x < .88*w or height < max(w*.076, h*.09):
            continue
        if runs and x <= runs[-1][1] + .035*w:
            left, _, top, bottom = runs.pop()
            runs.append((left, x, min(top, y), max(bottom, y+height)))
        else:
            runs.append((x, x, y, y+height))

    result = []
    gap = round(.035*w)
    for left, right, top, bottom in runs:
        sides = [np.flatnonzero(mask[:, x]) for x in (left-gap, right+gap)]
        if any(not side.size for side in sides):
            continue
        a, b = [round(float(np.median(side))) for side in sides]
        if abs(a-b) >= gap*2.4 or abs(a+b-top-bottom) < (bottom-top)*.65:
            continue
        result.append((round((left+right)/2)/w, a+b > top+bottom, top/h, bottom/h))
    return result


def _label_strip(groups):
    page = Image.new("RGB", (len(groups)*208, 250), "white")
    for i, group in enumerate(groups):
        box = Image.fromarray(_ink(group, 20, 72)).getbbox()
        if not box:
            return None
        label = group.crop(box)
        size = tuple(max(1, round(150*d/max(label.size))) for d in label.size)
        label = label.resize(size)
        page.paste(label, (i*208 + (208-label.width)//2, (250-label.height)//2))
    return page


def _branch_labels(im, branches):
    w, h = im.size
    ink = _ink(im, max(5, w//30), 45)
    groups = [im.crop((0, 0, int(w*(branches[0][0]-.076)), h))]
    orders = []
    for x, up, top, bottom in branches:
        # Sample near the chain, away from the terminal letters.
        center, radius = int(w*x), round(.055*w)
        shaft = ink[int(top*h):int(bottom*h), center-radius:center+radius]
        if not up:
            shaft = shaft[::-1]
        shaft = shaft[round(.4*len(shaft)):round(.82*len(shaft))]
        starts = np.diff(np.pad(shaft.astype(np.int8), ((0, 0), (1, 1))), axis=1)
        strokes = (starts == 1).sum(axis=1)
        order = next((n for n in (1, 2) if len(strokes) and np.mean(strokes == n) >= .6), 0)
        orders.append(order)

        # Stop at whitespace where possible. Keep a small margin for attached letters.
        mid = int(h*(top+bottom)/2)
        rows = ink[:, center-round(.07*w):center+round(.07*w)].sum(axis=1)
        along = range(mid, 0, -1) if up else range(mid, h)
        gap = next((row for row in along if rows[row] < 2), along[-1])
        edge = int(h*(top+.068 if up else bottom-.068))
        if abs(gap-mid) < abs(edge-mid):
            edge = gap
        y1, y2 = (0, edge) if up else (edge, h)
        groups.append(im.crop((round((x-.096)*w), y1, round((x+.096)*w), y2)))
    groups.append(im.crop((int(w*(branches[-1][0]+.06)), 0, w, h)))
    return _label_strip(groups), orders


def label_prompt(count):
    return (f"图中从左到右为{count}组独立的手写有机化学字母。每组只抄写可见字母，忽略化学键的短横线、竖线和背景点。"
            f"注意区分 R、O、Et，保持书写顺序和大小写。不要推理或添加任何原子。输出一行包含{count}个字符串的JSON数组，"
            "看不清的地方写?，无其他内容。")


def parse_labels(raw, count):
    labels = json.loads(raw)
    if not isinstance(labels, list) or len(labels) != count:
        return []
    if any(not isinstance(s, str) or len(s) > 24 or not s.isprintable() for s in labels):
        return []
    return [s.strip() for s in labels]

def read_chain(image, infer):
    """Return a provisional single-chain sketch only when all groups are explicit."""
    branches = junctions(image)
    if not 3 <= len(branches) <= 8:
        return None
    strip, orders = _branch_labels(image, branches)
    if strip is None or 0 in orders:
        return None
    count = len(orders) + 2
    labels = parse_labels(infer(strip, label_prompt(count)), count)
    if not labels:
        return None
    # Branching and ring fragments cannot safely be joined as SMILES strings.
    mol = Chem.RWMol()
    try:
        prev = add_terminal(mol, labels[0], "left")
        for group, order in zip(labels[1:-1], orders):
            carbon = mol.AddAtom(Chem.Atom("C"))
            mol.AddBond(prev, carbon, Chem.BondType.SINGLE)
            if order == 2 and group in ("O", "S"):
                mol.AddBond(carbon, mol.AddAtom(Chem.Atom(group)), Chem.BondType.DOUBLE)
            elif order == 1:
                mol.AddBond(carbon, add_terminal(mol, group, "right"), Chem.BondType.SINGLE)
            else:
                return None
            prev = carbon
        mol.AddBond(prev, add_terminal(mol, labels[-1], "right"), Chem.BondType.SINGLE)
        Chem.SanitizeMol(mol)
        return Chem.MolToSmiles(mol)
    except ValueError:
        return None
