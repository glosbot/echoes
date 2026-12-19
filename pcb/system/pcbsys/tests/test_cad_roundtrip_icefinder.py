"""Return path of the CAD <-> PCB round trip (pcbsys/adapters/icefinder_roundtrip.py, `pcbsys cad-roundtrip`).

The board-derived inputs the CAD family reads (`families/icefinder/00_contract/inputs/*.json`) are compared with the
limits mapped from the published contract. Offline: no KiCad, no Fusion, no git.

Three kinds of tests:
- on the REAL tree, the checks that must agree DO agree (frames, units, coordinates, holes, Z, LEDs, stack axes);
- on the REAL tree, the rows that remain open are pinned one by one in KNOWN_OPEN. Since contract 0.4 they are only
  owner decisions (a rule only the owner settles) or open engineering rows naming the missing datum, listed in
  `pcb/docs/cad-pcb-round-trip.md`; the cross-check reports them and exits 1. A new row, or one that disappears,
  fails this test, so the table cannot drift silently;
- on a sandbox copy or with synthetic parts, deliberately broken data is detected by the check that owns it (every
  check that replaced a 0.3 mismatch row has its negative test here).
"""

import copy
import hashlib
import json
import math
import pathlib
import re
import shutil

import pytest

from pcbsys.adapters import icefinder_roundtrip as RT

from conftest import REPO
from test_limits_icefinder import BRAIN, CON, FAM, LIGHT, SIDE, make_repo, publish, real_contract

INP = FAM + "/00_contract/inputs"

# Checks that hold on the real tree: any mismatch here is a regression of the data or of the adapter.
MUST_AGREE = (
    "units", "inputs_sha256", "inputs_bound", "placement_canonical", "generator_sha256", "bank_reserves:", "zone_evidence",
    "mic_port:",
    "frame_statement:", "drawer_frame:",
    "courtyard_frame:", "outline:", "outline_simplification:", "holes:", "z:", "outline_source:", "z_range:", "kicad_xy:",
    "anchor_position:", "anchor_rotation:", "design_id:", "leds", "stack_alignment", "stack_gap", "cable_sweep:",
    "body_exceptions:", "inside_outline:", "keepouts:",
)


# (board, check, item) -> class of every row the cross-check finds on the real tree today. NOT accepted, NOT waived:
# owner_decision rows wait for the owner, open_engineering rows name the datum that is missing.
def _rows(cls, board, check, items):
    return {(board, check, i): cls for i in items}


KNOWN_OPEN = {
    ("light", "heights:light_placement.json", "U105"): "owner_decision",             # mic pocket 10.01 vs mic 10.19
    ("light", "anchor_orientation:light_placement.json", "CONN_J102"): "open_engineering",   # J4 / J102 pin data
    ("stack", "mating:U1", "U1"): "open_engineering",                                # receptacle position on U1
    ("stack", "mating:J101", "J101"): "open_engineering",                            # plug orientation at J101
    ("stack", "cable_rules:CABLE_WIFI", "CABLE_WIFI"): "open_engineering",           # bend radius
    ("stack", "cable_rules:CABLE_GNSS", "CABLE_GNSS"): "open_engineering",           # bend radius / 3 mm straight exit
}
KNOWN_OPEN.update(_rows("owner_decision", "brain", "heights:brain_placed.json", ("C7", "Q4", "U3", "U9")))
# faces with no published receiving geometry: one row per zone, listing every populated part on it
KNOWN_OPEN.update(_rows("open_engineering", "brain", "unresolved_heights:brain_placed.json",
                        ("BRAIN_BOTTOM_UNPUBLISHED", "BRAIN_TOP_UNPUBLISHED")))
KNOWN_OPEN.update(_rows("open_engineering", "light", "unresolved_heights:light_placement.json", ("LIGHT_BOTTOM_UNPUBLISHED",)))
KNOWN_OPEN.update(_rows("owner_decision", "light", "bank_rule:BANK", ("C183", "C184")))
BY_CLASS = {"stale_source": 0, "mapping": 0, "representation": 0, "owner_decision": 7, "open_engineering": 8}  # 15
UNRESOLVED_PARTS = {
    "BRAIN_BOTTOM_UNPUBLISHED": ["C1", "C17", "C2", "C22", "C25", "C26", "C3", "R17", "R18", "R24", "R25", "R3", "R5",
                                 "R7", "R9", "SW2", "SW3", "U8"],
    "BRAIN_TOP_UNPUBLISHED": ["C23", "C6", "C7", "C8", "D1", "Q5", "Q7", "R11", "R23", "U10", "U3"],
    "LIGHT_BOTTOM_UNPUBLISHED": ["C183", "C196", "C197", "C198", "U103"]}
DNP = {("brain", "C12"), ("brain", "C13"), ("brain", "C18"), ("brain", "U6"),
       ("light", "C184"), ("light", "C192"), ("light", "C193")}


@pytest.fixture(scope="module")
def real():
    return RT.check(REPO)


def _keys(rep):
    return {(m["board"], m["check"], m["item"]) for m in rep["mismatches"]}


def _of(rep, check, item=None):
    return [m for m in rep["mismatches"] if m["check"].startswith(check) and (item is None or m["item"] == item)]


# ----------------------------------------------------------------------------- the real tree

def test_report_shape_and_contract_binding(real):
    assert real["kind"] == "cad_pcb_roundtrip" and real["family"] == FAM
    assert real["designs"] == {"brain": BRAIN, "light": LIGHT}
    sha = hashlib.sha256((REPO / CON).read_bytes()).hexdigest()
    assert real["contract"]["sha256"] == sha == (REPO / SIDE).read_text(encoding="utf-8").split()[0]
    assert real["fit_status"] == "plan_only" and real["contract"]["status"] == "draft"
    assert real["not_checked"] and all(isinstance(c["compared"], int) for c in real["checks"])
    assert real["pass"] is (not real["mismatches"])


def test_every_check_compared_something(real):
    empty = [c["id"] for c in real["checks"] if c["compared"] == 0 and c["id"] != "exported_limits"]
    assert not empty, empty


def test_frames_units_and_coordinates_agree(real):
    for c in real["checks"]:
        if c["id"].startswith(MUST_AGREE):
            assert c["mismatches"] == 0, (c["id"], _of(real, c["id"]))
    worst = {c["id"]: c["worst"] for c in real["checks"]}
    assert worst["drawer_frame:brain_placed.json parts"] < 1e-3          # (d, t) -> (x, y), 72 parts
    assert worst["drawer_frame:light_placement.json parts"] < 1e-3      # 189 parts
    assert worst["kicad_xy:brain_placed.json"] < 1e-3                    # x_k = x + 100, y_k = 100 - y
    assert worst["outline:brain_outline.json vertices_xy"] < 0.006      # 0.005 simplification of the input outline
    n = {c["id"]: c["compared"] for c in real["checks"]}
    assert n["leds"] == 156 and n["stack_alignment"] == 4 and n["inputs_sha256"] >= 14


def test_open_mismatches_are_exactly_the_known_ones(real):
    got = _keys(real)
    assert got - set(KNOWN_OPEN) == set(), "NEW CAD <-> PCB mismatches: %s" % sorted(got - set(KNOWN_OPEN))
    assert set(KNOWN_OPEN) - got == set(), ("mismatches that no longer occur (remove them from KNOWN_OPEN and from "
                                            "the round-trip doc): %s" % sorted(set(KNOWN_OPEN) - got))
    assert real["pass"] is False                                         # the cross-check does not pass today


def test_every_mismatch_row_is_classified(real):
    """Rows are labelled, never dropped: class + reason on every row, the per-class totals in the report."""
    for m in real["mismatches"]:
        assert m["class"] in RT.CLASSES and m["class_why"], m
    wrong = {k: (m["class"], KNOWN_OPEN[k]) for m in real["mismatches"]
             for k in [(m["board"], m["check"], m["item"])] if m["class"] != KNOWN_OPEN[k]}
    assert not wrong, wrong
    assert real["by_class"] == BY_CLASS and sum(BY_CLASS.values()) == len(real["mismatches"]) == 15
    for m in real["mismatches"]:                       # open engineering rows always name what is missing
        assert m["class"] != "open_engineering" or m["class_why"].startswith("missing datum"), m
    assert set(real["class_meaning"]) == set(RT.CLASSES)


def test_dnp_parts_are_skipped_and_listed_not_passed(real):
    assert {(s["board"], s["ref"]) for s in real["skipped"]} == DNP
    # a DNP part is never compared; only the bank rule names one (C184: a reserved position, an owner question)
    assert [m["check"] for m in real["mismatches"] if (m["board"], m["item"]) in DNP] == ["bank_rule:BANK"]
    n = {c["id"]: c["compared"] for c in real["checks"]}
    assert n["inside_outline:brain_placed.json"] == 72 - 4 and n["inside_outline:light_placement.json"] == 189 - 3


