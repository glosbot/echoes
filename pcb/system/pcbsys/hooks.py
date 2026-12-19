"""KiCad tool hooks: ERC, DRC, schematic PDF/SVG, board render PNG, source-vs-board netlist compare.

Tool paths (portable, relocatable repo):
  1. `<REPO>\\pcb\\.tools\\paths.json` written by the installer for THIS machine, used only when
     its `repo` equals the current repo root (a copied/stale file is ignored and reported);
  2. otherwise the lock's `portable_paths` templates resolved against this machine
     (${REPO}, ${LOCALAPPDATA}, ${APPDATA}, ${DOCUMENTS});
  3. `pcbsys/tools.json` (local override) and env PCBSYS_KICAD_CLI / PCBSYS_KICAD_PYTHON.
The lock's own `tools.*.path` values are this machine's history and are never compared; the lock's
sha256 and KiCad commit are. Every resolved path must be an absolute Windows path, never under
C:\\c (the owner's rule), and repo-local tools must sit inside REPO\\pcb\\.tools.
Every kicad-cli / pcbnew-python process gets `kicad_env`: KICAD_CONFIG_HOME = the seeded headless
config (never the owner's GUI config), ECHOES_FAB_3D, and the stock-library variables KICAD9_SYMBOL_DIR /
KICAD9_FOOTPRINT_DIR / KICAD9_3DMODEL_DIR FORCED to the share/kicad directory of the resolved (lock-verified)
kicad-cli (`stock_dirs`); every other inherited KICAD* variable is dropped. A process environment or a
kicad_common.json value therefore cannot redirect the stock libraries ERC reads (round-2 G3a); the used stock
library files themselves are fingerprinted into the G3 record (sch_tree.stock_inputs). A missing tool raises
ToolMissing (BLOCKED).
The overrides in 3. are for development runs only: a GATE uses the pinned install (`pinned_tool`: the resolved
kicad-cli / KiCad python must be the lock's `portable_paths` location with the lock's sha256; G3 is BLOCKED
otherwise and records both binaries' sha256 as external inputs; round-3 G3a).
"""

import json
import os
import pathlib
import re
import subprocess

from .util import SYS_REL, SYSTEM_DIR, repo_root, sha256_file

SCRIPTS = pathlib.Path(__file__).resolve().parent / "kicad_scripts"
# pcbsys key -> portable_paths / paths.json key
PORTABLE_KEYS = {"kicad_cli": "kicad_cli", "kicad_python": "pcbnew_python", "java": "java",
                 "freerouting_jar": "freerouting_jar", "circuit_python": "circuit_python",
                 "step_python": "step_python", "pcbsys_python": "pcbsys_python", "uv": "uv",
                 "kicad_config_home": "kicad_config_home", "echoes_fab_3d": "echoes_fab_3d"}
UV_DIRS = ("UV_PYTHON_INSTALL_DIR", "UV_CACHE_DIR", "UV_PYTHON_BIN_DIR")
REPO_LOCAL_TOOLS = ("java", "freerouting_jar", "circuit_python", "step_python", "pcbsys_python", "uv",
                    "kicad_config_home")
REPO_LOCAL_DATA = ("echoes_fab_3d",)
FILE_KEYS = ("kicad_cli", "kicad_python", "java", "freerouting_jar", "circuit_python", "step_python",
             "pcbsys_python", "uv")


class ToolMissing(RuntimeError):
    pass


class UnsafePath(RuntimeError):
    pass


def lock_path():
    return repo_root() / SYS_REL / "toolchain.lock.json"


def load_lock():
    p = lock_path()
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def paths_json():
    return repo_root() / "pcb/.tools/paths.json"


def _documents():
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:   # CSIDL_PERSONAL
                return buf.value
        except (OSError, AttributeError):
            pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def resolve_template(t, repo=None):
    repo = str(repo or repo_root())
    vals = {"REPO": repo, "LOCALAPPDATA": os.environ.get("LOCALAPPDATA", ""),
            "APPDATA": os.environ.get("APPDATA", ""), "DOCUMENTS": _documents()}

    def sub(m):
        v = vals.get(m.group(1))
        if not v:
            raise ToolMissing("cannot resolve ${%s} in %r" % (m.group(1), t))
        return v
    return os.path.normpath(re.sub(r"\$\{(\w+)\}", sub, t))


