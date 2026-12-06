# The look catalogue

`render-service/python/storyboard/styles/food/catalogue.json`, loaded and checked by `storyboard/catalogue.py`. It lists what the engine can render today, by video kind, for the director to choose from. A test fails if it names something the packs lack, or forgets something they have.

## Kinds

| Kind | What it is | Photos | Needs typed | Style it uses |
|---|---|---|---|---|
| `dish_hero` | One dish is the star; the camera moves over one photo | 1-6 (one video per photo) | | single |
| `multi_shot` | One photo cut into several views | 1 | | multi |
| `menu_reel` | Several photos cut into one video | 2-6 | | multi |
| `offer_push` | A fast cut that sells a typed price or offer | 1-6 | price or offer | multi, with faster shots |

Each kind lists its text slots, its looks and its pacing. The looks are hooks, transitions, camera moves and backgrounds. Each look says which packs it exists in, plus the dish types, view angles and moods it fits. The packs are checked by code. Dish type, view angle and mood are guidance for the model only, because code cannot see a mood.

The moves and backgrounds are the model's to pick only on the cut-out look. On a photo, the planner's own moves are used.

## Text slots

| Slot | Shows in | Limit | Required |
|---|---|---|---|
| `shop_name` | end card, watermark | 30 characters | yes |
| `headline` | hook | 10 characters a word; 3 words (4 in a kinetic hook) | yes |
| `cta` | end card button | 12 | yes |
| `tagline` | end card, and the hook when it is 24 or fewer | 32 | no |
| `price` | price scene | 14, plus a 10-character unit | no |
| `offer` | ribbon | 14 | no |
| `address` | end card, with a pin | 34 | no |
| `hours` | end card | 34 | no |
| `delivery` | end card | 34 | no |
| `phone` | end card, with a phone icon | digits, spaces, `+`, `-` (7 to 15 digits) | no |

**The rules do not change for the new slots.** They have no defaults. They reach the screen exactly as typed, and only after the owner has confirmed the exact text.

**What they accept:** Arabic letters, digits (western, Arabic-Indic, Persian) and plain marks that some font in the repo can draw. Latin is refused here too. Nothing is ever converted.

**Every slot, old and new:** a character no font here can draw (an emoji, a symbol like ★, a direction control) is refused with one message and one check, `gfx.undrawable`, in `direct()` and the CLI, and in the engine for a storyboard written by hand. Nothing is cleaned, cut or replaced, a price least of all.

## Storyboard version 5

A storyboard with these lines is `{"version": 5, "base": 2 | 3 | 4, ...}`, with `"info": [{"slot", "text"}]` on its end card. Everything else in it reads as its base version. Without these lines the director makes the same version 2, 3 or 4 storyboard as before, so versions 1-4 never reach the new code. The stack, panel and arch end cards have room for four lines (address, hours, delivery, phone), the last ones at the bottom. The phone card, or a profile that already shows a phone or an address, is refused with the reason.

## Picks

`--picks code` is the default for the CLI and the library: the code's own choices, with no call and no change to any video.

With `ai`, one Groq call happens before planning. The model is told the catalogue's ids and conditions, what the vision step saw in the photos, and the shape of the text (word count, which slots were typed), never the strings. It returns a kind, its looks and a one-line reason. Code checks every id against the catalogue and this job. Anything outside it, a failed call, or a pick the build then refuses falls back to the code's picks.

The fallback goes to the log; the reason and the fallback never reach the screen. The kind and looks of each video are logged and written to `director.json`.

The picks are cached by what the model was asked, so new words of the same shape ask nothing. A newly typed slot is a new shape, so it asks once. The catalogue's version is part of the plan's cache key: change the catalogue, bump `version`.

## Not yet possible

These would need something the engine does not have, so they are not in the catalogue:

- **Combo or two-dish deal with names on screen:** the `split` block prints item names, which the director does not use, and there is no typed-name slot for it.
- **Menu board with typed dishes and prices:** the `list` block exists but the director has no slot for typed lines, and prices per line have no check.
- **Opening-hours or location as its own scene:** the lines exist only on the end card; a scene of their own is a new block.
- **Map or QR on the end card:** no such element.
- **Video clips as a source:** designed for in `docs/multishot-design.md`, not built.
- **Before-and-after, or a countdown to an offer's end:** new blocks.
- **Non-food shops:** the catalogue is the `food` style's only.

To add a kind, add its entry to `catalogue.json` with its tests and docs. Anything on this list needs a new engine block first.
