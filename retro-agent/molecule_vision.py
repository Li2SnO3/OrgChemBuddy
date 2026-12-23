"""Optional local second reading of one selected molecule. No route transcription."""
import json
import os
import re
from pathlib import Path
import subprocess
import tempfile
import threading

from image_structure import load_image, normalise, StructureError, structure_preview

PROMPT = """识别一个有机分子。只看这一幅图里的分子，不要输出反应条件。先抄出原图的结构简式，再给出对应的SMILES。注意观察每个键线式折点代表的碳和每一个R支链，双键连氧必须写成C(=O)。每个单独的R基用一个 * 代替，保留所有酯基的氧，Et 表示乙基。若原图是印刷的缩合结构简式，formula要逐字照抄，用普通数字写下标，注意括号外的重复次数。输出紧凑 JSON {"formula":"结构简式","smiles":"单个分子的SMILES"}。无法辨认用?，不要推测其他产物。"""
_SLOT = threading.Lock()


def files():
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache")
    root = Path(os.environ.get("ORGCHEMBUDDY_VISION_DIR") or base / "OrgChemBuddy" / "route-vision").resolve()
    return (root / ("llama-mtmd-cli.exe" if os.name == "nt" else "llama-mtmd-cli"),
            root / "Qwen3VL-4B-Instruct-Q4_K_M.gguf",
            root / "mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf")


def available():
    return all(path.is_file() for path in files())


def _infer(image, prompt):
    exe, model, projector = files()
    image.thumbnail((960, 800))
    with tempfile.TemporaryDirectory(prefix="ocb-mol-") as folder:
        image.convert("RGB").save(Path(folder) / "input.png")
        args = [str(exe), "-m", str(model), "--mmproj", str(projector), "--image", "input.png",
                "-p", prompt, "-n", "160", "-c", "4096", "-t", str(min(os.cpu_count() or 4, 7)),
                "--temp", "0", "--no-warmup", "--offline"]
        proc = subprocess.run(args, cwd=folder, stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=120, check=True,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return proc.stdout.decode("utf8", "replace").strip()


def _single(raw):
    doc = json.loads(raw)
    if not isinstance(doc, dict):
        raise ValueError
    formula, smiles = doc.get("formula"), doc.get("smiles")
    if not isinstance(smiles, str) or not isinstance(formula, str) or not smiles or len(smiles) > 512:
        raise ValueError
    if any(mark in formula + smiles for mark in ("?", "？", "→", ">", "\n")) or "." in smiles:
        raise ValueError
    # Never accept a concrete molecule if the transcription still has R groups.
    if not formula.strip() or len(re.findall(r"R(?![a-z])", formula)) > smiles.count("*"):
        raise ValueError
    return smiles


def read_single(data):
    if not available():
        return {"ok": False, "error": "本机没有安装辅助模型，请在右侧手绘。"}
    if not _SLOT.acquire(blocking=False):
        return {"ok": False, "error": "本机还在处理上一项，请稍后再试。"}
    try:
        from molecule_branches import read_chain
        original = load_image(data)
        image, _ = normalise(original)
        candidate = read_chain(image, _infer)
        if not candidate:
            candidate = _single(_infer(original, PROMPT))
        result = structure_preview(candidate)
        if result["ok"]:
            result["model"] = "local-vision"
            result["warnings"].insert(0, "本机模型候选，可能漏掉原子或支链。")
        elif result.get("draft_molblock"):
            result["error"] = "本机模型草图，可能错连。" + result["error"]
        return result
    except StructureError as exc:
        error = str(exc)
    except (OSError, subprocess.SubprocessError, ImportError):
        error = "本机辅助识别未完成，请检查模型或手动绘制。"
    except (ValueError, RecursionError):
        error = "本机模型未能读出可靠的单分子草图，请在右侧修正或绘制。"
    finally:
        _SLOT.release()
    return {"ok": False, "error": error}
