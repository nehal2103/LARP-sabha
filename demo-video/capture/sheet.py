"""Contact sheet for checking shots: python sheet.py out.png name name ..."""
import sys, pathlib
from PIL import Image, ImageDraw
S = pathlib.Path(__file__).parent.parent / "public/shots"
ims = []
for n in sys.argv[2:]:
    im = Image.open(S / f"{n}.png").convert("RGB"); w = im.width
    im = im.crop((int(w*.2), 0, int(w*.8), min(im.height, int(w*.95)))); im.thumbnail((900, 1300)); ImageDraw.Draw(im).text((8, 4), n, fill="red"); ims.append(im)
sheet = Image.new("RGB", (sum(i.width + 10 for i in ims), max(i.height for i in ims)), "white"); x = 0
for i in ims: sheet.paste(i, (x, 0)); x += i.width + 10
sheet.save(sys.argv[1])
