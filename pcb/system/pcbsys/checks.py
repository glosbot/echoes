"""Gate checkers invoked by gate records: `python -m pcbsys check <G> --design <D>`.

Exit 0 = PASS, 1 = FAIL, 3 = BLOCKED, 4 = STALE. The last stdout line is `GATE_RESULT:{json}`.
Evidence files go to --evidence-dir (default: the current gate directory given by the driver).
"""

import json
import os
import pathlib
import tempfile

from . import connectivity, hooks, intent_check, parts, rules_check
from . import limits_validate
from .util import SYS_REL, load_json, pcb_root, repo_root, sha256_file, to_rel

PASS, FAIL, BLOCKED, STALE = 0, 1, 3, 4


def _emit(code, reason, **extra):
    print("GATE_RESULT:" + json.dumps(dict(extra, status={0: "PASS", 1: "FAIL", 3: "BLOCKED", 4: "STALE"}[code],
                                            reason=reason), sort_keys=True))
    return code


def check_g1(design, evidence_dir):
    res = limits_validate.validate_design_current(design)
    print(json.dumps(res.to_dict(), indent=1))
    intent = intent_check.check(pcb_root() / design / "00_intent")
    (evidence_dir / "intent_check.json").write_text(json.dumps(intent, indent=1), encoding="utf-8")
    print(json.dumps({k: intent[k] for k in ("files", "counts", "errors")}, indent=1))
    for i in intent["open"]:
        print("OPEN %s (%s) %s" % (i["id"], i["source"], i.get("text", "")[:140]))
    from .limits_contract import limits_fit_status
    fit = {"limits_fit_status": limits_fit_status(res.to_dict())}
    if not res.valid:
        return _emit(FAIL, "limits invalid: %d error(s), first: %s" % (len(res.errors), res.errors[0]["msg"][:200]),
                     **fit)
    if intent["errors"]:
        return _emit(FAIL, "malformed intent markers: %s" % intent["errors"][:3], **fit)
    if not intent["files"]:
        return _emit(BLOCKED, "no 00_intent/*.md", **fit)
    if intent["open"]:
        return _emit(FAIL, "limits valid; intent has %d open item(s): %s"
                     % (len(intent["open"]), [i["id"] for i in intent["open"]][:8]), **fit)
    return _emit(PASS, "limits valid and fresh (fit_status %s: G1 is not fit approval); intent complete (%d resolved, "
                 "%d physical pending)" % (fit["limits_fit_status"], intent["counts"]["resolved"],
                                          intent["counts"]["physical"]), **fit)


def check_g2(design, evidence_dir):
    res = parts.check(design)
    (evidence_dir / "parts_check.json").write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    for line in res["fail"]:
        print("FAIL " + line)
    for line in res["blocked"]:
        print("BLOCKED " + line)
    if res["fail"]:
        return _emit(FAIL, "%d parts problem(s): %s" % (len(res["fail"]), res["fail"][:3]))
    if res["blocked"]:
        return _emit(BLOCKED, "%d unresolved: %s" % (len(res["blocked"]), res["blocked"][:3]))
    if res["stale"]:
        return _emit(STALE, "parts snapshot %s is %s days old (> %d)" % (res["evidence"], res["evidence_age_days"],
                                                                        parts.RESEARCH_DAYS))
    return _emit(PASS, "%d BOM lines eligible (snapshot %s, %s days, research_fresh); extended lines %d"
                 % (len(res["lines"]), res["evidence"], res["evidence_age_days"], res["extended_lines"]))


