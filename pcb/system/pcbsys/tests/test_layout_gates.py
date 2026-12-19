"""G4 placement, G5 routed DRC, G9 routed connectivity (layout_gates.py) on the S0 demo flow's real boards.

Fixture: the routed demo flow run (conftest `demo_flow_routed`: CapabilityDemoPCB/flow.json --route) copied into a
sandbox design `TestBoard`: 02_circuit/build (SKiDL netlist, source manifest, flat schematic), 03_layout
(<D>.kicad_pcb = the placed board for G4 / the routed board for G5 / G9, its.kicad_pro, the rule file, placement.json)
and a generated 01_limits/current.json whose outline is the demo board (36 x 28 mm, KiCad origin 100/100). The demo is
a 2-layer 1.6 mm board, so the sandbox's profiles.json gains a test profile `test_demo_2l` whose rule file is the demo's
own rule set + the pcbsys canary sentinel. Each negative changes ONE thing and must end at the named finding.
"""

import copy
import json
import shutil

import pytest

from pcbsys import checks, drc_policy, gates, hooks, identity, layout_gates as LG, rules_check
from pcbsys import run_state as rs
from pcbsys.util import atomic_write_json, load_json, sha256_file

from conftest import DEMO, SYS_REL, SYSTEM

D = "TestBoard"
PROFILE = "test_demo_2l"
EDIT = SYSTEM / "pcbsys/tests/fixtures/board_edit.py"
OUTLINE = [[-18.0, -14.0], [18.0, -14.0], [18.0, 14.0], [-18.0, 14.0]]
CORNER_KEEPOUT = [[15.0, 10.0], [17.5, 10.0], [17.5, 13.5], [15.0, 13.5]]
ALL_FORBIDS = ["copper", "tracks", "vias", "pours", "components_top", "components_bottom"]


# ------------------------------------------------------------------------------------------------ fixture helpers

def limits_doc(sandbox, demo_doc, mutate=None):
    doc = copy.deepcopy(demo_doc)
    doc.update(artifact_kind="generated", design_id=D,
               describes={"claim": "parameters_only", "source_function": "test fixture derive_layout(check=True)"})
    doc["identity"].update(exporter={"path": SYS_REL + "/pcbsys/limits_export.py", "sha256": "0" * 64, "version": "t"},
                           pcb_side_inputs_sha256="0" * 64, exported_at="2026-09-24T10:00:00Z")
    cc = doc["cad_constraints"]
    cc["board"] = {"z_bottom": 2.0, "z_top": 3.6, "thickness_mm": 1.6, "thickness_options_mm": [1.6],
                   "layer_count": 2, "fabrication_profile_id": PROFILE}
    cc["outline"]["polygon"] = copy.deepcopy(OUTLINE)
    cc.update(cutouts=[], holes=[], anchors=[], overhang_allowances=[])
    cc["keepouts"] = [{"id": "corner", "polygon": copy.deepcopy(CORNER_KEEPOUT), "layers": ["F.Cu", "B.Cu"],
                       "forbids": list(ALL_FORBIDS), "reason": "test keep-out in a free corner"}]
    cc["height_envelopes"] = [
        {"id": "roof", "polygon": copy.deepcopy(OUTLINE), "side": "top", "z_limit_abs": 8.35,
         "available_height_mm": 4.75, "includes_clearance_mm": 0.25},
        {"id": "floor", "polygon": copy.deepcopy(OUTLINE), "side": "bottom", "z_limit_abs": 0.25,
         "available_height_mm": 1.75, "includes_clearance_mm": 0.25}]
    doc["transforms"]["calibration"] = {"status": "verified", "report_path": "calibration/test.json",
                                        "report_sha256": "0" * 64, "toolchain_lock_sha256": "0" * 64}
    doc["transforms"]["step"]["measured_step_z_of_board_top_mm"] = 1.55
    doc["pcb_choices"][0]["value"] = "both"                       # the demo has parts on both sides
    doc["proposed_cad_changes"][0]["status"] = "withdrawn"
    if mutate:
        mutate(doc)
    return identity.reidentify(doc, sha256_file(sandbox / SYS_REL / "schemas/limits.schema.json"))