def test_capacitor_bank_rule_is_a_typed_zone_with_owner_questions(real):
    """The bank rule carries its own data (typed placement_candidate BANK); the superseded study zone is marked and only
    its height statement is used. The two open owner questions are rows of class owner_decision, never resolved."""
    boards, contract, _ = RT.map_boards(REPO)
    tz = {z["id"]: z for z in contract["typed_zones"]}
    bank = tz["BANK"]
    assert bank["required_available_height_mm"] == 2.45 and bank["rule_reach_mm"] == 10 and bank["study_reach_mm"] == 20
    assert len(bank["owner_decisions_open"]) == 2
    assert contract["reservations"]["light_zones"]["bulk_capacitor_zone_h1.9"]["superseded_by"]
    under = [e for e in boards["brain"]["cc"]["height_envelopes"]
             if boards["brain"]["block"]["envelope_zones"][e["id"]] == "BRAIN_UNDER_BANK_RESERVE"]
    assert under and all(abs(e["available_height_mm"] - 1.22) < 1e-9 for e in under)      # 3.87 - 2.45 - 0.2
    rows = [m for m in _of(real, "heights:brain_placed.json") if m.get("zone") == "BRAIN_UNDER_BANK_RESERVE"]
    assert {m["item"]: round(3.67 - m["height_mm"], 2) for m in rows} == {"C7": 2.22, "Q4": 2.42, "U3": 2.22, "U9": 2.22}
    assert all(m["class"] == "owner_decision" for m in rows)
    gaps = dict(next(c for c in real["checks"] if c["id"] == "stack_gap")["pair_margins_mm"])
    assert gaps["U9 / C183"] == 0.12 and min(gaps.values()) >= 0                         # the real assembled fit
    m = _of(real, "bank_rule", "C183")[0]
    assert m["reach_mm"] == 12.96 and m["outside_board_mm"] == 0.015 and m["populated"] is True


def test_open_rows_carry_their_numbers(real):
    m = _of(real, "heights:light_placement.json", "U105")[0]
    assert m["class"] == "owner_decision" and "10.01" in m["class_why"] and "10.19" in m["class_why"]
    assert m["penetration_mm"] == 0.18 and m["extra_depth_needed_mm"] == 0.28
    assert {m["item"]: m["parts"] for m in _of(real, "unresolved_heights")} == UNRESOLVED_PARTS
    assert {m["item"]: m["established_bound_mm"] for m in _of(real, "unresolved_heights")} == {
        "BRAIN_BOTTOM_UNPUBLISHED": 0.0, "BRAIN_TOP_UNPUBLISHED": None, "LIGHT_BOTTOM_UNPUBLISHED": None}
    assert {x["item"]: x["under_reserved_caps"] for x in _of(real, "heights:brain_placed.json") if x["class"] == "owner_decision"} == {
        "C7": ["C184 (DNP)"], "U3": ["C184 (DNP)"], "Q4": ["C182"], "U9": ["C183"]}
    assert all("DNP-reservation conflict" in x["class_why"] for x in _of(real, "heights:brain_placed.json")
               if x["item"] in ("C7", "U3"))
    assert [x["outside_area_mm"] for x in _of(real, "bank_rule")] == [0.015, 1.135]
    m = _of(real, "mating:J101")[0]
    assert m["failing_mm"] == [["Q4", -0.08]] and m["courtyard_only_margin_mm"] == 0.62
    c = {c["id"]: c for c in real["checks"]}
    assert c["mating:J101"]["disc_radius_mm"] == 5.0                                        # hypot(3, 4) plug
    near = {(b, r): g for b, r, g in c["cable_sweep:CABLE_GNSS"]["nearest_mm"]}
    assert min(near.values()) >= RT.CABLE_CLEARANCE and near[("light", "C182")] == 1.23
    assert near[("light", "J101 (after the first 4.0 mm)")] == 0.94                       # own connector, past the plug
    assert all(g >= RT.CABLE_CLEARANCE for _, _, g in c["cable_sweep:CABLE_WIFI"]["nearest_mm"])
    worst = {k: v["worst"] for k, v in c.items()}
    assert worst["outline_simplification:brain"] < 0.005 + 1e-6
    d = c["anchor_orientation:light_placement.json"]["derived"]
    assert (d["MODE_SW"]["expected_rot_deg"], d["SLIDE_SW"]["expected_rot_deg"]) == (255.5, 184.4)
    assert real["checks_not_executed"] == ["brain exported_limits", "light exported_limits"]
    assert real["checks_executed"] == len(real["checks"]) - 2


# ----------------------------------------------------------------------------- broken inputs are detected

@pytest.fixture
def rt(sandbox):
    return make_repo(sandbox, with_inputs=True)


def _edit(root, name, fn):
    p = root / INP / name
    d = json.loads(p.read_text(encoding="utf-8"))
    fn(d)
    p.write_text(json.dumps(d), encoding="utf-8")


def _part(d, ref):
    return [p for p in d["parts"] if p["ref"] == ref][0]


@pytest.mark.slow
def test_sandbox_copy_reports_the_same_as_the_real_tree(rt, real):
    assert _keys(RT.check(rt)) == _keys(real)


def test_edited_input_is_a_sha_mismatch(rt):
    _edit(rt, "led_positions.json", lambda d: None)                      # same data, other bytes
    m = _of(RT.check(rt), "inputs_sha256", "led_positions")
    assert len(m) == 1 and m[0]["recorded"] != m[0]["current"]


@pytest.mark.slow
def test_missing_input_is_reported(rt):
    (rt / INP / "controls_usb.json").unlink()
    assert _of(RT.check(rt), "inputs_sha256", "controls_usb")


@pytest.mark.slow
def test_moved_part_coordinates_are_detected(rt):
    def mut(d):
        p = _part(d, "R1")
        p["x"] += 0.5                                                    # xy no longer the drawer-frame image of (d, t)
    _edit(rt, "brain_placed.json", mut)
    rep = RT.check(rt)
    assert abs(_of(rep, "drawer_frame:brain_placed.json", "R1")[0]["deviation_mm"] - 0.5) < 1e-3
    assert _of(rep, "kicad_xy:brain_placed.json", "R1")                  # and x_k no longer x + 100


@pytest.mark.slow
def test_mirrored_kicad_frame_is_detected(rt):
    def mut(d):
        for p in d["parts"]:
            p["board_mm"]["y_k"] = 100.0 + p["y"]                        # Y not flipped
    _edit(rt, "brain_placed.json", mut)
    rep = RT.check(rt)
    assert len(_of(rep, "kicad_xy:brain_placed.json")) >= 60


@pytest.mark.slow
def test_wrong_page_origin_statement_is_detected(rt):
    _edit(rt, "brain_placed.json", lambda d: d.__setitem__("frame", d["frame"].replace("x_k = x + 100, y_k = 100 - y",
                                                                                      "x_k = x + 150, y_k = 100 - y")))
    m = _of(RT.check(rt), "frame_statement:brain_placed.json")
    assert m and m[0]["file"] == [150.0, 100.0] and m[0]["limits"] == [100.0, 100.0]


@pytest.mark.slow
def test_other_drawer_frame_is_detected(rt):
    _edit(rt, "brain_outline.json", lambda d: d.__setitem__("frame", "drawer frame; x = 0.5 d + 0.8660254 t, "
                                                                     "y = 0.8660254 d - 0.5 t"))
    assert _of(RT.check(rt), "frame_statement:brain_outline.json")


@pytest.mark.slow
def test_moved_hole_is_detected(rt):
    _edit(rt, "light_placement.json", lambda d: d["holes"][0]["xy"].__setitem__(0, d["holes"][0]["xy"][0] + 0.3))
    m = [x for x in _of(RT.check(rt), "holes:light_placement.json", "H101") if "centre" in x["msg"]]
    assert m and abs(m[0]["deviation_mm"] - 0.3) < 1e-3


@pytest.mark.slow
def test_brain_hole_diameter_is_detected(rt):
    _edit(rt, "brain_outline.json", lambda d: d["holes"]["H2"].__setitem__("d", 4.0))
    m = _of(RT.check(rt), "holes:brain_outline.json", "H2")
    assert m and m[0]["input_d"] == 4.0 and m[0]["limits_d"] == 4.2


@pytest.mark.slow
def test_part_outside_the_outline_is_detected(rt):
    def mut(d):
        p = _part(d, "C101")
        p["courtyard_xy"] = [[x + 40.0, y] for x, y in p["courtyard_xy"]]
    _edit(rt, "light_placement.json", mut)
    m = _of(RT.check(rt), "inside_outline:light_placement.json", "C101")
    assert m and m[0]["outside_by_mm"] > 5


