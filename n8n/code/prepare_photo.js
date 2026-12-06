// Where the photo goes: render-service/data/media/<shop_id>/<file>
const n = $('Normalise').first().json;
const shop_id = $('Find Shop').first().json.id;
const safe = String(n.photo.unique_id).replace(/[^A-Za-z0-9_-]/g, '');
const ext = /^[a-z0-9]{2,5}$/.test(n.photo.ext) ? n.photo.ext : 'jpg';
const rel = `${shop_id}/${safe}.${ext}`;
return [{ json: { shop_id, rel, abs: `__MEDIA__/${rel}`, file_id: n.photo.file_id } }];
