"""The app's mark: a horizon curve with a single point rising over it, drawn in code."""
import sys
from PIL import Image, ImageDraw, ImageFilter
N = 1024
def layer(): return Image.new("RGBA", (N, N), (0, 0, 0, 0))
base = layer(); d = ImageDraw.Draw(base)
d.rounded_rectangle([32, 32, N - 32, N - 32], radius=224, fill=(13, 17, 28, 255))
glow = layer(); g = ImageDraw.Draw(glow)
g.ellipse([402, 232, 622, 452], fill=(122, 162, 255, 170)); glow = glow.filter(ImageFilter.GaussianBlur(60))
base.alpha_composite(glow)
horizon = layer(); h = ImageDraw.Draw(horizon)
h.ellipse([-190, 560, N + 190, 1600], outline=(122, 162, 255, 255), width=54)
h.ellipse([-190, 682, N + 190, 1722], outline=(92, 224, 208, 190), width=22)
mask = Image.new("L", (N, N), 0); ImageDraw.Draw(mask).rounded_rectangle([32, 32, N - 32, N - 32], radius=224, fill=255)
base.paste(Image.alpha_composite(base, horizon), (0, 0), mask)
ImageDraw.Draw(base).ellipse([448, 278, 576, 406], fill=(236, 242, 255, 255))
base.save(sys.argv[1], sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
base.resize((256, 256), Image.LANCZOS).save(sys.argv[2])
