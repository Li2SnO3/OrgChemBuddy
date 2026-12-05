# -*- coding: utf-8 -*-
"""课程库向导：上传大纲/教材目录 → AI/规则生成初稿 → 教师审核 → 生成本校课程库。

单端口设计：教师在设置页跑向导，生成课程库后学生端直接导入使用。
"""
from __future__ import annotations

import csv
import json
import re
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

import config_store as cfg

REPO_ROOT = cfg.REPO_ROOT
COURSE_DIR = REPO_ROOT / "course_mapping"
WORKSHEET = COURSE_DIR / "反应族对照表_填写模板.csv"
CHAPTER_LIBRARY = REPO_ROOT / "SimpRetro4Learn" / "chapter_single_step" / "data" / "library_1270_chapter_templates.json"
REMAP_SCRIPT = COURSE_DIR / "remap_chapters.py"
WIZARD_DIR = COURSE_DIR / "wizard"
DEFAULT_PROFILE = COURSE_DIR / "course_profile.example.json"

_CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
           "十一": 11, "十二": 12, "十三": 13, "十四": 14}


def _cn_to_int(text: str) -> int:
    text = text.strip()
    if text.isdigit():
        return int(text)
    return _CN_NUM.get(text, 0)


def _extract_text(filename: str, data: bytes) -> Tuple[str, str]:
    """返回 (文本, 错误信息)。"""
    suffix = Path(filename).suffix.lower()
    try:
        if suffix == ".docx":
            from docx import Document
            import io
            doc = Document(io.BytesIO(data))
            parts = [p.text for p in doc.paragraphs]
            for table in doc.tables:
                for row in table.rows:
                    for cell in row.cells:
                        parts.append(cell.text)
            return "\n".join(parts), ""
        if suffix == ".pdf":
            from pypdf import PdfReader
            import io
            reader = PdfReader(io.BytesIO(data))
            return "\n".join((p.extract_text() or "") for p in reader.pages), ""
        for enc in ("utf-8-sig", "utf-8", "gbk"):
            try:
                return data.decode(enc), ""
            except UnicodeDecodeError:
                continue
        return "", "无法识别文件编码，请上传 Word/PDF/UTF-8 文本"
    except Exception as exc:  # pragma: no cover
        return "", f"解析失败：{exc}（建议上传 Word/PDF 文字版）"


def _parse_chapters(text: str) -> List[Dict[str, Any]]:
    chapters: List[Dict[str, Any]] = []
    seen = set()
    pattern = re.compile(r"第\s*([0-9一二三四五六七八九十]{1,3})\s*章[ \t:：]*([^\n\r]{0,40})")
    for m in pattern.finditer(text or ""):
        num = _cn_to_int(m.group(1))
        title = re.sub(r"[（(].*?[）)]", "", m.group(2)).strip()
        title = re.sub(r"[\s\d\.、，,;；:：]+$", "", title)[:30]
        if not num or num < 1 or num > 14 or num in seen:
            continue
        if not title or title in ("目录", "目 录"):
            title = f"第{num}章"
        seen.add(num)
        chapters.append({"chapter": num, "title": title, "hours": None})
    chapters.sort(key=lambda c: c["chapter"])
    return chapters[:14]


def _default_chapters() -> List[Dict[str, Any]]:
    try:
        profile = json.loads(DEFAULT_PROFILE.read_text(encoding="utf-8"))
        return [{"chapter": c["chapter"], "title": c.get("title", ""), "hours": c.get("hours")}
                for c in profile.get("chapters", [])]
    except Exception:
        return [{"chapter": i, "title": f"第{i}章", "hours": None} for i in range(1, 11)]


def _family_rows() -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not WORKSHEET.exists():
        return rows
    with WORKSHEET.open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            family = (row.get("reaction_family") or "").strip()
            if not family:
                continue
            try:
                suggested = int(float(row.get("suggested_target_chapter") or 0))
            except ValueError:
                suggested = 0
            try:
                pku = int(float(row.get("pku_source_chapter") or 0))
            except ValueError:
                pku = 0
            try:
                count = int(float(row.get("template_count") or 0))
            except ValueError:
                count = 0
            rows.append({"reaction_family": family, "suggested": suggested, "pku_chapter": pku,
                         "template_count": count})
    return rows


