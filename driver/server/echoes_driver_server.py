"""echoes_driver_server - the HTTP server and job queue behind the Echoes Driver add-in.

Architecture
------------
* HTTP threads only *enqueue* jobs and read job state. They never call the Fusion API.
* A Fusion CustomEvent (``EchoesDriverJob``) wakes Fusion's main thread, which calls
  :meth:`DriverServer.process_next_job`; that is the only place Fusion is touched.
* ``wait: false`` returns a job id at once; poll ``GET /api/result/<id>``.
  ``timeout`` bounds how long an HTTP call waits, not the job. Jobs cannot be cancelled.

Security
--------
The server binds 127.0.0.1 only. Every route except ``GET /api/health`` needs the
per-session token (header ``X-Echoes-Token``, constant-time compare); POST bodies must be
``application/json``; the ``Host`` header must be 127.0.0.1:<port> or localhost:<port>
(defeats DNS rebinding); no CORS header is ever sent and OPTIONS is refused, so a web
page in the user's browser can neither read nor trigger anything. The Host and token
checks use the request headers only and run BEFORE any POST body is read, so an
unauthenticated caller cannot make the server buffer a body (after the refusal is sent, at
most REFUSED_DRAIN_BYTES are read and discarded so the client receives the answer). ``/api/exec`` runs only when
config.json holds ``"allow_exec": true`` (a real JSON boolean; anything else is refused at
start); ``POST /api/reload`` (re-imports the driver's code, a developer tool) is gated the
same way. Request values are passed to jobs as data and are never interpolated into Python
source.

Limits: bodies up to MAX_BODY_BYTES, a socket read timeout per connection
(SOCKET_READ_TIMEOUT_S), at most MAX_CONCURRENT_REQUESTS requests handled at once (503
beyond that) and at most MAX_QUEUED_JOBS waiting jobs (429 beyond that).

Document safety: ``generate`` and ``clear`` only ever act on a document the driver created
(owner attribute on the root component). There is no override; a ``force`` key is refused.

This module imports in a plain Python process (``adsk`` is only imported inside job
handlers), which is what makes the offline tests possible.
"""

import contextlib
import hmac
import http.server
import importlib
import json
import logging
import os
import re
import secrets
import socket
import sys
import threading
import time
import traceback
import uuid
from urllib.parse import urlsplit

import echoes_client as _client
from echoes_families import (CONTROL_KEYS, PANEL_BUILD_NOTE, ApiError, EchoesParams,  # noqa: F401
                             Families, discover_models, generate_unsupported, model_constants,
                             payload_header, verify_payload)

__version__ = "0.1.0"
NAME = "echoes-driver"
EVENT_ID = "EchoesDriverJob"
MAX_BODY_BYTES = 8 * 1024 * 1024
SOCKET_READ_TIMEOUT_S = 15.0         # per connection: a client that stops sending is dropped
MAX_CONCURRENT_REQUESTS = 32         # HTTP requests handled at once; more get 503
MAX_QUEUED_JOBS = 64                 # jobs waiting for Fusion's main thread; more get 429
REFUSED_DRAIN_BYTES = 64 * 1024      # see _drain_refused
REFUSED_DRAIN_S = 0.5
KEEP_FINISHED_JOBS = 200
MAX_STDOUT_CHARS = 1_000_000
MAX_LOG_LINES = 5000
FOCUS_TIMEOUT_S = 60
FOCUS_GHOST_RANGE = (0.0, 0.6)
TOKEN_HEADER = "X-Echoes-Token"

_JOB_RE = re.compile(r"^[A-Za-z0-9_-]+$")

EXEC_DISABLED = ("exec is disabled: config key \"allow_exec\" is not true in the driver's config.json. "
                 "To enable it, run `echoes install --exec` (or set \"allow_exec\": true) and restart "
                 "Fusion. Anything that holds the token can then run Python inside Fusion.")
FORCE_REFUSED = ("'force' is not supported: the driver never builds into or clears a document it "
                 "did not create, and there is no override. Remove the 'force' key and work in a "
                 "driver-owned scratch document (`echoes generate <model_id>`, POST /api/documents "
                 "{\"action\": \"ensure\", \"name\": ..., \"token\": ...}, or "
                 "driver.ensure_scratch(\"<name>\") in a payload).")
RELOAD_DISABLED = ("reload is disabled: it re-imports the driver's Python code inside Fusion, so it is "
                   "gated like /api/exec and config key \"allow_exec\" is not true. Enable exec with "
                   "`echoes install --exec` and restart Fusion, or stop and run EchoesDriver in "
                   "Utilities > Add-Ins to load new add-in code.")
RELOAD_UNSUPPORTED = ("reload is not available: the add-in hosting this server registered no reload "
                      "hook. Stop and run EchoesDriver in Utilities > Add-Ins, or restart Fusion.")
NOT_OWNED_HINT = ("Nothing was changed. Work in a driver-owned scratch document instead: run "
                  "`echoes generate <model_id>` (it creates and activates one), or POST "
                  "/api/documents {\"action\": \"ensure\", \"name\": ..., \"token\": ...}, or call "
                  "driver.ensure_scratch(\"<name>\") in a payload; then repeat the request. "
                  "There is no override for a document the driver does not own.")


NOTHING_TO_CLEAR = "Nothing to clear: no Echoes scratch document for this design is open."


def scratch_document(model_id):
    """(name, token) of the driver-owned scratch document a model is built in.

    The panel's Generate and Clear buttons use it, and it MUST stay equal to what
    `echoes generate <model_id>` sends (cli/echoes.py, cmd_generate), so the panel and the
    CLI share one scratch document per model instead of piling up windows. A test pins both.
    """
    return "echoes_%s" % model_id, uuid.uuid5(uuid.NAMESPACE_URL, "echoes-cli/" + model_id).hex


FOCUS_NOT_OWNED = ("refusing to change the focus view: the active document was not created by the "
                   "driver, or it has been saved (a saved document is the user's). Every focus switch, including Off, changes body opacity or visibility, and "
                   "an area switch also adds review bodies and a named view, so it runs only in a "
                   "driver-owned document. Nothing was changed. GET /api/focus still reads the state. "
                   "There is no override.")


BUILD_NOTE = ("Fixed design, built by the family's own build and checks. Takes several minutes "
              "in Fusion.")
BUILD_EXEC_DISABLED = ("Build runs the family's own build payload, like `echoes verify`, so it needs "
                       "exec: run `python cli/echoes.py install --exec`, then restart Fusion.")


def family_dir(entry):
    return os.path.join(entry["root"], entry["family"])


