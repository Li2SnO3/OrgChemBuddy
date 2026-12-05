#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 PKU 版《有机化学 B》章节模板库重映射到另一门课程的章节结构。

用法示例
--------
python remap_chapters.py \
    --library SimpRetro4Learn/chapter_single_step/data/library_1270_chapter_templates.json \
    --mapping course_mapping/chapter_mapping.example.csv \
    --overrides course_mapping/family_overrides.example.csv \
    --profile course_mapping/course_profile.example.json \
    --out course_mapping/library_course_chapter_templates.json \
    --report course_mapping/mapping_report.md \
    --report-csv course_mapping/mapping_report.csv

两级映射：
  1) 章节级（chapter_mapping.csv）：一个源章节的默认去向；
  2) 反应族级（family_overrides.csv，可选）：某些反应族单独改到别的章节，
     用于「一个源章节拆到多个目标章节」的情况（例如 PKU 第 9 章同时含
     醛酮和羧酸衍生物，目标课程里是两章）。

输出 JSON 保留 library_version = "library_1270"，因为
chapter_single_step/predict.py 和 retro-agent/engine/chapter_engine.py
都靠这个字段做兼容性检查；课程信息写在新增的 course 字段里。
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

# 与 chapter_single_step/predict.py 的 AVAILABLE_CHAPTERS 保持一致
MAX_CHAPTER = 14


