// Delete finished jobs, unused prep-cache entries and inbox files older than JOB_TTL_DAYS, and posts not edited for
// POSTS_TTL_DAYS.
import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";
import { config } from "./config.js";
import { listJobs, forgetJob, jobDir } from "./jobs.js";

const DAY = 24 * 3600 * 1000;

async function olderThan(p, ms) {
  try {
    return Date.now() - (await fsp.stat(p)).mtimeMs > ms;
  } catch {
    return false;
  }
}

export async function cleanup(log = console.log) {
  const ttl = config.jobTtlDays * DAY;
  let jobs = 0;
  let cache = 0;
  let inbox = 0;
  for (const job of listJobs()) {
    if (job.status !== "done" && job.status !== "failed") continue;
    if (Date.now() - Date.parse(job.finishedAt || job.createdAt) <= ttl) continue;
    await fsp.rm(jobDir(job.id), { recursive: true, force: true });
    forgetJob(job.id);
    jobs++;
  }
  // prep cache: JOB_TTL_DAYS; generated MiniMax shots cost money, so they live GEN_CACHE_TTL_DAYS (30)
  for (const [dir, keep] of [[config.cacheDir, ttl], [config.genCacheDir, config.genCacheTtlDays * DAY]]) {
    if (!fs.existsSync(dir)) continue;
    for (const name of await fsp.readdir(dir)) {
      const p = path.join(dir, name);
      // interrupted preps/downloads leave .tmp-* dirs; drop those after a day
      if (await olderThan(p, name.includes(".tmp-") ? DAY : keep)) {
        await fsp.rm(p, { recursive: true, force: true });
        cache++;
      }
    }
  }
  let designs = 0;
  if (fs.existsSync(config.designsDir)) {
    for (const name of await fsp.readdir(config.designsDir)) {
      const p = path.join(config.designsDir, name);
      if (await olderThan(p, ttl)) {
        await fsp.rm(p, { recursive: true, force: true });
        designs++;
      }
    }
  }
  // a post's folder (its versions) lives POSTS_TTL_DAYS after its last edit (post.json is rewritten by every edit)
  let posts = 0;
  if (fs.existsSync(config.postsDir)) {
    for (const name of await fsp.readdir(config.postsDir)) {
      const p = path.join(config.postsDir, name);
      const f = path.join(p, "post.json");
      if (await olderThan(fs.existsSync(f) ? f : p, config.postsTtlDays * DAY)) {
        await fsp.rm(p, { recursive: true, force: true });
        posts++;
      }
    }
  }
  if (fs.existsSync(config.inboxDir)) {
    for (const ent of await fsp.readdir(config.inboxDir, { recursive: true, withFileTypes: true })) {
      if (!ent.isFile()) continue;
      const p = path.join(ent.parentPath ?? ent.path, ent.name);
      if (await olderThan(p, ttl)) {
        await fsp.rm(p, { force: true });
        inbox++;
      }
    }
  }
  if (jobs || cache || inbox || designs) log(`cleanup: removed ${jobs} job(s), ${cache} cache entr(ies), ${inbox} inbox file(s), ${designs} design(s) older than ${config.jobTtlDays} days`);
  if (posts) log(`cleanup: removed ${posts} post(s) not edited for ${config.postsTtlDays} days`);
  return { jobs, cache, inbox, designs, posts };
}
