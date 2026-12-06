# The HTTP around api.py: 127.0.0.1 only, one shared secret in a header (constant-time compare), JSON in and out, multipart for uploads. Standard library.
#   python -m studio.service.run            (the launcher starts exactly this; see service/README.md)
import hmac
import json
import logging
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .api import Api, Request
from .media import ApiError, parse_multipart, save_upload

log = logging.getLogger("studio.service")


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, api, settings, secret):
        if not secret:
            raise ValueError("no shared secret: set the environment variable %s" % settings["secret_env"])
        if settings["host"] not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("the service listens on this computer only (host 127.0.0.1)")
        self.api, self.settings, self.secret = api, settings, secret.encode("utf-8")
        super().__init__((settings["host"], settings["port"]), Handler)


class Handler(BaseHTTPRequestHandler):
    server_version = "reel-studio"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):                    # one line per request, no headers, no bodies (the secret is in a header)
        log.info("%s %s", self.address_string(), fmt % args)

    def _send(self, status, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _authorized(self):
        got = (self.headers.get(self.server.settings["header"]) or "").encode("utf-8")
        return hmac.compare_digest(got, self.server.secret)

    def _read(self):
        """The request body as a Request: JSON, or multipart (text fields are JSON when they parse, else strings; files are saved)."""
        n = int(self.headers.get("Content-Length") or 0)
        if n > self.server.settings["max_body_mb"] * 1024 * 1024:
            raise ApiError(413, "too_big", "the body is over %d MB" % self.server.settings["max_body_mb"])
        body = self.rfile.read(n) if n else b""
        ctype = self.headers.get("Content-Type") or ""
        if ctype.startswith("multipart/form-data"):
            media, fields, files = self.server.api.media, {}, {}
            folder = media.new_upload_dir()
            for i, (name, filename, data) in enumerate(parse_multipart(ctype, body)):
                if filename is not None:
                    files.setdefault(name, []).append((filename, save_upload(media, folder, filename, data, i)))
                else:
                    text = data.decode("utf-8", "replace")
                    try:
                        parsed = json.loads(text)
                    except ValueError:
                        parsed = text
                    if name == "spec" and isinstance(parsed, dict):
                        fields.update(parsed)
                    else:
                        fields[name] = parsed
            return Request(fields, files)
        if not body.strip():
            return Request({}, {})
        try:
            return Request(json.loads(body.decode("utf-8")), {})
        except ValueError:
            raise ApiError(400, "bad_json", "the body is not valid JSON")

    def _route(self, method):
        path = self.path.split("?")[0].rstrip("/") or "/"
        api = self.server.api
        if method == "GET" and path == "/health":
            return {"ok": True}
        if method == "GET" and path == "/catalogue":
            return api.catalogue()
        m = re.fullmatch(r"/render/([A-Za-z0-9-]+)", path)
        if method == "GET" and m:
            return api.render_status(m.group(1))
        routes = {"/photos/check": api.photos_check, "/photos/fit": api.photos_fit, "/media/folder": api.media_folder, "/text/check": api.text_check, "/cutout": api.cutout, "/render": api.render}
        if path in routes:
            if method != "POST":
                raise ApiError(405, "method_not_allowed", "%s takes POST" % path)
            result = routes[path](self._read())
            return (202, result) if path == "/render" else result
        raise ApiError(404, "not_found", "no such endpoint")

    def _handle(self, method):
        try:
            if not self._authorized():
                self.close_connection = True              # (the body was not read: do not reuse the connection)
                return self._send(401, {"error": {"code": "unauthorized", "message": "missing or wrong %s header" % self.server.settings["header"]}})
            r = self._route(method)
            status, body = r if isinstance(r, tuple) else (200, r)
            self._send(status, body)
        except ApiError as e:
            self.close_connection = True
            self._send(e.status, e.body())
        except Exception as e:                              # a bug: the caller gets a plain 500, the log gets the trace
            log.exception("unhandled error in %s %s", method, self.path)
            self.close_connection = True
            self._send(500, {"error": {"code": "internal", "message": "%s: %s" % (type(e).__name__, str(e)[:300])}})

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")