def write_limits(sandbox, demo_doc, mutate=None):
    atomic_write_json(sandbox / "pcb" / D / "01_limits/current.json", limits_doc(sandbox, demo_doc, mutate))


def layout_design(sandbox, demo_doc, flow_out, routed=False):
    """TestBoard in the sandbox from the demo flow run; returns the design dir."""
    prof_p = sandbox / SYS_REL / "fab_rules/profiles.json"
    prof = load_json(prof_p)
    rule = rules_check.with_sentinel(DEMO / "src/demo.kicad_dru",
                                     sandbox / SYS_REL / ("fab_rules/%s.kicad_dru" % PROFILE))
    if PROFILE not in {p["id"] for p in prof["profiles"]}:
        prof["profiles"].append({"id": PROFILE, "vendor": "test", "layer_count": 2, "outer_copper_oz": 1,
                                 "thickness_set_mm": [1.6], "finish": "HASL",
                                 "rule_file": SYS_REL + "/fab_rules/%s.kicad_dru" % PROFILE})
        atomic_write_json(prof_p, prof)
    (sandbox / SYS_REL / "setup").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SYSTEM / "setup/INTERFACE.md", sandbox / SYS_REL / "setup/INTERFACE.md")
    d = sandbox / "pcb" / D
    b, lay = d / "02_circuit/build", d / "03_layout"
    for p in (b, lay, d / "00_intent"):
        p.mkdir(parents=True, exist_ok=True)
    (d / "00_intent/design_intent.md").write_text("# TestBoard\nLayout gate fixture.\n", encoding="utf-8")
    shutil.copyfile(flow_out / "source_manifest.json", b / "source_manifest.json")
    shutil.copyfile(flow_out / "demo.net", b / ("%s.net" % D))
    shutil.copyfile(flow_out / "demo.kicad_sch", b / ("%s.kicad_sch" % D))
    src = flow_out / "routed" if routed else flow_out
    shutil.copyfile(src / "demo.kicad_pcb", lay / ("%s.kicad_pcb" % D))
    shutil.copyfile(src / "demo.kicad_pro", lay / ("%s.kicad_pro" % D))
    shutil.copyfile(rule, lay / ("%s.kicad_dru" % D))
    shutil.copyfile(flow_out / "placement.json", lay / "placement.json")
    write_limits(sandbox, demo_doc)
    return d


def edit(board, cmd, *args, out=None):
    r = hooks.run_kicad([hooks.tool("kicad_python"), str(EDIT), cmd, str(board), str(out or board)] +
                        [str(a) for a in args], timeout=300)
    assert r.returncode == 0, r.stderr[-800:]


def result(capsys):
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1][len("GATE_RESULT:"):])


def findings(ev):
    return load_json(ev / "findings.json")


def codes(ev):
    return {f["code"] for f in findings(ev)["fails"]}


@pytest.fixture
def g4(sandbox_tools, sandbox, demo_doc, demo_flow_routed):
    return layout_design(sandbox, demo_doc, demo_flow_routed[0], routed=False)


@pytest.fixture
def routed(sandbox_tools, sandbox, demo_doc, demo_flow_routed):
    return layout_design(sandbox, demo_doc, demo_flow_routed[0], routed=True)


def board(d):
    return d / "03_layout" / ("%s.kicad_pcb" % D)


# ------------------------------------------------------------------------------------------------ pure-python units

