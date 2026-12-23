"""Export the project dictionary as a self-contained Chinese reference page."""
import argparse
from html import escape
from pathlib import Path
import sys

from rdkit import Chem
from rdkit.Chem.Draw import rdMolDraw2D

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "retro-agent"))
from chemical_abbreviations import ENTRIES


KINDS = {"group": "基团", "bridge": "多位点基团", "placeholder": "通式占位符",
         "reagent": "试剂", "solvent": "溶剂", "ion": "离子", "condition": "条件",
         "material": "材料", "term": "术语", "unit": "单位", "generic": "泛称"}
SIDES = {"left": "写在主链左侧", "right": "写在主链右侧", "both": "左右均可", "": ""}


def diagram(entry):
    if not entry.smiles:
        return '<span class="quiet">无唯一结构</span>'
    mol = Chem.MolFromSmiles(entry.smiles)
    drawer = rdMolDraw2D.MolDraw2DSVG(242, 108)
    options = drawer.drawOptions()
    options.padding = 0.12
    options.fixedBondLength = 28
    options.maxFontSize = 17
    for atom in mol.GetAtoms():
        if atom.GetAtomicNum() == 0:
            num = atom.GetIsotope()
            label = "R" + (str(num) if num else "")
            options.atomLabels[atom.GetIdx()] = "*" if atom.GetAtomMapNum() else label
    drawer.DrawMolecule(mol)
    drawer.FinishDrawing()
    return drawer.GetDrawingText().split("?>")[-1]


def row(e):
    source = f"第 {e.page} 页" if e.page else "项目补充"
    detail = " · ".join(filter(None, [KINDS[e.kind], SIDES[e.side]]))
    example = f'<code>{escape(e.example)}</code>' if e.example else ""
    aliases = " / ".join(escape(alias) for alias in e.aliases)
    return f"""<tr data-kind="{e.kind}" data-source="{e.page or 'extra'}">
    <td><b>{escape(e.token)}</b><small>{aliases}</small></td>
    <td><strong>{escape(e.zh)}</strong><small lang="en">{escape(e.en)}</small>
    <span class="kind">{detail}</span></td>
    <td class="diagram" aria-label="{escape(e.zh)}结构">{diagram(e)}</td>
    <td>{example}<div>{escape(e.note)}</div><small>{source}</small></td></tr>"""


HEADER = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OrgChemBuddy · 有机化学缩写与基团字典</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f3f6f7;color:#19344a;font:15px/1.6 "Segoe UI","Microsoft YaHei",sans-serif}
main{max-width:1170px;margin:auto;padding:32px 30px}
header{border-top:4px solid #08786f;padding:18px 0 8px}
h1{font-size:30px;letter-spacing:.02em;line-height:1.35;margin:6px 0 12px}
header strong{color:#007268;letter-spacing:.05em}p{margin:4px 0;color:#465e70}
form{position:sticky;top:0;z-index:1;display:flex;align-items:center;gap:10px;flex-wrap:wrap;
background:#f3f6f7;padding:14px 0}
input,select,button{min-width:0;font:inherit;border:1px solid #b6cbd0;border-radius:6px;padding:9px 14px;background:white;color:inherit}
input{flex:1;min-width:240px}
button{color:white;background:#096a64;cursor:pointer;border-color:#096a64}button:hover{background:#064d4a}
output{font-variant-numeric:tabular-nums;width:68px;text-align:center}
table{border-collapse:collapse;width:100%;background:white;table-layout:fixed}
th,td{text-align:left;padding:8px 16px;border-bottom:1px solid #d8e4ea;overflow-wrap:anywhere}
th{background:#203e55;color:white;font-weight:500;font-size:14px}
th:first-child{width:16%}th:nth-child(2){width:29%}th:nth-child(3){width:26%;text-align:center}
b{font:600 21px "Segoe UI",sans-serif;color:#0b6965}
small,.quiet{display:block;color:#526a7c;font-size:13px;margin:4px 0}
.kind{color:#116861;font-size:13px}
td:last-child{font-size:14px}code{display:inline-block;padding:1px 7px;border-radius:4px;background:#e5f4f1;color:#055852;margin:3px 0;font-size:15px}
.diagram{text-align:center}svg{display:block;max-width:100%;height:auto;margin:auto}
#empty{text-align:center;padding:24px}tr:hover{background:#f9fcfc}
@media(max-width:820px){main{padding:12px}form{gap:6px}input{flex-basis:100%}
h1{font-size:23px}thead{display:none}tr:not([hidden]){display:grid;grid-template-columns:37% 63%;border-bottom:2px solid #b6cbd0}
td{border:0;padding:9px}td.diagram{grid-column:1/-1;grid-row:2}td:last-child{grid-column:1/-1}select,button{font-size:14px;padding:7px}output{width:auto}}
@media print{body{background:white}main{padding:0}form{display:none}tr{break-inside:avoid}th{background:white;color:#19344a}}
</style>
<main><header><strong>OrgChemBuddy　/　有机化学学习资料</strong>
<h1>有机化学缩写与基团字典</h1>
<p>星号（*）标出与主链相连的位置，R 表示未指定的取代基。缩写区分大小写，如 Ms 和 MS。</p>
<p>按所提供的《本书词汇缩写对照表》第 299–304 页整理。补充条目另标来源，结构由 RDKit 绘制。</p></header>
<form><input type="search" aria-label="查找缩写、名称或例子" placeholder="查找缩写、中英文名称或简式，如 Boc、乙酰基">
<select aria-label="类别" id="kind"><option value="">全部类别</option>"""

FOOTER = """</tbody></table>
<p id="empty" hidden>没有匹配的词条，请检查大小写或清除筛选。</p></main>
<script>
const form=document.querySelector('form'), q=form.querySelector('input'),
  kind=document.querySelector('#kind'), src=document.querySelector('#src'),
  rows=[...document.querySelectorAll('tbody tr')];
const norm=s=>s.normalize('NFKC').replace(/[‐‑–−]/g,'-').replace(/\\s+/g,'');
function update(){
  const term=norm(q.value), exact=rows.some(r=>norm(r.querySelector('b').textContent)===term);
  let count=0;
  for(const r of rows){
    const key=norm(r.querySelector('b').textContent);
    const hit=exact ? key===term : norm(r.textContent).includes(term) ||
      norm(r.querySelector('[lang=en]').textContent).toLowerCase().includes(term.toLowerCase());
    r.hidden=!(hit && (!kind.value||r.dataset.kind===kind.value) && (!src.value||r.dataset.source===src.value));
    if(!r.hidden) count++;
  }
  document.querySelector('output').textContent=count+' / '+rows.length;
  document.querySelector('#empty').hidden=count>0;
}
form.oninput=update;form.onsubmit=e=>e.preventDefault();
form.onreset=()=>setTimeout(update,0);update();
</script></html>"""


def export(path):
    kinds = "".join(f'<option value="{k}">{v}</option>' for k, v in KINDS.items())
    pages = "".join(f'<option value="{p}">第 {p} 页</option>' for p in range(299, 305))
    table = f"""{kinds}</select><select aria-label="来源" id="src"><option value="">全部来源</option>
    {pages}<option value="extra">项目补充</option></select>
    <button type="reset">重置</button><output aria-live="polite"></output></form>
    <table><thead><tr><th>缩写与别名</th><th>中英文名称与类别</th>
    <th>结构示意</th><th>示例、说明与来源</th></tr></thead><tbody>"""
    body = "".join(row(e) for e in sorted(ENTRIES, key=lambda e: e.token.casefold()))
    path.write_text(HEADER + table + body + FOOTER, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    export(parser.parse_args().path)
