"""Draw the program icon (INS-R10) into `lapse/lapse.ico`: python tools/make_icon.py [picture.png]

A black screen in the light panel, the green brightness curve, the amber cursor line and a white
key frame diamond where they meet: the SCOPE of the workbench. Each size is drawn on its own, with
heavier lines at the small ones. With a path, a picture of every size is written there too.
"""

import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ICO = Path(__file__).resolve().parent.parent / "lapse" / "lapse.ico"
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
PANEL_TOP, PANEL_BOTTOM = (240, 239, 235), (200, 199, 192)
SCREEN, GRID = (10, 13, 11), (28, 40, 33)
GREEN, AMBER, WHITE = (47, 200, 120), (255, 143, 40), (255, 255, 255)
SCALE = 16  # drawn this much larger, then reduced


def draw(size: int) -> Image.Image:
    side = size * SCALE
    small = size <= 24
    unit = side / 256

    panel = Image.new("RGBA", (side, side))
    for y in range(side):
        mix = y / (side - 1)
        row = tuple(round(a + (b - a) * mix) for a, b in zip(PANEL_TOP, PANEL_BOTTOM, strict=True))
        panel.paste(row, (0, y, side, y + 1))
    mask = Image.new("L", (side, side))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, side - 1, side - 1), 52 * unit, fill=255)
    panel.putalpha(mask)

    pen = ImageDraw.Draw(panel)
    edge = (16 if small else 24) * unit
    pen.rounded_rectangle((edge, edge, side - edge, side - edge), 34 * unit, fill=SCREEN)
    if size >= 48:
        for i in (1, 2, 3):
            at = edge + (side - 2 * edge) * i / 4
            pen.line((at, edge, at, side - edge), fill=GRID, width=round(3 * unit))
            pen.line((edge, at, side - edge, at), fill=GRID, width=round(3 * unit))

    def curve(x: float) -> float:
        """Height of the curve at x, both 0 to 256: bright, then down through the middle."""
        return 128 + 58 * math.tanh((x - 128) / 44)

    cursor = (28 if small else 14) * unit
    pen.rectangle((side / 2 - cursor / 2, edge, side / 2 + cursor / 2, side - edge), fill=AMBER)
    line = (30 if small else 17) * unit
    x0, x1 = edge / unit + 20, 256 - edge / unit - 20
    for i in range(side):
        x = x0 + (x1 - x0) * i / (side - 1)
        cx, cy = x * unit, curve(x) * unit
        pen.ellipse((cx - line / 2, cy - line / 2, cx + line / 2, cy + line / 2), fill=GREEN)
    d, mid = (50 if small else 34) * unit, side / 2
    if size > 16:
        pen.regular_polygon((mid, mid, d + 10 * unit), 4, rotation=45, fill=SCREEN)
    pen.regular_polygon((mid, mid, d), 4, rotation=45, fill=WHITE)
    return panel.resize((size, size), Image.Resampling.LANCZOS)


def main() -> None:
    images = [draw(size) for size in SIZES]
    images[-1].save(ICO, sizes=[i.size for i in images], append_images=images[:-1])
    print(ICO)
    if len(sys.argv) > 1:
        sheet = Image.new("RGB", (sum(s + 24 for s in SIZES) + 24, 2 * (256 + 48)), (243, 243, 243))
        sheet.paste((32, 32, 32), (0, 304, sheet.width, 608))
        for top in (24, 328):
            left = 24
            for image in reversed(images):
                sheet.paste(image, (left, top + 256 - image.height), image)
                left += image.width + 24
        sheet.save(sys.argv[1])


if __name__ == "__main__":
    main()
