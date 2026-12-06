// Agent skills: how-to guides the n8n agent reads before a job (agent-skills/<name>.md, each starting with
//   ---
//   name: <name>
//   when: <one line: when to read it>
//   ---
// ).  GET /skills -> [{name, when}],  GET /skills/:name -> the full text (markdown).
import fs from "node:fs";
import path from "node:path";
import { ROOT } from "./config.js";

export const SKILLS_DIR = path.join(ROOT, "agent-skills");
const NAME = /^[a-z0-9][a-z0-9-]{0,63}$/;

/** { name, when, body } of one skill file's text; throws on a malformed header. */
export function parseSkill(text, file = "skill") {
  const m = /^---\r?\n([\s\S]*?)\r?\n---\r?\n([\s\S]*)$/.exec(text);
  if (!m) throw new Error(`${file}: must start with a --- header (name, when) ---`);
  const head = Object.fromEntries(m[1].split(/\r?\n/).map((l) => /^(\w+):\s*(.*)$/.exec(l)).filter(Boolean).map(([, k, v]) => [k, v.trim()]));
  if (!NAME.test(head.name ?? "")) throw new Error(`${file}: name must be lowercase letters, digits and -`);
  if (!head.when || head.when.length > 200) throw new Error(`${file}: when must be one line of at most 200 characters`);
  return { name: head.name, when: head.when, body: m[2] };
}

export function listSkills(dir = SKILLS_DIR) {
  if (!fs.existsSync(dir)) return [];
  return fs
    .readdirSync(dir)
    .filter((f) => f.endsWith(".md"))
    .sort()
    .map((f) => {
      const s = parseSkill(fs.readFileSync(path.join(dir, f), "utf8"), f);
      if (`${s.name}.md` !== f) throw new Error(`${f}: name "${s.name}" must match the file name`);
      return { name: s.name, when: s.when };
    });
}

/** The full text of one skill, or null. */
export function readSkill(name, dir = SKILLS_DIR) {
  if (!NAME.test(String(name))) return null;
  const file = path.join(dir, `${name}.md`);
  return fs.existsSync(file) ? fs.readFileSync(file, "utf8") : null;
}

/** Returns true when the request was handled. */
export function handleSkills(req, res, parts, { send }) {
  if (parts[0] !== "skills") return false;
  if (req.method !== "GET") return send(res, 405, { error: "method not allowed" }), true;
  if (parts.length === 1) return send(res, 200, { skills: listSkills() }), true;
  const text = parts.length === 2 ? readSkill(parts[1]) : null;
  if (text === null) return send(res, 404, { error: `no skill "${parts[1]}"; GET /skills lists them` }), true;
  res.writeHead(200, { "content-type": "text/markdown; charset=utf-8", "content-length": Buffer.byteLength(text) });
  res.end(text);
  return true;
}
