const j = $input.first().json;
const x = j.execution || {};
const e = x.error ?? j.trigger?.error ?? {};
// n8n's message is often general ("Bad request"); the description is the service's own reason ("chat not found")
const message = [e.message ?? 'unknown error', e.description].filter(Boolean).join(': ');
return [{ json: {
  workflow: j.workflow?.name ?? 'unknown', execution_id: String(x.id ?? ''), node: x.lastNodeExecuted ?? x.error?.node?.name ?? null,
  message: message.slice(0, 800),
} }];
