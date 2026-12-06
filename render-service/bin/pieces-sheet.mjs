// Sample sheets of the post pieces, rendered by the service's own renderer (for Hassan to judge the look):
//   node bin/pieces-sheet.mjs --brand <brand.json> --logo <logo source image> --products <dir of cut-out PNGs> --out <dir>
//        [--only fonts,logo,pieces,posts]
// Font candidates that aren't bundled are found through PIECE_FONT_DIRS. Writes fonts.png, logo.png, logo-extracted.png,
// pieces-navy.png, pieces-charcoal.png and post-1..4.png into --out.
import fs from "node:fs";
import fsp from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { readRgba, writeRgbaPng } from "../src/adjust.js";
import { renderDesign } from "../src/design.js";
import { extractLogo, metalStops } from "../src/logo.js";
import { brandOf, metalCss } from "../src/pieces/brand.js";
import { checkPieceLayer, sizesOf } from "../src/pieces/catalog.js";
import { fontFaces, hasFamily } from "../src/pieces/fonts.js";
import { contentBox, layout, maskFromAlpha, sideOf } from "../src/pieces/layout.js";
import { ASSET_DIR, postPage } from "../src/pieces/page.js";
import { drawPiece, METAL_ROOM } from "../src/pieces/render.js";

const arg = (k) => {
  const i = process.argv.indexOf(`--${k}`);
  return i > 0 ? process.argv[i + 1] : null;
};
const OUT = path.resolve(arg("out") ?? "out");
const only = (arg("only") ?? "fonts,logo,pieces,posts").split(",");
await fsp.mkdir(OUT, { recursive: true });
const brandJson = JSON.parse(await fsp.readFile(arg("brand"), "utf8"));

// the logo: extracted from its source (navy background and the corner mark out), cropped
const src = await readRgba(arg("logo"));
const t0 = Date.now();
const ex = extractLogo(src.data, src.width, src.height, { inside: "remove" });
const logoPng = path.join(OUT, "logo-extracted.png");
await writeRgbaPng(ex.rgba, ex.width, ex.height, logoPng, { low: false });
console.log(`logo: ${ex.method}, ${ex.width}x${ex.height}, threshold ${ex.threshold}, background ${JSON.stringify(ex.background)}, removed ${JSON.stringify(ex.removed)} (${Date.now() - t0} ms)`);
console.log(`logo metal stops: ${JSON.stringify(metalStops(ex.rgba, ex.width, ex.height))}`);
const brand = brandOf({ brand: brandJson });
const logoSize = { w: ex.width, h: ex.height };

let n = 0;
const uid = (p) => `${p}${++n}`;
const r1 = (v) => Math.round(v * 10) / 10;
async function render(name, html, canvas, { assets = {}, files = {}, cutouts = {}, families = [] } = {}) {
  const dir = await fsp.mkdtemp(path.join(os.tmpdir(), "sheet-"));
  const r = await renderDesign({ html, canvas: [canvas.w, canvas.h], files, cutouts, assets, fonts: fontFaces([brand.fonts.arabic, brand.fonts.latin, brand.fonts.body, ...families]) }, dir, { renderMs: 60000 });
  await fsp.copyFile(path.join(dir, "design.png"), path.join(OUT, name));
  await fsp.rm(dir, { recursive: true, force: true });
  console.log(`${name}: ${canvas.w}x${canvas.h}, ${r.bytes} bytes, ${r.ms} ms`);
}
const page = (body, bg) => `<html dir="rtl" lang="ar"><head><style>body{position:relative;background:${bg};color:${brand.cream};font-family:'Readex Pro'}.cap{position:absolute;font:500 22px 'Readex Pro';color:#9aa3b2;direction:ltr}</style></head><body>${body}</body></html>`;
const metalText = `background:${metalCss(brand, 90)};-webkit-background-clip:text;background-clip:text;color:transparent;${METAL_ROOM};filter:drop-shadow(0 2px 1px rgba(0,0,0,.6))`;

