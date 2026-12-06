// A pressed button as a channel-neutral event
const n = $('Normalise').first().json;
const shop_id = $('Find Shop').first().json.id;
const event = { card_change: 'card_change', video_change: 'video_change' }[n.button.action] || 'button';
return [{ json: { shop_id, order_id: n.button.order_id, text: '', photos: [], button: n.button, event, note: null } }];
