"""Draws the AutoApply app icon (mac/icon.png + mac/AutoApply.icns).

Only needed to change the icon; install_mac_app.command uses the committed .icns.
Needs Pillow: pip install pillow
"""
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
S = 1024


def lerp(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def draw():
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    # background: vertical navy -> teal gradient in a rounded square (macOS grid: 824px tile)
    grad = Image.new("RGBA", (S, S))
    gd = ImageDraw.Draw(grad)
    top, bottom = (22, 42, 84), (18, 128, 118)
    for y in range(S):
        gd.line([(0, y), (S, y)], fill=lerp(top, bottom, y / S) + (255,))
    mask = Image.new("L", (S, S), 0)
    m = 100
    ImageDraw.Draw(mask).rounded_rectangle([m, m, S - m, S - m], radius=185, fill=255)
    img.paste(grad, (0, 0), mask)

    d = ImageDraw.Draw(img)
    # a white application page with a folded corner
    x0, y0, x1, y1, fold = 300, 230, 724, 790, 110
    d.polygon([(x0, y0), (x1 - fold, y0), (x1, y0 + fold), (x1, y1), (x0, y1)], fill=(255, 255, 255, 255))
    d.polygon([(x1 - fold, y0), (x1 - fold, y0 + fold), (x1, y0 + fold)], fill=(196, 214, 222, 255))
    # form lines
    for i, w in enumerate((300, 240, 280)):
        yy = 340 + i * 70
        d.rounded_rectangle([x0 + 60, yy, x0 + 60 + w, yy + 26], radius=13, fill=(170, 186, 200, 255))
    # green check badge, bottom right
    cx, cy, r = 690, 720, 150
    d.ellipse([cx - r - 18, cy - r - 18, cx + r + 18, cy + r + 18], fill=(255, 255, 255, 255))
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(38, 166, 91, 255))
    d.line([(cx - 72, cy + 4), (cx - 18, cy + 60), (cx + 80, cy - 52)], fill=(255, 255, 255, 255),
           width=46, joint="curve")
    for px, py in ((cx - 72, cy + 4), (cx + 80, cy - 52)):
        d.ellipse([px - 23, py - 23, px + 23, py + 23], fill=(255, 255, 255, 255))
    return img


if __name__ == "__main__":
    im = draw()
    im.save(HERE / "icon.png")
    im.save(HERE / "AutoApply.icns", sizes=[(16, 16), (32, 32), (64, 64), (128, 128), (256, 256), (512, 512), (1024, 1024)])
    print("wrote", HERE / "icon.png", "and", HERE / "AutoApply.icns")