@pytest.mark.slow
def test_part_on_a_keepout_is_detected(rt):
    def mut(d):
        p = _part(d, "C101")                                             # top side: onto the H101 screw head keep-out
        h = d["holes"][0]["xy"]
        p["courtyard_xy"] = [[h[0] - 0.5, h[1] - 0.5], [h[0] + 0.5, h[1] - 0.5], [h[0] + 0.5, h[1] + 0.5],
                             [h[0] - 0.5, h[1] + 0.5]]
    _edit(rt, "light_placement.json", mut)
    m = _of(RT.check(rt), "keepouts:light_placement.json", "C101")
    assert m and "KO_HEAD_H1" in m[0]["msg"]


@pytest.mark.slow
def test_too_tall_part_is_detected(rt):
    _edit(rt, "brain_placed.json", lambda d: _part(d, "R1").__setitem__("height_mm", 9.0))
    rep = RT.check(rt)
    m = _of(rep, "heights:brain_placed.json", "R1")
    assert m and m[0]["height_mm"] == 9.0 and m[0]["excess_mm"] > 0
    assert _of(rep, "z_range:brain_placed.json", "R1")                   # its z_range no longer matches the height


@pytest.mark.slow
def test_board_z_is_detected(rt):
    _edit(rt, "light_placement.json", lambda d: d["board_z"].__setitem__("underside", 7.83))
    m = _of(RT.check(rt), "z:light_placement.json", "underside")
    assert m and m[0]["file"] == 7.83 and m[0]["limits"] == 7.93


@pytest.mark.slow
def test_moved_led_is_detected(rt):
    _edit(rt, "led_positions.json", lambda d: d["leds"][5].__setitem__("x", d["leds"][5]["x"] + 0.2))
    m = _of(RT.check(rt), "leds", "D106")
    assert len(m) == 2                                                   # vs light_placement.json and vs the contract


@pytest.mark.slow
def test_anchor_moved_off_its_datum_is_detected(rt):
    def mut(d):
        p = _part(d, "J4")
        p["x"] += 1.0
    _edit(rt, "brain_placed.json", mut)
    rep = RT.check(rt)
    assert abs(_of(rep, "anchor_position:brain_placed.json", "CONN_J4")[0]["deviation_mm"] - 1.0) < 1e-3
    assert _of(rep, "stack_alignment", "J4 / J102")                      # and it no longer mates with J102


@pytest.mark.slow
def test_rotated_anchor_is_detected(rt):
    _edit(rt, "brain_placed.json", lambda d: _part(d, "J1")["board_mm"].__setitem__("rot_k", 150.0))
    m = _of(RT.check(rt), "anchor_rotation:brain_placed.json", "USB_C")
    assert m and m[0]["difference_deg"] == 90.0


@pytest.mark.slow
def test_stale_exported_limits_are_detected(rt):
    from pcbsys import limits_export as LE
    LE.export(BRAIN, root=rt)
    assert not _of(RT.check(rt), "exported_limits")
    cur = rt / "pcb" / BRAIN / "01_limits/current.json"
    d = json.loads(cur.read_text(encoding="utf-8"))
    d["cad_constraints"]["board"]["z_top"] = 4.0
    cur.write_text(json.dumps(d), encoding="utf-8")
    assert _of(RT.check(rt), "exported_limits", BRAIN)


@pytest.mark.slow
def test_exported_limits_of_another_contract_are_detected(rt):
    """current.json records the contract sha256 it was exported from; another sha is reported even when the
    constraints happen to be equal."""
    from pcbsys import limits_contract as LC
    from pcbsys import limits_export as LE
    LE.export(BRAIN, root=rt)
    cur = rt / "pcb" / BRAIN / "01_limits/current.json"
    d = json.loads(cur.read_text(encoding="utf-8"))
    blk, _ = LC.describes_block(d)
    blk["contract"]["sha256"] = "0" * 64
    d["describes"]["source_function"] = LC.source_function(blk)
    cur.write_text(json.dumps(d), encoding="utf-8")
    m = _of(RT.check(rt), "exported_limits", BRAIN + " contract sha256")
    assert m and m[0]["exported_sha256"] == "0" * 64 and len(m[0]["contract_sha256"]) == 64


def test_cli_exit_code_and_summary_line(rt, capsys, tmp_path):
    from pcbsys import cli
    out_file = tmp_path / "rt.json"
    assert cli.main(["cad-roundtrip", "--family", "icefinder", "--out", str(out_file)]) == 1
    out = capsys.readouterr().out
    assert 'ROUNDTRIP:{"pass": false' in out and "MISMATCH [" in out and "not checked: " in out
    assert "by class:" in out and "skipped: brain brain_placed.json C18: DNP" in out and '"by_class": {' in out
    assert json.loads(out_file.read_text(encoding="utf-8"))["kind"] == "cad_pcb_roundtrip"
    ex = [ln for ln in out.splitlines() if " exported_limits " in ln and "compared" in ln]
    assert len(ex) == 2 and all(ln.startswith("--") for ln in ex)            # not executed is never printed as ok
    assert '"not_executed": 2' in out
    assert cli.main(["cad-roundtrip", "--family", "nope"]) == 2


def test_broken_contract_fails_loudly_not_silently(rt, capsys):
    from pcbsys import cli
    shutil.copyfile(rt / CON, rt / (CON + ".bak"))
    (rt / CON).write_bytes((rt / CON).read_bytes() + b" ")
    assert cli.main(["cad-roundtrip", "--family", "icefinder"]) == 1
    assert "sha256 mismatch" in capsys.readouterr().err


# ----------------------------------------------------------------------------- replacement checks: negative tests

def _sq(cx, cy, h):
    return [[cx - h, cy - h], [cx + h, cy - h], [cx + h, cy + h], [cx - h, cy + h]]


def _pair(dt_a, dt_b, xy_a=None, xy_b=None, ha=2.27, hb=2.1):
    a = {"ref": "A1", "side": "top", "height_mm": ha, "courtyard_dt": dt_a, "courtyard_xy": xy_a or dt_a}
    b = {"ref": "B1", "side": "bottom", "height_mm": hb, "courtyard_dt": dt_b, "courtyard_xy": xy_b or dt_b}
    rep = RT.Report()
    RT._check_stack_gap(rep, real_contract(), [a], [b])
    return rep


@pytest.mark.parametrize("shift,bad", [
    (2.0, False),           # touching edge: no overlap, no pair
    (2.0 + 0.1, False),     # positive separation
    (2.0 - 0.01, True),     # real 0.01 penetration: 2.27 + 2.1 > 3.67
])
def test_stack_gap_touching_separated_and_penetrating(shift, bad):
    rep = _pair(_sq(0, 0, 1), _sq(shift, 0, 1))
    assert bool(rep.mismatches) is bad
    if bad:
        assert rep.mismatches[0]["excess_mm"] == 0.7


def test_stack_gap_rounding_overlap_in_xy_is_not_a_collision():
    """Touching in the canonical drawer frame, overlapping by 4e-5 only in the 4-decimal xy copy (J4 / C181 case)."""
    from pcbsys.limits_contract import polygons_overlap
    a, b = _sq(0, 0, 1), _sq(2, 0, 1)
    b_xy = [[x - 4e-5, y] for x, y in b]
    assert polygons_overlap(a, b_xy)
    assert not _pair(a, b, xy_b=b_xy).mismatches
    rep = RT.Report()                                   # and the transform-consistency check still sees the copy
    RT._check_courtyard_frame(rep, "light", "x", [{"ref": "B1", "courtyard_dt": b, "courtyard_xy": b_xy}],
                              lambda d, t: (d, t))
    assert not rep.mismatches                            # 4e-5 is within XY_TOL
    RT._check_courtyard_frame(rep, "light", "x", [{"ref": "B1", "courtyard_dt": b,
                                                   "courtyard_xy": [[x - 0.01, y] for x, y in b]}], lambda d, t: (d, t))
    assert rep.mismatches and rep.mismatches[0]["deviation_mm"] == 0.01


def test_real_j4_c181_c182_touch_in_the_drawer_frame():
    from pcbsys.limits_contract import polygons_overlap
    bp = {p["ref"]: p for p in json.loads((REPO / INP / "brain_placed.json").read_text("utf-8"))["parts"]}
    lp = {p["ref"]: p for p in json.loads((REPO / INP / "light_placement.json").read_text("utf-8"))["parts"]}
    for r in ("C181", "C182"):
        assert not polygons_overlap(bp["J4"]["courtyard_dt"], lp[r]["courtyard_dt"])
        assert polygons_overlap(bp["J4"]["courtyard_xy"], lp[r]["courtyard_xy"])           # rounding only


