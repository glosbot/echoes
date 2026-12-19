"""Gate records with declared input fingerprints and captured evidence (SYSTEM_DESIGN 5, 6).

A gate spec declares: input globs (repo-relative, `{design}` placeholder), checker files, a
checker version, a config dict, prerequisite gates and the command. `gate_input_id` =
sha256(canonical manifest). Running a gate captures command, exit code, stdout/stderr files and
declared output hashes into `pcb/<design>/reports/gates/<stamp>_<gate>/` (write-once) and
indexes it in run_state.json.

Inputs outside the repo (the pinned KiCad install's stock libraries G3's ERC reads, and the KiCad binaries themselves,
lock-verified) are hashed by EXTERNAL resolvers into the manifest's `external_inputs` ({id, sha256}); a change
stales the gate like any input.
Round 4: every manifest also carries `package`, the sha256 of EVERY file of the running pcbsys package (all *.py incl.
cli.py / __main__.py / __init__.py / util.py, kicad_scripts/, step_scripts/, schemas/; not tests/ or caches), so a
checker-side file can no longer be "missing from the checker list" (round-3 atk_cli: a doctored then restored cli.py
left G8 PASS). A package change stales every gate (re-run); it never touches a review (review.py binds design
inputs only, SYSTEM_DESIGN 7).
A design-local `gates.json` may ADD gates. For a built-in gate it may only add inputs (`extra_inputs`,
`extra_optional_inputs`); any other key (a replaced command, checker, resolver or input list) is refused
(GateSpecError): a design never weakens a built-in gate (round-2 defect 9). Stage gate ids (`G<n>`) and review ids
(`RG-*`) are pcbsys's: a design may not define one that pcbsys has not implemented (G6, G7, G10, G11...;
round-3 defect 7: a one-liner "G4" printed PASS and S4 showed done); such a gate evaluates BLOCKED (checker not
implemented), whatever run_state says.

Active intent (E8-01): every design gate resolves `active_intent` (00_intent/active.json + the spec,
manifest and requirement files it names, nested folders included), so a requirement edit stales its evidence. A
`build_bound` gate (G2 G3 G4 G5 G8 G9) of a design that declares a target_revision is STALE while the BUILT revision
(read from the artifacts: root schematic title rev + build_info.json, never from active.json) differs from the target:
r7.3 evidence can never pass for r8.0.

Status evaluation (never optimistic):
  no index entry / record or evidence file missing or altered  -> NOT_RUN (reason given)
  declared inputs, checker, config or prerequisite records moved -> STALE
  a prerequisite currently not PASS                             -> STALE (recorded PASS) / as recorded
  otherwise the recorded PASS / FAIL / BLOCKED.
A stage is `done` only when its exits AND its prerequisites are PASS now (stage_table).
Exit codes: 0 PASS, 3 BLOCKED, 4 STALE, anything else FAIL.
"""

import glob
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

from . import __version__
from . import hooks
from . import run_state as rs
from . import sch_tree
from .util import (DEMO_REL, PKG_DIR, SYS_REL, check_relpath, dumps_json, load_json, now_iso, pcb_root,
                   repo_root, sha256_bytes, sha256_canonical, sha256_file, stamp, to_rel, write_once)

STATUSES = ("PASS", "FAIL", "BLOCKED", "NOT_RUN", "STALE", "UNKNOWN", "PENDING_PHYSICAL")
EXIT_BLOCKED = 3
EXIT_STALE = 4
SYS = SYS_REL                                     # pcb/system (derived from the package location)
PY = "{python}"
BOOT = "{boot}"                                   # pcbsys/boot.py, substituted at run time (manifest stays portable)
# Checkers run ISOLATED (SYSTEM_DESIGN 13a): `-I` = no script dir / cwd / PYTHON* env / user site on sys.path, so a
# stray module beside the package, in the cwd or on PYTHONPATH is never imported; boot.py loads the package by its
# own location. cwd = a fresh temp dir, no PYTHONPATH (run_gate).
CHECK = [PY, "-I", "-B", "-X", "utf8", BOOT, "check"]
# extra GATE_RESULT fields kept in the record and the index; limits_fit_status (G1/G4): plan_only |
# contract_published | not_declared - plan-only limits are never fit approval (limits_contract.py, V15)
RESULT_KEYS = ("scope", "board_comparison", "limits_fit_status")
FULL = ":full"                                    # "G3:full" = PASS with scope full (board compared)

