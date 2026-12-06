// The backup look for a photo fal could not do: the dish cut out, on a background drawn by code. A photo whose cut-out is not clean gets none.
const jobs = $('Split Failed').all().map((i) => i.json);
const rows = $input.all().map((it, i) => {
  const rel = it.json?.ok ? it.json?.backup?.rel : null;
  return rel ? { shop_id: jobs[i].shop_id, order_id: jobs[i].order_id, path: rel, generation: jobs[i].generation, source_photo_id: jobs[i].source_photo_id } : null;
}).filter(Boolean);
return [{ json: { rows_json: JSON.stringify(rows) } }];
