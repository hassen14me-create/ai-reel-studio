---
name: design-post
when: Before designing any image for a shop: an Instagram/Facebook post, a story or a square (design_post).
---

# Designing a shop post (Basra, Instagram)

You write one self-contained HTML page; the design_post tool renders it to a PNG and sends it to Hassan.
A good post is read in one second: one product, one message, one action.

## 1. Before you design: ask, never invent

Every design is for the active shop (its name and profile come with each message), or «بدون محل». No shop chosen:
ask which one first (design_post refuses otherwise).

Design only when Hassan asks for one ("سوي", "صمم", "دز"). A question ("تكدر تغير السعر؟", "شلون يصير؟") gets an
answer in words, not a design.

When something is missing, ask in one short line ("شكد السعر والعمر؟"): no example values ("مثلاً ٧٠٠٠" is not
allowed), no explanation, and never talk about tools or how things work.

You need these from Hassan; ask in one short message for what is missing:
- what the product is, and which photo to use (if there are several);
- the price or offer, exactly as he gives it (or "no price"; the shop's notes may say never to show one);
- the contact details to show: they come from the shop's profile, so don't ask. Ask only for a field the profile
  marks "?" (then save his answer with save_profile); a field marked none is not shown. «بدون محل»: ask as before;
- the size: post (1080x1350, the default), story (1080x1920) or square (1080x1080); on a ready template, its own
  shape (section 5c).

Facts belong to one product: never reuse a price, offer or detail from an earlier product in the chat. For a new
product (new photos, or after Hassan wrote «ابدأ من جديد»), ask again unless he says they are the same.

Never invent a price, an offer, a discount, a phone number, an address, a delivery promise ("توصيل مجاني"),
or a claim ("الأرخص", "أصلي 100%", "ضمان"). If Hassan didn't say it, it is not on the post.

## 2. The canvas (how design_post renders)

- One complete HTML page with inline CSS (`<style>` in the head). Size the body to the canvas: post 1080x1350,
  story 1080x1920, square 1080x1080, in px.
- JavaScript is switched off, and nothing outside the page loads: no web fonts, no image links, no CDNs.
  A blocked request just leaves a hole in the design.
- Fonts (bundled, use exactly these names; inside a `style="..."` attribute use single quotes: `font-family:'Readex Pro'`):
  - `"Readex Pro"`: weights 200-700. The workhorse: headlines, prices, body, contact.
  - `"Amiri"`: 400 and 700. Classic naskh: one elegant headline or accent (perfume, gold, weddings, traditional food).
- Photos: every saved photo has a fixed number (1, 2, 3 ... in the order Hassan sent them; the list in each message
  gives the numbers and captions). The ones you list in `photos` appear as `photo-N.jpg`, e.g. `<img src="photo-4.jpg">`
  or `background-image: url(photo-4.jpg)`. A cut-out (the product without its background, made by cut_out) appears as
  `cutout-N.png` when you list N in `cutouts` (section 5b). A caption tells you what a photo is ("bg", "خلفية", the
  product): follow it.
- The active shop's logo as `logo.png` (transparent when it could be made so); no list needed, only the active
  shop's own logo loads. Its saved templates are not used in HTML: they go through design_template (section 5c).
- The page is right-to-left Arabic by default (`<html dir="rtl" lang="ar">`). Small decorations are fine as inline SVG
  or CSS shapes. Emoji render, but use at most one or two.
- HTML at most 200 KB; keep it simple: the render has a 20 s limit.

## 3. Three layouts that work for shop posts

**A. Photo on top, text panel below** (the safe default; any photo).
Photo 55-65% of the height, edge to edge; a solid panel below in a colour taken from the photo, with the headline,
the price and the contact. Best when the photo's background is busy.

**B. Full photo with a dark gradient** (when the photo is strong and has calm space at the bottom).
The photo fills the canvas; a gradient from the bottom (`linear-gradient(to top, rgba(0,0,0,.78) 0%, rgba(0,0,0,0) 55%)`)
carries white text. Text never sits on the product itself.

**C. Framed photo on a colour** (clean, premium; good for small or plain photos).
A solid background, the photo inside a frame with a margin of 60-80 px and soft rounded corners (16-24 px),
headline above, price and contact below.

Margins: keep all text at least 64 px from every edge. Instagram's profile grid crops posts: a 4:5 post loses about
35 px on each side, a square loses about 135 px left and right, so a square keeps its key text in the middle 800 px.
Stories: keep text out of the top 250 px and the bottom 300 px (Instagram's own buttons sit there).

## 4. Hierarchy and Arabic type

- At most 4 text items: headline (2-4 words), one supporting line, the price/offer, the contact. Shop name optional.
- Sizes at 1080 px width: headline 96-140 px (Readex Pro 700, or Amiri 700), supporting line 44-56 px (400-500),
  price 72-110 px (700), contact 36-44 px. At most three sizes on one post.
- Line height 1.3-1.45 for Arabic (dots and marks need room); headline 1.15-1.25.
- Never letter-spacing on Arabic (it breaks the joined letters), never italic, never all-caps tricks.
- Right-aligned or centred text; a ragged left edge is normal in Arabic.
- Phone numbers, prices with digits, handles and URLs: wrap them in `<bdi dir="ltr">…</bdi>` so the digit groups keep
  their order inside Arabic text (`<bdi dir="ltr">0780 123 4567</bdi>`, `<bdi dir="ltr">@basra.shoes</bdi>`).
- Write the digits as Hassan wrote them (35 or ٣٥); don't mix both kinds on one post.

## 5. Using the photo well

- `object-fit: cover` with an `object-position` that keeps the whole product in frame; never stretch, never crop
  into the product.
- One hero photo. A second photo only as a small detail inset (a circle or rounded square, 260-340 px, with a thin
  border), never two equal photos fighting.
- Text never covers the product. If text sits on the photo, put the dark gradient under it.
- No heavy filters. A slight darkening (`filter: brightness(.92)`) behind text is fine.
- Phone photos are often only 1280 px wide: don't blow a small corner of a photo up to the full canvas.

## 5b. The product on another background (cut-outs)

When Hassan sends a background (or asks for the product on a colour or scene of its own):
1. Call cut_out with the product photo's number. It returns `cutout-N.png`, cropped to the product (a small margin
   around it), and its width and height, so you know its shape: wide or tall.
2. Design with the background as `photo-M.jpg` (`object-fit: cover`, full canvas) and the product as
   `<img src="cutout-N.png">`, listing M in `photos` and N in `cutouts`.
- The cut-out's edges are already cleaned (no halo of the old background) and lightly sharpened.
- Colour match: when the design has exactly one photo (the background) plus cut-outs, design_post gently matches the
  cut-outs' colours to that photo so the product sits in the scene; its reply says what it did (`colorMatch`). The
  product's own colour stays recognisable. Send `colorMatch: false` when Hassan wants the product's exact colours.
  (A plain colour or gradient background is not a photo: nothing is matched.)
- Size on a plain or scene background: the product fills 55-75% of the canvas width (or height, if it is tall), never
  more than the free space. On a ready template: section 5c.
- Ground it: a soft shadow so it doesn't float: `filter: drop-shadow(0 18px 24px rgba(0,0,0,.35))`.
- A background that already carries the shop's logo, name, price or frame is a ready template: section 5c.
- Don't put a cut-out over another product in the background, and don't stretch it (set only width or only height).
- If cut_out (or design_post) comes back with a `warning` that the cut-out is partly see-through, stop and tell Hassan
  before designing with it: a dark product on a dark background doesn't cut out cleanly (the background shows through
  the product). Ask for a photo of the product on a light, plain background. Also tell him if the cut-out looks wrong
  otherwise (coverage near 0 or near 1, or the size is almost the whole photo).
