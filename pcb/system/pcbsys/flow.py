"""Circuit -> schematic -> board flow on a design folder (`python -m pcbsys flow`).

A flow file (schema `echoes.pcb.flow`, see flows/README in SYSTEM_DESIGN 2.0) names the circuit
source and the placement script of a design folder. pcbsys never writes into that folder: every
artifact lands in the run directory (default `system/flow_runs/<name>/<stamp>/`, or
`<design>/reports/flow/<stamp>/` for a pcb/<Design> flow), with `flow_record.json`
(every argv, exit code, duration and output sha256; write-once).

Steps (a step failing stops the dependent ones; nothing is skipped silently):
  F1 circuit      circuit venv python <script>...   -> SKiDL netlist,.kicad_sch, source manifest
  F2 erc          kicad-cli sch erc (all severities, exit on violations) must exit 0
  F3 previews     kicad-cli sch export pdf + svg
  F4 sch netlist  kicad-cli sch export netlist (KiCad's own reading of the written schematic)
  F5 bom          kicad-cli sch export bom
  F6 layout       KiCad python <place script>...     -> placed.kicad_pcb
  F7 board        pcbnew manifest of the placed board
  F8 G3 connectivity: source == SKiDL netlist == schematic netlist == board
  F9 drc          rule file copied as <board>.kicad_dru; 0 error-severity violations (unrouted allowed)
  F10 renders     top / bottom PNG
 with --route:
  R1 DSN export (pcbnew)
  R2 Freerouting (pinned jar/JRE) -> board.ses; flags FR_FLAGS with `-mp` = flow.json `route.passes` (default 20),
     killed and FAILED after flow.json `route.timeout_s` seconds (default 900); both recorded as `route_settings`
  R3 SES import into ses_import/<board> (with the placed.kicad_pro and the rule file beside it)
  R3b zone refill (route4l C8 logic, `refill_zones`): stale check of the imported fill, ZONE_FILLER into
     routed/<board>, stale check again; FAIL if any zone fill is still stale (SES import leaves the placed pours)
  R3c schematic set: root.kicad_sch + every sheet its hierarchy reaches + sym-lib-table / fp-lib-table + the
     ${KIPRJMOD} libraries they name, copied into routed/ at the same relative paths (URIs that leave the run
     directory are rewritten to reach the same files), so R5 parity compares the full hierarchy
  R4 routed connectivity == source; R5 DRC routed: 0 errors, 0 unconnected, schematic parity
  R6 routed renders
flow.json `route` block (optional; unknown keys or bad values are a FlowError before any step runs):
  {"timeout_s": <number > 0, default 900>, "passes": <int >= 1, Freerouting -mp, default 20>, "note": "..."}
"""

import json
import os
import pathlib
import posixpath
import shutil
import subprocess
import time

from . import __version__
from . import connectivity, hooks, rules_check, sch_tree
from .util import BOARDKIT_DIR, SYS_REL, dumps_json, load_json, now_iso, repo_root, sha256_file, stamp, to_rel, write_once

SCRIPTS = pathlib.Path(__file__).resolve().parent / "kicad_scripts"
FR_FLAGS = ["-mp", "20", "-mt", "1", "--gui.enabled=false", "--profile.allow_telemetry=false",
            "--usage_and_diagnostic_data.disable_analytics=true"]
ROUTE_TIMEOUT_S = 900
ROUTE_KEYS = {"timeout_s", "passes", "note"}


class FlowError(RuntimeError):
    pass


