"""G3 schematic inputs and hierarchy (read-only; SYSTEM_DESIGN 2.3, CONVENTIONS 3a G3).

Where the schematic lives (design-relative, `{d}` = design id):
  02_circuit/{d}.kicad_sch        hierarchical KiCad project written by pcbsys.sch_hier (the authority the
                                  RG-schematic preview shows), with sheets/*.kicad_sch, {d}.kicad_pro (ERC rule
                                  severities), sym-lib-table, fp-lib-table and lib/*.kicad_sym next to it
  02_circuit/build/{d}.kicad_sch  flat schematic written by the S0 flow (sch_writer)
Exactly one root may exist; two is ambiguous (FAIL), none is BLOCKED. The SKiDL side is
02_circuit/build/source_manifest.json + 02_circuit/build/{d}.net; the board is 03_layout/{d}.kicad_pcb and is
optional before placement (pre-board G3 = schematic == source only, board comparison NOT_RUN).

`walk` follows every `(sheet...)` Sheetfile from the root (paths relative to the root schematic's directory,
as KiCad resolves them) and reports, without normalising anything away:
  - missing sheet files, files outside the circuit directory, hierarchy cycles;
  - sheet files in the hierarchy that no declared G3 input glob covers (they would not be fingerprinted);
  - declared sheet files that the hierarchy never reaches (orphans: a page the reviewer could read that is not
    part of the netlist).

`libraries` / `library_inputs` (gate resolver `g3_libraries`) name the library files ERC resolves through the
project sym-lib-table / fp-lib-table (the referenced.kicad_sym files and the referenced <name>.kicad_mod files of
each.pretty, e.g. system/libs/fab/echoes_fab.pretty) plus the headless config's global tables; they are
fingerprinted G3 inputs, so removing or editing a used footprint makes a recorded G3 STALE and the check FAIL.
`stock_inputs` (external gate resolver `g3_stock_libraries`, round-2 G3a) does the same for the STOCK libraries the
global tables resolve through ${KICAD9_SYMBOL_DIR} / ${KICAD9_FOOTPRINT_DIR}: the variables are pinned to the
resolved kicad-cli's share/kicad (hooks.stock_dirs, forced into every KiCad process by hooks.kicad_env), and
every used stock.kicad_sym and used stock <name>.kicad_mod is hashed into the G3 manifest (`external_inputs`,
keyed `${KICAD9_SYMBOL_DIR}/Device.kicad_sym`), together with the headless kicad_common.json `environment.vars`
(which must not define a KICAD9_* library variable). The toolchain lock pins only the KiCad binaries (sha256 +
commit) and counts of the stock library files, so the G3 record, not the lock, is what binds the stock libraries.
"""

import glob
import json
import os
import pathlib
import posixpath
import re

CIRCUIT = "02_circuit"
SOURCE_MANIFEST = CIRCUIT + "/build/source_manifest.json"
SKIDL_NET = CIRCUIT + "/build/{d}.net"
ROOTS = (CIRCUIT + "/{d}.kicad_sch", CIRCUIT + "/build/{d}.kicad_sch")
SHEET_GLOBS = (CIRCUIT + "/sheets/*.kicad_sch",)
PROJECT_FILES = (CIRCUIT + "/{d}.kicad_pro", CIRCUIT + "/sym-lib-table", CIRCUIT + "/fp-lib-table",
                 CIRCUIT + "/lib/*.kicad_sym", CIRCUIT + "/build/{d}.kicad_pro")
BOARD = "03_layout/{d}.kicad_pcb"

_SHEET_OPEN = re.compile(r"^\s*\(sheet\s*$|^\s*\(sheet\s+\(", re.M)
_PROP = re.compile(r'\(property\s+"(Sheetname|Sheetfile)"\s+"((?:[^"\\]|\\.)*)"')


class TreeError(RuntimeError):
    pass


def design_rel(pattern, design):
    return pattern.replace("{d}", design)


