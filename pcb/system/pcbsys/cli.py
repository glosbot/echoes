"""Command line: `<pcbsys python> -I -B pcb/system/pcbsys/boot.py <command>...` (isolated; gates run this
way), or `python -m pcbsys <command>...` from pcb/system for pytest / development."""

import argparse
import json
import pathlib
import sys

from . import __version__


def cmd_status(a):
    from . import gates, limits_validate, run_state as rs
    st = rs.load(a.design)
    print("design %s  pcbsys %s" % (a.design, __version__))
    if st is None:
        print("run_state.json: absent (nothing run yet)")
    else:
        print("run_state.json: run_id %s  stage %s/%s  run_input_id %s  stop_reason %s"
              % (st["run_id"], st.get("stage"), st.get("stage_status"),
                 (st.get("run_input_id") or "-")[:12], st.get("stop_reason")))
        live = [j for j in st.get("jobs", []) if j.get("status") not in rs.TERMINAL_JOB]
        if live:
            print("NON-TERMINAL JOBS: %s" % [(j["id"], j.get("pid")) for j in live])
    from . import limits_contract
    lim = limits_validate.validate_design_current(a.design)
    cur = rs.design_dir(a.design) / "01_limits" / "current.json"
    ldoc = json.load(open(cur, encoding="utf-8")) if cur.is_file() else None
    lid = ldoc["identity"] if isinstance(ldoc, dict) and isinstance(ldoc.get("identity"), dict) else None
    fam = str(ldoc.get("cad_family", "-")).replace("\\", "/").rsplit("/", 1)[-1] if isinstance(ldoc, dict) else "-"
    print("limits: %s  cad_run_id %s  family %s  valid %s  fresh %s  fit_status %s%s"
          % (lid.get("limits_id") if lid else "-", lid.get("cad_run_id") if lid else "-", fam, lim.valid, lim.fresh,
             limits_contract.limits_fit_status(lim.to_dict()),
             "" if lim.valid else "  (%s)" % lim.errors[0]["msg"][:120]))
    blk = limits_contract.describes_block(ldoc)[0] if isinstance(ldoc, dict) else None
    if blk and isinstance(blk.get("contract"), dict):
        c = blk["contract"]
        print("  contract %s %s status %s sha256 %s  plan %s gates %s  unresolved %s"
              % (c.get("schema"), c.get("version"), c.get("status"), str(c.get("sha256"))[:12],
                 (blk.get("plan") or {}).get("run_id"), (blk.get("plan") or {}).get("gates"),
                 blk.get("unresolved_items")))
    for f in lim.freshness:
        print("  stale source: %s" % f["msg"])
    from . import active_intent
    rv = active_intent.revision_state(rs.design_dir(a.design))
    if rv["error"]:
        print("revision: ACTIVE INTENT INVALID: %s" % rv["error"])
    print("revision: target %s (%s)  built %s (%s)" % (rv["target"] or "-", rv["target_source"] or "no 00_intent/active.json",
                                                       rv["built"] or "-", rv["built_source"]))
    if rv["target"] and not rv["same"]:
        print("  built != target: build-bound gate evidence (G2 G3 G4 G5 G8 G9) is %s evidence, not %s -> STALE"
              % (rv["built"] or "unknown-revision", rv["target"]))
    print("\nstages:")
    for row in gates.stage_table(a.design, st):
        print("  %-3s %-40s %s" % (row["stage"], row["state"],
                                   " ".join("%s=%s" % kv for kv in row["exits"].items())))
    ids = ["G%d" % i for i in range(12)] + ["RG-intent", "RG-schematic", "RG-placement", "RG-layout", "RG-prefab"]
    print("\ngates / reviews:")
    for g in ids:
        e = gates.evaluate(a.design, g, st)
        fresh = ""
        if e.get("gate_input_id"):
            fresh = " recorded %s current %s" % (e["gate_input_id"][:12], (e.get("current_gate_input_id") or "-")[:12])
        scope = " [%s]" % e["scope"] if e.get("scope") else ""
        if e.get("limits_fit_status"):
            scope += " [limits %s]" % e["limits_fit_status"]
        print("  %-13s %-8s%s%s  %s" % (g, e["status"], scope, fresh, e.get("reason") or ""))
    return 0