def _same_path(a, b):
    return os.path.normcase(os.path.normpath(str(a))) == os.path.normcase(os.path.normpath(str(b)))


def tool_config():
    """Resolved tool paths for this machine; `_source` / `_notes` say where they came from."""
    cfg, notes = {}, []
    pj = paths_json()
    used_pj = False
    if pj.is_file():
        d = json.loads(pj.read_text(encoding="utf-8-sig"))
        if _same_path(d.get("repo", ""), repo_root()):
            for k, pk in PORTABLE_KEYS.items():
                if d.get(pk):
                    cfg[k] = d[pk]
            for k, v in (d.get("uv_env") or {}).items():
                cfg["uv_env." + k] = v
            used_pj = True
            cfg["_source"] = str(pj)
        else:
            notes.append("paths.json ignored: written for repo %r, current repo %r" % (d.get("repo"), str(repo_root())))
    if not used_pj:
        lock = load_lock() or {}
        pp = lock.get("portable_paths") or {}
        for k, pk in PORTABLE_KEYS.items():
            if isinstance(pp.get(pk), str):
                cfg[k] = resolve_template(pp[pk])
        for k in UV_DIRS:
            if isinstance(pp.get(k), str):
                cfg["uv_env." + k] = resolve_template(pp[k])
        cfg["_source"] = "toolchain.lock.json portable_paths"
    local = SYSTEM_DIR / "pcbsys" / "tools.json"
    if local.is_file():
        cfg.update(json.loads(local.read_text(encoding="utf-8")))
        notes.append("tools.json override applied")
    for env, key in (("PCBSYS_KICAD_CLI", "kicad_cli"), ("PCBSYS_KICAD_PYTHON", "kicad_python")):
        if os.environ.get(env):
            cfg[key] = os.environ[env]
            notes.append("%s from env %s" % (key, env))
    cfg["_notes"] = notes
    return cfg


def check_path(p, must_be_in_repo=True, root=None):
    """owner's standing rule: nothing may be written under C:\\c. A path must be an absolute Windows
    path (drive letter), never Git-Bash `/c/...` or relative, never under C:\\c, and (repo-local)
    inside REPO\\pcb\\.tools (or `root`)."""
    s = str(p)
    if not re.match(r"^[A-Za-z]:[\\/]", s):
        return "not an absolute Windows path: %r" % s
    norm = os.path.normcase(os.path.normpath(s))
    if norm == os.path.normcase("c:\\c") or norm.startswith(os.path.normcase("c:\\c\\")):
        return "path under C:\\c is forbidden: %r" % s
    if must_be_in_repo:
        base = os.path.normcase(os.path.normpath(str(root or repo_root() / "pcb" / ".tools")))
        if not (norm == base or norm.startswith(base + os.sep)):
            return "not inside %s: %r" % (base, s)
    return None


def check_tool_paths(cfg=None):
    """G0: every resolved tool / config / uv path is absolute, never under C:\\c, repo-local where required."""
    cfg = cfg if cfg is not None else tool_config()
    probs = []
    for key, val in cfg.items():
        if key.startswith("_"):
            continue
        if key.startswith("uv_env."):
            if key.split(".", 1)[1] in UV_DIRS:
                e = check_path(val, must_be_in_repo=True)
            else:
                continue
        elif key in REPO_LOCAL_DATA:
            e = check_path(val, must_be_in_repo=True, root=repo_root())
        else:
            e = check_path(val, must_be_in_repo=key in REPO_LOCAL_TOOLS)
        if e:
            probs.append("%s: %s" % (key, e))
    for k in ("kicad_config_home", "echoes_fab_3d"):
        if k not in cfg:
            probs.append("%s not configured" % k)
    return probs


MAX_EXE_PATH = 259      # CreateProcess: the program path stays < MAX_PATH (260) even with long-path support enabled


MAX_CWD_PATH = 247      # a process working directory stays < MAX_PATH - 12 (WinError 267 otherwise)