def _cable_parts(contract):
    z = [q for q in contract["typed_zones"] if q["kind"] == "cable_sweep" and q["id"] == "CABLE_GNSS"][0]
    t = z["terminates_at"]
    lp = {p["ref"]: p for p in json.loads((REPO / INP / "light_placement.json").read_text("utf-8"))["parts"]}
    return z, {t["ref"]: lp[t["ref"]]}


def test_cable_sweep_catches_a_part_on_the_cable():
    c = real_contract()
    z, light = _cable_parts(c)
    a, b = z["path_xyz"][1], z["path_xyz"][2]
    mid = [(a[k] + b[k]) / 2 for k in range(3)]
    rep = RT.Report()
    RT._check_cables(rep, c, {}, dict(light), FAMDIR)
    assert not [m for m in rep.mismatches if m["check"] == "cable_sweep:CABLE_GNSS"]
    for dz, bad in ((0.0, True), (z["diameter_mm"] / 2 + 0.05, True), (z["diameter_mm"] / 2 + 0.2, False)):
        part = {"ref": "X9", "side": "bottom", "courtyard_xy": _sq(mid[0], mid[1], 0.5),
                "z_range": [mid[2] + dz, mid[2] + dz + 0.5]}
        rep = RT.Report()
        RT._check_cables(rep, c, {}, dict(light, X9=part), FAMDIR)
        got = [m for m in rep.mismatches if m["check"] == "cable_sweep:CABLE_GNSS" and m["item"] == "X9"]
        assert bool(got) is bad, (dz, got)


def test_cable_must_start_in_its_terminating_part():
    c = real_contract()
    z, light = _cable_parts(c)
    t = z["terminates_at"]
    moved = copy.deepcopy(light)
    moved[t["ref"]]["courtyard_xy"] = [[x + 20, y] for x, y in moved[t["ref"]]["courtyard_xy"]]
    rep = RT.Report()
    RT._check_cables(rep, c, {}, moved, FAMDIR)
    assert [m for m in rep.mismatches if m["item"] == t["ref"] and "does not start" in m["msg"]]
    rep = RT.Report()
    RT._check_cables(rep, c, {}, {}, FAMDIR)
    assert [m for m in rep.mismatches if "not placed" in m["msg"]]


def test_mating_plug_volume_catches_a_tall_opposing_part():
    c = real_contract()
    _, light = _cable_parts(c)
    j = light["J101"]
    for h, bad in ((0.5, False), (1.5, True)):
        q = {"ref": "Y1", "side": "top", "height_mm": h, "courtyard_xy": _sq(j["x"], j["y"], 0.3)}
        rep = RT.Report()
        RT._check_mating(rep, c, {"Y1": q}, light)
        got = [m for m in rep.mismatches if m["check"] == "mating:J101"]
        assert bool(got) is bad, h


@pytest.mark.slow
def test_body_exception_failure_brings_the_courtyard_row_back(rt):
    c = real_contract()
    c["edge_parts"]["windows"]["v"]["mode"]["half"] = 3.8                                # window narrowed: tab 3.6 + 0.2
    publish(rt, c)
    rep = RT.check(rt)
    m = _of(rep, "body_exceptions:light_placement.json", "SW101")
    assert m and any("board_tab is too close to wall_neg" in x["msg"] for x in m) and m[0]["class"] == "representation"
    assert _of(rep, "inside_outline:light_placement.json", "SW101")                     # no longer exempt


@pytest.mark.slow
def test_standoff_keepout_diameter_mismatch_is_detected(rt):
    _edit(rt, "light_placement.json", lambda d: d["holes"][0].__setitem__("underside_no_parts_dia_mm", 5.94))
    m = [x for x in _of(RT.check(rt), "holes:light_placement.json", "H101") if "differs from the contract" in x["msg"]]
    assert m and m[0]["file_mm"] == 5.94 and m[0]["contract_mm"] == 6.2


@pytest.mark.slow
def test_standoff_keepout_that_does_not_cover_body_and_clearance_is_detected(rt):
    c = real_contract()
    z = [q for q in c["typed_zones"] if q["id"] == "STANDOFF_H1"][0]
    z["radial_clearance_mm"] = 0.3                                                       # 5.69 + 0.6 > 6.20
    publish(rt, c)
    assert [x for x in _of(RT.check(rt), "holes:light_placement.json", "H101") if "OD max" in x["msg"]]


@pytest.mark.slow
def test_history_placement_bound_as_canonical_is_detected(rt):
    c = real_contract()
    c["boards"]["brain"]["placement"]["v"]["file"] = "history/brain_placement_study_repack_v03.json"
    publish(rt, c)
    rep = RT.check(rt)
    m = _of(rep, "placement_canonical", "file")
    assert m and m[0]["class"] == "stale_source"


@pytest.mark.slow
def test_outline_beyond_its_recorded_simplification_is_detected(rt):
    c = real_contract()
    c["boards"]["brain"]["outline_simplification"]["v"]["max_deviation_mm"] = 0.001
    publish(rt, c)
    assert _of(RT.check(rt), "outline_simplification:brain")


# ----------------------------------------------------------------------------- round 2: geometry, not answers

@pytest.fixture(scope="module")
def mapped():
    boards, contract, _ = RT.map_boards(REPO)
    lp = {p["ref"]: p for p in json.loads((REPO / INP / "light_placement.json").read_text("utf-8"))["parts"]}
    bp = {p["ref"]: p for p in json.loads((REPO / INP / "brain_placed.json").read_text("utf-8"))["parts"]}
    return boards, contract, bp, lp


def _be(mapped, zid, mut=None, cc_mut=None):
    boards, contract, bp, lp = mapped
    c = copy.deepcopy(contract)
    if mut:
        mut(c)
    z = [q for q in c["typed_zones"] if q["id"] == zid][0]
    board = z["board"]
    cc = copy.deepcopy(boards[board]["cc"])
    if cc_mut:
        cc_mut(cc)
    rep = RT.Report()
    row = rep.start(board, "body_exceptions:x", "t")
    ok = RT._body_exception(rep, row, board, z, (bp if board == "brain" else lp)[z["ref"]], cc, c, FAMDIR)
    return ok, rep


def test_body_exceptions_pass_on_the_real_contract(mapped):
    for zid in ("BODY_USB", "BODY_MODE_SW", "BODY_SLIDE_SW"):
        ok, rep = _be(mapped, zid)
        assert ok and not rep.mismatches, (zid, rep.mismatches)


def _ep(c, path, v):
    cur = c["edge_parts"]
    keys = path.split(".")
    for k in keys[:-1]:
        cur = cur[int(k)] if isinstance(cur, list) else cur[k]
    cur[keys[-1]] = v


@pytest.mark.parametrize("zid,path,value,needle", [
    # fields with a source input: a contract-only edit is reported against the source (round 4)
    ("BODY_USB", "usb_c.v.pocket.half_narrow", 4.7, "pocket.half_narrow 4.7 is not the source value 5.1"),
    ("BODY_USB", "usb_c.v.skin_R", [37.1, 38.5], "skin_R .* is not the source value"),
    ("BODY_USB", "usb_c.v.receptacle_R", [29.7, 39.0], "receptacle_R .* is not the source value"),
    ("BODY_USB", "usb_c.v.receptacle_w", 12.0, "receptacle_w 12.0 is not the source value 8.94"),
    ("BODY_MODE_SW", "mode.v.knob.z", [5.6, 7.83], "knob.z .* is not the source value"),
    ("BODY_MODE_SW", "mode.v.knob.R", [36.0, 39.2], "knob.R .* is not the source value"),
    ("BODY_MODE_SW", "mode.v.knob.travel", 0.1, "knob.travel 0.1 is not the source value 0.4"),
    ("BODY_MODE_SW", "mode.v.knob.body_s_half", 1.0, "knob.body_s_half 1.0 is not the source value"),
    ("BODY_MODE_SW", "mode.v.body_z", [6.28, 9.0], "body_z .* is not the source value"),
    ("BODY_MODE_SW", "mode.v.tab_edge_R", 30.0, "tab_edge_R 30.0 is not the source value 38.1"),
    ("BODY_SLIDE_SW", "slide.v.knob.pos", [-1.5, 1.5], "knob.pos .* is not the source value"),
    ("BODY_SLIDE_SW", "slide.v.knob.z", [5.83, 7.83], "knob.z .* is not the source value"),
    ("BODY_SLIDE_SW", "slide.v.knob.w", 0.5, "knob.w 0.5 is not the source value 1.3"),
    # designed receiving geometry (contract-chosen): the swept model catches it
    ("BODY_MODE_SW", "windows.v.mode.half", 3.7, "board_tab is too close to wall"),                # MODE window narrowed
    ("BODY_MODE_SW", "supports.v.mode.block_top_z", 6.1, "body is too close to lid_block"),        # block raised
    ("BODY_MODE_SW", "supports.v.mode.post.0.z", [-4.1, 7.75], "board_tab is too close to post_0"),
    ("BODY_MODE_SW", "supports.v.mode.post_top_z", 7.75, "post_top_z"),                            # copy disagrees
    ("BODY_MODE_SW", "windows.v.mode.z", [-4.1, 7.9], "is too close to crown: clearance 0.070 mm, minimum 0.3, "
                                                      "margin -0.230"),                          # crown lowered
    ("BODY_SLIDE_SW", "supports.v.slide.cheeks.s", [[-3.8, -3.3], [3.3, 3.8]], "body overlaps cheek"),
    ("BODY_SLIDE_SW", "windows.v.slide.half", 1.9, "overlaps wall"),                               # window narrowed
])
def test_body_exception_fails_when_the_receiving_geometry_changes(mapped, zid, path, value, needle):
    ok, rep = _be(mapped, zid, lambda c: _ep(c, path, value))
    assert not ok and any(re.search(needle, m["msg"]) for m in rep.mismatches), rep.mismatches