def test_drc_policy(tmp_path):
    assert drc_policy.evaluate(None)["violations"] == []
    pro = tmp_path / "x.kicad_pro"

    def write(sev, exc=()):
        pro.write_text(json.dumps({"board": {"design_settings": {"rule_severities": sev,
                                                                   "drc_exclusions": list(exc)}}}), encoding="utf-8")
        return drc_policy.evaluate(pro)
    assert write(dict(drc_policy.KICAD9_DRC_DEFAULTS))["violations"] == []
    r = write({"silk_overlap": "error"})
    assert r["violations"] == [] and r["raised"] == {"silk_overlap": "error"}
    assert "courtyards_overlap lowered to ignore" in write({"courtyards_overlap": "ignore"})["violations"][0]
    assert "unknown to KiCad" in write({"made_up_rule": "error"})["violations"][0]
    assert "exclusion" in write({}, ["clearance|1|2"])["violations"][0]


def test_geometry_helpers():
    sq = [[0, 0], [10, 0], [10, 10], [0, 10]]
    assert LG.hausdorff(sq, sq) == 0
    assert abs(LG.hausdorff(sq, [[0, 0], [10.5, 0], [10.5, 10], [0, 10]]) - 0.5) < 1e-9
    assert LG.to_kicad([[1, 2]], [100, 100]) == [[101, 98]]
    c = LG.circle([0, 0], 1.0)
    assert all(abs(x) ** 2 + abs(y) ** 2 >= 1.0 - 1e-12 for x, y in c)          # circumscribed: contains the circle


@pytest.mark.parametrize("doc,expect", [
    ({"schema": "x", "groups": []}, "fail"),
    ({"schema": LG.CRITICAL_SCHEMA, "groups": []}, "fail"),                       # empty needs a none_reason
    ({"schema": LG.CRITICAL_SCHEMA, "groups": [], "none_reason": "no fast nets"}, "ok"),
    ({"schema": LG.CRITICAL_SCHEMA, "groups": [{"id": "sw", "kind": "switching_loop", "nets": ["SW"],
                                                  "reason": "boost"}]}, "block"),
    ({"schema": LG.CRITICAL_SCHEMA, "groups": [{"id": "u", "kind": "locked_route", "nets": ["A"],
                                                  "reason": "r"}]}, "fail"),         # missing class/width/no_vias
    ({"schema": LG.CRITICAL_SCHEMA, "groups": [{"id": "u", "kind": "locked_route", "nets": ["A"], "net_class": "X",
                                                  "track_width_mm": 0.2, "no_vias": True, "max_skew_mm": 1,
                                                  "reason": "r"}]}, "fail"),         # skew needs two nets
])
def test_critical_spec_parsing(tmp_path, doc, expect):
    p = tmp_path / "critical_nets.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    F = LG.Findings()
    LG._critical_spec({"critical": p}, F)
    assert {"fail": bool(F.fails), "block": bool(F.blockers) and not F.fails,
            "ok": not F.fails and not F.blockers}[expect], (F.fails, F.blockers)


def test_layout_gates_are_builtin_and_reserved(board_gates_json):
    for gid in ("G4", "G5", "G9"):
        assert gid in gates.BUILTIN and not gates.unimplemented(gid)
        assert gates.BUILTIN[gid]["command"][-3:] == [gid, "--design", "{design}"]
        assert gid in checks.CHECKS
    for gid in ("G6", "G7", "G10", "G11"):
        assert gates.unimplemented(gid) and gid not in checks.CHECKS
    ev = gates.evaluate(D, "G4")                                                  # no record yet: NOT_RUN, never
    assert ev["status"] == "NOT_RUN"                                              # "checker not implemented"
    board_gates_json.write_text(json.dumps({"gates": {"G4": {"command": ["{python}", "-c", "print(1)"]}}}),
                                encoding="utf-8")
    with pytest.raises(gates.GateSpecError, match="redefines built-in gate G4"):
        gates.specs(D)


@pytest.fixture
def board_gates_json(sandbox):
    d = sandbox / "pcb" / D
    d.mkdir(parents=True, exist_ok=True)
    return d / "gates.json"


# ------------------------------------------------------------------------------------------------ G4 (real KiCad)

