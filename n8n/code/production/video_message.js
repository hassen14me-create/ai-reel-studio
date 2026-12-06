//#include lib/strings.js
const o = $('Start').first().json;
const v = $('Verdict').last().json;
return [{ json: {
  shop_id: o.shop_id, order_id: o.id, text: say(o.language, 'video_ready'), video_path: v.video,
  buttons: [{ label: say(o.language, 'approve'), action: 'video_approve', order_id: o.id }, { label: say(o.language, 'change'), action: 'video_change', order_id: o.id }],
} }];
