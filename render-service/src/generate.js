// One paid video task for the live reel path (src/auto) and the paid-test tool (bin/reel-shots), so the billing rules
// exist once: reserve the estimate -> create -> poll (provider timeout) -> download at once -> bill.
import { download } from "./inputs.js";
import { UserError } from "./template.js";
import { reserve, settle } from "./spend.js";

/** Download a finished task's clip now; if the URL already expired, re-query once for a fresh one. */
async function fetchClip(provider, handle, task, dest, trace) {
  try {
    return await download(task.url, dest);
  } catch (e) {
    const fresh = await provider.refresh(handle, { trace });
    if (!fresh?.url) throw e;
    return download(fresh.url, dest);
  }
}

const limitText = (ms) => (ms >= 120000 ? `${Math.round(ms / 60000)} min` : `${Math.round(ms / 1000)} s`);

/**
 * One paid video task:
 * reserve the estimate -> create -> poll (provider timeout) -> download at once -> bill.
 *  - the provider refused the request: no task exists, settled at $0; a fatal error (bad key, no
 *    balance) is thrown as is, anything else as "<slot>: <message>"
 *  - timeout: counted at the estimate (it may still be billed), throws
 *  - failed / cancelled: counted at the estimate (failure billing unconfirmed); fatal ones throw,
 *    others return { ok: false, reason } so the caller can regenerate
 *  - succeeded: billed at the reported seconds x price; download failure throws
 * `attempt` (the caller's attempt record) is kept up to date and saved through save().
 * `images` (or one `image`) are sent in order; `imageInfo` ([{ width, height }]) lets providers that bill
 * reference images by size (fal H3) price them. Returns { ok: true, file, usd, billedSeconds, taskId,
 * handle, meta } on success (meta: provider extras, e.g. fal's expanded_prompt and seed).
 */
export async function runVideoTask({ provider, attempt: a, save = async () => {}, log = () => {}, trace, reelId, slot, model, resolution, seconds, prompt, image, images, imageInfo, ratio, extra, usdPerSecond, dest, onCreated }) {
  const pv = provider;
  const list = images ?? (image ? [image] : []);
  const estUsd = pv.cost({ model, resolution, seconds, images: list.length, imageInfo, usdPerSecond });
  let rid;
  try {
    rid = reserve({ reelId, slot, kind: "video", model, estUsd, detail: { attempt: a.n, seconds, resolution, provider: pv.name } });
  } catch (e) {
    Object.assign(a, { status: "refused", error: e.message });
    throw e;
  }
  a.estUsd = estUsd;

  let handle;
  try {
    handle = await pv.create({ model, prompt, images: list, seconds, resolution, ratio, extra, trace });
  } catch (e) {
    settle(rid, { status: "not-created", usd: 0 }); // the API refused the request: no task exists, nothing billed
    Object.assign(a, { status: "error", error: e.message });
    if (e.fatal) throw e;
    throw new UserError(`${slot}: ${e.message}`);
  }
  const taskId = handle.id;
  a.taskId = taskId;
  await onCreated?.(handle);
  log(`${slot}: attempt ${a.n} ${pv.label} task ${taskId} created (estimate $${estUsd.toFixed(2)})`);
  await save();

  const task = await pv.wait(handle, {
    trace,
    onStatus: (t) => {
      a.status = t.status;
      save().catch(() => {});
    },
  });
  if (task.status === "timeout") {
    settle(rid, { status: "timeout", taskId }); // may still be billed: keep the estimate
    Object.assign(a, { status: "timeout", usd: estUsd });
    throw new UserError(`${slot}: ${pv.label} task ${taskId} did not finish within ${limitText(pv.timeoutMs())} (last status: ${task.lastStatus ?? "unknown"}); counted at the estimate`);
  }
  if (task.status !== "succeeded") {
    settle(rid, { status: task.status, taskId }); // failure billing unconfirmed: counted at the estimate
    const why = task.error ? `${task.error.code} ${task.error.message}` : task.status;
    Object.assign(a, { status: task.status, error: why, usd: estUsd });
    log(`${slot}: attempt ${a.n} ${task.status}: ${why}`);
    const fatalErr = pv.fatalFromTask(task.error);
    if (fatalErr) throw fatalErr;
    return { ok: false, reason: `generation ${task.status} (${why})`, taskId, handle };
  }

  // succeeded: download at once (URLs expire), then bill what the provider reports
  a.status = "downloading";
  await save();
  const billedSeconds = Number(task.billedSeconds ?? seconds);
  const usd = pv.cost({ model, resolution, seconds: billedSeconds, images: Number(task.imageCount ?? list.length), imageInfo, usdPerSecond });
  settle(rid, { status: "succeeded", usd, taskId });
  Object.assign(a, { usd, seconds: billedSeconds });
  try {
    await fetchClip(pv, handle, task, dest, trace);
  } catch (e) {
    Object.assign(a, { status: "error", error: `download failed: ${e.message}` });
    throw new UserError(`${slot}: ${pv.label} task ${taskId} succeeded but the clip could not be downloaded: ${e.message}`);
  }
  return { ok: true, file: dest, usd, billedSeconds, taskId, handle, meta: task.meta ?? null };
}
