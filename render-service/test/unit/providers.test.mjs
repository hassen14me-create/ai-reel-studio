import { test } from "node:test";
import assert from "node:assert/strict";
import { fillPrompt } from "../../src/prompt.js";
import { getProvider, providerNames } from "../../src/providers/index.js";
import * as fal from "../../src/providers/fal.js";
import { referenceTokens } from "../../src/pricing.js";

test("prompt: only {product} and {seconds} are filled; the engine adds nothing", () => {
  const p = fillPrompt("  A {seconds}-second clip of {product}.\r\n", { product: "  item  one ", seconds: 10 });
  assert.equal(p.text, "A 10-second clip of item one.");
  assert.match(p.hash, /^[0-9a-f]{16}$/);
  assert.equal(fillPrompt("no placeholders", {}).text, "no placeholders");
});

test("prompt: unknown placeholders, missing values and empty prompts are refused", () => {
  assert.throws(() => fillPrompt("x {colour}", { product: "p", seconds: 10 }), /unknown placeholder\(s\) \{colour\}/);
  assert.throws(() => fillPrompt("x {product}", { seconds: 10 }), /no product/);
  assert.throws(() => fillPrompt("x {seconds}", { product: "p" }), /no length/);
  assert.throws(() => fillPrompt("   ", {}), /empty/);
});

test("prompt hash changes with the filled text (a different prompt never reuses old shots)", () => {
  const a = fillPrompt("clip of {product}", { product: "a", seconds: 10 }).hash;
  assert.notEqual(a, fillPrompt("clip of {product}", { product: "b", seconds: 10 }).hash);
  assert.notEqual(a, fillPrompt("clip of {product}!", { product: "a", seconds: 10 }).hash);
  assert.equal(a, fillPrompt("clip of {product}", { product: "a", seconds: 12 }).hash);
});

test("providers: fal only, unknown names refused", () => {
  assert.deepEqual(providerNames, ["fal"]);
  assert.equal(getProvider(), fal, "fal is the default");
  assert.equal(getProvider("fal"), fal);
  assert.throws(() => getProvider("other"), /unknown provider/);
});

test("fal errors: key, balance, content policy, rate limit, server", () => {
  assert.equal(fal.classify(undefined, 401, "Invalid API key").kind, "auth");
  assert.equal(fal.classify("bad_request", 403, "User is locked. Reason: Exhausted balance").kind, "balance");
  assert.equal(fal.classify("content_policy_violation", 422, "flagged").kind, "blocked");
  assert.equal(fal.classify("missing", 422, "Field required").kind, "bad-request");
  assert.equal(fal.classify(undefined, 429, "").retryable, true);
  assert.equal(fal.classify("runner_server_error", 500, "").retryable, true);
  assert.equal(fal.fatalFromTask({ code: "bad_request", message: "User is locked. Reason: Exhausted balance" })?.fatal, true);
  assert.equal(fal.fatalFromTask({ code: "internal_server_error", message: "model error" }), null);
});

test("fal input (H3 Max schema): reference_image_urls in order, numeric duration, ratio only without a first frame, extra fields", () => {
  const base = { model: "minimax/h3-max/reference-to-video", prompt: "p", seconds: 10, resolution: "768P", ratio: "9:16" };
  const refs = [1, 2, 3].map((n) => ({ url: `u${n}`, role: "reference_image" }));
  assert.deepEqual(fal.falInput({ ...base, images: refs, extra: { prompt_expansion_mode: "disabled" } }), {
    prompt: "p", duration: 10, reference_image_urls: ["u1", "u2", "u3"], resolution: "768P", aspect_ratio: "9:16", prompt_expansion_mode: "disabled",
  });
  assert.deepEqual(fal.falInput({ ...base, image: { url: "f", role: "first_frame" } }), { prompt: "p", duration: 10, image_url: "f", resolution: "768P" });
  assert.deepEqual(fal.falInput({ ...base, image: { url: "f", role: "first_frame" }, extra: { imageField: "start_image_url" } }), { prompt: "p", duration: 10, start_image_url: "f", resolution: "768P" });
  assert.throws(() => fal.falInput({ ...base, model: "" }), /needs a model id/);
});

test("fal H3 Max price: requested seconds x resolution price + reference tokens above 4,096", () => {
  assert.equal(referenceTokens(1280, 960), 1376);
  assert.equal(referenceTokens(720, 1280), 1824);
  assert.equal(referenceTokens(1000, 1000), 1024);
  assert.equal(referenceTokens(1000, 1200), 1376); // between listed ratios: the larger count
  assert.throws(() => referenceTokens(300, 1000), /outside the 2:5-5:2 range/);
  const m = "minimax/h3-max/reference-to-video";
  // the paid test: shoe = 3 photos (3 x 1,376 = 4,128 tokens, 32 over), food = 1 photo (1,824)
  assert.equal(fal.cost({ model: m, resolution: "768P", seconds: 10, imageInfo: [{ width: 1280, height: 960 }, { width: 1280, height: 960 }, { width: 960, height: 1280 }] }), 0.8006);
  assert.equal(fal.cost({ model: m, resolution: "768P", seconds: 10, imageInfo: [{ width: 720, height: 1280 }] }), 0.8);
  assert.equal(fal.cost({ model: m, resolution: "480P", seconds: 10 }), 0.5);
  assert.throws(() => fal.cost({ model: m, resolution: "2K", seconds: 10 }), /no price known for fal model .* at 2K/);
});

test("prices: known table, per-second override, unknown models refused (budgets can't under-count)", () => {
  assert.equal(fal.cost({ model: "o/m/e", seconds: 6, usdPerSecond: 0.1 }), 0.6);
  assert.throws(() => fal.cost({ model: "o/m/e", seconds: 6 }), /no price known for fal model/);
});