def test_g4_pass_on_the_placed_demo_board(g4, tmp_path, capsys):
    code = checks.main("G4", D, str(tmp_path))
    res = result(capsys)
    assert code == checks.PASS, (res, findings(tmp_path))
    assert res["reason"].startswith("placement: 8 footprints == default netlist") and "NOT checked" in res["reason"]
    for f in ("kicad_tools.json", "drc_policy.json", "probe_request.json", "probe.json", "drc.json",
              "canary_drc.json", "guarded_drc.json", "findings.json"):
        assert (tmp_path / f).is_file(), f
    g = load_json(tmp_path / "guarded_drc.json")
    assert g["canary"]["sentinel_violations"] >= 1 and not g["problems"]
    assert load_json(tmp_path / "drc.json")["unconnected_items"]                 # pre-route: unrouted allowed
    assert findings(tmp_path)["not_checked"] == LG.NOT_CHECKED_G4


def test_g4_without_board_is_blocked_pre_board(g4, tmp_path, capsys):
    board(g4).unlink()
    assert checks.main("G4", D, str(tmp_path)) == checks.BLOCKED
    assert result(capsys)["scope"] == "pre_board"


def test_g4_missing_footprint_fails(g4, tmp_path):
    edit(board(g4), "remove_fp", "R3")
    assert checks.main("G4", D, str(tmp_path)) == checks.FAIL
    assert "footprint_missing" in codes(tmp_path)


def test_g4_courtyard_overlap_fails(g4, tmp_path):
    edit(board(g4), "move_fp", "C1", 98.6, 108.0)                               # onto R1 (KiCad 98, 108)
    assert checks.main("G4", D, str(tmp_path)) == checks.FAIL
    assert "drc_placement" in codes(tmp_path)
    assert "courtyards_overlap" in json.dumps(findings(tmp_path)["fails"])


def test_g4_part_inside_a_keepout_fails(g4, sandbox, demo_doc, tmp_path):
    write_limits(sandbox, demo_doc, lambda d: d["cad_constraints"]["keepouts"].append(
        {"id": "over_r1", "polygon": [[-3.0, -9.0], [-1.0, -9.0], [-1.0, -7.0], [-3.0, -7.0]], "layers": ["F.Cu"],
         "forbids": ["copper", "components_top"], "reason": "test"}))
    assert checks.main("G4", D, str(tmp_path)) == checks.FAIL
    ko = [f for f in findings(tmp_path)["fails"] if f["code"] == "keepout"]
    assert ko and "keepout:over_r1" in ko[0]["detail"] and "component_top R1" in ko[0]["detail"] \
        and "pad R1." in ko[0]["detail"]
    assert all("corner" not in f["detail"] for f in ko)                          # the free corner stays clear


def test_g4_hole_keepout_circle_is_checked(g4, sandbox, demo_doc, tmp_path):
    write_limits(sandbox, demo_doc, lambda d: d["cad_constraints"]["holes"].append(
        {"id": "SCREW_R1", "xy": [-2.0, -8.0], "drill_mm": 1.0, "keepout_dia_mm": 2.0, "kind": "clear",
         "plated": False}))
    assert checks.main("G4", D, str(tmp_path)) == checks.FAIL
    assert "hole:SCREW_R1" in json.dumps(findings(tmp_path)["fails"])


def test_g4_outline_mismatch_fails(g4, sandbox, demo_doc, tmp_path):
    def narrower(d):
        d["cad_constraints"]["outline"]["polygon"] = [[-17.5, -14.0], [18.0, -14.0], [18.0, 14.0], [-17.5, 14.0]]
        for e in d["cad_constraints"]["height_envelopes"]:
            e["polygon"] = copy.deepcopy(d["cad_constraints"]["outline"]["polygon"])
    write_limits(sandbox, demo_doc, narrower)
    assert checks.main("G4", D, str(tmp_path)) == checks.FAIL
    o = [f for f in findings(tmp_path)["fails"] if f["code"] == "outline"]
    assert o and "deviates 0.5000 mm" in o[0]["detail"]


