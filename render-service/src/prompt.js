// Shot prompts are inputs, never stored in the engine. The caller's text gets only {product} and
// {seconds} filled in with the caller's values; the engine adds no words of its own.
import crypto from "node:crypto";
import { UserError } from "./template.js";

const KNOWN = ["product", "seconds"];

/** Returns { text, hash } (hash = first 16 hex of the filled text's sha256: part of every reuse key). */
export function fillPrompt(template, { product, seconds } = {}) {
  const raw = String(template ?? "").replace(/\r\n/g, "\n").trim();
  if (!raw) throw new UserError("prompt is empty");
  const unknown = [...new Set([...raw.matchAll(/\{([^{}]*)\}/g)].map((m) => m[1]).filter((k) => !KNOWN.includes(k)))];
  if (unknown.length) throw new UserError(`prompt has unknown placeholder(s) ${unknown.map((k) => `{${k}}`).join(", ")}; only {product} and {seconds} are filled in`);
  const p = typeof product === "string" ? product.normalize("NFC").replace(/\s+/g, " ").trim() : "";
  if (raw.includes("{product}") && !p) throw new UserError("prompt uses {product} but no product was given");
  if (raw.includes("{seconds}") && !(Number(seconds) > 0)) throw new UserError("prompt uses {seconds} but no length was given");
  const text = raw.split("{product}").join(p).split("{seconds}").join(String(seconds));
  return { text, hash: crypto.createHash("sha256").update(text).digest("hex").slice(0, 16) };
}
