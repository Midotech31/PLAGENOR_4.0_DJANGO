"""Generate only reviewed public photographs. No network, app, or user-media access.

Run from the repository: python scripts/retouch_presentation.py
Requires Pillow with WebP support (no additional production dependency).
"""
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1] / "static" / "images"
SOURCE = ROOT / "equipment"
TARGET = ROOT / "retouched"

# Source SHA-256, luminance offsets at KNOTS, neutral RGB correction.
# A changed photo needs fresh visual review before it can enter the pipeline.
KNOTS = (0, 32, 96, 160, 208, 240, 255)
PHOTOS = {
    "genetic-analyzer-3500": (
        "ff706e7165ac2e18e515492745f92ed31fb6571604e92da1ee992d1f8c76b14e",
        (0, 2, 2, -1, -4, -5, -4), (-1, 0, 1)),
    "lyophilisateur": (
        "1f04cf31b9d836fcf1b5085d368e588c38ed5cd601ed98b13ad58bd43f52bff1",
        (0, 4, 6, 5, 2, -1, -1), (0, -1, 2)),
    "maldi-biotyper": (
        "96be74b606d0d73fc291b381debfb74488178d008d0e0fb33031d3937b9cdb18",
        (0, 2, 4, 7, 7, 3, 0), (0, -1, 2)),
    "mermade-4": (
        "a0c1ba49d184c9270d2f44bfe402c5d83d0634c0fbec110b5385956ca6bc5a9f",
        (0, 4, 5, 6, 6, 3, 0), (1, -1, 2)),
    "miseq": (
        "7a64f77347966d43308684cf9e4d3448827e9282519935bd3d4ca1bc97705c9a",
        (0, 5, 11, 16, 13, 5, 0), (1, -1, 1)),
    "sanger-3500": (
        "21168e2a4564eb027a83ef1f79715152a87a202384d1cb493464037451dcc240",
        (0, 5, 10, 14, 15, 5, 0), (2, -1, 0)),
    "scandrop-2": (
        "e3a518c39e918d1d1780268cc253b2cb20fee2cff707bea87e3f97ebb1d3dc63",
        (0, 2, 5, 6, 3, 0, 0), (0, 0, 1)),
    "thermocycleur": (
        "9b2ee90a3efb49e9ad482e238808a962e34a43018b27b7cf9f6991e40533b54d",
        (0, 3, 4, 5, 2, -2, -1), (0, -1, 2)),
}


def adjust(photo, offsets, neutral):
    # Tone by luminance, not channel. The same change to all three channels
    # retains chroma; limit it to available headroom to avoid clipped colours.
    delta = []
    for a, b, lo, hi in zip(KNOTS, KNOTS[1:], offsets, offsets[1:]):
        delta.extend(128 + round(lo + (hi - lo) * i / (b - a)) for i in range(b - a))
    delta.append(128 + offsets[-1])
    tone = photo.convert("L").point(delta)
    r, g, b = photo.split()
    high = ImageChops.lighter(ImageChops.lighter(r, g), b)
    low = ImageChops.darker(ImageChops.darker(r, g), b)
    tone = ImageChops.darker(tone, high.point(lambda c: 128 + 255 - c))
    tone = ImageChops.lighter(tone, low.point(lambda c: 128 - c))

    # Only near-neutrals receive small white-balance corrections. Taper off
    # smoothly in deep shadows, near whites and as chroma rises.
    mask = ImageChops.subtract(high, low).point(lambda d: 255 - d * 10)
    mask = ImageChops.darker(mask, low.point(lambda v: v * 3))
    mask = ImageChops.darker(mask, high.point(lambda v: (255 - v) * 10))
    result = []
    for channel, gain in zip((r, g, b), neutral):
        adjusted = ImageChops.add(channel, tone, offset=-128)
        if gain:
            adjusted = Image.composite(adjusted.point(lambda v: v + gain), adjusted, mask)
        result.append(adjusted)
    return Image.merge("RGB", result)


def main():
    TARGET.mkdir(exist_ok=True)
    for stem, (digest, offsets, neutral) in PHOTOS.items():
        data = (SOURCE / (stem + ".jpg")).read_bytes()
        if sha256(data).hexdigest() != digest:
            raise ValueError(f"Unreviewed source: {stem}")
        with Image.open(BytesIO(data)) as source:
            photo = adjust(source, offsets, neutral)
        small = photo.resize((960, round(960 * photo.height / photo.width)), Image.Resampling.LANCZOS)
        for suffix, rendition in [("", photo), ("-960", small)]:
            target = TARGET / f"{stem}{suffix}.webp"
            rendition.save(target, "WEBP", quality=91, method=6)
            with Image.open(target) as check:
                check.load()
                if check.size != rendition.size:
                    raise ValueError(f"Unexpected dimensions: {target.name}")
            print(target.name, rendition.size, target.stat().st_size)


if __name__ == "__main__":
    main()
