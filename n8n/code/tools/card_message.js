//#include lib/strings.js
//#include lib/card.js
const t = $('In').first().json;
const c = $('Card Text Result').first().json;
const version = $input.first().json.card_version;
return [{ json: cardMessage({ shop_id: t.shop_id, order_id: t.order_id, version, images: c.images, language: c.language }) }];
