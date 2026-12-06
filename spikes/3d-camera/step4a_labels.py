"""Step 4a (engine venv, only for its Arabic text drawing): the on-screen labels of the comparison video, as RGBA PNGs 1080 wide. Hassan reads Arabic only."""
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "render-service/python"))
import storyboard  # noqa: F401  (before PIL: keeps raqm / FriBiDi)
from storyboard import gfx
from PIL import Image, ImageDraw

LABELS = {
    "scene-push-today": ("حركة اليوم", "تقريب عادي من غير عمق"),
    "scene-push-A1": ("A1 · طبقات بالعمق", "الصحن طبقة والطاولة طبقة"),
    "scene-push-A2": ("A2 · إزاحة بالعمق", "كل نقطة تتحرك حسب بعدها"),
    "side-glide-today": ("حركة اليوم", "انزلاق عادي من غير عمق"),
    "side-glide-A1": ("A1 · طبقات بالعمق", "الصحن طبقة والطاولة طبقة"),
    "side-glide-A2": ("A2 · إزاحة بالعمق", "كل نقطة تتحرك حسب بعدها"),
    "top-push-today": ("حركة اليوم", "تقريب عادي من غير عمق"),
    "top-push-B": ("B · دوران الصحن", "الصحن يدور والطاولة ثابتة"),
}
out = HERE / "out" / "labels"
out.mkdir(parents=True, exist_ok=True)
big, small = gfx._font("Tajawal-ExtraBold.ttf", 62), gfx._font("Tajawal-ExtraBold.ttf", 38)
for key, (t1, t2) in LABELS.items():
    bad = gfx.undrawable(t1 + t2)
    assert not bad, (key, bad)
    d0 = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    b1 = d0.textbbox((0, 0), t1, font=big, direction="rtl")
    b2 = d0.textbbox((0, 0), t2, font=small, direction="rtl")
    w = max(b1[2] - b1[0], b2[2] - b2[0]) + 90
    h = (b1[3] - b1[1]) + (b2[3] - b2[1]) + 100
    im = Image.new("RGBA", (1080, 260), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    x0 = (1080 - w) // 2
    d.rounded_rectangle((x0, 20, x0 + w, 20 + h), radius=34, fill=(18, 18, 18, 190))
    d.text((1080 // 2 - (b1[2] - b1[0]) // 2 - b1[0], 20 + 28 - b1[1]), t1, font=big, fill=(255, 255, 255, 255), direction="rtl")
    d.text((1080 // 2 - (b2[2] - b2[0]) // 2 - b2[0], 20 + 28 + (b1[3] - b1[1]) + 22 - b2[1]), t2, font=small, fill=(255, 214, 120, 255), direction="rtl")
    im.save(out / f"{key}.png")
    print(key, "ok", im.size)
