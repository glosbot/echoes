"""run_state.json (v3) + the per-design writer lock (SYSTEM_DESIGN 6.2 / 6.3 / 11).

Writes are atomic (temp + fsync + rename). The lock is `run_state.lock/` created with an atomic
mkdir and holding owner.json; a live foreign owner refuses; a dead owner is taken over only when
no job is recorded non-terminal (never age-based takeover).
"""

import json
import os
import pathlib
import socket
import sys

from .util import (SYS_REL, atomic_write_json, design_dir, load_json, now_iso, repo_root, sha256_canonical,
                   sha256_file, stamp, to_rel, tree_sha256)

RUN_STATE_VERSION = "3.0.0"
TERMINAL_JOB = ("done", "failed", "abandoned", "unknown")


class LockError(RuntimeError):
    pass


def pid_alive(pid):
    """Liveness without signalling (os.kill(pid, 0) sends CTRL_C on Windows)."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ctypes.get_last_error() == 5   # access denied => exists
        try:
            code = wintypes.DWORD()
            if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return True
            return code.value == 259             # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def state_path(design):
    return design_dir(design) / "run_state.json"


def lock_dir(design):
    return design_dir(design) / "run_state.lock"


def new_state(design):
    return {"schema_version": RUN_STATE_VERSION, "design": design, "run_id": stamp(),
            "lock": None, "identity": {}, "run_input_id": None, "stage": None,
            "stage_status": None, "mutation": None, "gates": {}, "reviews": {}, "jobs": [],
            "budgets": {"attempts": {}, "wall_s": {}, "limits": {"total_s": 14400, "attempts_total": 40}},
            "blockers": [], "decisions": [], "stop_reason": None}


def load(design, create=False):
    p = state_path(design)
    if not p.is_file():
        if create:
            return new_state(design)
        return None
    st = load_json(p)
    if st.get("schema_version") != RUN_STATE_VERSION:
        raise ValueError("run_state.json schema_version %r unsupported (want %s)"
                         % (st.get("schema_version"), RUN_STATE_VERSION))
    return st


def save(design, st):
    ident = st.get("identity") or {}
    st["run_input_id"] = sha256_canonical(ident) if ident else None
    atomic_write_json(state_path(design), st)


class DesignLock(object):
    """Context manager: `with DesignLock(design, agent='pcbsys gate'):`"""

    def __init__(self, design, agent="pcbsys"):
        self.design = design
        self.agent = agent
        self.path = lock_dir(design)
        self.owner = None

    def _owner_doc(self):
        return {"pid": os.getpid(), "hostname": socket.gethostname(), "agent": self.agent,
                "started_at": now_iso()}

    def acquire(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.mkdir(str(self.path))
        except FileExistsError:
            self._contend()
        self.owner = self._owner_doc()
        atomic_write_json(self.path / "owner.json", self.owner)
        return self

    def _contend(self):
        op = self.path / "owner.json"
        try:
            owner = load_json(op)
        except (OSError, ValueError):
            raise LockError("%s exists without a readable owner.json; a writer may be starting or "
                            "crashed mid-acquire - inspect before removing" % self.path)
        if owner.get("hostname") != socket.gethostname():
            raise LockError("lock held by %s on another host" % owner)
        if owner.get("pid") == os.getpid():
            return
        if pid_alive(owner.get("pid")):
            raise LockError("lock held by live pid %s (%s since %s)"
                            % (owner.get("pid"), owner.get("agent"), owner.get("started_at")))
        st = load(self.design)
        live = [j for j in (st or {}).get("jobs", []) if j.get("status") not in TERMINAL_JOB]
        if live:
            raise LockError("stale lock of dead pid %s but %d job(s) non-terminal; reconcile first "
                            "(pcbsys status shows them)" % (owner.get("pid"), len(live)))
        # dead owner, nothing in flight: take over

    def release(self):
        try:
            owner = load_json(self.path / "owner.json")
        except (OSError, ValueError):
            owner = None
        if owner and owner.get("pid") != os.getpid():
            return
        try:
            (self.path / "owner.json").unlink()
        except OSError:
            pass
        try:
            os.rmdir(str(self.path))
        except OSError:
            pass

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *exc):
        self.release()
        return False


def reconcile_jobs(st):
    """Resume: local jobs recorded non-terminal whose pid is dead become 'abandoned'."""
    changed = []
    for j in st.get("jobs", []):
        if j.get("status") in TERMINAL_JOB:
            continue
        if j.get("kind") == "fusion":
            continue                      # never guessed: one bounded result poll by the operator
        if not pid_alive(j.get("pid")):
            j["status"] = "abandoned"
            j["reconciled_at"] = now_iso()
            changed.append(j.get("id"))
    return changed


def _tree(root, base, pattern="**/*"):
    base = root / base
    if not base.exists():
        return None
    rows = [(to_rel(p, root), sha256_file(p)) for p in sorted(base.glob(pattern))
            if p.is_file() and "__pycache__" not in p.parts]
    return tree_sha256(rows) if rows else None


def compute_identity(design):
    """Non-recursive traceability snapshot (SYSTEM_DESIGN 11); never a gate freshness key."""
    root = repo_root()
    d = "pcb/%s" % design
    cur = root / d / "01_limits/current.json"
    lock = root / SYS_REL / "toolchain.lock.json"
    pcb = root / d / "03_layout" / ("%s.kicad_pcb" % design)
    return {
        "limits_id": load_json(cur)["identity"]["limits_id"] if cur.is_file() else None,
        "limits_sha256": sha256_file(cur) if cur.is_file() else None,
        "intent_tree_sha256": _tree(root, d + "/00_intent"),
        "circuit_tree_sha256": _tree(root, d + "/02_circuit"),
        "pcb_sha256": sha256_file(pcb) if pcb.is_file() else None,
        "rules_sha256": _tree(root, SYS_REL + "/fab_rules"),
        "checkers_tree_sha256": _tree(root, SYS_REL + "/pcbsys", "*.py"),
        "schemas_tree_sha256": _tree(root, SYS_REL + "/schemas"),
        "toolchain_lock_sha256": sha256_file(lock) if lock.is_file() else None,
    }
