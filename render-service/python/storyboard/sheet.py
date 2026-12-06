# Contact sheets: the moments worth judging in a storyboard video (each scene once it has settled, the end card), and a
# sheet with one row per storyboard so a fixed test set can be looked at in one image after every change.
from PIL import Image, ImageDraw, ImageFont

from .video import Canvas


def key_moments(tl):
    """[(what, t)]: the hook once its line is in, each scene once its labels have landed (a spotlight once its label is
    in, a punch-in after its last step), the end card."""
    out, L = [], tl["length"]
    hk = tl["hook"]
    out.append(("hook", round(min(hk["exit"][0] - .05, (hk["sub_t"][1] if hk["sub"] else hk["pops"][-1] + hk["pop_len"]) + .3), 2)))
    for i, s in enumerate(tl["scenes"][1:-1], 1):
        mine = [c for c in tl["callouts"] if c["scene"] == i]
        spot = [sp for sp in tl.get("spotlights", []) if sp["scene"] == i]
        punch = [p for p in tl.get("punches", []) if p["scene"] == i]
        split = [p for p in tl.get("splits", []) if p["scene"] == i]
        lst = [p for p in tl.get("lists", []) if p["scene"] == i]
        price = [p for p in tl.get("prices", []) if p["scene"] == i]
        if mine: t = max(c["t0"] for c in mine) + .6
        elif spot: t = spot[0]["t0"] + .6
        elif punch: t = punch[0]["steps"][-1] + .35
        elif split: t = split[0]["panels"][-1]["label_t"] + .4
        elif lst: t = lst[0]["t_lines"][-1] + .5
        elif price: t = (price[0]["t_unit"] + .45) if price[0]["unit"] else price[0]["digits_end"] + .3
        else: t = s["start"] + min(s["dur"] - .1, 1.0)
        out.append((f"{s['block']} {i}", round(min(t, s["start"] + s["dur"] - .05), 2)))
    e = tl["end"]
    out.append(("end card", round(min(L - .1, e["button"][1] + .4), 2)))
    return out


def _font(size):
    for f in ("arial.ttf", "DejaVuSans.ttf"):
        try: return ImageFont.truetype(f, size)
        except OSError: pass
    return ImageFont.load_default()


def frames_row(R, width=270):
    """Key frames of one storyboard, scaled to `width`, with their labels."""
    cv = Canvas()
    h = round(width * 16 / 9)
    tiles = []
    for what, t in key_moments(R.tl):
        im = Image.fromarray(cv.frame(R, t)[:, :, :3].copy()).resize((width, h), Image.LANCZOS)
        tiles.append((f"{what} · {t:.2f}s", im))
    return tiles


def contact_sheet(rows, out, width=270, gap=8, label_h=30, title_w=0):
    """rows: [(title, [(caption, image)])] -> one JPEG, one row per storyboard."""
    h = round(width * 16 / 9)
    cols = max(len(r[1]) for r in rows)
    title_h = 40
    sheet = Image.new("RGB", (gap + cols * (width + gap), gap + len(rows) * (title_h + h + label_h + gap)), (18, 18, 18))
    d = ImageDraw.Draw(sheet)
    f_title, f_cap = _font(24), _font(17)
    y = gap
    for title, tiles in rows:
        d.text((gap, y + 6), title, fill=(240, 240, 240), font=f_title)
        y += title_h
        for k, (cap, im) in enumerate(tiles):
            x = gap + k * (width + gap)
            sheet.paste(im, (x, y))
            d.text((x + 4, y + h + 5), cap, fill=(200, 200, 200), font=f_cap)
        y += h + label_h + gap
    sheet.save(out, quality=90)
    return out