def read_csv_rows(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            values = [(v or "").strip() for v in row.values() if v is not None]
            if not any(values):
                continue
            if any(v.startswith("#") for v in values):
                continue  # 注释行
            rows.append(row)
    return rows


def load_chapter_mapping(path: Path) -> dict[int, dict]:
    mapping: dict[int, dict] = {}
    for row in read_csv_rows(path):
        source = int(str(row["source_chapter"]).strip())
        target = int(str(row["target_chapter"]).strip())
        if source in mapping:
            raise ValueError(f"章节映射重复：source_chapter={source} 出现多次")
        mapping[source] = {
            "target_chapter": target,
            "source_title": (row.get("source_title") or "").strip(),
            "target_title": (row.get("target_title") or "").strip(),
            "notes": (row.get("notes") or "").strip(),
        }
    return mapping


def load_family_overrides(path: Path | None) -> dict[str, dict]:
    overrides: dict[str, dict] = {}
    if not path:
        return overrides
    for row in read_csv_rows(path):
        family = (row.get("reaction_family") or "").strip()
        if not family:
            continue
        overrides[family] = {
            "target_chapter": int(str(row["target_chapter"]).strip()),
            "notes": (row.get("notes") or "").strip(),
        }
    return overrides


def load_profile(path: Path | None) -> dict:
    if not path or not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def load_excluded_families(path: Path | None) -> set[str]:
    """读取需要剔除的反应族（第一列或 reaction_family 列）。"""
    excluded: set[str] = set()
    if not path:
        return excluded
    for row in read_csv_rows(path):
        family = (row.get("reaction_family") or "").strip()
        if not family:
            values = [v.strip() for v in row.values() if isinstance(v, str) and v.strip()]
            family = values[0] if values else ""
        if family and not family.startswith("#"):
            excluded.add(family)
    return excluded


def build_report(rows: list[dict], warnings: list[str], meta: dict) -> str:
    lines = []
    lines.append("# 课程章节映射报告")
    lines.append("")
    lines.append(f"- 生成时间：{meta['generated_at']}")
    lines.append(f"- 源模板库：`{meta['library']}`")
    lines.append(f"- 章节映射：`{meta['mapping']}`")
    if meta.get("overrides"):
        lines.append(f"- 反应族覆盖：`{meta['overrides']}`")
    if meta.get("profile"):
        lines.append(f"- 课程信息：`{meta['profile']}`")
    lines.append("")
    lines.append("## 汇总")
    lines.append("")
    lines.append(f"- 保留唯一模板：**{meta['kept_unique']}** / 原 {meta['total_unique']}")
    lines.append(f"- 保留模板实例：**{meta['kept_instances']}** / 原 {meta['total_instances']}")
    lines.append(f"- 目标章节数：{len(rows)}")
    lines.append("")
    lines.append("| 目标章 | 章节标题 | 唯一模板 | 模板实例 | 累计唯一模板 | 来源章节 | 主要反应族 |")
    lines.append("|---|---|---|---|---|---|---|")
    for row in rows:
        families = "、".join(f"{name}({n})" for name, n in row["top_families"][:5])
        lines.append(
            "| {ch} | {title} | {unique} | {instances} | {cumulative} | {sources} | {families} |".format(
                ch=row["chapter"],
                title=row["title"] or "（未命名）",
                unique=row["unique_templates"],
                instances=row["instances"],
                cumulative=row["cumulative"],
                sources=",".join(map(str, row["sources"])) or "—",
                families=families or "—",
            )
        )
    lines.append("")
    if warnings:
        lines.append("## 需要人工确认的问题")
        lines.append("")
        for w in warnings:
            lines.append(f"- {w}")
        lines.append("")
    lines.append("## 说明")
    lines.append("")
    lines.append(
        "该库可直接喂给 `chapter_single_step/predict.py --dataset <本文件>`（单步、按章节限定），"
        "也可以通过 `RETRO_CHAPTER_DATASET` 环境变量交给 retro-agent 的章节模式使用。"
    )
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Remap the PKU chapter template library onto another course.")
    ap.add_argument("--library", required=True, type=Path, help="原始 library_1270_chapter_templates.json")
    ap.add_argument("--mapping", required=True, type=Path, help="章节映射 CSV")
    ap.add_argument("--overrides", type=Path, default=None, help="反应族覆盖 CSV（可选）")
    ap.add_argument("--exclude-families", type=Path, default=None, help="需要剔除的反应族 CSV（可选，一列）")
    ap.add_argument("--profile", type=Path, default=None, help="课程信息 JSON（可选，用于报告标题）")
    ap.add_argument("--out", type=Path, required=True, help="输出章节库 JSON")
    ap.add_argument("--report", type=Path, default=None, help="输出 Markdown 报告")
    ap.add_argument("--report-csv", type=Path, default=None, help="输出章节统计 CSV")
    ap.add_argument("--max-chapter", type=int, default=MAX_CHAPTER, help=f"允许的最大章节号（默认 {MAX_CHAPTER}）")
    ap.add_argument("--drop-unmapped", action="store_true", help="源章节未映射时直接丢弃（默认也丢弃，但会给警告）")
    ap.add_argument("--strict", action="store_true", help="存在警告时以非零退出码结束")
    args = ap.parse_args()

    library = json.loads(args.library.read_text(encoding="utf-8"))
    if "templates" not in library or not isinstance(library["templates"], list):
        raise SystemExit(f"不是有效的章节模板库：{args.library}")

    chapter_map = load_chapter_mapping(args.mapping)
    overrides = load_family_overrides(args.overrides)
    excluded_families = load_excluded_families(args.exclude_families)
    profile = load_profile(args.profile)

    profile_titles = {}
    for item in (profile.get("chapters") or []):
        try:
            profile_titles[int(item["chapter"])] = (item.get("title") or "").strip()
        except (KeyError, TypeError, ValueError):
            continue

    warnings: list[str] = []
    templates = library["templates"]
    used_families = {str(t.get("reaction_family") or "") for t in templates}
    for family in overrides:
        if family not in used_families:
            warnings.append(f"反应族覆盖 `{family}` 在源模板库里不存在（拼写？）")
    for family in excluded_families:
        if family not in used_families:
            warnings.append(f"要剔除的反应族 `{family}` 在源模板库里不存在（拼写？）")

    kept: list[dict] = []
    dropped = 0
    excluded_count = 0
    moved_by_family = 0
    for tpl in templates:
        source_chapter = int(tpl["intro_chapter"])
        family = str(tpl.get("reaction_family") or "")
        if family in excluded_families:
            excluded_count += 1
            continue
        rule = chapter_map.get(source_chapter)
        if rule is None:
            dropped += 1
            continue
        target = rule["target_chapter"]
        applied = "chapter"
        if family in overrides:
            target = overrides[family]["target_chapter"]
            applied = "family_override"
            moved_by_family += 1
        if target < 1 or target > args.max_chapter:
            raise SystemExit(f"目标章节 {target} 超出允许范围 1..{args.max_chapter}（来源章节 {source_chapter}）")
        new_tpl = dict(tpl)
        new_tpl["original_intro_chapter"] = source_chapter
        new_tpl["intro_chapter"] = target
        new_tpl["mapping_rule"] = applied
        kept.append(new_tpl)

    if dropped:
        unmapped = sorted({int(t["intro_chapter"]) for t in templates} - set(chapter_map))
        warnings.append(f"{dropped} 个模板因源章节未映射被丢弃（未映射源章节：{', '.join(map(str, unmapped))}）")
    if excluded_count:
        warnings.append(f"按清单剔除 {excluded_count} 个模板（不纳入本校课程的反应族：{', '.join(sorted(excluded_families))}）")

    # ── 统计 ──
    unique_by_chapter: dict[int, int] = collections.Counter()
    instances_by_chapter: dict[int, int] = collections.Counter()
    families_by_chapter: dict[int, collections.Counter] = collections.defaultdict(collections.Counter)
    sources_by_chapter: dict[int, set[int]] = collections.defaultdict(set)
    for tpl in kept:
        ch = int(tpl["intro_chapter"])
        unique_by_chapter[ch] += 1
        instances_by_chapter[ch] += int(tpl.get("instance_count") or 1)
        families_by_chapter[ch][str(tpl.get("reaction_family") or "unknown")] += 1
        sources_by_chapter[ch].add(int(tpl["original_intro_chapter"]))

    target_chapters = sorted(unique_by_chapter)
    declared_targets = {r["target_chapter"] for r in chapter_map.values()} | {
        o["target_chapter"] for o in overrides.values()
    }
    for ch in sorted(declared_targets):
        if ch not in unique_by_chapter:
            warnings.append(f"目标章节 {ch} 没有任何模板（映射后为空）")
    for ch in declared_targets:
        if ch not in unique_by_chapter:
            warnings.append(f"目标章节 {ch} 没有任何模板（映射后为空）")

    rows = []
    cumulative = 0
    for ch in target_chapters:
        cumulative += unique_by_chapter[ch]
        rows.append({
            "chapter": ch,
            "title": profile_titles.get(ch, ""),
            "unique_templates": unique_by_chapter[ch],
            "instances": instances_by_chapter[ch],
            "cumulative": cumulative,
            "sources": sorted(sources_by_chapter[ch]),
            "top_families": families_by_chapter[ch].most_common(),
        })

    # ── 写出 ──
    out_library = {
        "schema_version": 2,
        "library_version": "library_1270",
        "course": {
            "university": profile.get("university", ""),
            "course": profile.get("course", ""),
            "textbook": profile.get("textbook", ""),
            "profile_status": profile.get("status", ""),
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "source_library": str(args.library),
            "chapter_mapping": str(args.mapping),
            "family_overrides": str(args.overrides) if args.overrides else None,
            "note": "Remapped copy of the PKU library_1270 chapter dataset. library_version is kept as library_1270 for engine compatibility.",
        },
        "template_instances": sum(int(t.get("instance_count") or 1) for t in kept),
        "unique_templates": len(kept),
        "chapter_rule": library.get("chapter_rule", "earliest appearance"),
        "available_chapters": target_chapters,
        "new_unique_templates_by_chapter": {str(ch): unique_by_chapter[ch] for ch in target_chapters},
        "cumulative_unique_templates_by_chapter": {str(row["chapter"]): row["cumulative"] for row in rows},
        "source_description": f"Course-remapped chapter library derived from {args.library.name}",
        "templates": kept,
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out_library, ensure_ascii=False, indent=1), encoding="utf-8")

    meta = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "library": str(args.library),
        "mapping": str(args.mapping),
        "overrides": str(args.overrides) if args.overrides else "",
        "profile": str(args.profile) if args.profile else "",
        "kept_unique": len(kept),
        "total_unique": len(templates),
        "kept_instances": out_library["template_instances"],
        "total_instances": sum(int(t.get("instance_count") or 1) for t in templates),
    }

    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(build_report(rows, warnings, meta), encoding="utf-8")

    if args.report_csv:
        args.report_csv.parent.mkdir(parents=True, exist_ok=True)
        with args.report_csv.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["chapter", "title", "unique_templates", "template_instances", "cumulative_unique", "source_chapters", "top_families"])
            for row in rows:
                writer.writerow([
                    row["chapter"], row["title"], row["unique_templates"], row["instances"],
                    row["cumulative"], "|".join(map(str, row["sources"])),
                    "|".join(f"{n}:{c}" for n, c in row["top_families"][:8]),
                ])

    # ── 控制台摘要 ──
    print(f"[OK] 写出章节库：{args.out}")
    print(f"     唯一模板 {len(kept)}/{len(templates)}，实例 {out_library['template_instances']}/{meta['total_instances']}，"
          f"目标章节 {len(target_chapters)} 个，反应族覆盖移动 {moved_by_family} 个模板")
    print(f"     章节分布：{ {ch: unique_by_chapter[ch] for ch in target_chapters} }")
    if warnings:
        print("[!] 警告：")
        for w in warnings:
            print("    -", w)
        if args.strict:
            return 2
    if args.report:
        print(f"[OK] 写出报告：{args.report}")
    if args.report_csv:
        print(f"[OK] 写出统计：{args.report_csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
