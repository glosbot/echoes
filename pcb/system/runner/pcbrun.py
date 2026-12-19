"""pcbrun - thin resumable runner over the existing pcbsys / circuit.py / schematic.py commands.

Contract: README.md beside this file. It WRAPS commands, it never re-implements a
check they already do, and it never edits pcb/system/pcbsys/** (read-only imports of pcbsys.util / hooks).

    & $pcbsys_py -I -B -X utf8 "$PCB\\system\\runner\\pcbrun.py" <state|iterate|verify|preview> --design <D> [...]

Exit codes: 0 PASS / UNVERIFIED (iterate) / state captured / preview dry run OK; 1 FAIL; 3 REFUSED (lock, active
writer, KiCad lock, stale verify run); 4 NEEDS_DECISION (only the R14 rule of 70_g8_classify); 2 = usage (argparse).

Every stage record lands in <run>/stages/NN_<stage>.json the moment the stage finishes (also on FAIL / exception);
the last stdout line is `PCBRUN:{json}` (status, exit_code, run_dir).

Test hooks (never needed for real runs): ECHOES_REPO_ROOT (pcbsys.util: sandbox repo), PCBRUN_CIRCUIT_PY,
PCBRUN_PCBSYS_PY, PCBRUN_PCBSYS_BOOT, PCBRUN_KICAD_CLI (a path; a.py path runs under this python; "none" = do not
probe the version), PCBRUN_SKIP_HOOKS_ENV=1 (do not ask pcbsys.hooks for the KiCad env), and the module functions
EXEC / list_processes (monkeypatchable).
"""

import argparse
import ast
import concurrent.futures
import csv
import datetime
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback

RUNNER_DIR = pathlib.Path(__file__).resolve().parent
SYSTEM_DIR = RUNNER_DIR.parent                       # pcb/system (the engine)
PCB_DIR = SYSTEM_DIR.parent                          # the real pcb (venvs, tools, KiCad config)
if str(SYSTEM_DIR) not in sys.path:                  # -I drops the script dir; load pcbsys like boot.py's callers do
    sys.path.insert(0, str(SYSTEM_DIR))
if str(RUNNER_DIR) not in sys.path:                  #... and approvals.py next to this file (regression: stage 90
    sys.path.append(str(RUNNER_DIR))                 # 'No module named approvals' on the first real r6.6 verify)

from pcbsys import active_intent, hooks, util  # noqa: E402

KICAD_CONFIG_HOME = str(PCB_DIR / ".tools" / "kicad_config")
ECHOES_FAB_3D = str(SYSTEM_DIR / "libs" / "fab" / "echoes_fab.3dshapes")
RENDER_BUNDLE = RUNNER_DIR / "render_bundle.py"

EXIT_OK, EXIT_FAIL, EXIT_REFUSED, EXIT_NEEDS_DECISION = 0, 1, 3, 4
REUSABLE = {"PASS", "UNVERIFIED", "SKIPPED_CURRENT"}
DEFAULT_GATES = ["G1", "G3", "G8"]
TIMEOUTS = {"circuit": 900, "schematic": 1800, "gate": 1800, "status": 300, "kicad": 600, "preview": 3600,
            "report": 600}
REVIEW_REPORT = RUNNER_DIR / "review_report.py"      # the owner's catch-up page <D>/08_review_gate/dashboard.html (derived status)
REVIEW_PAGE = "99_review_page"
LAST = {}                                            # this invocation's run, summary and PCBRUN line (printed last)
R14_ID = "R14_usb_input_mA"
R14_DEFAULT_EXPECT = {"ilim500_max_mA": 498.0, "vbus_domain_mA": 3.087, "vbus_domain_tol_mA": 0.01}
R14_ALLOWED_OPEN_ITEMS = {"D14b"}
DECISION_ID = re.compile(r"\b([DK]\d+[a-z]?)\b")


class RunnerError(RuntimeError):
    """A runner-level problem (bad input, missing tool): fails loudly, never a silent fallback."""


class Refused(RuntimeError):
    """A precondition refusal (lock, active writer, stale verify run): exit 3."""


# --------------------------------------------------------------------------------------------- small helpers

def now_iso():
    return util.now_iso()


def pcb_root():
    return util.pcb_root()


def rel(p):
    """Path relative to the designs root (pcb) with forward slashes; absolute posix when outside it."""
    p = pathlib.Path(p).resolve()
    try:
        return p.relative_to(pcb_root().resolve()).as_posix()
    except ValueError:
        return p.as_posix()


def absp(r):
    p = pathlib.Path(r)
    return p if p.is_absolute() else pcb_root() / r


def sha(p):
    return util.sha256_file(p)


def hash_map(paths):
    """{relpath: sha256} for the files that exist (sorted)."""
    out = {}
    for p in sorted({pathlib.Path(x).resolve() for x in paths}):
        if p.is_file():
            out[rel(p)] = sha(p)
    return out


def hashes_match(recorded):
    """[] when every recorded file still has its sha256; else the list of mismatches (missing = mismatch)."""
    bad = []
    for r, h in sorted((recorded or {}).items()):
        p = absp(r)
        if not p.is_file():
            bad.append("%s missing" % r)
        elif sha(p) != h:
            bad.append("%s changed" % r)
    return bad


def files_in(d, pattern="*", recursive=False):
    d = pathlib.Path(d)
    if not d.is_dir():
        return []
    it = d.rglob(pattern) if recursive else d.glob(pattern)
    return sorted(p for p in it if p.is_file() and "__pycache__" not in p.parts)


def write_text(p, text):
    util.atomic_write_bytes(p, text.encode("utf-8"))


def load_json(p):
    return util.load_json(p)


def dec(b):
    if b is None:
        return ""
    return b.decode("utf-8", errors="replace") if isinstance(b, bytes) else b


def is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def eff(rec):
    """Effective status of a stage record (a RESUMED record counts as the status it was reused with)."""
    if not rec:
        return None
    return rec.get("reused_status") if rec.get("status") == "RESUMED" else rec.get("status")


def parse_marker(stdout, ok, fail):
    """(marker, json dict | None, error | None) of the LAST line starting with `ok ` or `fail `."""
    for line in reversed(stdout.splitlines()):
        s = line.strip()
        for m in (ok, fail):
            if s.startswith(m + " ") or s == m:
                body = s[len(m):].strip()
                try:
                    return m, json.loads(body) if body else None, None
                except ValueError as exc:
                    return m, None, "%s line is not JSON: %s" % (m, exc)
    return None, None, "no %s / %s line in stdout" % (ok, fail)


def cmd_errors(cmd):
    if cmd["timed_out"]:
        return ["%s timed out after %s s (timed_out)" % (os.path.basename(str(cmd["argv"][-1])), cmd.get("timeout"))]
    if cmd["exit_code"] != 0:
        return ["exit code %s: %s" % (cmd["exit_code"], " ".join(os.path.basename(str(a)) for a in cmd["argv"][:6]))]
    return []


# --------------------------------------------------------------------------------------------- tools + env

def pcbsys_python():
    return os.environ.get("PCBRUN_PCBSYS_PY") or str(PCB_DIR / ".tools" / "venvs" / "pcbsys" / "Scripts" / "python.exe")


def pcbsys_boot():
    return os.environ.get("PCBRUN_PCBSYS_BOOT") or str(SYSTEM_DIR / "pcbsys" / "boot.py")


def circuit_python():
    return os.environ.get("PCBRUN_CIRCUIT_PY") or str(PCB_DIR / ".tools" / "venvs" / "circuit" / "Scripts" / "python.exe")


def need_file(p, what):
    if not os.path.isfile(p):
        raise RunnerError("%s not found: %s" % (what, p))
    return p


def pcbsys_argv(*args):
    return [need_file(pcbsys_python(), "pcbsys python"), "-I", "-B", "-X", "utf8",
            need_file(pcbsys_boot(), "pcbsys boot.py")] + [str(a) for a in args]


def circuit_argv(script, *args):
    return [need_file(circuit_python(), "circuit python"), "-B", "-X", "utf8", str(script)] + [str(a) for a in args]


def kicad_argv(*args):
    k = os.environ.get("PCBRUN_KICAD_CLI")
    if k and k.lower() != "none":
        need_file(k, "kicad-cli (PCBRUN_KICAD_CLI)")
        base = [sys.executable, k] if k.lower().endswith(".py") else [k]
    else:
        base = [hooks.tool("kicad_cli")]
    return base + [str(a) for a in args]


def sub_env(kind):
    """Env for a subprocess: KICAD_CONFIG_HOME + ECHOES_FAB_3D + PYTHONDONTWRITEBYTECODE=1 always; the circuit / kicad
    kinds take pcbsys.hooks' headless KiCad env (KICAD9_* forced to the pinned install)."""
    if kind in ("circuit", "kicad") and os.environ.get("PCBRUN_SKIP_HOOKS_ENV") != "1":
        env = dict(hooks.circuit_env() if kind == "circuit" else hooks.kicad_env())
        for k, want in (("KICAD_CONFIG_HOME", KICAD_CONFIG_HOME), ("ECHOES_FAB_3D", ECHOES_FAB_3D)):
            if env.get(k) and os.path.normcase(os.path.abspath(env[k])) != os.path.normcase(os.path.abspath(want)):
                raise RunnerError("pcbsys.hooks %s=%s differs from the runner's %s" % (k, env[k], want))
    else:
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("KICAD")}
    env["KICAD_CONFIG_HOME"] = KICAD_CONFIG_HOME
    env["ECHOES_FAB_3D"] = ECHOES_FAB_3D
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


def _exec(argv, cwd, timeout, env):
    """(exit_code | None, stdout, stderr, timed_out). argv list, never a shell string."""
    try:
        p = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return p.returncode, dec(p.stdout), dec(p.stderr), False
    except subprocess.TimeoutExpired as exc:
        return None, dec(exc.stdout), dec(exc.stderr), True


EXEC = _exec


# --------------------------------------------------------------------------------------------- design

def ast_constants(path, names):
    """{name: literal value} of top-level `NAME = <literal>` assignments (ast.literal_eval; no import)."""
    tree = ast.parse(pathlib.Path(path).read_text(encoding="utf-8"), filename=str(path))
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id in names:
                    try:
                        out[t.id] = ast.literal_eval(node.value)
                    except ValueError as exc:
                        raise RunnerError("%s: %s is not a literal (%s)" % (path, t.id, exc))
    return out


class Design:
    def __init__(self, design):
        self.id = design
        self.dir = util.design_dir(design)
        if not self.dir.is_dir():
            raise RunnerError("design folder %s does not exist" % self.dir)
        self.circ = self.dir / "02_circuit"
        self.src = self.circ / "src"
        self.circuit_py = self.src / "circuit.py"
        self.schematic_py = self.src / "schematic.py"
        name = None
        if self.circuit_py.is_file():
            name = ast_constants(self.circuit_py, {"NAME"}).get("NAME")
        self.name = name if isinstance(name, str) and name else design
        self.name_source = "circuit.py NAME" if name else "design id (circuit.py has no NAME literal)"
        self.build = self.circ / "build"
        self.sch_build = self.build / "sch"
        self.root_sch = self.circ / (self.name + ".kicad_sch")
        self.pro = self.circ / (self.name + ".kicad_pro")

    def source_inputs(self):
        d = self.dir
        return (files_in(d / "00_intent") + self.active_intent_files() + files_in(d / "01_limits")
                + files_in(self.src) + files_in(self.circ / "lib", recursive=True) + files_in(d / "04_checks"))

    def active_intent_files(self):
        """The files 00_intent/active.json binds (nested requirement files included; [] without active.json)."""
        try:
            act = active_intent.load(self.dir)
        except active_intent.ActiveIntentError as exc:
            raise RunnerError("active intent: %s" % exc)
        return [] if act is None else [self.dir / f for f in act["files"]]

    def project_files(self):
        return ([p for p in (self.root_sch, self.pro) if p.is_file()]
                + files_in(self.circ / "sheets", "*.kicad_sch"))

    def state_inputs(self):
        return self.source_inputs() + files_in(self.circ, "*.kicad_sch") + files_in(self.circ, "*.kicad_pro") \
            + files_in(self.circ / "sheets")

    def build_outputs(self, build):
        b = pathlib.Path(build)
        return [b / (self.name + ".net"), b / "source_manifest.json", b / (self.name + "_bom_full.csv"),
                b / (self.name + "_bom.csv"), b / "build_info.json"]

    def required_build_outputs(self, build):
        return self.build_outputs(build)[:3]

    def sch_outputs(self):
        s = self.sch_build
        return (self.project_files() + [s / (self.name + ".pdf")] + files_in(s / "svg", "*.svg")
                + [s / "sch.net", s / "erc.json", s / "connectivity.json", s / "sch_report.json"])


def load_manifest(arg, d):
    if not arg:
        return None, None
    p = pathlib.Path(arg)
    if not p.is_absolute():
        p = d.dir / p
    if not p.is_file():
        raise RunnerError("manifest %s not found" % p)
    try:
        return load_json(p), p
    except ValueError as exc:
        raise RunnerError("manifest %s is not JSON: %s" % (p, exc))


def open_decisions(manifest):
    return sorted({x.get("id") for x in (manifest or {}).get("decisions", []) or []
                   if isinstance(x, dict) and x.get("status") == "open" and x.get("id")})


# --------------------------------------------------------------------------------------------- run dir + stages

def runs_root(design):
    return pcb_root() / "system" / "flow_runs" / "pcbrun" / design


class Run:
    def __init__(self, design, action, argv, resume=None):
        self.design = design
        self.action = action
        self.argv = list(argv)
        self.resumed = bool(resume)
        self.rerun_rest = False
        self.records = {}
        self.cmd_lock = threading.Lock()
        base = runs_root(design)
        base.mkdir(parents=True, exist_ok=True)
        if resume:
            self.dir = pathlib.Path(resume).resolve()
            rj = self.dir / "run.json"
            if not rj.is_file():
                raise RunnerError("--resume %s: no run.json there" % self.dir)
            prev = load_json(rj)
            if prev.get("design") != design:
                raise RunnerError("--resume %s belongs to design %s" % (self.dir, prev.get("design")))
            self.info = prev
        else:
            stem = "%s_%s" % (util.stamp(), action)
            n = 0
            while True:
                cand = base / (stem if n == 0 else "%s_%d" % (stem, n))
                try:
                    cand.mkdir()
                    break
                except FileExistsError:
                    n += 1
            self.dir = cand.resolve()
            self.info = {"design": design, "invocations": []}
        for sub in ("stages", "logs", "raw", "work"):
            (self.dir / sub).mkdir(exist_ok=True)

    def work(self, *parts):
        p = self.dir.joinpath("work", *parts)
        p.mkdir(parents=True, exist_ok=True)
        return p

    def write_run_json(self, versions):
        self.info.setdefault("invocations", []).append({
            "action": self.action, "argv": self.argv, "started": now_iso(), "pid": os.getpid(),
            "pcbrun_sha256": sha(__file__), "versions": versions})
        self.info["design"] = self.design
        util.atomic_write_json(self.dir / "run.json", self.info)

    def run_cmd(self, stage, key, argv, cwd, timeout, kind):
        """Run one command (argv list, explicit cwd, timeout); stdout/stderr saved under logs/<stage>/."""
        cwd = pathlib.Path(cwd)
        cwd.mkdir(parents=True, exist_ok=True)
        logdir = self.dir / "logs" / stage
        logdir.mkdir(parents=True, exist_ok=True)
        env = sub_env(kind)
        argv = [str(a) for a in argv]
        t0 = time.monotonic()
        rc, out, err, timed_out = EXEC(argv, hooks.launch_cwd(str(cwd)), timeout, env)
        dur = round(time.monotonic() - t0, 3)
        so, se = logdir / ("%s.stdout.txt" % key), logdir / ("%s.stderr.txt" % key)
        so.write_text(out, encoding="utf-8", errors="replace")
        se.write_text(err, encoding="utf-8", errors="replace")
        return {"argv": argv, "cwd": str(cwd), "exit_code": rc, "timed_out": timed_out, "timeout": timeout,
                "duration_s": dur, "stdout": rel(so), "stderr": rel(se)}, out, err


