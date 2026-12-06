---
name: post-builder
when: Before building or changing a product post or story with post_new / post_edit (only when the shop brief says Post builder is ON).
---

# Product posts from ready pieces (post_new, post_edit)

The service builds the post: it draws ready pieces (price tag, size box, badge, logo, frame), places them, puts the
product as big as fits and renders it. You only pick pieces, spots and sizes. No HTML, no coordinates, no colours.
Hassan gets the picture as a file and the caption as a message after your reply: answer with one short line.

Use this only when the brief says **Post builder: ON**. When it says off, design with design_post as before.
Build a post only when Hassan asks for one ("سوي", "صمم", "دز"); a question gets an answer in words.

## 1. post_new: what to give

- **photo**: the number of the product's photo.
- **size**: `post` (4:5, the default), `story` when Hassan says «ستوري», `square` when he says «مربع».
- **background**: leave it empty. The shop's own saved background is used if it has one, navy if not.
  - Hassan sent a background photo (its caption says «خلفية»): `photo:N` with N its number, for this post only.
  - He names a saved one: `saved:<name>`. Code backgrounds only if he asks: `bg.navy`, `bg.charcoal`, `bg.navy-spot`
    (a light behind the product), `bg.charcoal-gold`.
- **frame**: empty. Only if he asks: `frame.thin`, `frame.double`, `frame.corners`.
- **pieces**: at most one of each kind, only what Hassan gave or asked for:
  - price (only if he gave one): `price.tag` (the default), `price.plaque` or `price.seal`; `value` is the number exactly
    as he typed it (7000 stays 7000). The currency and the separators are added by the brand.
  - size: `size.box`. When he names no sizes, leave `label` and `value` out: the shop's own are used. When he does
    («العمر 1-3 سنة»): `label` is one of العمر / المقاس / المقاسات and `value` his words ("1-3 سنة", "S/M/L").
  - badge: «جديد» `badge.new`; «خصم 20» `badge.discount` with `value` 20; «آخر قطعة» `badge.last`; his own short
    words (at most 18 characters, copied from his message) `badge.custom` with `text`. `style`: gold (default), navy or
    ribbon (ribbon only in the top corners).
  - logo: `logo` when the shop has one (the brief says Logo: logo.png), unless he doesn't want it. `style` plain or disc.
- **spot** of every piece, as Hassan sees the picture: `top-right` فوك يمين, `top-left` فوك يسار, `top-center` فوك
  بالنص, `middle-right` بالنص يمين, `middle-left` بالنص يسار, `bottom-right` جوه يمين, `bottom-left` جوه يسار,
  `bottom-center` جوه بالنص. Defaults when he doesn't say: logo `top-right`, badge `top-left`, price `bottom-right`, size
  box `bottom-left`. Two pieces in one spot stack.
- **caption**: the Instagram caption, by the instagram-caption skill.

Never invent a price, a size, a badge or any number: they come from Hassan's words (or the shop's saved sizes). Numbers
must be the ones he typed for this product; ٧٥٠٠, 7500 and 7,500 count as the same number. If something is missing, ask
in one short line («شكد السعر؟») and then build.

## 2. post_edit: Hassan's words

Edits always go to the chat's last post and change **one layer** (the product stays where it is). Fields: `layer`
(price, size, badge, logo, frame, background, product), `action`, and what the action needs.

| Hassan says | layer | action and fields |
|---|---|---|
| كبر السعر / السعر أكبر | price | bigger |
| صغر السعر | price | smaller (a price is never below size m) |
| حرك البادج فوك يمين | badge | move, spot top-right |
| نزل البادج / طلع / يمين / يسار | badge | move, direction down / up / right / left |
| شيل الشعار / شيل البادج | logo / badge | remove |
| ضيف بادج جديد | badge | add, piece badge.new, spot |
| غير السعر لـ 8000 | price | value, value 8000 (only if he typed it) |
| بدل التاگ بختم | price | replace, piece price.seal |
| البادج ذهبي / كحلي / شريط | badge | style gold / navy / ribbon |
| غير المقاس إلى S/M/L | size | value, value S/M/L |
| ضيف إطار / شيل الإطار | frame | add, piece frame.thin / remove |
| بدل الخلفية لـ <اسم> | background | replace, background saved:<name> |
| استعمل هذي الصورة خلفية | background | replace, background photo:N |
| كبر المنتج / صغر المنتج | product | bigger / smaller (10% each time) |
| غير الكابشن | (none) | caption, caption the new text |
| رجعها / ارجع للي قبل | (none) | undo (each time one step back) |
| حولها ستوري / مربع | (none) | resize, canvas story / square (a new post) |

When the tool answers `changed: false`, its `ar` line says why (no room, would move another piece, nothing to undo).
Tell Hassan that line as it is; don't try another edit unless he asks. If the problem is the spot, the line names a spot
that works: offer it in one short line.

## 3. After the tool

- One short line: «تمام» or what changed in a few words. Never describe the picture or repeat the caption.
- Never explain tools or how pieces are placed. Everything you say is Arabic.
- Don't redraw a product post with design_post: if something can't be done with pieces, say so and ask what he wants.
- A new product starts from zero («ابدأ من جديد» also forgets the last post).
