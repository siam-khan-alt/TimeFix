"""Generate TimeFix PWA icons (placeholder branding; owner approval pending).

Run with the system Python that has Pillow installed:

    python3 scripts/generate_icons.py
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
ICON_DIR = ROOT / "static" / "icons"
PRIMARY = (15, 118, 110, 255)
PRIMARY_DARK = (17, 94, 89, 255)
WHITE = (255, 255, 255, 255)


def _clock(size: int, *, maskable: bool) -> Image.Image:
    image = Image.new("RGBA", (size, size), PRIMARY)
    draw = ImageDraw.Draw(image)

    # A subtle darker band keeps the flat placeholder from looking accidental.
    draw.rectangle([0, int(size * 0.78), size, size], fill=PRIMARY_DARK)

    if maskable:
        # Full-bleed background; keep the mark inside the 80% safe zone.
        inset = size * 0.16
    else:
        inset = size * 0.22

    cx = cy = size / 2
    radius = (size / 2) - inset
    stroke = max(int(size * 0.055), 6)
    draw.ellipse(
        [cx - radius, cy - radius, cx + radius, cy + radius],
        fill=WHITE,
    )
    inner = radius - stroke
    draw.ellipse(
        [cx - inner, cy - inner, cx + inner, cy + inner],
        fill=PRIMARY,
    )

    # Hour hand (12 o'clock) and minute hand (4 o'clock).
    hand_width = max(int(size * 0.035), 4)
    draw.line(
        [cx, cy, cx, cy - inner * 0.55],
        fill=WHITE,
        width=hand_width,
    )
    angle = math.radians(30)
    draw.line(
        [cx, cy, cx + inner * 0.72 * math.cos(angle), cy + inner * 0.72 * math.sin(angle)],
        fill=WHITE,
        width=hand_width,
    )
    draw.ellipse(
        [cx - size * 0.035, cy - size * 0.035, cx + size * 0.035, cy + size * 0.035],
        fill=WHITE,
    )
    return image


def main() -> None:
    ICON_DIR.mkdir(parents=True, exist_ok=True)
    _clock(192, maskable=False).save(ICON_DIR / "icon-192.png", optimize=True)
    _clock(512, maskable=False).save(ICON_DIR / "icon-512.png", optimize=True)
    _clock(512, maskable=True).save(ICON_DIR / "icon-maskable-512.png", optimize=True)
    # A small favicon keeps browser tabs tidy without another binary asset type.
    _clock(64, maskable=True).save(ICON_DIR / "favicon.png", optimize=True)
    print(f"Icons written to {ICON_DIR}")


if __name__ == "__main__":
    main()