def stage_path(run, name):
    return run.dir / "stages" / ("%s.json" % name)


def reuse_problems(old):
    if eff(old) not in REUSABLE:
        return ["status %s is not reusable" % old.get("status")]
    probs = hashes_match(old.get("inputs")) + hashes_match(old.get("outputs"))
    f = old.get("facts") or {}
    for r in f.get("absent_inputs") or []:               # inputs that did not exist: appearing one = changed
        if absp(r).exists():
            probs.append("%s now exists" % r)
    return probs


def do_stage(run, name, fn):
    """Run (or, on --resume with every hash equal, reuse) a stage; the record is written atomically when it ends."""
    path = stage_path(run, name)
    old = None
    if run.resumed and path.is_file():
        try:
            old = load_json(path)
        except ValueError:
            old = None
    if old is not None and not run.rerun_rest and not reuse_problems(old):
        rec = dict(old)
        rec["reused_status"] = eff(old)
        rec["status"] = "RESUMED"
        rec["reused_from"] = old.get("reused_from") or {"record": rel(path), "finished_at": old.get("finished_at")}
        util.atomic_write_json(path, rec)
        run.records[name] = rec
        return rec
    if run.resumed:
        run.rerun_rest = True
    rec = {"stage": name, "status": None, "started_at": now_iso(), "finished_at": None, "duration_s": None,
           "inputs": {}, "outputs": {}, "commands": [], "facts": {}, "errors": [], "reused_from": None}
    if old is not None:
        rec["facts"]["rerun_because"] = reuse_problems(old)[:20]
    t0 = time.monotonic()
    try:
        status = fn(run, rec)
    except Exception as exc:                             # recorded, never swallowed: the stage is FAIL
        rec["errors"].append("exception: %s: %s" % (type(exc).__name__, exc))
        rec["facts"]["traceback"] = traceback.format_exc().splitlines()[-12:]
        status = "FAIL"
    if status != "FAIL" and rec["errors"]:
        status = "FAIL"
    rec["status"] = status
    rec["finished_at"] = now_iso()
    rec["duration_s"] = round(time.monotonic() - t0, 3)
    util.atomic_write_json(path, rec)
    run.records[name] = rec
    return rec


def load_stage(run_dir, name):
    p = pathlib.Path(run_dir) / "stages" / ("%s.json" % name)
    return load_json(p) if p.is_file() else None


# --------------------------------------------------------------------------------------------- locks + processes

def pid_alive(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        h = k32.OpenProcess(0x1000, False, pid)             # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ctypes.get_last_error() == 5             # access denied: it exists
        try:
            code = ctypes.c_ulong()
            return bool(k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259   # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def runner_lock_info(design):
    lock = runs_root(design) / ".active"
    if not lock.is_dir():
        return None
    info = {"path": rel(lock)}
    try:
        info.update(load_json(lock / "owner.json"))
    except (OSError, ValueError) as exc:
        info["owner_error"] = str(exc)
    info["alive"] = pid_alive(info.get("pid"))
    return info


def acquire_lock(design, argv):
    base = runs_root(design)
    base.mkdir(parents=True, exist_ok=True)
    lock = base / ".active"
    notes = []
    for _ in range(3):
        try:
            lock.mkdir()
            break
        except FileExistsError:
            info = runner_lock_info(design) or {}
            if info.get("alive"):
                raise Refused("runner lock %s held by live pid %s (%s)" % (rel(lock), info.get("pid"),
                                                                          " ".join(info.get("argv") or [])[:200]))
            if info.get("pid") is None and time.time() - lock.stat().st_mtime < 30:
                raise Refused("runner lock %s is being created by another runner" % rel(lock))
            notes.append("reclaimed a stale runner lock of pid %s (process gone)" % info.get("pid"))
            shutil.rmtree(lock, ignore_errors=True)
    else:
        raise Refused("could not take the runner lock %s" % rel(lock))
    util.atomic_write_json(lock / "owner.json", {"pid": os.getpid(), "argv": list(argv), "started": now_iso()})
    return lock, notes


def release_lock(lock):
    try:
        info = load_json(lock / "owner.json")
        if info.get("pid") == os.getpid():
            shutil.rmtree(lock, ignore_errors=True)
    except (OSError, ValueError):
        pass


def list_processes():
    """[{ProcessId, ParentProcessId, Name, CommandLine}] via PowerShell Get-CimInstance Win32_Process."""
    argv = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
            "Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,Name,CommandLine | "
            "ConvertTo-Json -Compress"]
    p = subprocess.run(argv, capture_output=True, timeout=180, stdin=subprocess.DEVNULL)
    if p.returncode != 0:
        raise RunnerError("process probe exit %s: %s" % (p.returncode, dec(p.stderr)[:300]))
    data = json.loads(dec(p.stdout) or "[]")
    return data if isinstance(data, list) else [data]


KICAD_NAMES = ("kicad", "eeschema", "pcbnew")
WRITER_SCRIPTS = ("circuit.py", "schematic.py", "pcbrun.py", "render_bundle.py")   # matched as a script path
# A writer is recognised by the SCRIPT or MODULE it runs, never by the interpreter's path: the pcbsys venv python
# (...\.tools\venvs\pcbsys\Scripts\python.exe) also runs read-only things (http.server, pytest). Regression:
# the bare substring "pcbsys" made a `python -m http.server` from that venv refuse the r6.7 iterate (exit 3).
_END = r"(?=$|[\s\"'])"
_WRITER_SCRIPT_RE = re.compile(r"(?:^|[\s\"'=\\/])(%s)%s" % ("|".join(re.escape(s) for s in WRITER_SCRIPTS), _END),
                               re.I)
_PCBSYS_RE = re.compile(
    r"(?<![\\/]venvs)[\\/](pcbsys[\\/](?:(?:boardkit|kicad_scripts|step_scripts)[\\/])?[A-Za-z0-9_]+\.py)%s"   # script
    r"|(?:^|\s)-m\s*(pcbsys(?:\.[A-Za-z0-9_]+)*)%s" % (_END, _END), re.I)                                      # -m


def writer_script(cmd):
    """The writer script / module a command line runs (path-boundary match), or None: `...\\src\\circuit.py`,
    `schematic.py`, `pcbrun.py`, `render_bundle.py`, a pcbsys package script (`...\\system\\pcbsys\\boot.py`) or
    `-m pcbsys[.x]`. The interpreter path is never evidence (the pcbsys venv python also runs pytest / http.server)."""
    cmd = cmd or ""
    m = _WRITER_SCRIPT_RE.search(cmd)
    if m:
        return m.group(1)
    m = _PCBSYS_RE.search(cmd)
    if m:
        return (m.group(1) or ("-m " + m.group(2))).replace("\\", "/")
    return None


def probe(d):
    """Locks + processes relevant to design d (read-only)."""
    out = {"run_state_lock": None, "kicad_locks": [], "review_copy_locks": [], "runner_lock": runner_lock_info(d.id),
           "processes": [], "kicad_processes": [], "probe_error": None}
    rsl = d.dir / "run_state.lock"
    if rsl.exists():
        out["run_state_lock"] = {"path": rel(rsl), "files": [rel(p) for p in files_in(rsl, recursive=True)]}
    out["kicad_locks"] = [rel(p) for p in files_in(d.circ, "*.lck", recursive=True)]
    out["review_copy_locks"] = [rel(p) for p in files_in(d.dir / "review_copies", "*.lck", recursive=True)]
    try:
        procs = list_processes()
    except Exception as exc:
        out["probe_error"] = "%s: %s" % (type(exc).__name__, exc)
        return out
    parent = {}
    for p in procs:
        try:
            parent[int(p.get("ProcessId"))] = int(p.get("ParentProcessId") or 0)
        except (TypeError, ValueError):
            pass
    ancestors, pid = set(), os.getpid()
    while pid and pid not in ancestors:
        ancestors.add(pid)
        pid = parent.get(pid)
    dl = d.id.lower()
    for p in procs:
        try:
            ppid = int(p.get("ProcessId"))
        except (TypeError, ValueError):
            continue
        if ppid in ancestors:
            continue
        name = (p.get("Name") or "").lower()
        cmd = p.get("CommandLine") or ""
        row = {"pid": ppid, "name": p.get("Name"), "command_line": cmd[:400]}
        if name.startswith(KICAD_NAMES):
            out["kicad_processes"].append(row)
            if dl in cmd.lower():
                out["processes"].append(row)
        elif name.startswith("python") and dl in cmd.lower() and writer_script(cmd):
            row["writer"] = writer_script(cmd)
            out["processes"].append(row)
    return out


def refusal_reasons(pr, kicad_lock_matters, run_state_matters):
    r = []
    if pr["probe_error"]:
        r.append("process probe failed (%s): cannot prove no writer is active" % pr["probe_error"])
    for p in pr["processes"]:
        r.append("active process pid %s %s: %s" % (p["pid"], p["name"], p["command_line"][:200]))
    if kicad_lock_matters and pr["kicad_locks"]:
        r.append("KiCad lock file(s) on the design project: %s" % pr["kicad_locks"])
    if run_state_matters and pr["run_state_lock"]:
        r.append("pcbsys run_state.lock present: %s" % pr["run_state_lock"]["path"])
    return r


# --------------------------------------------------------------------------------------------- variants + counts

def enumerate_variants(circuit_py):
    """One override per variant: pack=<key> for every PACK_TABLE key != PACK_DEFAULT, then for every OPTIONS key
    each _VALID value != the default (True/False -> true/false). Read with ast, never imported."""
    c = ast_constants(circuit_py, {"PACK_TABLE", "PACK_DEFAULT", "OPTIONS", "_VALID"})
    missing = [k for k in ("PACK_TABLE", "PACK_DEFAULT", "OPTIONS", "_VALID") if k not in c]
    if missing:
        raise RunnerError("%s: no literal %s" % (circuit_py, missing))
    out = ["pack=%s" % k for k in c["PACK_TABLE"] if k != c["PACK_DEFAULT"]]
    for key, default in c["OPTIONS"].items():
        if key not in c["_VALID"]:
            raise RunnerError("%s: OPTIONS key %r has no _VALID entry" % (circuit_py, key))
        for v in sorted(c["_VALID"][key], key=lambda x: str(x)):
            if v != default:
                out.append("%s=%s" % (key, ("true" if v else "false") if isinstance(v, bool) else v))
    return out


def count_bom_lines(csv_path):
    """(total, basic, extended, problems): assembled rows with an SUPPLIER_PN number, unique SUPPLIER_PN, Class == 'base' -> Basic."""
    cls, probs = {}, []
    with open(csv_path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if str(row.get("Assembled", "")).strip().lower() != "true":
                continue
            supplier_pn = (row.get("SUPPLIER_PN") or "").strip()
            if not supplier_pn:
                continue
            c = (row.get("Class") or "").strip()
            if supplier_pn in cls and cls[supplier_pn] != c:
                probs.append("SUPPLIER_PN %s has classes %s and %s" % (supplier_pn, cls[supplier_pn], c))
            cls.setdefault(supplier_pn, c)
    basic = sum(1 for c in cls.values() if c == "base")
    return len(cls), basic, len(cls) - basic, probs


LINES_RE = re.compile(r"(\d+)\s+(?:assembled\s+SUPPLIER_PN\s+)?lines\s*=\s*(\d+)\s+Basic\s*\+\s*(\d+)\s+Extended", re.I)
NAV_DNP_RE = re.compile(r"nav(?:igation)?[\s_]+(?:block[\s_]+)?dnp", re.I)


def parse_spec_md_counts(md_path):
    """{None: (n, b, e), 'nav_dnp': (...)} from the section-4 `<n> lines = <b> Basic + <e> Extended` statements;
    'unparsed' when nothing parses."""
    p = pathlib.Path(md_path)
    if not p.is_file():
        return "unparsed"
    text = p.read_text(encoding="utf-8")
    m = re.search(r"^##\s*4\.(.*?)(?=^##\s*5\.|\Z)", text, re.M | re.S)
    if not m:
        return "unparsed"
    sec, out = m.group(1), {}
    for mm in LINES_RE.finditer(sec):
        # only the statement's own lead-in decides the variant: "... with the navigation block DNP: 47 lines =..."
        # (a default statement may itself mention "navigation block populated, U3/Q1 DNP" further back)
        ctx = sec[max(0, mm.start() - 60):mm.start()].lower()
        key = "nav_dnp" if NAV_DNP_RE.search(ctx) else None
        if key not in out:
            out[key] = tuple(int(g) for g in mm.groups())
    return out or "unparsed"


def current_spec_md(ddir):
    """The design's CURRENT spec: the one `00_intent/active.json` names (pcbsys.active_intent; an invalid declaration
    raises, never a guess). Only a design without active.json keeps the legacy rule, the newest
    `00_intent/circuit_spec_r*.md` by numeric revision (the same rule as validation_tab.spec_revision); None when there
    is none. The legacy rule picked the superseded circuit_spec_r8_draft.md over r7 by its name (E8-01);
    it was hard-wired to circuit_spec_r6.md."""
    try:
        act = active_intent.load(ddir)
    except active_intent.ActiveIntentError as exc:
        raise RunnerError("active spec: %s" % exc)
    if act is not None:
        return pathlib.Path(ddir) / act["spec"]
    specs = sorted(pathlib.Path(ddir, "00_intent").glob("circuit_spec_r*.md"),
                   key=lambda p: tuple(int(x) for x in re.findall(r"\d+", p.stem)))
    return specs[-1] if specs else None


def fmt_counts(t):
    return "%s = %s Basic + %s Extended" % tuple(t)


# --------------------------------------------------------------------------------------------- verify stages

def build_circuit(run, stage, key, d, override, timeout):
    """Run circuit.py (default or one override) and judge it: exit 0 + last CIRCUIT_OK json with errors == [] + the
    build outputs exist and were written by this run."""
    t0 = time.time()
    args = [override] if override else []
    cmd, out, _ = run.run_cmd(stage, key, circuit_argv(d.circuit_py, *args), run.work(stage, key), timeout, "circuit")
    errs = cmd_errors(cmd)
    marker, res, perr = parse_marker(out, "CIRCUIT_OK", "CIRCUIT_FAIL")
    if perr:
        errs.append(perr)
    elif marker != "CIRCUIT_OK":
        errs.append("CIRCUIT_FAIL: %s" % ((res or {}).get("errors")))
    if isinstance(res, dict):
        if res.get("errors") != []:
            errs.append("CIRCUIT_OK json errors = %r" % (res.get("errors"),))
    elif not perr:
        errs.append("%s line carries no JSON object" % marker)
    build = None
    if isinstance(res, dict) and isinstance(res.get("build"), str):
        build = (d.circ / res["build"]).resolve()
        if override is None and build != d.build.resolve():
            errs.append("default build went to %s, not %s" % (rel(build), rel(d.build)))
        for p in d.required_build_outputs(build):
            if not p.is_file():
                errs.append("output missing: %s" % rel(p))
            elif p.stat().st_mtime < t0 - 2:
                errs.append("output not written by this run: %s" % rel(p))
    elif not errs:
        errs.append("CIRCUIT_OK json has no build dir")
    return cmd, res, build, errs


def st_circuit_default(run, rec):
    d = run.d
    rec["inputs"] = hash_map(d.source_inputs())
    cmd, res, build, errs = build_circuit(run, rec["stage"], "circuit", d, None, run.timeout("circuit"))
    rec["commands"].append(cmd)
    rec["errors"] += errs
    rec["facts"]["circuit"] = res
    rec["facts"]["name"] = d.name
    rec["facts"]["name_source"] = d.name_source
    if build:
        outs = d.build_outputs(build) + [d.circ / "netlist_summary.md"]
        rec["outputs"] = hash_map(outs)
    return "FAIL" if rec["errors"] else "PASS"


def st_variants(run, rec):
    d = run.d
    rec["inputs"] = hash_map(d.source_inputs())
    overrides = enumerate_variants(d.circuit_py)
    rec["facts"]["enumerated"] = overrides
    rec["facts"]["jobs"] = run.jobs
    results = [None] * len(overrides)

    def one(i):
        key = "%02d_%s" % (i + 1, re.sub(r"[^A-Za-z0-9_.-]+", "_", overrides[i]))
        return build_circuit(run, rec["stage"], key, d, overrides[i], run.timeout("circuit"))

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, run.jobs)) as ex:   # queue ALL, drop none
        futs = {ex.submit(one, i): i for i in range(len(overrides))}
        for f in concurrent.futures.as_completed(futs):
            i = futs[f]
            try:
                results[i] = f.result()
            except Exception as exc:
                results[i] = (None, None, None, ["exception: %s: %s" % (type(exc).__name__, exc)])
    facts, outs = [], []
    for ov, (cmd, res, build, errs) in zip(overrides, results):
        if cmd:
            rec["commands"].append(cmd)
        name = pathlib.Path(res["build"]).name if isinstance(res, dict) and res.get("build") else None
        sm = None
        if build:
            outs += d.build_outputs(build)
            smp = build / "source_manifest.json"
            try:
                sm = len(load_json(smp))
            except (OSError, ValueError) as exc:
                errs.append("source_manifest.json unreadable: %s" % exc)
        facts.append({"override": ov, "name": name, "build": rel(build) if build else None, "circuit": res,
                      "source_manifest_refs": sm, "errors": errs})
        rec["errors"] += ["%s: %s" % (ov, e) for e in errs]
    rec["facts"]["variants"] = facts
    rec["outputs"] = hash_map(outs)
    return "FAIL" if rec["errors"] else "PASS"


