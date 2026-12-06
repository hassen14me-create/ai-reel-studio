// Test helper: render one design through POST /design and return its PNG. A failure throws with the real HTTP status and
// the service's error message; nothing is ever passed on as if it were an image.
// `call(method, path, body)` is the caller's request function and answers { status, body } (body: parsed JSON, or a Buffer).
const PNG_SIGNATURE = Buffer.from([0x89, 0x50, 0x4e, 0x47]);

const errorText = (r) => (Buffer.isBuffer(r.body) ? `a ${r.body.length}-byte body, not an error message` : (r.body?.error ?? JSON.stringify(r.body)));

export async function drawPng(call, body) {
  const made = await call("POST", "/design", body);
  if (made.status !== 201 || !made.body?.designId) throw new Error(`draw: POST /design -> HTTP ${made.status}: ${errorText(made)}`);
  const path = `/design/${made.body.designId}/image`;
  const image = await call("GET", path);
  if (image.status !== 200) throw new Error(`draw: GET ${path} -> HTTP ${image.status}: ${errorText(image)}`);
  if (!Buffer.isBuffer(image.body) || !image.body.subarray(0, 4).equals(PNG_SIGNATURE)) throw new Error(`draw: GET ${path} -> HTTP 200 but the body is not a PNG`);
  return image.body;
}