if (only.includes("fonts")) {
  // the logo's Arabic words next to every candidate, then the Latin candidates for "AL-HILALI" and prices
  const arabic = ["Readex Pro", "Tajawal", "Almarai", "Cairo", "El Messiri", "Noto Kufi Arabic"].filter(hasFamily);
  const rowH = 210;
  const W = 1080;
  const H = 300 + arabic.length * rowH + 330;
  let body = `<div class="cap" style="left:40px;top:24px">the logo (extracted) - its Arabic words in each candidate below</div><img src="logo.png" style="position:absolute;left:40px;top:60px;height:220px"><div style="position:absolute;left:300px;top:60px;width:740px;height:${r1((740 / ex.width) * ex.height * 0.25)}px;overflow:hidden"><img src="logo.png" style="position:absolute;left:0;top:${r1(-(740 / ex.width) * ex.height * 0.58)}px;width:740px"></div>`;
  arabic.forEach((f, i) => {
    const y = 300 + i * rowH;
    const w = f === "Tajawal" || f === "Almarai" ? 800 : 700;
    body += `<div style="position:absolute;left:0;top:${y}px;width:${W}px;height:1px;background:#2a3a52"></div><div class="cap" style="left:40px;top:${y + 12}px">${f} ${w}</div><div dir="rtl" style="position:absolute;right:40px;top:${y + 44}px;font-family:'${f}';font-weight:${w};font-size:84px;line-height:1.1;${metalText}">أزياء الهلالي</div><div dir="rtl" style="position:absolute;left:40px;top:${y + 60}px;font-family:'${f}';font-weight:${w};font-size:34px;line-height:1.5;color:${brand.cream};text-align:left">جديد · خصم <bdi dir="ltr">20</bdi>٪ · آخر قطعة<br>العمر <bdi dir="ltr">1-3</bdi> سنة · <bdi dir="ltr">7,000</bdi> د.ع</div>`;
  });
  const y = 300 + arabic.length * rowH;
  body += `<div style="position:absolute;left:0;top:${y}px;width:${W}px;height:1px;background:#2a3a52"></div><div class="cap" style="left:40px;top:${y + 12}px">Latin and price digits: Cinzel (left) - Readex Pro (right)</div>`;
  body += `<div style="position:absolute;left:40px;top:${y + 52}px;font-family:'Cinzel';font-weight:600;font-size:64px;line-height:1.2;${metalText};direction:ltr">AL-HILALI<br>7,000 · 12,500</div><div style="position:absolute;left:580px;top:${y + 52}px;font-family:'Readex Pro';font-weight:600;font-size:64px;line-height:1.2;${metalText};direction:ltr">AL-HILALI<br>7,000 · 12,500</div>`;
  await render("fonts.png", page(body, brand.navyDeep), { w: W, h: H }, { files: { "logo.png": logoPng }, families: [...arabic, "Cinzel"] });
}

if (only.includes("logo")) {
  // the source (with its corner mark) and the extracted logo on four backgrounds (and a checkerboard: transparency)
  const W = 1080;
  const H = 1350;
  const sw = W - 80;
  const sh = (sw * src.height) / src.width;
  const cell = (x, y, bg, label) => `<div style="position:absolute;left:${x}px;top:${y}px;width:490px;height:${r1((H - sh - 190) / 2)}px;background:${bg};display:flex;align-items:center;justify-content:center"><img src="logo.png" style="max-width:80%;max-height:80%"></div><div class="cap" style="left:${x + 8}px;top:${y + 6}px">${label}</div>`;
  const ch = (H - sh - 190) / 2;
  const top = 80 + sh + 60;
  const checker = "repeating-conic-gradient(#bbb 0% 25%, #eee 0% 50%) 50% / 28px 28px";
  let body = `<div class="cap" style="left:40px;top:28px">the source (the ✦ bottom-right is removed; the navy background goes everywhere, inside the outlines too)</div><img src="a-source${path.extname(arg("logo"))}" style="position:absolute;left:40px;top:80px;width:${sw}px">`;
  body += cell(40, top, brand.navy, "navy") + cell(550, top, brand.charcoal, "charcoal") + cell(40, top + ch + 30, "#f3ead5", "cream") + cell(550, top + ch + 30, checker, "transparent");
  await render("logo.png", page(body, "#11161f"), { w: W, h: H }, { files: { "logo.png": logoPng }, assets: { [`a-source${path.extname(arg("logo"))}`]: arg("logo") } });
}

