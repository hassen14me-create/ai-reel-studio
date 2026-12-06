// The channel-neutral event for RS Agent: {shop_id, order_id, text, photos[], button, event, note}. An album's event holds all its photos and its caption.
const n = $('Normalise').first().json;
const shop_id = $('Find Shop').first().json.id;
const order_id = $('Ensure Order').first().json.id;
let text = n.text;
let photos = [];
if ($('Leader').isExecuted) {
  const g = $('Leader').first().json;
  text = String(g.caption ?? '').trim();
  photos = g.photos || [];
} else if ($('Save Photo').isExecuted) {
  photos = [$('Photo Path').first().json.rel];
}
const note = n.opened ? 'the shop just opened this chat; greet them in one short line and ask for a photo of the dish' : n.unsupported ? `the shop sent a ${n.unsupported}, which you cannot read or use` : null;
return [{ json: { shop_id, order_id, text, photos, button: null, event: 'shop_message', note } }];
