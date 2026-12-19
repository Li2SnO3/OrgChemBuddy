from pathlib import Path
from PIL import Image, ImageDraw

root = Path(__file__).resolve().parent
res = root / "app" / "src" / "main" / "res"
src = Image.open(root.parent / "mobile" / "www" / "logo.png").convert("RGBA")
sizes = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}

for d, s in sizes.items():
    ddir = res / f"mipmap-{d}"
    ddir.mkdir(parents=True, exist_ok=True)
    im = src.resize((s, s), Image.LANCZOS)
    # rounded square
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, s - 1, s - 1), radius=int(s * 0.22), fill=255)
    out = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    out.paste(im, (0, 0), mask)
    out.save(ddir / "ic_launcher.png")
    # circle
    mask2 = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask2).ellipse((0, 0, s - 1, s - 1), fill=255)
    out2 = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    out2.paste(im, (0, 0), mask2)
    out2.save(ddir / "ic_launcher_round.png")
    fg = ddir / "ic_launcher_foreground.png"
    if fg.exists():
        fg.unlink()

anydpi = res / "mipmap-anydpi-v26"
if anydpi.exists():
    import shutil
    shutil.rmtree(anydpi)
print("icons written")