def _src_fam(tmp_path, fname, mut):
    """A family folder whose source inputs are the real ones with `fname` mutated (base_reference copied)."""
    fam = tmp_path / "fam"
    shutil.copytree(FAMDIR / "00_contract" / "inputs", fam / "00_contract" / "inputs")
    shutil.copy(FAMDIR / "00_contract" / "base_reference.json", fam / "00_contract" / "base_reference.json")
    if fname:
        f = fam / "00_contract" / "inputs" / fname
        d = json.loads(f.read_text("utf-8"))
        mut(d)
        f.write_text(json.dumps(d), encoding="utf-8")
    return fam


def _ub(d):
    return d["designs"]["USB"]["candidates"]["Ub"]


@pytest.mark.parametrize("zid,fname,mut,needle", [
    ("BODY_USB", "controls_usb.json", lambda d: _ub(d)["pocket"].__setitem__("half_narrow", 4.7), "receptacle is too close to pocket_narrow"),
    ("BODY_USB", "controls_usb.json", lambda d: _ub(d).__setitem__("skin_t", [37.1, 38.5]), "receptacle is too close to skin"),
    ("BODY_USB", "controls_usb.json", lambda d: _ub(d)["pocket"].__setitem__("z", [-4.1, 7.0]), "receptacle overlaps pocket_roof"),
    ("BODY_USB", "controls_usb.json", lambda d: _ub(d)["lid_shelf"].__setitem__("top_z", 4.2), "receptacle overlaps lid_shelf"),
    ("BODY_USB", "controls_usb.json", lambda d: _ub(d).__setitem__("receptacle_z", [3.5, 7.19]), "receptacle bottom above the aperture bottom"),
    ("BODY_MODE_SW", "controls_usb.json", lambda d: d["parts"]["EVQPUB02K"].__setitem__("act_z", [0.1, 2.33]), "actuator overlaps lid_block"),
    ("BODY_MODE_SW", "controls_usb.json", lambda d: d["parts"]["EVQPUB02K"].__setitem__("act_y", [1.75, 2.0]),
     "actuator proud of the shell OD: -0.0500 < 0.5"),                                         # the reviewer's case
    ("BODY_MODE_SW", "controls_usb.json", lambda d: d["parts"]["EVQPUB02K"].__setitem__("travel_mm", "0.3 +0.6/-0.2"),
     "push actuator proud of the shell OD at full travel: -0.2000 < 0.0"),
    ("BODY_MODE_SW", "controls_usb.json", lambda d: d["parts"]["EVQPUB02K"].__setitem__("travel_mm", "about 0.3"), "not 'N' or 'N \\+a/-b'"),
    ("BODY_MODE_SW", "control_poses.json", lambda d: d["MODE"].__setitem__("knob_tip_R", 40.0), "the two sources disagree"),
    ("BODY_MODE_SW", "light_zones.json", lambda d: d["z"].__setitem__("light_underside_nominal", 7.0), "actuator overlaps lid_block"),
    ("BODY_SLIDE_SW", "controls_usb.json", lambda d: d["parts"]["SSSS810701"].__setitem__("act_z", [0.1, 2.1]), "actuator overlaps lid_block"),
    ("BODY_SLIDE_SW", "controls_usb.json", lambda d: d["parts"]["SSSS810701"].__setitem__("knob_pos", 3.2), "actuator is too close to wall"),
    ("BODY_SLIDE_SW", "controls_usb.json", lambda d: d["parts"]["SSSS810701"].pop("act_y"), "source inputs unreadable"),
])
def test_body_exception_follows_the_source_inputs(mapped, tmp_path, zid, fname, mut, needle):
    """The swept volumes and functional checks use the source inputs, not the contract's copies: a changed source
    the contract was not regenerated from fails (both the binding and the geometry)."""
    fam = _src_fam(tmp_path, fname, mut)
    boards, contract, bp, lp = mapped
    z = copy.deepcopy([q for q in contract["typed_zones"] if q["id"] == zid][0])
    rep = RT.Report()
    try:
        ok = RT._swept_check(rep, rep.start("x", "body_exceptions:x", "t"), z, contract, fam)
    except Exception as ex:                                       # an unreadable source stops loudly
        assert re.search(needle, str(ex)), ex
        return
    assert not ok and any(re.search(needle, m["msg"]) for m in rep.mismatches), rep.mismatches


def test_functional_checks_are_the_checkers_own(mapped):
    """Weakened formula or minimum, a removed functional check, an extra check, a dropped actuator descriptor, a
    receiving_geometry that is not base_reference: each fails."""
    boards, contract, bp, lp = mapped
    muts = [("BODY_MODE_SW", lambda z: z["checks"][0].__setitem__("min", 0.0), "is not the checker's formula"),
            ("BODY_MODE_SW", lambda z: z["checks"][0].__setitem__("terms", [[1, "edge_parts.mode.v.knob.R.1"], [-1, "@.shell_r_bore"]]),
             "is not the checker's formula"),
            ("BODY_MODE_SW", lambda z: z.__setitem__("checks", z["checks"][:1]), "required check 'push actuator proud"),
            ("BODY_MODE_SW", lambda z: z.pop("actuator"), "actuator descriptor None"),
            ("BODY_MODE_SW", lambda z: z["actuator"].__setitem__("travel", 0.0), "actuator descriptor"),
            ("BODY_SLIDE_SW", lambda z: z["checks"].append(dict(z["checks"][0], name="anything")), "not in the checker's functional table"),
            ("BODY_USB", lambda z: z["checks"][1].__setitem__("min", -3.0), "is not the checker's formula"),
            ("BODY_SLIDE_SW", lambda z: z["receiving_geometry"].__setitem__("shell_r_outer", 37.0), "is not base_reference.json")]
    for zid, mut, needle in muts:
        z = copy.deepcopy([q for q in contract["typed_zones"] if q["id"] == zid][0])
        mut(z)
        rep = RT.Report()
        assert not RT._swept_check(rep, rep.start("x", "body_exceptions:x", "t"), z, contract, FAMDIR), (zid, needle)
        assert any(needle in m["msg"] for m in rep.mismatches), (needle, rep.mismatches)


def test_slide_actuator_is_checked_at_both_stops(mapped):
    """The reviewer's case: an allowance only 0.90 wide about the ray (actuator centred) fails the swept actuator,
    which stands at s -0.75 and +0.75 (outer edge 1.40 from the ray)."""
    from pcbsys.limits_contract import rs_poly, ray_exit_radius
    boards, contract, bp, lp = mapped
    ed = contract["edge_parts"]["slide"]["v"]

    def narrow(cc):
        for o in cc["overhang_allowances"]:
            if o["id"] == "SLIDE_SW_OVERHANG":
                Rr = ray_exit_radius(ed["theta_deg"], cc["outline"]["polygon"])
                o["polygon"] = [list(p) for p in rs_poly(ed["theta_deg"], [(Rr - 1, -3.6), (38.35, -3.6), (38.35, -0.9),
                                                                          (ed["knob_tip_R"] + 0.25, -0.9), (ed["knob_tip_R"] + 0.25, 0.9),
                                                                          (38.35, 0.9), (38.35, 3.6), (Rr - 1, 3.6)])]
    ok, rep = _be(mapped, "BODY_SLIDE_SW", cc_mut=narrow)
    msgs = [m["msg"] for m in rep.mismatches]
    assert not ok and any("actuator at s -0.75" in x for x in msgs) and any("actuator at s +0.75" in x for x in msgs)
    assert all(abs(m["outside_by_mm"] - 0.5) < 0.01 for m in rep.mismatches if "actuator" in m["msg"])
    sw = [o for o in boards["light"]["cc"]["overhang_allowances"] if o["id"] == "SLIDE_SW_OVERHANG"][0]
    assert ok is False and sw                                       # the mapped allowance now includes the travel


FAMDIR = REPO / FAM


