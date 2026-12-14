"""A small synthetic image set for the "try it" flow.

Three fabric patterns (stripes, dots, checks) drawn with Pillow with a fixed
seed, so the sample ships no third-party pictures and is the same every time.
"""

from __future__ import annotations

import io
import random
import zipfile

CLASSES = ("stripes", "dots", "checks")
PER_CLASS = 40
SIZE = 192


def _palette(rng: random.Random) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    base = (rng.randint(20, 235), rng.randint(20, 235), rng.randint(20, 235))
    lum = 0.3 * base[0] + 0.59 * base[1] + 0.11 * base[2]
    ink = (rng.randint(10, 50),) * 3 if lum > 140 else (rng.randint(210, 250),) * 3
    return base, ink


def _draw(kind: str, rng: random.Random) -> bytes:
    from PIL import Image, ImageDraw, ImageFilter

    bg, fg = _palette(rng)
    im = Image.new("RGB", (SIZE, SIZE), bg)
    d = ImageDraw.Draw(im)
    step = rng.randint(14, 26)
    off = rng.randint(0, step)
    if kind == "stripes":
        vertical = rng.random() < 0.5
        for p in range(-step + off, SIZE, step * 2):
            box = (p, 0, p + step, SIZE) if vertical else (0, p, SIZE, p + step)
            d.rectangle(box, fill=fg)
    elif kind == "dots":
        r = max(3, step // 3)
        for y in range(off, SIZE + step, step):
            for x in range(off + (y // step % 2) * (step // 2), SIZE + step, step):
                d.ellipse((x - r, y - r, x + r, y + r), fill=fg)
    else:
        for y in range(0, SIZE, step):
            for x in range(0, SIZE, step):
                if ((x // step) + (y // step)) % 2 == 0:
                    d.rectangle((x + off, y + off, x + off + step - 1, y + off + step - 1), fill=fg)
    im = im.filter(ImageFilter.GaussianBlur(rng.random() * 0.8))
    px = im.load()
    for _ in range(SIZE * 6):  # light grain, so no two images are identical
        x, y = rng.randrange(SIZE), rng.randrange(SIZE)
        r, g, b = px[x, y]
        n = rng.randint(-12, 12)
        px[x, y] = (max(0, min(255, r + n)), max(0, min(255, g + n)), max(0, min(255, b + n)))
    out = io.BytesIO()
    im.save(out, format="JPEG", quality=88)
    return out.getvalue()


def sample_zip_bytes(seed: int = 7) -> bytes:
    rng = random.Random(seed)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        for kind in CLASSES:
            for i in range(PER_CLASS):
                zf.writestr(f"{kind}/{kind}-{i:02d}.jpg", _draw(kind, rng))
    return buf.getvalue()
