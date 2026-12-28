"""Zeichnet das Symbol der Integration. Aufruf: python tools/build_icon.py"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

TARGET = (
    Path(__file__).parent.parent / "custom_components" / "gartenbewaesserung" / "brand"
)
SCALE = 4
SIZE = 512 * SCALE
GREEN = (67, 160, 71, 255)
BLUE = (3, 155, 229, 255)


def drop(draw: ImageDraw.ImageDraw, x: float, y: float, r: float, color) -> None:
    """Wassertropfen mit der Spitze nach oben."""
    r *= SCALE
    x *= SCALE
    y *= SCALE
    draw.ellipse((x - r, y - r, x + r, y + r), fill=color)
    draw.polygon(
        ((x, y - 2.3 * r), (x - 0.9 * r, y - 0.42 * r), (x + 0.9 * r, y - 0.42 * r)),
        fill=color,
    )


def main() -> None:
    """Pflanze unter drei Tropfen."""
    image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    for x, y, r in ((118, 150, 34), (256, 112, 42), (394, 150, 34)):
        drop(draw, x, y, r, BLUE)
    draw.rounded_rectangle(
        tuple(v * SCALE for v in (242, 250, 270, 470)), 14 * SCALE, fill=GREEN
    )
    leaf = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    # Blatt als Schnittmenge zweier Kreise.
    mask_a = Image.new("L", (SIZE, SIZE), 0)
    mask_b = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(mask_a).ellipse(
        tuple(v * SCALE for v in (70, 236, 270, 436)), fill=255
    )
    ImageDraw.Draw(mask_b).ellipse(
        tuple(v * SCALE for v in (110, 276, 310, 476)), fill=255
    )
    both = Image.composite(mask_a, Image.new("L", (SIZE, SIZE), 0), mask_b)
    leaf.paste(GREEN, (0, 0), both)
    image.alpha_composite(leaf)
    image.alpha_composite(leaf.transpose(Image.Transpose.FLIP_LEFT_RIGHT))
    draw.rounded_rectangle(
        tuple(v * SCALE for v in (116, 452, 396, 484)), 16 * SCALE, fill=GREEN
    )
    TARGET.mkdir(exist_ok=True)
    for size, name in ((256, "icon.png"), (512, "icon@2x.png")):
        image.resize((size, size), Image.Resampling.LANCZOS).save(TARGET / name)


if __name__ == "__main__":
    main()
