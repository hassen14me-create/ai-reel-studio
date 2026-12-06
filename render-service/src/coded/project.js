// A coded video's input -> a renderable HyperFrames project: prepare the product (and logo) image, lay the texts out inside
// the safe zone, build the timeline, write index.html (one root composition, one GSAP timeline), the fonts, the two sound
// effects and the music bed. The motion is the whole point, so every element is drawn by CSS and moved by GSAP; nothing is
// generated. Fonts, GSAP and sound effects come from templates/blocks-v1, so a render never needs the network.
import fsp from "node:fs/promises";
import path from "node:path";
import { ffmpeg, probe } from "../media.js";
import { readRgba } from "../adjust.js";
import { UserError, deriveAccent } from "../template.js";
import { buildMusic } from "../edit/music.js";
import { BLOCKS_DIR, DEFAULT_MUSIC } from "../edit/project.js";
import { CODED, WHATSAPP_LABEL, buildCodedTimeline, checkCodedInput, layoutCoded } from "./timeline.js";

const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/'/g, "&#39;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const n3 = (x) => +Number(x).toFixed(3);
const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)).join(",");

/**
 * The box of the pixels that are not (nearly) transparent: { x, y, w, h }. A cut-out PNG keeps a margin around the product
 * (a 1129x874 file held a 966x627 shoe, 220 px of nothing under the sole), so the layout must use this box, not the file's
 * size: otherwise the product floats above its own shadow. An image with no transparency is its whole self.
 */
export async function alphaBounds(file, { threshold = 8 } = {}) {
  const { data, width, height } = await readRgba(file);
  let x0 = width, y0 = height, x1 = -1, y1 = -1;
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      if (data[(y * width + x) * 4 + 3] < threshold) continue;
      if (x < x0) x0 = x;
      if (x > x1) x1 = x;
      if (y < y0) y0 = y;
      if (y > y1) y1 = y;
    }
  }
  if (x1 < 0) throw new UserError("the image is empty (fully transparent)");
  return { x: x0, y: y0, w: x1 - x0 + 1, h: y1 - y0 + 1, fullWidth: width, fullHeight: height };
}

/** An image (PNG with alpha) trimmed to its pixels and copied into the project, at most `max` px on its long side. Returns { width, height }. */
export async function prepareImage(src, out, max) {
  const b = await alphaBounds(src);
  const crop = b.w === b.fullWidth && b.h === b.fullHeight ? "" : `crop=${b.w}:${b.h}:${b.x}:${b.y},`;
  await ffmpeg(["-i", src, "-vf", `${crop}scale='min(${max},iw)':'min(${max},ih)':force_original_aspect_ratio=decrease:flags=lanczos,format=rgba`, "-frames:v", "1", out]);
  const { video } = await probe(out);
  return { width: video.width, height: video.height };
}

/**
 * input: { lines, shop, whatsapp, length?, accent? } (see checkCodedInput); files: { product: png, logo?: png, music?: file }.
 * Returns { projectDir, varsFile, timeline, music }. Throws a UserError for an input that cannot be laid out safely.
 */
