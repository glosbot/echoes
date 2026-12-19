"""Self-contained KiCad native copies for previews (`pcbsys preview create --native <project dir>`, CONVENTIONS 4).

Why: a preview's `native/` folder is the KiCad project the owner opens in the GUI. A plain copy of the working project
keeps the working lib tables, whose URIs are relative to the WORKING folder (`${KIPRJMOD}/../../system/libs/...`);
from reports/previews/<p>/native they resolve to nothing (r6_3: footprint_link_issues for VSON-10). pcbsys therefore
bundles every non-stock library the project uses INTO native/ and writes lib tables with `${KIPRJMOD}/lib/...` only:

  native/<name>.kicad_pro, <name>.kicad_sch     byte-identical copies; plus every sheet file the hierarchy reaches
  native/<name>.kicad_pcb /.kicad_dru          when present (the board's `(model...)` paths rewritten as below)
  native/lib/<nick>.kicad_sym                   each used non-stock symbol library (whole file, identical)
  native/lib/<nick>.pretty/<fp>.kicad_mod        each USED footprint of a non-stock footprint library, its
                                                 `(model...)` paths rewritten to ${KIPRJMOD}/lib/<nick>.3dshapes/<f>
  native/lib/<nick>.3dshapes/<file>             the 3D models behind ${ECHOES_FAB_3D} / ${KIPRJMOD} (identical)
  native/sym-lib-table, native/fp-lib-table     ${KIPRJMOD}/lib/... URIs only

Stock libraries (a `${KICAD9_*_DIR}` URI in the headless global tables) stay referenced by nickname: the default
global tables of any KiCad 9 install resolve them. KiCad GUI per-user files (.kicad_prl, *-backups/, fp-info-cache,
*.lck, _autosave-*, *-bak) are never copied. `problems` is the STATIC self-containment check and the authority:
every table URI is ${KIPRJMOD}/<plain relative path> inside native/, every used non-stock nickname is in a native
table with the used symbol / footprint present, every non-stock model path is ${KIPRJMOD}/<plain path> and exists,
no absolute path and no `..` anywhere. `erc` additionally runs a headless ERC on a SCRATCH copy of native/ (the
published copy is never touched by KiCad) and requires zero library issues. Any problem refuses the preview.
"""

import os
import pathlib
import posixpath
import re
import shutil
import tempfile

from . import hooks, sch_tree
from .util import check_relpath, load_json, pcb_root, repo_root, sha256_bytes, to_rel

KIPRJMOD = "${KIPRJMOD}/"
STOCK_MODEL = "${KICAD9_3DMODEL_DIR}/"
MODEL = re.compile(r'(\(model\s+)"((?:[^"\\]|\\.)*)"')
FOOTPRINT_BLOCK = re.compile(r'\(footprint\s+"((?:[^"\\]|\\.)*)"')
VAR = re.compile(r"\$\{([^}]+)\}")
PER_USER_SUFFIX = (".kicad_prl", ".lck", "-bak")
PER_USER_NAMES = ("fp-info-cache", "#auto_saved_files#")
LIB_ISSUE = re.compile(r"^(lib_|footprint_link_issues$)")
TABLES = (("symbol", "sym-lib-table", "sym_lib_table"), ("footprint", "fp-lib-table", "fp_lib_table"))


class NativeError(RuntimeError):
    pass


def per_user(parts):
    """True for KiCad GUI per-user state, backups, locks and autosaves (relative path parts): never bundled, never a
    design file (preview.design_files skips them too)."""
    parts = tuple(parts)
    if any(p.endswith("-backups") for p in parts[:-1]):
        return True
    n = parts[-1] if parts else ""
    return n.endswith(PER_USER_SUFFIX) or n in PER_USER_NAMES or n.startswith("_autosave-")


def plain_rel(rest):
    """A plain relative posix path: normalized, no absolute / drive / backslash / `..` component."""
    return bool(rest) and posixpath.normpath(rest) == rest and not rest.startswith("/") and "\\" not in rest \
        and ":" not in rest and ".." not in rest.split("/")


def _q(s):
    return str(s).replace("\\", "\\\\").replace('"', '\\"')


def _table_text(head, entries):
    lines = ["(%s" % head, "  (version 7)"]
    for nick, typ, uri, descr in entries:
        lines.append('  (lib (name "%s")(type "%s")(uri "%s")(options "")(descr "%s"))'
                     % (_q(nick), _q(typ or "KiCad"), _q(uri), _q(descr)))
    lines.append(")")
    return "\n".join(lines) + "\n"


