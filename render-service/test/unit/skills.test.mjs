import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { listSkills, parseSkill, readSkill, SKILLS_DIR } from "../../src/skills.js";

test("every skill in agent-skills has a header whose name matches its file and a one-line when", () => {
  const skills = listSkills();
  assert.ok(skills.length >= 1);
  assert.ok(skills.some((s) => s.name === "design-post"));
  for (const s of skills) {
    assert.match(s.name, /^[a-z0-9-]+$/);
    assert.ok(s.when.length > 10 && s.when.length <= 200 && !s.when.includes("\n"), s.name);
    const text = readSkill(s.name);
    assert.ok(text.startsWith("---") && parseSkill(text).body.trim().length > 200, s.name);
  }
});

test("readSkill only reads skill files by name", () => {
  assert.equal(readSkill("../package"), null);
  assert.equal(readSkill("design-post/../../package"), null);
  assert.equal(readSkill("Design-Post"), null);
  assert.equal(readSkill("no-such-skill"), null);
  assert.ok(fs.existsSync(path.join(SKILLS_DIR, "design-post.md")));
});

test("a malformed skill file is refused with a clear message", () => {
  assert.throws(() => parseSkill("# no header"), /--- header/);
  assert.throws(() => parseSkill("---\nname: Bad Name\nwhen: x y z\n---\nbody"), /name must be/);
  assert.throws(() => parseSkill("---\nname: ok\n---\nbody"), /when must be/);
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "skills-"));
  fs.writeFileSync(path.join(dir, "one.md"), "---\nname: two\nwhen: when to read it\n---\nbody");
  assert.throws(() => listSkills(dir), /must match the file name/);
});