def route_settings(flow):
    """Resolved routing settings of a flow file: {timeout_s, passes, passes_source, timeout_source,
    freerouting_flags}. A malformed `route` block is a FlowError (never a silent default)."""
    r = flow.get("route", {})
    if not isinstance(r, dict):
        raise FlowError("flow `route` must be an object, got %r" % (r,))
    unknown = sorted(set(r) - ROUTE_KEYS)
    if unknown:
        raise FlowError("flow `route` has unknown keys %s (known: %s)" % (unknown, sorted(ROUTE_KEYS)))
    t = r.get("timeout_s", ROUTE_TIMEOUT_S)
    if isinstance(t, bool) or not isinstance(t, (int, float)) or not t > 0:
        raise FlowError("flow route.timeout_s must be a number > 0, got %r" % (t,))
    p = r.get("passes")
    if p is not None and (isinstance(p, bool) or not isinstance(p, int) or p < 1):
        raise FlowError("flow route.passes must be an integer >= 1, got %r" % (p,))
    flags = list(FR_FLAGS)
    if p is not None:
        flags[flags.index("-mp") + 1] = str(p)
    return {"timeout_s": t, "timeout_source": "flow.json" if "timeout_s" in r else "default",
            "passes": int(flags[flags.index("-mp") + 1]), "passes_source": "flow.json" if p is not None else "default",
            "freerouting_flags": flags}


def load_flow(path):
    path = pathlib.Path(path).resolve()
    f = load_json(path)
    if f.get("schema_id") != "echoes.pcb.flow" or f.get("schema_version") != "1.0.0":
        raise FlowError("%s is not an echoes.pcb.flow 1.0.0 file" % path)
    for k in ("name", "root", "circuit", "layout", "rules"):
        if k not in f:
            raise FlowError("flow file missing %r" % k)
    f["_root"] = (path.parent / f["root"]).resolve()
    f["_path"] = path
    f["_route"] = route_settings(f)
    return f


class Run(object):
    def __init__(self, out):
        self.out = pathlib.Path(out)
        self.steps = []

    def run(self, sid, argv, outputs=(), expect=(0,), env=None, cwd=None, timeout=900, check=None):
        t0 = time.time()
        if hooks.is_kicad(str(argv[0])):
            env = hooks.kicad_env(env)             # headless config home, never the owner's GUI config
        try:
            cp = subprocess.run([str(a) for a in argv], capture_output=True, text=True, encoding="utf-8",
                                errors="replace", env=env, cwd=str(cwd or self.out), timeout=timeout)
            code, so, se = cp.returncode, cp.stdout, cp.stderr
        except subprocess.TimeoutExpired:
            code, so, se = "TIMEOUT", "", "timeout after %ss" % timeout
        log = self.out / "logs"
        log.mkdir(exist_ok=True)
        (log / ("%s.stdout.txt" % sid)).write_text(so or "", encoding="utf-8")
        (log / ("%s.stderr.txt" % sid)).write_text(se or "", encoding="utf-8")
        outs, missing = [], []
        for o in outputs:
            o = pathlib.Path(o)
            files = sorted(p for p in o.rglob("*") if p.is_file()) if o.is_dir() else ([o] if o.is_file() else [])
            if not files:
                missing.append(str(o))
            outs += [{"path": str(p.relative_to(self.out)) if _under(p, self.out) else str(p),
                      "sha256": sha256_file(p)} for p in files]
        ok = code in expect and not missing
        detail = None
        if ok and check is not None:
            ok, detail = check()
        step = {"id": sid, "argv": [str(a) for a in argv], "exit_code": code, "expect": list(expect),
                "duration_s": round(time.time() - t0, 2), "outputs": outs, "missing_outputs": missing,
                "pass": bool(ok), "detail": detail}
        self.steps.append(step)
        return step

    def note(self, sid, ok, detail):
        self.steps.append({"id": sid, "pass": bool(ok), "detail": detail})
        return ok


def _under(p, root):
    try:
        pathlib.Path(p).resolve().relative_to(pathlib.Path(root).resolve())
        return True
    except ValueError:
        return False


def _drc_counts(path):
    rep = load_json(path)
    sev = {}
    for v in rep.get("violations", []):
        sev[v.get("severity", "?")] = sev.get(v.get("severity", "?"), 0) + 1
    return {"by_severity": sev, "errors": sev.get("error", 0),
            "types": sorted({v["type"] for v in rep.get("violations", [])}),
            "unconnected": len(rep.get("unconnected_items", [])),
            "parity": len(rep.get("schematic_parity", []))}