def gate_patterns(design):
    """Repo-relative G3 input globs: (required, optional)."""
    base = "pcb/%s/" % design
    req = [base + design_rel(p, design) for p in (SOURCE_MANIFEST, SKIDL_NET)]
    opt = [base + design_rel(p, design) for p in ROOTS + SHEET_GLOBS + PROJECT_FILES + (BOARD,)]
    return req, opt


def _block_end(text, i):
    depth, n, in_str = 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            if c == "\\":
                i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise TreeError("unbalanced s-expression")


def sheet_refs(path):
    """[(sheet name, sheet file)] of the `(sheet...)` blocks in one schematic file."""
    text = pathlib.Path(path).read_text(encoding="utf-8")
    out = []
    for m in _SHEET_OPEN.finditer(text):
        start = text.index("(sheet", m.start())
        block = text[start:_block_end(text, start)]
        props = dict(_PROP.findall(block))
        out.append((props.get("Sheetname"), props.get("Sheetfile")))
    return out


def walk(root_sch, circuit_dir, declared_sheets=(), max_depth=16):
    """Hierarchy below `root_sch`. declared_sheets: absolute paths the gate fingerprints as sheet inputs.
    Returns {"root", "instances": [{name, file, parent, depth}], "files", "problems"}."""
    root_sch = pathlib.Path(root_sch).resolve()
    circuit_dir = pathlib.Path(circuit_dir).resolve()
    base = root_sch.parent
    problems, instances, files = [], [], {str(root_sch)}

    def rel(p):
        try:
            return pathlib.Path(p).resolve().relative_to(circuit_dir).as_posix()
        except ValueError:
            return str(p)

    def visit(path, ancestry, depth):
        if depth > max_depth:
            problems.append("hierarchy deeper than %d at %s" % (max_depth, rel(path)))
            return
        try:
            refs = sheet_refs(path)
        except (OSError, UnicodeDecodeError, TreeError) as exc:
            problems.append("cannot read %s: %s" % (rel(path), exc))
            return
        for name, sfile in refs:
            if not sfile:
                problems.append("%s: sheet %r has no Sheetfile" % (rel(path), name))
                continue
            if sfile.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", sfile):
                problems.append("%s: sheet %r uses an absolute path %r" % (rel(path), name, sfile))
                continue
            child = (base / sfile).resolve()
            try:
                child.relative_to(circuit_dir)
            except ValueError:
                problems.append("%s: sheet %r file %r is outside %s" % (rel(path), name, sfile, circuit_dir.name))
                continue
            if not child.is_file():
                problems.append("%s: sheet %r file %r is missing" % (rel(path), name, sfile))
                continue
            if str(child) in ancestry:
                problems.append("hierarchy cycle: %s -> %s" % (rel(path), rel(child)))
                continue
            instances.append({"name": name, "file": rel(child), "parent": rel(path), "depth": depth + 1})
            files.add(str(child))
            visit(child, ancestry | {str(child)}, depth + 1)

    visit(root_sch, {str(root_sch)}, 0)
    reached = {os.path.normcase(f) for f in files}
    orphans = sorted(rel(p) for p in declared_sheets
                     if os.path.normcase(str(pathlib.Path(p).resolve())) not in reached)
    if orphans:
        problems.append("sheet files not reached from the root (orphan pages): %s" % orphans)
    return {"root": rel(root_sch), "instances": instances, "files": sorted(rel(f) for f in files),
            "problems": problems}


# ----------------------------------------------------------------------------- libraries (hidden ERC inputs)

_TOKEN = re.compile(r'\(|\)|"(?:\\.|[^"\\])*"|[^\s()]+')
_LIB_ID = re.compile(r'\(lib_id\s+"((?:[^"\\]|\\.)*)"')
_FOOTPRINT = re.compile(r'\(property\s+"Footprint"\s+"((?:[^"\\]|\\.)*)"')
_VAR = re.compile(r"\$\{([^}]+)\}")
GLOBAL_TABLES = ("9.0/sym-lib-table", "9.0/fp-lib-table")
STOCK_URI = re.compile(r"^\$\{KICAD9_(SYMBOL|FOOTPRINT)_DIR\}/")     # the pinned KiCad install's libraries


