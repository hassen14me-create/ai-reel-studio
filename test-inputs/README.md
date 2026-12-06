# TEST INPUTS ONLY — not part of the engine

This folder holds inputs for Stage 2.5 paid tests: prompt files and test photos supplied by Hassan.

- The engine never reads this folder. It is outside the render-service Docker build context, so nothing here ships in the image.
- No prompt wording lives in the engine. Each shot prompt is an input (`--prompt-file` for `bin/reel-shots.mjs`, the `prompt` field in A2's API). The engine fills in only `{product}` and `{seconds}`; any other `{placeholder}` is an error.
- Photos are git-ignored here (client material). Prompt files may be committed.

The paid-test task list is `tasks-paidtest1.json`. For a VPS test, these files are copied (with Hassan's OK) to `/opt/render-v2/data/inbox/test-inputs/`, and `reel-shots.mjs` finds them by inbox-relative path, e.g. `--prompt-file test-inputs/prompt-1.txt`.
