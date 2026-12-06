# The one config file (config.json): the photo check's thresholds, the vision model and its limits, the owner-facing messages.
# STUDIO_CONFIG names another file (tests and experiments); a function that takes cfg takes a dict, so a test can change one number.
import json
import os
from pathlib import Path

DEFAULT_PATH = Path(__file__).with_name("config.json")
SERVICE_DIR = Path(__file__).resolve().parents[2]       # render-service/


def load(path=None):
    p = Path(path or os.environ.get("STUDIO_CONFIG") or DEFAULT_PATH)
    return json.loads(p.read_text(encoding="utf-8"))


def message(cfg, code, **values):
    """The owner-facing text for a reason code, in the config's language, with its numbers filled in."""
    texts = cfg["messages"][cfg.get("language", "en")]
    return texts[code].format(**values)
