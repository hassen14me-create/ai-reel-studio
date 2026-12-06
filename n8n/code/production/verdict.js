// pass null: the reviewer could not say (no frames, or every call failed). That never holds a video back. A call that failed counts neither way; a group of frames
// that says false fails the video, with the problems of all the groups.
let pass = null;
let problems = [];
if (!$('Frame List').last().json.none && $('Reviewer').isExecuted) {
  const answers = [];
  for (const item of $('Reviewer').all()) {
    try {
      const r = JSON.parse(item.json.choices[0].message.content);
      if (typeof r.pass === 'boolean') answers.push(r);
    } catch (e) { /* this call gave no verdict */ }
  }
  if (answers.length) {
    pass = answers.every((a) => a.pass);
    problems = answers.flatMap((a) => (Array.isArray(a.problems) ? a.problems.map(String) : []));
  }
}
const attempt = $('Render Body').last().json.attempt;
const poll = $('Poll').last().json;
// The workflow has 20 minutes and a render of this dish took 10 (4 of them the director's plan): a second render only starts when the first one was quick enough
// for two to fit, else the video goes out as it is and the review is logged, as for a failed second review.
const RETRY_ONLY_IF_FIRST_TOOK_UNDER_MS = 8 * 60 * 1000;
const elapsed = Date.now() - $('Render Body').last().json.started_at;
return [{ json: { pass, problems, attempt, elapsed_s: Math.round(elapsed / 1000), render_id: poll.id, video: poll.video, warnings: poll.warnings || [], hook: poll.plan?.choices?.used?.hook ?? null,
  retry: pass === false && attempt < 2 && elapsed < RETRY_ONLY_IF_FIRST_TOOK_UNDER_MS } }];
