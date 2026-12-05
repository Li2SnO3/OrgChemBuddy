#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把「教学补丁模板」合并进引擎模板文件 / 章节模板库。

两类产物：
1) 引擎格式（单步/多步 CLI 用，SimpRetro4Learn 目录）：
   reaction_template_ext.json + template_condition_ext.json
2) 章节格式（网页版章节模式 / chapter_engine 用）：
   library_<name>_chapter_templates.json（在原章节库基础上追加补丁记录、修补条件）

输入：
  teaching_templates/extra_templates.csv     新增模板（template, reaction_family, intro_chapter, conditions, note）
  teaching_templates/condition_patches.csv   已有模板的条件修补（template, conditions, note）

用法：
  .venv\\Scripts\\python.exe course_mapping\\teaching_templates\\build_teaching_patch.py \
      --base-library course_mapping\\library_SSIPU_draft_chapter_templates.json \
      --out-dir course_mapping\\teaching_templates
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from datetime import datetime
from pathlib import Path


def read_csv(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            values = [(v or "").strip() for v in row.values() if v is not None]
            if not any(values) or any(v.startswith("#") for v in values):
                continue
            rows.append({(k or "").strip(): (v or "").strip() for k, v in row.items()})
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-library", required=True, type=Path, help="原章节模板库（draft/原版）")
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--extra-csv", type=Path, default=None, help="新增模板 CSV（默认 <out-dir>/extra_templates.csv）")
    ap.add_argument("--patch-csv", type=Path, default=None, help="条件修补 CSV（默认 <out-dir>/condition_patches.csv）")
    ap.add_argument("--skip-engine", action="store_true", help="只生成章节库，不生成引擎格式文件")
    args = ap.parse_args()

    repo_root = Path(__file__).resolve().parent.parent.parent
    engine_dir = repo_root / "SimpRetro4Learn"
    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    extra_csv = args.extra_csv or (out_dir / "extra_templates.csv")
    patch_csv = args.patch_csv or (out_dir / "condition_patches.csv")
    extras = read_csv(extra_csv)
    patches = read_csv(patch_csv)
    if not extras and not patches:
        raise SystemExit(f"没有找到补丁内容：{extra_csv} / {patch_csv}")

    # ── 1) 引擎格式 ──
    if not args.skip_engine:
        tpl = json.loads((engine_dir / "reaction_template.json").read_text(encoding="utf-8"))
        cond = json.loads((engine_dir / "template_condition.json").read_text(encoding="utf-8"))
        before_tpl, before_cond = len(tpl), len(cond)
        for row in extras:
            template = row["template"]
            if template not in tpl:
                tpl.append(template)
            cond[template] = [row["conditions"]] if row.get("conditions") else []
        for row in patches:
            template = row["template"]
            if template in cond or template in tpl:
                cond[template] = [row["conditions"]] if row.get("conditions") else []
            else:
                print(f"[!] 条件修补的目标模板不在引擎模板文件中：{template[:60]}")
        (out_dir / "reaction_template_ext.json").write_text(json.dumps(tpl, ensure_ascii=False), encoding="utf-8")
        (out_dir / "template_condition_ext.json").write_text(json.dumps(cond, ensure_ascii=False), encoding="utf-8")
        print(f"[OK] 引擎格式：模板 {before_tpl} -> {len(tpl)}；条件 {before_cond} -> {len(cond)}")

    # ── 2) 章节库格式 ──
    library = json.loads(args.base_library.read_text(encoding="utf-8"))
    records = library["templates"]
    existing = {r["template"] for r in records}
    patched_conditions = 0
    for r in records:
        for row in patches:
            if r["template"] == row["template"] and row.get("conditions"):
                r["conditions"] = row["conditions"]
                patched_conditions += 1

    added = 0
    for row in extras:
        template = row["template"]
        if template in existing:
            continue
        records.append({
            "template_hash": hashlib.sha256(template.encode("utf-8")).hexdigest(),
            "template": template,
            "intro_chapter": int(row["intro_chapter"]),
            "instance_count": 1,
            "reaction_family": row["reaction_family"],
            "conditions": row.get("conditions", ""),
            "core_reaction_ids": "TEACH-PATCH",
            "patch_source": row.get("note", ""),
        })
        existing.add(template)
        added += 1

    library["unique_templates"] = len(records)
    library["template_instances"] = sum(int(r.get("instance_count") or 1) for r in records)
    library.setdefault("course", {})["teaching_patch"] = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "base_library": str(args.base_library),
        "extra_templates": added,
        "condition_patches": patched_conditions,
        "patch_files": ["extra_templates.csv", "condition_patches.csv"],
    }
    out_library = out_dir / (args.base_library.stem + "_ext.json")
    out_library.write_text(json.dumps(library, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[OK] 章节库：+{added} 个补丁模板，修补 {patched_conditions} 条条件 -> {out_library}")
    print(f"     唯一模板 {library['unique_templates']}，实例 {library['template_instances']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
