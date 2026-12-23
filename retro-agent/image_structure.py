"""Local single-structure input. No remote fallback, route submission or result cache."""
from __future__ import annotations

from io import BytesIO
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading

MAX_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 16_000_000
TIMEOUT = 18
_SLOTS = threading.BoundedSemaphore(2)
PORTABLE = Path(__file__).resolve().parents[1] / "runtime" / "osra"
MISSING = "未找到 OSRA。请在运行服务的电脑上执行 setup_osra.cmd，或改用手动画。"
MULTIPLE = "检测到多个结构或反应式。请框选单个分子后重新识别。"
INVALID = "无法验证这个 SMILES。请核对原图，修改后再试。"
CHECK = "请对照原图核对原子、键级、楔形线和双键构型。"


class StructureError(ValueError):
    """A message suitable for the UI. Never include input, file paths or stderr."""


def find_osra() -> Path | None:
    override = os.environ.get("ORGCHEMBUDDY_OSRA", "").strip().strip('"')
    if override:
        candidates = [Path(override)]
    else:
        candidates = [PORTABLE / ("osra.exe" if os.name == "nt" else "osra")]
        system = shutil.which("osra")
        if system:
            candidates.append(Path(system))
    for path in candidates:
        if path.is_file() and os.access(path, os.X_OK):
            return path.resolve()
    return None


def _has_separated_regions(grey) -> bool:
    """Reject obvious page layouts even if OSRA joined an arrow or lost a molecule.

    Search both axes for a continuous whitespace gap between sizeable ink
    regions. Keep small gaps around atom labels. This cannot detect every arrow.
    """
    ink = grey.point(lambda level: 255 if level < 145 else 0)
    bbox = ink.getbbox()
    if not bbox:
        return False
    ink = ink.crop(bbox)
    short = min(ink.size)
    min_span = max(28, round(short * .48))
    min_gap = max(12, round(short * .12))
    for projection in ink.getprojection():
        gap_start = None
        for i, occupied in enumerate(projection):
            if not occupied:
                if gap_start is None:
                    gap_start = i
            elif gap_start is not None:
                if (i - gap_start >= min_gap and gap_start >= min_span
                        and len(projection) - i >= min_span):
                    return True
                gap_start = None
    return False


def load_image(data: bytes):
    from PIL import Image, ImageOps
    if not data or len(data) > MAX_BYTES:
        raise StructureError("请选择非空图片，文件大小不能超过 10 MB。")
    try:
        with Image.open(BytesIO(data), formats=("PNG", "JPEG", "WEBP")) as src:
            if src.width * src.height > MAX_PIXELS or max(src.size) > 8192:
                raise StructureError("图片太大，请先裁剪到 1600 万像素以内，长边不超过 8192 像素。")
            if getattr(src, "is_animated", False):
                raise StructureError("请使用静态图片。")
            image = ImageOps.exif_transpose(src)
            if "A" in image.getbands() or "transparency" in image.info:
                rgba = image.convert("RGBA")
                image = Image.new("RGB", rgba.size, "white")
                image.paste(rgba, mask=rgba.getchannel("A"))
            rgb = image.convert("RGB")
    except StructureError:
        raise
    except (OSError, SyntaxError, Image.DecompressionBombError, ValueError) as exc:
        raise StructureError("无法读取图片，请选择有效的 PNG、JPG 或 WebP 文件。") from exc
    rgb.info.clear()
    return rgb


def normalise(image):
    from PIL import ImageOps
    grey = image.convert("L")
    if min(grey.size) < 24 or max(grey.size) < 72:
        raise StructureError("图片分辨率过低，请换用更清晰的原图。")
    low, high = grey.getextrema()
    if high - low < 24:
        raise StructureError("未发现清晰的线条，请检查亮度或换一张图。")
    if sum(grey.histogram()[:100]) > grey.width * grey.height * .65:
        grey = ImageOps.invert(grey)
    grey = ImageOps.autocontrast(grey)
    grey.info.clear()
    return grey, high - low


def _prepare(data: bytes):
    from PIL import Image
    grey, contrast = normalise(load_image(data))
    hist = grey.histogram()
    # Thin blurred strokes contain many more grey pixels than dark ink.
    poor = max(grey.size) < 230 or contrast < 90 or sum(hist[75:210]) > sum(hist[:75]) * 2
    if max(grey.size) > 1200:
        grey.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
    elif max(grey.size) < 230:
        grey = grey.resize((grey.width * 2, grey.height * 2), Image.Resampling.LANCZOS)
    if _has_separated_regions(grey):
        raise StructureError("图片中有明显分开的区域。请避开文字和箭头，框选单个分子后重新识别。")
    grey.info.clear()
    return grey, "low" if poor else "ok"