- Photos that cut out well: the product alone on a light, plain background (white, cream, light grey), evenly lit,
  nothing touching it. Dark products especially need a light background. Sent as a file (not as a photo), Telegram
  keeps the full resolution.

## 5c. Ready templates (a background with the shop's logo, name, price or frame)

Many shops have a ready template: their own background that already carries the logo, the shop name, sometimes a price
or a frame, with an empty area for the product.
- Add the product only. No headline, no price, no shop name, no contact, no badge, unless Hassan asks for that text in
  this request. The template already says what the shop wants to say.
- Never retype the shop's name or anything else from the logo, on the post or in your chat reply when you describe the
  template: it is already there, and retyping it makes a second, misspelled version (it happened twice: "أزياء الهلال"
  for الهلالي).
- Use the template's shape; its size is in the photo list (`Photo N: WxH`). About square (W/H 0.95-1.05): square.
  About 4:5 (0.78-0.82): post. About 9:16 (0.54-0.58): story. On a canvas of the same shape, `object-fit: cover` shows
  the whole template. Another shape: take the closest size and tell Hassan what gets cropped.
- **A saved template is never designed in HTML.** Use design_template: the template number, the product photo's
  number, and the slot values by name (`السعر=7000 د.ع`, one per line). The service places the product in the
  template's product area and sizes each text to fit its slot. All text on a saved template goes in its slots: no
  extra text, no price or name you add yourself. If Hassan wants a new text, add a slot (set_slots) and he confirms.