# Built-in specs. Checkers not yet implemented are declared so their gates report BLOCKED
# (with the reason) instead of silently missing.
BUILTIN = {
    "G0": {
        "title": "toolchain identity + capability demo",
        "inputs": [SYS + "/toolchain.lock.json", SYS + "/setup/INTERFACE.md",
                   DEMO_REL + "/results/*/evidence.json", SYS + "/calibration/*.json",
                   SYS + "/fab_rules/profiles.json", SYS + "/fab_rules/*.kicad_dru"],
        "checker": [SYS + "/pcbsys/checks.py", SYS + "/pcbsys/hooks.py", SYS + "/pcbsys/step_cal.py",
                    SYS + "/pcbsys/rules_check.py"],
        "checker_version": "g0 0.2.0",
        "config": {},
        "prereqs": [],
        "command": CHECK + ["G0", "--design", "{design}"],
        "outputs": [],
    },
    "G1": {
        "title": "intent complete, limits exported and schema/rule valid",
        "inputs": ["pcb/{design}/00_intent/*.md", "pcb/{design}/01_limits/current.json",
                   SYS + "/schemas/limits.schema.json", SYS + "/fab_rules/profiles.json"],
        "checker": [SYS + "/pcbsys/checks.py", SYS + "/pcbsys/limits_validate.py", SYS + "/pcbsys/intent_check.py",
                    SYS + "/pcbsys/identity.py", SYS + "/pcbsys/util.py", SYS + "/pcbsys/limits_contract.py"],
        # limits_sources: the files current.json was exported from (identity.modules: the CAD layout modules or the
        # published contract + its schema; the pcb_side_inputs.json): editing one stales G1 like the export itself
        "resolved_inputs": ["active_intent", "limits_sources"],
        "checker_version": "g1 0.3.0",
        "config": {"operational": True},
        "prereqs": [],
        "command": CHECK + ["G1", "--design", "{design}"],
        "outputs": [],
    },
    "G2": {
        "title": "every final BOM line fab-assembly-eligible (captured, dated parts snapshot)",
        "inputs": ["pcb/{design}/02_circuit/build/source_manifest.json",
                   "pcb/{design}/04_checks/parts_policy.json",
                   "pcb/{design}/reports/parts_evidence_*.json",
                   SYS + "/fab_rules/parts_source.json"],
        "resolved_inputs": ["active_intent"],
        "build_bound": True,
        "checker": [SYS + "/pcbsys/checks.py", SYS + "/pcbsys/parts.py", SYS + "/pcbsys/provider.py"],
        "checker_version": "g2 0.1.0",
        "config": {"research_days": 30},
        "prereqs": [],
        "command": CHECK + ["G2", "--design", "{design}"],
        "outputs": [],
    },
    "G3": {
        "title": "connectivity: source manifest == SKiDL netlist == (hierarchical) schematic netlist [== board once "
                 "03_layout exists]; ERC clean on every sheet",
        # required: the SKiDL side; optional: whichever schematic root exists (+ sheets, project, libraries) and
        # the board. An optional file that appears or disappears changes gate_input_id (pre-board -> STALE).
        "inputs": sch_tree.gate_patterns("{design}")[0] + [SYS + "/setup/INTERFACE.md"],
        "optional_inputs": sch_tree.gate_patterns("{design}")[1],
        # the library files ERC resolves (project lib tables -> referenced.kicad_sym /.kicad_mod; global tables)
        "resolved_inputs": ["g3_libraries", "active_intent"],
        "build_bound": True,
        # the stock KiCad library files ERC resolves through ${KICAD9_*_DIR} (pinned install, outside the repo), and
        # the kicad-cli / KiCad python binaries themselves (must be the lock's pinned install: location + sha256)
        "external_inputs": ["g3_stock_libraries", "g3_kicad_tools"],
        "checker": [SYS + "/pcbsys/checks.py", SYS + "/pcbsys/hooks.py", SYS + "/pcbsys/connectivity.py",
                    SYS + "/pcbsys/sch_tree.py", SYS + "/pcbsys/erc_policy.py", SYS + "/pcbsys/kicad_scripts/board_io.py"],
        "checker_version": "g3 0.6.0",
        "config": {"pre_board": "schematic == source only, scope pre_board, board comparison NOT_RUN",
                   "erc_rules": "no rule below the KiCad 9 default unless allowlisted with a reason (erc_policy.py)",
                   "erc_pin_map": "no pin-conflict entry below the KiCad 9 default matrix (erc_policy.py)",
                   "stock_libraries": "KICAD9_SYMBOL_DIR / KICAD9_FOOTPRINT_DIR forced to the pinned install; used "
                                      "stock files hashed (external_inputs)",
                   "kicad_tools": "kicad-cli / KiCad python = the lock's pinned install (portable_paths location, "
                                  "lock sha256), else BLOCKED; their sha256 in external_inputs"},
        "prereqs": [],
        "command": CHECK + ["G3", "--design", "{design}"],
        "outputs": [],
    },
    "G8": {
        "title": "electrical budget reproduced from its declared generator; key rows recomputed; circuit binding; "
                 "limits (SYSTEM_DESIGN 9.1)",
        "inputs": ["pcb/{design}/04_checks/g8_limits.json",
                   "pcb/{design}/02_circuit/build/source_manifest.json",
                   "pcb/{design}/02_circuit/build/build_info.json",
                   "pcb/{design}/00_intent/*.md"],
        "optional_inputs": ["pcb/{design}/04_checks/g8_waivers.json",
                            "pcb/{design}/04_checks/g8_budget.json"],
        "resolved_inputs": ["g8_budget", "budget_generator", "g8_limit_sources", "active_intent"],
        "build_bound": True,
        "checker": [SYS + "/pcbsys/checks.py", SYS + "/pcbsys/budget.py",
                    SYS + "/pcbsys/g8_limits.py",
                    SYS + "/pcbsys/intent_check.py", SYS + "/pcbsys/hooks.py", SYS + "/pcbsys/util.py"],
        "checker_version": "g8 0.5.0",
        "config": {"budget": "04_checks/g8_budget.json names the budget (absent: 04_checks/electrical_budget.json); "
                             "its meta.schema picks the rows (r6 layout | echoes.pcb.electrical_budget_r7/1); "
                             "unknown -> BLOCKED",
                   "generator_python": "circuit_python (pinned, numpy)", "reproduce": "byte-identical",
                   "limits": "04_checks/g8_limits.json only (schema echoes.pcb.g8_limits 1.1.0: path required, one "
                             "quantity per quote, subject named, per-pack rating + capacity); never the budget",
                   "r09": "closed-world off_state_uA; other fields BLOCK unless the owner's outside_sum ruling"},
        "prereqs": [],
        "command": CHECK + ["G8", "--design", "{design}"],
        "outputs": [],
    },
    "G4": {
        "title": "placement: default netlist footprints placed once with their footprint ids; outline, cutouts, "
                 "keep-outs, hole keep-outs, overhang, sides, stackup vs the limits; fill current; courtyard/silk "
                 "0; guarded pre-route DRC 0 errors",
        "inputs": ["pcb/{design}/03_layout/{design}.kicad_pcb", "pcb/{design}/03_layout/{design}.kicad_dru",
                   "pcb/{design}/01_limits/current.json", "pcb/{design}/02_circuit/build/{design}.net",
                   "pcb/{design}/00_intent/*.md", SYS + "/schemas/limits.schema.json",
                   SYS + "/fab_rules/profiles.json", SYS + "/fab_rules/*.kicad_dru", SYS + "/setup/INTERFACE.md"],
        "optional_inputs": ["pcb/{design}/03_layout/{design}.kicad_pro",
                            "pcb/{design}/03_layout/placement.json"],
        "resolved_inputs": ["active_intent"],
        "build_bound": True,
        "external_inputs": ["kicad_tools"],
        "checker": [SYS + "/pcbsys/checks.py", SYS + "/pcbsys/layout_gates.py", SYS + "/pcbsys/drc_policy.py",
                    SYS + "/pcbsys/rules_check.py", SYS + "/pcbsys/limits_validate.py", SYS + "/pcbsys/connectivity.py",
                    SYS + "/pcbsys/intent_check.py", SYS + "/pcbsys/hooks.py", SYS + "/pcbsys/limits_contract.py",
                    SYS + "/pcbsys/kicad_scripts/board_probe.py", SYS + "/pcbsys/kicad_scripts/fixture4l.py"],
        "checker_version": "g4 0.2.0",
        "config": {"board": "03_layout/<D>.kicad_pcb missing -> BLOCKED (scope pre_board)",
                   "footprints": "every default-netlist ref exactly once with the netlist's footprint id; extra = FAIL "
                                 "unless board-only without nets; a courtyard on each part's side",
                   "outline": "one Edge.Cuts outline == limits outline (KiCad frame) within tessellation_chord_mm + "
                              "0.01 (Hausdorff); internal cutouts == limits cutouts",
                   "regions": "keep-outs per layer/forbids and hole keep-out circles (all copper, both sides): copper "
                              "margin board_outline_fab_mm, component margin + assembly_placement_mm",
                   "overhang": "courtyards inside the outline inset by assembly_placement_mm unless an allowance for "
                               "the part's role (placement.json) covers it, within max_beyond_outline_mm",
                   "sides": "placement.json side per ref; assembly_side for every part not excluded from the BOM",
                   "fill": "stored zone fill == refill, else FAIL; DRC on the refilled copy",
                   "drc": "rules_check.guarded_drc with the limits' fabrication profile; 0 error severity; "
                          "courtyards_overlap / malformed_courtyard / silk_over_copper / silk_overlap 0 at any "
                          "severity; unconnected allowed; project severities >= KiCad default, no exclusions",
                   "blockers": "open intent blocks=G4, limits V10 calibration, limits V15 fit_status plan_only, open "
                               "K-requests naming G4 -> BLOCKED",
                   "limits_fit_status": "recorded (plan_only | contract_published | not_declared) and prefixed to "
                                        "the reason of a contract export",
                   "not_checked": "anchors, height envelopes (G10), hole drill presence"},
        "prereqs": [],
        "command": CHECK + ["G4", "--design", "{design}"],
        "outputs": [],
    },
    "G5": {
        "title": "routed board DRC with the fabrication profile rules (guarded, refilled copy), 0 errors, "
                 "0 unconnected, fill current",
        "inputs": ["pcb/{design}/03_layout/{design}.kicad_pcb", "pcb/{design}/03_layout/{design}.kicad_dru",
                   "pcb/{design}/01_limits/current.json", "pcb/{design}/00_intent/*.md",
                   SYS + "/schemas/limits.schema.json", SYS + "/fab_rules/profiles.json",
                   SYS + "/fab_rules/*.kicad_dru", SYS + "/setup/INTERFACE.md"],
        "optional_inputs": ["pcb/{design}/03_layout/{design}.kicad_pro"],
        "resolved_inputs": ["active_intent"],
        "build_bound": True,
        "external_inputs": ["kicad_tools"],
        "checker": [SYS + "/pcbsys/checks.py", SYS + "/pcbsys/layout_gates.py", SYS + "/pcbsys/drc_policy.py",
                    SYS + "/pcbsys/rules_check.py", SYS + "/pcbsys/hooks.py",
                    SYS + "/pcbsys/kicad_scripts/board_probe.py", SYS + "/pcbsys/kicad_scripts/fixture4l.py"],
        "checker_version": "g5 0.2.0",
        "config": {"board": "03_layout/<D>.kicad_pcb (routed in place at S5)",
                   "drc": "rules_check.guarded_drc (parse, byte copy, canary) on the refilled copy; 0 error severity, "
                          "0 unconnected; project severities >= KiCad default, no exclusions",
                   "fill": "stored zone fill == refill, else FAIL",
                   "parity": "not run: G9 compares the routed board with source / netlist / schematic pin for pin",
                   "blockers": "open intent blocks=G5, limits blockers / open K-requests naming G5 -> BLOCKED"},
        "prereqs": [],
        "command": CHECK + ["G5", "--design", "{design}"],
        "outputs": [],
    },
    "G9": {
        "title": "routed connectivity: routed board == SKiDL source == SKiDL netlist == schematic pin for pin, "
                 "0 unconnected; declared critical nets locked, class width, no vias, length/skew, untouched",
        "inputs": sch_tree.gate_patterns("{design}")[0] + [
            "pcb/{design}/03_layout/{design}.kicad_pcb", "pcb/{design}/03_layout/critical_nets.json",
            "pcb/{design}/00_intent/*.md", SYS + "/setup/INTERFACE.md"],
        "optional_inputs": [p for p in sch_tree.gate_patterns("{design}")[1]
                            if p != "pcb/{design}/03_layout/{design}.kicad_pcb"]
        + ["pcb/{design}/03_layout/route/{design}.placed.kicad_pcb"],
        "resolved_inputs": ["g3_libraries", "active_intent"],
        "build_bound": True,
        "external_inputs": ["g3_stock_libraries", "kicad_tools"],
        "checker": [SYS + "/pcbsys/checks.py", SYS + "/pcbsys/layout_gates.py", SYS + "/pcbsys/connectivity.py",
                    SYS + "/pcbsys/sch_tree.py", SYS + "/pcbsys/intent_check.py", SYS + "/pcbsys/hooks.py",
                    SYS + "/pcbsys/kicad_scripts/board_probe.py", SYS + "/pcbsys/kicad_scripts/board_io.py"],
        "checker_version": "g9 0.1.0",
        "config": {"connectivity": "connectivity.compare(source manifest; SKiDL netlist, kicad-cli sch export "
                                   "netlist of the one schematic root, pcbnew manifest of 03_layout/<D>.kicad_pcb)",
                   "unconnected": "pcbnew connectivity of the routed board == 0",
                   "critical": "03_layout/critical_nets.json (echoes.pcb.critical_nets/1) required; locked_route "
                               "groups: net class, every item locked, widths == track_width_mm, no_vias, "
                               "max_length_mm / max_skew_mm, critical copper + footprint poses == "
                               "03_layout/route/<D>.placed.kicad_pcb (absent -> BLOCKED); other kinds BLOCKED",
                   "not_checked": "switching-loop geometry, antenna clearance, impedance"},
        "prereqs": [],
        "command": CHECK + ["G9", "--design", "{design}"],
        "outputs": [],
    },
}