def _cable(mapped, cid, mut, cmut=None):
    boards, contract, bp, lp = mapped
    c = copy.deepcopy(contract)
    z = [q for q in c["typed_zones"] if q["id"] == cid][0]
    mut(z)
    if cmut:
        cmut(c)
    rep = RT.Report()
    RT._check_cables(rep, c, bp, lp, FAMDIR)
    return [m for m in rep.mismatches if m["check"] == "cable_sweep:" + cid]


def test_cable_start_at_an_absurd_z_fails(mapped):
    assert not _cable(mapped, "CABLE_WIFI", lambda z: None)
    got = _cable(mapped, "CABLE_WIFI", lambda z: z["path_xyz"][0].__setitem__(2, -100.0))
    assert any("starts at Z -100" in m["msg"] for m in got)


def test_cable_route_back_into_its_connector_fails(mapped):
    def back(z):
        j = mapped[3]["J101"]
        z["path_xyz"].insert(3, [j["x"], j["y"], 7.2])                  # returns over J101, inside its body Z
    got = _cable(mapped, "CABLE_GNSS", back)
    assert any(m["item"] == "J101" and "beyond the first plug length" in m["msg"] for m in got)


def test_cable_bound_to_another_connector_fails(mapped):
    got = _cable(mapped, "CABLE_GNSS", lambda z: z["terminates_at"].__setitem__("ref", "C191"))
    assert any("plugs into ('light', 'J101')" in m["msg"] for m in got)


def test_bank_reserve_bound_to_the_read_back(mapped):
    boards, contract, bp, lp = mapped
    moved = copy.deepcopy(lp)
    moved["C181"]["courtyard_xy"] = [[x + 50, y] for x, y in moved["C181"]["courtyard_xy"]]
    rep = RT.Report()
    RT._check_bank(rep, contract, bp, moved, boards["brain"]["cc"]["outline"]["polygon"])
    m = [x for x in rep.mismatches if x["check"] == "bank_reserves:BANK"]
    assert m and m[0]["item"] == "C181" and abs(m[0]["courtyard_deviation_mm"] - 50) < 1e-6


def test_every_check_is_classified_explicitly(real):
    kinds = {c["id"].split(":")[0] for c in real["checks"]}
    assert kinds <= set(RT.CHECK_CLASS), kinds - set(RT.CHECK_CLASS)
    assert {v[0] for v in RT.CHECK_CLASS.values()} == set(RT.CLASSES)
    rep = RT.Report()
    rep.bad(rep.start("x", "no_such_check", "t"), "i", "m")
    boards, contract, _ = RT.map_boards(REPO)
    with pytest.raises(Exception, match="no class"):
        RT._classify(rep, contract, boards, {"brain": {}, "light": {}})


@pytest.mark.slow
@pytest.mark.parametrize("rel", ["00_contract/make_contract.py", "01_components/icefinder_v0_mocks.py"])
def test_stale_generator_hash_is_detected(rt, rel):
    """Round 4: icefinder_v0_mocks.py computes the CAD coax routes: an edit to it (a changed feed angle) is stale."""
    p = rt / FAM / rel
    p.write_bytes(p.read_bytes().replace(b'"feed_deg": 292.5', b'"feed_deg": 300.0') + b"# edited after the contract was written\n")
    m = _of(RT.check(rt), "generator_sha256", rel.split("/")[-1])
    assert m and m[0]["class"] == "stale_source"


def test_generator_identity_covers_every_loaded_family_module():
    c = real_contract()
    assert set(c["sources"]["generator"]["v"]) == set(RT.GENERATOR_FILES), (set(c["sources"]["generator"]["v"]), set(RT.GENERATOR_FILES))
    assert "icefinder_v0_mocks.py" in RT.GENERATOR_FILES


@pytest.mark.slow
def test_placement_path_is_compared_in_full(rt):
    c = real_contract()
    c["boards"]["brain"]["placement"]["v"]["file"] = "inputs/brain_placed.json"
    publish(rt, c)
    assert _of(RT.check(rt), "placement_canonical", "file")


@pytest.mark.slow
def test_drawer_frame_row_is_a_mapping_row(rt):
    def mut(d):
        _part(d, "R1")["x"] += 0.5
    _edit(rt, "brain_placed.json", mut)
    m = _of(RT.check(rt), "drawer_frame:brain_placed.json", "R1")
    assert m and m[0]["class"] == "mapping"


@pytest.mark.slow
@pytest.mark.parametrize("mut,needle", [
    (lambda h: h.pop("underside_no_parts_dia_status"), "corrected-rule status"),
    (lambda h: h.pop("underside_no_parts_dia_mm_as_read_back"), "is not the read-back value"),
    (lambda h: h.__setitem__("underside_no_parts_dia_mm_as_read_back", 42), "is not the read-back value"),
])
def test_corrected_standoff_keeps_its_read_back(rt, mut, needle):
    _edit(rt, "light_placement.json", lambda d: mut(d["holes"][0]))
    assert [x for x in _of(RT.check(rt), "holes:light_placement.json", "H101") if needle in x["msg"]]


# ----------------------------------------------------------------------------- round 3: swept volumes, unresolved
# faces, zone evidence, cable bounds, exact coverage, mic port, exported block

def test_swept_volume_from_regenerated_mutated_controls(mapped, tmp_path):
    """The reviewer's case end to end: controls_usb SSSS810701 act_z 1.20 -> 2.10, the contract regenerated in memory.
    The generator's plan gate and the round trip both catch the 0.20 actuator penetration into the Lid block."""
    import sys
    sys.path.insert(0, str(REPO / FAM / "00_contract"))
    import make_contract_v03 as V3
    inp = V3.resolve()
    cu = json.loads(pathlib.Path(inp["controls_usb"]["abs"]).read_text("utf-8"))
    ss = cu["parts"]["SSSS810701"]
    assert ss["act_z"][1] == 1.2
    ss["act_z"][1] = 2.1
    f = tmp_path / "controls_usb.json"
    f.write_text(json.dumps(cu), encoding="utf-8")
    inp["controls_usb"] = dict(inp["controls_usb"], abs=str(f))
    doc = V3.build(inp)
    gates = V3.plan_gates(V3.cad_plan(doc, "0" * 64, inp))
    bad = [g for g in gates if not g["ok"]]
    assert len(bad) == 1 and "slide swept volume" in bad[0]["name"] and abs(bad[0]["value"] + 0.6) < 1e-6   # -0.20 - 0.40 min
    z = [q for q in doc["typed_zones"] if q["id"] == "BODY_SLIDE_SW"][0]
    rep = RT.Report()
    row = rep.start("light", "body_exceptions:x", "t")
    fam = _src_fam(tmp_path, "controls_usb.json", lambda d: d["parts"]["SSSS810701"]["act_z"].__setitem__(1, 2.1))
    assert not RT._swept_check(rep, row, z, doc, fam)
    m = [x for x in rep.mismatches if x.get("solid") == "lid_block" and x.get("moving") == "actuator"]
    assert m and abs(m[0]["clearance_mm"] + 0.2) < 1e-6 and abs(m[0]["margin_mm"] + 0.6) < 1e-6
    assert "physical penetration 0.200" in m[0]["msg"] and "margin -0.600" in m[0]["msg"]
    assert not [x for x in rep.mismatches if "is not the source value" in x["msg"]]     # contract regenerated from it


def test_mode_actuator_recessed_by_the_source_fails(tmp_path):
    """Round 4 reviewer's case: controls_usb EVQPUB02K act_y 2.75 -> 2.00, contract regenerated in memory. The tip is
    R38.45 (recessed 0.05 inside the OD): the generator's gates and the round trip both fail."""
    import sys
    sys.path.insert(0, str(REPO / FAM / "00_contract"))
    import make_contract_v03 as V3
    inp = V3.resolve()
    cu = json.loads(pathlib.Path(inp["controls_usb"]["abs"]).read_text("utf-8"))
    assert cu["parts"]["EVQPUB02K"]["act_y"] == [1.75, 2.75]
    cu["parts"]["EVQPUB02K"]["act_y"] = [1.75, 2.0]
    f = tmp_path / "controls_usb.json"
    f.write_text(json.dumps(cu), encoding="utf-8")
    inp["controls_usb"] = dict(inp["controls_usb"], abs=str(f))
    doc = V3.build(inp)
    assert doc["edge_parts"]["mode"]["v"]["knob"]["R"] == [38.2, 38.45]
    bad = {g["name"] for g in V3.plan_gates(V3.cad_plan(doc, "0" * 64, inp)) if not g["ok"]}
    assert {"mode knob proud of the OD >= 0.5", "mode push actuator still proud at full travel >= 0",
            "mode knob tip: control_poses knob_tip_R = origin_R + controls_usb act_y max"} <= bad, bad
    z = [q for q in doc["typed_zones"] if q["id"] == "BODY_MODE_SW"][0]
    fam = _src_fam(tmp_path, "controls_usb.json", lambda d: d["parts"]["EVQPUB02K"].__setitem__("act_y", [1.75, 2.0]))
    rep = RT.Report()
    assert not RT._swept_check(rep, rep.start("light", "body_exceptions:x", "t"), z, doc, fam)
    msgs = [m["msg"] for m in rep.mismatches]
    assert any("actuator proud of the shell OD: -0.0500 < 0.5" in x for x in msgs)
    assert any("the two sources disagree" in x for x in msgs)