/** a sheet of every piece at its three smallest sizes (a price: m / l / xl) on one background */
async function piecesSheet(name, bgId) {
  const W = 1080;
  const rows = [
    ["price.tag", [{ value: "7000" }, { value: "12500" }, { value: "٧٥٠٠" }]],
    ["price.plaque", [{ value: "7000" }, { value: "12500" }, { value: "٧٥٠٠" }]],
    ["price.seal", [{ value: "7000" }, { value: "12500" }, { value: "٧٥٠٠" }]],
    ["size.box", [{ label: "العمر", value: "1-3 سنة" }, { label: "المقاسات", value: "S - XL" }, { label: "المقاس", value: "4-6 سنوات" }]],
    ["badge.new", [{ style: "gold" }, { style: "navy" }, { style: "gold" }]],
    ["badge.discount", [{ value: "20", style: "gold" }, { value: "15", style: "navy" }, { value: "٣٠", style: "gold" }]],
    ["badge.last", [{ style: "navy" }, { style: "gold" }, { style: "navy" }]],
    ["badge.custom", [{ text: "تشكيلة الشتاء", style: "gold" }, { text: "متوفر هسه", style: "navy" }, { text: "عرض اليوم", style: "gold" }]],
    ["logo", [{ style: "plain" }, { style: "disc" }, { style: "plain" }]],
  ];
  let y = 70;
  let body = "";
  for (const [piece, variants] of rows) {
    const sizes = sizesOf(piece).slice(0, 3);
    const drawn = variants.map((v, i) => drawPiece(checkPieceLayer({ piece, size: sizes[i], spot: "bottom-right", ...v }), brand, { uid, side: "right", logo: logoSize }));
    body += `<div class="cap" style="left:30px;top:${y - 30}px">${piece} - ${sizes.join(" / ")}</div>`;
    // left to right; a piece that doesn't fit the row starts the next one
    let x = 30;
    let lineH = 0;
    for (const d of drawn) {
      if (x > 30 && x + d.w > W - 30) {
        y += lineH + 30;
        x = 30;
        lineH = 0;
      }
      body += `<div style="position:absolute;left:${r1(x)}px;top:${r1(y)}px;width:${d.w}px;height:${d.h}px">${d.html}</div>`;
      x += d.w + 46;
      lineH = Math.max(lineH, d.h);
    }
    y += lineH + 86;
  }
  // the ribbons: each in the top corner of its own small box, the way it sits in a post's corner
  const ribL = drawPiece(checkPieceLayer({ piece: "badge.new", style: "ribbon", spot: "top-left", size: "m" }), brand, { uid, side: "left" });
  const ribR = drawPiece(checkPieceLayer({ piece: "badge.discount", value: "20", style: "ribbon", spot: "top-right", size: "m" }), brand, { uid, side: "right" });
  body += `<div class="cap" style="left:30px;top:${y - 30}px">badge ribbons (top corners only) - m</div>`;
  const box = (x, d, right) => `<div style="position:absolute;left:${x}px;top:${y}px;width:300px;height:300px;outline:1px dashed #5a6578;overflow:hidden"><div style="position:absolute;${right ? "right" : "left"}:0;top:0;width:${d.w}px;height:${d.h}px">${d.html}</div></div>`;
  body += box(30, ribL, false) + box(380, ribR, true);
  y += 300 + 40;
  const H = y + 20;
  const bg = postPage({ canvas: { w: W, h: H }, background: bgId, pieces: [] }, brand).html.replace(/^.*<body>|<\/body>.*$/g, "");
  body = bg + body;
  await render(name, page(body, brand.navyDeep), { w: W, h: H }, { files: { "logo.png": logoPng }, assets: { "a-linen.jpg": path.join(ASSET_DIR, "linen.jpg") } });
}
if (only.includes("pieces")) {
  await piecesSheet("pieces-navy.png", "bg.navy");
  await piecesSheet("pieces-charcoal.png", "bg.charcoal");
}