def _unq(tok):
    return tok[1:-1].replace('\\"', '"').replace("\\\\", "\\") if tok.startswith('"') else tok


def lib_table(path):
    """{nickname: {"type", "uri"}} of a KiCad sym-lib-table / fp-lib-table. Duplicate nicknames -> TreeError."""
    toks = _TOKEN.findall(pathlib.Path(path).read_text(encoding="utf-8"))
    out, i = {}, 0
    while i < len(toks):
        if toks[i] == "(" and i + 1 < len(toks) and toks[i + 1] == "lib":
            j = _block_close(toks, i)
            fields, k = {}, i + 2
            while k < j:
                if toks[k] == "(" and k + 2 < j and toks[k + 2] != "(":
                    fields[toks[k + 1]] = _unq(toks[k + 2])
                    k = _block_close(toks, k) + 1
                else:
                    k += 1
            name = fields.get("name")
            if not name or "uri" not in fields:
                raise TreeError("%s: lib entry without name/uri" % pathlib.Path(path).name)
            if name in out:
                raise TreeError("%s: nickname %r defined twice" % (pathlib.Path(path).name, name))
            out[name] = {"type": fields.get("type"), "uri": fields["uri"]}
            i = j + 1
        else:
            i += 1
    return out


def _block_close(toks, i):
    depth = 0
    for k in range(i, len(toks)):
        if toks[k] == "(":
            depth += 1
        elif toks[k] == ")":
            depth -= 1
            if depth == 0:
                return k
    raise TreeError("unbalanced lib table")


def library_refs(files_abs):
    """{"symbols": {nick: {names}}, "footprints": {nick: {names}}} used by symbol INSTANCES in these schematic
    files (the embedded lib_symbols cache is skipped: ERC checks instances against the libraries)."""
    syms, fps = {}, {}
    for f in files_abs:
        text = pathlib.Path(f).read_text(encoding="utf-8")
        m = re.search(r"\(lib_symbols\b", text)
        if m:
            text = text[:m.start()] + text[_block_end(text, m.start()):]
        for lid in _LIB_ID.findall(text):
            nick, _, name = lid.partition(":")
            syms.setdefault(nick, set()).add(name)
        for fp in _FOOTPRINT.findall(text):
            if fp.strip():
                nick, _, name = fp.partition(":")
                fps.setdefault(nick, set()).add(name)
    return {"symbols": syms, "footprints": fps}


def _rel_in(path, root):
    """Repo-relative posix path WITHOUT resolving links (the.tools junction in test sandboxes), or None."""
    p = os.path.normpath(os.path.abspath(str(path)))
    r = os.path.normpath(os.path.abspath(str(root)))
    if os.path.normcase(p) == os.path.normcase(r) or not os.path.normcase(p).startswith(os.path.normcase(r) + os.sep):
        return None
    return p[len(r) + 1:].replace(os.sep, "/")


def root_schematic(design, root):
    """The single present schematic root (absolute), or TreeError."""
    base = pathlib.Path(root) / "pcb" / design
    present = [base / design_rel(r, design) for r in ROOTS if (base / design_rel(r, design)).is_file()]
    if len(present) != 1:
        raise TreeError("%d schematic roots present (need exactly one of %s)" % (len(present), list(ROOTS)))
    return present[0]


STOCK_VAR = re.compile(r"^\$\{(KICAD9_(?:SYMBOL|FOOTPRINT)_DIR)\}/(.+)$")


def _config_env_vars(config_home):
    """(vars dict, problems) of the headless kicad_common.json `environment.vars`."""
    p = pathlib.Path(config_home) / "9.0" / "kicad_common.json"
    if not p.is_file():
        return {}, []
    try:
        v = (json.loads(p.read_text(encoding="utf-8")).get("environment") or {}).get("vars") or {}
    except (OSError, ValueError, AttributeError) as exc:
        return {}, ["headless kicad_common.json unreadable: %s" % exc]
    if not isinstance(v, dict):
        return {}, ["headless kicad_common.json environment.vars is not an object"]
    bad = sorted(k for k in v if str(k).upper().startswith("KICAD"))
    return v, (["headless kicad_common.json defines %s: the stock library variables come only from the pinned "
                "install (hooks.stock_dirs)" % bad] if bad else [])


