"""查询流水线：一次完整的「自然语言 → 路线 → 结果增强」。

对话层与 HTTP 层共用，保证 /agent/query 与对话首轮行为完全一致。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from agent_runtime import PROJECT_ROOT, RetrosynthesisAgent
from result_layer import USER_OUTPUT_DIR, attach_experiment_layer


def run_query(
    message: str,
    *,
    chapters: Optional[List[int]] = None,
    available_hours: Optional[float] = None,
    lang: Optional[str] = None,
    model: Optional[str] = None,
    guided_route: Optional[dict] = None,
) -> Dict[str, Any]:
    if chapters:
        # 章节受限路径（加法式子类，原 runtime 不动）
        from agent_runtime_chapter import ChapterRetrosynthesisAgent

        agent = ChapterRetrosynthesisAgent(model=model)
        result = agent.run(message, guided_route=guided_route, chapters=chapters)
    else:
        agent = RetrosynthesisAgent(model=model)
        result = agent.run(message, guided_route=guided_route)

    output_dir = Path(result.get("output_dir") or USER_OUTPUT_DIR / "agent_runs" / "_unknown")
    return finalize_result(result, output_dir, available_hours=available_hours, lang=lang)


def finalize_result(
    result: Dict[str, Any],
    output_dir: Path,
    *,
    available_hours: Optional[float] = None,
    lang: Optional[str] = None,
    with_manual: bool = True,
) -> Dict[str, Any]:
    """补上图片/可视化 URL 与实验层（安全 / 条件表 / 提问 / 讲义）。"""
    if result.get("status") == "success" and "output_dir" in result:
        relative = output_dir.relative_to(USER_OUTPUT_DIR).as_posix()
        result["image_base_url"] = f"/user_output/{relative}"
        if result.get("viz_html"):
            viz_path = Path(result["viz_html"])
            if viz_path.exists():
                result["viz_html_url"] = f"/user_output/{viz_path.relative_to(USER_OUTPUT_DIR).as_posix()}"

    language = lang or (result.get("resolved_request") or {}).get("language") or "zh"

    if result.get("status") == "success":
        attach_experiment_layer(result, output_dir, available_hours, language, with_manual=with_manual)

    return result


def render_route_view(planning_path: Path, out_path: Path, lang: str = "zh") -> bool:
    """调用 visualize.py 重新生成路线图（改写步骤后使用）。"""
    try:
        subprocess.run(
            [
                sys.executable,
                str(PROJECT_ROOT / "visualize.py"),
                str(planning_path),
                "-o",
                str(out_path),
                "--lang",
                lang,
            ],
            check=True,
            capture_output=True,
            cwd=str(PROJECT_ROOT),
        )
        return out_path.exists()
    except Exception:
        return False