def check_g0(design, evidence_dir):
    """Toolchain identity: lock vs runtime, demo evidence hash, open G0 items (never ignored)."""
    from .util import sha256_file
    lock = hooks.load_lock()
    if lock is None:
        return _emit(BLOCKED, "toolchain.lock.json missing")
    mism = hooks.verify_lock()
    ev = lock.get("demo_validated_by", {})
    evp = repo_root() / "pcb" / ev.get("evidence", "-")
    if not evp.is_file():
        mism.append("demo evidence missing: %s" % ev.get("evidence"))
    elif sha256_file(evp) != ev.get("evidence_sha256"):
        mism.append("demo evidence sha256 differs from lock")
    else:
        print("demo summary: %s" % json.loads(evp.read_text(encoding="utf-8")).get("summary"))
    for c in lock.get("g0_items_closed", []):
        e = c.get("evidence") or {}
        ep = repo_root() / "pcb" / e.get("path", "-")
        if not ep.is_file() or sha256_file(ep) != e.get("sha256"):
            mism.append("closed G0 item evidence missing/changed: %s" % e.get("path"))
    if mism:
        return _emit(FAIL, "toolchain lock mismatch: %s" % mism[:3])
    cap = g0_capabilities()
    print(json.dumps(cap, indent=1))
    missing_cap = [k for k, v in cap.items() if not v.get("ok")]
    if missing_cap:
        return _emit(BLOCKED, "pcbsys capability evidence missing or failed: %s" % missing_cap)
    open_items = lock.get("g0_items_open", [])
    print(json.dumps({"lock_mismatches": mism, "g0_items_open": open_items}, indent=1))
    if mism:
        return _emit(FAIL, "toolchain lock mismatch: %s" % mism[:3])
    if open_items:
        return _emit(BLOCKED, "lock/runtime/evidence consistent; %d G0 items open (first: %s)"
                     % (len(open_items), open_items[0][:120]))
    return _emit(PASS, "toolchain lock, runtime and demo evidence consistent")


G0_CAPABILITIES = {
    # name: (calibration report glob, extra predicate on the report)
    "step_z": ("*_step_z.json", lambda r: r.get("pass") is True),
    # The report's recorded `rule_file` path is history (an older engine location); what binds it to today's
    # profile is the CONTENT: its rule_file_sha256 must equal the sha256 of the rule file the profile names now.
    "rules_4l_canary": ("*_rules_fab_4l_std_1oz_v1.json",
                        lambda r: r.get("pass") is True and "canary" in r.get("cases", {})
                        and r.get("profile") == "fab_4l_std_1oz_v1"
                        and r.get("rule_file_sha256") == sha256_file(profile_rule_file("fab_4l_std_1oz_v1"))),
    "constrained_route_4l": ("*_constrained_route_4l.json",
                             lambda r: r.get("pass") is True and all(v.get("negative_ok") for k, v in r["runs"].items()
                                                                    if k != "positive")),
}


def profile_rule_file(pid):
    """Absolute path of the rule file fabrication profile `pid` names in the engine's profiles.json (raises if the
    profile or its rule_file is missing: a failure, never a pass)."""
    prof = {p["id"]: p for p in load_json(repo_root() / SYS_REL / "fab_rules/profiles.json")["profiles"]}
    return repo_root() / prof[pid]["rule_file"]


def g0_capabilities():
    """pcbsys-side G0 evidence (calibration reports). The newest report per capability must pass."""
    from .util import sha256_file as _sha
    out = {}
    cdir = repo_root() / SYS_REL / "calibration"
    for name, (pattern, pred) in G0_CAPABILITIES.items():
        reps = sorted(cdir.glob(pattern))
        if not reps:
            out[name] = {"ok": False, "reason": "no report"}
            continue
        r = load_json(reps[-1])
        try:
            ok = bool(pred(r))
        except Exception as exc:          # a malformed report is a failure, never a pass
            ok, r = False, {"error": str(exc)}
        out[name] = {"ok": ok, "report": to_rel(reps[-1]), "sha256": _sha(reps[-1])}
    return out


def _one(pattern):
    hits = sorted(repo_root().glob(pattern))
    return hits[0] if len(hits) == 1 else None


def _erc_summary(erc_json, instances):
    """Violations by severity and the number of sheet instances KiCad checked (root + every sub-sheet)."""
    rep = load_json(erc_json)
    viol = [(s.get("path"), v.get("severity"), v.get("type")) for s in rep.get("sheets", [])
            for v in s.get("violations", [])]
    return {"sheets_checked": len(rep.get("sheets", [])), "sheets_expected": 1 + len(instances),
            "violations": len(viol), "by_severity": {k: sum(1 for v in viol if v[1] == k) for k in {v[1] for v in viol}},
            "first": viol[:10], "kicad_version": rep.get("kicad_version")}


