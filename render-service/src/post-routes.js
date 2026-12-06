// Post builder routes (src/posts.js; the pieces in src/pieces/):
//   GET  /pieces              the catalogue: pieces (kind, Arabic name, fields, styles, spots, sizes), spots in Hassan's words
//   POST /posts               {chat, photoSet, shop, photo, size, background, frame?, pieces: [...], caption?, sourceText} -> 201, the first version
//   GET  /posts/:id           the post: its layers, where code placed them, versions
//   GET  /posts/:id/image     the PNG (?v=N for an older version)
//   POST /posts/:id/edits     {chat, photoSet, shop, sourceText, layer, action, ...} -> the next version, or {changed: false, ar}
//                             (action resize + canvas: a new post of another size; id "last": the chat's newest post)
// The finished picture and caption are queued in the chat's outbox (n8n sends them). Everything answers 503 with an Arabic
// line while POST_BUILDER=off, and 400 with one for a shop whose own switch is off. n8n sends every tool field, empty when
// the agent left it out: empty values are dropped before the checks.
import { config } from "./config.js";
import { UserError } from "./template.js";
import { lastPost } from "./profiles.js";
import { catalogView, createPost, editPost, getPost, imageFile, postView } from "./posts.js";

const object = (b) => {
  if (!b || typeof b !== "object" || Array.isArray(b)) throw new UserError("body must be a JSON object");
  return b;
};

/** The body as the service checks it: fields the agent left out (empty, null) dropped, also inside the pieces. */
export const clean = (b) => {
  const drop = (o) => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== "" && v !== null && v !== undefined));
  const out = drop(b);
  if (Array.isArray(out.pieces)) out.pieces = out.pieces.map((p) => (p && typeof p === "object" && !Array.isArray(p) ? drop(p) : p));
  return out;
};

/** Returns true when the request was handled. */
export async function handlePosts(req, res, parts, { send, readJson, sendFile, query }) {
  const m = req.method;
  if (!((parts[0] === "pieces" && parts.length === 1) || parts[0] === "posts")) return false;
  if (!config.postBuilder) return send(res, 503, { error: "the post builder is switched off on this server (POST_BUILDER=off)", ar: "⚠️ بوستات القطع مطفية من السيرفر هسه. صمم بالطريقة القديمة." }), true;
  if (parts[0] === "pieces" && m === "GET") return send(res, 200, catalogView()), true;
  if (parts.length === 1 && m === "POST") return send(res, 201, await createPost(clean(object(await readJson(req))))), true;
  const id = parts[1];
  if (parts.length === 2 && m === "GET") return send(res, 200, postView(await getPost(id))), true;
  if (parts.length === 3 && parts[2] === "image" && m === "GET") {
    const post = await getPost(id);
    const v = query?.get("v") ? Number(query.get("v")) : post.version;
    if (!Number.isInteger(v) || v < 1 || v > post.version) throw new UserError(`v: a version of the post, 1-${post.version}`);
    return await sendFile(res, imageFile(id, v), "image/png"), true;
  }
  if (parts.length === 3 && parts[2] === "edits" && m === "POST") {
    const body = clean(object(await readJson(req)));
    // "last": the chat's newest post, looked up here (after a post_new in the same turn it is the one just made)
    let target = id;
    if (id === "last") {
      const last = typeof body.chat === "string" && typeof body.photoSet === "string" ? await lastPost(body.chat, body.photoSet) : null;
      if (!last) throw new UserError("this chat has no post yet: make one with post_new first", { ar: "⚠️ ماكو بوست سابق أعدله. دز صورة المنتج وأسوي بوست." });
      target = last.id;
    }
    return send(res, 200, await editPost(target, body)), true;
  }
  return send(res, 404, { error: "not found" }), true;
}