def panel_kind(entry):
    """How the panel offers a model: "generate" (sliders + Generate), "build" (the model refuses
    the generic Generate but its family ships a verify payload: one-click Build), or None (the
    panel leaves it out)."""
    if generate_unsupported(entry["path"]) is None:
        return "generate"
    return "build" if verify_payload(family_dir(entry)) else None


def model_listing(entry):
    """One model as /api/models and `echoes models` show it: ``generate`` says whether the
    generic Generate builds it; when it does not, ``generate_hint`` is the model's own reason
    (GENERATE_UNSUPPORTED) and ``generate_command`` the first `echoes ...` command it names, and
    ``build`` is "verify" when its family's own payload builds it (``build_command``)."""
    reason = generate_unsupported(entry["path"])
    out = {"id": entry["id"], "family": entry["family"], "source": entry["source"],
           "generate": reason is None}
    if reason is not None:
        out["generate_hint"] = reason
        command = re.search(r"`(echoes [^`]+)`", reason)
        if command:
            out["generate_command"] = command.group(1)
        if verify_payload(family_dir(entry)):
            out["build"] = "verify"
            out["build_command"] = "echoes verify %s" % entry["family"]
    return out


def verify_summary(verdict):
    """What the panel says about a build payload's VERIFY verdict -> {"state", "message", "errors"}.

    state: "pass"; "failed" (checks ran and some failed); "refused" (the payload stopped before
    any check ran, e.g. a stale plan snapshot; its own message names the fix); "no_verify"."""
    if not isinstance(verdict, dict):
        return {"state": "no_verify", "errors": [],
                "message": "The build ended without a VERIFY line, so nothing is proven. See the job log."}
    errors = [str(e) for e in (verdict.get("errors") or [])]
    gates = (verdict.get("metrics") or {}).get("gates") if isinstance(verdict.get("metrics"), dict) else None
    gates = gates if isinstance(gates, dict) else {}
    passed = sum(1 for v in gates.values() if v is True)
    if verdict.get("pass") is True and not errors:
        counts = " (%d of %d)" % (passed, len(gates)) if gates else ""
        return {"state": "pass", "errors": [], "message": "Built and checked: all checks passed%s." % counts}
    if not gates:
        first = errors[0] if errors else "the payload reported pass: false without a reason"
        return {"state": "refused", "errors": errors[:3], "message": "Not built: %s" % first}
    failed = len(gates) - passed or len(errors)
    return {"state": "failed", "errors": errors[:3],
            "message": "Built, but %d check%s failed." % (failed, "" if failed == 1 else "s")}


class _TeeOut:
    """Write to the job's stdout and keep a copy (the build payload's VERIFY line is read back)."""

    def __init__(self, first):
        self.first, self.parts = first, []

    def write(self, s):
        self.parts.append(s)
        return self.first.write(s)

    def flush(self):
        pass


# ============================================================================ focus requests
def focus_request_payload(body, method):
    """Validate an /api/focus request BEFORE a job is queued -> (payload, None) | (None, error)."""
    if method == "GET":
        return {"action": "get"}, None
    body = body or {}
    area, overlay, on, ghost = body.get("area"), body.get("overlay"), body.get("on"), body.get("ghost")
    component = body.get("component")
    bad_ghost = ghost is not None and (isinstance(ghost, bool) or not isinstance(ghost, (int, float))
                                       or not FOCUS_GHOST_RANGE[0] <= ghost <= FOCUS_GHOST_RANGE[1])
    if component is not None:
        if not isinstance(component, str) or not component.strip():
            return None, "'component' must be a non-empty string (a component name or 'off'), got %r" % (component,)
        if area is not None or overlay is not None or on is not None:
            return None, "'component' cannot be combined with 'area' / 'overlay' / 'on'"
        if bad_ghost:
            return None, "'ghost' must be a number in 0..0.6 (the ghost opacity), got %r" % (ghost,)
        return {"action": "set", "component": component.strip(),
                "ghost": float(ghost) if ghost is not None else None}, None
    if area is None and overlay is None and ghost is None:
        return None, ("POST /api/focus needs 'area' (a declared area name or 'off'), 'overlay' + 'on' "
                      "and / or 'ghost' (0..0.6) - or 'component' (a declared component name or 'off')")
    if bad_ghost:
        return None, "'ghost' must be a number in 0..0.6 (the ghost opacity), got %r" % (ghost,)
    if area is not None and (not isinstance(area, str) or not area.strip()):
        return None, "'area' must be a non-empty string (an area name or 'off'), got %r" % (area,)
    if overlay is not None and (not isinstance(overlay, str) or not overlay.strip()):
        return None, "'overlay' must be a non-empty string, got %r" % (overlay,)
    if overlay is not None and not isinstance(on, bool):
        return None, "'on' must be true or false with 'overlay', got %r" % (on,)
    if overlay is None and on is not None:
        return None, "'on' needs 'overlay'"
    return {"action": "set", "area": area.strip() if area is not None else None,
            "overlay": overlay.strip() if overlay is not None else None, "on": on,
            "ghost": float(ghost) if ghost is not None else None}, None


# ============================================================================ job logging
class _JobLogHandler(logging.Handler):
    """Copies records of the ``EchoesLogger`` logger into the running job's log lines."""

    def __init__(self, server):
        super().__init__(logging.INFO)
        self.server = server

    def emit(self, record):
        try:
            self.server._append_log(self.format(record))
        except Exception:
            pass


class _TeeStringIO:
    """Bounded stdout sink. A running job's partial output is read from it on demand
    (see ``DriverServer.view``), so writes stay O(1)."""

    def __init__(self, server, job):
        self._server, self._job, self._buf = server, job, []
        self._size = 0
        self._dropped = 0

    def write(self, s):
        if not s:
            return 0
        room = MAX_STDOUT_CHARS - self._size
        if room > 0:
            self._buf.append(s[:room])
            self._size += min(len(s), room)
        self._dropped += max(0, len(s) - max(room, 0))
        return len(s)

    def flush(self):
        pass

    def getvalue(self):
        text = "".join(self._buf)
        if self._dropped:
            text += "\n[stdout truncated: %d more characters dropped]\n" % self._dropped
        return text