def test_g4_cutout_absent_from_the_board_fails(g4, sandbox, demo_doc, tmp_path):
    write_limits(sandbox, demo_doc, lambda d: d["cad_constraints"]["cutouts"].append(
        {"id": "window", "polygon": [[14.0, -2.0], [16.0, -2.0], [16.0, 0.0], [14.0, 0.0]], "reason": "t",
         "derived_from": ["t"]}))
    assert checks.main("G4", D, str(tmp_path)) == checks.FAIL
    assert "limits cutout window not cut" in json.dumps(findings(tmp_path)["fails"])


def test_g4_drc_error_fails(g4, tmp_path):
    edit(board(g4), "add_track", "LED_A", "F.Cu", 110.0, 88.0, 114.0, 88.0, 0.1)   # 0.10 mm < the 0.15 rule
    assert checks.main("G4", D, str(tmp_path)) == checks.FAIL
    assert "drc_errors" in codes(tmp_path) and "track_width" in json.dumps(findings(tmp_path)["fails"])


def test_g4_tampered_rule_file_fails(g4, tmp_path):
    dru = g4 / "03_layout" / ("%s.kicad_dru" % D)
    dru.write_text(dru.read_text(encoding="utf-8") + "\n# edited locally\n", encoding="utf-8")
    assert checks.main("G4", D, str(tmp_path)) == checks.FAIL
    assert "not a byte copy" in json.dumps(findings(tmp_path)["fails"])


def test_g4_malformed_profile_rule_file_fails(g4, sandbox, tmp_path):
    rule = sandbox / SYS_REL / ("fab_rules/%s.kicad_dru" % PROFILE)
    bad = rule.read_text(encoding="utf-8").replace('(rule "fab2l clearance"', '(rule "fab2l clearance" (', 1)
    rule.write_text(bad, encoding="utf-8")
    shutil.copyfile(rule, g4 / "03_layout" / ("%s.kicad_dru" % D))               # a byte copy of a broken file
    assert checks.main("G4", D, str(tmp_path)) == checks.FAIL
    assert "rule file invalid" in json.dumps(findings(tmp_path)["fails"])


def test_g4_project_that_ignores_courtyards_fails(g4, tmp_path):
    pro = g4 / "03_layout" / ("%s.kicad_pro" % D)
    doc = load_json(pro)
    doc["board"]["design_settings"]["rule_severities"]["courtyards_overlap"] = "ignore"
    pro.write_text(json.dumps(doc), encoding="utf-8")
    assert checks.main("G4", D, str(tmp_path)) == checks.FAIL
    assert "drc_project_policy" in codes(tmp_path)


def test_g4_wrong_side_fails(g4, tmp_path):
    p = g4 / "03_layout/placement.json"
    doc = load_json(p)
    doc["parts"]["R2"]["cad"]["side"] = "top"                                    # R2 is placed on the bottom
    p.write_text(json.dumps(doc), encoding="utf-8")
    assert checks.main("G4", D, str(tmp_path)) == checks.FAIL
    assert "R2 is on the bottom, placement.json says top" in json.dumps(findings(tmp_path)["fails"])


def test_g4_assembly_side_top_fails_bottom_parts(g4, sandbox, demo_doc, tmp_path):
    write_limits(sandbox, demo_doc, lambda d: d["pcb_choices"][0].__setitem__("value", "top"))
    assert checks.main("G4", D, str(tmp_path)) == checks.FAIL
    assert "assembly_side = top" in json.dumps(findings(tmp_path)["fails"])


def test_g4_stale_fill_fails(g4, tmp_path):
    edit(board(g4), "add_zone", "GND", "B.Cu", 100.0, 88.0, 116.0, 98.0)        # never filled
    assert checks.main("G4", D, str(tmp_path)) == checks.FAIL
    assert "fill_stale" in codes(tmp_path)


