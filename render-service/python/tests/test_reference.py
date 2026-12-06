# The reference reproduction: the engine's render of examples/dish2-reference.json must match the reference scripts' own output
# (15 stills identical, video PSNR inf, soundtrack samples identical). Takes about 4 minutes. Marked `reference`: not in the default run;
# run it when render code changed:   cd render-service/python && <venv python> -m pytest -m reference
# Needs the git-ignored reference-coded-video/ folder; skipped without it.
import glob
import os
import re
import subprocess
import sys
import tempfile
import unittest

PY = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REF = os.path.join(os.path.dirname(os.path.dirname(PY)), "reference-coded-video")
BASELINE = os.path.join(REF, "baseline")


@unittest.skipUnless(os.path.isdir(BASELINE), "reference-coded-video/ (git-ignored) is not here")
class Reproduction(unittest.TestCase):
    def test_the_reference_dish_reproduces_bit_for_bit(self):
        times = sorted(re.search(r"d2prev_([\d.]+)\.png$", f).group(1) for f in glob.glob(os.path.join(BASELINE, "d2prev_*.png")))
        self.assertTrue(times)
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            new = os.path.join(tmp, "new")
            r = subprocess.run([sys.executable, "render_storyboard.py", "render", "--storyboard", "examples/dish2-reference.json",
                                "--analysis", "examples/dish2.analysis.json", "--photo", os.path.join(REF, "dish", "gemini.jpg"),
                                "--profile", os.path.join(REF, "beit-alkhair", "profile.json"), "--out", new, "--frames", ",".join(times)],
                               cwd=PY, env=env, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
            c = subprocess.run([sys.executable, "compare_reference.py", "--baseline", BASELINE, "--new", new, "--out", os.path.join(tmp, "cmp")],
                               cwd=PY, env=env, capture_output=True, text=True, encoding="utf-8")
            out = c.stdout
            self.assertEqual(c.returncode, 0, out[-2500:] + c.stderr[-1500:])
            self.assertEqual(len(re.findall(r"^still .* identical$", out, re.M)), len(times), out[-2500:])
            self.assertIn("'average_psnr': 'inf'", out)
            self.assertIn("'identical': True", out)
            self.assertTrue(out.rstrip().endswith("OK"), out[-500:])


if __name__ == "__main__":
    unittest.main()
