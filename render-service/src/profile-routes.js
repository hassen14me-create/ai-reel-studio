// Client profile and session routes (src/profiles.js):
//   GET   /profiles                              the shops: [{id, name, type, aliases}]
//   GET   /profiles/:id                          one profile, with each template's place on the canvas
//   POST  /profiles/save                         {shop: "new" | id, fields, sourceText, chat?} create or update
//   POST  /profiles/:id/logo                     {photoSet, photo, chat?, inside?: "keep" | "remove"} a saved photo becomes the logo
//   GET   /profiles/:id/logo(/preview)           the logo PNG / the logo on dark and light
//   POST  /profiles/:id/templates                {photoSet, photo, caption?, chat?} a saved photo becomes a template
//   PATCH /profiles/:id/templates/:n             {freeArea?: {x, y, w, h} (canvas px) | confirmed?: true | clearSlots?: true | remove?: true, chat?}
//   PUT   /profiles/:id/templates/:n/slots       {slots: [{name, place: "inside 2" | "above 2" | ... | "corner bottom-left", color?, font?, ...}], chat?}
//   GET   /profiles/:id/templates/:n/preview     the free-area preview PNG
//   PUT   /profiles/:id/brand                    {brand: {...} | null} the shop's colours, fonts and price display for post pieces
//   POST  /profiles/:id/backgrounds              {photoSet, photo, name, sourceText, chat?} a saved photo becomes a named background
//   DELETE /profiles/:id/backgrounds/:name       remove one (the name URL-encoded)
//   GET   /profiles/:id/backgrounds/:name        the background JPEG
//   PUT   /profiles/:id/post-builder             {on: true | false} the shop's post builder switch (off unless set; POST_BUILDER=off disables it for all)
//   GET   /sessions/:chat                        the active shop, its photo set and memory key, the agent's brief
//   PUT   /sessions/:chat                        {shop: id | "none" | null}
//   POST  /sessions/:chat/outbox/take            the queued messages for Hassan, emptied
//   POST  /sessions/:chat/post-builder           {on} the active shop's switch from the chat («/classic» off, «/builder» on): {shop, on, ar}
//   POST  /sessions/:chat/messages               {id, text} note Hassan's message in the active shop's log; returns the session
// chat (e.g. tg-123) is where profile cards and previews are queued; n8n fills it and sourceText from Telegram.
import { UserError } from "./template.js";
import { addBackground, addTemplate, backgroundFile, changeTemplate, getProfile, listProfiles, logMessage, logoFile, norm, removeBackground, saveProfile, sessionView, setBrand, setChatPostBuilder, setLogo, setPostBuilder, setShop, setSlots, takeOutbox, templateCanvas, templatePreviewFile } from "./profiles.js";
import path from "node:path";

const object = (b, allowed) => {
  if (!b || typeof b !== "object" || Array.isArray(b)) throw new UserError("body must be a JSON object");
  for (const k of Object.keys(b)) if (!allowed.includes(k)) throw new UserError(`unknown field "${k}"`);
  return b;
};
const withCanvas = (p) => ({ ...p, templates: p.templates.map((t) => ({ ...t, canvas: templateCanvas(t) })) });

