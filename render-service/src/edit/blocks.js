// Timeline -> the HyperFrames root composition (index.html), using the look of the removed product-reel-v1 template:
// footage wrappers shot (whip mover) > cam (punch / push / shake) > mir (mirror) > video; whip pans with a
// horizontal SVG blur; a crash zoom into the drop; the editorial flash; text and end card as sub-compositions.
const WHIP_BLUR = 18;

const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/'/g, "&#39;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const n3 = (x) => +Number(x).toFixed(3);

/**
 * tl: the assembled timeline (with texts already laid out: size, top, height).
 * media: { shots: { [shotId]: "assets/shots/<file>.mp4" }, photos: { [photoId]: "assets/photos/<file>.mp4" } }
 * end: { titleSize, ctaSize, contactSize, shades } from the end-card layout.
 */
export function buildIndexHtml(tl, media, end) {
  let hf = 0;
  const id = () => `hf-e${(hf++).toString(36)}`;
  const whipIn = new Map(tl.transitions.filter((x) => x.kind === "whip").map((x) => [x.in, x]));
  const whipOut = new Map(tl.transitions.filter((x) => x.kind === "whip").map((x) => [x.out, x]));
  const cuts = [...tl.cuts].sort((a, b) => a.t - b.t);
  const accent = tl.accent;

  // ---- footage
  const footage = cuts.map((c, i) => {
    const wi = whipIn.get(c.id);
    const wo = whipOut.get(c.id);
    const start = c.t - (wi ? wi.dur / 2 : 0);
    const dur = c.dur + (wi ? wi.dur / 2 : 0) + (wo ? wo.dur / 2 : 0);
    const src = c.kind === "photo" ? media.photos[c.photo] : media.shots[c.shot];
    const mediaStart = c.kind === "photo" ? 0 : c.srcStart;
    const rate = c.kind === "photo" ? 1 : c.speed;
    const rateAttr = Math.abs(rate - 1) > 1e-6 ? ` data-playback-rate="${n3(rate)}"` : "";
    return (
      `      <div data-hf-id="${id()}" class="shot" id="sh-${c.id}" style="z-index: ${i + 1}"><div data-hf-id="${id()}" class="cam" id="cam-${c.id}" data-layout-allow-overflow=""><div data-hf-id="${id()}" class="mir${c.mirror ? " mir-x" : ""}">\n` +
      `        <video data-hf-id="${id()}" id="v-${c.id}" class="clip" src="${src}" data-start="${n3(start)}" data-duration="${n3(dur)}" data-media-start="${n3(mediaStart)}"${rateAttr} data-track-index="${c.track}" muted playsinline></video>\n` +
      `      </div></div></div>`
    );
  });

  // ---- sub-compositions: text moments (one instance over the whole body), end card, flash
  const events = tl.texts.map((x) => ({ t: x.t, dur: x.dur, text: x.text, style: x.style, size: x.size, top: x.top, height: x.height }));
  const textHost = tl.texts.length
    ? `      <div data-hf-id="${id()}" id="texts-host" data-composition-id="texts" data-composition-src="compositions/texts.html" data-start="0" data-duration="${n3(tl.endcard.t)}" data-width="1080" data-height="1920" data-track-index="3" style="position: absolute; inset: 0; z-index: 40" data-variable-values='${esc(JSON.stringify({ events: JSON.stringify(events), accent }))}'></div>`
    : "";
  const endValues = { endTitle: tl.endcard.title, cta: tl.endcard.cta, titleSize: end.titleSize, ctaSize: end.ctaSize, contact: tl.endcard.contact ?? "", contactSize: end.contactSize, ...end.shades };
  const endHost = `      <div data-hf-id="${id()}" id="endcard-host" data-composition-id="endcard" data-composition-src="compositions/endcard.html" data-start="${n3(tl.endcard.t)}" data-duration="${n3(tl.endcard.dur)}" data-width="1080" data-height="1920" data-track-index="4" style="position: absolute; inset: 0; z-index: 45" data-variable-values='${esc(JSON.stringify(endValues))}'></div>`;
  const flash = tl.transitions.find((x) => x.kind === "flash");
  // the overlay's peak lands 0.58 s into a 1 s host (plus its 0.04 s rise)
  const flashHost = flash
    ? `      <div data-hf-id="${id()}" id="flash-host" data-composition-id="editorial-flash-overlay" data-composition-src="compositions/editorial-flash-overlay.html" data-start="${n3(flash.at - 0.62)}" data-duration="1" data-width="1080" data-height="1920" data-track-index="5" style="position: absolute; inset: 0; z-index: 60"></div>`
    : "";

  // ---- sound
  const audio = [
    `      <audio data-hf-id="${id()}" id="music" class="clip" src="assets/audio/music.wav" data-start="0" data-duration="${n3(tl.length)}" data-track-index="10" data-volume="0.9"></audio>`,
    ...tl.sfx.map(
      (s, i) =>
        `      <audio data-hf-id="${id()}" id="sfx-${i + 1}" class="clip" src="assets/sfx/${s.file}" data-start="${n3(Math.max(0, s.t))}"${s.mediaStart ? ` data-media-start="${n3(s.mediaStart)}"` : ""} data-duration="${n3(s.dur)}" data-track-index="${11 + i}" data-volume="${s.volume}"></audio>`,
    ),
  ];

  // ---- motion (GSAP)
  const js = [];
  const whips = tl.transitions.filter((x) => x.kind === "whip");
  whips.forEach((w, i) => js.push(`      whip("#sh-${w.out}", "#sh-${w.in}", ${n3(w.at - w.dur / 2)}, ${w.dur}, ${w.dir}, "wblur${i + 1}");`));
  for (const c of cuts) {
    const m = c.motion;
    if (!m) continue;
    const sel = `#cam-${c.id}`;
    if (m.x) js.push(`      tl.fromTo("${sel}", { scale: ${m.from}, x: ${m.x[0]} }, { scale: ${m.to}, x: ${m.x[1]}, duration: ${n3(m.dur)}, ease: "${m.ease}" }, ${n3(c.t)});`);
    else js.push(`      tl.fromTo("${sel}", { scale: ${m.from} }, { scale: ${m.to}, duration: ${n3(m.dur)}, ease: "${m.ease}" }, ${n3(c.t)});`);
    if (m.then) js.push(`      tl.to("${sel}", { scale: ${m.then.to}, duration: ${n3(m.then.dur)}, ease: "${m.then.ease}" }, ${n3(c.t + m.dur)});`);
    if (c.crash) {
      js.push(`      tl.set("#sh-${c.id}", { filter: "url(#wblurC)" }, ${n3(c.t)});`);
      js.push(`      tl.fromTo(blurC, { v: 0 }, { v: 16, duration: ${n3(c.dur)}, ease: "power3.in", onUpdate: () => writeBlur(blurC), immediateRender: false }, ${n3(c.t)});`);
      js.push(`      tl.set("#sh-${c.id}", { filter: "none" }, ${n3(c.t + c.dur + 0.001)});`);
    }
    if (c.shake) js.push(`      shake("${sel}", ${n3(c.t)}, ${c.shake});`);
  }

  const filters = [...whips.map((_, i) => `wblur${i + 1}`), "wblurC"]
    .map((f) => `          <filter data-hf-id="${id()}" id="${f}" x="-20%" y="-4%" width="140%" height="108%" color-interpolation-filters="sRGB"><fegaussianblur data-hf-id="${id()}" id="${f}-node" in="SourceGraphic" stdDeviation="0 0" /></filter>`)
    .join("\n");

  return `<!DOCTYPE html>
<!--
  Generated by the render service's editor (src/edit) from a timeline; templates/blocks-v1 provides the
  compositions, fonts, GSAP and sound effects. Sections: ${Object.entries(tl.sections).map(([k, [a, b]]) => `${k} ${a}-${b}s`).join(", ")}.
-->
<html lang="en" data-composition-variables='[
  {"id":"accent","type":"color","label":"Accent colour","default":"#c9a35b"}
]'>
  <head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=1080, height=1920">
    <script src="assets/gsap.min.js"></script>
    <style>
      * { margin: 0; padding: 0; box-sizing: border-box; }
      html, body { margin: 0; width: 1080px; height: 1920px; overflow: hidden; background: #0b0907; }
      #root { position: relative; width: 100%; height: 100%; overflow: hidden; background: #0b0907; }
      .shot, .cam, .mir { position: absolute; inset: 0; }
      .shot { overflow: hidden; }
      .cam { will-change: transform; }
      .mir-x { transform: scaleX(-1); }
      .shot video { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; display: block; }
    </style>
  </head>
  <body>
    <div data-hf-id="${id()}" id="root" data-composition-id="main" data-start="0" data-duration="${n3(tl.length)}" data-width="1080" data-height="1920" data-fps="24">
      <svg data-hf-id="${id()}" width="0" height="0" aria-hidden="true" style="position: absolute">
        <defs data-hf-id="${id()}">
${filters}
        </defs>
      </svg>

${footage.join("\n")}

${[textHost, endHost, flashHost].filter(Boolean).join("\n")}

${audio.join("\n")}
    </div>

    <script>
      const tl = gsap.timeline({ paused: true });
      const proxies = {};
      const writeBlur = (p) => p.node.setAttribute("stdDeviation", p.v.toFixed(2) + " 0");
      const blurOf = (fid) => (proxies[fid] ??= { v: 0, node: document.getElementById(fid + "-node") });
      const blurC = blurOf("wblurC");
      writeBlur(blurC);

      // A whip pan: outgoing and incoming shots ride one shared ease, with a horizontal blur peaking mid-whip.
      function whip(outSel, inSel, start, dur, dir, fid) {
        const W = 1080 * dir;
        const p = blurOf(fid);
        writeBlur(p);
        tl.set([outSel, inSel], { filter: "url(#" + fid + ")" }, start);
        tl.fromTo(outSel, { x: 0 }, { x: -W, duration: dur, ease: "power3.inOut", immediateRender: false }, start);
        tl.fromTo(inSel, { x: W }, { x: 0, duration: dur, ease: "power3.inOut" }, start);
        tl.fromTo(p, { v: 0 }, { keyframes: [{ v: ${WHIP_BLUR}, duration: dur / 2, ease: "power3.in" }, { v: 0, duration: dur / 2, ease: "power3.out" }], ease: "none", onUpdate: () => writeBlur(p), immediateRender: false }, start);
        tl.set([outSel, inSel], { filter: "none" }, start + dur + 0.001);
      }

      // Short decaying impact shake on a cam wrapper (deterministic keyframes)
      function shake(sel, at, amp) {
        tl.to(sel, { keyframes: [
          { x: amp, y: -amp * 0.6, duration: 0.042 }, { x: -amp * 0.75, y: amp * 0.5, duration: 0.042 },
          { x: amp * 0.5, y: -amp * 0.3, duration: 0.05 }, { x: -amp * 0.3, y: amp * 0.2, duration: 0.06 },
          { x: amp * 0.12, y: -amp * 0.08, duration: 0.07 }, { x: 0, y: 0, duration: 0.08 },
        ], ease: "none" }, at);
      }

${js.join("\n")}

      window.__timelines["main"] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
`;
}
