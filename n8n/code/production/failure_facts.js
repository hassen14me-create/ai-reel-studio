const j = $input.first().json;
return [{ json: { render_id: j.id ?? null, reason: JSON.stringify(j.refusal ?? j.error ?? j).slice(0, 600) } }];
