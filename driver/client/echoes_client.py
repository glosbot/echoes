"""echoes_client - a small, stdlib-only client for the Echoes Driver HTTP API.

The driver runs inside Fusion 360 (see ``driver/addin``) and listens on
127.0.0.1 only. Every route except ``GET /api/health`` needs the per-session token the
server writes to ``server.json`` in the config directory; this module finds that file,
adds the token and the JSON content type, and turns failures into typed exceptions.

Typical use from a test session or a script::

    import echoes_client as ec
    job = ec.submit_exec(code)             # wait:false, returns a job id
    res = ec.wait_result(job)              # polls once per second, never hot-loops
    verdict = ec.parse_verify(res["stdout"])

Configuration helpers (``config_dir``, ``load_config`` ...) live here too so the CLI,
the add-in and the server agree on one definition. Everything is standard library.
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

DEFAULT_PORT = 18195
ADDIN_NAME = "EchoesDriver"
ENV_URL = "ECHOES_DRIVER_URL"
ENV_TOKEN = "ECHOES_DRIVER_TOKEN"
ENV_PORT = "ECHOES_DRIVER_PORT"
ENV_CONFIG_DIR = "ECHOES_DRIVER_CONFIG_DIR"
ENV_ADDINS_DIR = "ECHOES_DRIVER_ADDINS_DIR"


# ------------------------------------------------------------------------ exceptions
class DriverNotRunning(RuntimeError):
    """No server.json / nothing listening: Fusion or the EchoesDriver add-in is not up."""


class DriverError(RuntimeError):
    """The server answered with a non-2xx status. ``status`` and ``body`` carry the answer."""

    def __init__(self, status, body, message=None):
        self.status = status
        self.body = body
        if message is None:
            detail = body.get("error") if isinstance(body, dict) else None
            message = "HTTP %s: %s" % (status, detail if detail else body)
        super().__init__(message)


class DriverTimeout(RuntimeError):
    """A polled job did not reach a terminal state before the deadline."""


# ------------------------------------------------------------------------ config paths
def config_dir():
    """Per-user config directory (env ECHOES_DRIVER_CONFIG_DIR overrides, for tests)."""
    override = os.environ.get(ENV_CONFIG_DIR)
    if override:
        return override
    home = os.path.expanduser("~")
    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA") or os.path.join(home, "AppData", "Roaming")
        return os.path.join(base, "EchoesDriver")
    if sys.platform == "darwin":
        return os.path.join(home, "Library", "Application Support", "EchoesDriver")
    return os.path.join(home, ".config", "EchoesDriver")


def config_path():
    return os.path.join(config_dir(), "config.json")


def server_json_path():
    return os.path.join(config_dir(), "server.json")


def addins_dir():
    """Fusion's per-user AddIns folder (env ECHOES_DRIVER_ADDINS_DIR overrides)."""
    override = os.environ.get(ENV_ADDINS_DIR)
    if override:
        return override
    home = os.path.expanduser("~")
    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA") or os.path.join(home, "AppData", "Roaming")
        return os.path.join(base, "Autodesk", "Autodesk Fusion 360", "API", "AddIns")
    if sys.platform == "darwin":
        return os.path.join(home, "Library", "Application Support", "Autodesk",
                            "Autodesk Fusion 360", "API", "AddIns")
    return os.path.join(home, ".config", "Autodesk", "Autodesk Fusion 360", "API", "AddIns")


def load_config():
    """config.json as a dict, or {} when it does not exist. Malformed JSON raises."""
    path = config_path()
    if not os.path.isfile(path):
        return {}
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError("%s must contain a JSON object" % path)
    return data


#: Config keys that must be a real JSON boolean (true / false) when present.
BOOLEAN_CONFIG_KEYS = ("allow_exec",)


def validate_config(config):
    """Raise ValueError naming every malformed key; return ``config`` when it is sound.

    A boolean key must hold a JSON ``true`` or ``false``. A string such as ``"false"``,
    a number or null is refused instead of being read as either state."""
    if not isinstance(config, dict):
        raise ValueError("the driver config must be a JSON object, got %s" % type(config).__name__)
    bad = ["\"%s\" must be true or false (a JSON boolean, no quotes), got %s"
           % (key, json.dumps(config[key], default=str))
           for key in BOOLEAN_CONFIG_KEYS
           if key in config and not isinstance(config[key], bool)]
    if bad:
        raise ValueError("malformed driver config (%s): %s" % (config_path(), "; ".join(bad)))
    return config


