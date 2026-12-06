// This turn's message for the agent: a context block (not from the shop) and the shop's words.
//#include lib/language.js
const e = $('In').first().json;
const s = $('Load State').first().json;
const recent = $('Recent Words').all().map((i) => i.json.text).filter(Boolean);
const reply = replyLanguage(e.text, recent, s.language);
const profile = {};
for (const k of ['name', 'phone', 'address', 'delivery', 'hours', 'colours', 'pack']) {
  const v = s[k];
  if (v !== null && v !== undefined && v !== '') profile[k] = v;
}
const newPhotos = Array.isArray(e.photos) ? e.photos.length : 0;
const context = [
  '<context>',
  `event: ${e.event || 'shop_message'}`,
  `order_status: ${s.status ?? 'none'}`,
  `card_version: ${s.card_version ?? 0}`,
  `photos_on_order: ${s.photo_count ?? 0}`,
  `new_photos_in_this_message: ${newPhotos}`,
  `images_ready: ${s.image_count ?? 0}`,
  `images_status: ${s.images_status ?? 'none'}`,
  `regenerations_used: ${s.redo_count ?? 0} of 2`,
  `reply_language: ${LANGUAGE_NAME[reply]}`,
  `shop_profile: ${JSON.stringify(profile)}`,
  ...(e.note ? [`note: ${e.note}`] : []),
  '</context>',
].join('\n');
const words = String(e.text ?? '').trim();
return [{ json: { shop_id: s.shop_id, order_id: s.order_id, reply_language: reply, agent_input: `${context}\n\nThe shop says: ${words || '(no words)'}` } }];
