"""可重复的离线结构图小测。只生成已知答案的测试图，不读取用户图片。"""
import argparse
import io
import json
from pathlib import Path
import sys
from time import monotonic

from PIL import Image, ImageFilter
from rdkit import Chem, rdBase
from rdkit.Chem.Draw import rdMolDraw2D

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "retro-agent"))

CASES = [
    ("乙酸", "CC(=O)O", "png"),
    ("乙酸乙酯", "CCOC(=O)C", "png"),
    ("苯", "c1ccccc1", "png"),
    ("环己酮", "O=C1CCCCC1", "png"),
    ("苯甲酸", "O=C(O)c1ccccc1", "png"),
    ("苯酚", "Oc1ccccc1", "jpeg"),
    ("苯甲醛", "O=Cc1ccccc1", "webp"),
    ("苯胺", "Nc1ccccc1", "png"),
    ("吡啶", "n1ccccc1", "png"),
    ("吲哚", "c1ccc2[nH]ccc2c1", "png"),
    ("阿司匹林", "CC(=O)Oc1ccccc1C(=O)O", "png"),
    ("对乙酰氨基酚", "CC(=O)Nc1ccc(O)cc1", "png"),
    ("肉桂酸 E", "O=C(O)/C=C/c1ccccc1", "png"),
    ("肉桂酸 Z", "O=C(O)/C=C\\c1ccccc1", "png"),
    ("乳酸", "C[C@H](O)C(=O)O", "png"),
    ("布洛芬", "CC(C)Cc1ccc([C@H](C)C(=O)O)cc1", "png"),
    ("硝基苯", "O=[N+]([O-])c1ccccc1", "png"),
    ("甘氨酸内盐", "[NH3+]CC(=O)[O-]", "png"),
    ("苯甲酸", "O=C(O)c1ccccc1", "blur"),
    ("阿司匹林", "CC(=O)Oc1ccccc1C(=O)O", "blur"),
]


def diagram(smiles, variant="png", bond=44):
    drawer = rdMolDraw2D.MolDraw2DCairo(420, 300)
    options = drawer.drawOptions()
    options.useBWAtomPalette()
    options.fixedBondLength = bond
    drawer.DrawMolecule(Chem.MolFromSmiles(smiles))
    drawer.FinishDrawing()
    data = drawer.GetDrawingText()
    if variant == "png":
        return data
    image = Image.open(io.BytesIO(data)).convert("RGB")
    if variant == "blur":
        image = image.filter(ImageFilter.GaussianBlur(2.0))
    output = io.BytesIO()
    image.save(output, "PNG" if variant == "blur" else variant, quality=85)
    return output.getvalue()


def main():
    import image_structure as service

    parser = argparse.ArgumentParser()
    parser.add_argument("--json-out", type=Path)
    parser.add_argument("--samples", type=Path)
    args = parser.parse_args()
    if not service.find_osra():
        parser.error("请安装 OSRA 或设置 ORGCHEMBUDDY_OSRA")
    if args.samples:
        args.samples.mkdir(exist_ok=True, parents=True)
    rows = []
    for index, (name, smiles, variant) in enumerate(CASES, 1):
        data = diagram(smiles, variant)
        if args.samples:
            ext = "png" if variant == "blur" else variant
            (args.samples / f"{index:02}-{name}-{variant}.{ext}").write_bytes(data)
        target = Chem.MolToSmiles(Chem.MolFromSmiles(smiles))
        start = monotonic()
        result = service.image_to_smiles(data)
        prediction = result.get("smiles", "")
        status = "正确" if prediction == target else ("错认" if prediction else "未返回")
        row = dict(name=name, variant=variant, target=target, prediction=prediction,
                   status=status, error=result.get("error"), score=result.get("confidence"),
                   seconds=round(monotonic() - start, 2))
        rows.append(row)
        print(index, name, variant, status, prediction or row["error"], flush=True)
    report = dict(rdkit=rdBase.rdkitVersion, total=len(rows),
                  exact=sum(row["status"] == "正确" for row in rows),
                  incorrect=sum(row["status"] == "错认" for row in rows),
                  abstained=sum(row["status"] == "未返回" for row in rows))
    print(report)
    if args.json_out:
        args.json_out.write_text(json.dumps(dict(report, rows=rows), ensure_ascii=False, indent=2),
                                 encoding="utf-8")


if __name__ == "__main__":
    main()
