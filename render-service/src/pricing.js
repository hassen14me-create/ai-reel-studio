// Prices, USD. The queue API reports no money, so cost = seconds x these prices. fal models go in as "fal:<model id>"
// once the model's own fal page is checked.
import { UserError } from "./template.js";

export const PRICES = {
  // fal.ai/models/minimax/h3-max/reference-to-video (checked 2026-10-14): billed on the requested
  // duration; 4,096 reference tokens included per request, then $0.02 per 1,000 (prorated)
  "fal:minimax/h3-max/reference-to-video": { perSecond: { "480P": 0.05, "768P": 0.08, "1080P": 0.16 }, refTokensIncluded: 4096, perThousandRefTokens: 0.02 },
};

// fal H3 reference tokens per image, by aspect ratio (independent of resolution)
const REF_TOKENS = [
  [1, 1024],
  [4 / 3, 1376],
  [16 / 9, 1824],
  [5 / 2, 2560],
];

/** Reference tokens one image uses. Between listed ratios the larger count is taken (never under-counts). */
export function referenceTokens(width, height) {
  const r = Math.max(width, height) / Math.min(width, height);
  if (r > 2.5 + 1e-6) throw new UserError(`reference image ${width}x${height} is outside the 2:5-5:2 range fal accepts`);
  return REF_TOKENS.find(([ratio]) => r <= ratio + 0.01)[1];
}