def _fmt(args, m):
    return [str(a).format(**m) for a in args]


def refill_zones(R, kpy, src, dst, work, prefix, companions=(), skip_refill=False):
    """Zone refill after an SES import (route4l C8, flow R3b). Steps `<prefix>_stale_before_refill`,
    `<prefix>_refill` (ZONE_FILLER on `src`, saved as `dst`), `<prefix>_stale_after` and the check
    `<prefix>_fill_current` (FAIL if any zone fill of `dst` still differs from a fresh in-memory refill).
    companions: files copied beside `dst` (`dst.with_suffix(<their suffix>)`) before the after-check, so the
    check loads the same project / rules. skip_refill copies src unfilled (the no_refill negative).
    Returns True when `dst` exists."""
    fx = SCRIPTS / "fixture4l.py"
    work = pathlib.Path(work)
    work.mkdir(parents=True, exist_ok=True)
    src, dst = pathlib.Path(src), pathlib.Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    before, after = work / "stale_before.json", work / "stale_after.json"
    R.run(prefix + "_stale_before_refill", [kpy, fx, "fillstale", src, before], [before])
    if skip_refill:
        shutil.copyfile(src, dst)
    else:
        R.run(prefix + "_refill", [kpy, fx, "fill", src, dst], [dst])
    if not dst.is_file():
        R.note(prefix + "_fill_current", False, {"error": "refill wrote no board %s" % dst})
        return False
    for c in companions:
        c = pathlib.Path(c)
        if c.is_file():
            shutil.copyfile(c, dst.with_suffix(c.suffix))
    R.run(prefix + "_stale_after", [kpy, fx, "fillstale", dst, after], [after])
    if not after.is_file():
        R.note(prefix + "_fill_current", False, {"error": "stale check after the refill wrote no report"})
        return True
    stale = load_json(after)
    b = load_json(before)["stale_zones"] if before.is_file() else None
    R.note(prefix + "_fill_current", not stale["stale_zones"],
           {"stale_after": stale["stale_zones"], "stale_before_refill": b, "zones": sorted(stale["after"]),
            "refilled": not skip_refill})
    return True


_KIPRJMOD = "${KIPRJMOD}"


