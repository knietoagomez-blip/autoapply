"""Cuts the HandsOff cloud logo out of mac/icon-source.png for the web app sidebar (no black square).

Makes two alpha masks, the white cloud and the coral arrows + sparks, and writes them into
webapp/index.html as data: URLs (the `.logo .cloud{--m:...}` and `.logo .burst{--m:...}` lines), so the logo
needs no extra file or server route. The page paints them with CSS mask-image, so the colors follow the theme
tokens (--brand-ink for the cloud, --brand-coral for the burst) and the cloud stays visible on the cream sidebar.
Run after changing the artwork: python mac/make_logo.py  (needs Pillow + numpy)
"""
import base64
import io
import re
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
SRC = HERE / "icon-source.png"
PAGE = HERE.parent / "webapp" / "index.html"
SIZE = 160  # 3x the 64px it's shown at, sharp on Retina


def masks(src):
    a = np.asarray(src.convert("RGB"), dtype=float)
    bg = a[5, 5]
    white = np.array([246, 239, 242.0]) - bg
    coral = np.array([242, 118, 120.0]) - bg
    m = np.stack([white, coral], axis=1)  # pixel - bg = white*w + coral*c, least squares per pixel
    w, c = (np.linalg.pinv(m) @ (a - bg).reshape(-1, 3).T).reshape(2, *a.shape[:2]).clip(0, 1)
    return w, c


def crop_box(w, c, pad=0.04):
    ys, xs = np.nonzero((w + c) > 0.25)
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    side = max(x1 - x0, y1 - y0) * (1 + 2 * pad)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return [round(cx - side / 2), round(cy - side / 2), round(cx + side / 2), round(cy + side / 2)]


def data_url(alpha, box):
    im = Image.fromarray((alpha * 255).astype("uint8"), "L").crop(box).resize((SIZE, SIZE), Image.LANCZOS)
    out = Image.new("LA", im.size, 0)
    out.putalpha(im)
    buf = io.BytesIO()
    out.save(buf, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def write_page(cloud, burst):
    html = PAGE.read_text(encoding="utf-8")
    for part, url in (("cloud", cloud), ("burst", burst)):
        html, n = re.subn(r'(\.logo \.%s\{--m:url\(")[^"]*("\))' % part, lambda m: m.group(1) + url + m.group(2), html)
        assert n == 1, f".logo .{part} line not found in {PAGE}"
    PAGE.write_text(html, encoding="utf-8")


if __name__ == "__main__":
    w, c = masks(Image.open(SRC))
    box = crop_box(w, c)
    write_page(data_url(w, box), data_url(c, box))
    print("wrote the logo into", PAGE)
