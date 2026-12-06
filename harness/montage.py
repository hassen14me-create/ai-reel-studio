"""Stills side by side to look at: python montage.py name t1,t2,... [scale]"""
import os, sys
from PIL import Image
here = os.path.dirname(os.path.abspath(__file__))
name, times = sys.argv[1], sys.argv[2].split(",")
k = float(sys.argv[3]) if len(sys.argv) > 3 else 0.5
ims = [Image.open(os.path.join(here, "out", "frames", f"f-{float(t):06.3f}.jpg")) for t in times]
w, h = int(1080 * k), int(1920 * k)
sheet = Image.new("RGB", (w * len(ims), h))
for i, im in enumerate(ims):
    sheet.paste(im.resize((w, h), Image.LANCZOS), (i * w, 0))
sheet.save(os.path.join(here, "out", f"m-{name}.jpg"), quality=90)