def builds_from(run):
    """[(label, spec key, build dir, circuit json)] default first, then the variants of stage 20."""
    d = run.d
    r10 = run.records.get("10_circuit_default") or {}
    out = [("default", None, d.build, (r10.get("facts") or {}).get("circuit"))]
    r20 = run.records.get("20_variants") or {}
    for v in (r20.get("facts") or {}).get("variants", []):
        out.append((v.get("name") or v["override"], v.get("name"), absp(v["build"]) if v.get("build") else None,
                    v.get("circuit")))
    return out


def builds_by_name(run):
    """{variant name: (build dir, circuit json)} for stage 50. The default build is the first entry of builds_from; a
    variant whose build failed has no name (key None) and is keyed by its override, so it can never overwrite the
    default (failed variants reported 'no build for variant default' although stage 10 passed)."""
    return {("default" if i == 0 else (key or label)): (build, res)
            for i, (label, key, build, res) in enumerate(builds_from(run))}


def st_line_counts(run, rec):
    d = run.d
    spec = ast_constants(d.circuit_py, {"SPEC_LINE_COUNTS"}).get("SPEC_LINE_COUNTS")
    spec_md = current_spec_md(d.dir)
    md = parse_spec_md_counts(spec_md) if spec_md else "unparsed"
    rec["facts"]["spec_md"] = rel(spec_md) if spec_md else None
    rec["facts"]["spec_md_counts"] = md if md == "unparsed" else {str(k): v for k, v in md.items()}
    exp = (run.manifest or {}).get("expected_checks") or {}
    rows, inputs = [], []
    for label, key, build, res in builds_from(run):
        row = {"build": label}
        if build is None:
            rec["errors"].append("%s: no build dir (stage 20 failed for it)" % label)
            rows.append(row)
            continue
        bom = pathlib.Path(build) / (d.name + "_bom_full.csv")
        if not bom.is_file():
            rec["errors"].append("%s: %s missing" % (label, rel(bom)))
            rows.append(row)
            continue
        inputs.append(bom)
        n, b, e, probs = count_bom_lines(bom)
        got = (n, b, e)
        row["counted"] = list(got)
        rec["errors"] += ["%s: %s" % (label, p) for p in probs]
        cmp = []
        if isinstance(res, dict):
            cmp.append(("CIRCUIT_OK json", (res.get("supplier_pn_lines"), res.get("basic_supplier_pn"), res.get("extended_supplier_pn"))))
        else:
            rec["errors"].append("%s: no CIRCUIT_OK json to compare" % label)
        if isinstance(spec, dict) and key in spec:
            cmp.append(("circuit.py SPEC_LINE_COUNTS[%r]" % key, tuple(spec[key])))
        mk = "circuit_default" if key is None else "circuit_%s" % key
        if isinstance(exp.get(mk), dict) and exp[mk].get("supplier_pn_lines") is not None:
            cmp.append(("manifest expected_checks.%s.supplier_pn_lines" % mk, tuple(exp[mk]["supplier_pn_lines"])))
        if isinstance(md, dict) and key in md:
            cmp.append(("%s section 4" % spec_md.name, tuple(md[key])))
        row["compared"] = {}
        for src, want in cmp:
            row["compared"][src] = list(want)
            if tuple(want) != got:
                rec["errors"].append("%s: counted from %s %s != %s %s" % (label, bom.name, fmt_counts(got), src,
                                                                         fmt_counts(want)))
        rows.append(row)
    rec["facts"]["builds"] = rows
    rec["inputs"] = hash_map(inputs)
    return "FAIL" if rec["errors"] else "PASS"


def title_revision(root_sch):
    if not pathlib.Path(root_sch).is_file():
        return None
    m = re.search(r'\(rev\s+"([^"]*)"\)', pathlib.Path(root_sch).read_text(encoding="utf-8"))
    return m.group(1) if m else None


def st_schematic(run, rec):
    d = run.d
    rec["inputs"] = hash_map(d.source_inputs() + d.required_build_outputs(d.build))
    rp = d.sch_build / "sch_report.json"
    before = (sha(rp), rp.stat().st_mtime_ns) if rp.is_file() else None
    cmd, out, _ = run.run_cmd(rec["stage"], "schematic", circuit_argv(d.schematic_py), run.work(rec["stage"]),
                              run.timeout("schematic"), "circuit")
    rec["commands"].append(cmd)
    rec["errors"] += cmd_errors(cmd)
    marker, _, _ = parse_marker(out, "SCHEMATIC_OK", "SCHEMATIC_FAIL")
    rec["facts"]["marker"] = marker
    f = rec["facts"]
    if not rp.is_file():
        rec["errors"].append("sch_report.json not written: %s" % rel(rp))
    else:
        after = (sha(rp), rp.stat().st_mtime_ns)
        f["sch_report_fresh"] = before is None or after != before
        if not f["sch_report_fresh"]:
            rec["errors"].append("sch_report.json was not rewritten by this stage (hash and mtime unchanged)")
        rep = load_json(rp)
        (run.dir / "raw").mkdir(exist_ok=True)
        shutil.copyfile(rp, run.dir / "raw" / "sch_report.json")
        checks = rep.get("checks")
        if not isinstance(checks, dict):
            rec["errors"].append("sch_report.json checks = %r (check mode did not run)" % (checks,))
            checks = {}
        f["checks_pass"] = checks.get("pass")
        f["erc"] = checks.get("erc")
        f["exports"] = checks.get("exports")
        f["connectivity"] = {k: v for k, v in (checks.get("connectivity") or {}).items() if k != "differences"}
        cdb = checks.get("connectivity_default_build")
        f["connectivity_default_build"] = {k: v for k, v in (cdb or {}).items() if k != "differences"} if cdb else None
        if checks and checks.get("pass") is not True:
            rec["errors"].append("sch_report checks.pass = %r" % checks.get("pass"))
        if checks and not (isinstance(cdb, dict) and cdb.get("pass") is True):
            rec["errors"].append("sch_report checks.connectivity_default_build missing or not pass: %r" % (cdb,))
        sheets = rep.get("sheets") or []
        f["sheets"] = [{"name": s.get("name"), "file": s.get("file"), "page": s.get("page")} for s in sheets]
        f["sheet_count"] = 1 + len(sheets)                 # root + sub-sheets (== the PDF pages)
    f["title_revision"] = title_revision(d.root_sch)
    rec["outputs"] = hash_map(d.sch_outputs())
    return "FAIL" if rec["errors"] else "PASS"


def st_expected(run, rec):
    d = run.d
    man = run.manifest or {}
    exp = man.get("expected_checks")
    if not isinstance(exp, dict):
        rec["errors"].append("manifest has no expected_checks object")
        return "FAIL"
    rec["inputs"] = hash_map([run.manifest_path] + d.project_files() + [d.build / "source_manifest.json"])
    checks, unchecked = [], []

    def chk(name, want, got):
        checks.append({"check": name, "expected": want, "actual": got, "ok": want == got})
        if want != got:
            rec["errors"].append("%s: expected %r, got %r" % (name, want, got))

    builds = builds_by_name(run)
    counted = {r["build"]: r.get("counted") for r in (run.records.get("30_line_counts") or {}).get("facts", {})
               .get("builds", [])}
    s40 = (run.records.get("40_schematic") or {}).get("facts") or {}
    for key, val in exp.items():
        if key.startswith("circuit_") and isinstance(val, dict):
            vname = key[len("circuit_"):]
            build = builds.get(vname, (None, None))[0]
            if build is None:
                rec["errors"].append("%s: no build for variant %r" % (key, vname))
                continue
            smp = pathlib.Path(build) / "source_manifest.json"
            sm = load_json(smp) if smp.is_file() else {}
            bomp = pathlib.Path(build) / (d.name + "_bom_full.csv")
            bom_supplier_pn = set()
            if bomp.is_file():
                with open(bomp, encoding="utf-8", newline="") as fh:
                    bom_supplier_pn = {(r.get("SUPPLIER_PN") or "").strip() for r in csv.DictReader(fh)}
            for k2, v2 in val.items():
                if k2 == "supplier_pn_lines":
                    label = "default" if vname == "default" else vname
                    chk("%s.supplier_pn_lines" % key, list(v2), counted.get(label))
                elif k2 == "absent_supplier_pn":
                    present = sorted({x for x in v2 if x in bom_supplier_pn or any(
                        (m or {}).get("supplier_pn") == x for m in sm.values())})
                    chk("%s.absent_supplier_pn present" % key, [], present)
                elif re.fullmatch(r"[A-Z]+\d+", k2) and isinstance(v2, list) and len(v2) == 2:
                    m = sm.get(k2) or {}
                    chk("%s.%s value+supplier_pn" % (key, k2), list(v2), [m.get("value"), m.get("supplier_pn")])
                else:
                    unchecked.append("%s.%s" % (key, k2))
        elif key == "schematic" and isinstance(val, dict):
            got = {"sheets": s40.get("sheet_count"), "checks_pass": s40.get("checks_pass"),
                   "erc_violations": (s40.get("erc") or {}).get("violations"),
                   "title_revision": s40.get("title_revision")}
            for k2, v2 in val.items():
                if k2 in got:
                    chk("schematic.%s" % k2, v2, got[k2])
                else:
                    unchecked.append("schematic.%s" % k2)
        elif key == "sheet_text_absent" and isinstance(val, list):
            files = d.project_files()
            hits = [{"text": t, "files": [rel(p) for p in files if p.suffix == ".kicad_sch"
                                          and t in p.read_text(encoding="utf-8")]} for t in val]
            chk("sheet_text_absent", [], [h for h in hits if h["files"]])
        else:
            unchecked.append(key)
    rec["facts"]["checks"] = checks
    rec["facts"]["unchecked"] = unchecked
    return "FAIL" if rec["errors"] else "PASS"


def gate_show(run, stage, gate, key):
    cmd, out, _ = run.run_cmd(stage, key, pcbsys_argv("gate", "show", gate, "--design", run.design),
                              run.work(stage, gate), run.timeout("status"), "pcbsys")
    try:
        js = json.loads(out)
    except ValueError:
        js = None
    return cmd, js, out


def copy_gate_raw(run, gate, record_rel, gdir_raw):
    """Copy record.json, inputs.json (and G8 g8_budget_check.json) of a gate record into raw/gates/<G>/."""
    root = util.repo_root()
    rp = root / record_rel
    if not rp.is_file():
        raise RunnerError("%s record %s not found" % (gate, record_rel))
    names = ["record.json", "inputs.json"] + (["g8_budget_check.json"] if gate == "G8" else [])
    copied = []
    for n in names:
        src = rp.parent / n
        if not src.is_file():
            raise RunnerError("%s record folder %s has no %s" % (gate, rel(rp.parent), n))
        shutil.copyfile(src, gdir_raw / n)
        copied.append(gdir_raw / n)
    return copied