@pytest.mark.parametrize("mut,needle", [
    (lambda d: d["proposed_cad_changes"][0].__setitem__("status", "proposed"), "k_request"),
    (lambda d: d["transforms"].__setitem__("calibration", {"status": "unverified", "report_path": None,
                                                           "report_sha256": None, "toolchain_lock_sha256": None}),
     "limits_V10"),
])
def test_g4_declared_blockers_block(g4, sandbox, demo_doc, tmp_path, capsys, mut, needle):
    write_limits(sandbox, demo_doc, mut)
    assert checks.main("G4", D, str(tmp_path)) == checks.BLOCKED
    assert needle in result(capsys)["reason"]


def _plan_only(d):
    """A contract-adapter export (limits_contract.py): identity block in describes, contract + schema as modules."""
    from pcbsys import limits_contract as LC
    fam = "cad/x/example_contract_v0"
    con, sch = fam + "/00_contract/c.json", fam + "/00_contract/c.schema.json"
    d["cad_family"] = fam
    d["identity"]["modules"] = sorted(d["identity"]["modules"] + [{"path": con, "sha256": "1" * 64},
                                                                  {"path": sch, "sha256": "2" * 64}],
                                      key=lambda m: m["path"])
    blk = {"adapter": LC.ADAPTER, "family": "example_contract_v0",
           "contract": {"path": con, "schema": "s/1", "version": "0.1", "status": "draft", "date": "2026-10-01",
                        "review_status": "t", "sha256": "1" * 64, "sha256_sidecar": fam + "/00_contract/c.sha256",
                        "schema_path": sch, "schema_sha256": "2" * 64},
           "plan": {"run_id": "p", "gates": "1/1", "ok": True}, "source_sha256": {}, "cad_reference": {},
           "fit_status": "plan_only", "fit_status_rule": "t", "unresolved_items": [], "unresolved_values": [],
           "checks": ["schema Draft 2020-12"], "transform": {}}
    d["describes"]["source_function"] = LC.source_function(blk)


def test_g4_plan_only_limits_are_evaluated_but_never_pass(g4, sandbox, demo_doc, tmp_path, capsys):
    """Contract limits with fit_status plan_only (draft contract): G4 still runs every geometry check (this board is
    clean), the record says plan_only, and the verdict is BLOCKED by V15, never PASS."""
    write_limits(sandbox, demo_doc, _plan_only)
    assert checks.main("G4", D, str(tmp_path)) == checks.BLOCKED
    res = result(capsys)
    assert res["limits_fit_status"] == "plan_only" and res["reason"].startswith("[limits fit_status plan_only]")
    assert "limits_V15" in res["reason"] and "checks clean" in res["reason"]
    assert findings(tmp_path)["limits_fit_status"] == "plan_only" and findings(tmp_path)["fails"] == []
    assert "limits_fit_status" in gates.RESULT_KEYS


def test_g4_open_intent_item_blocks(g4, tmp_path, capsys):
    (g4 / "00_intent/design_intent.md").write_text("<!-- pcbsys:item id=D9 status=open blocks=G4 -->\n",
                                                   encoding="utf-8")
    assert checks.main("G4", D, str(tmp_path)) == checks.BLOCKED
    assert "intent_open" in result(capsys)["reason"]


