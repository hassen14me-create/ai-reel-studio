// The card: the images and the Make it button, nothing else. The shop never reads or approves the on-screen words (the render service's director writes them); the shop's own
// facts (price, offer, phone, address, delivery, hours) and any words it dictated itself are kept in the order for the render, not shown.
const SLOTS = ['shop_name', 'headline', 'tagline', 'price', 'offer', 'address', 'hours', 'delivery', 'phone', 'cta'];
const REQUIRED = ['shop_name'];
function cleanStrings(args) {
  const out = {};
  for (const s of SLOTS) {
    const v = typeof args?.[s] === 'string' ? args[s].trim() : '';
    if (v) out[s] = v;
  }
  return out;
}
function cardMessage({ shop_id, order_id, version, images, language }) {
  return {
    shop_id, order_id, text: say(language, 'card'), images,
    buttons: [{ label: say(language, 'make_it'), action: 'make_it', order_id, version }, { label: say(language, 'change'), action: 'card_change', order_id, version }],
  };
}
