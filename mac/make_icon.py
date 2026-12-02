"""Builds the HandsOff icons from mac/icon-source.png (the artwork, dark square, logo in the middle).

The artwork is repainted in the Brutal Denim colors below (pale page tile, ink cloud, denim arrows), with no
outline, using the same cloud / burst masks as the web app logo (make_logo.masks).

Writes mac/icon.png + mac/HandsOff.icns (Mac app, macOS rounded tile), webapp/favicon.png (web app tab) and
webapp/app-icon.png (512 px copy of the app icon: it ships in the update zip, and the Mac beta app shows it in
the Dock while running, since an update never replaces the installed app bundle or its .icns).
Only needed after changing the artwork; install_mac_app.command uses the committed .icns.
Needs Pillow: pip install pillow
"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from make_logo import masks

HERE = Path(__file__).resolve().parent
SRC = HERE / "icon-source.png"
FAVICON = HERE.parent / "webapp" / "favicon.png"
APP_ICON = HERE.parent / "webapp" / "app-icon.png"
S = 1024
# Brutal Denim: light-theme page, ink and button colors from webapp/app/theme.css
BG, CLOUD, BURST = "#eef1f5", "#141c27", "#33598f"


def rgb(h):
    return np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], dtype=float)


def recolor(src):
    """The artwork with the cloud and burst repainted on a flat background."""
    w, c = masks(src)
    bg = 1 - (w + c).clip(0, 1)
    img = rgb(BG) * bg[..., None] + rgb(CLOUD) * w[..., None] + rgb(BURST) * c[..., None]
    return Image.fromarray(img.clip(0, 255).astype("uint8"), "RGB")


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
    src = recolor(Image.open(SRC))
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
    app.resize((512, 512), Image.LANCZOS).save(APP_ICON, optimize=True)
    print("wrote", HERE / "icon.png", HERE / "HandsOff.icns", FAVICON, "and", APP_ICON)