def configured_port(config=None):
    """Port to serve / connect on: env ECHOES_DRIVER_PORT, else config, else 18195."""
    env = os.environ.get(ENV_PORT)
    if env:
        return int(env)
    config = load_config() if config is None else config
    return int(config.get("port", DEFAULT_PORT))


# ------------------------------------------------------------------------ transport
def endpoint():
    """``{"base_url": str, "token": str}`` for the running server.

    ECHOES_DRIVER_URL / ECHOES_DRIVER_TOKEN override ``server.json``. Raises
    DriverNotRunning with a fix hint when no server has announced itself.
    """
    url = os.environ.get(ENV_URL)
    token = os.environ.get(ENV_TOKEN)
    if url and token:
        return {"base_url": url.rstrip("/"), "token": token}
    path = server_json_path()
    if not os.path.isfile(path):
        raise DriverNotRunning(
            "no server.json at %s - Fusion 360 is not running, the EchoesDriver add-in is "
            "not installed or not started. Run `echoes doctor` for the fix." % path)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            info = json.load(fh)
        port = int(info["port"])
        file_token = str(info["token"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise DriverNotRunning("unreadable server.json at %s: %s" % (path, exc))
    return {"base_url": (url.rstrip("/") if url else "http://127.0.0.1:%d" % port),
            "token": token or file_token}


# Never route loopback traffic through a system proxy.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(method, path, body=None, timeout=30):
    """Send one request and return the decoded JSON object.

    Adds the token and, for bodies, ``Content-Type: application/json``. Raises
    DriverError on any non-2xx answer and DriverNotRunning when nothing is listening.
    """
    ep = endpoint()
    headers = {"X-Echoes-Token": ep["token"], "Accept": "application/json"}
    data = None
    if body is not None or method.upper() == "POST":
        data = json.dumps(body if body is not None else {}).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(ep["base_url"] + path, data=data, headers=headers,
                                 method=method.upper())
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        raise DriverError(exc.code, _decode(raw))
    except urllib.error.URLError as exc:
        raise DriverNotRunning("cannot reach %s: %s" % (ep["base_url"], exc.reason))
    except (ConnectionError, TimeoutError, OSError) as exc:
        raise DriverNotRunning("cannot reach %s: %s" % (ep["base_url"], exc))
    return _decode(raw)


def _decode(raw):
    text = raw.decode("utf-8", "replace") if raw else ""
    if not text.strip():
        return {}
    try:
        return json.loads(text)
    except ValueError:
        return {"raw": text}


def health(timeout=5):
    """``GET /api/health`` (the only route that needs no token)."""
    ep = endpoint()
    req = urllib.request.Request(ep["base_url"] + "/api/health", method="GET")
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            return _decode(resp.read())
    except urllib.error.HTTPError as exc:
        raise DriverError(exc.code, _decode(exc.read()))
    except (urllib.error.URLError, OSError) as exc:
        raise DriverNotRunning("cannot reach %s: %s" % (ep["base_url"], exc))


# ------------------------------------------------------------------------ jobs
def submit_exec(code, timeout=600):
    """Queue Python source for Fusion's main thread; returns the job id immediately."""
    res = call("POST", "/api/exec", {"code": code, "wait": False, "timeout": timeout})
    job_id = res.get("job_id")
    if not job_id:
        raise DriverError(200, res, "exec did not return a job_id: %r" % (res,))
    return job_id


def wait_result(job_id, deadline_s=900, poll_s=1.0):
    """Poll ``/api/result/<id>`` until the job is done or errored.

    One status request per poll interval; stops at the deadline with DriverTimeout. The
    job itself keeps running in Fusion (there is no cancellation), so on a timeout look
    at the job once more rather than retrying in a loop.
    """
    deadline = time.monotonic() + float(deadline_s)
    while True:
        res = call("GET", "/api/result/%s" % job_id)
        if res.get("status") in ("done", "error"):
            return res
        if time.monotonic() >= deadline:
            raise DriverTimeout("job %s still %r after %ss" % (job_id, res.get("status"),
                                                               deadline_s))
        time.sleep(poll_s)


_VERIFY_RE = re.compile(r"^VERIFY:(\{.*\})\s*$", re.MULTILINE)


def parse_verify(stdout):
    """The decoded ``VERIFY:{...}`` line of a payload's stdout, or None.

    A payload prints exactly one such line. More than one is ambiguous and raises
    ValueError rather than guessing which one counts.
    """
    if not stdout:
        return None
    found = _VERIFY_RE.findall(stdout)
    if not found:
        return None
    if len(found) > 1:
        raise ValueError("expected exactly one VERIFY line, found %d" % len(found))
    return json.loads(found[0])