def cmd_limits(a):
    from . import limits_export
    from .limits_export import ExportError
    try:
        rep = limits_export.export(a.design, limits_export.parse_overrides(a.override), dry_run=a.dry_run)
    except ExportError as exc:
        print("EXPORT FAILED: %s" % exc, file=sys.stderr)
        return 1
    print(json.dumps({k: rep[k] for k in ("limits_id", "cad_run_id", "family", "fit_status", "file", "sha256",
                                          "reused_existing", "exported_at", "previous_limits_id", "diff_summary")
                      if k in rep}, indent=1))
    if rep.get("contract"):
        c = rep["contract"]
        print("contract: %s" % json.dumps({k: c.get(k) for k in ("contract", "plan", "unresolved_items")}))
        moved = [r["file"] for r in c.get("contract_source_check", []) if not r["match"]]
        print("contract plan sources moved since publication: %s" % (moved or "none"))
    for k in ("diff_file", "report_file"):
        if k in rep:
            print("%s: %s" % (k, rep[k]))
    print("blockers: %s" % [b["rule"] + " " + b["msg"][:80] for b in rep["validation"]["blockers"]])
    return 0


def cmd_validate(a):
    from . import limits_validate
    if a.design:
        res = limits_validate.validate_design_current(a.design)
    else:
        res = limits_validate.validate_file(a.file, operational=a.operational, sources=not a.no_sources)
    print(json.dumps(res.to_dict(), indent=1))
    ok = res.valid and (res.fresh or not a.operational)
    print("VERIFY:" + json.dumps({"pass": ok, "errors": [e["rule"] + ": " + e["msg"] for e in res.errors]}))
    return 0 if ok else 1


