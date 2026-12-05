#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把填好的《反应族对照表》转换成 remap_chapters.py 需要的两个映射文件。

输入（Excel 填好另存为 UTF-8 CSV）：
  反应族对照表_填写模板.csv

输出（默认写到同目录）：
  chapter_mapping_filled.csv    章节级默认映射（每个源章节的去向）
  family_overrides_filled.csv   反应族级映射（每个族的目标章节）
  excluded_families.csv         不纳入本校课程的反应族

规则：
  - target_chapter_TODO 留空 = 沿用 suggested_target_chapter；
  - include_TODO 填「否 / no / n」= 剔除该族；
  - 若某一源章节下所有族都被拆走，该章在 chapter_mapping 里仍保留（防止误判），
    但实际模板会由 family_overrides 决定去向。
"""

from __future__ import annotations

import argparse
import collections
import csv
from pathlib import Path

NO_VALUES = {"否", "no", "n", "false", "0", "不", "不包括", "剔除"}


def read_rows(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            values = [(v or "").strip() for v in row.values() if v is not None]
            if not any(values) or any(v.startswith("#") for v in values):
                continue
            rows.append({(k or "").strip(): (v or "").strip() for k, v in row.items()})
    return rows


def split_chapters(value: str) -> list[int]:
    result = []
    for part in str(value or "").replace("，", ",").split(","):
        part = part.strip()
        if part.isdigit():
            result.append(int(part))
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--worksheet", required=True, type=Path, help="填好的反应族对照表 CSV")
    ap.add_argument("--out-dir", type=Path, default=None, help="输出目录（默认与工作表同目录）")
    ap.add_argument("--max-chapter", type=int, default=14)
    args = ap.parse_args()

    out_dir = args.out_dir or args.worksheet.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    rows = read_rows(args.worksheet)
    if not rows:
        raise SystemExit("工作表为空，检查文件路径/编码（请用 UTF-8 CSV）。")

    warnings: list[str] = []
    family_target: dict[str, int] = {}
    family_notes: dict[str, str] = {}
    excluded: dict[str, str] = {}
    source_families: dict[int, list[str]] = collections.defaultdict(list)
    seen: set[str] = set()

    for row in rows:
        family = row.get("reaction_family", "")
        if not family:
            continue
        if family in seen:
            warnings.append(f"反应族 `{family}` 在工作表里出现了多次，只取第一行")
            continue
        seen.add(family)

        include_raw = row.get("include_TODO", "")
        include = include_raw.lower() not in NO_VALUES and include_raw not in NO_VALUES
        if not include:
            excluded[family] = row.get("notes_TODO", "") or include_raw
            continue

        raw_target = row.get("target_chapter_TODO", "") or row.get("suggested_target_chapter", "")
        chapters = split_chapters(raw_target)
        if not chapters:
            warnings.append(f"反应族 `{family}` 没有有效目标章节，已跳过（不会进入新库）")
            continue
        target = chapters[0]
        if len(chapters) > 1:
            warnings.append(f"反应族 `{family}` 填了多个章节 {chapters}，引擎只支持一个，取第 {target} 章")
        if target < 1 or target > args.max_chapter:
            raise SystemExit(f"反应族 `{family}` 的目标章节 {target} 超出 1..{args.max_chapter}")

        family_target[family] = target
        note_parts = [row.get("notes_TODO", ""), row.get("mastery_TODO", "")]
        family_notes[family] = "；".join(p for p in note_parts if p)

        for ch in split_chapters(row.get("pku_source_chapter", "")):
            source_families[ch].append(family)

    # 章节级默认映射 = 该源章节下各族的众数目标章节
    chapter_default: dict[int, int] = {}
    for source_chapter, families in sorted(source_families.items()):
        targets = [family_target[f] for f in families if f in family_target]
        if not targets:
            warnings.append(f"源第 {source_chapter} 章下所有反应族都被剔除，该章不会出现在新库里")
            continue
        counter = collections.Counter(targets)
        chapter_default[source_chapter] = counter.most_common(1)[0][0]
        if len(counter) > 1:
            details = ", ".join(f"{ch}章×{n}" for ch, n in counter.most_common())
            warnings.append(f"源第 {source_chapter} 章被拆到多个目标章节（{details}），以各族覆盖为准")

    # 未在对照表出现的源章节：保留原号映射，避免模板被整体丢弃
    for ch in sorted(set(range(1, args.max_chapter + 1))):
        pass  # 处理逻辑在 remap 侧；这里只处理工作表覆盖到的章节

    # ── 写出 ──
    mapping_path = out_dir / "chapter_mapping_filled.csv"
    with mapping_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["source_chapter", "source_title", "target_chapter", "target_title", "notes"])
        for source_chapter, target in sorted(chapter_default.items()):
            writer.writerow([source_chapter, "", target, "", "自动生成：该源章节内反应族的目标众数"])

    overrides_path = out_dir / "family_overrides_filled.csv"
    with overrides_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["reaction_family", "target_chapter", "notes"])
        for family, target in sorted(family_target.items(), key=lambda kv: (kv[1], kv[0])):
            writer.writerow([family, target, family_notes.get(family, "")])

    excluded_path = out_dir / "excluded_families.csv"
    with excluded_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["reaction_family", "notes"])
        for family, notes in sorted(excluded.items()):
            writer.writerow([family, notes])

    print(f"[OK] 章节默认映射：{mapping_path}（{len(chapter_default)} 个源章节）")
    print(f"[OK] 反应族覆盖：{overrides_path}（{len(family_target)} 个族纳入）")
    print(f"[OK] 剔除清单：{excluded_path}（{len(excluded)} 个族剔除）")
    per_chapter = collections.Counter(family_target.values())
    print("     目标章节分布（族数）：", dict(sorted(per_chapter.items())))
    if warnings:
        print("[!] 需要确认：")
        for w in warnings:
            print("    -", w)
    print()
    print("下一步：")
    print("  python remap_chapters.py --library SimpRetro4Learn/chapter_single_step/data/library_1270_chapter_templates.json \\")
    print(f"      --mapping {mapping_path.name} --overrides {overrides_path.name} "
          f"--exclude-families {excluded_path.name} --profile course_profile.json \\")
    print("      --out library_course_chapter_templates.json --report mapping_report.md --report-csv mapping_report.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