def _short_forms(p):
    """[8.3 short form, real path] of an existing path (Windows), for CreateProcess arguments that cannot be long."""
    cands = []
    try:
        import ctypes
        from ctypes import wintypes
        f = ctypes.windll.kernel32.GetShortPathNameW
        f.argtypes, f.restype = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD], wintypes.DWORD
        src = "\\\\?\\" + os.path.abspath(p)
        n = f(src, None, 0)
        buf = ctypes.create_unicode_buffer(n or 1)
        if n and f(src, buf, n):
            cands.append(buf.value[4:] if buf.value.startswith("\\\\?\\") else buf.value)
    except (OSError, AttributeError, ValueError):
        pass
    cands.append(os.path.realpath(p))
    return cands


def _launchable(key, p):
    """A program path CreateProcess accepts (WinError 206 otherwise): unchanged when short enough, else the 8.3
    short form of the same file, else the real path behind a junction/symlink (a repo or sandbox in a deep
    folder); still too long -> ToolMissing, never a silent skip. Checks ran on the configured path first."""
    if os.name != "nt" or len(p) < MAX_EXE_PATH:
        return p
    for c in _short_forms(p):
        if len(c) < MAX_EXE_PATH and os.path.isfile(c):
            return c
    raise ToolMissing("%s path has %d characters (CreateProcess needs < %d) and neither its 8.3 short form nor its "
                      "real path is shorter: %s" % (key, len(p), MAX_EXE_PATH, p))


def launch_cwd(d):
    """A working directory CreateProcess accepts for `d` (same directory, possibly its 8.3 form); ToolMissing when
    no short form exists."""
    d = str(d)
    if os.name != "nt" or len(os.path.abspath(d)) < MAX_CWD_PATH:
        return d
    for c in _short_forms(d):
        if len(c) < MAX_CWD_PATH and os.path.isdir(c):
            return c
    raise ToolMissing("working directory has %d characters (CreateProcess needs < %d) and no shorter form: %s"
                      % (len(d), MAX_CWD_PATH, d))


def tool(key):
    cfg = tool_config()
    p = cfg.get(key)
    if not p:
        raise ToolMissing("%s not configured (paths.json / lock portable_paths / tools.json / env)" % key)
    e = check_path(p, must_be_in_repo=key in REPO_LOCAL_TOOLS)
    if e:
        raise UnsafePath("%s: %s" % (key, e))
    if key in FILE_KEYS and not os.path.isfile(p):
        raise ToolMissing("%s resolved to %s but the file does not exist" % (key, p))
    if key in FILE_KEYS:
        p = _launchable(key, p)
    return p


STOCK_VARS = {"KICAD9_SYMBOL_DIR": "symbols", "KICAD9_FOOTPRINT_DIR": "footprints", "KICAD9_3DMODEL_DIR": "3dmodels"}


def kicad_share(cfg=None):
    """share/kicad of the pinned KiCad install: next to the resolved kicad-cli (else KiCad's python), whose sha256
    and commit G0 verifies against the lock. ToolMissing when neither resolves to a KiCad install."""
    cfg = cfg if cfg is not None else tool_config()
    for key in ("kicad_cli", "kicad_python"):
        p = cfg.get(key)
        if p and os.path.isfile(p):
            share = pathlib.Path(p).resolve().parent.parent / "share" / "kicad"
            if share.is_dir():
                return share
    raise ToolMissing("the pinned KiCad install's share/kicad directory cannot be located from kicad_cli / "
                      "kicad_python")


def stock_dirs(cfg=None):
    """{KICAD9_SYMBOL_DIR, KICAD9_FOOTPRINT_DIR, KICAD9_3DMODEL_DIR: absolute dir} of the pinned KiCad install."""
    share = kicad_share(cfg)
    return {var: str(share / sub) for var, sub in STOCK_VARS.items()}


