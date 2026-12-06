# The service's settings and its files: the one media folder n8n also writes to (a path in a request is inside it or it is refused), and uploads
# (multipart/form-data parts, saved under the state folder for that one request).
import json
import os
import re
import uuid
from email.parser import BytesParser
from email.policy import default as default_policy
from pathlib import Path

from .. import config as cfgmod

DEFAULT = Path(__file__).with_name("config.json")


class ApiError(Exception):
    """An error the caller is told about: HTTP status, a short machine code, an English reason."""

    def __init__(self, status, code, message, **details):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details

    def body(self):
        return {"error": {"code": self.code, "message": self.message, **self.details}}


def load(path=None):
    """The service's settings (service/config.json; REEL_SERVICE_CONFIG names another file; REEL_SERVICE_PORT and REEL_MEDIA_DIR override two values),
    with the media and state folders made absolute (relative to render-service/)."""
    s = json.loads(Path(path or os.environ.get("REEL_SERVICE_CONFIG") or DEFAULT).read_text(encoding="utf-8"))
    if os.environ.get("REEL_SERVICE_PORT"):
        s["port"] = int(os.environ["REEL_SERVICE_PORT"])
    if os.environ.get("REEL_MEDIA_DIR"):
        s["media_dir"] = os.environ["REEL_MEDIA_DIR"]
    for k in ("media_dir", "state_dir"):
        p = Path(s[k])
        s[k] = str(p if p.is_absolute() else cfgmod.SERVICE_DIR / p)
    return s


class Media:
    def __init__(self, settings):
        self.root = os.path.realpath(settings["media_dir"])
        self.state = os.path.realpath(settings["state_dir"])
        os.makedirs(self.root, exist_ok=True)
        os.makedirs(os.path.join(self.state, "uploads"), exist_ok=True)

    def inside(self, path):
        real = os.path.realpath(path)
        try:
            return os.path.commonpath([real, self.root]) == self.root
        except ValueError:                       # another drive
            return False

    def resolve(self, ref, what="file"):
        """A path from a request -> the real path of an existing file inside the media folder (relative to it, or absolute inside it)."""
        if not isinstance(ref, str) or not ref.strip():
            raise ApiError(400, "bad_path", "%s: a path inside the media folder" % what)
        p = ref if os.path.isabs(ref) else os.path.join(self.root, ref)
        if not self.inside(p):
            raise ApiError(400, "path_outside_media", "%s: the path is outside the media folder" % what)
        if not os.path.isfile(p):
            raise ApiError(404, "file_not_found", "%s: there is no file at that path in the media folder" % what)
        return os.path.realpath(p)

    def new_upload_dir(self):
        d = os.path.join(self.state, "uploads", uuid.uuid4().hex[:12])
        os.makedirs(d)
        return d

    def relative(self, path):
        """The path as the media folder names it (forward slashes), or None when it is outside."""
        return os.path.relpath(path, self.root).replace("\\", "/") if self.inside(path) else None


def parse_multipart(content_type, body):
    """[(field name, file name or None, bytes)] of a multipart/form-data body."""
    raw = b"Content-Type: " + content_type.encode("latin-1") + b"\r\nMIME-Version: 1.0\r\n\r\n" + body
    msg = BytesParser(policy=default_policy).parsebytes(raw)
    if not msg.is_multipart():
        raise ApiError(400, "bad_multipart", "the body is not multipart/form-data")
    parts = []
    for p in msg.iter_parts():
        name = p.get_param("name", header="content-disposition")
        if not name:
            continue
        parts.append((name, p.get_filename(), p.get_payload(decode=True) or b""))
    return parts


def save_upload(media, folder, filename, data, index=0):
    """Write an uploaded file into the request's folder under a safe name; returns its path."""
    stem = re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(filename or "file"))[:80] or "file"
    path = os.path.join(folder, "%02d-%s" % (index, stem))
    with open(path, "wb") as f:
        f.write(data)
    return path