_TOPIC_KEYWORDS = [
    ("绪论", ["绪论", "命名", "分类"]),
    ("立体化学", ["立体化学", "构象", "手性"]),
    ("烷烃", ["烷烃", "自由基"]),
    ("烯烃", ["烯烃", "炔烃", "二烯", "加成"]),
    ("芳香烃", ["芳香烃", "芳烃", "亲电取代"]),
    ("卤代烃", ["卤代烃", "有机金属", "格氏", "卤代"]),
    ("醇", ["醇", "酚", "醚", "环氧化物"]),
    ("醛", ["醛", "酮", "羰基"]),
    ("羧酸", ["羧酸", "酯", "酰胺", "酸酐"]),
    ("胺", ["胺", "含氮", "重氮"]),
    ("杂环", ["杂环"]),
    ("糖", ["糖", "氨基酸", "蛋白质", "核酸"]),
    ("合成", ["合成", "波谱", "分析"]),
]


def _title_topics(title: str) -> List[str]:
    return [topic for topic, keys in _TOPIC_KEYWORDS if any(k in (title or "") for k in keys + [topic])]


def _match_families_to_chapters(chapters: List[Dict[str, Any]]) -> Dict[int, Tuple[int, str]]:
    """把默认 12 章位置映射到本校章节号：在本校章名里找主题词，找不到再退回反应章节位置。"""
    try:
        default = json.loads(DEFAULT_PROFILE.read_text(encoding="utf-8")).get("chapters", [])
    except Exception:
        default = []
    mapping: Dict[int, Tuple[int, str]] = {}
    for pos, item in enumerate(default, start=1):
        default_title = item.get("title", "")
        topics = _title_topics(default_title)
        matched = None
        for ch in chapters:
            title = ch.get("title", "")
            if any(t in title for t in topics):
                matched = ch["chapter"]
                break
        if matched is None:
            # 退而求其次：按"有反应章节"的顺序对齐
            reaction_chapters = [c for c in chapters if not any(k in c.get("title", "") for k in ("绪论", "立体化学", "糖", "氨基酸", "波谱"))]
            idx = min(max(pos - 2, 0), max(len(reaction_chapters) - 1, 0))
            target = reaction_chapters[idx]["chapter"] if reaction_chapters else chapters[0]["chapter"]
            mapping[pos] = (target, "低")
        else:
            mapping[pos] = (matched, "高" if topics else "中")
    return mapping


def parse_upload(filename: str, data: bytes) -> Dict[str, Any]:
    text, err = _extract_text(filename, data)
    warnings: List[str] = []
    if err:
        return {"ok": False, "error": err, "chapters": [], "families": []}
    chapters = _parse_chapters(text)
    if not chapters:
        chapters = _default_chapters()
        warnings.append("未从文件中识别到「第X章」结构，已使用默认 12 章模板；请在下一步手动修改章名。")
    if len(chapters) < 4:
        warnings.append(f"只识别到 {len(chapters)} 章，建议补全大纲后再生成；仍可先试用。")
    families = _family_rows()
    chapter_map = _match_families_to_chapters(chapters)
    draft = []
    for fam in families:
        mapped, confidence = chapter_map.get(fam["suggested"] or 1, (chapters[0]["chapter"], "低"))
        draft.append({
            "reaction_family": fam["reaction_family"],
            "template_count": fam["template_count"],
            "pku_chapter": fam["pku_chapter"],
            "suggested_chapter": mapped,
            "chapter": mapped,
            "include": True,
            "mastery": "理解",
            "confidence": confidence,
        })
    return {
        "ok": True,
        "source_filename": filename,
        "warnings": warnings,
        "chapters": chapters,
        "families": draft,
        "character_count": len(text),
    }