def kicad_env(base=None):
    """Env for EVERY kicad-cli / pcbnew-python process: headless config home + fab 3D variable + the stock library
    variables forced to the pinned install (inherited KICAD* variables dropped)."""
    cfg = tool_config()
    home, fab3d = cfg.get("kicad_config_home"), cfg.get("echoes_fab_3d")
    for k, v in (("kicad_config_home", home), ("echoes_fab_3d", fab3d)):
        if not v:
            raise ToolMissing("%s not configured" % k)
    e = check_path(home, must_be_in_repo=True) or check_path(fab3d, must_be_in_repo=True, root=repo_root())
    if e:
        raise UnsafePath(e)
    if not os.path.isdir(os.path.join(home, "9.0")):
        raise ToolMissing("headless KiCad config %s is not seeded (run the installer)" % home)
    env = {k: v for k, v in (base if base is not None else os.environ).items() if not k.upper().startswith("KICAD")}
    env["KICAD_CONFIG_HOME"] = home
    env["ECHOES_FAB_3D"] = fab3d
    env.update(stock_dirs(cfg))
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


def _inside(p, root):
    try:
        pathlib.Path(p).resolve().relative_to(pathlib.Path(root).resolve())
        return True
    except ValueError:
        return False


def is_kicad(argv0):
    cfg = tool_config()
    return any(cfg.get(k) and _same_path(argv0, cfg[k]) for k in ("kicad_cli", "kicad_python"))


def _run(argv, outputs=(), timeout=600, cwd=None):
    proc = subprocess.run([str(a) for a in argv], capture_output=True, text=True, timeout=timeout, cwd=cwd,
                          env=kicad_env())
    outs = []
    for o in outputs:
        o = pathlib.Path(o)
        files = sorted(o.rglob("*")) if o.is_dir() else [o]
        outs += [{"path": str(f), "sha256": sha256_file(f)} for f in files if f.is_file()]
    return {"argv": [str(a) for a in argv], "exit_code": proc.returncode, "stdout": proc.stdout,
            "stderr": proc.stderr, "outputs": outs}


def run_kicad(argv, **kw):
    """subprocess.run for kicad-cli / pcbnew python with kicad_env forced."""
    kw["env"] = kicad_env(kw.get("env"))
    kw.setdefault("capture_output", True)
    kw.setdefault("text", True)
    return subprocess.run([str(a) for a in argv], **kw)


LOCK_TOOLS = {"kicad_cli": "kicad_cli", "kicad_python": "pcbnew_python", "java": "java_for_freerouting",
              "freerouting_jar": "freerouting", "circuit_python": "circuit_venv", "step_python": "step_reader",
              "pcbsys_python": "pcbsys_venv"}


