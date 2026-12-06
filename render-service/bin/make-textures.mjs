// The texture of the code backgrounds (bg.navy, bg.charcoal ...): a synthetic linen weave (horizontal and vertical
// fibres plus fine grain), grey around mid-grey, laid over the background colour at low strength. Made once, committed:
//   node bin/make-textures.mjs        -> templates/pieces-v1/assets/linen.jpg (720x1280, stretched to the canvas)
import path from "node:path";
import { fileURLToPath } from "node:url";
import { ffmpeg } from "../src/media.js";

const OUT = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "templates", "pieces-v1", "assets", "linen.jpg");
await ffmpeg([
  "-f", "lavfi", "-i", "color=c=gray:s=720x1280,format=gray",
  "-filter_complex",
  "[0]split=3[a][b][c];[a]noise=alls=90:all_seed=11,avgblur=sizeX=7:sizeY=1[h];[b]noise=alls=90:all_seed=23,avgblur=sizeX=1:sizeY=7[v];[c]noise=alls=40:all_seed=37[g];[h][v]blend=all_mode=average[hv];[hv][g]blend=all_mode=average,eq=contrast=2.4",
  "-frames:v", "1", "-q:v", "7", OUT,
], { low: false });
console.log(OUT);
