// One Telegram update -> what the rest of the flow needs. This file and send_plan.js are the only code that knows Telegram's shapes.
//#include lib/language.js
const u = $input.first().json;
const cb = u.callback_query;
const m = cb ? cb.message || {} : u.message || {};
const chat = m.chat || {};
const from = (cb ? cb.from : m.from) || {};
// who wrote, for the list of chats that were turned away (a name and a @username, never used for anything else)
const label = [[from.first_name, from.last_name].filter(Boolean).join(' '), from.username ? `@${from.username}` : ''].filter(Boolean).join(' ').slice(0, 120);
const raw = cb ? '' : String(m.text ?? m.caption ?? '').trim();
const opened = /^\/start(\s|$)/.test(raw);                 // Telegram's way of saying the shop just opened the chat: no words of the shop's
const text = opened ? '' : raw;

let photo = null;
let unsupported = null;
if (!cb) {
  if (Array.isArray(m.photo) && m.photo.length) {
    const best = m.photo.reduce((a, b) => ((b.width || 0) * (b.height || 0) >= (a.width || 0) * (a.height || 0) ? b : a));
    photo = { file_id: best.file_id, unique_id: best.file_unique_id, ext: 'jpg' };
  } else if (m.document && /^image\//i.test(m.document.mime_type || '')) {
    const fromName = /\.([a-z0-9]{2,5})$/i.exec(m.document.file_name || '');
    const ext = (fromName ? fromName[1] : m.document.mime_type.split('/')[1] || 'jpg').toLowerCase();
    photo = { file_id: m.document.file_id, unique_id: m.document.file_unique_id, ext };
  } else {
    unsupported = ['voice', 'audio', 'video', 'video_note', 'document', 'sticker', 'animation', 'contact', 'location'].find((k) => m[k]) || null;
  }
}

let button = null;
if (cb) {
  const [code, order_id, version] = String(cb.data || '').split('|');
  const action = { m: 'make_it', c: 'card_change', a: 'video_approve', v: 'video_change' }[code];
  if (action) button = { action, order_id: order_id || null, version: version === undefined ? null : Number(version) };
}

const language = detectLanguage(text);

return [{ json: {
  channel: 'telegram', external_id: String(chat.id ?? ''), external_msg: `telegram:${u.update_id}`, label,
  ignore: Boolean(!chat.id || chat.type !== 'private' || (cb && !button)),
  text, opened, photo, media_group_id: m.media_group_id || null, button, callback_id: cb ? cb.id : null, unsupported, language,
} }];