def copy_schematic_set(src_dir, dst_dir, root_name):
    """Copy a schematic project from `src_dir` into `dst_dir` at the same relative paths: the root
    `root_name` (.kicad_sch), every sheet file its hierarchy reaches (sch_tree.walk), the project sym-lib-table /
    fp-lib-table and each ${KIPRJMOD} library they name that lies inside src_dir (file or directory). A
    ${KIPRJMOD} URI that leaves src_dir is rewritten in the copied table so it still reaches the same path from
    dst_dir. Returns {"files": [rel], "sheets": [rel], "rewritten_uris": {...}, "problems": [...]}; nothing is
    skipped silently: a broken hierarchy or a missing in-project library is a problem."""
    src_dir, dst_dir = pathlib.Path(src_dir).resolve(), pathlib.Path(dst_dir).resolve()
    res = {"root": root_name, "files": [], "sheets": [], "rewritten_uris": {}, "problems": []}
    root = src_dir / root_name
    if not root.is_file():
        res["problems"].append("root schematic %s missing" % root)
        return res
    tree = sch_tree.walk(root, src_dir)
    res["problems"] += tree["problems"]
    rels = list(tree["files"])
    res["sheets"] = [f for f in tree["files"] if f != tree["root"]]
    tables = {}
    for tname in ("sym-lib-table", "fp-lib-table"):
        p = src_dir / tname
        if not p.is_file():
            continue
        text = p.read_bytes().decode("utf-8")           # bytes: an unrewritten table stays a byte copy
        try:
            entries = sch_tree.lib_table(p)
        except sch_tree.TreeError as exc:
            res["problems"].append("cannot read %s: %s" % (tname, exc))
            continue
        for nick, e in sorted(entries.items()):
            uri = e["uri"]
            if not uri.startswith(_KIPRJMOD + "/"):
                continue                                  # absolute or ${KICAD9_*} stock library: location-free
            rest = uri[len(_KIPRJMOD) + 1:]
            target = pathlib.Path(os.path.normpath(str(src_dir / rest)))
            try:
                inside = target.relative_to(src_dir).as_posix()
            except ValueError:
                inside = None
            if inside is None:
                new = _KIPRJMOD + "/" + posixpath.normpath(os.path.relpath(str(target), str(dst_dir)).replace(os.sep, "/"))
                if ('"%s"' % uri) not in text:
                    res["problems"].append("%s library %s: uri %r not found unchanged, cannot rewrite" % (tname, nick, uri))
                text = text.replace('"%s"' % uri, '"%s"' % new)
                res["rewritten_uris"]["%s:%s" % (tname, nick)] = {"from": uri, "to": new}
                if not target.exists():
                    res["problems"].append("%s library %s -> %s does not exist" % (tname, nick, target))
            elif target.is_file():
                rels.append(inside)
            elif target.is_dir():
                rels += [q.relative_to(src_dir).as_posix() for q in sorted(target.rglob("*")) if q.is_file()]
            else:
                res["problems"].append("%s library %s -> %s is missing" % (tname, nick, inside))
        tables[tname] = text
    for rel in sorted(set(rels)):
        d = dst_dir / rel
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src_dir / rel, d)
    for tname, text in tables.items():
        (dst_dir / tname).write_bytes(text.encode("utf-8"))
    res["files"] = sorted(set(rels) | set(tables))
    return res


def rule_file_for(flow):
    r = flow["rules"]
    if "profile" in r:
        prof = {p["id"]: p for p in load_json(repo_root() / SYS_REL / "fab_rules/profiles.json")["profiles"]}
        if r["profile"] not in prof or not prof[r["profile"]].get("rule_file"):
            raise FlowError("profile %r has no rule file" % r["profile"])
        return repo_root() / prof[r["profile"]]["rule_file"]
    return flow["_root"] / r["rule_file"]


def default_out(flow):
    return repo_root() / SYS_REL / "flow_runs" / flow["name"] / stamp()


