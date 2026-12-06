// The button did not match the latest card. A double tap on a card being made is told so; a card already finished is left alone; any other gets the newest card again.
//#include lib/strings.js
const e = $('In').first().json;
const s = $input.first().json;
if (['approved', 'rendering'].includes(s.pressed_status)) return [{ json: { go: 'say', shop_id: e.shop_id, order_id: e.button.order_id, text: say(s.language, 'busy') } }];
if (['sent', 'delivered'].includes(s.pressed_status)) return [{ json: { go: 'nothing' } }];
if (s.newest && ['draft', 'card_shown'].includes(s.newest.status)) return [{ json: { go: 'card', shop_id: e.shop_id, order_id: s.newest.id, language: s.language } }];
return [{ json: { go: 'nothing' } }];
