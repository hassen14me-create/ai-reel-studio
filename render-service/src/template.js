// Shared by the whole service: UserError (a problem the caller can fix; `ar` is the same in Iraqi Arabic when Hassan
// may see it) and the accent shades of the editor's end card. The Stage 1 template loader that used to live here went
// with templates/product-reel-v1.

export class UserError extends Error {
  /** msg for the agent and the logs; ar, when Hassan may see it, the same in Iraqi Arabic (bot messages are Arabic only) */
  constructor(msg, { ar } = {}) {
    super(msg);
    this.userError = true;
    if (ar) this.ar = ar;
  }
}

function hexToHsl(hex) {
  const n = parseInt(hex.slice(1), 16);
  const r = ((n >> 16) & 255) / 255;
  const g = ((n >> 8) & 255) / 255;
  const b = (n & 255) / 255;
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const l = (max + min) / 2;
  let h = 0;
  let s = 0;
  if (max !== min) {
    const d = max - min;
    s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
    h = max === r ? (g - b) / d + (g < b ? 6 : 0) : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
    h *= 60;
  }
  return [h, s, l];
}

function hslToHex(h, s, l) {
  h = ((h % 360) + 360) % 360;
  s = Math.min(1, Math.max(0, s));
  l = Math.min(1, Math.max(0, l));
  const c = (1 - Math.abs(2 * l - 1)) * s;
  const x = c * (1 - Math.abs(((h / 60) % 2) - 1));
  const m = l - c / 2;
  const [r, g, b] = h < 60 ? [c, x, 0] : h < 120 ? [x, c, 0] : h < 180 ? [0, c, x] : h < 240 ? [0, x, c] : h < 300 ? [x, 0, c] : [c, 0, x];
  return "#" + [r, g, b].map((v) => Math.round((v + m) * 255).toString(16).padStart(2, "0")).join("");
}

/** Light/dark/text shades for the metallic end-card gradient. The default gold keeps the reference's exact values. */
export function deriveAccent(accent) {
  const a = accent.toLowerCase();
  if (a === "#c9a35b") return { accent: a, accentHi: "#f1dca4", accentLo: "#8a652a", accentText: "#e3c27a" };
  // Offsets measured from the reference gold ramp (#c9a35b -> hi #f1dca4, lo #8a652a, text #e3c27a).
  const [h, s, l] = hexToHsl(a);
  return {
    accent: a,
    accentHi: hslToHex(h + 4.2, s * 1.48, l + 0.221),
    accentLo: hslToHex(h - 2.5, s * 1.06, l - 0.22),
    accentText: hslToHex(h + 1.6, s * 1.28, l + 0.111),
  };
}
