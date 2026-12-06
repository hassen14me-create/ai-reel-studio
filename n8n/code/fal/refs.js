// Local files are not public, so they go to fal as data URIs. URLs (a scene image fal made) go as they are.
const j = $('In').first().json;
return j.refs.filter((r) => r.path).map((r) => ({ json: { abs: `__MEDIA__/${r.path}` } }));