def _recognize(executable: Path, image) -> tuple[str, float | None]:
    with tempfile.TemporaryDirectory(prefix="ocb-") as folder:
        work = Path(folder)
        # The NCI build uses narrow paths for both dictionaries and GraphicsMagick.
        # Keep paths relative even when the Windows user or program name is Chinese.
        env = {**os.environ, "OMP_NUM_THREADS": "1"}
        if (executable.parent / "magic.mgk").is_file():
            for config in executable.parent.glob("*.mgk"):
                shutil.copyfile(config, work / config.name)
            env["MAGICK_CONFIGURE_PATH"] = "."
        # OSRA 1.4 truncates long Windows executable paths when locating its
        # dictionaries. Explicit relative names use the copies in this job.
        dictionaries = []
        for flag, name in (("-l", "spelling.txt"), ("-a", "superatom.txt")):
            source = executable.parent / name
            if source.is_file():
                shutil.copyfile(source, work / name)
                dictionaries.extend((flag, name))
        image.save(work / "input.png", format="PNG")
        try:
            proc = subprocess.run(
                [str(executable), *dictionaries, "-f", "smi", "-p", "input.png"],
                cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, timeout=TIMEOUT, check=False,
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as exc:
            raise StructureError("识别超时，请裁剪到单个结构后重试。") from exc
        if proc.returncode:
            raise StructureError("OSRA 运行失败，请检查安装或换用更清晰的裁图。")
        return _read_output(proc.stdout)


def _read_output(output: bytes) -> tuple[str, float | None]:
    lines = [line.split() for line in output.decode("ascii", "replace").splitlines() if line.strip()]
    if not lines:
        raise StructureError("没有识别出结构。请框选单个分子，或改用手动画。")
    if len(lines) != 1:
        raise StructureError(MULTIPLE)
    parts = lines[0]
    if len(parts) == 1:
        return parts[0], None
    try:
        score = float(parts[1])
    except ValueError as exc:
        raise StructureError(INVALID) from exc
    if len(parts) != 2 or not math.isfinite(score):
        raise StructureError(INVALID)
    return parts[0], score  # Raw OSRA -p output, not a probability.


def _preview(smiles: str) -> dict:
    from rdkit import Chem
    from rdkit.Chem.Draw import rdMolDraw2D
    smiles = smiles.strip()
    if not smiles or len(smiles) > 512 or not smiles.isascii() or any(c.isspace() for c in smiles):
        raise StructureError(INVALID)
    if "." in smiles or ">" in smiles:
        raise StructureError(MULTIPLE)
    options = Chem.SmilesParserParams()
    options.parseName = False
    options.allowCXSMILES = False
    mol = Chem.MolFromSmiles(smiles, options)
    if mol is None or not 1 <= mol.GetNumAtoms() <= 180:
        raise StructureError(INVALID)
    atoms = list(mol.GetAtoms())
    if any(not atom.GetAtomicNum() for atom in atoms):
        # Unknown groups can be corrected in the editor, never approved as a molecule.
        return {"ok": False, "draft_molblock": Chem.MolToMolBlock(mol), "draft_smiles": smiles,
                "error": "含未定义的 R 基或未识别原子（*）。画板仅供修正，请补成具体分子后再录入。"}
    if (not any(a.GetAtomicNum() == 6 for a in atoms) or Chem.GetFormalCharge(mol)
            or any(a.GetNumRadicalElectrons() or a.GetAtomMapNum() for a in atoms)):
        raise StructureError("目前仅支持完整的单个中性有机分子，请核对电荷、取代基和标记。")
    canonical = Chem.MolToSmiles(mol, isomericSmiles=True)
    warnings = [CHECK]
    if any(a.GetFormalCharge() for a in atoms):
        warnings.append("含带电原子，请核对正负号及位置。")
    if any(c in canonical for c in ("@", "/", "\\")):
        warnings.append("含立体标记，请确认方向。")
    drawer = rdMolDraw2D.MolDraw2DSVG(360, 220)
    rdMolDraw2D.PrepareAndDrawMolecule(drawer, mol)
    drawer.FinishDrawing()
    return dict(ok=True, smiles=canonical, molblock=Chem.MolToMolBlock(mol),
                svg=drawer.GetDrawingText(), warnings=warnings)


def structure_preview(smiles: str) -> dict:
    try:
        return _preview(smiles)
    except StructureError as exc:
        return {"ok": False, "error": str(exc)}
    except ImportError:
        return {"ok": False, "error": "缺少 RDKit，无法校验结构。"}
    except (RuntimeError, ValueError, OverflowError):
        return {"ok": False, "error": INVALID}


def image_to_smiles(data: bytes) -> dict:
    if not _SLOTS.acquire(blocking=False):
        return {"ok": False, "error": "识别服务正忙，请稍后重试。"}
    try:
        image, quality = _prepare(data)
        exe = find_osra()
        if exe is None:
            raise StructureError(MISSING)
        smiles, score = _recognize(exe, image)
        result = structure_preview(smiles)
        if result["ok"]:
            result.update(model="osra", confidence=score, image_quality=quality)
            if quality == "low":
                result["warnings"].insert(0, "图片可能模糊或对比度低，建议换用清晰原图。")
        return result
    except StructureError as exc:
        return {"ok": False, "error": str(exc)}
    except ImportError:
        return {"ok": False, "error": "缺少 Pillow，无法读取图片。"}
    except OSError:
        return {"ok": False, "error": "无法运行 OSRA，请检查程序路径及临时目录权限。"}
    finally:
        _SLOTS.release()
