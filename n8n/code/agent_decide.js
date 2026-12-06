// What to do after the agent's turn. A card that went out is the whole reply; a reply the shop was just sent is not sent twice; no reply at all is an error, never silence.
// A reply that breaks the style rules (a list, several questions, the wrong language, a plural) is asked for again once, when the first turn only read things; after that it
// is tidied and sent. The prompt asks for all this too; this is what makes it certain.
//#include lib/language.js
const retried = $('Retry Input').isExecuted;                         // this is the second pass: the agent has run twice
const runs = (retried ? [0, 1] : [0]).map((run) => $('Agent').all(0, run)[0].json);
const a = runs[runs.length - 1];
const b = $('Build Input').first().json;
const last = $('Last Reply').first().json.text;
const steps = runs.flatMap((r) => (Array.isArray(r.intermediateSteps) ? r.intermediateSteps : []));
const observed = (s) => (typeof s.observation === 'string' ? s.observation : JSON.stringify(s.observation ?? ''));
const cardSent = steps.some((s) => s?.action?.tool === 'show_card' && /"ok"\s*:\s*true/.test(observed(s)));
if (cardSent) return [{ json: { send: false, retry: false, why: 'card' } }];

let text = String(a.output ?? '').trim();
if (!text) throw new Error('the agent gave no reply');

const LIST = /(^|\n)\s*(\d+|[١-٩]+)\s*[.)\-:]\s*\S|(^|\n)\s*[-•*–]\s+\S/;
const count = (re) => (text.match(re) || []).length;
const problems = [];
if (LIST.test(text)) problems.push('a list');
if (count(/[?؟]/g) > 1) problems.push('more than one question');
if (b.reply_language === 'en' ? count(/\p{Script=Latin}/gu) < count(/\p{Script=Arabic}/gu) : count(/\p{Script=Arabic}/gu) < count(/\p{Script=Latin}/gu)) problems.push('the wrong language');
if (/خلّيكم|خليكم/.test(text)) problems.push('a plural');

if (problems.length) {
  const sideEffects = steps.some((s) => ['make_images', 'show_card', 'shop_profile_set'].includes(s?.action?.tool));
  if (runs.length < 2 && !sideEffects) {
    const note = `[note from the system, not from the shop: your last reply was refused because it had ${problems.join(' and ')}. Answer the shop's message again in ${LANGUAGE_NAME[b.reply_language] ?? 'the reply language'}, in one or two plain sentences, with one question at most and no list.]`;
    return [{ json: { send: false, retry: true, why: problems.join(', '), agent_input: `${b.agent_input}\n\n${note}` } }];
  }
  // second time, or the turn already did something: keep what can be said plainly. The lead-in and the first question; a list or the rest is dropped.
  const kept = text.split('\n').filter((l) => !LIST.test(`\n${l}`)).join(' ').trim();
  const first = kept.search(/[?؟]/);
  text = (first >= 0 ? kept.slice(0, first + 1) : kept).trim();
  if (!text) throw new Error(`the agent's reply was refused (${problems.join(', ')}) and nothing usable was left`);
}
text = text.replace(/\s*\bdone\.?$/i, '').trim() || text;          // the word that means "a card was sent", never for the shop

if (last && text === String(last).trim()) return [{ json: { send: false, retry: false, why: 'same as the last reply' } }];
return [{ json: { send: true, retry: false, shop_id: b.shop_id, order_id: b.order_id, text, ...(problems.length ? { tidied: problems.join(', ') } : {}) } }];
