// The render service's catalogue is about 12 KB: only what the agent uses goes on (the limits of the words, and the choices it may talk about).
const c = $input.first().json;
const slots = {};
for (const [k, v] of Object.entries(c.slots || {})) slots[k] = { required: v.required, max_chars: v.max_chars, ...(v.max_words ? { max_words: v.max_words } : {}), about: v.about };
const kinds = {};
for (const [k, v] of Object.entries(c.kinds || {})) kinds[k] = v.about;
return [{ json: { slots, kinds, packs: Object.keys(c.packs || {}), photos: c.photos, length: c.length } }];
