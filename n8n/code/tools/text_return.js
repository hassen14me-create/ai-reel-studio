const r = $input.first().json;
if (!Array.isArray(r.results)) return [{ json: { ok: false, reason: 'the text check did not answer; try again' } }];
const bad = r.results.filter((x) => !x.ok).map((x) => ({ slot: x.slot, reason: x.reason, limit: x.limit ?? null }));
return [{ json: { ok: bad.length === 0, problems: bad } }];