# Stage table (SYSTEM_DESIGN 10): exits and prerequisites (gates/reviews). S3 may exit on a pre-board G3
# (schematic == source, board NOT_RUN); routing (S5) and the package (S8) need "G3:full" (board compared).
STAGES = [
    ("S0", ["G0"], []),
    ("S1", ["G1"], []),
    ("S2", [], []),
    ("S3", ["G2", "G3", "G8"], ["G0", "G1", "RG-intent"]),
    ("S4", ["G4"], ["G2", "G3", "G8", "RG-schematic"]),
    ("S5", ["G5", "G9"], ["G3" + FULL, "G4", "RG-placement"]),
    ("S6", ["G10"], ["G5", "G9"]),
    ("S7", ["G6", "G7"], ["G10", "RG-layout"]),
    ("S8", ["G11"], ["G0", "G1", "G2", "G3" + FULL, "G4", "G5", "G6", "G7", "G8", "G9", "G10",
                     "RG-intent", "RG-schematic", "RG-placement", "RG-layout"]),
    ("S9", ["RG-prefab"], ["G11"]),
]


class GateSpecError(RuntimeError):
    """A design-local gates.json that would replace or weaken a built-in gate spec (refused, never applied)."""


EXTENSION_KEYS = ("extra_inputs", "extra_optional_inputs")
RESERVED = re.compile(r"^(G\d+|RG-.*)$")          # pcbsys stage gates / reviews: never defined by a design


