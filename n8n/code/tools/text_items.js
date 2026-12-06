//#include lib/strings.js
//#include lib/card.js
const strings = cleanStrings(JSON.parse($('In').first().json.args || '{}'));
return [{ json: { items: Object.entries(strings).map(([slot, value]) => ({ slot, value })) } }];
