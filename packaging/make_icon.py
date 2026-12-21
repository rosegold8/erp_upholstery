"""Genera packaging/tapiceria.ico (icono sencillo: tapizado capitoné). Requiere Pillow."""
from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 256
img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((8, 8, SIZE - 8, SIZE - 8), radius=44, fill=(122, 34, 52, 255))      # granate
d.rounded_rectangle((22, 22, SIZE - 22, SIZE - 22), radius=34, outline=(214, 170, 96, 255), width=6)
step = (SIZE - 64) // 4
for r in range(4):                                  # botones del capitoné en rombo
    for c in range(4):
        x, y = 48 + c * step + (step // 2 if r % 2 else 0), 48 + r * step
        if x < SIZE - 40:
            d.ellipse((x - 9, y - 9, x + 9, y + 9), fill=(214, 170, 96, 255))
            d.ellipse((x - 4, y - 4, x + 4, y + 4), fill=(122, 34, 52, 255))
out = Path(__file__).with_name("tapiceria.ico")
img.save(out, sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
print("Icono generado:", out)