def st_gates(run, rec):
    d = run.d
    rec["inputs"] = hash_map(d.state_inputs() + d.build_outputs(d.build))
    stage = rec["stage"]
    gates_out, raw_files = [], []
    for g in run.gates:
        graw = run.dir / "raw" / "gates" / g
        graw.mkdir(parents=True, exist_ok=True)
        row = {"gate": g}
        cmd, js, out = gate_show(run, stage, g, "%s_show" % g)
        rec["commands"].append(cmd)
        row["show_exit"] = cmd["exit_code"]
        if not isinstance(js, dict):
            rec["errors"].append("%s: gate show printed no JSON (exit %s)" % (g, cmd["exit_code"]))
            gates_out.append(row)
            continue
        (graw / "show.json").write_text(out, encoding="utf-8")
        raw_files.append(graw / "show.json")
        row["show_status"] = js.get("status")
        # A record whose gate_input_id equals the current input id is current whatever its status: re-running the
        # gate would only write an identical record under a new id (FAIL gates re-ran on every resume,
        # and the approval pack, which cites the G8 record id, went stale each time). The gate's own status is
        # copied unchanged; a non-PASS gate still fails this stage below.
        cur = bool(js.get("gate_input_id")) and js.get("gate_input_id") == js.get("current_gate_input_id")
        if cur:
            row.update(action="skipped_current", status=js.get("status"), reason=js.get("reason"),
                       record=js.get("record"))
            row["stage_status"] = "SKIPPED_CURRENT" if js.get("status") == "PASS" else "CURRENT_%s" % js.get("status")
        else:
            if g == "G2" and "missing" in str(js.get("reason") or "").lower():
                c2, _, _ = run.run_cmd(stage, "G2_parts_snapshot", pcbsys_argv("parts-snapshot", "--design", d.id),
                                       run.work(stage, g), run.timeout("gate"), "pcbsys")
                rec["commands"].append(c2)
                row["parts_snapshot_exit"] = c2["exit_code"]
                if c2["exit_code"] != 0:
                    rec["errors"].append("G2 parts-snapshot: %s" % cmd_errors(c2))
            c3, out3, _ = run.run_cmd(stage, "%s_run" % g, pcbsys_argv("gate", "run", g, "--design", d.id,
                                                                       "--timeout", run.timeout("gate")),
                                      run.work(stage, g), run.timeout("gate") + 120, "pcbsys")
            rec["commands"].append(c3)
            row["action"] = "run"
            row["run_exit"] = c3["exit_code"]
            row["run_timed_out"] = c3["timed_out"]
            try:
                rj = json.loads(out3)
                (graw / "run.json").write_text(out3, encoding="utf-8")
                raw_files.append(graw / "run.json")
            except ValueError:
                rj = None
                rec["errors"].append("%s: gate run printed no JSON (%s)" % (g, cmd_errors(c3) or "exit 0"))
            c4, js4, out4 = gate_show(run, stage, g, "%s_show_after" % g)
            rec["commands"].append(c4)
            if isinstance(js4, dict):
                (graw / "show_after.json").write_text(out4, encoding="utf-8")
                raw_files.append(graw / "show_after.json")
            row["status"] = (rj or {}).get("status") or (js4 or {}).get("status")    # the gate's own, unchanged
            row["reason"] = (rj or {}).get("reason") or (js4 or {}).get("reason")
            row["record"] = (js4 or {}).get("record")
            row["stage_status"] = "RAN"
        if row.get("record"):
            try:
                raw_files += copy_gate_raw(run, g, row["record"], graw)
            except RunnerError as exc:
                rec["errors"].append(str(exc))
        elif row.get("action") == "run" or cur:
            rec["errors"].append("%s: no record path after the gate" % g)
        gates_out.append(row)
    rec["facts"]["gates"] = gates_out
    rec["facts"]["g8_verdict"] = "classified by 70_g8_classify (a G8 FAIL does not fail this stage)"
    for row in gates_out:
        if row["gate"] != "G8" and row.get("status") != "PASS":
            rec["errors"].append("gate %s status %s: %s" % (row["gate"], row.get("status"),
                                                            str(row.get("reason"))[:300]))
    rec["outputs"] = hash_map(raw_files)
    if rec["errors"]:
        return "FAIL"
    if gates_out and all(r.get("stage_status") == "SKIPPED_CURRENT" for r in gates_out):
        return "SKIPPED_CURRENT"
    return "PASS"


def flatten_strings(x):
    if isinstance(x, str):
        return [x]
    if isinstance(x, dict):
        return [s for v in x.values() for s in flatten_strings(v)]
    if isinstance(x, (list, tuple)):
        return [s for v in x for s in flatten_strings(v)]
    return []


def classify_g8(record, inputs, check, expect=None, manifest=None):
    """The R14 rule. ('NEEDS_DECISION' | 'FAIL', facts). NEEDS_DECISION only when EVERY condition holds; G8 itself
    stays FAIL either way (this never turns it into PASS)."""
    exp = dict(R14_DEFAULT_EXPECT)
    exp.update(expect or {})
    conds = []

    def c(name, ok, value):
        conds.append({"condition": name, "ok": bool(ok), "value": value})

    st = record.get("status")
    c("G8 record status == FAIL (not BLOCKED/STALE/ERROR)", st == "FAIL", st)
    ec = record.get("exit_code")
    c("G8 record exit code non-zero", is_num(ec) and ec != 0, ec)
    c("inputs.json missing_inputs empty", inputs.get("missing_inputs") == [], inputs.get("missing_inputs"))
    c("inputs.json missing_checker empty", inputs.get("missing_checker") == [], inputs.get("missing_checker"))
    rows = check.get("rows") if isinstance(check.get("rows"), list) else []
    c("g8_budget_check rows present", bool(rows), len(rows))
    nonpass = [r for r in rows if r.get("status") != "PASS"]
    np_ids = [[r.get("id"), r.get("status")] for r in nonpass]
    c("exactly one row with status != PASS", len(nonpass) == 1, np_ids)
    c("the non-PASS row is %s" % R14_ID, len(nonpass) == 1 and nonpass[0].get("id") == R14_ID, np_ids)
    r14 = next((r for r in rows if r.get("id") == R14_ID), None) or {}
    c("%s present" % R14_ID, bool(r14), bool(r14))
    c("R14 status == FAIL", r14.get("status") == "FAIL", r14.get("status"))
    c("R14 limit_violation is true", r14.get("limit_violation") is True, r14.get("limit_violation"))
    rc, sd = r14.get("recomputed"), r14.get("stated")
    both = is_num(rc) and is_num(sd)
    c("R14 recomputed and stated present", both, [rc, sd])
    c("|recomputed - stated| <= 0.05", both and abs(rc - sd) <= 0.05 + 1e-9,
      round(abs(rc - sd), 6) if both else None)
    c("500.0 < recomputed <= 510.0", is_num(rc) and 500.0 < rc <= 510.0, rc)
    c("500.0 < stated <= 510.0", is_num(sd) and 500.0 < sd <= 510.0, sd)
    c('R14 limit == "<= 500.0"', r14.get("limit") == "<= 500.0", r14.get("limit"))
    il, vb = r14.get("ilim500_max_mA"), r14.get("vbus_domain_mA")
    c("ilim500_max_mA == %s" % exp["ilim500_max_mA"], is_num(il) and abs(il - exp["ilim500_max_mA"]) <= 1e-9, il)
    c("vbus_domain_mA within %s of %s" % (exp["vbus_domain_tol_mA"], exp["vbus_domain_mA"]),
      is_num(vb) and abs(vb - exp["vbus_domain_mA"]) <= exp["vbus_domain_tol_mA"] + 1e-12, vb)
    c("R14 unquantified_in_sum empty", r14.get("unquantified_in_sum") == [], r14.get("unquantified_in_sum"))
    for rid in ("reproduce", "circuit_binding"):
        row = next((r for r in rows if r.get("id") == rid), None)
        c("row %s PASS" % rid, bool(row) and row.get("status") == "PASS", (row or {}).get("status"))
    c("intent_errors empty", check.get("intent_errors") == [], check.get("intent_errors"))
    wn = check.get("waiver_notes")
    invalid = [s for s in flatten_strings(wn) if "invalid" in s.lower()]
    c("waiver_notes present and none contains 'invalid'", isinstance(wn, list) and not invalid,
      invalid if invalid else wn)
    oi = check.get("open_intent_items_blocking_G8")
    ids = [i.get("id") if isinstance(i, dict) else i for i in oi] if isinstance(oi, list) else None
    c("open_intent_items_blocking_G8 ids subset of %s" % sorted(R14_ALLOWED_OPEN_ITEMS),
      ids is not None and set(ids) <= R14_ALLOWED_OPEN_ITEMS, ids)
    ok = all(x["ok"] for x in conds)
    owner_open = set(open_decisions(manifest))
    annotated = []
    for r in nonpass:
        mentioned = sorted(set(DECISION_ID.findall(json.dumps(r, ensure_ascii=False))))
        od = [m for m in mentioned if m in owner_open]
        annotated.append({"id": r.get("id"), "status": r.get("status"), "detail": str(r.get("detail"))[:300],
                          "decision_ids": mentioned, "owner_decision": od,
                          "note": "owner decision" if od else None})
    facts = {"conditions": conds, "broken": [x["condition"] for x in conds if not x["ok"]],
             "non_pass_rows": annotated, "expect": exp, "g8_status": st,
             "manifest_open_decisions": sorted(owner_open)}
    return ("NEEDS_DECISION" if ok else "FAIL"), facts


def st_g8_classify(run, rec):
    s60 = run.records.get("60_gates") or {}
    rows = {r["gate"]: r for r in (s60.get("facts") or {}).get("gates", [])}
    if "G8" not in run.gates:
        rec["facts"]["reason"] = "G8 not in --gates"
        return "SKIPPED"
    g8 = rows.get("G8")
    if not g8:
        rec["errors"].append("60_gates has no G8 result")
        return "FAIL"
    rec["facts"]["g8_status"] = g8.get("status")
    if g8.get("status") == "PASS":
        rec["facts"]["verdict"] = "G8 PASS (nothing to classify)"
        return "PASS"
    graw = run.dir / "raw" / "gates" / "G8"
    paths = [graw / n for n in ("record.json", "inputs.json", "g8_budget_check.json")]
    rec["inputs"] = hash_map(paths)
    missing = [rel(p) for p in paths if not p.is_file()]
    if missing:
        rec["errors"].append("G8 %s: raw evidence missing %s -> FAIL" % (g8.get("status"), missing))
        return "FAIL"
    status, facts = classify_g8(load_json(paths[0]), load_json(paths[1]), load_json(paths[2]), run.r14_expect,
                                run.manifest)
    rec["facts"].update(facts)
    if status == "FAIL":
        rec["errors"].append("G8 %s; R14 rule not met: %s; non-PASS rows %s" % (
            g8.get("status"), "; ".join(facts["broken"])[:600],
            ["%s %s%s" % (r["id"], r["status"], " (owner decision %s)" % r["owner_decision"] if r["owner_decision"]
                          else "") for r in facts["non_pass_rows"]]))
    return status


# --------------------------------------------------------------------------------------------- 75 lines
#every circuit LINE determined and explained, every part on >= 1 line. runner/lines.py validates
# <D>/08_review_gate/lines.json (schema echoes.pcb.lines/1) against the default build's netlist; a missing, stale or
# incomplete catalogue FAILs verify, answerable previews (owner_decision / release) need this stage PASS, and every
# preview needs its inputs unchanged since the verify run (lines_stage_problems; render_bundle rechecks the same).
LINES_STAGE = "75_lines"
LINES_PY = RUNNER_DIR / "lines.py"
_LINES_MOD = []


def lines_module():
    """runner/lines.py, loaded from its file (never another module named `lines` earlier on sys.path)."""
    if not _LINES_MOD:
        import importlib.util
        mod = sys.modules.get("lines")
        if mod is None or pathlib.Path(getattr(mod, "__file__", "") or "").resolve() != LINES_PY.resolve():
            spec = importlib.util.spec_from_file_location("pcbrun_lines", str(need_file(str(LINES_PY), "lines.py")))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        _LINES_MOD.append(mod)
    return _LINES_MOD[0]


def lines_inputs(d):
    """(default build netlist, lines.json, validator): the files 75_lines hashes."""
    return d.build / (d.name + ".net"), d.dir / lines_module().LINES_REL, LINES_PY


def lines_blurb(res):
    """The one-glance verdict (stage facts, summary.json `lines`)."""
    c = res["counts"]
    return {"status": res["status"], "reason": res["reason"], "stale": res["stale"], "missing": res["missing"],
            "lines": c["lines"], "parts": "%d/%d" % (c["parts_covered"], c["parts_total"]),
            "nets": "%d/%d" % (c["nets_covered"], c["nets_total"]), "bad_hops": c["bad_hops"],
            "bad_taps": c["bad_taps"], "other_problems": c["other_problems"]}


def st_lines(run, rec):
    """75_lines: <D>/08_review_gate/lines.json (every circuit line explained, every part and net on a line) checked
    against the default build's netlist by lines.py. Inputs hashed: the netlist, lines.json, lines.py; a missing
    lines.json FAILs and is listed in absent_inputs (its appearance reruns a resumed stage). Full result:
    raw/lines_check.json."""
    L = lines_module()
    d = run.d
    f = rec["facts"]
    net, lp, validator = lines_inputs(d)
    rec["inputs"] = hash_map([net, lp, validator])
    f.update(netlist=rel(net), lines_file=rel(lp), absent_inputs=[] if lp.is_file() else [rel(lp)])
    if not net.is_file():
        rec["errors"].append("the default build netlist %s is missing" % rel(net))
        return "FAIL"
    res = L.check(net, lp, design=d.id, pin_names=d.sch_build / "sch.net")
    raw = run.dir / "raw" / "lines_check.json"
    util.atomic_write_json(raw, L.jsonable(res))
    rec["outputs"] = hash_map([raw])
    f.update(lines_blurb(res))
    f.update(counts=res["counts"], stale_reason=res["stale_reason"], netlist_sha256=(res["netlist"] or {}).get("sha256"),
             lines_netlist=res["lines_netlist"], uncovered_parts=res["uncovered_parts"][:80],
             uncovered_nets=res["uncovered_nets"][:80], bad_hops=res["bad_hops"][:20], bad_taps=res["bad_taps"][:20],
             unknown_refs=res["unknown_refs"][:40], unknown_nets=res["unknown_nets"][:40],
             line_problems=[{"line": k, "errors": v["errors"][:4]} for k, v in res["lines"].items() if v["errors"]][:30],
             marker=L.marker(res), result=rel(raw))
    if res["status"] == "PASS":
        return "PASS"
    head = res["reason"]                                 # "N parts / M nets without an explained line;..."
    if res["missing"]:
        head += " -> write %s" % rel(lp)
    elif res["stale"]:
        head += " -> re-check every line against this netlist and update its sha256"
    rec["errors"].append(head)
    rec["errors"] += [e for e in res["errors"] if not e.endswith(L.COVERAGE_TAIL)][:8]
    rec["errors"] += ["%s: %s" % (k, e) for k, v in res["lines"].items() for e in v["errors"]][:12]
    return "FAIL"


def lines_stage_problems(vr, kind):
    """(facts, problems) of the verify run's 75_lines for a preview of --kind `kind`.
    - Every kind: a 75_lines input changed since the verify run (the netlist, lines.json or lines.py re-hashed, or a
      lines.json that was absent appeared) is a stale verify run -> re-verify (`--resume` reruns 75 onward). The same
      rule render_bundle applies: it rechecks every file the run hashed, 08_review_gate/lines.json included.
    - owner_decision / release (stage_approval): 75_lines must also be PASS; a verify run without the stage (older
      than the line check) does not qualify.
    - diagnostic: 75_lines FAIL or absent is only noted (`required` false); the render lists a FAIL under open issues."""
    r75 = load_stage(vr, LINES_STAGE)
    st = eff(r75)
    lf = (r75 or {}).get("facts") or {}
    facts = {"stage_status": st, "reason": lf.get("reason"), "parts": lf.get("parts"), "nets": lf.get("nets"),
             "required": kind != "diagnostic"}
    probs = []
    what = "a %s preview" % PREVIEW_PURPOSE[kind]
    if r75 is None:
        if kind != "diagnostic":
            probs.append("%s needs %s PASS; the verify run has none (it predates the line check) -> re-verify"
                         % (what, LINES_STAGE))
        return facts, probs
    if kind != "diagnostic" and st != "PASS":
        probs.append("%s needs %s PASS, it is %s: %s -> explain every line in %s and re-verify" % (
            what, LINES_STAGE, st, lf.get("reason") or "; ".join(r75.get("errors") or [])[:300],
            lf.get("lines_file") or lines_module().LINES_REL))
    bad = hashes_match(r75.get("inputs")) + ["%s now exists" % r for r in lf.get("absent_inputs") or []
                                             if absp(r).exists()]
    facts["changed_since_verify"] = bad[:20]
    if bad:
        probs.append("%s: the line catalogue inputs changed since the verify run (%s): %s -> re-verify (--resume "
                     "reruns %s onward)" % (what, LINES_STAGE, bad[:6], LINES_STAGE))
    return facts, probs