def test_g4_gate_run_records_evidence_and_goes_stale(g4, sandbox, sandbox_checkers):
    """Through `gate run` (isolated checker, boot.py): record + inputs.json with the pinned KiCad binaries as
    external inputs; a board edit stales it (gate show: recorded vs current gate_input_id)."""
    rec = gates.run_gate(D, "G4")
    assert rec["status"] == "PASS", rec["reason"]
    man = load_json(sandbox / rec["input_manifest"])
    assert {r["resolved_by"] for r in man["external_inputs"]} == {"kicad_tools"}
    paths = {r["path"] for r in man["inputs"]}
    assert "pcb/%s/03_layout/%s.kicad_pcb" % (D, D) in paths and \
        "pcb/%s/03_layout/placement.json" % D in paths
    names = {e["path"].rsplit("/", 1)[-1] for e in rec["evidence"]}
    assert {"probe.json", "drc.json", "findings.json", "stdout.txt"} <= names
    ev = gates.evaluate(D, "G4")
    assert ev["status"] == "PASS" and ev["current_gate_input_id"] == ev["gate_input_id"]
    edit(board(g4), "move_fp", "C2", 112.5, 106.0)
    ev = gates.evaluate(D, "G4")
    assert ev["status"] == "STALE" and "TestBoard.kicad_pcb" in ev["reason"]
    assert ev["current_gate_input_id"] != ev["gate_input_id"]
    assert {r["stage"]: r for r in gates.stage_table(D)}["S4"]["exits"] == {"G4": "STALE"}


# ------------------------------------------------------------------------------------------------ G5

def test_g5_pass_on_the_routed_demo_board(routed, tmp_path, capsys):
    code = checks.main("G5", D, str(tmp_path))
    res = result(capsys)
    assert code == checks.PASS, (res, findings(tmp_path))
    assert "0 unconnected" in res["reason"] and "canary fired" in res["reason"]


def test_g5_without_board_is_blocked(routed, tmp_path):
    board(routed).unlink()
    assert checks.main("G5", D, str(tmp_path)) == checks.BLOCKED


def test_g5_unconnected_net_fails(routed, tmp_path):
    edit(board(routed), "del_net", "LED_A")
    assert checks.main("G5", D, str(tmp_path)) == checks.FAIL
    assert "unconnected" in codes(tmp_path)


def test_g5_drc_error_fails(routed, tmp_path):
    edit(board(routed), "add_track", "LED_A", "F.Cu", 110.0, 88.0, 114.0, 88.0, 0.1)
    assert checks.main("G5", D, str(tmp_path)) == checks.FAIL
    assert "drc_errors" in codes(tmp_path)


def test_g5_tampered_rule_file_fails(routed, tmp_path):
    dru = routed / "03_layout" / ("%s.kicad_dru" % D)
    dru.write_text(dru.read_text(encoding="utf-8").replace("0.15mm", "0.05mm"), encoding="utf-8")
    assert checks.main("G5", D, str(tmp_path)) == checks.FAIL
    assert "not a byte copy" in json.dumps(findings(tmp_path)["fails"])


def test_g5_stale_fill_fails(routed, tmp_path):
    edit(board(routed), "add_zone", "GND", "B.Cu", 100.0, 88.0, 116.0, 98.0)
    assert checks.main("G5", D, str(tmp_path)) == checks.FAIL
    assert "fill_stale" in codes(tmp_path)


# ------------------------------------------------------------------------------------------------ G9

def critical(d, groups, none_reason=None):
    doc = {"schema": LG.CRITICAL_SCHEMA, "design": D, "groups": groups}
    if none_reason:
        doc["none_reason"] = none_reason
    (d / "03_layout/critical_nets.json").write_text(json.dumps(doc), encoding="utf-8")


CC1 = {"id": "cc1", "kind": "locked_route", "nets": ["CC1"], "net_class": "Default", "track_width_mm": 0.25,
       "no_vias": True, "max_length_mm": 40.0, "reason": "test: pre-routed and locked like a USB pair"}


@pytest.fixture
def locked(routed, demo_flow_routed):
    """Routed board whose CC1 is a locked straight pre-route, and the placed board it started from (same CC1)."""
    placed = routed / "03_layout/route" / ("%s.placed.kicad_pcb" % D)
    placed.parent.mkdir(parents=True, exist_ok=True)
    edit(demo_flow_routed[0] / "demo.kicad_pcb", "lock_route", "CC1", 0.25, out=placed)
    edit(board(routed), "lock_route", "CC1", 0.25)
    critical(routed, [dict(CC1)])
    return routed


