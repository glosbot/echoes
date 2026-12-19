"""IceFinder_v0 - guarded Fusion session for the DEDICATED scratch document `IceFinder_v0_scratch`.

Transport: the public Echoes client (`driver/client/echoes_client.py`): endpoint + per-session token come from the driver's
server.json (never a hard-coded address); jobs go through POST /api/exec ONLY, always {"wait": false} + polling GET /api/result/<id>.

Rules enforced here:
  * never /api/generate, /api/clear, /api/export_render, /api/measure, /api/documents; no modal dialog in any payload (refused
    at build time)
  * a document-guard preamble finds the document whose root component carries attribute (ICEFINDER_V0, owner) == token,
    REFUSES to run in any other document (it never clears a document it does not own), activates ours, asserts
    ParametricDesignType and binds `design` / `root` to it.  Never closes, saves, deletes or re-activates any other document
  * own lock: atomic mkdir <SESSION_DIR>/lock with an owner token; never stolen because it is old; re-entry only for the
    same run_id with a dead pid and no non-terminal job
  * one job at a time; HTTP timeout is not cancellation: an overdue job becomes 'unknown', ONE bounded status check, then
    JobUnknown (lock kept, no further submissions until resolved)
  * restart detection on every poll (the server announces a new token when it restarts; the persisted baseline holds a
    fingerprint of it): jobs -> lost_restart, document -> lost
  * every payload (and its inner body) is written to <SESSION_DIR>/jobs/ and py_compiled before submission
  * fail-closed parsing: exactly one `VERIFY:{json}` line, pass literal true, errors == []

State, lock, job files and results live in <family>/out/session/ (gitignored); override with the env var
ICEFINDER_V0_SESSION_DIR (used by the offline tests).
"""
from __future__ import annotations

import json
import os
import py_compile
import sys
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
FAMILY_DIR = os.path.abspath(os.path.join(HERE, ".."))
REPO_DIR = os.path.abspath(os.path.join(FAMILY_DIR, "..", ".."))
CLIENT_DIR = os.path.join(REPO_DIR, "driver", "client")
if CLIENT_DIR not in sys.path:
    sys.path.insert(0, CLIENT_DIR)
import echoes_client as EC  # noqa: E402  (the public driver client: endpoint / call / submit_exec / wait_result / parse_verify)


def session_dir():
    return os.environ.get("ICEFINDER_V0_SESSION_DIR") or os.path.join(FAMILY_DIR, "out", "session")


def _p(*a):
    return os.path.join(session_dir(), *a)


GROUP = "ICEFINDER_V0"
ATTR = "owner"
# The driver's own mark (driver/ops/document_ops.py: DRIVER_GROUP / DRIVER_MARK). An attribute called
# "owner" proves nothing on its own; a document is ours only when this mark names our GROUP as well.
DRIVER_GROUP = "echoes_driver"
DRIVER_MARK = "created_by_driver"
DOC_NAME = "IceFinder_v0_scratch"
RUN_ID = "icefinder_v0_r0"
FORBIDDEN_ENDPOINTS = ("/api/generate", "/api/clear", "/api/export_render", "/api/measure", "/api/documents")
FORBIDDEN_IN_PAYLOAD = ("messageBox", "documents.item(0).close", ".close(", ".saveAs(", ".save(", "run_clear", "run_generation")

TERMINAL = ("done", "error")
NON_TERMINAL = ("queued", "running", "unknown", "submitted")
LOST = "lost_restart"
RESTART_SLACK_S = 90.0
KICK_AFTER_QUEUED_S = 60.0
OVERDUE_GRACE_MIN_S = 10.0
GUARD_REFUSAL_MARK = "ICEFINDER_V0 DOCUMENT GUARD"


class SessionError(RuntimeError):
    pass


class LockHeld(SessionError):
    pass


class JobPending(SessionError):
    pass


class JobUnknown(SessionError):
    pass


class DocumentGuardError(SessionError):
    pass


# ----------------------------------------------------------------------------- state
def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _blank_state():
    return {"run_id": RUN_ID, "doc_token": None, "doc_name": None, "doc_token_status": "none", "server": {}, "jobs": {},
            "history": [], "mutating_jobs_on_doc": 0}


def load_state():
    path = _p("state.json")
    if not os.path.exists(path):
        return _blank_state()
    with open(path, "r", encoding="utf-8") as f:
        st = json.load(f)
    for k, v in _blank_state().items():
        st.setdefault(k, v)
    return st