export async function buildCodedProject(input, files, workDir, { name = "coded-video", log = () => {} } = {}) {
  const inp = checkCodedInput(input);
  const projectDir = path.join(workDir, "project");
  await fsp.rm(projectDir, { recursive: true, force: true });
  for (const d of ["assets/audio", "assets/sfx", "assets/fonts"]) await fsp.mkdir(path.join(projectDir, d), { recursive: true });

  const product = await prepareImage(files.product, path.join(projectDir, "assets", "product.png"), 1400);
  const logo = files.logo ? await prepareImage(files.logo, path.join(projectDir, "assets", "logo.png"), 800) : null;
  const laid = layoutCoded(BLOCKS_DIR, inp, { product, logo });
  const tl = buildCodedTimeline(inp, laid);
  for (const w of tl.warnings) log(`warning: ${w}`);

  const music = await buildMusic(files.music ?? DEFAULT_MUSIC, path.join(projectDir, "assets", "audio", "music.wav"), { length: tl.length, bpm: CODED.bpm });
  for (const f of ["Amiri-Bold.ttf", "ReadexPro-VF.ttf"]) await fsp.copyFile(path.join(BLOCKS_DIR, "assets", "fonts", f), path.join(projectDir, "assets", "fonts", f));
  for (const f of new Set(tl.sfx.map((s) => s.file))) await fsp.copyFile(path.join(BLOCKS_DIR, "assets", "sfx", f), path.join(projectDir, "assets", "sfx", f));
  await fsp.copyFile(path.join(BLOCKS_DIR, "assets", "gsap.min.js"), path.join(projectDir, "assets", "gsap.min.js"));

  await fsp.writeFile(path.join(projectDir, "index.html"), buildCodedIndexHtml(tl, { hasLogo: Boolean(logo) }));
  await fsp.writeFile(path.join(projectDir, "hyperframes.json"), JSON.stringify({ name }, null, 2));
  const varsFile = path.join(workDir, "variables.json");
  await fsp.writeFile(varsFile, JSON.stringify({ accent: tl.accent }, null, 2));
  return { projectDir, varsFile, timeline: tl, music };
}

