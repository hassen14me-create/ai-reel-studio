# Storyboard videos: one full food photo, a virtual camera, Arabic text and callouts drawn with skia, and a soundtrack
# synthesized to the same timeline. A storyboard (JSON) says which blocks to show and for how long; the style (styles/*.json)
# holds the look, the limits and the sound. Built from the reference reel in reference-coded-video/ (render_dish2.py,
# audio_dish2.py, prep_photo.py), which the "dish2-reference" storyboard reproduces.
import os
import sys

# Pillow's raqm (Arabic shaping) looks for FriBiDi once, when its font module first loads, so on Windows the DLL's folder
# (<venv>/fribidi, or FRIBIDI_DIR) goes on PATH here, before anything imports PIL.ImageFont. Linux: libfribidi0.
if os.name == "nt":
    _fribidi = os.environ.get("FRIBIDI_DIR") or os.path.join(sys.prefix, "fribidi")
    if os.path.isdir(_fribidi) and _fribidi not in os.environ.get("PATH", ""):
        os.environ["PATH"] = _fribidi + os.pathsep + os.environ.get("PATH", "")