def _project(src):
    pros = sorted(p for p in pathlib.Path(src).glob("*.kicad_pro") if p.is_file())
    if len(pros) != 1:
        raise NativeError("%s holds %d .kicad_pro files (need exactly one)" % (src, len(pros)))
    sch = pros[0].with_suffix(".kicad_sch")
    if not sch.is_file():
        raise NativeError("%s has no root schematic %s" % (src, sch.name))
    return pros[0], sch


def _model_source(uri, prj, fab3d):
    """Absolute source file of a non-stock model path (${ECHOES_FAB_3D} / ${KIPRJMOD} or an absolute path)."""
    names = VAR.findall(uri)
    s = uri
    for v in names:
        if v == "ECHOES_FAB_3D":
            s = s.replace("${ECHOES_FAB_3D}", fab3d)
        elif v == "KIPRJMOD":
            s = s.replace("${KIPRJMOD}", str(prj))
        else:
            raise NativeError("3D model path %r uses ${%s}, which the bundle cannot resolve" % (uri, v))
    if not names and not os.path.isabs(s):
        raise NativeError("3D model path %r is relative without a variable (KiCad resolves it ambiguously)" % uri)
    return pathlib.Path(os.path.normpath(s))


def bundle(design, project_rel, native, root=None):
    """Copy the working KiCad project pcb/<design>/<project_rel> into `native` (must not exist) as a
    self-contained project. Returns {"project", "files": [{path, source, source_sha256, sha256, transform}],
    "stock": [...], "tables": {...}}. Raises NativeError (nothing is left half-written: the caller discards the
    render folder on any refusal)."""
    root = pathlib.Path(root or repo_root())
    native = pathlib.Path(native)
    if native.exists():
        raise NativeError("%s already exists: with --native pcbsys writes native/, never the render" % native)
    err = check_relpath(project_rel or "")
    if err:
        raise NativeError("--native %r: %s" % (project_rel, err))
    base = (pcb_root() / design).resolve()
    src = (base / project_rel).resolve()
    try:
        first = src.relative_to(base).parts[0]
    except (ValueError, IndexError):
        raise NativeError("--native %r is not a folder inside pcb/%s" % (project_rel, design))
    if first in ("reports", "review_copies") or not src.is_dir():
        raise NativeError("--native %r must be the working KiCad project folder (e.g. 02_circuit)" % project_rel)
    pro, sch = _project(src)
    tree = sch_tree.walk(sch, src)
    if tree["problems"]:
        raise NativeError("schematic hierarchy: %s" % tree["problems"][:4])
    cfg = hooks.tool_config()
    home, fab3d = cfg.get("kicad_config_home"), cfg.get("echoes_fab_3d")
    if not home or not fab3d:
        raise NativeError("kicad_config_home / echoes_fab_3d not configured (run the installer)")
    lib = sch_tree.libraries(sch, src, tree["files"], root, home)
    if lib["problems"]:
        raise NativeError("library resolution of the working project: %s" % lib["problems"][:4])
    stock = set(lib["stock"])
    refs = {k: {n: set(v) for n, v in d.items()} for k, d in lib["refs"].items()}
    board = sch.with_suffix(".kicad_pcb")
    glob_fp = {}
    gp = pathlib.Path(home) / "9.0" / "fp-lib-table"
    if gp.is_file():
        glob_fp = sch_tree.lib_table(gp)
    proj = {t: (sch_tree.lib_table(src / t) if (src / t).is_file() else {}) for _, t, _ in TABLES}
    if board.is_file():                    # footprints the board instantiates (update-from-library needs them)
        for fid in FOOTPRINT_BLOCK.findall(board.read_text(encoding="utf-8")):
            nick, _, name = fid.partition(":")
            if not name:
                continue
            if nick in proj["fp-lib-table"]:
                refs["footprints"].setdefault(nick, set()).add(name)
            elif nick in glob_fp and sch_tree.STOCK_URI.match(glob_fp[nick]["uri"]):
                stock.add("footprint:%s" % nick)
            else:
                raise NativeError("board footprint library %r is neither in the project fp-lib-table nor a stock "
                                  "KiCad library" % nick)

    files = []

    def put(rel, data, source, src_bytes, transform):
        if not plain_rel(rel):
            raise NativeError("bundle path %r is not a plain relative path" % rel)
        dst = native / rel
        if dst.exists():
            if dst.read_bytes() != data:
                raise NativeError("two different sources map to native/%s" % rel)
            return
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        files.append({"path": rel, "source": sch_tree._rel_in(source, root) or str(source),
                      "source_sha256": sha256_bytes(src_bytes), "sha256": sha256_bytes(data), "transform": transform})

    def rewrite_models(text, nick, where):
        def sub(m):
            uri = m.group(2)
            if uri.startswith(STOCK_MODEL):
                return m.group(0)
            p = _model_source(uri, src, fab3d)
            if sch_tree._rel_in(p, root) is None:
                raise NativeError("%s: 3D model %s resolves outside the repo (%s)" % (where, uri, p))
            if not p.is_file():
                raise NativeError("%s: 3D model %s missing (%s)" % (where, uri, p))
            rel = "lib/%s.3dshapes/%s" % (nick, p.name)
            data = p.read_bytes()
            put(rel, data, p, data, "bundled")
            return '%s"%s"' % (m.group(1), KIPRJMOD + rel)
        return MODEL.sub(sub, text)

    native.mkdir(parents=True)
    # project files: identical copies (the board's model paths rewritten per enclosing footprint)
    for f in [pro.name] + tree["files"]:
        p = src / f
        data = p.read_bytes()
        put(f, data, p, data, "identical")
    dru = sch.with_suffix(".kicad_dru")
    if dru.is_file():
        data = dru.read_bytes()
        put(dru.name, data, dru, data, "identical")
    if board.is_file():
        raw = board.read_bytes()
        text = raw.decode("utf-8")
        out, pos = [], 0
        for m in FOOTPRINT_BLOCK.finditer(text):
            if m.start() < pos:
                continue
            end = sch_tree._block_end(text, m.start())
            nick = m.group(1).partition(":")[0] or "board"
            out.append(text[pos:m.start()])
            out.append(rewrite_models(text[m.start():end], nick, board.name))
            pos = end
        out.append(text[pos:])
        new = "".join(out).encode("utf-8")
        put(board.name, new, board, raw, "identical" if new == raw else "model-path-rewritten")
    # non-stock libraries: bundled; stock ones stay referenced by nickname
    tables = {"sym-lib-table": [], "fp-lib-table": []}
    for kind, tname, _ in TABLES:
        used = refs["symbols" if kind == "symbol" else "footprints"]
        for nick in sorted(used):
            if nick not in proj[tname]:
                if "%s:%s" % (kind, nick) not in stock:
                    raise NativeError("%s library %r is neither in the project %s nor a stock KiCad library"
                                      % (kind, nick, tname))
                continue
            ent = proj[tname][nick]
            u = ent["uri"].replace("${KIPRJMOD}", str(src))
            if VAR.search(u):
                raise NativeError("%s %s uri %r uses a variable the bundle cannot resolve" % (tname, nick, ent["uri"]))
            lp = pathlib.Path(os.path.normpath(u if os.path.isabs(u) else str(src / u)))
            if kind == "symbol":
                data = lp.read_bytes()
                rel = "lib/%s.kicad_sym" % nick
                put(rel, data, lp, data, "bundled")
            else:
                rel = "lib/%s.pretty" % nick
                for name in sorted(used[nick]):
                    mp = lp / (name + ".kicad_mod")
                    if not mp.is_file():
                        raise NativeError("footprint %s:%s missing (%s)" % (nick, name, mp))
                    raw = mp.read_bytes()
                    new = rewrite_models(raw.decode("utf-8"), nick, "%s:%s" % (nick, name)).encode("utf-8")
                    put("%s/%s.kicad_mod" % (rel, name), new, mp, raw,
                        "identical" if new == raw else "model-path-rewritten")
            tables[tname].append((nick, ent.get("type"), KIPRJMOD + rel,
                                  "bundled by pcbsys preview create from %s" % (sch_tree._rel_in(lp, root) or lp)))
    for _, tname, head in TABLES:
        data = _table_text(head, tables[tname]).encode("utf-8")
        srcp = src / tname
        put(tname, data, srcp, srcp.read_bytes() if srcp.is_file() else b"", "lib-table-rewritten")
    return {"project": to_rel(src, root) if sch_tree._rel_in(src, root) else str(src), "kicad_pro": pro.name,
            "files": sorted(files, key=lambda r: r["path"]), "stock": sorted(stock),
            "tables": {t: [{"name": e[0], "uri": e[2]} for e in v] for t, v in tables.items()}}


