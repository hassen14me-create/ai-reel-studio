//#include lib/strings.js
const e = $('Button Event').first().json;
const language = $('Find Shop').first().json.language;
return [{ json: { shop_id: e.shop_id, order_id: e.order_id, text: say(language, 'delivered') } }];