def run_flow(flow_path, out=None, route=False):
    flow = load_flow(flow_path)
    out = pathlib.Path(out) if out else default_out(flow)
    if out.exists() and any(out.iterdir()):
        raise FlowError("run directory %s is not empty" % out)
    out.mkdir(parents=True, exist_ok=True)
    root = flow["_root"]
    kcli, kpy, cpy = hooks.tool("kicad_cli"), hooks.tool("kicad_python"), hooks.tool("circuit_python")
    share = pathlib.Path(kcli).resolve().parent.parent / "share" / "kicad"
    env = dict(hooks.circuit_env(), PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    c, lay = flow["circuit"], flow["layout"]
    m = {"out": str(out), "root": str(root), "fp_dir": str(share / "footprints"),
         "sch": str(out / c["schematic"]), "sch_net": str(out / "sch.net"),
         "board": str(out / lay["board"]), "skidl_net": str(out / c["netlist"])}
    R = Run(out)
    rec = {"kind": "flow_record", "pcbsys": __version__, "flow": to_rel(flow["_path"]) if _under(flow["_path"], repo_root()) else str(flow["_path"]),
           "flow_sha256": sha256_file(flow["_path"]), "name": flow["name"], "root": str(root),
           "started_at": now_iso(), "kicad_cli": hooks.kicad_version()["stdout"].strip(), "route": route,
           "route_settings": flow["_route"]}
    src_files = sorted(p for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts
                       and p.suffix in (".py", ".kicad_dru", ".json", ".kicad_sym", ".kicad_mod"))
    rec["source_files"] = [{"path": str(p.relative_to(root)).replace("\\", "/"), "sha256": sha256_file(p)}
                           for p in src_files][:500]
    # the shared adapters the flow scripts import by path (pcbsys/boardkit, outside the flow root)
    rec["boardkit_files"] = [{"path": to_rel(p) if _under(p, repo_root()) else str(p), "sha256": sha256_file(p)}
                             for p in sorted(BOARDKIT_DIR.glob("*.py"))]

    def done():
        rec["steps"] = R.steps
        rec["finished_at"] = now_iso()
        rec["pass"] = all(s["pass"] for s in R.steps) and bool(R.steps)
        write_once(out / "flow_record.json", dumps_json(rec))
        rec["record"] = str(out / "flow_record.json")
        return rec

    s = R.run("F1_circuit", [cpy, root / c["script"]] + _fmt(c.get("args", ["{out}"]), m),
              [m["skidl_net"], m["sch"], out / c["source_manifest"]], env=env)
    if not s["pass"]:
        return done()
    R.run("F2_erc", [kcli, "sch", "erc", "--format", "json", "--severity-all", "--exit-code-violations",
                     "-o", out / "erc.json", m["sch"]], [out / "erc.json"])
    R.run("F3_sch_pdf", [kcli, "sch", "export", "pdf", "-o", out / "schematic.pdf", m["sch"]], [out / "schematic.pdf"])
    (out / "schematic_svg").mkdir(exist_ok=True)
    R.run("F3_sch_svg", [kcli, "sch", "export", "svg", "-o", out / "schematic_svg", m["sch"]], [out / "schematic_svg"])
    s = R.run("F4_sch_netlist", [kcli, "sch", "export", "netlist", "--format", "kicadsexpr", "-o",
                                 m["sch_net"], m["sch"]], [m["sch_net"]])
    R.run("F5_bom", [kcli, "sch", "export", "bom", "-o", out / "bom.csv", "--fields",
                     flow.get("bom_fields", "Reference,Value,Footprint,SUPPLIER_PN,${QUANTITY}"),
                     "--group-by", "Value,Footprint,SUPPLIER_PN", "--exclude-dnp", m["sch"]], [out / "bom.csv"])
    if not s["pass"]:
        return done()
    s = R.run("F6_layout", [kpy, root / lay["script"]] + _fmt(lay["args"], m), [m["board"]], env=env)
    if not s["pass"]:
        return done()
    s = R.run("F7_board_manifest", [kpy, SCRIPTS / "board_io.py", "manifest", m["board"],
                                    out / "board_manifest.json"], [out / "board_manifest.json"])
    if s["pass"]:
        cres = connectivity.compare(("source", out / c["source_manifest"]),
                                    [("skidl_netlist", m["skidl_net"]), ("schematic", m["sch_net"]),
                                     ("board", out / "board_manifest.json")])
        (out / "connectivity.json").write_text(json.dumps(cres, indent=1), encoding="utf-8")
        R.note("F8_G3_connectivity", cres["pass"], {k: v["differences"][:10] for k, v in cres["comparisons"].items()})
    rule = rules_check.with_sentinel(rule_file_for(flow), out / "rules.kicad_dru")
    shutil.copyfile(rule, pathlib.Path(m["board"]).with_suffix(".kicad_dru"))
    g = rules_check.guarded_drc(m["board"], rule, out / "drc_placed")
    R.note("F9_drc_placed", not g["problems"] and g.get("errors") == 0, g)
    for side in ("top", "bottom"):
        R.run("F10_render_" + side, [kcli, "pcb", "render", "--side", side, "--width", "1600", "--height", "1200",
                                     "-o", out / ("board_%s.png" % side), m["board"]], [out / ("board_%s.png" % side)])
    if route:
        _route(R, flow, m, out, kcli, kpy, rule)
    return done()


def _route(R, flow, m, out, kcli, kpy, rule):
    c = flow["circuit"]
    rdir = out / "routed"
    rdir.mkdir()
    board = pathlib.Path(m["board"])
    routed = rdir / board.name
    s = R.run("R1_dsn", [kpy, SCRIPTS / "board_io.py", "dsn", board, out / "board.dsn"], [out / "board.dsn"])
    if not s["pass"]:
        return
    rs = flow["_route"]
    s = R.run("R2_freerouting", [hooks.tool("java"), "-jar", hooks.tool("freerouting_jar"), "-de", out / "board.dsn",
                                 "-do", out / "board.ses"] + rs["freerouting_flags"], [out / "board.ses"],
              timeout=rs["timeout_s"])
    s["detail"] = {"timeout_s": rs["timeout_s"], "passes": rs["passes"]}
    if s["exit_code"] == "TIMEOUT":
        s["detail"]["error"] = ("Freerouting killed after %ss (flow.json route.timeout_s, %s); no SES, routing stops"
                                % (rs["timeout_s"], rs["timeout_source"]))
    if not s["pass"]:
        return
    # SES import into a staging copy: the routed/ board is the REFILLED one (R3b); the placed project and the rule
    # file sit beside every board pcbnew loads, so net classes and custom rules drive the fill
    stage = out / "ses_import"
    stage.mkdir()
    imported = stage / board.name
    companions = [p for p in (board.with_suffix(".kicad_pro"), board.with_suffix(".kicad_dru")) if p.is_file()]
    s = R.run("R3_ses_import", [kpy, SCRIPTS / "board_io.py", "ses", board, out / "board.ses", imported], [imported])
    if not s["pass"]:
        return
    for comp in companions:
        shutil.copyfile(comp, imported.with_suffix(comp.suffix))
    if not refill_zones(R, kpy, imported, routed, out / "refill", "R3b", companions=companions):
        return
    shutil.copyfile(rule, routed.with_suffix(".kicad_dru"))
    cs = copy_schematic_set(out, rdir, pathlib.Path(m["sch"]).name)
    R.note("R3c_schematic_set", not cs["problems"], cs)
    g = rules_check.guarded_drc(routed, rule, out / "drc_routed_guard", parity=(rdir / (routed.stem + ".kicad_sch")).is_file())
    R.note("R5_drc_routed_guard", not g["problems"] and g.get("errors") == 0 and g.get("unconnected") == 0
           and g.get("parity") == 0, g)
    s = R.run("R4_routed_manifest", [kpy, SCRIPTS / "board_io.py", "manifest", routed, out / "routed_manifest.json"],
              [out / "routed_manifest.json"])
    if s["pass"]:
        cres = connectivity.compare(("source", out / c["source_manifest"]), [("routed_board", out / "routed_manifest.json")])
        (out / "connectivity_routed.json").write_text(json.dumps(cres, indent=1), encoding="utf-8")
        R.note("R4_G3_routed_connectivity", cres["pass"], cres["comparisons"]["routed_board"]["differences"][:10])
    parity = (rdir / (routed.stem + ".kicad_sch")).is_file()
    argv = [kcli, "pcb", "drc", "--format", "json", "--severity-all", "-o", out / "drc_routed.json"]
    if parity:
        argv.append("--schematic-parity")
    R.run("R5_drc_routed", argv + [routed], [out / "drc_routed.json"],
          check=lambda: ((lambda d: (d["errors"] == 0 and d["unconnected"] == 0 and d["parity"] == 0,
                                     dict(d, parity_checked=parity)))(_drc_counts(out / "drc_routed.json"))))
    for side in ("top", "bottom"):
        R.run("R6_render_" + side, [kcli, "pcb", "render", "--side", side, "--width", "1600", "--height", "1200",
                                    "-o", out / ("routed_%s.png" % side), routed], [out / ("routed_%s.png" % side)])