def audit_inputs(d):
    rows = {}
    for p in (d.schematic_py, SYSTEM_DIR / "pcbsys" / "sch_hier.py", SYSTEM_DIR / "pcbsys" / "erc_policy.py",
              SYSTEM_DIR / "toolchain.lock.json"):
        rows[rel(p) if p.is_file() else str(p)] = sha(p) if p.is_file() else None
    erc = None
    if d.pro.is_file():
        try:
            erc = load_json(d.pro).get("erc")
        except ValueError:
            erc = "unparsable"
    rows["kicad_pro#erc"] = util.sha256_canonical(erc)
    return rows, util.sha256_canonical(rows)


def st_audit(run, rec):
    d = run.d
    rows, h = audit_inputs(d)
    last_p = runs_root(d.id) / "audit_last.json"
    last = load_json(last_p) if last_p.is_file() else None
    rec["facts"]["audit_inputs"] = rows
    rec["facts"]["audit_hash"] = h
    if not run.audit and last and last.get("hash") == h:
        rec["facts"]["reason"] = "audit not due: inputs unchanged since %s (%s)" % (last.get("at"), last.get("run"))
        return "SKIPPED"
    rec["facts"]["why"] = "--audit" if run.audit else ("first audit" if not last else "audit inputs changed")
    stage = rec["stage"]
    # 1. regeneration proof
    regen = run.dir / "work" / "regen"
    cmd, _, _ = run.run_cmd(stage, "regen", circuit_argv(d.schematic_py, "--out", regen, "--no-check"),
                            run.work(stage, "regen_cwd"), run.timeout("schematic"), "circuit")
    rec["commands"].append(cmd)
    rec["errors"] += ["regen: %s" % e for e in cmd_errors(cmd)]
    diffs = []
    for p in d.project_files():
        if p.suffix != ".kicad_sch":
            continue
        q = regen / p.relative_to(d.circ)
        if not q.is_file():
            diffs.append("%s: not regenerated" % rel(p))
        elif q.read_bytes() != p.read_bytes():
            diffs.append("%s: regenerated bytes differ" % rel(p))
    rec["facts"]["regeneration"] = {"differences": diffs, "identical": not diffs}
    if diffs:
        rec["errors"].append("regeneration proof: %s" % diffs[:10])
    # 2. KiCad ERC with default severities on a scratch copy (disclosure)
    scratch = run.work(stage, "erc_default")
    for p in d.project_files() + [d.circ / "sym-lib-table", d.circ / "fp-lib-table"]:
        if p.is_file():
            q = scratch / p.relative_to(d.circ)
            q.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, q)
    if (d.circ / "lib").is_dir():
        shutil.copytree(d.circ / "lib", scratch / "lib", dirs_exist_ok=True)
    spro = scratch / d.pro.name
    if spro.is_file():
        doc = load_json(spro)
        stripped = sorted(((doc.get("erc") or {}).get("rule_severities") or {}).items())
        (doc.get("erc") or {}).pop("rule_severities", None)
        util.atomic_write_json(spro, doc)
        rec["facts"]["erc_rule_severities_stripped"] = stripped
    out_json = run.dir / "raw" / "erc_default_severities.json"
    cmd, _, _ = run.run_cmd(stage, "erc_default", kicad_argv("sch", "erc", "--format", "json", "--severity-all",
                                                             "--output", out_json, scratch / d.root_sch.name),
                            scratch, run.timeout("kicad"), "kicad")
    rec["commands"].append(cmd)
    if cmd["timed_out"] or cmd["exit_code"] not in (0, 5) or not out_json.is_file():
        rec["errors"].append("default-severity ERC did not run: %s" % (cmd_errors(cmd) or "no report"))
    else:
        rep = load_json(out_json)
        by = {}
        for s in rep.get("sheets", []):
            for v in s.get("violations", []):
                k = "%s/%s" % (v.get("severity"), v.get("type"))
                by[k] = by.get(k, 0) + 1
        rec["facts"]["erc_default_severities"] = {"violations_by_type": by, "report": rel(out_json)}
    # 3. native dry run
    rec["facts"]["native_dry_run"] = "not_available (pcbsys.native exposes no dry mode)"
    rec["outputs"] = hash_map([out_json])
    if not rec["errors"]:
        util.atomic_write_json(last_p, {"hash": h, "at": now_iso(), "run": rel(run.dir)})
    return "FAIL" if rec["errors"] else "PASS"


# --------------------------------------------------------------------------------------------- 90 approval pack
# CONVENTIONS 4a: the GENERATED, approvable part of <D>/07_approval/ is limits.json/.md,
# built from gate evidence only. No approval / decision-derived status is ever written into the design tree (it would
# sit inside reviewable content): the per-sheet status is derived at render time (render_bundle.py -> index.md and
# <preview run>/derived/sheet_status.json). The hand-kept waivers.md and safety.md are only looked at (hashed when
# present, listed when missing), never created or written.

GENERATED_BANNER = "generated by pcbrun - do not hand-edit"
APPROVAL_DIR = "07_approval"
HAND_KEPT = ("safety.json", "rationale.md")               # CONVENTIONS 4a.4: data + reasoning, never a decision
PACK_OUTPUTS = ("limits.json", "limits.md", "safety.md")    # safety.md only when safety.json exists (from it)
INTERIM_SAFETY_MD = "safety.md"                              # hand-kept interim while safety.json does not exist
CAD_TABLES = ("board", "outline", "cutouts", "holes", "keepouts", "height_envelopes", "overhang_allowances", "anchors",
              "clearances", "tolerances")
CAD_TEXT_KEYS = ("reason", "datum", "derived_from", "note")
LIMIT_RE = re.compile(r"^\s*(<=|>=|<|>)\s*(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*$")
WITHIN_RE = re.compile(r"^\s*within\s*\[\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*\]")


def repo_rel(p):
    """Repo-relative path (`pcb/...`, the form gate records and g8_limits.json use); absolute posix outside."""
    r = rel(p)
    return r if (r.startswith("/") or re.match(r"^[A-Za-z]:/", r)) else "pcb/" + r


def g8_row_limit_keys(budget_py):
    """({row id: [limits-file keys]}, problem | None): the constant keys each G8 row function of pcbsys budget.py
    `rows_for` passes to `_lim(limits, "<key>")` (read with ast, never imported). Keys a row names in its own fields
    (rating_key, capacity_key) are joined separately from the evidence."""
    try:
        tree = ast.parse(pathlib.Path(budget_py).read_text(encoding="utf-8"), filename=str(budget_py))
    except (OSError, SyntaxError) as exc:
        return {}, "budget.py unreadable: %s" % exc
    fn = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "rows_for"), None)
    if fn is None:
        return {}, "budget.py has no rows_for(): limit keys joined only where a row names them"
    keys = {}
    for n in ast.walk(fn):
        if isinstance(n, ast.FunctionDef) and n is not fn:
            keys[n.name] = sorted({c.args[1].value for c in ast.walk(n)
                                   if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "_lim"
                                   and len(c.args) >= 2 and isinstance(c.args[1], ast.Constant)
                                   and isinstance(c.args[1].value, str)})
    out = {}
    for c in ast.walk(fn):
        if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "_row" and len(c.args) >= 3 \
                and isinstance(c.args[0], ast.Constant) and isinstance(c.args[2], ast.Name):
            out[c.args[0].value] = keys.get(c.args[2].id, [])
    return (out, None) if out else ({}, "budget.py rows_for() has no _row(...) calls: limit keys joined only where "
                                         "a row names them")


def limit_margin(row):
    """(op, limit value, margin, margin % of the limit) of a row: margin = limit - stated for <= / <, stated - limit
    for >= / >, the smaller distance to either end for `within [a, b]`; negative = violated. None where the limit is
    not one bound on one number (the row's own text stays unchanged in `limit`)."""
    lim, st = row.get("limit"), row.get("stated")
    if not isinstance(lim, str):
        return None, None, None, None
    m = LIMIT_RE.match(lim)
    if m:
        op, v = m.group(1), float(m.group(2))
        if not is_num(st):
            return op, v, None, None
        mg = v - st if op in ("<=", "<") else st - v
        return op, v, round(mg, 6), (round(100.0 * mg / abs(v), 2) if v else None)
    m = WITHIN_RE.match(lim)
    if m:
        lo, hi = float(m.group(1)), float(m.group(2))
        vals = st if isinstance(st, list) else [st]
        if not vals or not all(is_num(x) for x in vals):
            return "within", [lo, hi], None, None
        mg = min(min(vals) - lo, hi - max(vals))
        return "within", [lo, hi], round(mg, 6), None
    return None, None, None, None


def g8_gate_state(run):
    """(status, action, record) of G8 as stage 60 of this run reports it (unchanged), NOT_RUN when it did not run."""
    if "G8" not in (getattr(run, "gates", None) or []):
        return "NOT_RUN", "G8 not in --gates of this run", None
    row = next((g for g in ((run.records.get("60_gates") or {}).get("facts") or {}).get("gates", [])
                if g.get("gate") == "G8"), None)
    if row is None:
        return "NOT_RUN", "60_gates has no G8 result", None
    return (row.get("status") or "UNKNOWN"), row.get("action"), row.get("record")


def gate_status_of(run, gate):
    if gate not in (getattr(run, "gates", None) or []):
        return "NOT_RUN"
    row = next((g for g in ((run.records.get("60_gates") or {}).get("facts") or {}).get("gates", [])
                if g.get("gate") == gate), None)
    return (row or {}).get("status") or "NOT_RUN"


def g8_pack(run, d, gaps):
    """The G8 part of limits.json: every row of this run's G8 evidence joined with 04_checks/g8_limits.json, and
    every limits-file entry with the rows that use it. The gate status (unchanged) is on every row."""
    status, action, record = g8_gate_state(run)
    graw = run.dir / "raw" / "gates" / "G8"
    chk_p, rec_p, inp_p = graw / "g8_budget_check.json", graw / "record.json", graw / "inputs.json"
    lim_p = d.dir / "04_checks" / "g8_limits.json"
    budget_py = SYSTEM_DIR / "pcbsys" / "budget.py"
    out = {"gate": "G8", "gate_status": status, "gate_action": action, "record": record, "record_status": None,
           "gate_input_id": None, "evidence": None, "rows": [], "limits_file_entries": [], "problems": []}
    limits = []
    if lim_p.is_file():
        try:
            doc = load_json(lim_p)
            limits = [e for e in (doc.get("limits") or []) if isinstance(e, dict) and e.get("key")]
        except ValueError as exc:
            out["problems"].append("04_checks/g8_limits.json is not JSON: %s" % exc)
        out["limits_file"] = {"path": repo_rel(lim_p), "sha256": sha(lim_p)}
    else:
        out["limits_file"] = {"path": repo_rel(lim_p), "sha256": None}
        gaps.append("04_checks/g8_limits.json missing")
    by_key = {e["key"]: e for e in limits}
    check = None
    if status == "NOT_RUN" or not chk_p.is_file():
        out["problems"].append("no G8 evidence in this run (%s): no G8 rows" % (action if status == "NOT_RUN"
                                                                               else "raw g8_budget_check.json missing"))
    else:
        check = load_json(chk_p)
        out["evidence"] = {"g8_budget_check_sha256": sha(chk_p)}
        if rec_p.is_file():
            r = load_json(rec_p)
            out["record_status"], out["gate_input_id"] = r.get("status"), r.get("gate_input_id")
        if inp_p.is_file():
            inp = load_json(inp_p)
            used = {x.get("path"): x.get("sha256") for x in (inp.get("inputs") or []) + (inp.get("checker") or [])
                    if isinstance(x, dict)}
            out["limits_file"]["sha256_read_by_record"] = used.get(out["limits_file"]["path"])
            out["checker_budget_py_sha256_in_record"] = used.get(repo_rel(budget_py))
    if "sha256_read_by_record" in out["limits_file"]:
        s_now, s_rec = out["limits_file"]["sha256"], out["limits_file"]["sha256_read_by_record"]
        out["limits_file"]["equal_to_record"] = None if s_rec is None else s_now == s_rec
        if s_rec is not None and s_now != s_rec:
            out["problems"].append("04_checks/g8_limits.json changed after the G8 record read it (the rows show the "
                                   "record's verdicts, the quotes the current file)")
    keymap, kprob = g8_row_limit_keys(budget_py)
    out["join"] = {"basis": "limit keys: the row's own fields naming a g8_limits.json key, plus the constant keys "
                            "its function in pcbsys/budget.py rows_for passes to _lim() (ast)",
                   "budget_py": repo_rel(budget_py),
                   "budget_py_sha256": sha(budget_py) if budget_py.is_file() else None, "problem": kprob}
    brec = out.get("checker_budget_py_sha256_in_record")
    if brec and brec != out["join"]["budget_py_sha256"]:
        out["problems"].append("the join reads pcbsys/budget.py %s, the G8 record ran %s (re-run G8)"
                               % (short(out["join"]["budget_py_sha256"]), short(brec)))
    if kprob:
        out["problems"].append(kprob)
    used_by = {}
    for r in (check or {}).get("rows") or []:
        if not isinstance(r, dict):
            continue
        rid = r.get("id")
        named = sorted({s for s in flatten_strings({k: v for k, v in r.items() if k not in ("detail",)})
                        if s in by_key})
        keys = sorted(set(named) | set(keymap.get(rid, [])))
        op, lv, mg, mpct = limit_margin(r)
        for k in keys:
            used_by.setdefault(k, []).append(rid)
        srcs = []
        for k in keys:
            e = by_key.get(k)
            src = (e or {}).get("source") or {}
            srcs.append({"key": k, "in_limits_file": e is not None, "value": (e or {}).get("value"),
                         "unit": (e or {}).get("unit"), "quote": src.get("quote"), "path": src.get("path"),
                         "citation": src.get("citation"), "owner": (e or {}).get("owner")})
        out["rows"].append({
            "id": rid, "requirement": r.get("requirement"), "status": r.get("status"),
            "limit": r.get("limit"), "op": r.get("op") or op, "limit_value": lv, "unit": r.get("unit"),
            "recomputed": r.get("recomputed"), "stated": r.get("stated"), "margin": mg, "margin_pct_of_limit": mpct,
            "limit_violation": r.get("limit_violation"), "detail": r.get("detail"),
            "limit_keys": keys, "sources": srcs,
            "source_note": None if keys else "no g8_limits.json key: the bound is the G8 checker's own rule or "
                                             "budget-derived (see requirement)",
            "gate": "G8", "gate_status": status})
    for e in limits:
        src = e.get("source") or {}
        out["limits_file_entries"].append({
            "key": e["key"], "value": e.get("value"), "unit": e.get("unit"), "quote": src.get("quote"),
            "path": src.get("path"), "citation": src.get("citation"), "owner": e.get("owner"),
            "used_by_rows": used_by.get(e["key"], []), "gate": "G8", "gate_status": status})
    for k in sorted(set(used_by) - set(by_key)):
        out["problems"].append("row(s) %s use limit key %s, which 04_checks/g8_limits.json does not hold"
                               % (used_by[k], k))
    return out


