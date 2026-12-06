// A shop's brand for post pieces: colours, the metallic gradient, fonts, how prices show. Stored in the shop's profile
// (profile.brand) as data; a shop without one gets DEFAULT_BRAND. Nothing here knows any shop.
import { UserError } from "../template.js";
import { SIZE_LABELS } from "./catalog.js";
import { usable } from "./fonts.js";

export const DEFAULT_BRAND = {
  // backgrounds and plates
  navy: "#16263a",
  navyDeep: "#0b1422",
  navyLight: "#24384f",
  charcoal: "#393d42",
  charcoalDeep: "#24282c",
  charcoalLight: "#50555c",
  // the metal: gradient stops from dark to light, and one flat tone for thin text
  metal: ["#8a6a33", "#ac8a4a", "#d8bf81", "#ecda99", "#f9eba9"],
  metalFlat: "#d8bf81",
  // light text on a dark plate
  cream: "#efe3c4",
  fonts: { arabic: "Readex Pro", arabicWeight: 700, latin: "Readex Pro", latinWeight: 600, body: "Readex Pro" },
  // prices: a currency label after the number ("" for none) and thousands separators when showing (7000 -> 7,000);
  // digits: "as-typed", or "western" (every number in every piece in 0-9, even when typed ٧٥٠٠). Display only: the
  // digits are checked against what Hassan typed
  currency: "",
  thousands: false,
  digits: "as-typed",
  // the size box's defaults when a post names none: its label (العمر / المقاس / المقاسات) and the sizes the shop sells,
  // e.g. "المقاس" and ["S", "M", "L", "XL"] for a clothes shop; both are the shop's own data (Hassan, 2026-10-26)
  sizeLabel: null,
  sizes: [],
};

const HEX = /^#[0-9a-f]{6}$/i;

/** The brand of a profile: its saved brand over the defaults, checked; unknown fonts fall back to Readex Pro. */
export function brandOf(profile) {
  const b = { ...DEFAULT_BRAND, ...(profile?.brand ?? {}), fonts: { ...DEFAULT_BRAND.fonts, ...(profile?.brand?.fonts ?? {}) } };
  for (const k of ["navy", "navyDeep", "navyLight", "charcoal", "charcoalDeep", "charcoalLight", "metalFlat", "cream"]) if (!HEX.test(b[k])) throw new UserError(`brand ${k}: a colour like #16263a`);
  if (!Array.isArray(b.metal) || b.metal.length !== 5 || !b.metal.every((c) => HEX.test(c))) throw new UserError("brand metal: 5 colours, dark to light");
  if (typeof b.currency !== "string" || b.currency.length > 8) throw new UserError("brand currency: a short label such as د.ع, or empty");
  if (!["as-typed", "western"].includes(b.digits)) throw new UserError('brand digits: "as-typed" or "western"');
  if (b.sizeLabel !== null && !SIZE_LABELS.includes(b.sizeLabel)) throw new UserError(`brand sizeLabel: ${SIZE_LABELS.join(" / ")} (or null)`);
  if (!Array.isArray(b.sizes) || b.sizes.length > 8 || !b.sizes.every((s) => typeof s === "string" && /^[A-Za-z0-9٠-٩+.\-]{1,5}$/.test(s))) throw new UserError('brand sizes: up to 8 short sizes like ["S", "M", "L", "XL"]');
  if (b.sizes.join("/").length > 16) throw new UserError("brand sizes: at most 16 characters in all (S/M/L/XL/XXL fits)");
  for (const k of ["arabic", "latin", "body"]) b.fonts[k] = usable(b.fonts[k]);
  return b;
}

/** The shop's size box defaults: { label, value } (either may be null: the post must then name it). */
export const sizeDefaults = (b) => ({ label: b.sizeLabel, value: b.sizes.length ? b.sizes.join("/") : null });

/** CSS for a metallic fill (text with background-clip, or a plate): angle in degrees. */
export const metalCss = (b, angle = 135) => {
  const [d, m1, m2, l1, l2] = b.metal;
  return `linear-gradient(${angle}deg, ${d} 0%, ${m1} 18%, ${l2} 42%, ${m2} 58%, ${m1} 78%, ${l1} 100%)`;
};

/** SVG <linearGradient> of the metal with this id. */
export const metalSvg = (b, id) => {
  const [d, m1, m2, l1, l2] = b.metal;
  return `<linearGradient id="${id}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${d}"/><stop offset=".18" stop-color="${m1}"/><stop offset=".42" stop-color="${l2}"/><stop offset=".58" stop-color="${m2}"/><stop offset=".78" stop-color="${m1}"/><stop offset="1" stop-color="${l1}"/></linearGradient>`;
};

/** Arabic-Indic and Persian digits as 0-9 (their decimal and thousands marks too). */
export const westernDigits = (s) =>
  String(s)
    .replace(/[٠-٩]/g, (d) => d.charCodeAt(0) - 0x660)
    .replace(/[۰-۹]/g, (d) => d.charCodeAt(0) - 0x6f0)
    .replace(/٫/g, ".")
    .replace(/٬/g, ",");
/** Any text of a piece as shown: with the brand's "western" digits, every number in 0-9. */
export const showDigits = (s, b) => (b.digits === "western" ? westernDigits(s) : String(s));

/**
 * A price as shown, then the currency label. "western" digits: 0-9, grouped with commas when the brand wants
 * separators (٧٥٠٠, 7500 and ٧٬٥٠٠ all show 7,500). "as-typed": the digits as typed, grouped in their own script
 * (7000 -> 7,000; ٧٠٠٠ -> ٧٬٠٠٠). A number with a decimal point or anything but digits is shown as it is.
 */
export function showPrice(value, b) {
  const v = String(value).trim();
  const group = (run, sep) => run.replace(/\B(?=(\d{3})+(?!\d))/g, sep);
  let shown = showDigits(v, b);
  if (b.digits === "western") {
    const plain = shown.replace(/,(?=\d{3}(\D|$))/g, "");
    if (b.thousands && /^[0-9]{4,}$/.test(plain)) shown = group(plain, ",");
  } else if (b.thousands) {
    if (/^[0-9]{4,}$/.test(v)) shown = group(v, ",");
    else if (/^[٠-٩]{4,}$/.test(v)) {
      const ascii = v.replace(/[٠-٩]/g, (d) => d.charCodeAt(0) - 0x660);
      shown = group(ascii, "٬").replace(/[0-9]/g, (d) => "٠١٢٣٤٥٦٧٨٩"[d]);
    }
  }
  return { number: shown, currency: b.currency };
}