def unimplemented(gid):
    """True for a reserved stage gate id pcbsys has no checker for (G6, G7, G10, G11...; G4, G5, G9 are implemented)."""
    return bool(RESERVED.match(gid)) and not gid.startswith("RG-") and gid not in BUILTIN


def specs(design):
    """Built-in specs + the design's gates.json: new gate ids as written; for a built-in id only EXTENSION_KEYS
    (more fingerprinted inputs). Anything else for a built-in id, or any other reserved id (G<n> not implemented,
    RG-*), raises GateSpecError."""
    out = {k: dict(v) for k, v in BUILTIN.items()}
    extra = pcb_root() / design / "gates.json"
    if extra.is_file():
        doc = load_json(extra)
        gates_ = doc.get("gates", {}) if isinstance(doc, dict) else None
        if not isinstance(gates_, dict):
            raise GateSpecError("%s: `gates` must be an object" % to_rel(extra))
        for gid, spec in gates_.items():
            if gid not in BUILTIN and RESERVED.match(str(gid)):
                raise GateSpecError("%s defines %s: G<n> / RG-* ids are pcbsys stage gates and reviews (SYSTEM_DESIGN "
                                    "10); one pcbsys has not implemented reports BLOCKED and a design cannot supply "
                                    "its checker (name a design gate differently, e.g. D-<name>)" % (to_rel(extra), gid))
            if gid not in BUILTIN:
                out[gid] = spec
                continue
            bad = sorted(k for k in (spec if isinstance(spec, dict) else {"<not an object>": 1})
                         if k not in EXTENSION_KEYS)
            if bad:
                raise GateSpecError("%s redefines built-in gate %s (%s): a design may only add inputs to a built-in "
                                    "gate (%s), never replace its command, checker, resolvers or inputs"
                                    % (to_rel(extra), gid, bad, ", ".join(EXTENSION_KEYS)))
            for k, base in (("extra_inputs", "inputs"), ("extra_optional_inputs", "optional_inputs")):
                add = spec.get(k, [])
                if not (isinstance(add, list) and all(isinstance(x, str) and x for x in add)):
                    raise GateSpecError("%s: %s.%s must be a list of glob strings" % (to_rel(extra), gid, k))
                out[gid][base] = list(out[gid].get(base, [])) + [x for x in add if x not in out[gid].get(base, [])]
    return out


def _fmt(s, design):
    return s.replace("{design}", design)


def _hash_globs(patterns, design, root):
    rows, missing = [], []
    for pat in patterns:
        pat = _fmt(pat, design)
        hits = sorted(p for p in glob.glob(str(root / pat)) if os.path.isfile(p))
        if not hits:
            missing.append(pat)
        for h in hits:
            rows.append({"path": to_rel(h, root), "sha256": sha256_file(h)})
    rows.sort(key=lambda r: r["path"])
    return rows, missing


def _resolve_g8_budget(design, root):
    from . import budget
    return budget.resolve_budget(design, root)


