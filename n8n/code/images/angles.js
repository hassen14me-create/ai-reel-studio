// Extra angles, only when the shop sent one photo and its scene was made: both the original and the scene image are references, so the food and the background both stay.
const SIDE = 'Show this exact same dish on the same table from a different camera angle: the camera has moved about 45 degrees to the left around the plate, at the same height. Same food, same pieces, same toppings, same plate, same lighting and background. The whole plate fully inside the frame. No new objects, no people. Vertical 9:16, photorealistic.';
const TOP = 'Show this exact same dish on the same table from directly above, a top-down view. Same food, same pieces, same toppings, same plate, same lighting and background. The whole plate fully inside the frame, centered in the lower half, empty space above it. No new objects, no people. Vertical 9:16, photorealistic.';
const jobs = $('Plan').all().map((i) => i.json);
const sorted = $('Sort').first().json;
if (jobs.length !== 1 || sorted.ok.length !== 1 || !sorted.ok[0].url) return [{ json: { skip: true } }];
const m = jobs[0];
const short = String(m.order_id).slice(0, 8);
return [['side', SIDE], ['top', TOP]].map(([angle, prompt]) => ({ json: {
  ...m, step: 'images.angle', kind: 'angle', angle, prompt, refs: [{ path: m.source_path }, { url: sorted.ok[0].url }], out: `${m.shop_id}/angle-${short}-g${m.generation}-${angle}.jpg`,
} }));