def problems(native, stock):
    """Static self-containment check of a native folder (the authority). `stock`: the "symbol:<nick>" /
    "footprint:<nick>" libraries that resolve to the stock KiCad install. [] = self-contained."""
    native = pathlib.Path(native).resolve()
    out = []
    for p in sorted(native.rglob("*")):
        rel = p.relative_to(native)
        if p.is_file() and per_user(rel.parts):
            out.append("per-user KiCad file %s" % rel.as_posix())
    tabs = {}
    for kind, tname, _ in TABLES:
        p = native / tname
        tabs[tname] = {}
        if not p.is_file():
            out.append("native %s missing" % tname)
            continue
        try:
            tabs[tname] = sch_tree.lib_table(p)
        except (OSError, UnicodeDecodeError, sch_tree.TreeError) as exc:
            out.append("native %s unreadable: %s" % (tname, exc))
            continue
        for nick, ent in tabs[tname].items():
            u = ent["uri"]
            rest = u[len(KIPRJMOD):] if u.startswith(KIPRJMOD) else None
            if rest is None or not plain_rel(rest):
                out.append("%s %s uri %r is not ${KIPRJMOD}/<plain relative path>" % (tname, nick, u))
                continue
            t = native / rest
            if not (t.is_file() if kind == "symbol" else t.is_dir()):
                out.append("%s %s uri %r does not exist inside native/" % (tname, nick, u))
    try:
        pro, sch = _project(native)
    except NativeError as exc:
        return out + [str(exc)]
    tree = sch_tree.walk(sch, native)
    out += ["hierarchy: %s" % x for x in tree["problems"]]
    refs = sch_tree.library_refs([native / f for f in tree["files"]])
    board = sch.with_suffix(".kicad_pcb")
    if board.is_file():
        for fid in FOOTPRINT_BLOCK.findall(board.read_text(encoding="utf-8")):
            nick, _, name = fid.partition(":")
            if name:
                refs["footprints"].setdefault(nick, set()).add(name)
    for kind, tname, _ in TABLES:
        used = refs["symbols" if kind == "symbol" else "footprints"]
        for nick in sorted(used):
            if nick in tabs[tname]:
                u = tabs[tname][nick]["uri"]
                if not u.startswith(KIPRJMOD) or not plain_rel(u[len(KIPRJMOD):]):
                    continue                          # reported above
                base = native / u[len(KIPRJMOD):]
                if kind == "footprint":
                    out += ["footprint %s:%s not bundled" % (nick, n) for n in sorted(used[nick])
                            if not (base / (n + ".kicad_mod")).is_file()]
                elif base.is_file():
                    text = base.read_text(encoding="utf-8")
                    out += ["symbol %s:%s not in the bundled library" % (nick, n) for n in sorted(used[nick])
                            if not re.search(r'\(symbol\s+"%s"' % re.escape(n), text)]
            elif "%s:%s" % (kind, nick) not in set(stock):
                out.append("%s library %r is used but neither bundled nor a stock KiCad library" % (kind, nick))
    for p in sorted(native.rglob("*.kicad_mod")) + ([board] if board.is_file() else []):
        for m in MODEL.finditer(p.read_text(encoding="utf-8")):
            u = m.group(2)
            where = p.relative_to(native).as_posix()
            if u.startswith(STOCK_MODEL):
                if not plain_rel(u[len(STOCK_MODEL):]):
                    out.append("%s: stock model path %r is not plain" % (where, u))
                continue
            rest = u[len(KIPRJMOD):] if u.startswith(KIPRJMOD) else None
            if rest is None or not plain_rel(rest):
                out.append("%s: model path %r is not ${KIPRJMOD}/<plain relative path>" % (where, u))
            elif not (native / rest).is_file():
                out.append("%s: model %r missing inside native/" % (where, u))
    return out