def poly_summary(poly):
    pts = [p for p in poly if isinstance(p, (list, tuple)) and len(p) >= 2 and is_num(p[0]) and is_num(p[1])] \
        if isinstance(poly, list) else []
    if not pts:
        return "polygon (%s)" % ("%d points" % len(poly) if isinstance(poly, list) else "none")
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return "polygon %d pts, bbox x %s..%s y %s..%s mm, sha256 %s" % (
        len(pts), round(min(xs), 3), round(max(xs), 3), round(min(ys), 3), round(max(ys), 3),
        util.sha256_canonical(poly)[:12])


def cad_pack(run, d, gaps):
    """The CAD limits of 01_limits/current.json (`cad_constraints`) that matter for the prototype, one row each, with
    its limits_id and the G1 status (G1 consumes the limits file)."""
    p = d.dir / "01_limits" / "current.json"
    g1 = gate_status_of(run, "G1")
    out = {"path": repo_rel(p), "sha256": sha(p) if p.is_file() else None, "limits_id": None, "artifact_kind": None,
           "gate": "G1", "gate_status": g1, "rows": [], "not_tabulated": [], "problems": []}
    if not p.is_file():
        out["problems"].append("01_limits/current.json missing: no CAD limits")
        gaps.append("01_limits/current.json missing")
        return out
    try:
        doc = load_json(p)
    except ValueError as exc:
        out["problems"].append("01_limits/current.json is not JSON: %s" % exc)
        gaps.append("01_limits/current.json unreadable")
        return out
    out["limits_id"] = (doc.get("identity") or {}).get("limits_id")
    out["artifact_kind"] = doc.get("artifact_kind")
    cc = doc.get("cad_constraints")
    if not isinstance(cc, dict):
        out["problems"].append("01_limits/current.json has no cad_constraints object")
        gaps.append("01_limits/current.json has no cad_constraints")
        return out

    def row(section, item, limit, detail=None):
        out["rows"].append({"section": section, "item": item, "limit": limit, "detail": detail, "gate": "G1",
                            "gate_status": g1})

    def compact(x):
        return json.dumps(x, ensure_ascii=False, separators=(", ", ": "))

    for sec in CAD_TABLES:
        v = cc.get(sec)
        if v is None:
            continue
        if sec == "outline" and isinstance(v, dict):
            rest = {k: x for k, x in v.items() if k not in ("polygon",) + CAD_TEXT_KEYS}
            row(sec, "outline", "; ".join([poly_summary(v.get("polygon"))] + ["%s %s" % (k, compact(x))
                                                                                for k, x in rest.items()]),
                "; ".join(str(x) for x in (v.get("derived_from") or [])) or None)
        elif isinstance(v, dict):
            for k, x in v.items():
                row(sec, k, compact(x))
        elif isinstance(v, list):
            for i, it in enumerate(v):
                if not isinstance(it, dict):
                    row(sec, "#%d" % (i + 1), compact(it))
                    continue
                name = it.get("id") or it.get("role") or it.get("name") or "#%d" % (i + 1)
                bits = ([poly_summary(it["polygon"])] if "polygon" in it else []) + [
                    "%s %s" % (k, compact(x)) for k, x in it.items()
                    if k not in ("id", "role", "name", "polygon") + CAD_TEXT_KEYS]
                txt = "; ".join(str(it[k]) if not isinstance(it[k], list) else "; ".join(str(y) for y in it[k])
                                for k in CAD_TEXT_KEYS if it.get(k))
                row(sec, name, "; ".join(bits), txt or None)
        else:
            row(sec, sec, compact(v))
    out["not_tabulated"] = [k for k in cc if k not in CAD_TABLES]
    return out


def md_cell(x, n=None):
    s = x if isinstance(x, str) else ("-" if x is None else json.dumps(x, ensure_ascii=False))
    s = s.replace("|", "\\|").replace("\n", " ").replace("\r", " ")
    if n and len(s) > n:
        s = s[:n - 3] + "..."
    return s or "-"


def short(h):
    return h[:12] if isinstance(h, str) and h else "-"


def pack_header(title, d, hand, safety_md=None):
    miss = [n for n, v in hand.items() if v == "missing"]
    return ["> %s (stage 90_approval_pack of `pcbrun verify`: regenerate it, never edit it)" % GENERATED_BANNER, "",
            "# %s - %s" % (d.id, title), "",
            "This file is part of the approval pack (CONVENTIONS 4a.1), built from gate evidence only. **It is not an "
            "approval** and carries no approval or decision status: those are derived at render time, outside the "
            "design tree.", "",
            "- Hand-kept pack files (the design writer keeps them; pcbrun never creates or edits them): %s"
            % ", ".join("`%s` %s" % (n, "**MISSING**" if v == "missing" else "present") for n, v in hand.items()),
            ] + (["- **Missing hand-kept files: %s**" % ", ".join("`%s/%s`" % (APPROVAL_DIR, n) for n in miss)]
                 if miss else []) + (["- `safety.md`: %s" % safety_md] if safety_md else [])


def limits_md(doc, d):
    g8, cad = doc["g8"], doc["cad"]
    L = pack_header("limits", d, doc["hand_kept"], doc.get("safety_md"))
    L += ["- G8 gate status: **%s** (unchanged from stage 60_gates; %s); record `%s`; record status %s"
          % (g8["gate_status"], g8["gate_action"] or "-", g8["record"] or "-", g8["record_status"] or "-"),
          "- Limits file: `%s` sha256 %s%s" % (g8["limits_file"]["path"], short(g8["limits_file"]["sha256"]),
                                               {True: " (the file the G8 record read)",
                                                False: " (**changed after the G8 record read it**)"}.get(
                                                   g8["limits_file"].get("equal_to_record"), "")),
          "- CAD limits: `%s` limits_id `%s` (%s); G1 gate status: **%s**"
          % (cad["path"], cad["limits_id"] or "-", cad["artifact_kind"] or "artifact_kind -", cad["gate_status"])]
    L += ["- Problem: %s" % md_cell(p) for p in g8["problems"] + cad["problems"]]
    L += ["- Gap: %s" % md_cell(x) for x in doc["gaps"]]
    L += ["", "## G8 rows (%d)" % len(g8["rows"]), "",
          "Every row of the G8 evidence of this verify run; status unchanged; margin = limit - stated (<=, <) or "
          "stated - limit (>=), negative = violated.", ""]
    if g8["rows"]:
        L += ["| Row | G8 gate | Row status | Requirement | Limit | Unit | Stated | Recomputed | Margin | Source |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for r in g8["rows"]:
            src = "; ".join("`%s`: \"%s\" (`%s`)" % (s["key"], s["quote"] or "-", s["path"] or "-")
                            if s["in_limits_file"] else "`%s`: not in g8_limits.json" % s["key"]
                            for s in r["sources"]) or r["source_note"]
            mg = "-" if r["margin"] is None else "%s%s" % (md_cell(r["margin"]), "" if r["margin_pct_of_limit"] is None
                                                            else " (%s %%)" % md_cell(r["margin_pct_of_limit"]))
            L.append("| %s | %s | **%s** | %s | %s | %s | %s | %s | %s | %s |" % (
                md_cell(r["id"]), md_cell(r["gate_status"]), md_cell(r["status"]), md_cell(r["requirement"], 120),
                md_cell(r["limit"]), md_cell(r["unit"]), md_cell(r["stated"], 80), md_cell(r["recomputed"], 80), mg,
                md_cell(src, 400)))
    else:
        L.append("No G8 rows: %s." % "; ".join(g8["problems"] or ["the G8 evidence has no rows"]))
    L += ["", "## Limits-file entries (`04_checks/g8_limits.json`, %d)" % len(g8["limits_file_entries"]), "",
          "| Key | Value | Unit | Used by rows | G8 gate | Quote | Source path | Owner |",
          "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for e in g8["limits_file_entries"]:
        L.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            md_cell(e["key"]), md_cell(e["value"]), md_cell(e["unit"]),
            md_cell(", ".join(e["used_by_rows"]) or "no row of this run"), md_cell(e["gate_status"]),
            md_cell(e["quote"], 200), md_cell(e["path"]), md_cell(e["owner"], 160)))
    L += ["", "## CAD limits (`01_limits/current.json`, limits_id `%s`, %d)" % (cad["limits_id"] or "-",
                                                                                len(cad["rows"])), ""]
    if cad["rows"]:
        L += ["| Section | Item | Limit | Why / datum | G1 gate |", "| --- | --- | --- | --- | --- |"]
        for r in cad["rows"]:
            L.append("| %s | %s | %s | %s | %s |" % (md_cell(r["section"]), md_cell(r["item"]),
                                                     md_cell(r["limit"], 300), md_cell(r["detail"], 200),
                                                     md_cell(r["gate_status"])))
    else:
        L.append("No CAD limits: %s." % "; ".join(cad["problems"] or ["no cad_constraints rows"]))
    if cad["not_tabulated"]:
        L += ["", "Other `cad_constraints` sections, not tabulated here: %s." % ", ".join(
            "`%s`" % k for k in cad["not_tabulated"])]
    return "\n".join(L) + "\n"


def st_approval_pack(run, rec):
    d = run.d
    f = rec["facts"]
    if eff(run.records.get("40_schematic")) != "PASS":
        f["reason"] = "40_schematic is not PASS: no pack"
        return "SKIPPED"
    adir = d.dir / APPROVAL_DIR
    hand = {n: ("present" if (adir / n).is_file() else "missing") for n in HAND_KEPT}
    f["hand_kept"] = hand
    f["hand_kept_missing"] = ["%s/%s" % (APPROVAL_DIR, n) for n, v in hand.items() if v == "missing"]
    gen_safety = (adir / "safety.json").is_file()
    interim = [] if gen_safety else [adir / INTERIM_SAFETY_MD]  # a hand-kept input until safety.json exists
    f["safety_md"] = "generated from safety.json" if gen_safety else (
        "interim, hand-kept (no safety.json yet)" if (adir / INTERIM_SAFETY_MD).is_file() else "missing (no safety.json)")
    gaps = []
    g8 = g8_pack(run, d, gaps)
    cad = cad_pack(run, d, gaps)
    lim_doc = {"_generated": GENERATED_BANNER, "generator": "pcb/system/runner/pcbrun.py stage 90_approval_pack",
               "kind": "echoes.pcb.approval_pack.limits", "version": 1, "design": d.id,
               "not_an_approval": "approval pack content from gate evidence (CONVENTIONS 4a.1); it approves nothing and "
                                  "carries no approval / decision status",
               "hand_kept": hand, "safety_md": f["safety_md"], "g8": g8, "cad": cad, "gaps": gaps}
    outs = {"limits.json": util.dumps_json(lim_doc), "limits.md": limits_md(lim_doc, d).encode("utf-8")}
    if gen_safety:                                       # safety.md GENERATED from the canonical register (4a.4)
        import approvals
        try:
            sdoc = load_json(adir / "safety.json")
            probs = approvals.safety_problems(sdoc, d.id)
        except ValueError as exc:
            sdoc, probs = None, ["not JSON: %s" % exc]
        f["safety_json_problems"] = probs
        if probs:                                        # an invalid register fails the stage; no safety.md from it
            rec["errors"] += ["07_approval/safety.json: %s" % p for p in probs[:20]]
        else:
            outs["safety.md"] = approvals.safety_md(sdoc).encode("utf-8")
    graw = run.dir / "raw" / "gates" / "G8"
    rec["inputs"] = hash_map([graw / n for n in ("record.json", "inputs.json", "g8_budget_check.json")]
                             + [d.dir / "04_checks" / "g8_limits.json", d.dir / "01_limits" / "current.json",
                                SYSTEM_DIR / "pcbsys" / "budget.py", RUNNER_DIR / "approvals.py"]
                             + [adir / n for n in HAND_KEPT] + interim)
    f["absent_inputs"] = [rel(p) for p in [adir / n for n in HAND_KEPT] + interim if not p.is_file()]
    for n, data in outs.items():                         # limits.json / limits.md (+ safety.md); nothing else
        util.atomic_write_bytes(adir / n, data)
    rec["outputs"] = hash_map([adir / n for n in outs])
    f["written"] = sorted(outs)
    f.update(dir=rel(adir), g8_gate_status=g8["gate_status"], g8_rows=len(g8["rows"]),
             limits_file_entries=len(g8["limits_file_entries"]), cad_rows=len(cad["rows"]),
             cad_limits_id=cad["limits_id"], gaps=gaps, problems=g8["problems"] + cad["problems"])
    return "FAIL" if rec["errors"] else "PASS"


# --------------------------------------------------------------------------------------------- state

def newest_gate_records(d):
    out = {}
    gdir = d.dir / "reports" / "gates"
    for p in sorted(x for x in gdir.iterdir() if x.is_dir()) if gdir.is_dir() else []:
        parts = p.name.split("_", 2)
        if len(parts) < 3:
            continue
        g = parts[2]
        rp = p / "record.json"
        status = None
        if rp.is_file():
            try:
                status = load_json(rp).get("status")
            except ValueError:
                status = "unparsable"
        out[g] = {"folder": rel(p), "status": status}
    return out


def st_state(run, rec):
    d = run.d
    stage = rec["stage"]
    ins = hash_map(d.state_inputs())
    rec["inputs"] = ins
    f = rec["facts"]
    f["design_inputs"] = len(ins)
    f["revision"] = active_intent.revision_state(d.dir)   # target (active.json) vs built (the artifacts' own binding)
    cmd, out, _ = run.run_cmd(stage, "pcbsys_status", pcbsys_argv("status", d.id), run.work(stage),
                              run.timeout("status"), "pcbsys")
    rec["commands"].append(cmd)
    (run.dir / "raw" / "pcbsys_status.txt").write_text(out, encoding="utf-8")
    f["pcbsys_status"] = {"exit_code": cmd["exit_code"], "raw": rel(run.dir / "raw" / "pcbsys_status.txt")}
    rec["errors"] += ["pcbsys status: %s" % e for e in cmd_errors(cmd)]
    gates = {}
    for g in ("G1", "G2", "G3", "G8"):
        c, js, o = gate_show(run, stage, g, "%s_show" % g)
        rec["commands"].append(c)
        graw = run.dir / "raw" / "gates" / g
        graw.mkdir(parents=True, exist_ok=True)
        (graw / "show.json").write_text(o, encoding="utf-8")
        if not isinstance(js, dict):
            rec["errors"].append("%s gate show printed no JSON (exit %s)" % (g, c["exit_code"]))
            gates[g] = {"exit_code": c["exit_code"]}
            continue
        gates[g] = {"exit_code": c["exit_code"], "status": js.get("status"), "reason": str(js.get("reason"))[:400],
                    "record": js.get("record"),
                    "current": bool(js.get("gate_input_id")) and js.get("gate_input_id") == js.get(
                        "current_gate_input_id")}
    f["gates"] = gates
    pr = probe(d)
    f["locks"] = {k: pr[k] for k in ("run_state_lock", "kicad_locks", "review_copy_locks", "runner_lock")}
    f["processes"] = {"active_for_design": pr["processes"], "kicad": pr["kicad_processes"],
                      "probe_error": pr["probe_error"]}
    if pr["probe_error"]:
        rec["errors"].append("process probe: %s" % pr["probe_error"])
    f["newest_gate_records"] = newest_gate_records(d)
    pv = d.dir / "reports" / "previews"
    f["previews"] = sorted(p.name for p in pv.iterdir() if p.is_dir()) if pv.is_dir() else []
    if run.manifest is not None:
        m = run.manifest
        f["manifest"] = {"path": rel(run.manifest_path), "revision": m.get("revision"), "keys": sorted(m),
                         "open_decisions": open_decisions(m),
                         "expected_checks": sorted((m.get("expected_checks") or {}).keys())}
    f["writers_would_refuse"] = refusal_reasons(pr, True, True)
    return "FAIL" if rec["errors"] else "PASS"


