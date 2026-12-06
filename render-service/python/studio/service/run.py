# Start the service: python -m studio.service.run [--config file.json]
# The shared secret is read from the environment variable the settings name (REEL_SERVICE_KEY); without it the service does not start.
# GROQ_API_KEY (vision and the director's plan) is read from the environment too, by the code that needs it; neither is ever logged.
import argparse
import logging
import os
import subprocess
import sys
import threading

from .. import config as cfgmod
from . import media
from .api import Api
from .server import Server


def _exit_with(parent_pid):
    """The launcher is this process's parent: when it is gone (even killed, so its own clean-up never ran), stop this process and everything it started (the
    render's Node and Python workers). Windows only; on another system nothing is watched."""
    if os.name != "nt" or not parent_pid:
        return
    import ctypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x00100000, False, int(parent_pid))                   # SYNCHRONIZE
    if not h:
        return os._exit(0)

    def watch():
        k.WaitForSingleObject(ctypes.c_void_p(h), 0xFFFFFFFF)
        logging.getLogger("studio.service").info("the launcher is gone: stopping")
        subprocess.run(["taskkill", "/PID", str(os.getpid()), "/T", "/F"], capture_output=True)
        os._exit(0)
    threading.Thread(target=watch, name="parent-watch", daemon=True).start()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m studio.service.run")
    ap.add_argument("--config", help="another service config file (default: studio/service/config.json)")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s", stream=sys.stderr)
    settings = media.load(a.config)
    # the table-without-the-dish and the gate numbers of each picture (storyboard/depth.py): made once by the director's check and read by the render's own process, and again by a
    # redo or a variety render of the same pictures (a few hundred ms a picture; the render's Node and Python workers inherit this variable)
    os.environ.setdefault("STORYBOARD_DEPTH_CACHE", os.path.join(settings["state_dir"], "depth-cache"))
    _exit_with(os.environ.get("REEL_PARENT_PID"))
    secret = os.environ.get(settings["secret_env"], "")
    try:
        server = Server(Api(settings, cfgmod.load()), settings, secret)
    except (ValueError, OSError) as e:
        print("the service did not start: %s" % e, file=sys.stderr)
        return 2
    logging.getLogger("studio.service").info("listening on http://%s:%d, media folder %s", settings["host"], server.server_address[1], settings["media_dir"])
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.api.close()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