def _resolve_budget_generator(design, root):
    from . import budget
    return budget.resolve_generator(design, root)


def _resolve_g8_limit_sources(design, root):
    from . import g8_limits
    return g8_limits.cited_paths(design, root)


def _resolve_g3_libraries(design, root):
    return sch_tree.library_inputs(design, root)


def _resolve_active_intent(design, root):
    """00_intent/active.json + the spec, change manifest and requirement files it binds (nested ones included, e.g.
    00_intent/r8/architecture.md, which the `00_intent/*.md` glob never saw). [] for a design without active.json."""
    from . import active_intent
    return active_intent.gate_inputs(design, root)


def _resolve_limits_sources(design, root):
    """The sources 01_limits/current.json names (identity.modules: CAD layout modules, or a contract family's
    published contract + its schema) and the design's pcb_side_inputs.json. [] when current.json is absent or not a
    readable object (G1 itself reports that); a malformed module list raises (-> missing input, never a silent pass)."""
    cur = pathlib.Path(root) / "pcb" / design / "01_limits" / "current.json"
    if not cur.is_file():
        return []
    try:
        doc = load_json(cur)
    except ValueError:
        return []
    if not isinstance(doc, dict) or not isinstance(doc.get("identity"), dict):
        return []
    mods = doc["identity"].get("modules")
    if not isinstance(mods, list) or not all(isinstance(m, dict) and isinstance(m.get("path"), str) for m in mods):
        raise ValueError("current.json identity.modules is not a list of {path}")
    psi = "pcb/%s/01_limits/pcb_side_inputs.json" % design
    return sorted({m["path"] for m in mods} | ({psi} if (pathlib.Path(root) / psi).is_file() else set()))


# Inputs whose path is named inside another declared input (the budget's generator, the files the G8 limits cite,
# the libraries the schematic's lib tables resolve to, the sources the limits were exported from).
RESOLVERS = {"g8_budget": _resolve_g8_budget, "budget_generator": _resolve_budget_generator, "g8_limit_sources": _resolve_g8_limit_sources,
             "g3_libraries": _resolve_g3_libraries, "active_intent": _resolve_active_intent,
             "limits_sources": _resolve_limits_sources}


def _external_g3_stock(design, root):
    return sch_tree.stock_inputs(design, root)


def _external_g3_kicad_tools(design, root):
    """The kicad-cli / KiCad python G3 runs: the lock's pinned install only (hooks.pinned_tool); a redirected or
    altered binary (PCBSYS_KICAD_CLI, tools.json, paths.json elsewhere) is an unresolvable input, never hashed in."""
    out = []
    for key in ("kicad_cli", "kicad_python"):
        ident = hooks.pinned_tool(key)
        if ident["problems"]:
            raise hooks.ToolMissing("; ".join(ident["problems"]))
        out.append({"id": "%s (pinned install, lock %s)" % (key, hooks.LOCK_TOOLS[key]), "sha256": ident["sha256"]})
    return out


# Inputs outside the repo: [{"id", "sha256"}] (the stock KiCad libraries the schematic uses; the KiCad binaries).
# `kicad_tools` = the same pinned-binary resolver for the layout gates (G4 / G5 / G9); G3 keeps its own name so its
# manifests (and gate_input_ids) do not move.
EXTERNAL = {"g3_stock_libraries": _external_g3_stock, "g3_kicad_tools": _external_g3_kicad_tools,
            "kicad_tools": _external_g3_kicad_tools}


def _external(names, design, root):
    rows, missing = [], []
    for name in names:
        fn = EXTERNAL.get(name)
        if fn is None:
            missing.append("external resolver %s: not implemented" % name)
            continue
        try:
            got = fn(design, root)
        except Exception as exc:                  # noqa: BLE001 - an unresolvable input is a missing input
            missing.append("external resolver %s: %s" % (name, exc))
            continue
        rows += [{"id": r["id"], "sha256": r["sha256"], "resolved_by": name} for r in got]
    return sorted(rows, key=lambda r: r["id"]), missing


def _resolved(names, design, root):
    rows, missing = [], []
    for name in names:
        fn = RESOLVERS.get(name)
        if fn is None:
            missing.append("resolver %s: not implemented" % name)
            continue
        try:
            rels = fn(design, root)
        except Exception as exc:                  # noqa: BLE001 - an unresolvable input is a missing input
            missing.append("resolver %s: %s" % (name, exc))
            continue
        for rel in rels:
            err = check_relpath(rel)
            if err:                               # resolvers return repo-relative paths; never resolve links here
                missing.append("%s (resolved by %s): %s" % (rel, name, err))
                continue
            p = root / rel
            if p.is_file():
                rows.append({"path": rel, "sha256": sha256_file(p), "resolved_by": name})
            else:
                missing.append("%s (resolved by %s)" % (rel, name))
    return rows, missing


PACKAGE_SKIP_DIRS = ("tests", "__pycache__", ".pytest_cache")


def package_rows():
    """Every file of the RUNNING pcbsys package (the code a gate's checker process imports: boot.py loads PKG_DIR):
    [{"path": "pcbsys/<rel>", "sha256"}], sorted. Not tests/ (never run by a gate) and no bytecode caches. A checker
    input of every gate, built-in or design-local (round 4)."""
    rows = []
    for p in sorted(PKG_DIR.rglob("*"), key=lambda q: q.relative_to(PKG_DIR).as_posix()):
        rel = p.relative_to(PKG_DIR)
        if not p.is_file() or rel.parts[0] in PACKAGE_SKIP_DIRS or "__pycache__" in rel.parts or p.suffix == ".pyc":
            continue
        rows.append({"path": "pcbsys/" + rel.as_posix(), "sha256": sha256_file(p)})
    return rows