def libraries(sch, circuit_dir, files_rel, root, config_home=None, stock_dirs=None):
    """Libraries ERC resolves for this hierarchy (SYSTEM_DESIGN 5 'reject undeclared dependencies').

    Project tables (sym-lib-table / fp-lib-table next to the root; `${KIPRJMOD}` = the root's directory) win
    over the global tables of the headless KiCad config, as in KiCad. For a project-table library the files
    actually referenced are inputs: the whole.kicad_sym, or <lib>.pretty/<name>.kicad_mod per used footprint.
    Nicknames not in the project tables resolve through the global tables (inputs: the two table files); a
    global `${KICAD9_*_DIR}` library is a stock library of the KiCad install next to the lock-verified kicad-cli
    (the lock pins the binaries, not the library content) and is listed as `stock`.
    With `stock_dirs` ({KICAD9_SYMBOL_DIR, KICAD9_FOOTPRINT_DIR: dir}, hooks.stock_dirs) the used stock files are
    resolved too: `external` = [{"id": "${KICAD9_SYMBOL_DIR}/Device.kicad_sym", "path": abs},...] (the whole
.kicad_sym; <lib>.pretty/<name>.kicad_mod per used footprint); a missing one is a problem.
    Returns {"files": [repo-rel], "stock": [...], "external": [...], "problems": [...], "refs": {...}}; a
    referenced file that is missing, a library outside the repo or an unresolvable `${VAR}` is a problem (the gate
    FAILs)."""
    sch, circuit_dir, root = pathlib.Path(sch), pathlib.Path(circuit_dir), pathlib.Path(root)
    prj = sch.parent
    refs = library_refs([circuit_dir / f for f in files_rel])
    files, stock, problems, external = set(), set(), [], {}

    def need_stock(g, kind, names):
        m = STOCK_VAR.match(g)
        rest = m.group(2) if m else ""
        if not m or posixpath.normpath(rest) != rest or rest.startswith(("/", "..")) or "\\" in rest:
            problems.append("stock %s library uri %r is not a plain file under a KICAD9 library dir" % (kind, g))
            return
        base = pathlib.Path(stock_dirs[m.group(1)]) / rest
        want = [("${%s}/%s" % (m.group(1), rest), base)] if kind == "symbol" else \
            [("${%s}/%s/%s.kicad_mod" % (m.group(1), rest, n), base / (n + ".kicad_mod")) for n in sorted(names)]
        for key, p in want:
            external[key] = str(p)
            if not p.is_file():
                problems.append("stock %s %s missing in the pinned KiCad install (%s)" % (kind, key, p))

    def table(name, where):
        p = where / name
        if not p.is_file():
            return {}, None
        try:
            return lib_table(p), p
        except (OSError, UnicodeDecodeError, TreeError) as exc:
            problems.append("cannot read %s: %s" % (name, exc))
            return {}, p

    def need_file(p, what):
        rel = _rel_in(p, root)
        if rel is None:
            problems.append("%s %s is outside the repo (cannot be fingerprinted)" % (what, p))
            return
        files.add(rel)
        if not pathlib.Path(p).is_file():
            problems.append("%s missing: %s" % (what, rel))

    def uri(u, where):
        u = u.replace("${KIPRJMOD}", str(prj))
        left = _VAR.findall(u)
        if left:
            problems.append("%s: library uri %r uses ${%s}, which pcbsys does not resolve" % (where, u, left[0]))
            return None
        return pathlib.Path(u) if os.path.isabs(u) else prj / u

    glob_tabs = {}
    if config_home:
        for t in GLOBAL_TABLES:
            tab, p = table(t, pathlib.Path(config_home))
            if p is not None:
                need_file(p, "global library table")
            glob_tabs[t.split("/")[-1]] = tab
    for kind, tname, used in (("symbol", "sym-lib-table", refs["symbols"]),
                              ("footprint", "fp-lib-table", refs["footprints"])):
        proj, _ = table(tname, prj)
        for nick in sorted(used):
            if not nick or nick not in proj:
                if nick and nick in glob_tabs.get(tname, {}):
                    g = glob_tabs[tname][nick]["uri"]
                    if STOCK_URI.match(g):
                        stock.add("%s:%s" % (kind, nick))
                        if stock_dirs is not None:
                            need_stock(g, kind, used[nick])
                    else:
                        problems.append("%s library %r resolves through the GLOBAL table to %s (not a stock KiCad "
                                        "library): declare it in the project %s so G3 fingerprints it"
                                        % (kind, nick, g, tname))
                else:
                    problems.append("%s library %r (used by %s) is in no library table"
                                    % (kind, nick, sorted(used[nick])[:3]))
                continue
            base = uri(proj[nick]["uri"], tname)
            if base is None:
                continue
            if kind == "symbol":
                need_file(base, "symbol library %s" % nick)
            else:
                for name in sorted(used[nick]):
                    need_file(base / (name + ".kicad_mod"), "footprint %s:%s" % (nick, name))
    if config_home:
        problems += _config_env_vars(config_home)[1]
    return {"files": sorted(files), "stock": sorted(stock), "problems": problems,
            "external": [{"id": k, "path": v} for k, v in sorted(external.items())],
            "refs": {k: {n: sorted(v) for n, v in d.items()} for k, d in refs.items()}}


