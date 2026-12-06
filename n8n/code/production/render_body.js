// What was approved: the card's images and the shop's own words and facts (the render service's director writes the rest of the on-screen text itself). The pack is always named, so the render service never has to guess it from the made images
// (it looks at each picture on its own, and three views of one dish can come out as two different styles: the live refusal "mixed_categories").
// The shop's own choice wins; else the style the vision step saw in the shop's original photo; else home. The director fills in the rest.
const PACKS = ['home', 'grill', 'sweets'];
const o = $('Start').first().json;
const t = $input.first().json;
const photos = (o.card_images || []).map((i) => i.path);
const choices = { look: 'photo' };      // (no kind: the director's own is dish_hero for one picture and menu_reel for several, and a named kind made it try that kind's hook first, which the engine refuses for some words)
choices.pack = [o.pack, o.vision_pack].find((p) => PACKS.includes(p)) || 'home';
choices.variety = Number(o.variety) || 0;                                          // how many videos this shop has had: the director's variety (its hook style, moves, spots)
choices.language = o.language === 'en' ? 'en' : 'ar';                              // the language the AI writes the on-screen text in
if (t.avoid_hook) choices.hook = ['pop', 'kinetic', 'calligraphy', 'stamp'].find((h) => h !== t.avoid_hook);
return [{ json: { attempt: t.attempt, started_at: t.started_at, body: { copy: o.card_strings, photos, choices, use_llm: true } } }];