/** Returns true when the request was handled. */
export async function handleProfiles(req, res, parts, { send, readJson, sendFile }) {
  const m = req.method;
  if (parts[0] === "sessions" && parts[1]) {
    const chat = parts[1];
    if (parts.length === 2 && m === "GET") return send(res, 200, await sessionView(chat)), true;
    if (parts.length === 2 && m === "PUT") {
      const b = object(await readJson(req), ["shop"]);
      if (!(b.shop === null || b.shop === "none" || (typeof b.shop === "string" && /^s\d{1,4}$/.test(b.shop)))) throw new UserError('shop: an id from the shops list (s1 ...), "none" for «بدون محل», or null');
      const v = await setShop(chat, b.shop);
      return send(res, 200, { active: v.shop, noShop: v.noShop, photoSet: v.photoSet, movedPhotos: v.movedPhotos, note: `from Hassan's next message on, the photos and the conversation are this shop's${v.movedPhotos ? `; the ${v.movedPhotos} photo(s) he sent in the last 2 minutes moved along` : ""}` }), true;
    }
    if (parts.length === 4 && parts[2] === "outbox" && parts[3] === "take" && m === "POST") return send(res, 200, { items: await takeOutbox(chat) }), true;
    if (parts.length === 3 && parts[2] === "post-builder" && m === "POST") {
      const b = object(await readJson(req), ["on"]);
      if (typeof b.on !== "boolean") throw new UserError("on: true or false");
      return send(res, 200, await setChatPostBuilder(chat, b.on)), true;
    }
    if (parts.length === 3 && parts[2] === "messages" && m === "POST") {
      const b = object(await readJson(req), ["id", "text"]);
      if (!Number.isInteger(b.id) || b.id < 0) throw new UserError("id: the Telegram message number");
      if (b.text !== undefined && typeof b.text !== "string") throw new UserError("text: Hassan's message or the photo's caption");
      return send(res, 200, await logMessage(chat, b)), true;
    }
    return send(res, 404, { error: "not found" }), true;
  }
  if (parts[0] !== "profiles") return false;
  if (parts.length === 1 && m === "GET") return send(res, 200, { profiles: await listProfiles() }), true;
  if (parts.length === 2 && parts[1] === "save" && m === "POST") {
    const b = object(await readJson(req), ["shop", "fields", "sourceText", "chat"]);
    if (!(b.shop === "new" || (typeof b.shop === "string" && /^s\d{1,4}$/.test(b.shop)))) throw new UserError('shop: "new" for a new shop, or the id of the one to update (s1 ...)');
    if (typeof b.sourceText !== "string") throw new UserError("sourceText: Hassan's message (filled by n8n)");
    const r = await saveProfile(b);
    return send(res, r.created ? 201 : 200, { shop: { id: r.profile.id, name: r.profile.name }, created: r.created, changed: r.changed, profile: r.profile, note: "Hassan gets a card with what was saved" }), true;
  }
  const id = parts[1];
  if (parts.length === 2 && m === "GET") return send(res, 200, withCanvas(await getProfile(id))), true;
  if (parts[2] === "logo") {
    if (parts.length === 3 && m === "POST") {
      const b = object(await readJson(req), ["photoSet", "photo", "chat", "inside"]);
      return send(res, 200, { ...(await setLogo(id, b)), note: "Hassan gets a preview of the logo" }), true;
    }
    if (m === "GET" && parts.length === 3) return await sendFile(res, logoFile(id), "image/png"), true;
    if (m === "GET" && parts.length === 4 && parts[3] === "preview") return await sendFile(res, path.join(path.dirname(logoFile(id)), "logo.preview.png"), "image/png"), true;
  }
  if (parts[2] === "post-builder" && parts.length === 3 && m === "PUT") {
    const b = object(await readJson(req), ["on"]);
    if (typeof b.on !== "boolean") throw new UserError("on: true or false");
    const p = await setPostBuilder(id, b.on);
    return send(res, 200, { shop: { id: p.id, name: p.name }, postBuilder: p.postBuilder }), true;
  }
  if (parts[2] === "brand" && parts.length === 3 && m === "PUT") {
    const b = object(await readJson(req), ["brand"]);
    if (!("brand" in b)) throw new UserError("brand: the brand object, or null to remove it");
    const p = await setBrand(id, b.brand);
    return send(res, 200, { shop: { id: p.id, name: p.name }, brand: p.brand ?? null }), true;
  }
  if (parts[2] === "backgrounds") {
    if (parts.length === 3 && m === "POST") {
      const b = object(await readJson(req), ["photoSet", "photo", "name", "sourceText", "chat"]);
      if (typeof b.sourceText !== "string") throw new UserError("sourceText: Hassan's message (filled by n8n)");
      return send(res, 201, { background: await addBackground(id, b), note: "Hassan gets a confirmation; use it as background saved:<name>" }), true;
    }
    if (parts.length === 4) {
      let name;
      try {
        name = norm(decodeURIComponent(parts[3]));
      } catch {
        throw new UserError("the background's name, URL-encoded");
      }
      if (m === "DELETE") return send(res, 200, await removeBackground(id, name)), true;
      if (m === "GET") {
        const b = ((await getProfile(id)).backgrounds ?? []).find((x) => x.name === name);
        if (!b) return send(res, 404, { error: `no background «${name}»` }), true;
        return await sendFile(res, backgroundFile(id, b), "image/jpeg"), true;
      }
    }
  }
  if (parts[2] === "templates") {
    if (parts.length === 3 && m === "POST") {
      const b = object(await readJson(req), ["photoSet", "photo", "caption", "chat"]);
      return send(res, 201, { ...(await addTemplate(id, b)), note: "Hassan gets the free-area preview; the template can be used after he confirms it" }), true;
    }
    if (parts.length === 4 && m === "PATCH") {
      const b = object(await readJson(req), ["freeArea", "confirmed", "remove", "clearSlots", "chat"]);
      return send(res, 200, await changeTemplate(id, parts[3], b)), true;
    }
    if (parts.length === 5 && parts[4] === "slots" && m === "PUT") {
      const b = object(await readJson(req), ["slots", "chat"]);
      return send(res, 200, await setSlots(id, parts[3], b)), true;
    }
    if (parts.length === 5 && parts[4] === "preview" && m === "GET") {
      await getProfile(id);
      return await sendFile(res, templatePreviewFile(id, parts[3]), "image/png"), true;
    }
  }
  return send(res, 404, { error: "not found" }), true;
}