@pytest.mark.parametrize("zid,drop", [
    ("BODY_MODE_SW", ("wall_neg", "wall_pos", "crown")),           # the three window checks
    ("BODY_SLIDE_SW", ("lid_block",)),
    ("BODY_USB", ("skin_below",)),
])
def test_dropped_clearances_fail_schema_and_checker(mapped, zid, drop):
    import jsonschema
    boards, contract, bp, lp = mapped
    c = copy.deepcopy(contract)
    z = [q for q in c["typed_zones"] if q["id"] == zid][0]
    z["swept"]["clearances"] = [x for x in z["swept"]["clearances"] if x["solid"] not in drop]
    sch = json.loads((REPO / FAM / "00_contract/mechanical_interface_v2.schema.json").read_text("utf-8"))
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.Draft202012Validator(sch).validate(c)
    rep = RT.Report()
    assert not RT._swept_check(rep, rep.start("x", "body_exceptions:x", "t"), z, c, FAMDIR)
    assert any("has no clearance" in m["msg"] for m in rep.mismatches)


def test_lowered_minimum_or_functional_check_removed_fails(mapped):
    boards, contract, bp, lp = mapped
    for mut, needle in ((lambda z: z["swept"]["clearances"][0].__setitem__("min_mm", -5.0), "recorded"),
                        (lambda z: z.__setitem__("checks", []), "required check"),
                        (lambda z: z["checks"][0].__setitem__("min", -5.0), "is not the checker's formula")):
        c = copy.deepcopy(contract)
        z = [q for q in c["typed_zones"] if q["id"] == "BODY_SLIDE_SW"][0]
        mut(z)
        rep = RT.Report()
        assert not RT._swept_check(rep, rep.start("x", "body_exceptions:x", "t"), z, c, FAMDIR)
        assert any(needle in m["msg"] for m in rep.mismatches)


@pytest.mark.slow
def test_lowering_a_part_never_hides_a_missing_geometry_row(rt):
    _edit(rt, "light_placement.json", lambda d: _part(d, "C196").__setitem__("height_mm", 0.40))
    m = _of(RT.check(rt), "unresolved_heights:light_placement.json", "LIGHT_BOTTOM_UNPUBLISHED")
    assert m and "C196" in m[0]["parts"]


def _zone_ev(mapped, mut):
    boards, contract, bp, lp = mapped
    c = copy.deepcopy(contract)
    mut({z["id"]: z for z in c["typed_zones"]}, c)
    rep = RT.Report()
    RT._check_zone_evidence(rep, FAMDIR, c, bp, lp)
    return [m for m in rep.mismatches if m["check"] == "zone_evidence"]


def test_zone_evidence_holds_on_the_real_contract(mapped):
    assert not _zone_ev(mapped, lambda tz, c: None)


@pytest.mark.parametrize("mut,item", [
    (lambda tz, c: tz["BRAIN_BOTTOM_LID_U1"]["geometry"].__setitem__("polygons", tz["BRAIN_BOTTOM_UNPUBLISHED"]["geometry"]["polygons"]),
     "BRAIN_BOTTOM_LID_U1"),                                               # U1's Lid carve spread over the board
    (lambda tz, c: tz["BRAIN_BOTTOM_LID_U1"].__setitem__("max_height_mm", 3.6), "BRAIN_BOTTOM_LID_U1"),
    (lambda tz, c: tz["BRAIN_UNDER_BANK_RESERVE"].__setitem__("max_height_mm", 3.5), "BRAIN_UNDER_BANK_RESERVE"),
    (lambda tz, c: tz["BANK"].__setitem__("reserves", [r for r in tz["BANK"]["reserves"] if r["ref"] != "C184"]), "BANK"),
    (lambda tz, c: tz["BANK"].__setitem__("required_available_height_mm", 1.0), "BANK"),
    (lambda tz, c: tz["BRAIN_BOTTOM_UNPUBLISHED"].update(max_height_mm=1.25, established_bound_mm=1.25), "BRAIN_BOTTOM_UNPUBLISHED"),
    (lambda tz, c: tz["LIGHT_BOTTOM_UNPUBLISHED"].update(max_height_mm=0.41), "LIGHT_BOTTOM_UNPUBLISHED"),
])
def test_zone_evidence_mutations_fail(mapped, mut, item):
    assert any(m["item"] == item for m in _zone_ev(mapped, mut))


def test_lid_top_and_zone_changed_together_fail(mapped):
    """Round 4: the contract Lid top of U1 and its zone height moved together (self-consistent contract) still fail:
    the Lid tops are read from support_geometry.json, not from the contract copy."""
    def mut(tz, c):
        kd = c["edge_parts"]["supports"]["v"]["lid_deletions"]["keep_out"]
        old = float(kd["per_part_max_lid_top_Z"]["U1"])
        kd["per_part_max_lid_top_Z"]["U1"] = round(old - 1.0, 4)
        tz["BRAIN_BOTTOM_LID_U1"]["max_height_mm"] = round(float(tz["BRAIN_BOTTOM_LID_U1"]["max_height_mm"]) + 1.0, 4)
    got = _zone_ev(mapped, mut)
    assert any(m["item"] == "lid_deletions" and "support_geometry.json" in m["msg"] for m in got), got
    assert any(m["item"] == "BRAIN_BOTTOM_LID_U1" and "Lid zone height" in m["msg"] for m in got), got


def _ev_fam(mapped, tmp_path, fname, mut):
    boards, contract, bp, lp = mapped
    rep = RT.Report()
    RT._check_zone_evidence(rep, _src_fam(tmp_path, fname, mut), copy.deepcopy(contract), bp, lp)
    return [m for m in rep.mismatches if m["check"] == "zone_evidence"]


def _vled(d, f):
    o = d["pullup_and_decoupling_ownership"]
    o["VLED_LIMITED"] = f(o["VLED_LIMITED"])


@pytest.mark.parametrize("fname,mut,needle", [
    ("electrical.json", lambda d: _vled(d, lambda t: t.replace("+ C184 DNP", "+ C185 + C184 DNP")), "bulk clause"),   # extra populated cap
    ("electrical.json", lambda d: _vled(d, lambda t: t.replace("C181-C183 3 x", "C181-C184 3 x")), "is 4 caps, not 3"),
    ("electrical.json", lambda d: _vled(d, lambda t: t + "; bulk C190 extra"), "bulk clause"),
    ("bulk_bank.json", lambda d: d["caps"].append(dict(d["caps"][0], ref="C185")), "bulk_bank.json caps"),
    ("bulk_bank.json", lambda d: d["caps"][3].__setitem__("ref", "C184 DNP"), "is not 'C<n>' or 'C<n> \\(DNP\\)'"),
    ("light_placement.json", lambda d: [p for p in d["parts"] if p["ref"] == "C183"][0].__setitem__("dnp", True), "C183: light_placement.json DNP"),
])
def test_bank_membership_is_strict(mapped, tmp_path, fname, mut, needle):
    if fname == "light_placement.json":
        boards, contract, bp, lp = mapped
        lp2 = copy.deepcopy(lp)
        lp2["C183"]["dnp"] = True
        rep = RT.Report()
        RT._check_zone_evidence(rep, FAMDIR, copy.deepcopy(contract), bp, lp2)
        got = [m for m in rep.mismatches if m["check"] == "zone_evidence"]
    else:
        got = _ev_fam(mapped, tmp_path, fname, mut)
    assert any(m["item"] == "BANK" and re.search(needle, m["msg"]) for m in got), got


def test_cable_exemption_is_bounded_by_sourcing(mapped):
    got = _cable(mapped, "CABLE_GNSS", lambda z: z["terminates_at"].__setitem__("plug_l_mm", 13.0))
    assert any("plug_l_mm 13.0 != sourcing" in m["msg"] for m in got)
    def back(z):                                    # a return through J101 at 8 mm: still caught with plug_l_mm 13
        j = mapped[3]["J101"]
        z["terminates_at"]["plug_l_mm"] = 13.0
        z["path_xyz"].insert(3, [j["x"], j["y"], 7.2])
    got = _cable(mapped, "CABLE_GNSS", back)
    assert any(m["item"] == "J101" and "beyond the first plug length" in m["msg"] for m in got)


