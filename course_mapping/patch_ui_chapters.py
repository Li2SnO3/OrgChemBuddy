#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把网页版右侧章节面板改成本校课程的章节列表，或恢复原样。

- 读取 course_profile.json + 重映射后的章节库（取 available_chapters）
- 只展示「有模板的章节」，避免勾选后报 No templates found
- 原始 HTML 备份为 <file>.orig_course（只备份一次，--revert 时还原）
"""

from __future__ import annotations

import argparse
import html
import json
import re
from pathlib import Path

BLOCK_RE = re.compile(
    r'(<div class="chapter-list-vertical" id="chapter-list">)(.*?)(\s*</div>)',
    re.DOTALL,
)


def build_block(chapters: list[tuple[int, str]]) -> str:
    lines = ['          <label class="chapter-item checked"><input type="checkbox" value="all" checked> All</label>']
    for chapter, title in chapters:
        label = f"第{chapter}章" + (f" {title}" if title else "")
        lines.append(
            '          <label class="chapter-item"><input type="checkbox" value="{}"> {}</label>'.format(
                chapter, html.escape(label, quote=False)
            )
        )
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", required=True, type=Path)
    ap.add_argument("--library", required=True, type=Path)
    ap.add_argument("--static-dir", type=Path, default=None, help="默认 retro-agent/static")
    ap.add_argument("--revert", action="store_true", help="恢复原始章节面板")
    args = ap.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    static_dir = args.static_dir or (repo_root / "retro-agent" / "static")
    targets = [static_dir / "index.html", static_dir / "index_CN.html"]
    targets = [p for p in targets if p.exists()]
    if not targets:
        raise SystemExit(f"找不到前端文件：{static_dir}")

    if args.revert:
        restored = []
        for path in targets:
            backup = path.with_suffix(path.suffix + ".orig_course")
            if backup.exists():
                path.write_bytes(backup.read_bytes())
                restored.append(path.name)
        print(f"[OK] 已恢复原章节面板：{', '.join(restored) if restored else '（没有备份，无需恢复）'}")
        return 0

    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    library = json.loads(args.library.read_text(encoding="utf-8"))
    available = {int(ch) for ch in library.get("available_chapters") or []}
    titles = {}
    for item in profile.get("chapters") or []:
        try:
            titles[int(item["chapter"])] = str(item.get("title") or "").strip()
        except (KeyError, TypeError, ValueError):
            continue

    chapters = [(ch, titles.get(ch, "")) for ch in sorted(available)]
    if not chapters:
        raise SystemExit("重映射后的章节库没有可用章节（available_chapters 为空）")
    block = build_block(chapters)

    patched = []
    for path in targets:
        text = path.read_text(encoding="utf-8")
        if not BLOCK_RE.search(text):
            raise SystemExit(f"在 {path.name} 中找不到章节面板锚点，未修改。")
        backup = path.with_suffix(path.suffix + ".orig_course")
        if not backup.exists():
            backup.write_bytes(path.read_bytes())
        new_text, count = BLOCK_RE.subn(lambda m: m.group(1) + "\n" + block + m.group(3), text, count=1)
        if count != 1:
            raise SystemExit(f"替换 {path.name} 失败。")
        path.write_text(new_text, encoding="utf-8")
        patched.append(path.name)

    print(f"[OK] 已写入课程章节面板：{', '.join(patched)}")
    for ch, title in chapters:
        print(f"     Ch {ch:02d} {title}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
