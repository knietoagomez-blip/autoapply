"""Builds the HandsOff icons from mac/icon-source.png (the artwork, dark square, logo in the middle).

Writes mac/icon.png + mac/HandsOff.icns (Mac app, macOS rounded tile) and webapp/favicon.png (web app tab).
Only needed after changing the artwork; install_mac_app.command uses the committed .icns.
Needs Pillow: pip install pillow
"""
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
SRC = HERE / "icon-source.png"
FAVICON = HERE.parent / "webapp" / "favicon.png"
S = 1024


def tile(src, keep, size, margin, radius):
    """Center crop keeping `keep` of the source width, as a rounded square `size - 2*margin` wide on a clear canvas."""
    w, h = src.size
    side = round(min(w, h) * keep)
    left, top = (w - side) // 2, (h - side) // 2
    inner = size - 2 * margin
    art = src.convert("RGBA").crop((left, top, left + side, top + side)).resize((inner, inner), Image.LANCZOS)
    mask = Image.new("L", (inner, inner), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, inner - 1, inner - 1], radius=radius, fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(art, (margin, margin), mask)
    return out


def draw():
    src = Image.open(SRC)
    # macOS icon grid: 824px tile with 100px margin on a 1024 canvas, corner radius ~185
    app = tile(src, 0.70, S, 100, 185)
    # browser tab: tighter crop so the cloud reads at 16-32px
    fav = tile(src, 0.56, 64, 0, 14)
    return app, fav


if __name__ == "__main__":
    app, fav = draw()
    app.save(HERE / "icon.png")
    app.save(HERE / "HandsOff.icns", sizes=[(16, 16), (32, 32), (64, 64), (128, 128), (256, 256), (512, 512), (1024, 1024)])
    fav.save(FAVICON)
    print("wrote", HERE / "icon.png", HERE / "HandsOff.icns", "and", FAVICON)