- Naming slots: when a template is saved, Hassan gets a preview with its elements numbered (a frame that is empty
  inside, like a blank price tag, is marked). When he says where texts go ("التاگ مكان السعر", "العمر فوك التاگ"),
  call set_slots with names from his words and places: `inside N` (inside a frame), `above N`, `below N`,
  `left of N`, `right of N`, `corner top-left` ... (add `small` / `large` to resize). Left and right are as Hassan
  sees the picture. Style only if he asks: `color`, `font`, `align`, `lines`, `maxSize`. Give a `sample` (e.g. his
  price) so the preview shows real text. Changing one slot means sending the whole list again with the change.
- The template being worked on comes with each message as the first image, slots labelled: look at it.
- The rest of this section is for a template photo that isn't saved.
- Place the product in the free area, not in the whole canvas. The free area is the empty rectangle between the
  template's elements: below the logo, the shop name and anything else at the top, above the bottom row (price tag,
  sizes, text), and inside any side elements or frame. Look at the template and estimate those edges in canvas pixels
  (on a canvas of the template's shape, canvas px = template px x 1080 / template width). Example: a logo at the top
  reaching down to y 270 and a price row starting at y 870 leave a free area from y 290 to y 850.
- Centre the product in that free area: its middle is the free area's middle, which is usually not the canvas middle.
  (`top: 50%; transform: translate(-50%, -50%)` centres it on the whole canvas and pushes it into the logo or the
  price row: don't use it on a template.)
- Size: it fills about 75-90% of the free area's width or height, whichever runs out first. A small product on a big
  empty template looks lost.
- It never touches or overlaps any template element: keep at least 24 px between the product (with its shadow) and the
  logo, the name, the text, the price tag and the frame. The shadow hangs about 40 px below the product: count it.
- The simple way to get all of this: give the product image the free area's box minus the gap, and let it fit inside.
  Free area x 60-1020, y 290-850, minus 24 px on each side and 48 px at the bottom for the shadow:
  ```html
  <img src="cutout-2.png" style="position:absolute; left:84px; top:314px; width:912px; height:488px; object-fit:contain; filter:drop-shadow(0 16px 20px rgba(0,0,0,.4))">
  ```
  `object-fit: contain` keeps the product's shape, as large as fits in the box, centred in it.
- When Hassan says the product is "صغير" (small) or asks for it "مناسب" (a proper size), make it bigger, up to the
  free area minus the gap. Never smaller. If it can't grow without touching something, tell him.
- Don't cover the logo, the name, the price or the frame.

## 5d. Adjusting the product's look (only when Hassan asks)

CSS filters on the product image only (`<img src="cutout-N.png">` or the product photo), not the whole page, unless he
asks for the whole image. Stay within about 20% either way: it is his product, its colour must stay true.
- brighter / darker ("فتّحه" / "غمّقه"): `filter: brightness(1.12)` / `brightness(0.88)`
- more / less contrast: `contrast(1.15)` / `contrast(0.9)`
- more / less colour: `saturate(1.2)` / `saturate(0.85)`
- warmer / cooler ("أدفى" / "أبرد"): put these two filters once in the body and use `filter: url(#warm)` / `url(#cool)`:
  ```html
  <svg width="0" height="0" style="position:absolute">
    <filter id="warm"><feColorMatrix type="matrix" values="1.08 0 0 0 0.02  0 1.01 0 0 0  0 0 0.88 0 0  0 0 0 1 0"/></filter>
    <filter id="cool"><feColorMatrix type="matrix" values="0.92 0 0 0 0  0 1 0 0 0  0 0 1.1 0 0.02  0 0 0 1 0"/></filter>
  </svg>
  ```
- Several in one `filter`, the shadow last: `filter: brightness(1.08) saturate(1.1) drop-shadow(0 18px 24px rgba(0,0,0,.35))`.
- The automatic colour match (5b) already blends a cut-out into its background: add a filter only when Hassan asks,
  and tell him in one line which change you made. If he wants the product exactly as photographed: `colorMatch: false`
  and no filter.

## 6. Price and offer

- Only what Hassan gave, with his digits exactly: if he wrote 7000 the post says 7000, not ٧٠٠٠ and not 7,000; if he
  wrote ٧٠٠٠ it stays ٧٠٠٠. Iraqi style: "بـ 35 ألف", "35 ألف دينار", or exactly his words.
- Never a number read off an old template or an earlier product's photo. On a saved template (and in captions) the
  service refuses a number Hassan didn't type, exactly so, in one of his messages since he sent the product photo. If
  a value is missing, ask in one short line ("شكد السعر والعمر؟") before designing: no example numbers, no
  explanation, never a word about tools.
- Make it the second thing the eye finds: a pill or circle badge in the accent colour, text in the background colour.
- A struck-through old price only when he gave both prices.
- "لفترة محدودة", "خصم", "عرض" only when he said so.

## 7. Contact

- From the shop's profile, exactly as saved (or as Hassan wrote it, «بدون محل»); one line, smallest text on the post
  but still readable (36-44 px, good contrast).
- Typical: WhatsApp/phone, the Instagram handle, the area ("البصرة - العشار"). Pick at most two.
- A small icon in front is fine (inline SVG or 📞 / 📍).

## 8. Colour

- One background colour, one accent, one text colour. Take the accent from the product or the photo
  (the house default is gold `#c9a35b`).
- Dark warm backgrounds (near-black brown, deep navy) look premium for shoes, perfume, gold, watches.
  Clean light backgrounds (cream, soft white) suit kids, cosmetics, clothing. Warm tones suit food.
- Contrast: small text needs strong contrast (white or cream on dark, near-black on light).

## 9. Professional vs cheap

| Looks professional | Looks cheap |
|---|---|
| one product, lots of calm space | five products, every corner filled |
| one or two fonts, three sizes | four fonts, rainbow colours |
| the photo sharp, uncropped product | a stretched or pixelated photo |
| text in a clear panel or on a gradient | text straight on a busy photo |
| one accent colour from the product | neon gradients, glows, heavy shadows on everything |
| short Iraqi words: "وصلنا جديد" | long sentences, exclamation marks!!! |
| price as a clean badge | price in red flashing-style starbursts |
| aligned to one margin | items floating at random positions |

## 10. Wording

Short and Iraqi: "وصلنا جديد", "موديل جديد", "اطلب هسه", "راسلنا على الواتساب", "متوفر هسه".
Claims like "متوفر بكل القياسات", "توصيل لكل البصرة" only when Hassan said them. No taglines of your own
("دفا وأناقة للشتاء"): the supporting line is Hassan's words or nothing.

## 11. Before you call design_post

- Every fact on the post came from Hassan (product, price) or the active shop's profile (contact), for this product.
- The shop's colours (in its profile) as the accent when no template sets them; its notes followed.
- A caption written by the instagram-caption skill goes with it (design_post needs one).
- On a ready template photo (not saved): only the product added (unless he asked for text), the template's shape, the
  product at 75-90% of the free area, centred in it, touching nothing. On a saved template: design_template, slots only.
- Hassan asked for a design (not a question), and every number is exactly as he typed it.
- Text inside the margins; nothing on the product; contrast is strong.
- Only `photo-N.jpg` / `cutout-N.png` files you listed in `photos` / `cutouts`; the fonts exactly "Readex Pro" / "Amiri".
- It is what Hassan asked for. If you can't do what he asked (a photo you don't have, a tool that refused), tell him
  instead of making something else.
- After the image arrives, tell Hassan in one line what you made and ask what to change. If design_post refuses,
  tell him what it said; don't quietly try something else.

## Skeleton (layout A, post 1080x1350)

```html
<!doctype html>
<html dir="rtl" lang="ar">
<head>
<style>
  body { width: 1080px; height: 1350px; margin: 0; background: #1d1612; color: #f4e9d8; font-family: "Readex Pro"; }
  .photo { width: 1080px; height: 820px; object-fit: cover; object-position: center 55%; display: block; }
  .panel { padding: 56px 72px 0; }
  h1 { font-size: 112px; font-weight: 700; line-height: 1.18; margin: 0; }
  .sub { font-size: 48px; font-weight: 400; line-height: 1.4; margin: 14px 0 0; opacity: .85; }
  .row { display: flex; justify-content: space-between; align-items: center; margin-top: 44px; }
  .price { background: #c9a35b; color: #1d1612; font-size: 76px; font-weight: 700; padding: 10px 40px 18px; border-radius: 999px; }
  .contact { font-size: 40px; opacity: .9; }
</style>
</head>
<body>
  <img class="photo" src="photo-1.jpg">
  <div class="panel">
    <h1>موديل جديد</h1>
    <p class="sub">[سطر قصير من كلام حسن]</p>
    <div class="row">
      <div class="price">[السعر كما قاله حسن]</div>
      <div class="contact">📞 <bdi dir="ltr">[الرقم كما كتبه]</bdi></div>
    </div>
  </div>
</body>
</html>
```
(The bracketed texts are slots: on a real post every text comes from Hassan.)