def test_g9_pass_no_critical_nets(routed, tmp_path, capsys):
    critical(routed, [], none_reason="S0 demo: power-only USB-C, no fast or sensitive nets")
    code = checks.main("G9", D, str(tmp_path))
    res = result(capsys)
    assert code == checks.PASS, (res, findings(tmp_path))
    assert "8 parts" in res["reason"] and "none declared" in res["reason"]
    c = load_json(tmp_path / "connectivity.json")
    assert set(c["comparisons"]) == {"skidl_netlist", "schematic", "routed_board"} and c["pass"]


def test_g9_without_critical_declaration_is_blocked(routed, tmp_path, capsys):
    assert checks.main("G9", D, str(tmp_path)) == checks.BLOCKED
    assert "critical_nets_missing" in result(capsys)["reason"]


def test_g9_connectivity_break_fails(routed, tmp_path):
    critical(routed, [], none_reason="demo")
    r = hooks.run_kicad([hooks.tool("kicad_python"), str(SYSTEM / "pcbsys/kicad_scripts/board_io.py"), "break_conn",
                         str(board(routed)), str(board(routed)), "R1", "1", "/GND"])
    assert r.returncode == 0, r.stderr
    assert checks.main("G9", D, str(tmp_path)) == checks.FAIL
    assert "connectivity" in codes(tmp_path) and "R1.1" in (tmp_path / "connectivity.json").read_text()


def test_g9_unconnected_fails(routed, tmp_path):
    critical(routed, [], none_reason="demo")
    edit(board(routed), "del_net", "LED_A")
    assert checks.main("G9", D, str(tmp_path)) == checks.FAIL
    assert "unconnected" in codes(tmp_path)


def test_g9_locked_critical_route_passes(locked, tmp_path, capsys):
    code = checks.main("G9", D, str(tmp_path))
    assert code == checks.PASS, (result(capsys), findings(tmp_path))
    row = load_json(tmp_path / "critical_nets_check.json")[0]
    assert row["preroute_equal"] and row["vias"] == 0 and row["widths"] == [0.25] and row["unlocked"] == 0


@pytest.mark.parametrize("change,code_", [
    ("tamper", "critical_modified"),
    ("unlock", "critical_unlocked"),
    ("width", "critical_width"),
    ("class", "critical_class"),
    ("length", "critical_length"),
])
def test_g9_critical_route_negatives(locked, tmp_path, change, code_):
    if change == "tamper":
        edit(board(locked), "tamper", "CC1")
    elif change == "unlock":
        edit(board(locked), "set_lock", "CC1", "0")
    else:
        g = dict(CC1)
        g.update({"width": {"track_width_mm": 0.2}, "class": {"net_class": "USB"},
                  "length": {"max_length_mm": 1.0}}[change])
        critical(locked, [g])
    assert checks.main("G9", D, str(tmp_path)) == checks.FAIL
    assert code_ in codes(tmp_path), findings(tmp_path)


def test_g9_missing_preroute_board_is_blocked(locked, tmp_path, capsys):
    (locked / "03_layout/route" / ("%s.placed.kicad_pcb" % D)).unlink()
    assert checks.main("G9", D, str(tmp_path)) == checks.BLOCKED
    assert "preroute_missing" in result(capsys)["reason"]


def test_g9_unimplemented_critical_kind_is_blocked(routed, tmp_path, capsys):
    critical(routed, [{"id": "boost", "kind": "switching_loop", "nets": ["VBUS"], "reason": "t"}])
    assert checks.main("G9", D, str(tmp_path)) == checks.BLOCKED
    assert "critical_kind" in result(capsys)["reason"]


def test_g9_moved_footprint_after_preroute_fails(locked, tmp_path):
    edit(board(locked), "move_fp", "C2", 112.5, 106.0)
    assert checks.main("G9", D, str(tmp_path)) == checks.FAIL
    assert "poses_moved" in codes(tmp_path)