if (only.includes("posts")) {
  const products = fs.readdirSync(arg("products")).filter((f) => f.endsWith(".png")).sort().map((f) => path.join(arg("products"), f));
  const samples = [
    { size: [1080, 1350], background: "bg.navy", frame: "frame.thin", product: 0, layers: [{ id: "logo", piece: "logo", spot: "top-right", size: "m" }, { id: "badge", piece: "badge.new", spot: "top-left", size: "m", style: "gold" }, { id: "price", piece: "price.tag", spot: "bottom-right", size: "l", value: "7000" }, { id: "size", piece: "size.box", spot: "bottom-left", size: "m", label: "العمر", value: "1-3 سنة" }] },
    { size: [1080, 1080], background: "bg.charcoal", frame: "frame.corners", product: 1, layers: [{ id: "logo", piece: "logo", spot: "bottom-left", size: "s" }, { id: "badge", piece: "badge.discount", spot: "top-right", size: "m", style: "ribbon", value: "20" }, { id: "price", piece: "price.tag", spot: "bottom-right", size: "m", value: "12500" }] },
    { size: [1080, 1920], background: "bg.navy-spot", frame: "frame.double", product: 2, layers: [{ id: "logo", piece: "logo", spot: "top-center", size: "l" }, { id: "badge", piece: "badge.last", spot: "top-left", size: "m", style: "navy" }, { id: "price", piece: "price.seal", spot: "bottom-right", size: "l", value: "9500" }, { id: "size", piece: "size.box", spot: "bottom-left", size: "l", label: "العمر", value: "4-6 سنوات" }] },
    { size: [1080, 1350], background: "bg.charcoal-gold", frame: null, product: 3, layers: [{ id: "logo", piece: "logo", spot: "top-left", size: "m", style: "disc" }, { id: "badge", piece: "badge.custom", spot: "top-right", size: "m", style: "gold", text: "تشكيلة الشتاء" }, { id: "price", piece: "price.plaque", spot: "bottom-center", size: "l", value: "15000" }] },
  ];
  for (const [i, s] of samples.entries()) {
    const canvas = { w: s.size[0], h: s.size[1] };
    const cut = await readRgba(products[s.product % products.length]);
    const mask = maskFromAlpha(cut.data, cut.width, cut.height);
    const layers = s.layers.map(checkPieceLayer);
    const draw = (l) => drawPiece(l, brand, { uid, side: sideOf(l.spot), logo: logoSize });
    const t1 = Date.now();
    const lay = layout({ canvas, frame: s.frame, layers, draw, mask });
    const pieces = layers.map((l) => {
      const sized = { ...l, size: lay.sizes[l.id] };
      return { layer: sized, drawn: draw(sized), rect: lay.placed[l.id] };
    });
    const p = postPage({ canvas, background: s.background, frame: s.frame, product: { box: lay.product }, pieces }, brand);
    console.log(`post-${i + 1}: layout ${Date.now() - t1} ms, product ${JSON.stringify(lay.product)} (scale ${lay.scale}), content ${JSON.stringify(contentBox(canvas, s.frame))}, shrunk ${JSON.stringify(lay.shrunk)}`);
    await render(`post-${i + 1}.png`, p.html, canvas, { files: { "logo.png": logoPng }, cutouts: { 1: products[s.product % products.length] }, assets: p.assets });
  }
}