def erc(native, out_json):
    """Headless ERC (repo headless config + ECHOES_FAB_3D, hooks.kicad_env) of a SCRATCH copy of `native` (KiCad
    never touches the published copy). Writes the ERC report to out_json; returns a summary. The static check is the
    authority; this must additionally show zero library issues (lib_* / footprint_link_issues)."""
    native = pathlib.Path(native)
    with tempfile.TemporaryDirectory(prefix="pcbsys_native_erc_") as t:
        copy = pathlib.Path(t) / "native"
        shutil.copytree(str(native), str(copy))
        _, sch = _project(copy)
        r = hooks.erc(sch, out_json)
    if r["exit_code"] not in (0, 5) or not pathlib.Path(out_json).is_file():
        raise NativeError("headless ERC of the native copy failed (exit %s): %s"
                          % (r["exit_code"], (r["stderr"] or r["stdout"])[-400:]))
    rep = load_json(out_json)
    viol = [v for s in rep.get("sheets", []) for v in s.get("violations", [])]
    by_type = {}
    for v in viol:
        by_type[v.get("type")] = by_type.get(v.get("type"), 0) + 1
    lib_issues = sorted({"%s: %s" % (v.get("type"), v.get("description")) for v in viol
                         if LIB_ISSUE.match(str(v.get("type")))})
    return {"exit_code": r["exit_code"], "violations": len(viol), "by_type": dict(sorted(by_type.items())),
            "library_issues": lib_issues, "config": "repo headless config (hooks.kicad_env), scratch copy"}
