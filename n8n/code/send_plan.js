// A channel-neutral message {shop_id, order_id, text, images[{path, url}], buttons[{label, action, order_id, version}], video_path} -> how Telegram sends it.
// An album cannot carry buttons, so an album goes first and the text with the buttons right after it; one image or a video carries both itself.
const m = $('In').first().json;
const shop = $('Shop').first().json;
if (!shop.external_id || shop.channel !== 'telegram') throw new Error(`no way to reach shop ${m.shop_id}`);

const abs = (p) => {
  const s = String(p).replace(/\\/g, '/');
  return /^[A-Za-z]:\//.test(s) ? s : `__MEDIA__/${s.replace(/^\/+/, '')}`;
};
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const data = (b) => ({ make_it: `m|${b.order_id}|${b.version}`, card_change: `c|${b.order_id}|${b.version}`, video_approve: `a|${b.order_id}`, video_change: `v|${b.order_id}` }[b.action]);

const text = String(m.text ?? '').trim();
const images = Array.isArray(m.images) ? m.images : [];
const buttons = Array.isArray(m.buttons) ? m.buttons : [];
if (buttons.length && buttons.length !== 2) throw new Error('a message has two buttons or none');
// an album is 2 to 6 pictures that all have a public url (RS Send has one Send Album node for each size); anything else with several pictures goes one by one
const albumOk = images.length >= 2 && images.length <= 6 && images.every((i) => i.url);
const route = m.video_path ? 'video' : images.length === 1 ? 'one' : albumOk ? `album${images.length}` : images.length > 1 ? 'many' : 'text';
if (route === 'text' && !text) throw new Error('nothing to send');

return [{ json: {
  chat_id: shop.external_id, route, text, text_html: esc(text), has_buttons: buttons.length === 2,
  b0_label: buttons[0]?.label ?? '', b0_data: buttons[0] ? data(buttons[0]) : '', b1_label: buttons[1]?.label ?? '', b1_data: buttons[1] ? data(buttons[1]) : '',
  video: m.video_path ? abs(m.video_path) : null, one: images[0] ? abs(images[0].path) : null,
  album: images.map((i) => ({ type: 'photo', media: i.url })), files: images.map((i) => abs(i.path)),
} }];
