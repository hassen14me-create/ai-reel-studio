# The shipped playbook plans a video with few, long shots (its `shots_total`, `shot_min_s` and `hero_in_hook` numbers, punch-in and transition off). A test of something
# else (a caller's own transition, a short length, the hero shot, the old quick pace) plans with the older pacing instead: the shipped file with those numbers put back
# (and no effects: the version-8 storyboard has its own tests, tests/test_fx.py).
# conftest.py does that for every test outside SHIPPED_PLAYBOOK (it points playbook.DEFAULT_PATH at this copy); a test can also set
# cfg["director"]["multi"]["playbook"]["path"] = legacy_playbook().
import os
import re
import tempfile

from studio.director import playbook as PB

SHIPPED = PB.DEFAULT_PATH                      # (read when this module is first imported: before any test points DEFAULT_PATH at the copy)
OLD = {"shots_total": "0", "shot_min_s": "0", "hero_in_hook": "no", "detail_shots": "2-3", "punch_in": "yes", "drop_transition": "yes", "moves_hook": "pull_back, push_in",
       "hook_styles": "kinetic, pop, stamp, calligraphy", "effects": "no",             # (the effects of version 8 are off, and the hook styles are the ones before the phrase)
       "table_layers": "no", "turntable": "no"}                                            # (and so are the 3D moves: tests/test_depth.py plans with the shipped numbers)
_path = []


def legacy_text():
    text = open(SHIPPED, encoding="utf-8").read()
    for name, value in OLD.items():
        text, n = re.subn(r"(?m)^(\s*-\s*%s\s*:\s*).*$" % name, lambda m: m.group(1) + value, text)
        assert n == 1, name
    return text


def legacy_playbook():
    """The path of a copy of the shipped playbook with the older pacing (made once per process)."""
    if not _path:
        d = tempfile.mkdtemp()
        p = os.path.join(d, "playbook-legacy.md")
        open(p, "w", encoding="utf-8").write(legacy_text())
        _path.append(p)
    return _path[0]