def build_manifest(design, gid, spec, st, root=None):
    root = pathlib.Path(root or repo_root())
    inputs, missing = _hash_globs(spec["inputs"], design, root)
    extra = {}
    if spec.get("optional_inputs"):
        opt, absent = _hash_globs(spec["optional_inputs"], design, root)
        have = {r["path"] for r in inputs}
        inputs = sorted(inputs + [r for r in opt if r["path"] not in have], key=lambda r: r["path"])
        extra["optional_absent"] = absent
    if spec.get("resolved_inputs"):
        res, rmiss = _resolved(spec["resolved_inputs"], design, root)
        have = {r["path"] for r in inputs}
        inputs = sorted(inputs + [r for r in res if r["path"] not in have], key=lambda r: r["path"])
        missing = missing + rmiss
    if spec.get("external_inputs"):
        ext, emiss = _external(spec["external_inputs"], design, root)
        extra["external_inputs"] = ext
        missing = missing + emiss
    checker, cmiss = _hash_globs(spec["checker"], design, root)
    prereqs = []
    for p in spec.get("prereqs", []):
        ent = (st or {}).get("gates", {}).get(p) or (st or {}).get("reviews", {}).get(p) or {}
        prereqs.append({"id": p, "record": ent.get("record"), "record_sha256": ent.get("record_sha256"),
                        "gate_input_id": ent.get("gate_input_id")})
    manifest = {"gate": gid, "design": design, "inputs": inputs, "missing_inputs": missing,
                "checker": checker, "missing_checker": cmiss, "package": package_rows(),
                "checker_version": spec["checker_version"], "config": spec.get("config", {}),
                "command": [_fmt(c, design) for c in spec["command"]], "prereqs": prereqs}
    manifest.update(extra)
    return manifest, sha256_canonical(manifest)


def _gate_dir(design, gid, st_):
    return pcb_root() / design / "reports" / "gates" / ("%s_%s" % (st_, gid))


def run_gate(design, gid, python=None, timeout=900):
    root = repo_root()
    sp = specs(design)
    if gid not in sp:
        raise KeyError("no gate spec %s for %s" % (gid, design))
    spec = sp[gid]
    with rs.DesignLock(design, agent="pcbsys gate %s" % gid):
        st = rs.load(design, create=True)
        rs.reconcile_jobs(st)
        st["identity"] = rs.compute_identity(design)
        manifest, gin = build_manifest(design, gid, spec, st, root)
        gdir = _gate_dir(design, gid, stamp())
        while gdir.exists():
            time.sleep(1.0)
            gdir = _gate_dir(design, gid, stamp())
        gdir.mkdir(parents=True)
        write_once(gdir / "inputs.json", dumps_json(manifest))
        started = now_iso()
        reason, exit_code, evidence, result_extra = None, None, [], {}
        pre_bad = [p["id"] for p in manifest["prereqs"]
                   if evaluate(design, p["id"], st)["status"] != "PASS"]
        if manifest["missing_checker"]:
            status, reason = "BLOCKED", "checker files missing: %s" % manifest["missing_checker"]
        elif pre_bad:
            status, reason = "BLOCKED", "prerequisites not PASS: %s" % pre_bad
        else:
            try:
                driver = python or hooks.tool("pcbsys_python")
            except (hooks.ToolMissing, hooks.UnsafePath):
                driver = sys.executable
            cmd = [driver if c == PY else str(PKG_DIR / "boot.py") if c == BOOT else c for c in manifest["command"]]
            env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}     # isolated: -I ignores it anyway
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            env["PCBSYS_EVIDENCE_DIR"] = str(gdir)
            if os.environ.get("ECHOES_REPO_ROOT"):
                env["ECHOES_REPO_ROOT"] = os.environ["ECHOES_REPO_ROOT"]
            job = {"id": "%s_%s" % (gid, gdir.name), "kind": "gate", "cmd": cmd, "pid": None,
                   "started_at": started, "expected_s": timeout, "status": "running"}
            st["jobs"].append(job)
            rs.save(design, st)
            out_p, err_p = gdir / "stdout.txt", gdir / "stderr.txt"
            run_cwd = tempfile.mkdtemp(prefix="pcbsys_gate_")                  # never the engine root
            with open(out_p, "wb") as fo, open(err_p, "wb") as fe:
                proc = subprocess.Popen(cmd, cwd=run_cwd, stdout=fo, stderr=fe, env=env)
                job["pid"] = proc.pid
                rs.save(design, st)
                try:
                    exit_code = proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    exit_code = proc.wait()
                    reason = "timeout after %ss" % timeout
            shutil.rmtree(run_cwd, ignore_errors=True)                        # scratch cwd only, never evidence
            job["status"] = "done" if reason is None else "failed"
            job["finished_at"] = now_iso()
            job["exit_code"] = exit_code
            evidence = [{"path": to_rel(p, root), "sha256": sha256_file(p)} for p in sorted(gdir.rglob("*"))
                        if p.is_file() and p.name not in ("inputs.json", "record.json")]
            status = {0: "PASS", EXIT_BLOCKED: "BLOCKED", EXIT_STALE: "STALE"}.get(exit_code, "FAIL")
            if manifest["missing_inputs"] and status == "PASS":
                status, reason = "FAIL", "declared inputs missing: %s" % manifest["missing_inputs"]
            for line in (gdir / "stdout.txt").read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("GATE_RESULT:"):
                    try:
                        gr = json.loads(line[len("GATE_RESULT:"):])
                    except ValueError:
                        continue
                    reason = gr.get("reason") or reason
                    result_extra = {k: gr[k] for k in RESULT_KEYS if gr.get(k) is not None}
        outputs, _ = _hash_globs(spec.get("outputs", []), design, root)
        _, gin_after = build_manifest(design, gid, spec, st, root)
        if gin_after != gin:
            status, reason = "STALE", "declared inputs changed while the gate ran"
        record = {"kind": "gate_record", "gate": gid, "title": spec.get("title"), "design": design,
                  "pcbsys": __version__, "status": status, "reason": reason,
                  "gate_input_id": gin, "input_manifest": to_rel(gdir / "inputs.json", root),
                  "input_manifest_sha256": sha256_file(gdir / "inputs.json"),
                  "command": manifest["command"], "exit_code": exit_code,
                  "evidence": evidence, "outputs": outputs,
                  "run_input_id": st.get("run_input_id"),
                  "driver_python": cmd[0] if exit_code is not None else None,
                  "started_at": started, "finished_at": now_iso()}
        if spec.get("build_bound"):
            from . import active_intent
            record["revision"] = {k: v for k, v in active_intent.revision_state(root / "pcb" / design).items()
                                  if k in ("target", "built", "built_source")}
        record.update(result_extra)
        data = dumps_json(record)
        write_once(gdir / "record.json", data)
        st["gates"][gid] = dict({"status": status, "record": to_rel(gdir / "record.json", root),
                                 "record_sha256": sha256_bytes(data), "gate_input_id": gin,
                                 "input_manifest": record["input_manifest"], "reason": reason}, **result_extra)
        rs.save(design, st)
        return record


