const j = $input.first().json;
const message = String(j.error?.message ?? j.error ?? j.detail ?? (j.status ? `fal status ${j.status} after ${j.tries} checks` : 'fal call failed')).slice(0, 500);
return [{ json: { message } }];
