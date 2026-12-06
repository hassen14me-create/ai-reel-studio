// The photo check's answer, short for the agent; the full answer is kept on each photo. English reasons: the agent says them in the shop's own words.
const rows = $('Order Photos').all().map((i) => i.json);
const r = $input.first().json;
if (!Array.isArray(r.photos)) return [{ json: { ok: false, reason: 'the photo check did not answer; try again', updates_json: '[]' } }];
const photos = r.photos.map((p) => ({
  status: p.status, is_food: p.vision?.is_food ?? null, dish: p.vision?.dish_name ?? null, category: p.vision?.category ?? null, problems: (p.reasons || []).map((x) => x.message),
}));
const updates = r.photos.map((p, i) => ({ id: rows[i]?.id, check_results: p, vision: p.vision?.dish_name ? [p.vision.dish_name, p.vision.plating].filter(Boolean).join('. ') : null })).filter((u) => u.id);
return [{ json: { ok: true, photos, usable: photos.filter((p) => p.status !== 'fail' && p.is_food !== false).length, updates_json: JSON.stringify(updates) } }];
