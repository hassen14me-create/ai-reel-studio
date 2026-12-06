//#include lib/strings.js
//#include lib/card.js
const p = $('Stale').first().json;
const o = $input.first().json;
return [{ json: cardMessage({ shop_id: p.shop_id, order_id: o.id, version: o.card_version, images: o.card_images, language: p.language }) }];
