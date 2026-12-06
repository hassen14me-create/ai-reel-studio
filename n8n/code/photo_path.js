// The photo as stored: the upright, right-sized copy when /photos/fit made one, else the file as it came.
const p = $('Prepare Photo').first().json;
const fit = $input.first().json;
return [{ json: { rel: fit.rel || p.rel } }];