# ============================================================================ the server
class DriverServer:
    """Job queue + HTTP server. One instance per Fusion process."""

    def __init__(self, app, config=None, ops_dir=None, state_dir=None, token=None):
        self.app = app
        self.config = dict(config or {})
        self.ops_dir = ops_dir
        self.state_dir = state_dir or _client.config_dir()
        self.log_dir = os.path.join(self.state_dir, "logs")
        self.token = token or secrets.token_urlsafe(32)
        self.families = Families(self.config.get("families_roots") or [], ops_dir,
                                 libraries=self.config.get("libraries"),
                                 extra_paths=self.config.get("extra_paths"))
        # Raises ValueError on a malformed config (for example "allow_exec": "false"): the
        # server must not start on a guess. Exec runs only on an explicit JSON true.
        _client.validate_config(self.config)
        self.allow_exec = self.config.get("allow_exec", False) is True
        self.read_timeout_s = SOCKET_READ_TIMEOUT_S
        self.max_concurrent_requests = MAX_CONCURRENT_REQUESTS
        self.max_queued_jobs = MAX_QUEUED_JOBS
        self.render_dir = self.config.get("render_dir") or os.path.join(self.state_dir, "renders")
        self.on_job_finished = None          # callable(job) on the main thread (palette bridge)
        self.on_progress = None              # callable(dict) on the main thread (palette status)
        self._last_pump = 0.0
        self.on_diagnostic = None            # callable(str): add-in log for queue problems
        # Queue health counters, reported by GET /api/queue. "fires" are wake-ups sent to
        # Fusion's main thread, "events" are the ones the add-in actually received.
        self.stats = {"fires": 0, "fire_errors": 0, "events": 0, "last_fire_error": None}
        self.port = None
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._jobs = {}
        self._queue = []
        self._processing = False
        self._current = None
        self._httpd = None
        self._thread = None
        self._stop = False
        self._log_handler = None
        self._start_time = None
        # Identity of this server instance (set by start()): `echoes reload` compares it before
        # and after to prove that a NEW server answers, not the old one.
        self.start_id = None
        # Developer reload (POST /api/reload). The add-in sets on_reload_request to a callable
        # that only fires its reload CustomEvent (safe from an HTTP thread, like _fire). The
        # restart itself runs on Fusion's main thread, outside this server and its job queue.
        self.on_reload_request = None
        self.reload_state = None     # {"status": "requested"|"refused"|"failed", ...} of this instance
        self.reload_info = None      # set by the add-in on the NEW server after an in-place reload

    # ------------------------------------------------------------------ queue
    def enqueue(self, job_type, payload=None, reply=None):
        """Add a job and wake the main thread. Returns the job id.

        Raises ApiError(429) when ``max_queued_jobs`` jobs are already waiting."""
        job_id = uuid.uuid4().hex[:8]
        job = {"id": job_id, "job_id": job_id, "type": job_type, "payload": payload or {},
               "status": "queued", "result": None, "logs": [], "error": None, "status_code": None,
               "stdout": "", "progress": None, "log_file": None, "reply": reply,
               "created": time.time(), "finished": None}
        with self._lock:
            if len(self._queue) >= self.max_queued_jobs:
                raise ApiError(429, "job queue is full (%d jobs waiting, limit %d): nothing was "
                                    "queued. Wait for running work to finish (GET /api/queue), "
                                    "then retry once." % (len(self._queue), self.max_queued_jobs))
            self._jobs[job_id] = job
            self._queue.append(job_id)
        self._fire("")
        return job_id

    def _fire(self, data):
        self.stats["fires"] += 1
        try:
            # The return value is not a delivery signal (Fusion returns False for events that
            # are then delivered normally), so only an exception counts as a failure.
            self.app.fireCustomEvent(EVENT_ID, data)
        except Exception as exc:
            self.stats["fire_errors"] += 1
            self.stats["last_fire_error"] = str(exc)
            if self.on_diagnostic is not None:
                try:
                    self.on_diagnostic("could not wake Fusion's main thread: %s" % exc)
                except Exception:
                    pass

    def pump(self, min_interval_s=0.2):
        """Let Fusion repaint and handle input in the middle of a long job, so the window
        does not look frozen. Call it between build steps (``progress()`` calls it for you;
        payloads can call ``driver.pump()``). Fusion cannot be pumped *inside* one native
        feature, so a single slow feature still blocks for its own duration.

        The user can click while the window is live, so the active document is compared
        across the pump: if it changed, the job fails loudly instead of building into
        whatever document is now in front."""
        now = time.time()
        if now - self._last_pump < min_interval_s:
            return
        self._last_pump = now
        try:
            import adsk
        except ImportError:                 # plain Python (offline tests): nothing to pump
            return
        before = self.app.activeDocument
        adsk.doEvents()
        after = self.app.activeDocument
        if before is not None and after != before:
            raise ApiError(409, "the active document changed while the job was running (%r -> %r): "
                                "job stopped so it cannot build into the wrong document" % (
                                    getattr(before, "name", None), getattr(after, "name", None)))

    def queue_state(self):
        """Queue snapshot for /api/health: never touches Fusion, safe on the HTTP thread."""
        with self._lock:
            job = self._current
            running = None
            if job is not None:
                running = {"job_id": job["id"], "type": job["type"],
                           "seconds": round(time.time() - job["created"], 1)}
            return {"queued": len(self._queue), "max_queued": self.max_queued_jobs,
                    "running": running, "stats": dict(self.stats)}

    def pending(self):
        with self._lock:
            return len(self._queue) + (1 if self._processing else 0)

    def request_reload(self):
        """Reserve the one in-place reload of this instance -> None, or raise ApiError.

        Refused (nothing changed) while a job runs or waits, or when a reload was already
        requested. The caller answers the HTTP request first and only then calls
        ``fire_reload()``: the server cannot answer once the main thread has torn it down."""
        if not self.allow_exec:
            raise ApiError(403, RELOAD_DISABLED)
        if self.on_reload_request is None:
            raise ApiError(501, RELOAD_UNSUPPORTED)
        with self._lock:
            busy = len(self._queue) + (1 if self._processing else 0)
            if busy:
                raise ApiError(409, "refusing to reload: %d job(s) running or queued (GET /api/queue). "
                                    "Nothing was changed; wait for them to finish, then retry once." % busy)
            if self.reload_state and self.reload_state.get("status") == "requested":
                raise ApiError(409, "a reload of this server was already requested; wait for the new "
                                    "server (a new start_id in server.json and GET /api/reload)")
            self.reload_state = {"status": "requested", "at": time.time()}

    def fire_reload(self):
        """Wake the add-in's reload handler (HTTP thread). A failure is recorded, never raised."""
        try:
            self.on_reload_request()
        except Exception as exc:
            with self._lock:
                self.reload_state = {"status": "failed", "at": time.time(),
                                     "error": "could not wake Fusion's main thread: %s" % exc}
            if self.on_diagnostic is not None:
                try:
                    self.on_diagnostic("reload: could not fire the reload event: %s" % exc)
                except Exception:
                    pass

    def _append_log(self, line):
        with self._lock:
            job = self._current
            if job is not None and len(job["logs"]) < MAX_LOG_LINES:
                job["logs"].append(str(line))

    def view(self, job):
        """Public JSON view of a job (the payload, which may be large, is left out)."""
        with self._lock:
            out = {k: job.get(k) for k in ("id", "job_id", "type", "status", "result", "error",
                                           "stdout", "logs", "progress", "log_file",
                                           "created", "finished")}
            tee = job.get("_tee")
            if job["status"] == "running" and tee is not None:
                out["stdout"] = tee.getvalue()
            return out

    def get_job(self, job_id):
        with self._lock:
            job = self._jobs.get(job_id)
            return self.view(job) if job else None

    def wait(self, job_id, timeout):
        """Block (HTTP thread) until the job is terminal or ``timeout`` s pass -> job | None."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                job = self._jobs.get(job_id)
                if job is None:
                    return None
                if job["status"] in ("done", "error"):
                    return job
                left = deadline - time.monotonic()
                if left <= 0:
                    return None
                self._cond.wait(min(left, 0.5))

    def _evict(self):
        """Keep the newest KEEP_FINISHED_JOBS finished jobs; queued/running are never evicted."""
        with self._lock:
            finished = [j for j in self._jobs.values() if j["status"] in ("done", "error")]
            if len(finished) <= KEEP_FINISHED_JOBS:
                return
            finished.sort(key=lambda j: (j["finished"] or 0, j["created"]))
            for job in finished[:len(finished) - KEEP_FINISHED_JOBS]:
                self._jobs.pop(job["id"], None)
                if job.get("log_file"):
                    try:
                        os.remove(job["log_file"])
                    except OSError:
                        pass

    def process_next_job(self):
        """Run the next queued job. Called on Fusion's main thread by the CustomEvent."""
        with self._lock:
            if self._processing or not self._queue:
                return
            job = self._jobs.get(self._queue.pop(0))
            if job is None:
                return
            self._processing = True
            self._current = job
            job["status"] = "running"
        stdout = _TeeStringIO(self, job)
        job["_tee"] = stdout

        def progress(msg, pct=None):
            with self._lock:
                job["progress"] = {"msg": str(msg), "pct": None if pct is None else float(pct)}
            print("PROGRESS: %s%s" % (msg, "" if pct is None else " (%.0f%%)" % pct))
            if self.on_progress is not None:
                try:
                    self.on_progress({"job_id": job["id"], "type": job["type"], "msg": str(msg),
                                      "pct": None if pct is None else float(pct),
                                      "seconds": round(time.time() - job["created"], 1)})
                except Exception:
                    pass
            self.pump()

        def log(msg):
            self._append_log(msg)

        status = "error"
        try:
            with contextlib.redirect_stdout(stdout):
                result = self._run(job, log, progress)
            job["result"] = result
            status = "done"
        except ApiError as exc:
            job["error"], job["status_code"], status = exc.message, exc.status, "error"
            stdout.write("\n[API ERROR] %s\n" % exc.message)
        except BaseException:
            job["error"] = traceback.format_exc()
            status = "error"
            stdout.write("\n[API ERROR]\n%s\n" % job["error"])
        finally:
            job["stdout"] = stdout.getvalue()
            job["finished"] = time.time()
            with self._lock:
                self._current = None
            # Written before the job is marked terminal so a waiter always sees log_file.
            self._write_log_file(job, status)
            with self._lock:
                job.pop("_tee", None)
                self._processing = False
                job["status"] = status
                more = bool(self._queue)
                self._cond.notify_all()
        self._evict()
        if self.on_job_finished is not None:
            try:
                self.on_job_finished(self.view(job) | {"reply": job.get("reply")})
            except Exception:
                pass
        if more:
            self._fire("")

    def _write_log_file(self, job, status):
        try:
            os.makedirs(self.log_dir, exist_ok=True)
            path = os.path.join(self.log_dir, "job_%s.txt" % job["id"])
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("=== Echoes Driver job %s (%s) ===\nStatus: %s\n" % (job["id"], job["type"], status))
                code = job["payload"].get("code") if isinstance(job["payload"], dict) else None
                if code:
                    fh.write("\nCode:\n%s\n" % code)
                if job["error"]:
                    fh.write("\nError:\n%s\n" % job["error"])
                fh.write("\nStdout:\n%s\n\nLogs (%d lines):\n" % (job["stdout"], len(job["logs"])))
                for line in job["logs"]:
                    fh.write("  %s\n" % line)
            job["log_file"] = path
        except OSError:
            pass

    # ------------------------------------------------------------------ job bodies
    def _ops(self, name):
        if self.ops_dir and self.ops_dir not in sys.path:
            sys.path.append(self.ops_dir)
        return importlib.import_module(name)

    def _active_design(self):
        import adsk.core
        import adsk.fusion
        design = adsk.fusion.Design.cast(self.app.activeProduct)
        if design is None:
            raise ApiError(409, "no active Fusion design is open")
        return design

    def _run(self, job, log, progress):
        kind, payload = job["type"], job["payload"]
        handler = getattr(self, "_job_%s" % kind, None)
        if handler is None:
            raise ApiError(400, "unknown job type %r" % kind)
        if kind in ("exec", "scratch_build"):
            return handler(payload, log, progress)
        return handler(payload)

    def _job_exec(self, payload, log, progress):
        if not self.allow_exec:
            raise ApiError(403, EXEC_DISABLED)
        return self._exec_code(payload.get("code", ""), "<echoes-exec>", log, progress)

    def _exec_code(self, code, label, log, progress):
        """Run Python with the exec globals (exec jobs and the panel's Build share them)."""
        env = {"__builtins__": __builtins__, "app": self.app, "log": log, "progress": progress,
               "driver": self, "ops_dir": self.ops_dir,
               "families_roots": list(self.families.families_roots)}
        try:
            import adsk
            import adsk.core
            import adsk.fusion
            env.update(adsk=adsk, adsk_core=adsk.core, adsk_fusion=adsk.fusion)
        except ImportError:
            pass
        exec(compile(code, label, "exec"), env)
        value = env.get("_result")
        try:
            json.dumps(value)
            return value
        except (TypeError, ValueError):
            return str(value)

    def _generate_preflight(self, payload):
        """Checks that need no document -> (model_id, entry, module, class)."""
        if "force" in payload:
            raise ApiError(400, FORCE_REFUSED)
        model_id = payload.get("model_id")
        entry, mod, cls = self.families.load_model(model_id)
        # A family whose build cannot run through this route says so in its model module
        # (GENERATE_UNSUPPORTED = "<why, and what to run instead>", a string literal). It is
        # reported before anything else, and nothing is built. The same reader decides what the
        # panel lists (generate_unsupported); the imported module must agree with it.
        unsupported = generate_unsupported(entry["path"])
        if bool(unsupported) != bool(getattr(mod, "GENERATE_UNSUPPORTED", None)):
            raise ApiError(500, "GENERATE_UNSUPPORTED in %s is not a plain module-level string "
                                "literal (the source says %r, the imported module %r). Nothing was "
                                "built." % (entry["path"], unsupported, getattr(mod, "GENERATE_UNSUPPORTED", None)))
        if unsupported:
            raise ApiError(501, "generate is not available for %s: %s Nothing was built."
                                % (model_id, unsupported))
        return model_id, entry, mod, cls

    def _job_generate(self, payload):
        model_id, entry, mod, cls = self._generate_preflight(payload)
        design = self._active_design()
        # Models clear the root component before building (BaseModel.start_generation),
        # so generating into a document the driver did not create would wipe user work.
        # There is deliberately no way around this check.
        document_ops = self._ops("document_ops")
        _group, token, _created = document_ops._owner_of(design)
        if token is None:
            raise ApiError(409, "refusing to generate: the active document was not created "
                                "by the driver, or it has been saved (a saved document is the "
                                "user's), and building clears it. " + NOT_OWNED_HINT)
        overrides = {k: v for k, v in payload.items() if k not in CONTROL_KEYS}
        if cls is None:
            raise ApiError(500, "no BaseModel subclass found in %s, and the module declares no "
                                "GENERATE_UNSUPPORTED reason" % entry["path"])
        params = self.families.make_params(model_id, overrides)
        model = cls(design.rootComponent)
        if payload.get("clear_before_gen"):
            model.clear_all()
        ok = model.build_artifact(params)
        if ok is False:
            raise RuntimeError("build_artifact returned False for %s" % model_id)
        result = {"model_id": model_id, "built": True}
        if params.unknown_keys:
            result["ignored_keys"] = sorted(params.unknown_keys)
        return result

    def _job_clear(self, payload):
        if "force" in payload:
            raise ApiError(400, FORCE_REFUSED)
        design = self._active_design()
        document_ops = self._ops("document_ops")
        group, token, _created = document_ops._owner_of(design)
        if token is None:
            raise ApiError(409, "refusing to clear: the active document was not created by the "
                                "driver, or it has been saved (a saved document is the user's). "
                                + NOT_OWNED_HINT)
        base_model = self._ops("base_model")
        model = None
        if payload.get("model_id"):
            _entry, _mod, cls = self.families.load_model(payload["model_id"])
            model = cls(design.rootComponent) if cls else None
        if model is None:
            model = base_model.BaseModel(design.rootComponent)
        if model.clear_all() is False:
            raise RuntimeError("clear_all reported failure; see the job log")
        return {"cleared": True, "owner_group": group}

    # The panel's Generate and Clear buttons. Each is ONE job, so "make the scratch document
    # current, then build or clear it" runs as one step on Fusion's main thread: no other
    # job can run in between and change the active document. Neither weakens a guard: the
    # build and the clear still go through _job_generate / _job_clear and their `_owner_of`
    # test on the active document. There is no HTTP route for these job types.
    def _job_scratch_generate(self, payload):
        model_id = self._generate_preflight(payload)[0]   # refusals that need no window come first
        document_ops = self._ops("document_ops")
        name, token = scratch_document(model_id)
        group = document_ops.DEFAULT_GROUP
        try:
            info = document_ops.ensure_owned_document(self.app, group, token, name)
            document_ops.require_owned_active(self.app, group, token)
        except document_ops.DocumentOwnershipError as exc:
            raise ApiError(409, "Could not open the Echoes scratch document for %s, so nothing "
                                "was built: %s" % (model_id, exc))
        result = self._job_generate(payload)
        result.update(document=info["name"], document_created=info["created"])
        return result

    def _job_scratch_clear(self, payload):
        model_id = payload.get("model_id")
        self.families.find(model_id)                      # a bad or unknown id fails loudly
        document_ops = self._ops("document_ops")
        _name, token = scratch_document(model_id)
        group = document_ops.DEFAULT_GROUP
        try:
            doc, _design, _skipped = document_ops.find_owned(self.app, group, token)
            if doc is None:                               # never create a document to clear it
                return {"cleared": False, "message": NOTHING_TO_CLEAR}
            document_ops.activate_owned(self.app, doc, group, token)
        except document_ops.DocumentOwnershipError as exc:
            raise ApiError(409, "Nothing was cleared: %s" % exc)
        result = self._job_clear({"model_id": model_id})
        result.update(document=doc.name)
        return result

    # The panel's Build: ONE job that runs the family's own verify payload exactly as
    # `echoes verify <family>` sends it (same resolution rule, same header, same exec globals).
    # The payload makes its own driver-owned scratch document. Gated like exec: it runs code.
    def _job_scratch_build(self, payload, log, progress):
        if not self.allow_exec:
            raise ApiError(403, BUILD_EXEC_DISABLED)
        model_id = payload.get("model_id")
        entry = self.families.find(model_id)
        if panel_kind(entry) != "build":
            raise ApiError(400, "%s is not a one-click build: its family ships no verify payload, or "
                                "the generic Generate builds it. Nothing was built." % model_id)
        path = verify_payload(family_dir(entry))
        with open(path, "r", encoding="utf-8") as fh:
            code = payload_header(path) + fh.read()
        tee = _TeeOut(sys.stdout)
        with contextlib.redirect_stdout(tee):
            self._exec_code(code, path, log, progress)
        try:
            verdict = _client.parse_verify("".join(tee.parts))
        except ValueError as exc:
            verdict = {"pass": False, "errors": [str(exc)]}
        return {"model_id": model_id, "family": entry["family"], "payload": path,
                "verify": verdict, "summary": verify_summary(verdict)}

    def active_job(self, kind, model_id):
        """Id of a queued or running job of ``kind`` for ``model_id``, else None."""
        with self._lock:
            for job in self._jobs.values():
                if (job["type"] == kind and job["status"] in ("queued", "running")
                        and (job["payload"] or {}).get("model_id") == model_id):
                    return job["id"]
        return None

    def _job_schema(self, payload):
        return {"schema": self.families.schema(payload["model_id"])}

    def _job_document(self, payload):
        document_ops = self._ops("document_ops")
        action = payload.get("action")
        group = payload.get("group") or document_ops.DEFAULT_GROUP
        try:
            return self._document_action(document_ops, action, group, payload)
        except document_ops.DocumentOwnershipError as exc:
            # 409: the request was understood and refused; nothing was activated or closed.
            raise ApiError(409, str(exc))

    def _document_action(self, document_ops, action, group, payload):
        if action == "ensure":
            if not payload.get("token"):
                raise ValueError("'token' field required for action 'ensure'")
            if not payload.get("name"):
                raise ValueError("'name' field required for action 'ensure'")
            return document_ops.ensure_owned_document(
                self.app, group, payload["token"], payload["name"],
                payload.get("design_type", "parametric"))
        if action == "list":
            return {"group": group, "documents": document_ops.list_documents(self.app)}
        if action == "close":
            if not payload.get("token"):
                raise ValueError("'token' field required for action 'close'")
            return document_ops.close_owned_document(self.app, group, payload["token"],
                                                     bool(payload.get("save", False)))
        raise ValueError("unknown 'action' %r for a document job (expected 'ensure', 'list' "
                         "or 'close')" % (action,))

    def _job_focus(self, payload):
        """The ONE dispatch point of every focus request (HTTP route and palette card).

        Reading the state ("get") is open on any document. Every write ("set": an area,
        an overlay, the ghost value, a component, and Off) runs only when the active
        document is driver-owned, by the same `_owner_of` test as generate and clear.
        """
        focus_ops = importlib.reload(self._ops("focus_ops"))
        action = (payload or {}).get("action") or "get"
        if action == "get":
            return focus_ops.run_request(self.app, payload)
        design = self._active_design()
        _group, token, _created = self._ops("document_ops")._owner_of(design)
        if token is None:
            raise ApiError(409, FOCUS_NOT_OWNED)
        # the design that was checked is the design that is written: run_request never reads
        # app.activeProduct again for its writes, and refuses when the active document moved.
        try:
            return focus_ops.run_request(self.app, payload, design=design)
        except focus_ops.FocusTargetChanged as exc:
            raise ApiError(409, str(exc))

    def _job_export_render(self, payload):
        render_dir = payload.get("render_dir") or self.render_dir
        if not isinstance(render_dir, str):
            raise ApiError(400, "'render_dir' must be a string")
        os.makedirs(render_dir, exist_ok=True)
        path = os.path.join(render_dir, "render_%d.png" % int(time.time() * 1000))
        viewport = self.app.activeViewport
        if viewport is None:
            raise ApiError(409, "no active viewport")
        if not viewport.saveAsImageFile(path, 0, 0):
            raise RuntimeError("saveAsImageFile returned False for %s" % path)
        return {"path": path}

    def _job_measure(self, payload):
        design = self._active_design()
        root = design.rootComponent
        t1, t2 = payload.get("target1"), payload.get("target2")

        def find(name):
            for i in range(root.occurrences.count):
                occ = root.occurrences.item(i)
                if occ.name == name:
                    return occ
                for j in range(occ.component.bRepBodies.count):
                    if occ.component.bRepBodies.item(j).name == name:
                        return occ.component.bRepBodies.item(j)
            for i in range(root.bRepBodies.count):
                if root.bRepBodies.item(i).name == name:
                    return root.bRepBodies.item(i)
            return None

        e1, e2 = find(t1), find(t2)
        if e1 is None or e2 is None:
            raise ApiError(400, "could not find entities: target1=%r (found: %s), target2=%r "
                                "(found: %s)" % (t1, e1 is not None, t2, e2 is not None))
        value = self.app.measureManager.measureMinimumDistance(e1, e2).value
        return {"distance_cm": value, "distance_mm": value * 10.0}

    def _job_introspect(self, payload):
        import adsk.fusion
        design = self._active_design()
        root = design.rootComponent
        bodies, joints = [], []

        def body_info(body, comp_name):
            try:
                bb = body.boundingBox
                lo, hi = bb.minPoint, bb.maxPoint
                return {"name": body.name, "parent_component": comp_name, "volume_cm3": body.volume,
                        "bbox_mm": {"x": round((hi.x - lo.x) * 10, 2), "y": round((hi.y - lo.y) * 10, 2),
                                    "z": round((hi.z - lo.z) * 10, 2)},
                        "min_point": [round(v * 10, 2) for v in (lo.x, lo.y, lo.z)],
                        "max_point": [round(v * 10, 2) for v in (hi.x, hi.y, hi.z)]}
            except Exception as exc:
                return {"name": body.name, "parent_component": comp_name,
                        "error": "failed to query bounding box: %s" % exc}

        def walk(comp, comp_name):
            for i in range(comp.bRepBodies.count):
                bodies.append(body_info(comp.bRepBodies.item(i), comp_name))
            for coll, kind in ((comp.joints, "Joint"), (comp.asBuiltJoints, "AsBuiltJoint")):
                for i in range(coll.count):
                    j = coll.item(i)
                    joints.append({"name": j.name, "type": kind, "is_valid": j.isValid,
                                   "occurrence_one": j.occurrenceOne.name if j.occurrenceOne else "Root",
                                   "occurrence_two": j.occurrenceTwo.name if j.occurrenceTwo else "Root"})
            for i in range(comp.occurrences.count):
                occ = comp.occurrences.item(i)
                walk(occ.component, occ.name)

        walk(root, root.name)
        parametric = design.designType == adsk.fusion.DesignTypes.ParametricDesignType
        return {"design_type": "parametric" if parametric else "direct",
                "root_component": root.name, "brep_bodies_count": len(bodies),
                "mesh_bodies_count": root.meshBodies.count, "bodies": bodies, "joints": joints}

    # ------------------------------------------------------------------ payload helpers
    def ensure_scratch(self, name, group=None, design_type="parametric"):
        """Create or reuse the driver-owned scratch document ``name`` and activate it.

        For verify payloads: ``driver.ensure_scratch("my_family_verify")``. The owner token
        is derived from the name, so the same name always finds the same document.
        """
        document_ops = self._ops("document_ops")
        return document_ops.ensure_owned_document(
            self.app, group or document_ops.DEFAULT_GROUP, "scratch-%s" % name, name, design_type)

    def scratch_design(self, info=None):
        """The ACTIVE design, proven driver-owned, for a payload that is about to build.

        ``design = driver.scratch_design(driver.ensure_scratch("my_family_verify"))``. With
        ``info`` (the result of ``ensure_scratch``) the active document must be exactly that
        document. Raises ``DocumentOwnershipError`` otherwise; nothing is changed.
        """
        document_ops = self._ops("document_ops")
        info = info or {}
        design, _group, _token = document_ops.require_owned_active(
            self.app, info.get("group"), info.get("token"))
        return design

    def load_model(self, model_id):
        """-> (module, model_class) with the family's modules freshly reloaded."""
        _entry, mod, cls = self.families.load_model(model_id)
        return mod, cls

    def make_params(self, model_id, **overrides):
        """Parameter object from the schema defaults plus ``overrides``."""
        return self.families.make_params(model_id, overrides)

    # ------------------------------------------------------------------ lifecycle
    def start(self, port=None, host="127.0.0.1"):
        """Bind, write server.json, start serving. Returns the port actually bound."""
        if port is None:
            port = _client.configured_port(self.config)
        handler = _make_handler(self)
        httpd = _BoundedHTTPServer((host, int(port)), handler,
                                   max_concurrent=self.max_concurrent_requests)
        httpd.timeout = 0.5
        self._httpd = httpd
        self.port = httpd.server_address[1]
        self._stop = False
        self._start_time = time.time()
        self.start_id = uuid.uuid4().hex[:12]
        self._write_server_json()
        self._log_handler = _JobLogHandler(self)
        logging.getLogger("EchoesLogger").addHandler(self._log_handler)
        logging.getLogger("EchoesLogger").setLevel(logging.INFO)

        def serve():
            while not self._stop:
                try:
                    httpd.handle_request()
                except Exception:
                    if self._stop:
                        break

        self._thread = threading.Thread(target=serve, daemon=True, name="EchoesDriverServer")
        self._thread.start()
        return self.port

    def _write_server_json(self):
        os.makedirs(self.state_dir, exist_ok=True)
        path = os.path.join(self.state_dir, "server.json")
        tmp = path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"port": self.port, "token": self.token, "pid": os.getpid(),
                       "start_id": self.start_id, "started": self._start_time}, fh)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)

    def stop(self):
        """Stop serving. Never blocks for long and never raises."""
        self._stop = True
        try:
            if self._log_handler:
                logging.getLogger("EchoesLogger").removeHandler(self._log_handler)
        except Exception:
            pass
        if self._thread:
            self._thread.join(timeout=2)
        try:
            if self._httpd:
                self._httpd.server_close()
        except Exception:
            pass
        try:
            os.remove(os.path.join(self.state_dir, "server.json"))
        except OSError:
            pass
        self._httpd = self._thread = None


