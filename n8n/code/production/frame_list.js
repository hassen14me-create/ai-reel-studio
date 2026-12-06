const frames = $('Poll').last().json.key_frames || [];
return frames.length ? frames.map((p) => ({ json: { path: String(p).replace(/\\/g, '/') } })) : [{ json: { none: true } }];