def library_inputs(design, root):
    """Gate resolver `g3_libraries`: repo-relative library files of the current schematic root (+ the global
    lib tables). Raises TreeError on any problem (-> a missing gate input, never a pass)."""
    from . import hooks
    root = pathlib.Path(root)
    sch = root_schematic(design, root)
    circuit = root / "pcb" / design / CIRCUIT
    declared = sorted(p for g in SHEET_GLOBS for p in circuit.parent.glob(g))
    tree = walk(sch, circuit, declared)
    try:
        home = hooks.tool_config().get("kicad_config_home")
    except Exception:                               # noqa: BLE001 - no config -> the global tables are absent
        home = None
    lib = libraries(sch, circuit, tree["files"], root, home)
    if lib["problems"]:
        raise TreeError("; ".join(lib["problems"][:4]))
    return lib["files"]


def stock_inputs(design, root):
    """External gate resolver `g3_stock_libraries`: [{"id", "sha256"}] of every stock library file the current
    schematic uses (pinned install, hooks.stock_dirs) + the headless kicad_common.json environment.vars. Raises on
    any problem (-> a missing gate input, never a pass)."""
    from . import hooks
    from .util import sha256_canonical, sha256_file
    root = pathlib.Path(root)
    sch = root_schematic(design, root)
    circuit = root / "pcb" / design / CIRCUIT
    declared = sorted(p for g in SHEET_GLOBS for p in circuit.parent.glob(g))
    tree = walk(sch, circuit, declared)
    home = hooks.tool_config().get("kicad_config_home")
    lib = libraries(sch, circuit, tree["files"], root, home, hooks.stock_dirs())
    if lib["problems"]:
        raise TreeError("; ".join(lib["problems"][:4]))
    rows = [{"id": e["id"], "sha256": sha256_file(e["path"])} for e in lib["external"]]
    if home:
        env_vars, _ = _config_env_vars(home)
        rel = _rel_in(pathlib.Path(home) / "9.0" / "kicad_common.json", root) or "kicad_common.json"
        rows.append({"id": rel + "#environment.vars", "sha256": sha256_canonical(env_vars)})
    return rows


def expand(patterns_abs):
    """The files the gate fingerprints for these globs (same expansion as gates._hash_globs)."""
    out = set()
    for p in patterns_abs:
        out |= {os.path.normcase(str(pathlib.Path(h).resolve())) for h in glob.glob(str(p)) if os.path.isfile(h)}
    return out


def uncovered(files_abs, patterns_abs):
    """Files that no declared glob expands to (they would escape the gate fingerprint)."""
    hashed = expand(patterns_abs)
    return [str(f) for f in files_abs if os.path.normcase(str(pathlib.Path(f).resolve())) not in hashed]