# --------------------------------------------------------------------------------------------- iterate

def select_views(report, views, name):
    sheets = [{"page": 1, "stem": "root", "sheet": name, "svg": "%s.svg" % name}]
    for s in report.get("sheets") or []:
        sheets.append({"page": s.get("page"), "stem": pathlib.Path(s["file"]).stem, "sheet": s.get("name"),
                       "svg": "%s-%s.svg" % (name, s.get("name"))})
    if not views:
        return sheets, []
    want, sel, bad = [v.strip() for v in views.split(",") if v.strip()], [], []
    for w in want:
        hit = [s for s in sheets if (w.isdigit() and s["page"] == int(w)) or s["stem"] == w or s["sheet"] == w]
        if hit:
            sel += [h for h in hit if h not in sel]
        else:
            bad.append(w)
    return sel, bad


def st_iterate(run, rec):
    d = run.d
    stage = rec["stage"]
    rec["inputs"] = hash_map(d.source_inputs())
    if run.in_place:
        proj, report_p, argv = d.circ, d.sch_build / "sch_report.json", circuit_argv(d.schematic_py, "--no-check")
    else:
        proj = run.dir / "iterate_project"
        report_p = proj / "build_sch" / "sch_report.json"
        argv = circuit_argv(d.schematic_py, "--out", proj, "--no-check")
    cmd, out, _ = run.run_cmd(stage, "schematic_no_check", argv, run.work(stage, "cwd"), run.timeout("schematic"),
                              "circuit")
    rec["commands"].append(cmd)
    rec["errors"] += cmd_errors(cmd)
    marker, _, _ = parse_marker(out, "SCHEMATIC_OK", "SCHEMATIC_FAIL")
    rec["facts"]["marker"] = marker
    rec["facts"]["project"] = rel(proj)
    if rec["errors"] or not report_p.is_file():
        if not report_p.is_file():
            rec["errors"].append("no sch_report.json at %s" % rel(report_p))
        return "FAIL"
    report = load_json(report_p)
    sel, bad = select_views(report, run.views, d.name)
    if bad:
        rec["errors"].append("unknown view(s) %s (stems / page numbers: %s)" % (
            bad, [(s["page"], s["stem"]) for s in select_views(report, None, d.name)[0]]))
        return "FAIL"
    svg_all = run.work(stage, "svg_all")
    cmd, _, _ = run.run_cmd(stage, "export_svg", kicad_argv("sch", "export", "svg", "--output", svg_all,
                                                            proj / (d.name + ".kicad_sch")),
                            run.work(stage, "cwd"), run.timeout("kicad"), "kicad")
    rec["commands"].append(cmd)
    rec["errors"] += cmd_errors(cmd)
    views = run.dir / "views"
    views.mkdir(exist_ok=True)
    made = []
    for s in sel:
        src = svg_all / s["svg"]
        if not src.is_file():
            rec["errors"].append("kicad-cli wrote no %s" % s["svg"])
            continue
        dst = views / ("%02d_%s.svg" % (int(s["page"] or 0), s["stem"]))
        shutil.copyfile(src, dst)
        made.append(dst)
    note = views / "UNVERIFIED.txt"
    note.write_text("presentation-only, --no-check, not a checkpoint\n(pcbrun iterate %s; project %s)\n"
                    % ("--in-place" if run.in_place else "scratch", rel(proj)), encoding="utf-8")
    rec["facts"]["views"] = [rel(p) for p in made]
    rec["outputs"] = hash_map(made + [note] + (d.project_files() if run.in_place else []))
    return "FAIL" if rec["errors"] else "UNVERIFIED"


# --------------------------------------------------------------------------------------------- preview

# --kind -> the sealed `purpose` render_bundle writes into evidence/bundle.json and the index banner
PREVIEW_PURPOSE = {"diagnostic": "diagnostic", "owner_decision": "owner_decision", "release": "stage_approval"}
PREVIEW_NAME_TAG = {"diagnostic": "diag", "owner_decision": "decision", "release": "rg"}


def latest_verify_run(design):
    base = runs_root(design)
    cands = sorted((p for p in base.glob("*_verify*") if (p / "summary.json").is_file()), key=lambda p: p.name) \
        if base.is_dir() else []
    return cands[-1] if cands else None


def preview_preconditions(run, rec, vr, kind, name):
    f = rec["facts"]
    f["verify_run"] = rel(vr)
    recs = {}
    for s in ("10_circuit_default", "40_schematic", "60_gates"):
        recs[s] = load_stage(vr, s)
    # the expected hash of a file is the LAST one the verify run recorded (stage order, outputs after inputs): a
    # stage that regenerates a file it also read (schematic.py rewrites lib/<D>_local.kicad_sym) must not look
    # like a later edit (regression, r6.5 first preview)
    latest = {}
    for sp in sorted((vr / "stages").glob("*.json"), key=lambda p: p.name):
        srec = load_stage(vr, sp.stem) or {}
        for part in ("inputs", "outputs"):
            latest.update(srec.get(part) or {})
    for s in ("10_circuit_default", "40_schematic"):
        if eff(recs[s]) != "PASS":
            rec["errors"].append("verify run stage %s is %s (PASS required)" % (s, eff(recs[s])))
        else:
            keys = list(recs[s].get("inputs") or {}) + list(recs[s].get("outputs") or {})
            bad = hashes_match({k: latest[k] for k in dict.fromkeys(keys)})
            if bad:
                rec["errors"].append("design changed since the verify run (%s): %s -> re-verify" % (s, bad[:8]))
    if kind == "release":
        ran = {r["gate"]: r.get("status") for r in ((recs["60_gates"] or {}).get("facts") or {}).get("gates", [])}
        f["release_gates"] = ran
        miss = [g for g in ("G2", "G3", "G8") if g not in ran]
        if miss:
            rec["errors"].append("release preview needs 60_gates with G2 G3 G8; missing %s" % miss)
    f["lines"], lprobs = lines_stage_problems(vr, kind)  # 75_lines PASS for answerable kinds
    rec["errors"] += lprobs
    rev = ((recs["40_schematic"] or {}).get("facts") or {}).get("title_revision")
    f["title_revision"] = rev
    f["purpose"] = PREVIEW_PURPOSE[kind]
    if not name:
        if not rev:
            rec["errors"].append("no title revision in the verify run (pass --name)")
            return None
        name = "%s_%s_schematic_%s" % (datetime.date.today().strftime("%Y%m%d"), PREVIEW_NAME_TAG[kind],
                                       re.sub(r"[^A-Za-z0-9]+", "_", rev))
    f["name"] = name
    if (run.d.dir / "reports" / "previews" / name).exists():
        rec["errors"].append("preview %s already exists" % name)
    return name


# --------------------------------------------------------------------------------------------- summary

OWNER = {"10_circuit_default": "source (circuit.py)", "20_variants": "source (circuit.py)",
         "30_line_counts": "source / spec (line counts)", "40_schematic": "source (schematic.py)",
         "50_expected": "change manifest vs build", "60_gates": "gate evidence (pcbsys record)",
         "70_g8_classify": "G8 rows (see facts)",
         LINES_STAGE: "line catalogue (08_review_gate/lines.json)",
         "80_audit": "runner audit",
         "90_approval_pack": "approval pack inputs (07_approval: safety.json, rationale.md, G8 evidence)"}


def summarize(run, order, not_run, refused=None, extra=None):
    stages = [{"stage": n, "status": run.records[n]["status"], "effective": eff(run.records[n]),
               "duration_s": run.records[n].get("duration_s")} for n in order if n in run.records]
    effs = [s["effective"] for s in stages]
    if refused:
        status = "REFUSED"
    elif "FAIL" in effs:
        status = "FAIL"
    elif "NEEDS_DECISION" in effs:
        status = "NEEDS_DECISION"
    elif "UNVERIFIED" in effs:
        status = "UNVERIFIED"
    else:
        status = "PASS"
    blockers = []
    for n in order:
        r = run.records.get(n)
        if not r:
            continue
        if eff(r) == "FAIL":
            blockers.append({"stage": n, "owner": OWNER.get(n, "runner"), "errors": r.get("errors", [])[:6]})
        if eff(r) == "NEEDS_DECISION":
            rows = (r.get("facts") or {}).get("non_pass_rows", [])
            blockers.append({"stage": n, "owner": "owner decision", "rows": [x["id"] for x in rows],
                             "decision_ids": sorted({i for x in rows for i in x.get("decision_ids", [])})})
    for g in ((run.records.get("60_gates") or {}).get("facts") or {}).get("gates", []):
        if g.get("status") != "PASS":
            blockers.append({"gate": g["gate"], "status": g.get("status"), "owner": "gate %s" % g["gate"],
                             "reason": str(g.get("reason"))[:400]})
    code = {"PASS": EXIT_OK, "UNVERIFIED": EXIT_OK, "FAIL": EXIT_FAIL, "NEEDS_DECISION": EXIT_NEEDS_DECISION,
            "REFUSED": EXIT_REFUSED}[status]
    summ = {"design": run.design, "action": run.action, "run_dir": str(run.dir), "status": status, "exit_code": code,
            "stages": stages, "not_run": not_run, "blockers": blockers, "refused": refused or [],
            "finished_at": now_iso()}
    summ.update(extra or {})
    util.atomic_write_json(run.dir / "summary.json", summ)
    for s in stages:
        print("  %-20s %-16s %s" % (s["stage"], s["status"] + ("(%s)" % s["effective"]
                                                               if s["status"] == "RESUMED" else ""),
                                    "%.1fs" % (s["duration_s"] or 0)))
    for b in blockers:
        print("  BLOCKER %s" % json.dumps(b, ensure_ascii=False)[:600])
    for r in refused or []:
        print("  REFUSED %s" % r)
    LAST.update(run=run, summary=summ, line={"status": status, "exit_code": code, "run_dir": str(run.dir)})
    return code                                          # main prints the PCBRUN line last (after 99_review_page)


def versions():
    v = {"python": sys.version.split()[0], "pcbrun_sha256": sha(__file__)}
    k = os.environ.get("PCBRUN_KICAD_CLI")
    if k and k.lower() == "none":
        v["kicad_cli"] = "not probed (PCBRUN_KICAD_CLI=none)"
    else:
        try:
            rc, out, err, to = EXEC(kicad_argv("version", "--format", "commit"), str(RUNNER_DIR), 120,
                                    sub_env("kicad"))
            v["kicad_cli"] = out.strip() if rc == 0 else "unavailable: exit %s %s" % (rc, err.strip()[:200])
        except Exception as exc:
            v["kicad_cli"] = "unavailable: %s" % exc
    try:
        rc, out, err, _ = EXEC([circuit_python(), "--version"], str(RUNNER_DIR), 60, sub_env("pcbsys"))
        v["circuit_python"] = (out or err).strip() if rc == 0 else "unavailable: exit %s" % rc
    except Exception as exc:
        v["circuit_python"] = "unavailable: %s" % exc
    return v


# --------------------------------------------------------------------------------------------- actions

def setup_run(a, action, argv):
    d = Design(a.design)
    manifest, mpath = load_manifest(getattr(a, "manifest", None), d)
    run = Run(a.design, action, argv, resume=getattr(a, "resume", None))
    run.d, run.manifest, run.manifest_path = d, manifest, mpath
    run.jobs = getattr(a, "jobs", 4) or 4
    run.cmd_timeout = getattr(a, "cmd_timeout", None)
    run.timeout = lambda kind: int(run.cmd_timeout or TIMEOUTS[kind])
    run.write_run_json(versions())
    return run


def action_state(a, argv):
    run = setup_run(a, "state", argv)
    rec = do_stage(run, "00_state", st_state)
    f = rec["facts"]
    print("state %s: %d design inputs, gates %s, locks %s, active %d, previews %d" % (
        a.design, f.get("design_inputs", 0), {g: v.get("status") for g, v in (f.get("gates") or {}).items()},
        {k: bool(v) for k, v in (f.get("locks") or {}).items()},
        len((f.get("processes") or {}).get("active_for_design") or []), len(f.get("previews") or [])))
    return summarize(run, ["00_state"], [])


def guarded(run, a, argv, kicad_lock, run_state_lock, body):
    lock = None
    try:
        lock, notes = acquire_lock(a.design, argv)
        run.info["invocations"][-1]["lock_notes"] = notes
        util.atomic_write_json(run.dir / "run.json", run.info)
        pr = probe(run.d)
        util.atomic_write_json(run.dir / "raw" / "probe.json", pr)
        reasons = refusal_reasons(pr, kicad_lock, run_state_lock)
        if reasons:
            return summarize(run, [], [], refused=reasons)
        return body()
    except Refused as exc:
        return summarize(run, [], [], refused=[str(exc)])
    finally:
        if lock is not None:
            release_lock(lock)


def run_stages(run, plan, hard):
    order, not_run = [n for n, _ in plan], []
    for i, (name, fn) in enumerate(plan):
        rec = do_stage(run, name, fn)
        if eff(rec) == "FAIL" and name in hard:
            not_run = [n for n, _ in plan[i + 1:]]
            break
    return order, not_run


def action_verify(a, argv):
    run = setup_run(a, "verify", argv)
    gates = [g.strip() for g in (a.gates or ",".join(DEFAULT_GATES)).split(",") if g.strip()]
    if a.with_g2 and "G2" not in gates:
        gates.append("G2")
    run.gates = sorted(set(gates), key=lambda g: (len(g), g))
    run.audit = a.audit
    exp = {}
    if run.manifest and isinstance(run.manifest.get("r14_expect"), dict):
        exp.update(run.manifest["r14_expect"])
    if a.r14_expect:
        exp.update(load_json(a.r14_expect))
    run.r14_expect = exp

    def body():
        plan = [("10_circuit_default", st_circuit_default), ("20_variants", st_variants),
                ("30_line_counts", st_line_counts), ("40_schematic", st_schematic)]
        if run.manifest is not None:
            plan.append(("50_expected", st_expected))
        plan += [("60_gates", st_gates), ("70_g8_classify", st_g8_classify), (LINES_STAGE, st_lines),
                 ("80_audit", st_audit), ("90_approval_pack", st_approval_pack)]
        order, not_run = run_stages(run, plan, {"10_circuit_default", "40_schematic"})
        extra = {"gates": run.gates}
        r75 = run.records.get(LINES_STAGE)
        if r75:                                          # the line catalogue verdict at one glance
            lf = r75.get("facts") or {}
            extra["lines"] = {k: lf.get(k) for k in ("status", "reason", "stale", "missing", "lines", "parts", "nets",
                                                     "bad_hops", "bad_taps", "other_problems", "lines_file", "result")}
            extra["lines"]["stage_status"] = eff(r75)
        pf = (run.records.get("90_approval_pack") or {}).get("facts") or {}
        if pf.get("dir"):
            extra["approval_pack"] = {
                "dir": pf["dir"], "files": pf.get("written") or [], "not_an_approval": True,
                "hand_kept_missing": pf.get("hand_kept_missing"), "g8_gate_status": pf.get("g8_gate_status")}
        return summarize(run, order, not_run, extra=extra)

    return guarded(run, a, argv, True, True, body)


