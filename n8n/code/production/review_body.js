// The reviewer's questions about the key frames. The vision model takes at most 3 pictures a call (a call with 4 got HTTP 400 "Too many images provided. This model
// supports up to 3 images"), so the frames go in groups of two: one request per group, and Verdict puts the answers together.
const QUESTIONS = 'Check only three things. 1) Text: is every piece of on-screen text readable, not cut off and not covered? 2) Framing: is anything important (the dish, the text) cut off by the frame? 3) Food: does the food look natural, not melted, warped or distorted? Answer with JSON only: {"pass": true or false, "problems": ["short reason", ...]}. Pass unless there is a clear problem.';
const frames = $input.all().map((i) => `data:image/jpeg;base64,${i.json.b64}`);
const PER_CALL = 2;
const groups = [];
for (let i = 0; i < frames.length; i += PER_CALL) groups.push(frames.slice(i, i + PER_CALL));
return groups.map((group, g) => {
  const from = g * PER_CALL + 1;
  const intro = `These are ${group.length === 1 ? 'frame' : 'frames'} ${group.length === 1 ? from : `${from} to ${from + group.length - 1}`} of ${frames.length}, in order, from a vertical promo video for a food shop.`;
  return { json: { body: {
    model: 'qwen/qwen3.8-27b', temperature: 0, max_tokens: 400, reasoning_effort: 'none', response_format: { type: 'json_object' },
    messages: [{ role: 'user', content: [{ type: 'text', text: `${intro} ${QUESTIONS}` }, ...group.map((url) => ({ type: 'image_url', image_url: { url } }))] }],
  } } };
});
