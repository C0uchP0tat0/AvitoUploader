#!/usr/bin/env python3
"""Generate assets/icon.ico (+ PNG) for the desktop app."""
from __future__ import annotations

import struct
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets"

BG = (15, 118, 110, 255)
FG = (240, 253, 250, 255)
ACCENT = (45, 212, 191, 255)


def make_base(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = max(1, size // 16)
    radius = max(4, size // 5)
    d.rounded_rectangle(
        [pad, pad, size - pad - 1, size - pad - 1],
        radius=radius,
        fill=BG,
    )
    inset = max(2, size // 7)
    d.rounded_rectangle(
        [inset, inset, size - inset - 1, size - inset - 1],
        radius=max(3, radius - 2),
        outline=ACCENT,
        width=max(1, size // 32),
    )
    cy = size // 2
    stroke = max(2, size // 14)
    x0 = size * 0.28
    y0 = size * 0.32
    y1 = size * 0.68
    d.rounded_rectangle(
        [x0, y0, x0 + stroke * 1.2, y1],
        radius=max(1, stroke // 2),
        fill=FG,
    )
    aw = size * 0.22
    ah = size * 0.14
    ax = size * 0.42
    d.polygon(
        [
            (ax, cy - ah),
            (ax + aw, cy),
            (ax, cy + ah),
            (ax + stroke, cy + ah * 0.35),
            (ax + aw - stroke * 0.8, cy),
            (ax + stroke, cy - ah * 0.35),
        ],
        fill=ACCENT,
    )
    rx = size * 0.68
    for i, frac in enumerate((0.34, 0.46, 0.58)):
        yy = size * frac
        w = size * (0.18 - i * 0.02)
        d.rounded_rectangle(
            [rx, yy, rx + w, yy + max(1, stroke * 0.85)],
            radius=max(1, stroke // 2),
            fill=FG if i != 1 else ACCENT,
        )
    return img


def _png_bytes(img: Image.Image) -> bytes:
    from io import BytesIO

    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def write_ico(path: Path, images: list[Image.Image]) -> None:
    """Write a multi-resolution ICO (PNG-compressed entries)."""
    entries: list[tuple[int, int, bytes]] = []
    for im in images:
        w, h = im.size
        entries.append((w, h, _png_bytes(im.convert("RGBA"))))

    count = len(entries)
    # ICONDIR + ICONDIRENTRY * n
    offset = 6 + 16 * count
    header = struct.pack("<HHH", 0, 1, count)
    dir_entries = b""
    payloads = b""
    for w, h, data in entries:
        wb = 0 if w >= 256 else w
        hb = 0 if h >= 256 else h
        dir_entries += struct.pack(
            "<BBBBHHII",
            wb,
            hb,
            0,
            0,
            1,
            32,
            len(data),
            offset,
        )
        offset += len(data)
        payloads += data
    path.write_bytes(header + dir_entries + payloads)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images = [make_base(s) for s in sizes]
    ico_path = OUT / "icon.ico"
    write_ico(ico_path, images)
    images[-1].save(OUT / "icon.png", format="PNG")
    make_base(512).save(OUT / "icon_512.png", format="PNG")
    print(f"OK → {ico_path} ({ico_path.stat().st_size} bytes, {len(sizes)} sizes)")


if __name__ == "__main__":
    main()
