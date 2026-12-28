import sys, pathlib
from PIL import Image, ImageDraw
fs = sorted(pathlib.Path(sys.argv[2]).glob("f*.png")); a, b = int(sys.argv[3]), int(sys.argv[4])
fs = [f for f in fs if a <= int(f.stem[1:]) <= b]; W, H, C = 860, 484, 3
g = Image.new("RGB", (W*C, H*((len(fs)+C-1)//C)), "gray")
for i, f in enumerate(fs):
    im = Image.open(f).convert("RGB").resize((W-6, H-6)); ImageDraw.Draw(im).text((6, 4), f.stem, fill="red"); g.paste(im, (i % C*W, i//C*H))
g.save(sys.argv[1])