def save_state(st):
    os.makedirs(session_dir(), exist_ok=True)
    tmp = _p("state.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1, sort_keys=True)
    os.replace(tmp, _p("state.json"))


def pending_jobs(st=None):
    st = st or load_state()
    return {j: r for j, r in st.get("jobs", {}).items() if r.get("status") in NON_TERMINAL}


# ------------------------------------------------------------------------------ http (public echoes_client)
def _get(path, timeout=10):
    return EC.call("GET", path, timeout=timeout)


def _post(path, body, timeout=30):
    if any(path.startswith(x) for x in FORBIDDEN_ENDPOINTS) or path != "/api/exec":
        raise SessionError("endpoint %s is off-limits for IceFinder_v0 (exec only)" % path)
    return EC.call("POST", path, body, timeout=timeout)


def health():
    return EC.health(timeout=5)


def health_ok(h):
    return bool(h.get("ok"))


def server_fingerprint():
    """Identifies the running server instance (a restart writes a new token): sha256 prefix of the token + base url."""
    import hashlib
    ep = EC.endpoint()
    return hashlib.sha256((ep["base_url"] + "|" + ep["token"]).encode("utf-8")).hexdigest()[:16]


# ------------------------------------------------------------------------------ locks
def _pid_alive(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return True
    if pid <= 0:
        return True
    if sys.platform == "win32":
        import ctypes
        import ctypes.wintypes as wt
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wt.HANDLE
        k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        h = k32.OpenProcess(0x1000, False, pid)
        if not h:
            return ctypes.get_last_error() != 87
        try:
            code = wt.DWORD()
            k32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
            if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return True
            return code.value == 259
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True


def lock_holder():
    if not os.path.isdir(_p("lock")):
        return None
    try:
        with open(_p("lock", "owner.json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"owner": "<unreadable>"}


def acquire_lock(owner, run_id=RUN_ID, health_fn=None):
    """Own lock (atomic mkdir).  Persists the server baseline."""
    os.makedirs(session_dir(), exist_ok=True)
    h = (health_fn or health)()
    if not health_ok(h):
        raise SessionError("health not ok: %s" % (h,))
    reentered = False
    try:
        os.mkdir(_p("lock"))
    except FileExistsError:
        holder = lock_holder() or {}
        why = []
        if holder.get("run_id") != run_id:
            why.append("holder run_id %r != %r" % (holder.get("run_id"), run_id))
        if _pid_alive(holder.get("pid")):
            why.append("holder pid %s alive" % holder.get("pid"))
        if pending_jobs():
            why.append("non-terminal jobs %s" % sorted(pending_jobs()))
        if why:
            raise LockHeld("IceFinder_v0 lock held by %s (%s); not stealing it" % (holder.get("owner"), "; ".join(why)))
        reentered = True
    tok = uuid.uuid4().hex
    with open(_p("lock", "owner.json"), "w", encoding="utf-8") as f:
        json.dump({"owner": owner, "token": tok, "pid": os.getpid(), "run_id": run_id, "acquired_at": _now()}, f)
    st = load_state()
    if reentered and (st.get("server") or {}).get("fingerprint") is not None:
        check_restart(h, st, raise_on_restart=False)
        st = load_state()
    st["server"] = {"fingerprint": server_fingerprint(), "wall_clock": time.time(), "recorded_at": _now()}
    st["history"].append({"event": "reenter_lock" if reentered else "acquire_lock", "owner": owner, "at": _now()})
    save_state(st)
    return tok


def _check_token(tok):
    h = lock_holder()
    if not h or h.get("token") != tok:
        raise LockHeld("the IceFinder_v0 lock is not held by this token (%s)" % (h,))


def release_lock(tok):
    _check_token(tok)
    if pending_jobs():
        raise JobPending("not releasing: non-terminal jobs %s" % sorted(pending_jobs()))
    os.remove(_p("lock", "owner.json"))
    os.rmdir(_p("lock"))


# ------------------------------------------------------------------ restart detection
def check_restart(h, st=None, raise_on_restart=True, now=None, fingerprint=None):
    """A Fusion / add-in restart gives the server a new token: compare the live fingerprint with the persisted baseline."""
    st = st if st is not None else load_state()
    base = st.get("server") or {}
    if base.get("fingerprint") is None:
        raise SessionError("no server baseline; acquire_lock() first")
    cur = fingerprint if fingerprint is not None else server_fingerprint()
    now = time.time() if now is None else now
    if cur == base["fingerprint"]:
        return False
    lost = sorted(pending_jobs(st))
    for j in lost:
        st["jobs"][j]["status"] = LOST
    st["doc_token_status"] = "lost"
    st["server"].update({"fingerprint": cur, "wall_clock": now, "restart_detected_at": _now()})
    st["history"].append({"event": "fusion_restart", "lost_jobs": lost, "at": _now()})
    save_state(st)
    if raise_on_restart:
        raise SessionError("Fusion restarted: jobs %s lost; the owned document is gone (ensure-doc again)" % lost)
    return True


# --------------------------------------------------------------------- payload parts
def family_modules():
    comp = sorted(fn[:-3] for fn in os.listdir(os.path.join(FAMILY_DIR, "01_components"))
                  if fn.startswith("icefinder_v0_") and fn.endswith(".py"))
    models = sorted(fn[:-3] for fn in os.listdir(os.path.join(FAMILY_DIR, "02_models"))
                    if fn.startswith("icefinder_v0_") and fn.endswith("_model.py"))
    if not comp or not models:
        raise SessionError("family modules not found under %s" % FAMILY_DIR)
    return comp + models


# offline-only modules (numpy; Fusion's Python has none): purged from sys.modules on every
# job like the rest, but never imported in Fusion (the plan that needs them is computed offline by the operator)
OFFLINE_ONLY_MODULES = ("icefinder_v0_raster",)


def reload_preamble():
    paths = [os.path.join(FAMILY_DIR, "01_components"), os.path.join(FAMILY_DIR, "02_models")]
    mods = family_modules()
    return '''
import sys as _if_sys, os as _if_os, importlib as _if_imp
_IF_PATHS = %r
_IF_MODULES = %r
_IF_OFFLINE_ONLY = %r
for _p in _IF_PATHS:
    if not _if_os.path.isdir(_p):
        raise RuntimeError("ICEFINDER_V0 RELOAD: missing path " + _p)
    if _p not in _if_sys.path:
        _if_sys.path.insert(0, _p)
for _m in _IF_MODULES:
    _if_sys.modules.pop(_m, None)
for _m in _IF_MODULES:
    if _m not in _IF_OFFLINE_ONLY:
        _if_imp.import_module(_m)
print("ICEFINDER_V0 RELOAD ok modules=%%d" %% len(_IF_MODULES))
''' % (paths, mods, OFFLINE_ONLY_MODULES)


def doc_guard_preamble(doc_token):
    """Bind `design` / `root` to the owned document or raise BEFORE any geometry call."""
    return '''
import adsk.core, adsk.fusion
_IF_TOKEN = %r
_IF_GROUP = %r
_IF_ATTR = %r
_IF_MARK_GROUP, _IF_MARK = %r, %r
def _if_unsaved(_des):
    # the SAME saved rule as document_ops.saved_reason: a saved document is the user's, never scratch;
    # unsaved only when isSaved is exactly False and there is no dataFile; anything unreadable counts as saved
    try:
        _pd = _des.parentDocument
        return _pd is not None and _pd.isSaved is False and _pd.dataFile is None
    except Exception:
        return False
def _if_owned(_des):
    # the SAME rule as document_ops._owner_of: an unsaved document, owner attribute AND the driver mark naming our group
    if not _if_unsaved(_des):
        return False
    _attrs = _des.rootComponent.attributes
    _a = _attrs.itemByName(_IF_GROUP, _IF_ATTR)
    _m = _attrs.itemByName(_IF_MARK_GROUP, _IF_MARK)
    return _a is not None and _a.value == _IF_TOKEN and _m is not None and _m.value == _IF_GROUP
def _if_find_owned():
    docs = app.documents
    hits, seen = [], []
    for _i in range(docs.count):
        _d = docs.item(_i)
        try:
            _des = adsk.fusion.Design.cast(_d.products.itemByProductType("DesignProductType"))
            if _des is None:
                continue
            seen.append(_d.name if _if_unsaved(_des) else _d.name + " (saved: never scratch)")
            if _if_owned(_des):
                hits.append((_d, _des))
        except Exception as _e:
            seen.append("<%%s>" %% _e)
    return hits, seen
_if_hits, _if_seen = _if_find_owned()
if len(_if_hits) != 1:
    raise RuntimeError("ICEFINDER_V0 DOCUMENT GUARD: %%d open documents carry owner token %%s with the driver mark (need exactly 1); refusing; "
                       "documents=%%r" %% (len(_if_hits), _IF_TOKEN, _if_seen))
_doc, _if_des = _if_hits[0]
if app.activeDocument is None or app.activeDocument != _doc:
    if not _doc.activate():
        raise RuntimeError("ICEFINDER_V0 DOCUMENT GUARD: Fusion refused to activate the owned document; nothing was changed")
if app.activeDocument is None or app.activeDocument != _doc:
    raise RuntimeError("ICEFINDER_V0 DOCUMENT GUARD: the active document after activate() is not the owned one")
design = adsk.fusion.Design.cast(app.activeProduct)
if design is None:
    raise RuntimeError("ICEFINDER_V0 DOCUMENT GUARD: activeProduct is not a Design after activate()")
if not _if_owned(design):
    raise RuntimeError("ICEFINDER_V0 DOCUMENT GUARD: the active design after activate() is not the owned one")
if design.designType != adsk.fusion.DesignTypes.ParametricDesignType:
    raise RuntimeError("ICEFINDER_V0 DOCUMENT GUARD: designType is not parametric")
root = design.rootComponent
print("ICEFINDER_V0 GUARD OK document=%%s" %% _doc.name)
''' % (doc_token, GROUP, ATTR, DRIVER_GROUP, DRIVER_MARK)


def wrap(body, purpose, doc_token=None, reload_modules=True):
    """reload preamble -> document guard -> the body (exec'd with its own compile) -> exactly ONE VERIFY line."""
    head = (reload_preamble() if reload_modules else "") + (doc_guard_preamble(doc_token) if doc_token else "")
    return head + '''
import json as _if_json, traceback as _if_tb
_IF_PURPOSE = %r
_if_errors = []
_if_metrics = {}
_IF_BODY = %r
try:
    exec(compile(_IF_BODY, "<icefinder_v0:%s>", "exec"), globals())
except Exception as _if_exc:
    _if_errors.append("%s raised: " + repr(_if_exc))
    _if_metrics["traceback"] = _if_tb.format_exc()[-4000:]
try:
    _if_line = _if_json.dumps({"purpose": _IF_PURPOSE, "pass": len(_if_errors) == 0, "errors": _if_errors, "metrics": _if_metrics},
                              default=repr)
except Exception as _if_exc2:
    _if_line = _if_json.dumps({"purpose": _IF_PURPOSE, "pass": False, "errors": _if_errors + [repr(_if_exc2)], "metrics": {}})
print("VERIFY:" + _if_line)
''' % (purpose, body, purpose, purpose)


def check_payload_text(code):
    bad = [x for x in FORBIDDEN_IN_PAYLOAD if x in code]
    if bad:
        raise SessionError("payload contains forbidden calls %s" % bad)


def write_job(code, body, purpose):
    """Write the full payload + its inner body to <SESSION_DIR>/jobs and py_compile both (raises on a syntax error)."""
    import re
    if not re.match(r"^[a-z0-9_]+$", purpose):
        raise SessionError("purpose %r must be [a-z0-9_]+" % purpose)
    check_payload_text(code)
    os.makedirs(_p("jobs"), exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S") + "_%04x" % (uuid.uuid4().int & 0xFFFF)
    base = _p("jobs", "%s_%s" % (stamp, purpose))
    with open(base + ".payload.py", "w", encoding="utf-8") as f:
        f.write(code)
    with open(base + ".body.py", "w", encoding="utf-8") as f:
        f.write(body)
    for path in (base + ".payload.py", base + ".body.py"):
        py_compile.compile(path, cfile=path + "c", doraise=True)
        os.remove(path + "c")
    return base + ".payload.py"


def parse_verify(stdout):
    lines = [l for l in (stdout or "").splitlines() if l.startswith("VERIFY:")]
    if len(lines) != 1:
        raise SessionError("expected exactly one VERIFY line, found %d" % len(lines))
    v = json.loads(lines[0][len("VERIFY:"):])
    if v.get("pass") is not True or v.get("errors") != []:
        raise SessionError("VERIFY failed: pass=%r errors=%s" % (v.get("pass"), v.get("errors")))
    return v


# --------------------------------------------------------------------------------- submit
def submit(tok, code, purpose, timeout_s=900.0, poll_s=3.0, mutating=True, health_fn=None, creates_document=False):
    hfn = health_fn or health
    _check_token(tok)
    st = load_state()
    if pending_jobs(st):
        raise JobPending("a job is still non-terminal: %s" % sorted(pending_jobs(st)))
    if mutating and not creates_document and st.get("doc_token_status") != "ok":
        raise DocumentGuardError("no owned document recorded (status %r): run ensure-doc" % st.get("doc_token_status"))
    if mutating and not creates_document and GUARD_REFUSAL_MARK not in code:
        raise DocumentGuardError("a mutating payload without the document guard is forbidden")
    check_payload_text(code)
    h = hfn()
    if not health_ok(h):
        raise SessionError("health not ok: %s" % h)
    check_restart(h, st)
    jid = EC.submit_exec(code, timeout=int(timeout_s))
    st = load_state()
    st["jobs"][jid] = {"status": "submitted", "purpose": purpose, "submitted_at": _now(), "timeout_s": timeout_s, "mutating": mutating}
    if mutating and not creates_document:
        st["mutating_jobs_on_doc"] = int(st.get("mutating_jobs_on_doc", 0)) + 1
    save_state(st)
    t0 = time.time()
    ever_running = kicked = False
    while time.time() < t0 + timeout_s:
        time.sleep(poll_s)
        try:
            last = _get("/api/result/%s" % jid, timeout=15)
        except (EC.DriverNotRunning, TimeoutError, OSError):
            continue
        s = last.get("status")
        if s in TERMINAL:
            return _finish(jid, last, purpose)
        ever_running = ever_running or s == "running"
        st = load_state()
        st["jobs"][jid]["status"] = s or "unknown"
        save_state(st)
        try:
            h = hfn()
        except Exception:
            h = None
        if h is not None:
            check_restart(h)
            if not ever_running and not kicked and time.time() - t0 > KICK_AFTER_QUEUED_S:
                kicked = True
                try:
                    k = EC.submit_exec("print(1)", timeout=5)
                    st = load_state(); st["jobs"][jid]["kick"] = k; save_state(st)
                except Exception as e:
                    st = load_state(); st["jobs"][jid]["kick_error"] = repr(e); save_state(st)
    st = load_state()
    st["jobs"][jid]["status"] = "unknown"
    st["jobs"][jid]["overdue_at"] = _now()
    save_state(st)
    time.sleep(min(60.0, max(OVERDUE_GRACE_MIN_S, poll_s * 5)))
    try:
        last = _get("/api/result/%s" % jid, timeout=15)
        if last.get("status") in TERMINAL:
            return _finish(jid, last, purpose)
    except Exception:
        pass
    raise JobUnknown("job %s (%s) not terminal after %ss: state=unknown, lock kept, resolve it first" % (jid, purpose, timeout_s))


def _finish(jid, job, purpose):
    st = load_state()
    rec = st["jobs"].get(jid, {})
    rec.update({"status": job.get("status"), "finished_at": _now(), "log_file": job.get("log_file"),
                "error_head": (job.get("error") or "")[:400]})
    st["jobs"][jid] = rec
    st["history"].append({"job_id": jid, "purpose": purpose, "status": job.get("status"), "at": _now()})
    save_state(st)
    job["job_id"] = jid
    if job.get("status") == "error":
        txt = (job.get("error") or "") + (job.get("stdout") or "")
        if GUARD_REFUSAL_MARK in txt:
            raise DocumentGuardError("job %s REFUSED by the IceFinder_v0 document guard (nothing touched); log %s"
                                     % (jid, job.get("log_file")))
        raise SessionError("job %s (%s) ERROR; log %s\n%s" % (jid, purpose, job.get("log_file"), (job.get("error") or "")[-2000:]))
    return job


def resolve_job(jid):
    st = load_state()
    if jid not in st["jobs"]:
        raise SessionError("unknown job %s" % jid)
    try:
        job = _get("/api/result/%s" % jid, timeout=15)
    except Exception as e:
        raise JobUnknown("could not query %s: %s" % (jid, e))
    st["jobs"][jid]["status"] = job.get("status") or "unknown"
    st["jobs"][jid]["resolved_at"] = _now()
    save_state(st)
    return job.get("status")


def record_document(token, name, h=None):
    st = load_state()
    st.update({"doc_token": token, "doc_name": name, "doc_token_status": "ok", "mutating_jobs_on_doc": 0})
    if h is not None:
        st["server"].update({"fingerprint": server_fingerprint(), "wall_clock": time.time(), "recorded_at": _now()})
    st["history"].append({"event": "record_document", "doc_token": token, "doc_name": name, "at": _now()})
    save_state(st)
