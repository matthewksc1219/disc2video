#!/usr/bin/env python3
"""Generate the app icon (png/ico/icns) at build time.

Icons are generated rather than committed as binaries, so the repository
stays text-only and every build gets a fresh identical icon.
Requires Pillow (build scripts / CI install it).
"""
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.ellipse([32, 32, S - 32, S - 32], fill=(38, 44, 64, 255))
for r, color in [(430, (90, 160, 255)), (390, (120, 220, 200)), (350, (255, 200, 90)),
                 (310, (255, 130, 170)), (270, (150, 140, 255))]:
    d.ellipse([S // 2 - r, S // 2 - r, S // 2 + r, S // 2 + r],
              outline=color + (255,), width=26)
d.ellipse([S // 2 - 150, S // 2 - 150, S // 2 + 150, S // 2 + 150],
          fill=(245, 247, 250, 255))
d.ellipse([S // 2 - 58, S // 2 - 58, S // 2 + 58, S // 2 + 58], fill=(38, 44, 64, 255))
d.polygon([(S // 2 - 42, S // 2 - 70), (S // 2 - 42, S // 2 + 70), (S // 2 + 78, S // 2)],
          fill=(255, 255, 255, 255))
img.save(HERE / "icon.png")
img.save(HERE / "icon.ico", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
try:
    img.save(HERE / "icon.icns")
except Exception as exc:  # icns only needed on macOS builds
    print("icns skipped:", exc)
print("icons generated in", HERE)
