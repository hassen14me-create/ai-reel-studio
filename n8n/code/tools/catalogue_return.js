const fresh = $('Compact').isExecuted ? $('Compact').first().json : $('Cached').first().json.value;
return [{ json: { ok: true, catalogue: fresh } }];