def _same_file(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return _same_path(a, b)


def pinned_tool(key):
    """Identity of the resolved `key` tool against toolchain.lock.json for a GATE (round-3 G3a: PCBSYS_KICAD_CLI /
    tools.json redirected kicad-cli and, through it, KICAD9_*_DIR to a fake install, and G3 passed an ERC the real
    kicad-cli fails). Returns {key, path, pinned_path, sha256, lock_sha256, problems}: problems name a resolved path
    that is not the lock's pinned install (`portable_paths` template, e.g. ${LOCALAPPDATA}\\Programs\\KiCad\\9.0\\bin)
    and a sha256 other than the lock's. ToolMissing when the lock cannot say what is pinned or the tool is absent."""
    lock = load_lock()
    if lock is None:
        raise ToolMissing("toolchain.lock.json missing: the pinned %s cannot be verified" % key)
    want = ((lock.get("tools") or {}).get(LOCK_TOOLS[key]) or {}).get("sha256")
    tmpl = (lock.get("portable_paths") or {}).get(PORTABLE_KEYS[key])
    if not want or not isinstance(tmpl, str):
        raise ToolMissing("toolchain.lock.json has no sha256 / portable_paths entry for %s" % key)
    pinned = resolve_template(tmpl)
    path = tool(key)
    probs = []
    if not _same_file(path, pinned):
        notes = [n for n in tool_config().get("_notes", []) if key in n or "tools.json" in n]
        probs.append("%s resolves to %s, not the lock's pinned install %s%s" % (key, path, pinned,
                                                                                (" (%s)" % "; ".join(notes)) if notes else ""))
    sha = sha256_file(path)
    if sha != want:
        probs.append("%s sha256 %s differs from the lock's %s" % (key, sha[:12], want[:12]))
    return {"key": key, "path": str(path), "pinned_path": pinned, "sha256": sha, "lock_sha256": want,
            "problems": probs}


def verify_lock():
    """Resolved tools vs toolchain.lock.json: same sha256, same KiCad commit, safe paths, seeded
    headless config with the echoes_fab tables. Machine-specific lock paths are NOT compared.
    Returns mismatch strings (empty = consistent). A mismatch is a G0 FAIL."""
    lock = load_lock()
    if lock is None:
        return ["toolchain.lock.json missing"]
    cfg = tool_config()
    out = list(check_tool_paths(cfg))
    for key, lk in LOCK_TOOLS.items():
        ent = lock["tools"].get(lk, {})
        path = cfg.get(key)
        if not path:
            out.append("%s not configured" % key)
            continue
        if not os.path.isfile(path):
            out.append("%s missing at %s" % (key, path))
        elif ent.get("sha256") and sha256_file(path) != ent["sha256"]:
            out.append("%s sha256 differs from lock" % key)
    out += check_seeded_config(cfg)
    try:
        got = kicad_version()["stdout"].strip()
        want = lock["tools"]["kicad"]["commit"]
        if got != want:
            out.append("kicad-cli commit %s != lock %s" % (got, want))
    except (ToolMissing, UnsafePath) as exc:
        out.append(str(exc))
    return out


def check_seeded_config(cfg=None):
    """The headless config has echoes_fab in both lib tables pointing at THIS repo's libs/fab, and
    ECHOES_FAB_3D in kicad_common.json equal to the resolved echoes_fab_3d."""
    cfg = cfg if cfg is not None else tool_config()
    home = cfg.get("kicad_config_home")
    if not home:
        return ["kicad_config_home not configured"]
    base = pathlib.Path(home) / "9.0"
    lib = repo_root() / SYS_REL / "libs/fab"
    probs = []
    for table, target in (("fp-lib-table", lib / "echoes_fab.pretty"), ("sym-lib-table", lib / "echoes_fab.kicad_sym")):
        p = base / table
        if not p.is_file():
            probs.append("headless %s missing" % table)
            continue
        m = re.search(r'\(lib \(name "echoes_fab"\)[^\n]*?\(uri "([^"]+)"\)', p.read_text(encoding="utf-8"))
        if not m:
            probs.append("headless %s has no echoes_fab entry" % table)
        elif not _same_path(m.group(1).replace("/", os.sep), target):
            probs.append("headless %s echoes_fab uri %s != %s" % (table, m.group(1), target))
    kc = base / "kicad_common.json"
    try:
        v = json.loads(kc.read_text(encoding="utf-8"))["environment"]["vars"]["ECHOES_FAB_3D"]
        if not _same_path(v, cfg.get("echoes_fab_3d", "")):
            probs.append("headless kicad_common ECHOES_FAB_3D %s != %s" % (v, cfg.get("echoes_fab_3d")))
    except (OSError, ValueError, KeyError, TypeError):
        probs.append("headless kicad_common.json lacks environment.vars.ECHOES_FAB_3D")
    return probs


def circuit_env():
    """Env for the SKiDL circuit venv (INTERFACE.md: KICAD9_* library dirs) + the headless KiCad env (kicad_env
    already forces the KICAD9_* library dirs to the pinned install)."""
    tool("kicad_cli")
    return kicad_env()


def run_circuit(script, outputs=(), cwd=None, timeout=900):
    """Run a SKiDL circuit source (netlist + sch_writer) in the pinned circuit venv.
    SKiDL writes <script>.erc/.log/_sklib.py into the cwd, so the cwd is always a scratch or run
    directory: the caller's run dir, else a fresh temp dir, never the repo tree."""
    import tempfile
    if cwd is None:
        cwd = tempfile.mkdtemp(prefix="pcbsys_skidl_")
    elif _inside(cwd, repo_root()) and not _inside(cwd, repo_root() / SYS_REL / "flow_runs")             and "reports" not in pathlib.Path(cwd).parts and "build" not in pathlib.Path(cwd).parts:
        raise UnsafePath("SKiDL cwd %s is inside the repo tree (use a run/build dir)" % cwd)
    argv = [tool("circuit_python"), str(script)]
    proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, cwd=str(cwd), env=circuit_env())
    outs = [{"path": str(o), "sha256": sha256_file(o)} for o in map(pathlib.Path, outputs) if o.is_file()]
    return {"argv": argv, "exit_code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr,
            "outputs": outs}


