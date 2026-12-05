#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""导出「反应族清单」工作表（Excel 可直接打开），用于把本校大纲逐条对照。

输出列：
  reaction_family            引擎里的反应族标识（不要改）
  template_count             该族唯一模板数
  instance_count             该族模板实例数
  pku_source_chapter         PKU 原章节号
  suggested_target_chapter   按 chapter_mapping / family_overrides 推出来的目标章节
  target_chapter_TODO        请按本校大纲填写（留空=沿用 suggested）
  target_title_TODO          本校该章标题（留空=沿用 profile）
  mastery_TODO               掌握 / 理解 / 了解
  include_TODO               是 / 否（否 = 该族不纳入本校课程范围）
  notes_TODO                 备注（教材对应位置、特殊要求等）
  sample_core_reaction_ids   样例核心反应编号，方便核对内容

填完后再跑 remap_chapters.py，把本表转成 family 级映射即可：
  - 若 target_chapter_TODO 与 suggested 相同，可以不改；
  - 若标了 include_TODO=否，需要把该族从输出里剔除（工具 --exclude-families 支持）。
"""

import argparse
import collections
import csv
import json
from pathlib import Path


def load_map(path: Path) -> dict[int, int]:
    result = {}
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            values = [(v or "").strip() for v in row.values() if v is not None]
            if not any(values) or any(v.startswith("#") for v in values):
                continue
            result[int(row["source_chapter"])] = int(row["target_chapter"])
    return result


def load_overrides(path: Path | None) -> dict[str, int]:
    result = {}
    if not path:
        return result
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            values = [(v or "").strip() for v in row.values() if v is not None]
            if not any(values) or any(v.startswith("#") for v in values):
                continue
            family = (row.get("reaction_family") or "").strip()
            if family:
                result[family] = int(row["target_chapter"])
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--library", required=True, type=Path)
    ap.add_argument("--mapping", required=True, type=Path)
    ap.add_argument("--overrides", type=Path, default=None)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()

    library = json.loads(args.library.read_text(encoding="utf-8"))
    chapter_map = load_map(args.mapping)
    overrides = load_overrides(args.overrides)

    stats: dict[str, dict] = {}
    for tpl in library["templates"]:
        family = str(tpl.get("reaction_family") or "unknown")
        source_chapter = int(tpl["intro_chapter"])
        bucket = stats.setdefault(family, {
            "families": collections.Counter(),
            "src": collections.Counter(),
            "instances": 0,
            "core_ids": [],
        })
        bucket["src"][source_chapter] += 1
        bucket["instances"] += int(tpl.get("instance_count") or 1)
        for rid in str(tpl.get("core_reaction_ids") or "").split("|"):
            rid = rid.strip()
            if rid and len(bucket["core_ids"]) < 4 and rid not in bucket["core_ids"]:
                bucket["core_ids"].append(rid)

    rows = []
    for family, bucket in stats.items():
        source_chapter = bucket["src"].most_common(1)[0][0]
        suggested = overrides.get(family, chapter_map.get(source_chapter))
        rows.append({
            "reaction_family": family,
            "template_count": sum(bucket["src"].values()),
            "instance_count": bucket["instances"],
            "pku_source_chapter": ",".join(str(c) for c, _ in sorted(bucket["src"].items())),
            "suggested_target_chapter": suggested if suggested is not None else "",
            "target_chapter_TODO": "",
            "target_title_TODO": "",
            "mastery_TODO": "",
            "include_TODO": "",
            "notes_TODO": "",
            "sample_core_reaction_ids": " | ".join(bucket["core_ids"]),
        })

    rows.sort(key=lambda r: (int(r["suggested_target_chapter"]) if r["suggested_target_chapter"] != "" else 99, -r["template_count"]))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(f"[OK] 反应族对照表：{args.out}（{len(rows)} 个反应族）")
    for chapter in sorted({r["suggested_target_chapter"] for r in rows if r["suggested_target_chapter"] != ""}):
        families = [r["reaction_family"] for r in rows if r["suggested_target_chapter"] == chapter]
        total = sum(r["template_count"] for r in rows if r["suggested_target_chapter"] == chapter)
        print(f"  目标第 {chapter} 章：{total} 个模板 / {len(families)} 个族")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
