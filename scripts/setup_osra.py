"""Optional Windows portable installation of NCI OSRA 1.4.0.

The verified NSIS archive is read as data. Only its CLI files are extracted.
No elevated rights, registry writes, plugins or changes to Python are needed.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import struct
import sys
import tempfile
from urllib.request import urlopen
import zlib

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = "osra-setup-1-4-0.exe"
URL = "https://cactus.nci.nih.gov/osra/" + INSTALLER
SIZE = 22_179_960
DIGEST = "9e0398891c497c2e65e467924a9da78e08643e1267dbcb3a8703da89782e0b93"
EXE_DIGEST = "6e66e2b9405e4bd6773a182ccfa66f1b258011434fc01ff8a3131cc54af8c367"
# In this specific installer only, the first block is NSIS metadata followed
# by 13 independently deflated CLI files. Never use paths from the archive.
FILES = (
    "osra.exe", "delegates.mgk", "type.mgk", "type-ghostscript.mgk",
    "type-solaris.mgk", "type-windows.mgk", "colors.mgk", "log.mgk",
    "magic.mgk", "modules.mgk", "README.txt", "spelling.txt", "superatom.txt",
)


def read_installer():
    local = ROOT / INSTALLER
    if local.is_file():
        print("使用程序目录中的离线安装包。")
        with local.open("rb") as stream:
            return stream.read(SIZE + 1)
    print("正在从美国国家癌症研究所 NCI 下载 OSRA 1.4.0（约 22 MB）…", flush=True)
    with urlopen(URL, timeout=60) as stream:
        return stream.read(SIZE + 1)


def unpack(data, destination):
    if len(data) != SIZE or hashlib.sha256(data).hexdigest() != DIGEST:
        raise ValueError("安装包校验失败，未安装。请核对文件来源和版本。")
    offset = data.index(b"NullsoftInst") + 20
    for name in (None, *FILES):
        header, = struct.unpack_from("<I", data, offset)
        size = header & 0x7fffffff
        offset += 4
        block = data[offset:offset + size]
        offset += size
        if name:
            contents = zlib.decompress(block, -15) if header >> 31 else block
            (destination / name).write_bytes(contents)


def verified(folder):
    return (all((folder / name).is_file() for name in FILES)
            and hashlib.sha256((folder / "osra.exe").read_bytes()).hexdigest() == EXE_DIGEST)


def prepare(root=ROOT):
    runtime = root / "runtime"
    runtime.mkdir(exist_ok=True)
    target = runtime / "osra"
    if target.exists():
        if verified(target):
            return target
        raise ValueError("runtime\\osra 已有其他文件。请先将该目录移到别处备份，再运行安装。")
    data = read_installer()
    with tempfile.TemporaryDirectory(dir=runtime) as tmp:
        stage = Path(tmp) / "osra"
        stage.mkdir()
        unpack(data, stage)
        if not verified(stage):
            raise ValueError("解包校验失败。")
        stage.rename(target)
    return target


def main():
    if os.name != "nt":
        sys.exit("此脚本仅用于 Windows。其他平台请安装本地 OSRA 命令行工具。")
    try:
        folder = prepare()
        print("OSRA 文件已校验。正在使用示例苯环测试识别…", flush=True)
        sys.path.insert(0, str(ROOT / "retro-agent"))
        import image_structure
        custom = os.getenv("ORGCHEMBUDDY_OSRA")
        os.environ["ORGCHEMBUDDY_OSRA"] = str(folder / "osra.exe")
        sample = ROOT / "quality_work" / "osra_samples" / "benzene.png"
        result = image_structure.image_to_smiles(sample.read_bytes())
        if result.get("smiles") != "c1ccccc1":
            raise ValueError("示例苯环未通过校验。" + result.get("error", "请检查安装。"))
        print("自检通过，苯环识别为 c1ccccc1。请重新启动 OrgChemBuddy，点击「识别结构式」。")
        if custom:
            print("已设置自定义程序路径。正式运行时该路径优先于便携目录。")
    except (OSError, ValueError, ImportError, zlib.error, struct.error) as exc:
        print(f"安装或自检未完成。{exc}")
        print(f"若下载失败，可手动将 {URL} 保存到 OrgChemBuddy.exe 同级目录，保留文件名再重试。")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
