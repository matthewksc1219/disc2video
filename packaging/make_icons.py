#!/usr/bin/env python3
"""Generate DiscToVideo icons (PNG/ICO/ICNS source PNG) with Pillow."""
from pathlib import Path
from PIL import Image, ImageDraw

root = Path(__file__).resolve().parent.parent
assets = root / "assets"
assets.mkdir(exist_ok=True)
img = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.ellipse((36, 36, 476, 476), fill=(14, 116, 144, 255))
d.ellipse((86, 86, 426, 426), fill=(34, 211, 238, 255))
d.ellipse((196, 196, 316, 316), fill=(255, 255, 255, 255))
d.ellipse((236, 236, 276, 276), fill=(14, 116, 144, 255))
d.polygon([(330, 330), (330, 430), (420, 380)], fill=(249, 115, 22, 255))
img.save(assets / "icon.png")
img.save(assets / "icon.ico", sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])
print("icons written to", assets)
