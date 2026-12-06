// One job per photo for the main scene, on a scene different from this shop's last video (and from this order's last try).
const o = $input.first().json;
const SCENES = ['a dark wooden table under warm restaurant light, softly blurred behind', 'a white marble counter in bright clean daylight', 'a dark stone surface with dramatic moody light'];
const MAIN = 'Keep the plate and all the food exactly the same. Keep the original camera angle. Replace the whole background with [SCENE]. Add a soft natural shadow under the plate. Remove every other object: no cutlery, no napkin, no glass, no herbs, no props. The whole plate fully inside the frame with margin on all sides. Vertical 9:16, plate in the lower half, empty space above it. Photorealistic.';
const free = SCENES.filter((s) => s !== o.last_scene && s !== o.current_scene);
const pool = free.length ? free : SCENES.filter((s) => s !== o.last_scene);
const scene = pool[Math.floor(Math.random() * pool.length)];
const PACKS = ['home', 'grill', 'sweets'];
const photos = Array.isArray(o.photos) ? o.photos : [];
const short = String(o.order_id).slice(0, 8);
return photos.map((p, i) => {
  const category = p.check?.vision?.category;
  return { json: {
    order_id: o.order_id, shop_id: o.shop_id, generation: o.generation, scene, step: 'images.scene', kind: 'scene', angle: null, source_photo_id: p.id, source_path: p.path,
    pack: o.pack || (PACKS.includes(category) ? category : 'home'), prompt: MAIN.replace('[SCENE]', scene), refs: [{ path: p.path }], out: `${o.shop_id}/scene-${short}-g${o.generation}-${i + 1}.jpg`,
  } };
});