def _evidence_path(rel, st, design, root):
    """Resolve an explicitly declared project move without rewriting sealed evidence.

    Only a whole design prefix may move, and only into the currently requested design.
    Missing declarations never guess an alias. Hash verification still uses original bytes.
    """
    if check_relpath(rel):
        raise ValueError("invalid evidence path %r" % rel)
    migrations = (st or {}).get("evidence_path_migrations", [])
    if not isinstance(migrations, list):
        raise ValueError("evidence_path_migrations must be a list")
    for migration in migrations:
        if not isinstance(migration, dict):
            raise ValueError("invalid evidence path migration")
        old, new = migration.get("from"), migration.get("to")
        if (not isinstance(old, str) or check_relpath(old) or
                len(old.split("/")) != 2 or not old.startswith("pcb/") or
                old.split("/")[1].startswith(".") or new != "pcb/" + design):
            raise ValueError("evidence migration must map a design prefix into the current design")
        if rel.startswith(old + "/"):
            rel = new + rel[len(old):]
            break
    path = root / rel
    path.resolve().relative_to(root.resolve())
    return path


def evaluate(design, gid, st=None, _seen=None):
    """Current status of a gate or review, with reason. Never PASS without intact evidence."""
    root = repo_root()
    st = st if st is not None else rs.load(design)
    _seen = set(_seen or ())
    if gid in _seen:
        return {"id": gid, "status": "NOT_RUN", "reason": "prerequisite cycle"}
    _seen.add(gid)
    kind = "reviews" if gid.startswith("RG-") else "gates"
    if kind == "gates":
        specs(design)                             # a gates.json that weakens a built-in gate refuses (GateSpecError)
        if unimplemented(gid):                    # whatever run_state holds: no pcbsys checker, never PASS
            return {"id": gid, "status": "BLOCKED",
                    "reason": "checker for %s not implemented in pcbsys %s (a design cannot supply one)"
                              % (gid, __version__)}
    ent = (st or {}).get(kind, {}).get(gid)
    if not ent:
        return {"id": gid, "status": "NOT_RUN", "reason": "no record"}
    rec_rel = ent.get("record")
    if not rec_rel or not (root / rec_rel).is_file():
        return {"id": gid, "status": "NOT_RUN", "reason": "evidence missing: record %s" % rec_rel}
    data = (root / rec_rel).read_bytes()
    if ent.get("record_sha256") and sha256_bytes(data) != ent["record_sha256"]:
        return {"id": gid, "status": "NOT_RUN", "reason": "INTEGRITY: record differs from the indexed hash"}
    rec = json.loads(data.decode("utf-8"))
    try:
        for ev in rec.get("evidence", []):
            p = _evidence_path(ev["path"], st, design, root)
            if not p.is_file() or sha256_file(p) != ev["sha256"]:
                return {"id": gid, "status": "NOT_RUN", "reason": "evidence missing or altered: %s" % ev["path"]}
        mp = rec.get("input_manifest")
        manifest_path = _evidence_path(mp, st, design, root) if mp else None
        if mp and (not manifest_path.is_file() or sha256_file(manifest_path) != rec.get("input_manifest_sha256")):
            return {"id": gid, "status": "NOT_RUN", "reason": "input manifest missing or altered"}
    except ValueError as exc:
        return {"id": gid, "status": "NOT_RUN", "reason": "INTEGRITY: %s" % exc}
    if kind == "reviews" and "review_manifest" in rec:
        man = rec["review_manifest"]
        if sha256_canonical(man) != rec.get("gate_input_id") or man.get("reviewed_inputs") != rec.get("reviewed_inputs") \
                or ("late_gate_inputs" in man and man["late_gate_inputs"] != rec.get("gate_inputs_modified_after_preview")):
            return {"id": gid, "status": "NOT_RUN", "reason": "INTEGRITY: review manifest differs from its gate_input_id"}
    recorded = rec.get("status") if kind == "gates" else _review_status(rec)
    out = {"id": gid, "status": recorded, "reason": rec.get("reason"), "record": rec_rel,
           "gate_input_id": rec.get("gate_input_id")}
    for k in RESULT_KEYS:
        if rec.get(k) is not None:
            out[k] = rec[k]
    if rec.get("design", design) != design:
        out.update(status="STALE", reason="record belongs to previous design %s; fresh %s evidence is required"
                   % (rec["design"], design))
        return out
    if kind == "reviews":
        out["reason"] = rec.get("reason") or "%s by %s (%s)" % (rec.get("decision") or rec.get("disposition"),
                                                               (rec.get("reviewer") or {}).get("name")
                                                               if isinstance(rec.get("reviewer"), dict)
                                                               else rec.get("reviewer"), rec.get("recorded_at"))
    if kind == "gates":
        spec = specs(design).get(gid)
        if spec is None:
            out.update(status="STALE", reason="gate spec no longer declared")
            return out
        _, cur = build_manifest(design, gid, spec, st, root)
        out["current_gate_input_id"] = cur
        if cur != rec.get("gate_input_id"):
            old = load_json(manifest_path) if mp else {}
            new, _ = build_manifest(design, gid, spec, st, root)
            out.update(status="STALE", reason="inputs changed: %s" % _manifest_delta(old, new))
            return out
        why = _not_target_build(design, spec, root)
        if why:
            out.update(status="STALE", reason=why)
            return out
        prereqs = spec.get("prereqs", [])
    else:
        changed = review_changed_inputs(rec, root)
        if changed:
            out.update(status="STALE", reason="reviewed inputs changed: %s" % changed)
            return out
        late = review_late_inputs(rec)
        if late:
            out.update(status="STALE", reason="gate inputs modified after the preview (the reviewer never saw these "
                                              "versions): %s" % late)
            return out
        from . import review as review_mod        # lazy: review imports gates
        new = review_mod.new_gate_inputs(design, rec, st, root)
        if new:
            out.update(status="STALE", reason="gate inputs added since the review (never bound, the reviewer never "
                                              "saw them): %s" % new)
            return out
        prereqs = []
    bad = [(p, evaluate(design, p, st, _seen)["status"]) for p in prereqs]
    bad = [b for b in bad if b[1] != "PASS"]
    if bad and out["status"] == "PASS":
        out.update(status="STALE", reason="depends on non-PASS prerequisites %s" % bad)
    return out


