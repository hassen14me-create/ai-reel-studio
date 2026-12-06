// The piece catalogue: everything a post can be built from. The agent picks pieces by id, a named spot and a size; the
// code draws and places them. Arabic names are what the skills and Hassan's words use.
import { UserError } from "../template.js";

// right and left as Hassan sees the picture
export const SPOTS = ["top-right", "top-left", "top-center", "middle-right", "middle-left", "bottom-right", "bottom-left", "bottom-center"];
export const CORNER_SPOTS = ["top-right", "top-left", "bottom-right", "bottom-left"];
export const SIZE_STEPS = ["s", "m", "l", "xl"];
export const SCALE = { s: 0.8, m: 1, l: 1.25, xl: 1.55 };
export const SIZE_LABELS = ["العمر", "المقاس", "المقاسات"];

// shrink order when space runs out: the highest first (a badge gives way before the price)
const PRIORITY = { badge: 4, size: 3, logo: 2, price: 1 };

export const CATALOG = {
  "price.tag": { kind: "price", ar: "تاگ السعر المعلق (كحلي بإطار ذهبي وخيط)", fields: ["value"], spots: SPOTS },
  "price.plaque": { kind: "price", ar: "لوحة السعر المستطيلة", fields: ["value"], spots: SPOTS },
  "price.seal": { kind: "price", ar: "ختم السعر الدائري", fields: ["value"], spots: SPOTS },
  "size.box": { kind: "size", ar: "مربع المقاس أو العمر", fields: ["label", "value"], spots: SPOTS },
  "badge.new": { kind: "badge", ar: "جديد", text: "جديد", styles: ["gold", "navy", "ribbon"], spots: SPOTS },
  "badge.discount": { kind: "badge", ar: "خصم X٪", fields: ["value"], styles: ["gold", "navy", "ribbon"], spots: SPOTS },
  "badge.last": { kind: "badge", ar: "آخر قطعة", text: "آخر قطعة", styles: ["gold", "navy", "ribbon"], spots: SPOTS },
  "badge.custom": { kind: "badge", ar: "نص خاص قصير", fields: ["text"], styles: ["gold", "navy", "ribbon"], spots: SPOTS },
  logo: { kind: "logo", ar: "شعار المحل", styles: ["plain", "disc"], spots: [...CORNER_SPOTS, "top-center", "bottom-center"] },
  "frame.thin": { kind: "frame", ar: "إطار ذهبي رفيع" },
  "frame.double": { kind: "frame", ar: "إطار ذهبي مزدوج" },
  "frame.corners": { kind: "frame", ar: "زوايا ذهبية" },
  "bg.navy": { kind: "background", ar: "خلفية كحلي بملمس قماش" },
  "bg.charcoal": { kind: "background", ar: "خلفية فحمي بملمس قماش" },
  "bg.navy-spot": { kind: "background", ar: "خلفية كحلي بضوء خلف المنتج" },
  "bg.charcoal-gold": { kind: "background", ar: "خلفية فحمي بخطوط ذهبية" },
};

export const priorityOf = (id) => PRIORITY[CATALOG[id]?.kind] ?? 9;
// a price is never smaller than m (Hassan, 2026-10-24): the agent can't ask for s, and crowding never shrinks it below m
const MIN_SIZE = { price: "m" };
/** the sizes a piece may have */
export const sizesOf = (id) => SIZE_STEPS.slice(SIZE_STEPS.indexOf(MIN_SIZE[CATALOG[id]?.kind] ?? "s"));
const RIBBON_SPOTS = ["top-right", "top-left"];

/** A piece layer as the agent sends it, checked: {id, piece, spot, size, style?, value?, label?, text?}. */
export function checkPieceLayer(l) {
  const c = CATALOG[l?.piece];
  if (!c || ["frame", "background"].includes(c.kind)) throw new UserError(`piece "${l?.piece}": one of ${Object.keys(CATALOG).filter((k) => !["frame", "background"].includes(CATALOG[k].kind)).join(", ")}`);
  const size = l.size ?? "m";
  if (!sizesOf(l.piece).includes(size)) throw new UserError(`${l.piece}: size ${sizesOf(l.piece).join(", ")}`);
  const style = l.style ?? c.styles?.[0];
  if (c.styles && !c.styles.includes(style)) throw new UserError(`${l.piece}: style ${c.styles.join(", ")}`);
  const spots = style === "ribbon" ? RIBBON_SPOTS : c.spots;
  const spot = l.spot ?? spots[0];
  if (!spots.includes(spot)) throw new UserError(`${l.piece}${style === "ribbon" ? " (ribbon)" : ""}: spot ${spots.join(", ")}`);
  const out = { id: l.id ?? c.kind, piece: l.piece, spot, size, ...(style ? { style } : {}) };
  for (const f of c.fields ?? []) {
    const v = String(l[f] ?? "").replace(/\s+/g, " ").trim();
    if (f === "label") {
      if (!SIZE_LABELS.includes(v)) throw new UserError(`${l.piece}: label ${SIZE_LABELS.join(" / ")}`);
    } else if (!v) throw new UserError(`${l.piece}: ${f} is missing`);
    if (f === "text" && v.length > 18) throw new UserError(`${l.piece}: at most 18 characters`);
    if (f === "value" && v.length > 16) throw new UserError(`${l.piece}: the value is too long`);
    out[f] = v;
  }
  return out;
}
