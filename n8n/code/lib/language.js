// The language of a text, when it shows one: Arabic letters, or at least two Latin words. "ok", a number or an emoji say nothing.
function detectLanguage(text) {
  const t = String(text ?? '');
  if (/\p{Script=Arabic}/u.test(t)) return 'ar';
  if ((t.match(/\p{Script=Latin}{2,}/gu) || []).length >= 2) return 'en';
  return null;
}
// The language a reply is written in: that of the shop's latest words. When this message has none (a photo, a button), the one the shop mostly wrote in
// over its last messages, and Arabic when they are even or there is nothing yet. Arabic is Iraqi unless the shop is on file as another dialect.
function replyLanguage(currentText, recentTexts, onFile) {
  let language = detectLanguage(currentText);
  if (!language) {
    const votes = recentTexts.map(detectLanguage).filter(Boolean);
    const english = votes.filter((v) => v === 'en').length;
    language = english > votes.length - english ? 'en' : 'ar';
  }
  if (language === 'en') return 'en';
  return onFile === 'ar' ? 'ar' : 'ar-iq';
}
const LANGUAGE_NAME = { 'ar-iq': 'Iraqi Arabic (the Iraqi dialect)', ar: 'Arabic (not the Iraqi dialect)', en: 'English' };