# ============================================================================ HTTP layer
def _drain_refused(sock):
    """Close politely after refusing a request whose body was not read.

    The answer is already sent. Closing a socket that still holds unread bytes makes some
    systems reset the connection, and the client then loses the answer (it would see
    "connection aborted" instead of the 401). So the write side is closed and at most
    REFUSED_DRAIN_BYTES are read and thrown away, for at most REFUSED_DRAIN_S. Nothing
    read here is kept, parsed or acted on."""
    try:
        sock.shutdown(socket.SHUT_WR)
        sock.settimeout(0.1)
        left, end = REFUSED_DRAIN_BYTES, time.monotonic() + REFUSED_DRAIN_S
        while left > 0 and time.monotonic() < end:
            chunk = sock.recv(min(left, 16384))
            if not chunk:
                break
            left -= len(chunk)
    except OSError:
        pass


class _BoundedHTTPServer(http.server.ThreadingHTTPServer):
    """ThreadingHTTPServer that handles at most ``max_concurrent`` requests at once.

    A connection beyond the limit gets a short JSON 503 written straight from the accept
    thread (nothing is read from it) and is closed, so a flood of connections cannot grow
    an unbounded number of threads."""

    daemon_threads = True
    request_queue_size = 32

    def __init__(self, address, handler, max_concurrent):
        self.max_concurrent = int(max_concurrent)
        self._slots = threading.BoundedSemaphore(self.max_concurrent)
        self.rejected = 0
        super().__init__(address, handler)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            self.rejected += 1
            self._refuse(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

    def _refuse(self, request):
        raw = json.dumps({"ok": False, "error": "server busy: %d requests are already being "
                          "handled. Retry once after a pause; do not retry in a loop."
                          % self.max_concurrent}).encode("utf-8")
        head = ("HTTP/1.0 503 Service Unavailable\r\nContent-Type: application/json\r\n"
                "Content-Length: %d\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n"
                % len(raw)).encode("ascii")
        try:
            request.settimeout(1.0)
            request.sendall(head + raw)
            _drain_refused(request)
        except OSError:
            pass
        finally:
            self.shutdown_request(request)


def _make_handler(server):
    class Handler(http.server.BaseHTTPRequestHandler):
        server_version = "EchoesDriver"
        sys_version = ""
        # socketserver.StreamRequestHandler.setup() applies this to the connection, so a
        # client that connects and then stops sending cannot hold a handler thread.
        timeout = server.read_timeout_s

        def log_message(self, fmt, *args):
            pass

        # -- responses (never any Access-Control-* header)
        def _json(self, data, status=200):
            try:
                raw = json.dumps(data, indent=2, default=str).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(raw)
            except OSError:
                pass

        def send_error(self, code, message=None, explain=None):
            self._json({"ok": False, "error": message or "HTTP %d" % code}, code)

        def _fail(self, status, message):
            self._json({"ok": False, "error": message}, status)

        # -- dispatch
        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def do_OPTIONS(self):
            self._dispatch("OPTIONS")

        def _method_not_allowed(self):
            self._dispatch("OTHER")

        do_PUT = do_DELETE = do_PATCH = do_HEAD = _method_not_allowed

        def _dispatch(self, method):
            # One request per connection. A request refused below may leave an unread body
            # on the socket, so the connection is never reused.
            self.close_connection = True
            self._body_read = method != "POST"
            try:
                # Host and token are checked from the headers alone. The POST body is read
                # only after both passed (see _read_raw below).
                host = (self.headers.get("Host") or "").lower()
                allowed = ("127.0.0.1:%d" % server.port, "localhost:%d" % server.port)
                if host not in allowed:
                    return self._fail(403, "forbidden Host header")
                if method == "OPTIONS":
                    return self._fail(403, "CORS preflight is not supported")
                if method == "OTHER":
                    return self._fail(405, "method not allowed")
                path = urlsplit(self.path).path
                if method == "GET" and path == "/api/health":
                    return self._json({"ok": True, "name": NAME, "version": __version__,
                                       "pending": server.pending()})
                supplied = (self.headers.get(TOKEN_HEADER) or "").encode("utf-8")
                if not hmac.compare_digest(supplied, server.token.encode("utf-8")):
                    return self._fail(401, "missing or wrong %s header" % TOKEN_HEADER)
                if method == "GET" and path == "/api/queue":
                    # Answered on the HTTP thread (no Fusion call), so it still works when
                    # the main thread is busy or is not receiving wake-ups.
                    return self._json(dict({"ok": True}, **server.queue_state()))
                body = {}
                if method == "POST":
                    ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                    if ctype != "application/json":
                        return self._fail(415, "Content-Type must be application/json")
                    raw = self._read_raw()
                    if raw is None:
                        return
                    if raw.strip():
                        try:
                            body = json.loads(raw.decode("utf-8"))
                        except (ValueError, UnicodeDecodeError) as exc:
                            return self._fail(400, "malformed JSON: %s" % exc)
                        if not isinstance(body, dict):
                            return self._fail(400, "the JSON body must be an object")
                self._route(method, path, body)
            except ApiError as exc:
                self._fail(exc.status, exc.message)
            except TimeoutError:
                self._fail(408, "the request body did not arrive within %s s" % self.timeout)
            except Exception as exc:
                self._fail(500, "%s: %s" % (type(exc).__name__, exc))
            finally:
                if not self._body_read:
                    _drain_refused(self.connection)

        def _read_raw(self):
            """The POST body, or None after answering an error. Only called once the Host
            and token checks passed."""
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                self._fail(400, "bad Content-Length")
                return None
            if length < 0 or length > MAX_BODY_BYTES:
                self._fail(413, "request body too large (max %d bytes)" % MAX_BODY_BYTES)
                return None
            raw = self.rfile.read(length) if length else b""
            self._body_read = len(raw) == length
            if len(raw) != length:
                self._fail(400, "request body is shorter than its Content-Length "
                                "(%d of %d bytes)" % (len(raw), length))
                return None
            return raw

        # -- routes
        def _route(self, method, path, body):
            if method == "GET":
                if path == "/api/models":
                    return self._json({"ok": True, "models": [
                        model_listing(m) for m in server.families.models()]})
                if path.startswith("/api/schema/"):
                    model_id = path[len("/api/schema/"):]
                    server.families.find(model_id)             # 400 / 404 before queueing
                    return self._run_job("schema", {"model_id": model_id}, True, 60, "schema")
                if path.startswith("/api/result/"):
                    job_id = path[len("/api/result/"):]
                    job = server.get_job(job_id) if _JOB_RE.match(job_id) else None
                    if job is None:
                        return self._fail(404, "job %s not found" % job_id)
                    return self._json(job)
                if path == "/api/documents":
                    return self._run_job("document", {"action": "list"}, True, 60)
                if path == "/api/focus":
                    return self._focus({}, "GET")
                if path == "/api/introspect":
                    return self._run_job("introspect", {}, True, 60)
                if path == "/api/reload":
                    # Answered on the HTTP thread: what this instance knows about reloads.
                    return self._json({"ok": True, "start_id": server.start_id,
                                       "started": server._start_time, "version": __version__,
                                       "reload_state": server.reload_state,
                                       "reload_info": server.reload_info})
            elif method == "POST":
                wait = body.get("wait", True)
                timeout = body.get("timeout")
                if not isinstance(wait, bool):
                    return self._fail(400, "'wait' must be true or false")
                if timeout is not None and (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
                                            or timeout <= 0):
                    return self._fail(400, "'timeout' must be a positive number of seconds")
                if path == "/api/reload":
                    server.request_reload()         # 403 / 409 / 501 here: nothing changed
                    self._json({"ok": True, "reloading": True, "start_id": server.start_id,
                                "version": __version__,
                                "message": "reload requested: the new server writes a new token and "
                                           "start_id to server.json; GET /api/reload with that "
                                           "token answers its start_id"})
                    # The answer is written; only now is the main thread asked to tear this
                    # server down (stop() closes the listening socket before the new one binds).
                    server.fire_reload()
                    return None
                if path == "/api/exec":
                    if not server.allow_exec:
                        return self._fail(403, EXEC_DISABLED)
                    if not isinstance(body.get("code"), str) or not body["code"]:
                        return self._fail(400, "'code' field required (a non-empty string)")
                    return self._run_job("exec", {"code": body["code"]}, wait, timeout or 300)
                if path == "/api/generate":
                    params = body.get("params", body)
                    if not isinstance(params, dict):
                        return self._fail(400, "'params' must be an object")
                    if "force" in body or "force" in params:
                        return self._fail(400, FORCE_REFUSED)
                    if "model_id" not in params:
                        return self._fail(400, "model_id required")
                    server.families.find(params["model_id"])
                    return self._run_job("generate", dict(params), wait, timeout or 300)
                if path == "/api/clear":
                    if "force" in body:
                        return self._fail(400, FORCE_REFUSED)
                    model_id = body.get("model_id")
                    if model_id is not None:
                        server.families.find(model_id)
                    return self._run_job("clear", {"model_id": model_id}, wait, timeout or 60)
                if path == "/api/measure":
                    return self._run_job("measure", {"target1": body.get("target1"),
                                                     "target2": body.get("target2")}, wait, timeout or 60)
                if path == "/api/export_render":
                    return self._run_job("export_render", {"render_dir": body.get("render_dir")},
                                         wait, timeout or 60)
                if path == "/api/documents":
                    action = body.get("action", "list")
                    if action not in ("ensure", "list", "close"):
                        return self._fail(400, "'action' must be one of ensure, list, close (got %r)" % (action,))
                    payload = {k: v for k, v in body.items() if k not in CONTROL_KEYS}
                    payload["action"] = action
                    return self._run_job("document", payload, wait, timeout or 60)
                if path == "/api/focus":
                    return self._focus(body, "POST")
            self._fail(404, "not found: %s %s" % (method, path))

        def _run_job(self, kind, payload, wait, timeout, unwrap=None):
            job_id = server.enqueue(kind, payload)
            if not wait:
                return self._json({"ok": True, "job_id": job_id, "status": "queued",
                                   "poll_url": "/api/result/%s" % job_id})
            job = server.wait(job_id, timeout)
            if job is None:
                return self._json({"ok": False, "job_id": job_id, "status": "timeout",
                                   "message": "use GET /api/result/%s to check later" % job_id}, 504)
            view = server.view(job)
            if view["status"] == "error" and job.get("status_code"):
                view["ok"] = False
                return self._json(view, job["status_code"])
            if unwrap and view["status"] == "done":
                return self._json(dict(view["result"], ok=True, job_id=job_id))
            return self._json(view)

        def _focus(self, body, method):
            payload, err = focus_request_payload(body, method)
            if err:
                return self._fail(400, err)
            wait = body.get("wait", True)
            job_id = server.enqueue("focus", payload)
            if wait is False:
                return self._json({"ok": True, "job_id": job_id, "status": "queued",
                                   "poll_url": "/api/result/%s" % job_id})
            timeout = body.get("timeout", FOCUS_TIMEOUT_S)
            job = server.wait(job_id, timeout)
            if job is None:
                return self._json({"ok": False, "job_id": job_id, "status": "timeout",
                                   "error": "the focus job did not finish in %s s" % timeout}, 504)
            if job["status"] == "error":
                lines = [ln for ln in (job["error"] or "").strip().splitlines() if ln.strip()]
                msg = lines[-1] if lines else "focus job failed"
                return self._json({"ok": False, "error": msg, "errors": [msg], "job_id": job_id,
                                   "log_file": job.get("log_file")}, job.get("status_code") or 500)
            return self._json(dict(job["result"] or {}, job_id=job_id))

    return Handler
