const st = $input.first().json.status;
const tries = $runIndex + 1;
const go = st === 'COMPLETED' ? 'done' : st === 'FAILED' || st === 'ERROR' ? 'fail' : tries >= 40 ? 'fail' : 'wait';
return [{ json: { go, status: st ?? null, tries } }];
