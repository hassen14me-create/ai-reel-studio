// Video providers, swappable by name (today only fal). Each module exports the same interface:
//   name, label, isConfigured(), imageData(file), create(params) -> handle, wait(handle, opts),
//   refresh(handle), fatalFromTask(error), cost(params), timeoutMs()
import { config } from "../config.js";
import { UserError } from "../template.js";
import * as fal from "./fal.js";

const PROVIDERS = { fal };

export const providerNames = Object.keys(PROVIDERS);

export function getProvider(name = config.video.provider) {
  const p = PROVIDERS[name];
  if (!p) throw new UserError(`unknown provider "${name}" (${providerNames.join(", ")})`);
  return p;
}
