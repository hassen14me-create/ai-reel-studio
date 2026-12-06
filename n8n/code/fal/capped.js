// The shop's daily limit of image calls is used (RS Reserve said no): nothing was sent to fal. RS Images treats it like a failed image, which has a free backup look.
const r = $('Reserve').first().json;
return [{ json: { ...$('In').first().json, ok: false, capped: true, reason: `daily limit of image calls reached (${r.used} of ${r.cap})` } }];