/** The page: tl is buildCodedTimeline's result. Pure (no files), so it can be tested. */
export function buildCodedIndexHtml(tl, { hasLogo }) {
  const { t, layout: lay } = tl;
  const L = tl.length;
  const E = t.end;
  const sh = deriveAccent(tl.accent);
  const RGB = rgb(tl.accent);
  const HI = rgb(sh.accentHi);
  let hf = 0;
  const id = () => `hf-c${(hf++).toString(36)}`;
  const P = lay.product;
  const end = lay.end;
  const bob = Math.max(1, Math.floor((t.productOut - 2.9) / 1.5)); // 1.5 s float segments between the landing and the exit

  const css = `
      * { margin: 0; padding: 0; box-sizing: border-box; }
      html, body { margin: 0; width: 1080px; height: 1920px; overflow: hidden; background: #06050a; }
      @font-face { font-family: "Amiri"; src: url("assets/fonts/Amiri-Bold.ttf") format("truetype"); font-weight: 700; font-style: normal; }
      @font-face { font-family: "Readex Pro"; src: url("assets/fonts/ReadexPro-VF.ttf") format("truetype"); font-weight: 160 700; font-style: normal; }
      #root { position: relative; width: 100%; height: 100%; overflow: hidden;
        --accent: ${sh.accent}; --hi: ${sh.accentHi}; --lo: ${sh.accentLo}; --txt: ${sh.accentText};
        background: radial-gradient(120% 75% at 50% 40%, #1b1829 0%, #0e0c16 52%, #06050a 100%); }
      #glow { position: absolute; left: -260px; top: 360px; width: 1100px; height: 1100px; border-radius: 50%;
        background: radial-gradient(circle, rgba(${RGB}, 0.30) 0%, rgba(${RGB}, 0) 62%); }
      #stage, #cam, #bob { position: absolute; left: 0; top: 0; width: 1080px; height: 1920px; }
      #cam { transform-origin: 540px ${P.top + Math.round(P.h / 2)}px; }
      #bob { transform-origin: 540px ${P.top + Math.round(P.h / 2)}px; }
      #spot { position: absolute; left: ${540 - 520}px; top: ${P.top + Math.round(P.h / 2) - 400}px; width: 1040px; height: 800px; opacity: 0;
        background: radial-gradient(ellipse at center, rgba(255, 236, 205, 0.24) 0%, rgba(255, 236, 205, 0.09) 38%, rgba(255, 236, 205, 0) 70%); }
      #shadow { position: absolute; left: ${P.left - Math.round(P.w * 0.05)}px; top: ${P.base - 58}px; width: ${Math.round(P.w * 1.1)}px; height: 96px; opacity: 0;
        background: radial-gradient(ellipse at center, rgba(0, 0, 0, 0.72) 0%, rgba(0, 0, 0, 0) 70%); }
      #rays { position: absolute; left: ${540 - 700}px; top: ${P.base - 700}px; width: 1400px; height: 1400px; border-radius: 50%; opacity: 0;
        background: repeating-conic-gradient(from 0deg, rgba(${HI}, 0.6) 0deg 5deg, rgba(${HI}, 0) 5deg 18deg);
        -webkit-mask-image: radial-gradient(circle, #000 0%, rgba(0, 0, 0, 0.55) 28%, rgba(0, 0, 0, 0) 60%);
        mask-image: radial-gradient(circle, #000 0%, rgba(0, 0, 0, 0.55) 28%, rgba(0, 0, 0, 0) 60%); }
      #prodwrap { position: absolute; left: ${P.left}px; top: ${P.top}px; width: ${P.w}px; height: ${P.h}px; transform-origin: 50% 100%; }
      #prod { position: absolute; left: 0; top: 0; width: 100%; height: 100%; display: block; }
      .sheen { position: absolute; left: 0; top: 0; width: 100%; height: 100%;
        -webkit-mask-size: 100% 100%; mask-size: 100% 100%; -webkit-mask-repeat: no-repeat; mask-repeat: no-repeat;
        background-image: linear-gradient(105deg, rgba(255, 255, 255, 0) 38%, rgba(255, 255, 255, 0.78) 50%, rgba(255, 255, 255, 0) 62%);
        background-size: 260% 100%; background-repeat: no-repeat; background-position: 160% 0%; }
      #sheen { -webkit-mask-image: url("assets/product.png"); mask-image: url("assets/product.png"); }
      #logosheen { -webkit-mask-image: url("assets/logo.png"); mask-image: url("assets/logo.png"); }
      .tx { position: absolute; left: 65px; right: 65px; display: flex; flex-direction: column; align-items: center; justify-content: center; opacity: 0; }
      .tx-in { font-family: "Amiri", serif; font-weight: 700; line-height: 1.45; white-space: nowrap; color: #f7efe1;
        text-shadow: 0 6px 34px rgba(5, 4, 3, 0.7), 0 0 3px rgba(5, 4, 3, 0.5), 0 0 46px rgba(${RGB}, 0.28); }
      .rule { width: 72px; height: 4px; margin-top: 6px; background: var(--accent); border-radius: 2px; }
      #end { position: absolute; left: 0; top: 0; width: 1080px; height: 1920px; }
      #logo { position: absolute; left: ${end.logo?.left ?? 0}px; top: ${end.logo?.top ?? 0}px; width: ${end.logo?.w ?? 0}px; height: ${end.logo?.h ?? 0}px; }
      #logo img { position: absolute; left: 0; top: 0; width: 100%; height: 100%; display: block; }
      #e-name { position: absolute; left: 65px; right: 65px; top: ${end.name.top}px; height: ${end.name.height}px; display: flex; align-items: center; justify-content: center; }
      #e-name-in { --sheen: -40%; font-family: "Amiri", serif; font-weight: 700; font-size: ${end.name.size}px; line-height: 1.45; white-space: nowrap; color: var(--txt);
        filter: drop-shadow(0 8px 26px rgba(0, 0, 0, 0.55));
        background-image: linear-gradient(112deg, transparent calc(var(--sheen) - 14%), rgba(255, 249, 230, 0.95) var(--sheen), transparent calc(var(--sheen) + 14%)), linear-gradient(176deg, var(--hi) 8%, var(--accent) 48%, var(--lo) 96%);
        -webkit-background-clip: text; background-clip: text; -webkit-text-fill-color: transparent; }
      #e-rule { position: absolute; left: ${end.rule.left}px; top: ${end.rule.top}px; width: ${end.rule.width}px; height: 4px; border-radius: 2px; background: var(--accent); transform-origin: 50% 50%; }
      #e-btn { position: absolute; left: ${end.button.left}px; top: ${end.button.top}px; width: ${end.button.width}px; height: ${end.button.height}px; border-radius: ${Math.round(end.button.height / 2.4)}px;
        display: flex; flex-direction: column; align-items: center; justify-content: center; transform-origin: 50% 50%;
        background: linear-gradient(180deg, var(--hi) 0%, var(--accent) 55%, var(--lo) 100%);
        box-shadow: 0 18px 50px rgba(0, 0, 0, 0.55), 0 0 64px rgba(${RGB}, 0.38); }
      #e-cta { font-family: "Amiri", serif; font-weight: 700; font-size: ${end.button.ctaSize}px; line-height: 1.4; white-space: nowrap; color: #1a1208; }
      #e-wa { margin-top: 14px; font-family: "Readex Pro", sans-serif; font-weight: 500; font-size: ${end.button.waSize}px; line-height: 1.3; white-space: nowrap; color: #2a1c08; }
      #flash { position: absolute; left: 0; top: 0; width: 1080px; height: 1920px; background: #ffffff; opacity: 0; }
      #fade { position: absolute; left: 0; top: 0; width: 1080px; height: 1920px; background: #000000; opacity: 0; }`;

  const textBox = (key, top, height, size, content, rule) =>
    `      <div data-hf-id="${id()}" id="t-${key}" class="tx" style="top: ${top}px; height: ${height}px"><div data-hf-id="${id()}" class="tx-in" lang="ar" dir="rtl" style="font-size: ${size}px">${esc(content)}</div>${rule ? `<div data-hf-id="${id()}" class="rule"></div>` : ""}</div>`;

  const body = [
    `      <div data-hf-id="${id()}" id="glow"></div>`,
    `      <div data-hf-id="${id()}" id="stage" data-layout-allow-overflow="">`,
    `        <div data-hf-id="${id()}" id="cam" data-layout-allow-overflow="">`,
    `          <div data-hf-id="${id()}" id="spot"></div>`,
    `          <div data-hf-id="${id()}" id="shadow"></div>`,
    `          <div data-hf-id="${id()}" id="rays"></div>`,
    `          <div data-hf-id="${id()}" id="bob" data-layout-allow-overflow="">`,
    `            <div data-hf-id="${id()}" id="prodwrap" data-layout-allow-overflow=""><img data-hf-id="${id()}" id="prod" src="assets/product.png" alt=""><div data-hf-id="${id()}" id="sheen" class="sheen"></div></div>`,
    `          </div>`,
    `        </div>`,
    `      </div>`,
    textBox("hook", lay.hook.top, lay.hook.height, lay.hook.size, tl.lines[0], false),
    textBox("mid", lay.middle.top, lay.middle.height, lay.middle.size, tl.lines[1], false),
    textBox("shop", lay.shopLabel.top, lay.shopLabel.height, lay.shopLabel.size, tl.shop, true),
    `      <div data-hf-id="${id()}" id="end">`,
    hasLogo ? `        <div data-hf-id="${id()}" id="logo"><img data-hf-id="${id()}" src="assets/logo.png" alt=""><div data-hf-id="${id()}" id="logosheen" class="sheen"></div></div>` : "",
    `        <div data-hf-id="${id()}" id="e-name" lang="ar" dir="rtl"><div data-hf-id="${id()}" id="e-name-in">${esc(tl.shop)}</div></div>`,
    `        <div data-hf-id="${id()}" id="e-rule"></div>`,
    `        <div data-hf-id="${id()}" id="e-btn"><div data-hf-id="${id()}" id="e-cta" lang="ar" dir="rtl">${esc(tl.lines[2])}</div><div data-hf-id="${id()}" id="e-wa" lang="ar" dir="rtl">${esc(WHATSAPP_LABEL)} <span data-hf-id="${id()}" dir="ltr">${esc(tl.whatsapp)}</span></div></div>`,
    `      </div>`,
    `      <div data-hf-id="${id()}" id="flash"></div>`,
    `      <div data-hf-id="${id()}" id="fade"></div>`,
  ].filter(Boolean);

  const audio = [
    `      <audio data-hf-id="${id()}" id="music" class="clip" src="assets/audio/music.wav" data-start="0" data-duration="${n3(L)}" data-track-index="10" data-volume="0.9"></audio>`,
    ...tl.sfx.map((s, i) => `      <audio data-hf-id="${id()}" id="sfx-${i + 1}" class="clip" src="assets/sfx/${s.file}" data-start="${n3(Math.max(0, s.t))}" data-duration="${n3(s.dur)}" data-track-index="${11 + i}" data-volume="${s.volume}"></audio>`),
  ];

  // ---- motion. Every tween states its own start values (fromTo), and a second tween on the same property of one element
  // says immediateRender:false, so any frame can be rendered on its own.
  const fall = P.top + P.h + 160; // px above its resting place at the start of the drop
  const js = `
      const tl = gsap.timeline({ paused: true });
      const wipeIn = { clipPath: "inset(0% 0% 0% 100%)" }; // right edge first: with the reading direction
      const wiped = { clipPath: "inset(0% 0% 0% 0%)" };
      function shake(sel, at, amp) {
        tl.to(sel, { keyframes: [
          { x: amp, y: -amp * 0.6, duration: 0.042 }, { x: -amp * 0.75, y: amp * 0.5, duration: 0.042 },
          { x: amp * 0.5, y: -amp * 0.3, duration: 0.05 }, { x: -amp * 0.3, y: amp * 0.2, duration: 0.06 },
          { x: amp * 0.12, y: -amp * 0.08, duration: 0.07 }, { x: 0, y: 0, duration: 0.08 },
        ], ease: "none" }, at);
      }
      function flash(at, peak) {
        tl.to("#flash", { keyframes: [{ opacity: peak, duration: 0.04 }, { opacity: 0, duration: 0.24 }], ease: "none" }, at);
      }

      // the glow drifts across the dark gradient for the whole video
      tl.fromTo("#glow", { x: -120, y: 80, opacity: 0.75 }, { x: 260, y: -140, opacity: 1, duration: ${n3(L)}, ease: "sine.inOut" }, 0);

      // 1. the hook: wipes in right-to-left with a pop, then leaves just before the product drops
      tl.set("#t-hook", { opacity: 1 }, 0);
      tl.fromTo("#t-hook .tx-in", { ...wipeIn, scale: 0.84, y: 14 }, { ...wiped, scale: 1, y: 0, duration: 0.6, ease: "back.out(1.7)" }, ${n3(t.hookIn)});
      tl.fromTo("#t-hook .tx-in", { opacity: 1, scale: 1 }, { opacity: 0, scale: 1.2, duration: 0.3, ease: "power2.in", immediateRender: false }, ${n3(t.hookOut)});
      tl.set("#t-hook", { opacity: 0 }, ${n3(t.hookOut + 0.301)});

      // 2. the product drops in (stretching as it falls), lands with a squash, and springs back
      tl.fromTo("#prodwrap", { y: -${fall}, rotation: -7, scaleX: 1, scaleY: 1 }, { y: 0, rotation: 0, scaleX: 0.95, scaleY: 1.07, duration: ${n3(t.land - t.drop)}, ease: "power2.in" }, ${n3(t.drop)});
      tl.fromTo("#prodwrap", { scaleX: 0.95, scaleY: 1.07 }, { scaleX: 1.15, scaleY: 0.82, duration: 0.07, ease: "power2.out", immediateRender: false }, ${n3(t.land)});
      tl.fromTo("#prodwrap", { scaleX: 1.15, scaleY: 0.82 }, { scaleX: 1, scaleY: 1, duration: 0.75, ease: "elastic.out(1, 0.45)", immediateRender: false }, ${n3(t.land + 0.07)});
      tl.fromTo("#shadow", { opacity: 0, scaleX: 0.4 }, { opacity: 1, scaleX: 1, duration: ${n3(t.land - t.drop)}, ease: "power2.in" }, ${n3(t.drop)});
      tl.fromTo("#spot", { opacity: 0 }, { opacity: 1, duration: 0.5, ease: "power2.out" }, ${n3(t.drop)});
      tl.set("#rays", { opacity: 0 }, 0);
      tl.fromTo("#rays", { opacity: 0.95, scale: 0.25, rotation: 0 }, { opacity: 0, scale: 1.5, rotation: 16, duration: 0.65, ease: "power2.out", immediateRender: false }, ${n3(t.land)});
      flash(${n3(t.land)}, 0.3);
      shake("#cam", ${n3(t.land)}, 9);
      // it floats, the camera pushes in, a sheen crosses it once it has landed
      tl.fromTo("#bob", { y: 0, rotation: -1.2 }, { y: -14, rotation: 1.2, duration: 1.5, ease: "sine.inOut", yoyo: true, repeat: ${bob - 1} }, ${n3(t.land + 0.4)});
      tl.fromTo("#cam", { scale: 1 }, { scale: 1.05, duration: ${n3(t.productOut - 3.5)}, ease: "sine.inOut", immediateRender: false }, 3.5);
      tl.fromTo("#sheen", { backgroundPosition: "160% 0%" }, { backgroundPosition: "-60% 0%", duration: 1.0, ease: "power2.inOut" }, ${n3(t.land + 0.9)});

      // 3. line 2 pops in under the product and leaves before the music drop
      tl.set("#t-mid", { opacity: 1 }, ${n3(t.middleIn)});
      tl.fromTo("#t-mid .tx-in", { ...wipeIn, scale: 0.8, y: 20 }, { ...wiped, scale: 1, y: 0, duration: 0.55, ease: "back.out(1.9)" }, ${n3(t.middleIn)});
      tl.fromTo("#t-mid .tx-in", { opacity: 1, y: 0 }, { opacity: 0, y: -24, duration: 0.3, ease: "power2.in", immediateRender: false }, ${n3(t.middleOut)});
      tl.set("#t-mid", { opacity: 0 }, ${n3(t.middleOut + 0.301)});

      // 4. the music drop: the shop name slams in at the top, the product punches in, a sheen crosses it
      tl.set("#t-shop", { opacity: 1 }, ${n3(t.shopIn)});
      tl.fromTo("#t-shop .tx-in", { opacity: 0, scale: 1.5 }, { opacity: 1, scale: 1, duration: 0.24, ease: "power4.out" }, ${n3(t.shopIn)});
      tl.fromTo("#t-shop .rule", { scaleX: 0, opacity: 0 }, { scaleX: 1, opacity: 1, duration: 0.35, ease: "power2.out" }, ${n3(t.shopIn + 0.15)});
      tl.fromTo("#t-shop .tx-in", { opacity: 1 }, { opacity: 0, duration: 0.3, ease: "power2.in", immediateRender: false }, ${n3(t.shopOut - 0.3)});
      tl.fromTo("#t-shop .rule", { opacity: 1 }, { opacity: 0, duration: 0.3, ease: "power2.in", immediateRender: false }, ${n3(t.shopOut - 0.3)});
      tl.set("#t-shop", { opacity: 0 }, ${n3(t.shopOut + 0.001)});
      tl.fromTo("#prodwrap", { scale: 1 }, { scale: 1.1, duration: 0.12, ease: "power3.out", immediateRender: false }, ${n3(t.punch)});
      tl.fromTo("#prodwrap", { scale: 1.1 }, { scale: 1, duration: 0.55, ease: "elastic.out(1, 0.5)", immediateRender: false }, ${n3(t.punch + 0.12)});
      tl.fromTo("#sheen", { backgroundPosition: "160% 0%" }, { backgroundPosition: "-60% 0%", duration: 1.0, ease: "power2.inOut", immediateRender: false }, ${n3(t.punch + 0.1)});
      flash(${n3(t.punch)}, 0.18);

      // 5. the product leaves, the end card builds: logo, shop name, then the button with line 3 and the WhatsApp number
      tl.fromTo("#prodwrap", { opacity: 1, scale: 1 }, { opacity: 0, scale: 1.3, duration: 0.5, ease: "power2.in", immediateRender: false }, ${n3(t.productOut)});
      tl.fromTo("#shadow", { opacity: 1 }, { opacity: 0, duration: 0.4, ease: "power2.in", immediateRender: false }, ${n3(t.productOut)});
      tl.fromTo("#spot", { opacity: 1 }, { opacity: 0, duration: 0.5, ease: "power2.in", immediateRender: false }, ${n3(t.productOut)});
${hasLogo ? `      tl.fromTo("#logo", { opacity: 0, scale: 0.8, ...wipeIn }, { opacity: 1, scale: 1, ...wiped, duration: 0.6, ease: "back.out(1.5)" }, ${n3(t.logoIn)});
      tl.fromTo("#logosheen", { backgroundPosition: "160% 0%" }, { backgroundPosition: "-60% 0%", duration: 1.0, ease: "power2.inOut" }, ${n3(t.logoIn + 1.0)});` : ""}
      tl.fromTo("#e-name-in", { opacity: 0, scale: 1.4 }, { opacity: 1, scale: 1, duration: 0.4, ease: "power4.out" }, ${n3(t.nameIn)});
      tl.fromTo("#e-name-in", { "--sheen": "-40%" }, { "--sheen": "140%", duration: 1.2, ease: "power2.inOut" }, ${n3(t.nameIn + 0.9)});
      tl.fromTo("#e-rule", { scaleX: 0, opacity: 0 }, { scaleX: 1, opacity: 1, duration: 0.5, ease: "power2.inOut" }, ${n3(t.nameIn + 0.5)});
      tl.fromTo("#e-btn", { opacity: 0, scale: 0.55, y: 30 }, { opacity: 1, scale: 1, y: 0, duration: 0.5, ease: "back.out(2.2)" }, ${n3(t.btnIn)});
      tl.fromTo("#e-wa", { opacity: 0 }, { opacity: 1, duration: 0.3, ease: "power2.out" }, ${n3(t.btnIn + 0.25)});
${tl.pulses > 0 ? `      // the button pulses once a beat (${tl.pulses} beats), back at rest before the end
      tl.fromTo("#e-btn", { scale: 1 }, { scale: ${n3(1.055)}, duration: 0.25, ease: "sine.inOut", yoyo: true, repeat: ${tl.pulses * 2 - 1}, immediateRender: false }, ${n3(t.pulseIn)});` : ""}
      flash(${n3(t.btnIn)}, 0.14);
      tl.fromTo("#fade", { opacity: 0 }, { opacity: 1, duration: 0.4, ease: "none" }, ${n3(L - 0.4)});

      window.__timelines["main"] = tl;
      tl.seek(0);`;

  return `<!DOCTYPE html>
<!--
  Generated by the render service (src/coded): one product cut-out, three Arabic lines and a shop name, drawn and animated
  by code only. The events sit on the 120 BPM beat grid of the music; the music's drop at 8.0 s is the punch.
-->
<html lang="ar" data-composition-variables='[
  {"id":"accent","type":"color","label":"Accent colour","default":"#c9a35b"}
]'>
  <head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=1080, height=1920">
    <script src="assets/gsap.min.js"></script>
    <style>${css}
    </style>
  </head>
  <body>
    <div data-hf-id="${id()}" id="root" data-composition-id="main" data-start="0" data-duration="${n3(L)}" data-width="1080" data-height="1920" data-fps="${tl.fps}">
${body.join("\n")}

${audio.join("\n")}
    </div>

    <script>${js}
    </script>
  </body>
</html>
`;
}
