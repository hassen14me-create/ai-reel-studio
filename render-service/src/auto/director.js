// The director's JSON (written by the Groq director from the client's photos and note) and its validation.
// director/director-prompt.md shows the model this exact shape; test/unit/director.test.mjs checks that the
// prompt's example passes validateDirector(), so the prompt and the API can't drift apart.
import { UserError } from "../template.js";
import { fillPrompt } from "../prompt.js";

export const STYLES = [
  "shoes", "restaurant-food", "fish-seafood", "cafe-drinks", "sweets-bakery", "grocery-dairy", "kids-baby", "clothing-women", "clothing-men",
  "perfume", "cosmetics-skincare", "jewellery-gold", "watches-accessories", "phones-electronics", "home-goods", "flowers-gifts", "wedding",
  "car-accessories", "gym-supplements", "real-shop", "modern", "minimal", "luxury", "mens", "girly", "family", "traditional", "street", "fresh-daylight",
];
export const LIMITS = { photos: 3, seconds: [5, 15], reelSeconds: [12, 20], defaultReelSeconds: 16, promptChars: [200, 4000], word: 20, offer: 32, title: 32, cta: 32, contact: 40 };

const FIELDS = ["product", "styles", "mode", "image_order", "images", "seconds", "prompt", "expected_shots", "reel_seconds", "words", "offer", "endcard", "accent", "risks", "notes"];
const plain = (s) => typeof s === "string" && !/[<>{}]/.test(s);

/**
 * Validate the director JSON for `photoCount` photos. Returns the normalised director
 * { product, styles, mode, imageOrder (0-based), images, seconds, prompt, filledPrompt, promptHash, expectedShots,
 *   reelSeconds, words, offer, endcard, accent, risks }. Throws UserError with every problem found.
 */
export function validateDirector(d, photoCount) {
  const p = [];
  if (!d || typeof d !== "object" || Array.isArray(d)) throw new UserError("director must be a JSON object");
  for (const k of Object.keys(d)) if (!FIELDS.includes(k)) p.push(`unknown field "${k}"`);
  const product = typeof d.product === "string" ? d.product.normalize("NFC").replace(/\s+/g, " ").trim() : "";
  if (product.length < 2 || product.length > 80 || /[<>{}[\]]/.test(product)) p.push("product: 2-80 characters of plain text");
  const styles = Array.isArray(d.styles) ? d.styles : [];
  if (styles.length < 1 || styles.length > 2 || styles.some((s) => !STYLES.includes(s))) p.push(`styles: 1-2 of ${STYLES.join(", ")}`);
  if (!["reference", "first-frame"].includes(d.mode)) p.push('mode: "reference" or "first-frame"');
  const order = Array.isArray(d.image_order) ? d.image_order : [];
  if (!order.length || order.length > Math.min(photoCount, LIMITS.photos) || order.some((n) => !Number.isInteger(n) || n < 1 || n > photoCount) || new Set(order).size !== order.length) {
    p.push(`image_order: 1-${Math.min(photoCount, LIMITS.photos)} different photo numbers between 1 and ${photoCount}`);
  }
  if (d.mode === "first-frame" && order.length !== 1) p.push("first-frame mode takes exactly one photo in image_order");
  const seconds = d.seconds ?? 10;
  if (!Number.isInteger(seconds) || seconds < LIMITS.seconds[0] || seconds > LIMITS.seconds[1]) p.push(`seconds: a whole number ${LIMITS.seconds[0]}-${LIMITS.seconds[1]}`);
  const reelSeconds = d.reel_seconds ?? LIMITS.defaultReelSeconds;
  if (!Number.isInteger(reelSeconds) || reelSeconds < LIMITS.reelSeconds[0] || reelSeconds > LIMITS.reelSeconds[1]) p.push(`reel_seconds: a whole number ${LIMITS.reelSeconds[0]}-${LIMITS.reelSeconds[1]}`);
  let filled = null;
  if (typeof d.prompt !== "string" || d.prompt.length < LIMITS.promptChars[0] || d.prompt.length > LIMITS.promptChars[1]) p.push(`prompt: ${LIMITS.promptChars[0]}-${LIMITS.promptChars[1]} characters`);
  else {
    if (d.mode === "reference" && !/\bImage 1\b/.test(d.prompt)) p.push('prompt must describe the photos as "Image 1", "Image 2" ...');
    for (let k = order.length + 1; k <= 9; k++) if (new RegExp(`\\bImage ${k}\\b`).test(d.prompt)) p.push(`prompt mentions Image ${k} but image_order has ${order.length} photo(s)`);
    try {
      filled = fillPrompt(d.prompt, { product, seconds });
    } catch (e) {
      p.push(`prompt: ${e.message}`);
    }
  }
  const words = Array.isArray(d.words) ? d.words.map((w) => (typeof w === "string" ? w.trim() : w)) : [];
  if (words.length < 1 || words.length > 3 || words.some((w) => !plain(w) || !w || [...w].length > LIMITS.word)) p.push(`words: 1-3 short texts, each at most ${LIMITS.word} characters`);
  const offer = d.offer === undefined || d.offer === null || d.offer === "" ? null : d.offer;
  if (offer !== null && (!plain(offer) || [...offer.trim()].length > LIMITS.offer)) p.push(`offer: null or at most ${LIMITS.offer} characters`);
  const e = d.endcard ?? {};
  if (typeof e !== "object" || Array.isArray(e)) p.push("endcard must be an object");
  const title = typeof e.title === "string" ? e.title.trim() : "";
  if (!title || !plain(title) || [...title].length > LIMITS.title || title.split(/\s+/).length > 3) p.push(`endcard.title: 1-3 words, at most ${LIMITS.title} characters`);
  const cta = typeof e.cta === "string" ? e.cta.trim() : "";
  if (!cta || !plain(cta) || [...cta].length > LIMITS.cta) p.push(`endcard.cta: at most ${LIMITS.cta} characters`);
  const contact = e.contact === undefined || e.contact === null || e.contact === "" ? null : e.contact;
  if (contact !== null && (!plain(contact) || [...contact.trim()].length > LIMITS.contact)) p.push(`endcard.contact: null or at most ${LIMITS.contact} characters`);
  if (d.accent !== undefined && d.accent !== null && !/^#[0-9a-fA-F]{6}$/.test(d.accent)) p.push("accent: null or #rrggbb");
  if (d.expected_shots !== undefined && !(Number.isInteger(d.expected_shots) && d.expected_shots >= 1 && d.expected_shots <= 6)) p.push("expected_shots: 1-6");
  if (p.length) throw new UserError(`director JSON: ${p.join("; ")}`);
  return {
    product,
    styles,
    mode: d.mode,
    imageOrder: order.map((n) => n - 1),
    images: Array.isArray(d.images) ? d.images.slice(0, 3) : [],
    seconds,
    prompt: d.prompt,
    filledPrompt: filled.text,
    promptHash: filled.hash,
    expectedShots: d.expected_shots ?? null,
    reelSeconds,
    words: words.slice(0, 3),
    offer: offer?.trim() ?? null,
    endcard: { title, cta, contact: contact?.trim() ?? null },
    accent: d.accent ? d.accent.toLowerCase() : null,
    risks: Array.isArray(d.risks) ? d.risks.slice(0, 8).map(String) : [],
  };
}