def _not_target_build(design, spec, root):
    """Reason a build_bound gate's evidence is not evidence for the design's declared target, else None."""
    if not spec.get("build_bound"):
        return None
    from . import active_intent
    rv = active_intent.revision_state(pathlib.Path(root) / "pcb" / design)
    if rv["error"]:
        return "active intent invalid: %s" % rv["error"]
    if rv["target"] is None or rv["same"]:
        return None
    return ("evidence is for the built %s (%s), not the target %s (%s): not %s evidence"
            % (rv["built"] or "revision unknown", rv["built_source"], rv["target"], rv["target_source"], rv["target"]))


def review_changed_inputs(rec, root=None):
    """Reviewed inputs whose live file is missing or differs from the bound sha256 (-> the review is STALE)."""
    root = pathlib.Path(root or repo_root())
    return [i["path"] for i in rec.get("reviewed_inputs", [])
            if not (root / i["path"]).is_file() or sha256_file(root / i["path"]) != i["sha256"]]


def review_late_inputs(rec):
    """Gate inputs the preview did not declare that were modified after it was generated: the review bound their
    live content, which the reviewer never saw -> STALE at birth, permanently (a new preview is needed)."""
    return list(rec.get("gate_inputs_modified_after_preview") or [])


def review_status(rec):
    return _review_status(rec)


def _review_status(rec):
    d = rec.get("disposition")
    musts = [f for f in rec.get("findings", []) if f.get("severity") == "must" and not f.get("resolved")]
    if d == "PASS" or (d == "PASS_WITH_NOTES" and not musts):
        return "PASS"
    if d in ("PASS_WITH_NOTES", "FAIL"):
        return "FAIL"
    return "NOT_RUN"


def _manifest_delta(old, new):
    def idx(rows):
        return {r.get("path") or r.get("id"): r["sha256"] for r in rows}
    out = []
    for sec in ("inputs", "checker", "package", "external_inputs"):
        if sec == "package" and sec not in old:
            out.append("package (recorded by a pcbsys that did not fingerprint its whole package)")
            continue
        o, n = idx(old.get(sec, [])), idx(new.get(sec, []))
        d = ["%s +%s" % (sec, p) for p in sorted(set(n) - set(o))]
        d += ["%s -%s" % (sec, p) for p in sorted(set(o) - set(n))]
        d += ["%s ~%s" % (sec, p) for p in sorted(set(o) & set(n)) if o[p] != n[p]]
        out += d if sec != "package" or len(d) <= 6 else d[:6] + ["package: %d more" % (len(d) - 6)]
    for k in ("checker_version", "config", "command", "prereqs", "missing_inputs", "optional_absent"):
        if old.get(k) != new.get(k):
            out.append(k)
    return out or ["manifest"]


def prereq_status(design, g, st=None):
    """Current status of a stage prerequisite: a gate, a review, or `G3:full` (PASS only with scope full)."""
    st = st if st is not None else rs.load(design)
    if g.endswith(FULL):
        e = evaluate(design, g[:-len(FULL)], st)
        return e["status"] if e["status"] != "PASS" else (
            "PASS" if e.get("scope") == "full" else "PARTIAL(%s)" % e.get("scope"))
    return evaluate(design, g, st)["status"]


def stage_table(design, st=None):
    st = st if st is not None else rs.load(design)
    cache = {}

    def s(g):
        if g not in cache:
            cache[g] = prereq_status(design, g, st)
        return cache[g]
    rows = []
    for sid, exits, pre in STAGES:
        pre_bad = [p for p in pre if s(p) != "PASS"]
        exit_st = {g: s(g) for g in exits}
        exits_pass = bool(exits) and all(v == "PASS" for v in exit_st.values())
        if exits_pass and not pre_bad:            # done = exits AND prerequisites PASS now (round-3 defect 7)
            state = "done"
        elif pre_bad:
            state = "%swaiting on %s" % ("NOT done (exits PASS, prerequisites not): " if exits_pass else "",
                                         ", ".join(pre_bad))
        else:
            state = "ready"
        rows.append({"stage": sid, "state": state, "exits": exit_st})
    return rows
