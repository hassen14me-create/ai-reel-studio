const all = $input.all().map((i) => i.json);
return [{ json: { ok: all.filter((j) => j.ok), failed: all.filter((j) => !j.ok) } }];