def kicad_version():
    return _run([tool("kicad_cli"), "version", "--format", "commit"])


def erc(sch, out_json):
    """kicad-cli sch erc; exit 5 from --exit-code-violations means violations present."""
    return _run([tool("kicad_cli"), "sch", "erc", "--format", "json", "--severity-all",
                 "--exit-code-violations", "--output", str(out_json), str(sch)], [out_json])


def drc(pcb, out_json, schematic_parity=False):
    argv = [tool("kicad_cli"), "pcb", "drc", "--format", "json", "--severity-all",
            "--exit-code-violations", "--output", str(out_json)]
    if schematic_parity:
        argv.append("--schematic-parity")
    return _run(argv + [str(pcb)], [out_json])


def sch_export_pdf(sch, out_pdf):
    return _run([tool("kicad_cli"), "sch", "export", "pdf", "--output", str(out_pdf), str(sch)], [out_pdf])


def sch_export_svg(sch, out_dir):
    pathlib.Path(out_dir).mkdir(parents=True, exist_ok=True)
    return _run([tool("kicad_cli"), "sch", "export", "svg", "--output", str(out_dir), str(sch)], [out_dir])


def pcb_render_png(pcb, out_png, side="top", width=1600, height=1200):
    return _run([tool("kicad_cli"), "pcb", "render", "--output", str(out_png), "--side", side,
                 "--width", str(width), "--height", str(height), str(pcb)], [out_png])


def sch_export_netlist(sch, out_net):
    return _run([tool("kicad_cli"), "sch", "export", "netlist", "--format", "kicadsexpr", "--output",
                 str(out_net), str(sch)], [out_net])


def board_manifest(pcb, out_json):
    """{ref: {footprint, pins: {pad: net}}} via KiCad's python (kicad_scripts/board_io.py)."""
    return _run([tool("kicad_python"), str(SCRIPTS / "board_io.py"), "manifest", str(pcb), str(out_json)], [out_json])


def board_nets(pcb, out_json):
    """pad -> net map of a board, read by KiCad's own python (pcbnew), never the circuit venv."""
    r = _run([tool("kicad_python"), str(SCRIPTS / "board_nets.py"), str(pcb), str(out_json)], [out_json])
    if r["exit_code"] == 0:
        r["nets"] = json.loads(pathlib.Path(out_json).read_text(encoding="utf-8"))
    return r


# --------------------------------------------------------------------------- netlist compare

def _sexpr(text):
    tokens = re.findall(r'\(|\)|"(?:\\.|[^"\\])*"|[^\s()]+', text)
    stack, cur = [], []
    for t in tokens:
        if t == "(":
            stack.append(cur)
            cur = []
        elif t == ")":
            done = cur
            cur = stack.pop()
            cur.append(done)
        else:
            cur.append(t[1:-1].replace('\\"', '"') if t.startswith('"') else t)
    return cur


def _find(node, name):
    for c in node:
        if isinstance(c, list) and c and c[0] == name:
            yield c


def source_netlist_pads(net_path):
    """KiCad s-expression netlist (.net) -> {net_name: sorted [ref.pad]}."""
    root = _sexpr(pathlib.Path(net_path).read_text(encoding="utf-8"))
    export = root[0]
    nets = {}
    for sec in _find(export, "nets"):
        for net in _find(sec, "net"):
            name = next((c[1] for c in _find(net, "name")), None)
            pads = []
            for node in _find(net, "node"):
                ref = next(c[1] for c in _find(node, "ref"))
                pin = next(c[1] for c in _find(node, "pin"))
                pads.append("%s.%s" % (ref, pin))
            nets[name] = sorted(pads)
    return nets


def compare_connectivity(source_nets, board_nets_map):
    """Compare as partitions of pads (net names may differ); single-pad nets ignored."""
    def parts(nets):
        return {frozenset(p) for p in nets.values() if len(p) > 1}
    a, b = parts(source_nets), parts(board_nets_map)
    only_src = sorted(sorted(s) for s in a - b)
    only_brd = sorted(sorted(s) for s in b - a)
    return {"equal": not only_src and not only_brd, "only_in_source": only_src, "only_in_board": only_brd,
            "source_multi_pad_nets": len(a), "board_multi_pad_nets": len(b)}
