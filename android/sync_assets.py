# -*- coding: utf-8 -*-
"""把手机端连接页（mobile/www）同步进 Android assets/www，供 APK 离线加载。"""
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SRC = ROOT / "mobile" / "www"
DST = HERE / "app" / "src" / "main" / "assets" / "www"


def main() -> int:
    if not SRC.exists():
        print(f"missing mobile assets: {SRC}")
        return 1
    if DST.exists():
        shutil.rmtree(DST)
    shutil.copytree(SRC, DST)
    files = [p for p in DST.rglob("*") if p.is_file()]
    total = sum(p.stat().st_size for p in files)
    print(f"assets/www: {len(files)} files, {total / 1024:.1f} KB")
    for p in sorted(files):
        print(" ", p.relative_to(DST))
    return 0


if __name__ == "__main__":
    sys.exit(main())