def cmd_cad_roundtrip(a):
    """Return-path cross-check of a CAD family: its board-derived inputs vs the limits mapped from its contract."""
    from . import adapters, limits_contract
    from .util import atomic_write_bytes, dumps_json, repo_root
    fn = adapters.ROUNDTRIP_CHECKS.get(a.family)
    if fn is None:
        print("CAD ROUNDTRIP REFUSED: no round-trip check for family %r (available: %s)"
              % (a.family, sorted(adapters.ROUNDTRIP_CHECKS)), file=sys.stderr)
        return 2
    try:
        rep = fn(repo_root())
    except (limits_contract.ContractError, OSError, KeyError, TypeError, ValueError, IndexError) as exc:
        print("CAD ROUNDTRIP FAILED: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        return 1
    if a.out:
        atomic_write_bytes(pathlib.Path(a.out), dumps_json(rep))
    if a.json:
        print(json.dumps(rep, indent=1))
    else:
        print("contract %s version %s status %s sha256 %s  fit_status %s"
              % (rep["contract"]["path"], rep["contract"]["version"], rep["contract"]["status"],
                 rep["contract"]["sha256"][:12], rep["fit_status"]))
        for c in rep["checks"]:
            print("%-4s %-8s %-52s compared %-5d mismatches %-3d worst %s"
                  % ("--" if not c["compared"] else "ok" if not c["mismatches"] else "BAD", c["board"], c["id"], c["compared"], c["mismatches"],
                     c["worst"]))
        for m in rep["mismatches"]:
            print("MISMATCH [%s] %s" % (m.get("class", "?"), json.dumps(m, sort_keys=True)))
        for s in rep.get("skipped", []):
            print("skipped: %s %s %s: %s" % (s["board"], s["file"], s["ref"], s["why"]))
        if rep.get("by_class") is not None:
            print("by class:")
            for k, n in rep["by_class"].items():
                print("  %-17s %3d  %s" % (k, n, rep["class_meaning"][k]))
        for n in rep["notes"]:
            print("note: %s" % n)
        for n in rep["not_checked"]:
            print("not checked: %s" % n)
        for c in rep.get("checks_not_executed", []):
            print("not executed: %s (nothing to compare in this tree)" % c)
    print("ROUNDTRIP:" + json.dumps({"pass": rep["pass"], "checks": rep.get("checks_executed", len(rep["checks"])),
                                     "not_executed": len(rep.get("checks_not_executed", [])),
                                     "mismatches": len(rep["mismatches"]), "by_class": rep.get("by_class", {}),
                                     "skipped": len(rep.get("skipped", []))}))
    return 0 if rep["pass"] else 1


def cmd_diff(a):
    from . import limits_diff
    from .util import load_json
    d = limits_diff.diff(load_json(a.old), load_json(a.new))
    print(json.dumps(d, indent=1) if a.json else limits_diff.summary(d))
    if not a.json:
        for k, v in d["identity"].items():
            print("  identity.%s: %s -> %s" % (k, v["old"], v["new"]))
        for s, v in d["sections"].items():
            for row in v["changed"]:
                print("  %s.%s: %s -> %s" % (s, row["key"], row["old"], row["new"]))
            for key in v["added"]:
                print("  %s +%s" % (s, key))
            for key in v["removed"]:
                print("  %s -%s" % (s, key))
    return 0


def cmd_gate(a):
    from . import gates
    if a.action == "run":
        rec = gates.run_gate(a.design, a.gate, timeout=a.timeout)
        print(json.dumps({k: rec[k] for k in ("gate", "status", "reason", "exit_code", "gate_input_id")}, indent=1))
        return 0 if rec["status"] == "PASS" else 1
    e = gates.evaluate(a.design, a.gate)
    print(json.dumps(e, indent=1))
    return 0 if e["status"] == "PASS" else 1


def cmd_check(a):
    from . import checks
    return checks.main(a.gate, a.design, a.evidence_dir)


def cmd_review(a):
    """record: 0 = written and it evaluates to the decided disposition; 4 = written but STALE at birth
    (sources moved since the preview); 1 = refused (nothing written). --dry-run exits exactly as the write would
    (0 / 4 / 1) and writes nothing. show: 0 PASS, else 1."""
    from . import review
    if a.action == "show":
        e = review.show(a.design, a.review)
        print(json.dumps(e, indent=1))
        return 0 if e["status"] == "PASS" else 1
    missing = [f for f in ("decision", "by", "artifact") if not getattr(a, f)]
    if missing:
        print("REVIEW REFUSED: --%s required" % ", --".join(missing), file=sys.stderr)
        return 1
    try:
        rec, ev, path = review.record(a.design, a.review, a.decision, a.by, a.artifact, quote=a.quote,
                                      findings=a.finding, dry_run=a.dry_run)
    except review.ReviewError as exc:
        print("REVIEW REFUSED: %s" % exc, file=sys.stderr)
        return 1
    for line in review.summary_lines(rec, ev, path):
        print(line)
    if ev["status"] == "STALE":
        return 4
    return 0 if ev["status"] in ("PASS", "FAIL") else 1


def cmd_preview(a):
    """create: 0 = rendered, published and sealed (mode create); 1 = refused, nothing published. seal: 0 = sealed now
    (only with --after-creation) or already sealed with identical content; 1 = refused. verify: 0 = the folder equals
    its seal (and its hashes.json); 1 = not sealed / differs / integrity problem."""
    from . import preview
    from .util import to_rel
    try:
        if a.action == "create":
            render = list(a.render or [])
            if render[:1] == ["--"]:
                render = render[1:]
            rec, path, folder = preview.create(a.design, a.name, render, timeout=a.timeout, native=a.native)
            print("CREATED AND SEALED %s: %d files, seal_id %s, record %s (render exit %s; gate inputs unchanged "
                  "during the render)" % (rec["preview"], rec["file_count"], rec["seal_id"][:16], to_rel(path),
                                          rec["render"]["exit_code"]))
            return 0
        if a.action == "checkout":
            dest, pro = preview.checkout(a.design, a.folder, to=a.to)
            print("CHECKED OUT %s -> %s\nopen in KiCad: %s\n(a disposable copy: the sealed preview is never opened)"
                  % (a.folder, dest, pro))
            return 0
        if a.action == "seal":
            rec, path, created = preview.seal(a.design, a.folder, after_creation=a.after_creation)
            print("%s %s: %d files, seal_id %s, record %s" % ("SEALED" if created else "ALREADY SEALED (identical)",
                                                            rec["preview"], rec["file_count"], rec["seal_id"][:16],
                                                            to_rel(path)))
            return 0
        folder, _, _ = preview.verify_hashes(a.design, a.folder)
        _, rel, rec = preview.check(a.design, folder)
        print("OK %s equals its seal %s (%d files, sealed %s) and its hashes.json"
              % (rec["preview"], rel, rec["file_count"], rec.get("sealed_at")))
        return 0
    except preview.SealError as exc:
        print("PREVIEW %s REFUSED: %s" % (a.action.upper(), exc), file=sys.stderr)
        return 1


def cmd_tools(a):
    from . import hooks
    cfg = hooks.tool_config()
    print(json.dumps(cfg, indent=1))
    try:
        r = hooks.kicad_version()
        print("kicad-cli version: exit %s %s" % (r["exit_code"], r["stdout"].strip()))
        mism = hooks.verify_lock()
        print("toolchain.lock.json: %s" % ("consistent" if not mism else mism))
        if mism:
            return 1
    except hooks.ToolMissing as exc:
        print("kicad-cli: %s" % exc)
        return 3
    return 0


def cmd_step_cal(a):
    from . import step_cal
    th = [float(t) for t in a.thickness] if a.thickness else None
    if th is None:
        from .util import load_json, repo_root
        from .util import SYS_REL
        prof = {p["id"]: p for p in load_json(repo_root() / SYS_REL / "fab_rules/profiles.json")["profiles"]}
        th = prof["fab_4l_std_1oz_v1"]["thickness_set_mm"]
    rep = step_cal.calibrate(th)
    for r in rep["results"]:
        print("t %.2f: top %s bottom %s body %s residual %s %s" % (r["thickness_mm"], r.get("measured_step_z_of_board_top_mm"),
              r.get("measured_step_z_of_board_bottom_mm"), r["body_z"], r.get("residual_vs_nominal_mm"), r["problems"] or "OK"))
    print("report: %s (%s)" % (rep.get("report_path"), "PASS" if rep["pass"] else "FAIL"))
    return 0 if rep["pass"] else 1


def cmd_flow(a):
    from . import flow
    path = a.flow or str(pathlib.Path(__file__).resolve().parents[2] / a.design / "flow.json")
    rec = flow.run_flow(path, out=a.out, route=a.route)
    for s_ in rec["steps"]:
        print("  %-26s %s  %s" % (s_["id"], "PASS" if s_["pass"] else "FAIL",
                                  "" if s_["pass"] else str(s_.get("detail") or s_.get("missing_outputs") or s_.get("exit_code"))[:160]))
    print("flow %s: %s  record %s" % (rec["name"], "PASS" if rec["pass"] else "FAIL", rec["record"]))
    return 0 if rec["pass"] else 1


def cmd_parts_snapshot(a):
    from . import parts, provider
    try:
        print(parts.snapshot(a.design))
    except provider.ProviderError as exc:
        print("PARTS SNAPSHOT NOT TAKEN: %s" % exc, file=sys.stderr)
        return 2
    return 0


def cmd_lib_import(a):
    from . import libimport, provider
    try:
        m = libimport.import_parts(a.supplier_pn, fetch=not a.no_fetch)
    except provider.ProviderError as exc:
        print("LIB IMPORT NOT RUN: %s" % exc, file=sys.stderr)
        return 2
    bad = 0
    for c in a.supplier_pn:
        e = m["parts"][c]
        print("%-10s %-14s %-22s %-40s %s" % (c, e.get("status"), e.get("symbol"), e.get("footprint"),
                                             "; ".join(e.get("problems", []))[:200]))
        bad += e.get("status") != "VERIFIED"
    return 0 if not bad else 1


def main(argv=None):
    p = argparse.ArgumentParser(prog="pcbsys", description="Echoes PCB pipeline driver %s" % __version__)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("status", help="stages, gates, reviews and freshness")
    s.add_argument("design")
    s.set_defaults(fn=cmd_status)
    s = sub.add_parser("limits", help="export limits from the CAD layout module (read-only)")
    s.add_argument("--design", required=True)
    s.add_argument("--override", action="append", default=[], metavar="key=value")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=cmd_limits)
    s = sub.add_parser("limits-validate", help="validate a limits file (or a design's current.json)")
    s.add_argument("file", nargs="?")
    s.add_argument("--design")
    s.add_argument("--operational", action="store_true", help="require a fresh generated export")
    s.add_argument("--no-sources", action="store_true", help="skip V12 source hash comparison")
    s.set_defaults(fn=cmd_validate)
    s = sub.add_parser("cad-roundtrip", help="cross-check a CAD family's board-derived inputs against the limits "
                                             "mapped from its contract (offline; exit 1 on any mismatch)")
    s.add_argument("--family", required=True, help="CAD family name, e.g. icefinder")
    s.add_argument("--json", action="store_true", help="print the full report")
    s.add_argument("--out", help="also write the full report to this file")
    s.set_defaults(fn=cmd_cad_roundtrip)
    s = sub.add_parser("limits-diff", help="semantic diff of two limits files")
    s.add_argument("old")
    s.add_argument("new")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_diff)
    s = sub.add_parser("gate", help="run a gate with evidence capture, or show its status")
    s.add_argument("action", choices=["run", "show"])
    s.add_argument("gate")
    s.add_argument("--design", required=True)
    s.add_argument("--timeout", type=int, default=900)
    s.set_defaults(fn=cmd_gate)
    s = sub.add_parser("check", help="gate checker entry point (called by gate records)")
    s.add_argument("gate")
    s.add_argument("--design", required=True)
    s.add_argument("--evidence-dir")
    s.set_defaults(fn=cmd_check)
    s = sub.add_parser("review", help="record a reviewer's decision bound to a preview folder and gate inputs, "
                                      "or show a review's status")
    s.add_argument("action", choices=["record", "show"])
    s.add_argument("review", help="RG-intent | RG-schematic | RG-placement | RG-layout | RG-prefab")
    s.add_argument("--design", required=True)
    s.add_argument("--decision", choices=["approved", "changes"])
    s.add_argument("--by", help="who decided (the owner for RG-schematic/-placement/-layout/-prefab)")
    s.add_argument("--artifact", help="the preview folder that was reviewed (reports/previews/<stamp>)")
    s.add_argument("--quote", help="the reviewer's answer, word for word")
    s.add_argument("--finding", action="append", default=[], metavar="SEV:TEXT",
                   help="must|should|note:<text>; repeatable (approved + findings = PASS_WITH_NOTES)")
    s.add_argument("--dry-run", action="store_true",
                   help="verify and print the binding; write nothing; exit as the write would (4 = would be STALE)")
    s.set_defaults(fn=cmd_review)
    s = sub.add_parser("preview", help="create (render + seal in one step), seal or verify a review preview folder "
                                       "(write-once seal record under reports/seals/, indexed in run_state.json)")
    s.set_defaults(fn=cmd_preview)
    ps = s.add_subparsers(dest="action", required=True)
    x = ps.add_parser("create", help="snapshot the gate inputs, run the render command into a fresh folder, refuse if "
                                     "anything moved, publish to reports/previews/<name> and seal it (no window)")
    x.add_argument("--design", required=True)
    x.add_argument("--name", required=True, help="<stamp>_<review>, e.g. 20250924_rg_schematic_r7")
    x.add_argument("--timeout", type=int, default=1800)
    x.add_argument("--native", metavar="PROJECT_DIR",
                   help="design-relative KiCad project folder (e.g. 02_circuit): pcbsys copies it into {out}/native as "
                        "a self-contained project (used libraries + 3D models bundled, ${KIPRJMOD}/lib tables)")
    x.add_argument("render", nargs=argparse.REMAINDER,
                   help="-- <command ...>: writes the preview into {out} (also env PCBSYS_PREVIEW_OUT), incl. "
                        "evidence/inputs_identity.json")
    x = ps.add_parser("seal", help="seal a folder rendered elsewhere (a NEW seal needs --after-creation)")
    x.add_argument("folder", help="reports/previews/<stamp>_<review> folder")
    x.add_argument("--design", required=True)
    x.add_argument("--after-creation", action="store_true",
                   help="seal a folder that was rendered before this call: undeclared gate inputs are bound as of "
                        "sealing, not rendering (recorded as mode seal_after_creation)")
    x = ps.add_parser("checkout", help="copy a sealed preview's native/ to review_copies/<preview> for the KiCad GUI "
                                       "(never open the sealed copy)")
    x.add_argument("folder", help="reports/previews/<stamp>_<review> folder")
    x.add_argument("--design", required=True)
    x.add_argument("--to", help="target folder (default pcb/<design>/review_copies/<preview>)")
    x = ps.add_parser("verify", help="check a folder against its seal and its hashes.json")
    x.add_argument("folder", help="reports/previews/<stamp>_<review> folder")
    x.add_argument("--design", required=True)
    s = sub.add_parser("tools", help="show KiCad tool paths from INTERFACE.md and probe kicad-cli")
    s.set_defaults(fn=cmd_tools)
    s = sub.add_parser("flow", help="circuit -> schematic -> board flow on a design folder (writes only a run dir)")
    s.add_argument("--flow", help="flow file (default pcb/<design>/flow.json)")
    s.add_argument("--design")
    s.add_argument("--out")
    s.add_argument("--route", action="store_true", help="also DSN -> Freerouting -> SES -> routed DRC")
    s.set_defaults(fn=cmd_flow)
    s = sub.add_parser("parts-snapshot", help="read-only GET of your parts supplier's data for the BOM (fab_rules/parts_source.json) -> "
                                                  "reports/parts_evidence_<stamp>.json")
    s.add_argument("--design", required=True)
    s.set_defaults(fn=cmd_parts_snapshot)
    s = sub.add_parser("lib-import", help="optional: third-party converter import (one supplier ecosystem, configured in "
                                             "fab_rules/parts_source.json) + footprint/symbol/3D checks into "
                                             "system/libs/fab")
    s.add_argument("--supplier_pn", nargs="+", required=True)
    s.add_argument("--no-fetch", action="store_true", help="re-check already imported files only")
    s.set_defaults(fn=cmd_lib_import)
    s = sub.add_parser("step-cal", help="G0/D8 STEP board-top Z calibration (writes system/calibration/)")
    s.add_argument("--thickness", action="append")
    s.set_defaults(fn=cmd_step_cal)
    a = p.parse_args(argv)
    if a.cmd == "limits-validate" and not (a.file or a.design):
        p.error("limits-validate needs a file or --design")
    from .gates import GateSpecError
    try:
        return a.fn(a)
    except GateSpecError as exc:
        print("GATE SPEC REFUSED: %s" % exc, file=sys.stderr)
        return 1
