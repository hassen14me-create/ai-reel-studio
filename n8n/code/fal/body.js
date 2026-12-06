// 1088 x 1920, not 1080: the model makes sizes in steps of 16, so it answered a request for 1080 with 1072 px, and the video engine's zoom needs 1080 or more
// (a picture 1072 wide was refused: "zoom: 1.0-1.44 for this photo"). 1088 is the smallest width of 1080 or more the model can make; the height is 1920.
const j = $('In').first().json;
const data = $input.all().map((i) => `data:image/jpeg;base64,${i.json.b64}`);
let n = 0;
const image_urls = j.refs.map((r) => (r.path ? data[n++] : r.url));
return [{ json: { body: { prompt: j.prompt, image_urls, image_size: { width: 1088, height: 1920 }, num_images: 1, output_format: 'jpeg', enable_prompt_expansion: false } } }];