def action_iterate(a, argv):
    run = setup_run(a, "iterate", argv)
    run.views, run.in_place = a.views, a.in_place

    def body():
        order, not_run = run_stages(run, [("10_iterate", st_iterate)], set())
        return summarize(run, order, not_run)

    return guarded(run, a, argv, bool(a.in_place), False, body)


def verify_run_manifest(vr, d, rec):
    """(manifest path | None, base preview folder | None) for the render: the --manifest of the verify run's newest
    invocation that had one (run.json; relative = against the design folder), unchanged since the run hashed it (stage
    50 or 10 records), and that manifest's `base.preview`. No manifest is recorded explicitly in the facts."""
    f = rec["facts"]
    info = load_json(vr / "run.json") if (vr / "run.json").is_file() else {}
    arg = None
    for inv in reversed(info.get("invocations") or []):
        args = [str(x) for x in (inv.get("argv") or [])] if isinstance(inv, dict) else []
        arg = next((args[i + 1] for i, x in enumerate(args[:-1]) if x == "--manifest"), None) or next(
            (x.split("=", 1)[1] for x in args if x.startswith("--manifest=")), None)
        if arg:
            break
    if not arg:
        f.update(manifest=None, base_preview=None,
                 manifest_note="the verify run had no --manifest: the preview has no decision ledger and no base preview "
                               "from a manifest (render_bundle says so in index.md / CONTEXT.md)")
        return None, None
    p = pathlib.Path(arg)
    p = (p if p.is_absolute() else d.dir / p).resolve()
    if not p.is_file():
        rec["errors"].append("the verify run's --manifest %s no longer exists" % p)
        return None, None
    known = {}
    for s in ("10_circuit_default", "50_expected"):
        known.update({absp(k).resolve(): h for k, h in ((load_stage(vr, s) or {}).get("inputs") or {}).items()})
    if known.get(p) is not None and known[p] != sha(p):
        rec["errors"].append("the change manifest %s changed since the verify run hashed it -> re-verify" % rel(p))
    base = None
    try:
        doc = load_json(p)
    except ValueError as exc:
        rec["errors"].append("change manifest %s is not JSON: %s" % (rel(p), exc))
        return None, None
    bp = (doc.get("base") or {}).get("preview") if isinstance(doc, dict) and isinstance(doc.get("base"), dict) else None
    if bp:
        q = pathlib.Path(bp)
        cands = [q] if q.is_absolute() else [d.dir / q, util.repo_root() / q, pcb_root() / q]
        base = next((c.resolve() for c in cands if c.is_dir()), None)
        if base is None:
            rec["errors"].append("the change manifest's base.preview %s is not a folder" % bp)
    f.update(manifest=rel(p), base_preview=rel(base) if base else None, manifest_note=None)
    return p, base


def action_preview(a, argv):
    run = setup_run(a, "preview", argv)
    d = run.d
    vr = pathlib.Path(a.verify_run).resolve() if a.verify_run else latest_verify_run(a.design)
    state = {}

    def pre(run_, rec):
        if vr is None or not (vr / "stages").is_dir():
            rec["errors"].append("no verify run (pass --verify-run <run dir>)")
            return "FAIL"
        name = preview_preconditions(run_, rec, vr, a.kind, a.name)
        if rec["errors"]:
            return "FAIL"
        mf, base = verify_run_manifest(vr, d, rec)       # r6.5 P-03: the ledger + base diff reach the preview
        if rec["errors"]:
            return "FAIL"
        argv_ = pcbsys_argv("preview", "create", "--design", d.id, "--name", name, "--native", "02_circuit", "--",
                            need_file(circuit_python(), "circuit python"), "-B", str(RENDER_BUNDLE), "--design",
                            d.id, "--kind", a.kind, "--verify-run", str(vr), "--derived-dir",
                            str(run_.dir / "derived"), *(["--manifest", str(mf)] if mf else []),
                            *(["--base", str(base)] if base else []), "{out}")
        if not RENDER_BUNDLE.is_file():
            rec["errors"].append("render_bundle.py missing: %s" % RENDER_BUNDLE)
        rec["facts"]["argv"] = argv_
        state.update(name=name, argv=argv_)
        return "FAIL" if rec["errors"] else "PASS"

    def create(run_, rec):
        cmd, out, _ = run_.run_cmd(rec["stage"], "preview_create", state["argv"], run_.work(rec["stage"]),
                                   run_.timeout("preview"), "pcbsys")
        rec["commands"].append(cmd)
        rec["errors"] += cmd_errors(cmd)
        m = re.search(r"record (\S+\.json)", out)
        if "CREATED AND SEALED" not in out or not m:
            rec["errors"].append("preview create printed no CREATED AND SEALED ... record line")
            return "FAIL"
        seal = util.repo_root() / m.group(1)
        srec = load_json(seal)
        folder = d.dir / "reports" / "previews" / state["name"]
        bj = folder / "evidence" / "bundle.json"
        bdoc = load_json(bj) if bj.is_file() else {}
        derived = run_.dir / "derived" / "sheet_status.json"
        rec["facts"].update(seal_record=m.group(1), seal_id=srec.get("seal_id"), folder=rel(folder),
                            bundle_id=bdoc.get("bundle_id"), purpose=bdoc.get("purpose"),
                            derived_sheet_status=rel(derived) if derived.is_file() else None)
        if not bj.is_file():
            rec["errors"].append("no evidence/bundle.json in %s" % rel(folder))
        elif bdoc.get("purpose") != PREVIEW_PURPOSE[a.kind]:
            rec["errors"].append("sealed purpose %r != %r (--kind %s)" % (bdoc.get("purpose"), PREVIEW_PURPOSE[a.kind],
                                                                          a.kind))
        if not derived.is_file():
            rec["errors"].append("the render wrote no %s" % rel(derived))
        rec["outputs"] = hash_map([seal, bj, derived])
        state["folder"] = folder
        return "FAIL" if rec["errors"] else "PASS"

    def verify(run_, rec):
        cmd, out, _ = run_.run_cmd(rec["stage"], "preview_verify", pcbsys_argv(
            "preview", "verify", state["folder"], "--design", d.id), run_.work(rec["stage"]), run_.timeout("status"),
            "pcbsys")
        rec["commands"].append(cmd)
        rec["errors"] += cmd_errors(cmd)
        rec["facts"]["stdout"] = out.strip()[:500]
        return "FAIL" if rec["errors"] else "PASS"

    def body():
        r = do_stage(run, "10_preview_preconditions", pre)
        if eff(r) == "FAIL":
            return summarize(run, ["10_preview_preconditions"], [], refused=r["errors"])
        if a.dry_run:
            print("DRY RUN argv: %s" % json.dumps(state["argv"]))
            return summarize(run, ["10_preview_preconditions"], ["20_preview_create", "30_preview_verify"],
                             extra={"dry_run": True})
        order, not_run = run_stages(run, [("20_preview_create", create), ("30_preview_verify", verify)],
                                    {"20_preview_create"})
        return summarize(run, ["10_preview_preconditions"] + order, not_run)

    if a.dry_run:                                    # checks preconditions only: probe, no lock taken
        pr = probe(d)
        reasons = refusal_reasons(pr, False, True)
        if reasons:
            return summarize(run, [], [], refused=reasons)
        return body()
    return guarded(run, a, argv, False, True, body)


# --------------------------------------------------------------------------------------------- review page

def review_page(design, run=None, failure="WARNING"):
    """Regenerate <D>/08_review_gate/dashboard.html (review_report.py, circuit venv python): the owner's catch-up page. It is DERIVED status:
    never an input of a stage, never hashed into a record, never copied into a preview. It runs after the action's
    own work, under a fresh runner lock (so never inside another action's preview-create window) and only while no
    pcbsys run_state.lock exists; otherwise it is SKIPPED with the reason. Returns the stage record (written to
    <run>/stages/99_review_page.json when `run` is given). A failed generator is `failure`: WARNING after verify /
    preview / decide (their own status and exit code never change), FAIL for `pcbrun report`."""
    rec = {"stage": REVIEW_PAGE, "status": None, "started_at": now_iso(), "finished_at": None, "duration_s": None,
           "inputs": {}, "outputs": {}, "commands": [], "errors": [], "reused_from": None,
           "facts": {"derived": "dashboard.html is derived status: never a stage input, never in a verify record, never "
                                "copied into a preview"}}
    t0, lock = time.monotonic(), None
    try:
        if not util.design_dir(design).is_dir():
            raise RunnerError("design folder %s does not exist" % util.design_dir(design))
        try:
            lock, _ = acquire_lock(design, ["pcbrun", "report", "--design", design])
        except Refused as exc:
            rec["status"], rec["facts"]["reason"] = "SKIPPED", "dashboard.html not regenerated: %s" % exc
        else:
            if (util.design_dir(design) / "run_state.lock").exists():
                rec["status"] = "SKIPPED"
                rec["facts"]["reason"] = "dashboard.html not regenerated: pcbsys run_state.lock is held"
            else:
                argv = circuit_argv(need_file(str(REVIEW_REPORT), "review_report.py"), "--design", design)
                if run is not None:
                    cmd, out, err = run.run_cmd(REVIEW_PAGE, "review_report", argv, run.work(REVIEW_PAGE),
                                                TIMEOUTS["report"], "circuit")
                else:
                    rc, out, err, to = EXEC(argv, hooks.launch_cwd(tempfile.gettempdir()), TIMEOUTS["report"],
                                            sub_env("circuit"))
                    cmd = {"argv": argv, "exit_code": rc, "timed_out": to, "timeout": TIMEOUTS["report"]}
                rec["commands"].append(cmd)
                m = re.search(r"^REVIEW_OK (.+?) \(\d+ KB\)\s*$", out or "", re.M)
                if cmd["exit_code"] == 0 and m:
                    rec["status"] = "PASS"
                    rec["facts"].update(page=rel(m.group(1).strip()), review_ok=m.group(0).strip())
                else:
                    rec["status"] = failure
                    rec["errors"] += cmd_errors(cmd) or ["no REVIEW_OK line"]
                    rec["errors"] += [x for x in (err or "").strip().splitlines()[-3:]]
    except Exception as exc:                             # the page never breaks the action it follows
        rec["status"] = failure
        rec["errors"].append("%s: %s" % (type(exc).__name__, exc))
    finally:
        if lock is not None:
            release_lock(lock)
    rec["finished_at"], rec["duration_s"] = now_iso(), round(time.monotonic() - t0, 3)
    if run is not None:
        util.atomic_write_json(stage_path(run, REVIEW_PAGE), rec)
    return rec


def review_page_line(rec):
    tail = rec["facts"].get("page") or rec["facts"].get("reason") or "; ".join(rec["errors"])[:300]
    return "  %-20s %-16s %s" % (REVIEW_PAGE, rec["status"], tail)


def after_action(a):
    """verify / preview: 99_review_page once the action is finished and unlocked (a refused action or a dry run
    changed nothing: SKIPPED). Adds `review_page` to summary.json and the PCBRUN line; never changes their status."""
    run, summ, line = LAST.get("run"), LAST.get("summary"), LAST.get("line")
    if run is None or summ is None or a.action not in ("verify", "preview"):
        return
    if summ["status"] == "REFUSED" or getattr(a, "dry_run", False):
        rec = {"stage": REVIEW_PAGE, "status": "SKIPPED", "errors": [], "facts": {
            "reason": "the action was refused" if summ["status"] == "REFUSED" else "dry run: nothing changed"}}
        util.atomic_write_json(stage_path(run, REVIEW_PAGE), rec)
    else:
        rec = review_page(a.design, run)
    summ["review_page"] = {"status": rec["status"], "page": rec["facts"].get("page"),
                           "reason": rec["facts"].get("reason"), "errors": rec["errors"][:5]}
    util.atomic_write_json(run.dir / "summary.json", summ)
    print(review_page_line(rec))
    if rec["status"] == "WARNING":
        print("PCBRUN WARNING: %s: %s" % (REVIEW_PAGE, "; ".join(rec["errors"])[:500]), file=sys.stderr)
    line["review_page"] = rec["status"]


def action_report(a, argv):
    """`pcbrun report --design D`: regenerate <D>/08_review_gate/dashboard.html now (its own run dir; exit 0 REVIEW_OK, 1 failed,
    3 when the runner lock is held)."""
    run = setup_run(a, "report", argv)
    rec = review_page(a.design, run, failure="FAIL")
    run.records[REVIEW_PAGE] = rec
    if rec["status"] == "SKIPPED":
        return summarize(run, [], [], refused=[rec["facts"]["reason"]])
    code = summarize(run, [REVIEW_PAGE], [])
    if rec["status"] == "PASS":
        print(rec["facts"]["review_ok"])
    return code


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    LAST.clear()
    if argv[:1] in (["decide"], ["approvals"]):           # owner records: approvals.py (APPROVALS.md)
        import approvals
        return approvals.main(argv if argv[0] == "decide" else argv[1:])
    p = argparse.ArgumentParser(prog="pcbrun", description="thin resumable runner over pcbsys / circuit.py / "
                                                           "schematic.py")
    sub = p.add_subparsers(dest="action", required=True)

    def common(s, resume=True):
        s.add_argument("--design", required=True)
        s.add_argument("--cmd-timeout", type=int, help="override every command timeout (seconds)")
        if resume:
            s.add_argument("--resume", metavar="RUN_DIR")

    s = sub.add_parser("state", help="read-only starting state")
    common(s, resume=False)
    s.add_argument("--manifest")
    s = sub.add_parser("iterate", help="presentation loop (schematic --no-check; UNVERIFIED views)")
    common(s)
    s.add_argument("--views", help="comma list of sheet file stems / page numbers (default all)")
    s.add_argument("--in-place", action="store_true")
    s = sub.add_parser("verify", help="the checkpoint")
    common(s)
    s.add_argument("--manifest")
    s.add_argument("--with-g2", action="store_true")
    s.add_argument("--audit", action="store_true")
    s.add_argument("--gates", help="comma list (default G1,G3,G8)")
    s.add_argument("--jobs", type=int, default=4, help="parallel variant builds (default 4)")
    s.add_argument("--r14-expect", help="json with ilim500_max_mA / vbus_domain_mA / vbus_domain_tol_mA")
    s = sub.add_parser("preview", help="sealed preview of a verified run (pcbsys preview create + verify)")
    common(s, resume=False)
    s.add_argument("--kind", choices=sorted(PREVIEW_PURPOSE), required=True,
                   help="diagnostic | owner_decision | release (sealed purpose: release = stage_approval)")
    s.add_argument("--name")
    s.add_argument("--verify-run")
    s.add_argument("--dry-run", action="store_true")
    s = sub.add_parser("report", help="regenerate <D>/08_review_gate/dashboard.html (the owner's catch-up page; derived status)")
    common(s, resume=False)
    a = p.parse_args(argv)
    try:
        code = {"state": action_state, "iterate": action_iterate, "verify": action_verify,
                "preview": action_preview, "report": action_report}[a.action](a, argv)
    except (RunnerError, ValueError, hooks.ToolMissing, hooks.UnsafePath) as exc:
        print("PCBRUN ERROR: %s" % exc, file=sys.stderr)
        print("PCBRUN:" + json.dumps({"status": "ERROR", "exit_code": EXIT_FAIL, "error": str(exc)}))
        return EXIT_FAIL
    after_action(a)                                      # 99_review_page: after the action, never changes its code
    print("PCBRUN:" + json.dumps(LAST["line"]))
    return code


if __name__ == "__main__":
    sys.exit(main())