def test_cable_start_z_counts_from_the_board_face(mapped):
    """J101 is a board-mounted U.FL: the mated height 2.5 counts from the light underside 7.93, so the plug envelope is
    Z 5.43..7.93 (not 6.68 - 2.5 = 4.18 from the receptacle body). A start at Z 5.30 fails."""
    def low(z):
        z["path_xyz"][0][2] = 5.30
    def low_c(c):
        c["reservations"]["rf"]["cad_routes"]["gnss"]["pts_xyz"][0][2] = 5.30
    got = _cable(mapped, "CABLE_GNSS", low, low_c)
    assert any("starts at Z 5.3, outside the mated plug envelope Z [5.43, 7.93]" in m["msg"] for m in got)


def _scale_end(pts, rnew):
    x, y, zz = pts[-1]
    f = rnew / math.hypot(x, y)
    pts[-1] = [round(x * f, 4), round(y * f, 4), zz]


def test_route_far_end_radius_is_checked(mapped):
    """Round 4 reviewer's case: GNSS route end R 32.70 -> 26.16 (angle and Z kept), the CAD route and its recorded
    length updated with it: the route end is no longer at the antenna and fails."""
    def mut(z):
        _scale_end(z["path_xyz"], 26.16)
    def cmut(c):
        cr = c["reservations"]["rf"]["cad_routes"]["gnss"]
        _scale_end(cr["pts_xyz"], 26.16)
        p = cr["pts_xyz"]
        cr["length_mm"] = round(sum(math.dist(p[i], p[i + 1]) for i in range(len(p) - 1)), 1)
    got = _cable(mapped, "CABLE_GNSS", mut, cmut)
    msgs = " | ".join(m["msg"] for m in got)
    assert "route ends at R 26.160: the cable axis must end clear of the GNSS_antenna inner face" in msgs, msgs
    assert "lead_rules.gnss gives R 32.7" in msgs
    assert "not reservations.rf.cad_routes" not in msgs and "route length" not in msgs       # only the end is wrong


def test_route_end_into_the_flex_fails(mapped):
    def mut(z):
        _scale_end(z["path_xyz"], 33.5)                         # axis 33.5 + r 0.565 cuts the flex at R 33.71
    got = _cable(mapped, "CABLE_GNSS", mut)
    assert any("must end clear of the GNSS_antenna inner face" in m["msg"] for m in got)


def test_mounting_datum_does_not_follow_footprint_spelling(mapped):
    """Round 4: J101's footprint renamed (U.FL -> UFL) with the route start at Z 5.30: the footprint is not a
    recognised receptacle and fails (before round 4 the substring test silently switched to the part's outer face)."""
    boards, contract, bp, lp = mapped
    lp2 = copy.deepcopy(lp)
    lp2["J101"]["footprint"] = lp2["J101"]["footprint"].replace("U.FL", "UFL")
    c = copy.deepcopy(contract)
    z = [q for q in c["typed_zones"] if q["id"] == "CABLE_GNSS"][0]
    z["path_xyz"][0][2] = 5.30
    c["reservations"]["rf"]["cad_routes"]["gnss"]["pts_xyz"][0][2] = 5.30
    rep = RT.Report()
    RT._check_cables(rep, c, bp, lp2, FAMDIR)
    msgs = [m["msg"] for m in rep.mismatches if m["check"] == "cable_sweep:CABLE_GNSS"]
    assert any("is not a recognised board_face receptacle" in x for x in msgs), msgs
    assert any("starts at Z 5.3, outside the mated plug envelope Z [5.43, 7.93]" in x for x in msgs), msgs
    got = _cable(mapped, "CABLE_WIFI", lambda z: z["terminates_at"].__setitem__("mating_datum", "board_face"))
    assert any("the checker's datum is 'module_face'" in m["msg"] for m in got)


def test_route_end_follows_the_antenna_source(mapped, tmp_path):
    fam = _src_fam(tmp_path, "rf_reservations.json", lambda d: d["items"]["GNSS_antenna"].__setitem__("angle_deg", [300.0, 360.6]))
    boards, contract, bp, lp = mapped
    rep = RT.Report()
    RT._check_cables(rep, copy.deepcopy(contract), bp, lp, fam)
    assert any("the GNSS_antenna feed is at 300.0 deg" in m["msg"] for m in rep.mismatches), rep.mismatches


def test_degenerate_route_fails(mapped):
    def tiny(z):
        p0 = z["path_xyz"][0]
        z["path_xyz"] = [p0, [p0[0] + 0.01, p0[1], p0[2]]]
    got = _cable(mapped, "CABLE_GNSS", tiny)
    msgs = " | ".join(m["msg"] for m in got)
    assert "not reservations.rf.cad_routes.gnss.pts_xyz" in msgs and "route length 0.010" in msgs and "antenna feed" in msgs


def test_exact_coverage_finds_a_hole_between_grid_points():
    from pcbsys.adapters import icefinder as A
    sq = [[0, 0], [10, 0], [10, 10], [0, 10]]
    h0, h1 = 4.8, 5.2                                    # a 0.4 x 0.4 hole, between 0.5 mm grid points
    parts = [[[0, 0], [10, 0], [10, h0], [0, h0]], [[0, h1], [10, h1], [10, 10], [0, 10]],
             [[0, h0], [h0, h0], [h0, h1], [0, h1]], [[h1, h0], [10, h0], [10, h1], [h1, h1]]]
    miss = A.uncovered_points(sq, parts)
    assert miss and all(h0 < x < h1 and h0 < y < h1 for x, y in miss)
    assert not A.uncovered_points(sq, parts + [[[h0, h0], [h1, h0], [h1, h1], [h0, h1]]])
    assert not A.uncovered_points(sq, [sq])                                    # a zone equal to the outline covers it


@pytest.mark.slow
def test_mic_port_is_checked(rt):
    _edit(rt, "light_placement.json", lambda d: d["mic_port"].__setitem__("dia_mm", 22))
    m = _of(RT.check(rt), "mic_port:light_placement.json")
    assert any("differs from the contract port" in x["msg"] for x in m) and any("mic body footprint" in x["msg"] for x in m)


def _shift_port(mp, dx):
    """Move the port dx along x (CAD frame), (d, t) and R kept consistent with it (xy = rot60 of dt)."""
    mp["xy"] = [round(mp["xy"][0] + dx, 4), mp["xy"][1]]
    mp["d"], mp["t"] = round(mp["d"] + 0.5 * dx, 4), round(mp["t"] - 0.8660254 * dx, 4)
    mp["R"] = round(math.hypot(*mp["xy"]), 4)


@pytest.mark.slow
def test_mic_port_shift_against_the_footprint_origin_fails(rt):
    """Round 4: the port moved 0.60 mm in the read-back AND the contract together (self-consistent): it is no longer
    U105's footprint origin and fails; a zero diameter fails."""
    _edit(rt, "light_placement.json", lambda d: _shift_port(d["mic_port"], 0.6))
    c = real_contract()
    _shift_port(c["edge_parts"]["mic_pocket"]["v"]["port"], 0.6)
    publish(rt, c)
    m = _of(RT.check(rt), "mic_port:light_placement.json")
    assert any("is not U105's footprint origin" in x["msg"] and abs(x["deviation_mm"] - 0.6) < 0.01 for x in m), m
    assert not any("differs from the contract port" in x["msg"] for x in m), m
    _edit(rt, "light_placement.json", lambda d: _shift_port(d["mic_port"], -0.6) or d["mic_port"].__setitem__("dia_mm", 0.0))
    c["edge_parts"]["mic_pocket"]["v"]["port"] = dict(json.loads((rt / INP / "light_placement.json").read_text("utf-8"))["mic_port"])
    publish(rt, c)
    m = _of(RT.check(rt), "mic_port:light_placement.json")
    assert any("port diameter 0.0 is not positive" in x["msg"] for x in m), m


@pytest.mark.slow
def test_exported_scoped_allowance_is_compared(rt):
    from pcbsys import limits_contract as LC
    from pcbsys import limits_export as LE
    LE.export(BRAIN, root=rt)
    assert not _of(RT.check(rt), "exported_limits")
    cur = rt / "pcb" / BRAIN / "01_limits/current.json"
    d = json.loads(cur.read_text(encoding="utf-8"))
    blk, _ = LC.describes_block(d)
    blk["scoped_height_allowances"][0]["max_height_mm"] = 999
    d["describes"]["source_function"] = LC.source_function(blk)
    cur.write_text(json.dumps(d), encoding="utf-8")
    m = _of(RT.check(rt), "exported_limits", BRAIN)
    assert m
    c = [x for x in RT.check(rt)["checks"] if x["id"] == "exported_limits" and x["board"] == "brain"][0]
    assert c["block_keys_differing"] == ["scoped_height_allowances"]