def _project_rules(pro):
    """ERC rule overrides and exclusions from the.kicad_pro (they change what ERC reports; listed, never hidden).
    `policy` (pcbsys.erc_policy): any rule lowered below KiCad's default that is not allowlisted with a reason."""
    from . import erc_policy
    if not pro.is_file():
        return {"project": None, "ignored_rules": [], "exclusions": 0, "policy": erc_policy.evaluate({})}
    erc = load_json(pro).get("erc")
    if erc is None:
        erc = {}
    if not isinstance(erc, dict):
        return {"project": pro.name, "ignored_rules": [], "exclusions": 0,
                "policy": {"violations": ["erc section is not an object: %r" % str(erc)[:80]], "allowlisted": {}}}
    sev = erc.get("rule_severities") or {}
    return {"project": pro.name, "ignored_rules": sorted(k for k, v in sev.items() if v == "ignore"),
            "rule_severities": sev, "exclusions": len(erc.get("erc_exclusions") or []),
            "pin_map": "KiCad default (absent)" if "pin_map" not in erc else erc["pin_map"],
            "policy": erc_policy.evaluate(sev, erc["pin_map"] if "pin_map" in erc else erc_policy.ABSENT, erc.keys())}


def check_g3(design, evidence_dir):
    """Source manifest == SKiDL netlist == KiCad's netlist of the (hierarchical) schematic [== pcbnew board];
    ERC clean on every sheet. Before placement (no 03_layout/<D>.kicad_pcb) the gate proves the schematic
    side only and says so: scope `pre_board`, board comparison NOT_RUN. Once the board exists the same gate
    compares it too (scope `full`); the board's appearance changes the input manifest, so a pre-board record
    turns STALE by itself and S5/S8 require scope `full` (gates.STAGES)."""
    from . import sch_tree
    d = pcb_root() / design
    src = d / sch_tree.SOURCE_MANIFEST
    net = d / sch_tree.design_rel(sch_tree.SKIDL_NET, design)
    roots = [d / sch_tree.design_rel(r, design) for r in sch_tree.ROOTS]
    present = [r for r in roots if r.is_file()]
    missing = [p.relative_to(d).as_posix() for p in (src, net) if not p.is_file()]
    if not present:
        missing.append(" or ".join(r.relative_to(d).as_posix() for r in roots))
    if missing:
        return _emit(BLOCKED, "G3 inputs missing: %s" % missing)
    if len(present) > 1:
        return _emit(FAIL, "two schematic roots, ambiguous: %s" % [r.relative_to(d).as_posix() for r in present])
    # the KiCad binaries (and, through kicad-cli, the stock library dirs) must be the lock's pinned install: an
    # override (PCBSYS_KICAD_CLI, tools.json, paths.json elsewhere) or an altered binary is not evidence (round-3 G3a)
    try:
        tools = [hooks.pinned_tool(k) for k in ("kicad_cli", "kicad_python")]
    except (hooks.ToolMissing, hooks.UnsafePath) as exc:
        return _emit(BLOCKED, "the pinned KiCad install cannot be verified: %s" % exc)
    (evidence_dir / "kicad_tools.json").write_text(json.dumps(tools, indent=1), encoding="utf-8")
    bad_tools = [p for t in tools for p in t["problems"]]
    if bad_tools:
        return _emit(BLOCKED, "KiCad tools are not the pinned install (toolchain.lock.json): %s" % bad_tools)
    sch = present[0]
    circuit = d / sch_tree.CIRCUIT
    declared_sheets = sorted(p for g in sch_tree.SHEET_GLOBS for p in circuit.parent.glob(g))
    tree = sch_tree.walk(sch, circuit, declared_sheets)
    req, opt = sch_tree.gate_patterns(design)
    unc = sch_tree.uncovered([circuit / f for f in tree["files"]], [repo_root() / p for p in req + opt])
    if unc:
        tree["problems"].append("hierarchy files outside the declared G3 inputs (not fingerprinted): %s"
                                % [to_rel(u) for u in unc])
    pro = sch.with_suffix(".kicad_pro")
    rules = _project_rules(pro)
    tree["project_rules"] = rules
    try:
        home = hooks.tool_config().get("kicad_config_home")
    except Exception:                                   # noqa: BLE001 - unreadable config: no global tables
        home = None
    try:
        stock_dirs = hooks.stock_dirs()                 # the same dirs kicad_env forces into the ERC run
    except hooks.ToolMissing as exc:
        return _emit(BLOCKED, "stock KiCad libraries cannot be pinned: %s" % exc)
    libs = sch_tree.libraries(sch, circuit, tree["files"], repo_root(), home, stock_dirs)
    tree["libraries"] = libs
    tree["stock_dirs"] = stock_dirs
    (evidence_dir / "sch_sheets.json").write_text(json.dumps(tree, indent=1), encoding="utf-8")
    print("schematic root %s: %d sheet instance(s), %d file(s); %d library file(s) fingerprinted, stock %s "
          "(%d stock file(s) hashed from the pinned install %s)"
          % (to_rel(sch), len(tree["instances"]), len(tree["files"]), len(libs["files"]), libs["stock"],
             len(libs["external"]), stock_dirs["KICAD9_SYMBOL_DIR"]))
    if tree["problems"]:
        for p in tree["problems"]:
            print("HIERARCHY " + p)
        return _emit(FAIL, "schematic hierarchy: %s" % tree["problems"][:3], scope=None)
    if libs["problems"]:
        for p in libs["problems"]:
            print("LIBRARY " + p)
        return _emit(FAIL, "schematic libraries: %s" % libs["problems"][:3], scope=None)
    if rules["exclusions"]:
        return _emit(FAIL, "%s carries %d ERC exclusion(s); G3 accepts none" % (rules["project"], rules["exclusions"]))
    if rules["policy"]["violations"]:
        return _emit(FAIL, "%s weakens ERC beyond the allowlist (pcbsys/erc_policy.py): %s"
                     % (rules["project"], rules["policy"]["violations"][:5]))
    pcb = d / sch_tree.design_rel(sch_tree.BOARD, design)
    board = pcb.is_file()
    scope = "full" if board else "pre_board"
    try:
        sch_net = evidence_dir / "sch.net"
        r = hooks.sch_export_netlist(sch, sch_net)
        if r["exit_code"] != 0:
            return _emit(FAIL, "kicad-cli sch export netlist exit %s: %s" % (r["exit_code"], r["stderr"][-300:]))
        cands = [("skidl_netlist", net), ("schematic", sch_net)]
        if board:
            bm = hooks.board_manifest(pcb, evidence_dir / "board_manifest.json")
            if bm["exit_code"] != 0:
                return _emit(FAIL, "board manifest failed: %s" % bm["stderr"][-300:])
            cands.append(("board", evidence_dir / "board_manifest.json"))
        erc = hooks.erc(sch, evidence_dir / "erc.json")
    except hooks.ToolMissing as exc:
        return _emit(BLOCKED, str(exc))
    res = connectivity.compare(("source", src), cands)
    res["scope"] = scope
    res["board_comparison"] = "COMPARED" if board else "NOT_RUN (no %s)" % pcb.relative_to(d).as_posix()
    (evidence_dir / "connectivity.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    for label, c in res["comparisons"].items():
        print("source vs %s: %s" % (label, "EQUAL" if c["equal"] else "%d DIFFERENCES" % len(c["differences"])))
        for e in c["differences"][:20]:
            print("   " + e)
    if not board:
        print("source vs board: NOT_RUN (pre-board G3; %s does not exist yet)" % pcb.relative_to(d).as_posix())
    if not res["pass"]:
        bad = [k for k, v in res["comparisons"].items() if not v["equal"]]
        return _emit(FAIL, "connectivity differs: %s" % (bad or "empty source"), scope=scope)
    if not (evidence_dir / "erc.json").is_file():
        return _emit(FAIL, "ERC wrote no report (exit %s)" % erc["exit_code"], scope=scope)
    es = _erc_summary(evidence_dir / "erc.json", tree["instances"])
    print("ERC: exit %s, %d violation(s) %s, %d/%d sheet instance(s) checked, ignored rules %s"
          % (erc["exit_code"], es["violations"], es["by_severity"], es["sheets_checked"], es["sheets_expected"],
             rules["ignored_rules"]))
    if erc["exit_code"] != 0 or es["violations"]:
        return _emit(FAIL, "ERC exit %s, %d violation(s) %s (erc.json)" % (erc["exit_code"], es["violations"],
                                                                         es["by_severity"]), scope=scope)
    if es["sheets_checked"] != es["sheets_expected"]:
        return _emit(FAIL, "ERC checked %d sheet instance(s), the hierarchy has %d"
                     % (es["sheets_checked"], es["sheets_expected"]), scope=scope)
    ign = (" (project lowers only allowlisted rules %s)" % sorted(rules["policy"]["allowlisted"])
           if rules["policy"]["allowlisted"] else "")
    if board:
        return _emit(PASS, "FULL: source == SKiDL netlist == schematic (%d sheets) == board over %d pins / %d parts; "
                     "ERC clean%s" % (es["sheets_checked"], res["pins_compared"], res["parts"], ign),
                     scope=scope, board_comparison="EQUAL")
    return _emit(PASS, "PARTIAL pre-board: source == SKiDL netlist == schematic (%d sheets) over %d pins / %d parts; "
                 "ERC clean%s; board comparison NOT_RUN (no 03_layout board yet) - full G3 required once it exists"
                 % (es["sheets_checked"], res["pins_compared"], res["parts"], ign),
                 scope=scope, board_comparison="NOT_RUN")


def _layout(fn, design, evidence_dir):
    """G4 / G5 / G9 (layout_gates.py): the checker returns (code, reason, extra); a missing tool is BLOCKED."""
    from . import layout_gates
    try:
        code, reason, extra = fn(design, evidence_dir)
    except (hooks.ToolMissing, hooks.UnsafePath) as exc:
        return _emit(BLOCKED, "tool unavailable: %s" % exc)
    return _emit(code, reason, **extra)


def check_g4(design, evidence_dir):
    """Placement vs the default netlist and the limits (outline, cutouts, keep-outs, hole keep-outs, overhang, sides,
    stackup, origin), fill current, courtyard / silk DRC and the guarded pre-route DRC (layout_gates.check_g4)."""
    from . import layout_gates
    return _layout(layout_gates.check_g4, design, evidence_dir)


def check_g5(design, evidence_dir):
    """Routed board: guarded DRC on the refilled copy with the fabrication profile's rules, 0 errors, 0 unconnected,
    fill current, project DRC severities policed (layout_gates.check_g5)."""
    from . import layout_gates
    return _layout(layout_gates.check_g5, design, evidence_dir)


def check_g9(design, evidence_dir):
    """Routed board netlist == SKiDL source == netlist == schematic, 0 unconnected, declared critical nets protected
    (layout_gates.check_g9)."""
    from . import layout_gates
    return _layout(layout_gates.check_g9, design, evidence_dir)


def check_g8(design, evidence_dir):
    """Electrical budget: reproduced from its declared generator, key rows recomputed, circuit binding, limits."""
    from . import budget
    code, reason, rep = budget.check(design, evidence_dir)
    for r in rep.get("rows", []):
        print("%-34s %-7s %s" % (r["id"], r["status"], str(r.get("detail", ""))[:200]))
    for n in rep.get("waiver_notes", []):
        print("WAIVER " + n)
    for i in rep.get("open_intent_items_blocking_G8", []):
        print("OPEN   %s (%s) blocks G8" % (i["id"], i["where"]))
    return _emit(code, reason, summary=rep.get("summary"))


CHECKS = {"G0": check_g0, "G1": check_g1, "G2": check_g2, "G3": check_g3, "G4": check_g4, "G5": check_g5,
          "G8": check_g8, "G9": check_g9}


def main(gate, design, evidence_dir=None):
    if gate not in CHECKS:
        return _emit(BLOCKED, "no checker implemented for %s" % gate)
    evidence_dir = evidence_dir or os.environ.get("PCBSYS_EVIDENCE_DIR")
    ev = pathlib.Path(evidence_dir) if evidence_dir else pathlib.Path(tempfile.mkdtemp(prefix="pcbsys_%s_" % gate))
    ev.mkdir(parents=True, exist_ok=True)
    return CHECKS[gate](design, ev)