def _write_csv(path: Path, header: List[str], rows: List[List[Any]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(rows)


def generate(payload: Dict[str, Any]) -> Dict[str, Any]:
    chapters = sorted(payload.get("chapters") or [], key=lambda c: int(c.get("chapter") or 0))
    families = payload.get("families") or []
    if not chapters:
        return {"ok": False, "error": "缺少章节列表"}
    if not families:
        return {"ok": False, "error": "缺少反应族映射"}
    if len(chapters) > 18:
        return {"ok": False, "error": "章节数超过 18（引擎限制），请合并章节"}

    reviewer = str(payload.get("reviewer") or "").strip()
    source_filename = str(payload.get("source_filename") or "").strip()
    stamp = time.strftime("%Y%m%d_%H%M%S")
    run_dir = WIZARD_DIR / f"run_{stamp}"
    run_dir.mkdir(parents=True, exist_ok=True)

    profile = {
        "status": "teacher_reviewed" if reviewer else "draft",
        "university": str(payload.get("university") or "").strip(),
        "course": str(payload.get("course") or "有机化学").strip(),
        "reviewed_by": reviewer,
        "review_date": time.strftime("%Y-%m-%d"),
        "source": source_filename,
        "notes": "由课程库向导生成；教师审核后生效。",
        "chapters": chapters,
    }
    profile_path = run_dir / "course_profile.json"
    profile_path.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")

    # 章节映射：按 pku 源章分组，取族分配章号众数
    pku_to_target: Dict[int, List[int]] = {}
    for fam in families:
        pku = int(fam.get("pku_chapter") or 0)
        target = int(fam.get("chapter") or fam.get("suggested_chapter") or 0)
        if pku and target:
            pku_to_target.setdefault(pku, []).append(target)
    mapping_rows = []
    for pku in sorted(pku_to_target):
        targets = pku_to_target[pku]
        target = max(set(targets), key=targets.count)
        mapping_rows.append([pku, "", target, "", "wizard"])
    mapping_path = run_dir / "chapter_mapping.csv"
    _write_csv(mapping_path, ["source_chapter", "source_title", "target_chapter", "target_title", "notes"], mapping_rows)

    # 族级覆盖：族目标章与源章映射不一致时写 overrides
    source_map = {int(r[0]): int(r[2]) for r in mapping_rows}
    override_rows = []
    for fam in families:
        if not fam.get("include", True):
            continue
        pku = int(fam.get("pku_chapter") or 0)
        target = int(fam.get("chapter") or fam.get("suggested_chapter") or 0)
        if pku and target and source_map.get(pku) != target:
            override_rows.append([fam["reaction_family"], target, "wizard: 教师审核调整"])
    overrides_path = run_dir / "family_overrides.csv"
    _write_csv(overrides_path, ["reaction_family", "target_chapter", "notes"], override_rows or [["#none", 0, "no overrides"]])

    excluded = [f["reaction_family"] for f in families if not f.get("include", True)]
    exclude_path = run_dir / "excluded_families.csv"
    exclude_path.write_text("\n".join(excluded), encoding="utf-8")

    short_slug = "OCB" if "示例大学" in str(profile.get("university") or "") else "school"
    out_library = run_dir / f"library_{short_slug}_localized_chapter_templates.json"
    report_md = run_dir / "映射报告.md"
    report_csv = run_dir / "章节统计.csv"
    cmd = [sys.executable, str(REMAP_SCRIPT), "--library", str(CHAPTER_LIBRARY),
           "--mapping", str(mapping_path), "--profile", str(profile_path),
           "--out", str(out_library), "--report", str(report_md), "--report-csv", str(report_csv),
           "--max-chapter", "18"]
    if override_rows:
        cmd += ["--overrides", str(overrides_path)]
    if excluded:
        cmd += ["--exclude-families", str(exclude_path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=str(COURSE_DIR))
    if proc.returncode != 0 or not out_library.exists():
        return {"ok": False, "error": "生成课程库失败：" + (proc.stderr or proc.stdout or "未知错误")[-800:]}

    try:
        library = json.loads(out_library.read_text(encoding="utf-8"))
        instances = library.get("template_instances") or []
        kept = len(library.get("templates") or [])
    except Exception:
        kept = 0

    # 启用 + 更新前端章节面板
    cfg.set_active_dataset(str(out_library))
    try:
        subprocess.run([sys.executable, str(COURSE_DIR / "patch_ui_chapters.py"),
                        "--profile", str(profile_path), "--library", str(out_library)],
                       capture_output=True, text=True, cwd=str(COURSE_DIR), timeout=120)
    except Exception:
        pass

    return {
        "ok": True,
        "run_dir": str(run_dir),
        "library": str(out_library),
        "active": str(cfg.get_active_dataset()),
        "report_md": str(report_md),
        "report_csv": str(report_csv),
        "kept_templates": kept,
        "chapters": len(chapters),
        "families_total": len(families),
        "families_excluded": len(excluded),
        "reviewed_by": reviewer,
    }


def export_zip() -> Path:
    WIZARD_DIR.mkdir(parents=True, exist_ok=True)
    runs = sorted(WIZARD_DIR.glob("run_*"))
    if not runs:
        raise FileNotFoundError("还没有生成过课程库")
    latest = runs[-1]
    zip_path = latest / "课程库包.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in latest.glob("*"):
            if f.name == zip_path.name or f.is_dir():
                continue
            zf.write(f, f.name)
        readme = latest / "使用说明.txt"
        if readme.exists():
            zf.write(readme, readme.name)
    return zip_path
