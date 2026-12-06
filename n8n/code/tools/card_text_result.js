const c = $('Card Check').first().json;
const r = $input.first().json;
if (!Array.isArray(r.results)) return [{ json: { ok: false, reason: 'the text check did not answer; try again' } }];
const bad = r.results.filter((x) => !x.ok);
if (bad.length) return [{ json: { ok: false, reason: `card not sent: ${bad.map((x) => `${x.slot}: ${x.reason}`).join('; ')}` } }];
return [{ json: c }];
