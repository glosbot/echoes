"""Forward path of the CAD <-> PCB round trip: the `icefinder` contract adapter (pcbsys/adapters/icefinder.py).

`families/icefinder/00_contract/mechanical_interface.json` (contract 0.4, two boards, typed zones) -> one limits document per
board: IceFinderPCB maps `boards.brain`, IceFinderLightPCB maps `boards.light`.

Offline: no KiCad, no Fusion. Sandbox: the REAL contract + its sidecar + its schema and the REAL pcb_side_inputs.json of
both designs, copied into a throwaway git repository (the limits identity records a commit; nothing is written in the
real tree). Negatives change ONE thing and re-publish the contract with a matching sidecar.
"""

import copy
import hashlib
import json
import math
import shutil
import subprocess

import pytest

from pcbsys import limits_contract as LC, limits_export as LE
from pcbsys import limits_validate as LV
from pcbsys.adapters import icefinder as IF
from pcbsys.util import load_json

from conftest import REPO, SYS_REL, SYSTEM, populate_sandbox, repo_template

BRAIN, LIGHT = "IceFinderPCB", "IceFinderLightPCB"
FAM = "families/icefinder"
CON = FAM + "/00_contract/mechanical_interface.json"
SCH = FAM + "/00_contract/mechanical_interface_v2.schema.json"
SIDE = FAM + "/00_contract/mechanical_interface.sha256"


def real_contract():
    return json.loads((REPO / CON).read_text(encoding="utf-8"))


def publish(root, doc):
    data = (json.dumps(doc, indent=1) + "\n").encode("utf-8")
    (root / CON).write_bytes(data)
    (root / SIDE).write_text("%s  mechanical_interface.json\n" % hashlib.sha256(data).hexdigest(), encoding="utf-8")


def psi_path(root, design):
    return root / "pcb" / design / "01_limits/pcb_side_inputs.json"


def edit_psi(root, design, fn):
    p = psi_path(root, design)
    d = load_json(p)
    fn(d)
    p.write_text(json.dumps(d, indent=1), encoding="utf-8")


def forbid_08(root):
    p = root / SYS_REL / "fab_rules/profiles.json"
    d = load_json(p)
    for prof in d["profiles"]:
        prof["thickness_set_mm"] = [t for t in prof["thickness_set_mm"] if t != 0.8]
    p.write_text(json.dumps(d), encoding="utf-8")


ADAPTER_SRC = SYS_REL + "/pcbsys/adapters/icefinder.py"


DEPS = sorted([CON, SCH, ADAPTER_SRC, SYS_REL + "/pcbsys/limits_contract.py"])     # the mapping reads the contract only


def make_repo(sandbox, with_inputs=False):
    """The sandbox as a committed git repository holding the contract, both designs' inputs and the engine.
    The repository is built and committed once per session (conftest.repo_template); each test gets a copy."""
    tpl = repo_template("icefinder_inputs" if with_inputs else "icefinder", lambda d: _build_repo(d, with_inputs))
    shutil.copytree(tpl, sandbox, dirs_exist_ok=True)
    return sandbox


def _build_repo(sandbox, with_inputs):
    populate_sandbox(sandbox)
    (sandbox / CON).parent.mkdir(parents=True)
    for rel in (CON, SCH, SIDE):
        shutil.copyfile(REPO / rel, sandbox / rel)
    if with_inputs:                         # the round trip reads the inputs; the mapping itself reads none
        shutil.copytree(REPO / FAM / "00_contract/inputs", sandbox / FAM / "00_contract/inputs")
        from pcbsys.adapters import icefinder_roundtrip as _RT       # the round trip checks the generator's sha256
        for rel in ("00_contract/cad_plan_v03.json", "00_contract/base_reference.json", *sorted(_RT.GENERATOR_FILES.values())):
            (sandbox / FAM / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / FAM / rel, sandbox / FAM / rel)
    shutil.copytree(SYSTEM / "pcbsys", sandbox / SYS_REL / "pcbsys",
                    ignore=shutil.ignore_patterns("__pycache__", "tests"))
    for d in (BRAIN, LIGHT):
        lim = sandbox / "pcb" / d / "01_limits"
        lim.mkdir(parents=True)
        shutil.copyfile(psi_path(REPO, d), lim / "pcb_side_inputs.json")
    git = ["git", "-C", str(sandbox), "-c", "user.email=nobody", "-c", "user.name=t", "-c", "core.autocrlf=false",
           "-c", "core.longpaths=true"]
    subprocess.run(git + ["init", "-q"], check=True)
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-q", "-m", "fixture"], check=True)
    return sandbox


@pytest.fixture
def c2(sandbox):
    return make_repo(sandbox)


def _tree(root):
    return sorted(p.relative_to(root).as_posix() for p in (root / FAM).rglob("*") if "__pycache__" not in p.parts)


def _drawer(dt):
    d, t = dt
    return [0.5 * d - 0.86603 * t, 0.86603 * d + 0.5 * t]


# ----------------------------------------------------------------------------- registration

def test_adapter_is_registered_for_the_family_and_both_designs():
    assert LE.ADAPTERS["icefinder"] is IF.adapter
    assert LE.DESIGN_FAMILIES[BRAIN] == LE.DESIGN_FAMILIES[LIGHT] == "icefinder"
    assert IF.DESIGN_BOARDS == {BRAIN: "brain", LIGHT: "light"}
    assert IF.SCHEMA_ID in LC.SUPPORTED_SCHEMAS
    for d in (BRAIN, LIGHT):
        psi = load_json(psi_path(REPO, d))
        assert psi["cad_family"] == FAM and psi["design_id"] == d
        assert psi["contract"]["expected_schema_id"] == IF.SCHEMA_ID


# ----------------------------------------------------------------------------- golden exports

def test_brain_export(c2):
    before = _tree(c2)
    rep = LE.export(BRAIN, root=c2)
    assert _tree(c2) == before                                            # nothing written under families/
    assert rep["cad_run_id"] == "icefinder_contract_0_4_brain" and rep["fit_status"] == "plan_only"
    assert rep["contract"]["board"] == "brain" and rep["contract"]["contract"]["version"] == "0.4"
    res = LV.validate_design_current(BRAIN, root=c2)
    assert res.valid and res.fresh, (res.errors, res.freshness)
    assert {b["rule"] for b in res.blockers} >= {"V15"}
    doc = load_json(c2 / rep["file"])
    # bound to the CAD contract identity: the contract and its schema are identity modules with their sha256
    con_sha = hashlib.sha256((c2 / CON).read_bytes()).hexdigest()
    mods = {m["path"]: m["sha256"] for m in doc["identity"]["modules"]}
    assert sorted(mods) == DEPS and mods[CON] == con_sha
    assert (c2 / SIDE).read_text(encoding="utf-8").split()[0] == con_sha
    cc = doc["cad_constraints"]
    assert cc["board"]["z_bottom"] == 2.33 and cc["board"]["z_top"] == 3.93 and cc["board"]["layer_count"] == 4
    assert cc["holes"] == []                                              # standoff + USB footprints carry their holes
    an = {a["role"]: a["constraint"] for a in cc["anchors"]}
    assert set(an) == {"USB_C", "CONN_J4", "STANDOFF_H1", "STANDOFF_H2", "STANDOFF_H3"}
    assert (an["USB_C"]["angle_deg"], an["USB_C"]["radius_mm"], an["USB_C"]["z_axis"]) == (150.0, 37.05, 5.61)
    assert [p["name"] for p in an["USB_C"]["extra"]["peg_holes"]] == ["J1_peg_0", "J1_peg_1"]
    j4 = _drawer([-4.5, 21.5])
    assert math.hypot(an["CONN_J4"]["xy"][0] - j4[0], an["CONN_J4"]["xy"][1] - j4[1]) < 1e-3
    assert an["STANDOFF_H1"]["xy"] == [-19.6806, -4.6878]
    ko = {k["id"]: k for k in cc["keepouts"]}
    assert set(ko) == {"KO_LID_BOSS_H1", "KO_LID_BOSS_H2", "KO_LID_BOSS_H3", "KO_USB_LID_SHELF"}    # cables: 3D sweeps
    assert all(k["forbids"] == ["components_bottom"] and k["layers"] == ["B.Cu"] for k in ko.values())
    envs = cc["height_envelopes"]
    top = [e for e in envs if e["side"] == "top"]
    assert top[-1]["id"].endswith("BRAIN_TOP_UNPUBLISHED_0") and top[-1]["polygon"] == cc["outline"]["polygon"]
    assert top[-1]["available_height_mm"] == 0.0                         # unresolved: no obstacle published, no bound
    assert top[-2]["id"].endswith("BRAIN_UNDER_LIGHT_BARE_0") and top[-2]["available_height_mm"] == 3.72
    assert min(e["available_height_mm"] for e in top[:-1]) == 0.3        # under J102 (3.37) for any part but J4
    spec = [e["available_height_mm"] for e in top[:-2]]
    assert spec == sorted(spec)                                          # specific zones in ascending height
    blk0, _ = LC.describes_block(doc)
    zones = blk0["envelope_zones"]
    assert [u["zone"] for u in blk0["unresolved_height_zones"]] == ["BRAIN_TOP_UNPUBLISHED", "BRAIN_BOTTOM_UNPUBLISHED"]
    assert {zones[e["id"]] for e in top} >= {"BRAIN_UNDER_BANK_RESERVE", "CABLE_GNSS_BRAIN_TOP"}
    assert "BRAIN_UNDER_LIGHT_J102_MATE" not in zones.values()           # scoped to J4: not an envelope
    assert [(a["zone"], a["ref"], a["max_height_mm"]) for a in blk0["scoped_height_allowances"]] == [
        ("BRAIN_UNDER_LIGHT_J102_MATE", "J4", 2.27)]
    assert [e["available_height_mm"] for e in top if zones[e["id"]] == "BRAIN_UNDER_BANK_RESERVE"] == [1.22] * 4
    bot = [e for e in envs if e["side"] == "bottom"]
    assert zones[bot[-1]["id"]] == "BRAIN_BOTTOM_UNPUBLISHED" and bot[-1]["available_height_mm"] == 0.0    # bound 0.20 - 0.25
    assert {zones[e["id"]]: e["available_height_mm"] for e in bot[:-1]}["BRAIN_BOTTOM_LID_U1"] == 3.35   # local, not face-wide
    ov = cc["overhang_allowances"]
    assert [o["id"] for o in ov] == ["USB_C_OVERHANG"] and ov[0]["side"] == "top"
    assert doc["transforms"]["kicad"]["origin_offset_mm"] == [100.0, 100.0]
    assert doc["frames"]["cad"]["length_unit"] == "mm" and doc["frames"]["cad"]["angle_unit"] == "deg"
    blk, err = LC.describes_block(doc)
    assert err is None and blk["board"] == "brain" and blk["schema_generation"] == 2
    assert blk["contract"]["schema"] == IF.SCHEMA_ID and blk["fit_status"] == "plan_only"
    assert blk["contract"]["sha256"] == con_sha and blk["contract"]["path"] == CON
    assert "FIRST-listed" in blk["height_envelope_rule"] and blk["contract_gaps"]
    assert {"make_contract.py", "make_contract_v03.py"} <= set(blk["source_sha256"])
    assert set(blk["inputs"]) >= {"brain_outline", "brain_placed", "light_placement", "light_zones", "led_positions"}
    assert "brain_placement" not in blk["inputs"]                       # the repack study is history, not bound
    rep2 = LE.export(BRAIN, root=c2)
    assert rep2["reused_existing"] and rep2["limits_id"] == rep["limits_id"]


@pytest.mark.slow
def test_light_export_and_stack_consistency(c2):
    rep = LE.export(LIGHT, root=c2)
    assert rep["cad_run_id"] == "icefinder_contract_0_4_light" and rep["contract"]["board"] == "light"
    res = LV.validate_design_current(LIGHT, root=c2)
    assert res.valid and res.fresh, (res.errors, res.freshness)
    doc = load_json(c2 / rep["file"])
    cc = doc["cad_constraints"]
    assert (cc["board"]["z_bottom"], cc["board"]["z_top"], cc["board"]["thickness_mm"]) == (7.93, 8.73, 0.8)
    assert [(h["id"], h["drill_mm"], h["kind"], h["plated"]) for h in cc["holes"]] == [
        ("HOLE_H1", 2.7, "clear", False), ("HOLE_H2", 2.7, "clear", False), ("HOLE_H3", 2.7, "clear", False)]
    an = {a["role"]: a["constraint"] for a in cc["anchors"]}
    assert set(an) == {"MODE_SW", "SLIDE_SW", "CONN_J102"}
    assert (an["MODE_SW"]["angle_deg"], an["MODE_SW"]["radius_mm"]) == (194.5, 36.45)
    assert {o["id"]: o["side"] for o in cc["overhang_allowances"]} == {"MODE_SW_OVERHANG": "bottom",
                                                                      "SLIDE_SW_OVERHANG": "bottom"}
    blk = LC.describes_block(doc)[0]
    assert any("layers unresolved" in g for g in blk["contract_gaps"])
    # every opposing-part envelope leaves exactly the stack budget: allowance + the opposing part's height = S_min - 0.20
    bdoc, _ = LE.build_limits(BRAIN, root=c2)
    s_min = bdoc["cad_constraints"]["z_levels"]["standoff_gap_S_min"]
    tz = {z["id"]: z for z in real_contract()["typed_zones"]}
    placed = {p["ref"]: p for p in json.loads((REPO / FAM / "00_contract/inputs/brain_placed.json").read_text("utf-8"))["parts"]}
    lplaced = {p["ref"]: p for p in json.loads((REPO / FAM / "00_contract/inputs/light_placement.json").read_text("utf-8"))["parts"]}
    n = 0
    for zid, z in tz.items():
        if zid.startswith(("LIGHT_OVER_BRAIN_PARTS_", "BRAIN_UNDER_LIGHT_PARTS_")):
            src = placed if zid.startswith("LIGHT") else lplaced
            for ref in json.loads(z["derives_from"]["polygon"].split(" parts ")[1].split(" (")[0].replace("'", '"')):
                assert abs(z["max_height_mm"] + src[ref]["height_mm"] + 0.20 - s_min) < 1e-6, (zid, ref)
                n += 1
    assert n >= 60
    blk = LC.describes_block(doc)[0]
    bot = [e for e in cc["height_envelopes"] if e["side"] == "bottom"]
    assert blk["envelope_zones"][bot[-1]["id"]] == "LIGHT_BOTTOM_UNPUBLISHED" and bot[-1]["available_height_mm"] == 0.0
    # round keep-outs from typed solid_exclusion zones: the polygon contains the d6.20 / d4.90 circle
    ko = {k["id"]: k for k in cc["keepouts"]}
    for h in ("H1", "H2", "H3"):
        for kid, d in (("KO_STANDOFF_" + h, 6.2), ("KO_HEAD_" + h, 4.9)):
            ctr = tz[kid[3:]]["centre_xy"]
            r_in = LC.dist_to_boundary(ctr, ko[kid]["polygon"])
            r_out = max(math.hypot(q[0] - ctr[0], q[1] - ctr[1]) for q in ko[kid]["polygon"])
            assert d / 2 - 1e-6 <= r_in and r_out <= d / 2 + 0.01 + 1e-6, kid
    # both boards share one KiCad page origin and the same fixing axes
    assert bdoc["transforms"]["kicad"]["origin_offset_mm"] == doc["transforms"]["kicad"]["origin_offset_mm"]
    ban = {a["role"]: a["constraint"] for a in bdoc["cad_constraints"]["anchors"]}
    for h in cc["holes"]:
        assert ban["STANDOFF_" + h["id"].split("_")[1]]["xy"] == h["xy"]
    assert ban["CONN_J4"]["xy"] == an["CONN_J102"]["xy"]


@pytest.mark.slow
def test_cli_limits_and_limits_validate(c2, capsys):
    """The documented commands: `pcbsys limits --design D` then `pcbsys limits-validate --design D --operational`."""
    from pcbsys import cli
    for d in (BRAIN, LIGHT):
        assert cli.main(["limits", "--design", d]) == 0
        assert cli.main(["limits-validate", "--design", d, "--operational"]) == 0
        out = capsys.readouterr().out
        assert 'VERIFY:{"pass": true' in out and '"fit_status": "plan_only"' in out


@pytest.mark.slow
def test_light_thickness_outside_profile_is_refused(c2):
    forbid_08(c2)
    with pytest.raises(LE.ExportError, match="thickness 0.8 not in profile thickness set"):
        LE.export(LIGHT, root=c2, dry_run=True)


# ----------------------------------------------------------------------------- refusals (no silent fallback)

def test_board_selector_is_registered(c2):
    edit_psi(c2, BRAIN, lambda d: d["contract"].__setitem__("board", "light"))
    with pytest.raises(LE.ExportError, match="registered for contract board brain"):
        LE.export(BRAIN, root=c2, dry_run=True)
    edit_psi(c2, BRAIN, lambda d: d["contract"].pop("board"))
    with pytest.raises(LE.ExportError, match="contract.board missing"):
        LE.export(BRAIN, root=c2, dry_run=True)


def test_design_cannot_be_repointed_to_another_family(c2):
    edit_psi(c2, BRAIN, lambda d: d.__setitem__("cad_family", "families/hello_box"))
    with pytest.raises(LE.ExportError, match="registered for CAD family icefinder"):
        LE.export(BRAIN, root=c2, dry_run=True)


def test_overrides_are_refused(c2):
    with pytest.raises(LE.ExportError, match="takes no parameter overrides"):
        LE.export(BRAIN, overrides={"r_bore": 30}, root=c2, dry_run=True)


def test_unaccepted_version_and_wrong_roles(c2):
    edit_psi(c2, BRAIN, lambda d: d["contract"].__setitem__("accepted_versions", ["0.3"]))
    with pytest.raises(LE.ExportError, match="not accepted"):
        LE.export(BRAIN, root=c2, dry_run=True)
    edit_psi(c2, BRAIN, lambda d: (d["contract"].__setitem__("accepted_versions", ["0.4"]),
                                   d["export_parameters"]["anchors"].__setitem__(
                                       "MODE_SW", d["export_parameters"]["anchors"]["USB_C"])))
    with pytest.raises(LE.ExportError, match="contract roles"):
        LE.export(BRAIN, root=c2, dry_run=True)


@pytest.mark.slow
@pytest.mark.parametrize("key", ["board", "clearances", "tolerances", "overhang_margin_mm",
                                 "outline_tessellation_chord_mm", "anchors", "holes"])
def test_missing_pcb_side_number_is_refused(c2, key):
    edit_psi(c2, LIGHT, lambda d: d["export_parameters"].pop(key))
    with pytest.raises(LE.ExportError, match="export_parameters.%s missing" % key):
        LE.export(LIGHT, root=c2, dry_run=True)


def test_light_layer_count_must_be_a_contract_option(c2):
    edit_psi(c2, LIGHT, lambda d: d["export_parameters"]["board"].__setitem__("layer_count", 6))
    with pytest.raises(LE.ExportError, match="not one of"):
        LE.export(LIGHT, root=c2, dry_run=True)


def test_sidecar_mismatch_is_refused(c2):
    data = (c2 / CON).read_bytes()
    (c2 / CON).write_bytes(data.replace(b'"status": "draft"', b'"status": "published"', 1))
    with pytest.raises(LE.ExportError, match="sha256 mismatch"):
        LE.export(BRAIN, root=c2, dry_run=True)


def _mirror_station(c):
    sec = c["interconnect"]["fixings"]["v"]["stations"]["H1"]
    sec["xy"] = [-sec["xy"][0], sec["xy"][1]]


def _zone(c, zid):
    return [z for z in c["typed_zones"] if z["id"] == zid][0]


def _shrink(zid, f):
    """Scale a zone's polygons about their centroid (a zone that no longer reaches the board edge)."""
    def mut(c):
        z = _zone(c, zid)
        for pg in z["geometry"]["polygons"]:
            cx, cy = sum(p[0] for p in pg) / len(pg), sum(p[1] for p in pg) / len(pg)
            pg[:] = [[cx + f * (x - cx), cy + f * (y - cy)] for x, y in pg]
    return mut


def _unscope(zid):
    return lambda c: _zone(c, zid).pop("applies_to_ref")


def _unname_override(lower):
    """Make the bank reserve an override over the whole brain top: it overlaps lower zones it does not name."""
    def mut(c):
        z = _zone(c, lower)
        z["precedence"], z["overrides"], z["max_height_mm"] = "override", ["BRAIN_TOP_UNPUBLISHED"], 3.0
    return mut


def _drop(path):
    def mut(c):
        cur = c
        keys = path.split(".")
        for k in keys[:-1]:
            cur = cur[k]
        cur.pop(keys[-1])
    return mut


@pytest.mark.parametrize("mut,needle", [
    (lambda c: c.__setitem__("pending", ["pending:x.json"]), "pending"),
    (_mirror_station, "drawer_frame|mirrored"),
    (lambda c: c["boards"]["brain"]["holes"]["v"][0].__setitem__("xy", [-19.0, -4.6878]), "not at fixing station"),
    (lambda c: c["frames"]["pcb"]["v"].__setitem__("brain", "KiCad page origin (100, 100) = pendant axis, y_k = y_cad"),
     "is not 'KiCad page origin"),
    (lambda c: c["interconnect"]["position"]["v"].__setitem__("dt", [4.5, 21.5]), "courtyard centre"),
    (lambda c: c["boards"]["brain"]["z"].__setitem__("v", [2.33, 3.73]), "does not span"),
    (lambda c: c["boards"]["brain"]["area_mm2"].__setitem__("v", 990.0), "area"),
    (lambda c: c["pack"]["pose"]["v"].__setitem__("center_xy", [-20.0, 5.0]), "pack crosses"),
    (lambda c: c["reservations"]["light_zones"]["bulk_capacitor_zone_h1.9"].__setitem__("superseded_by", "nowhere"),
     "superseded_by 'nowhere'"),
    (lambda c: c.__setitem__("typed_zones", [z for z in c["typed_zones"] if z["id"] not in
                                             ("BRAIN_UNDER_LIGHT_BARE", "BRAIN_TOP_UNPUBLISHED")]), "zone inventory"),
    (lambda c: c.__setitem__("typed_zones", [z for z in c["typed_zones"] if z["id"] not in
                                             ("BANK", "BRAIN_UNDER_BANK_RESERVE")]), "zone inventory"),
    (_shrink("BRAIN_TOP_UNPUBLISHED", 0.9), "missing coverage"),
    (_unscope("BRAIN_UNDER_LIGHT_J102_MATE"), "scoped <=> applies_to_ref"),
    (_unname_override("BRAIN_UNDER_BANK_RESERVE"), "does not name in overrides|overrides|precedence table"),
    # round 4: precedence is the adapter's table, never the contract's (specific -> bare removed the bank conflicts)
    (lambda c: _zone(c, "BRAIN_UNDER_BANK_RESERVE").__setitem__("precedence", "bare"),
     "BRAIN_UNDER_BANK_RESERVE is brain top precedence 'bare'; the precedence table fixes brain top 'specific'"),
    (lambda c: _zone(c, "BRAIN_UNDER_LIGHT_PARTS_030").__setitem__("precedence", "bare"), "precedence table fixes"),
    (lambda c: _zone(c, "BRAIN_BOTTOM_LID_C4").__setitem__("id", "BRAIN_BOTTOM_EXTRA"), "not in the precedence table"),
    (lambda c: c["typed_zones"][0]["geometry"].__setitem__("polygons", []), "fails its schema"),
    (lambda c: c["typed_zones"][0].__setitem__("max_height_mm", "0.73"), "fails its schema"),
    (lambda c: c["typed_zones"].append(dict(c["typed_zones"][0])), "not unique"),
    (lambda c: c.__setitem__("status", "superseded"), "superseded"),
    (lambda c: c.pop("ownership"), "fails its schema"),
    # a missing number is never replaced by a default
    (_drop("edge_parts.usb_c.v.mouth_R"), "malformed contract|mouth_R"),
    (_drop("height_limits.chains.tuned.standoff_gap_S"), "malformed contract|standoff_gap_S"),
    (_drop("typed_zones"), "fails its schema|typed_zones"),
    (_drop("interconnect.fixings.v.lid_boss"), "malformed contract|lid_boss"),
])
@pytest.mark.slow
def test_contract_defects_fail_loudly(c2, mut, needle):
    c = real_contract()
    mut(c)
    publish(c2, c)
    with pytest.raises(LE.ExportError, match=needle):
        LE.export(BRAIN, root=c2, dry_run=True)


@pytest.mark.slow
@pytest.mark.parametrize("mut,needle", [
    (_shrink("LIGHT_TOP_UNDER_DIFFUSER", 0.97), "missing coverage"),          # diffuser envelope pulled off the edge
    (lambda c: c.__setitem__("typed_zones", [z for z in c["typed_zones"] if z["id"] != "LIGHT_TOP_MIC_POCKET"]),
     "zone inventory"),
    (lambda c: _zone(c, "LIGHT_TOP_MIC_POCKET").__setitem__("overrides", ["LIGHT_TOP_WINDOW_MODE"]),
     "does not name in overrides"),                                              # it lies on the SLIDE window
    (lambda c: _zone(c, "BODY_SLIDE_SW").__setitem__("checks", []), "fails its schema"),
    (lambda c: _zone(c, "BODY_MODE_SW").pop("actuator"), "fails its schema"),                     # round 4
    (lambda c: _zone(c, "LIGHT_TOP_MIC_POCKET").update(precedence="specific", overrides=None) or _zone(c, "LIGHT_TOP_MIC_POCKET").pop("overrides"),
     "precedence table fixes|fails its schema"),
])
def test_light_zone_defects_fail_loudly(c2, mut, needle):
    c = real_contract()
    mut(c)
    publish(c2, c)
    with pytest.raises(LE.ExportError, match=needle):
        LE.export(LIGHT, root=c2, dry_run=True)


@pytest.mark.slow
def test_contract_republish_makes_limits_stale(c2):
    rep = LE.export(BRAIN, root=c2)
    c = real_contract()
    c["edge_parts"]["usb_c"]["v"]["axis_z"] = 5.5
    publish(c2, c)
    res = LV.validate_design_current(BRAIN, root=c2)
    assert not res.fresh and any("CAD source changed" in f["msg"] for f in res.freshness)
    assert not res.valid                                               # operational limits must be fresh (V12)
    rep2 = LE.export(BRAIN, root=c2)
    assert rep2["limits_id"] != rep["limits_id"]
    an = {a["role"]: a for a in load_json(c2 / rep2["file"])["cad_constraints"]["anchors"]}
    assert an["USB_C"]["constraint"]["z_axis"] == 5.5


@pytest.mark.slow
def test_published_contract_lifts_the_plan_only_blocker(c2):
    c = real_contract()
    c["status"] = "published"
    publish(c2, c)
    rep = LE.export(BRAIN, root=c2)
    assert rep["fit_status"] == "contract_published"
    res = LV.validate_design_current(BRAIN, root=c2)
    assert res.valid and "V15" not in {b["rule"] for b in res.blockers}


def test_repository_without_a_commit_is_refused(sandbox):
    (sandbox / CON).parent.mkdir(parents=True)
    for rel in (CON, SCH, SIDE):
        shutil.copyfile(REPO / rel, sandbox / rel)
    shutil.copytree(SYSTEM / "pcbsys", sandbox / SYS_REL / "pcbsys",
                    ignore=shutil.ignore_patterns("__pycache__", "tests"))
    lim = sandbox / "pcb" / BRAIN / "01_limits"
    lim.mkdir(parents=True)
    shutil.copyfile(psi_path(REPO, BRAIN), lim / "pcb_side_inputs.json")
    subprocess.run(["git", "-C", str(sandbox), "init", "-q"], check=True)
    with pytest.raises(LE.ExportError, match="no commit"):
        LE.export(BRAIN, root=sandbox, dry_run=True)


def test_real_contract_maps_readonly():
    """The live contract through the live pcb_side_inputs of both designs: mapped and rule-checked in memory, nothing
    written (the real tree needs no commit for this: the adapter is called directly)."""
    before = _tree(REPO)
    for d, board in ((BRAIN, "brain"), (LIGHT, "light")):
        psi = load_json(psi_path(REPO, d))
        cc, frames, transforms, describes, run_id, deps, extra = IF.adapter(
            design=d, psi=psi, overrides={}, root=REPO, family_rel=psi["cad_family"])
        assert run_id == "icefinder_contract_0_4_" + board and deps == DEPS
        assert extra["board"] == board and extra["fit_status"] == "plan_only"
        doc = copy.deepcopy(load_json(SYSTEM / "templates/limits.example.DemoBoard.json"))
        doc.update({"artifact_kind": "generated", "design_id": d, "cad_family": psi["cad_family"],
                    "describes": describes, "frames": frames,
                    "transforms": transforms, "cad_constraints": cc, "manufacturer_facts": psi["manufacturer_facts"],
                    "pcb_choices": psi["pcb_choices"], "proposed_cad_changes": psi["proposed_cad_changes"]})
        errs = sorted(LV.schema_validator(load_json(SYSTEM / "schemas/limits.schema.json")).iter_errors(doc),
                      key=lambda e: list(e.absolute_path))
        errs = [e for e in errs if list(e.absolute_path)[:1] != ["identity"]]     # identity = the exporter (needs a commit)
        assert not errs, [(list(e.absolute_path), e.message[:120]) for e in errs[:5]]
    assert _tree(REPO) == before


# ----------------------------------------------------------------------------- mapping code and bound input are deps

@pytest.mark.slow
def test_changed_adapter_source_makes_the_limits_stale(c2):
    """The adapter module is an identity module: editing the mapping code after an export is a V12 freshness failure."""
    LE.export(BRAIN, root=c2)
    assert LV.validate_design_current(BRAIN, root=c2).fresh
    p = c2 / ADAPTER_SRC
    p.write_bytes(p.read_bytes() + b"\n# edited after export\n")
    res = LV.validate_design_current(BRAIN, root=c2)
    assert not res.fresh
    assert any(f["rule"] == "V12" and ADAPTER_SRC in f["msg"] and "mapping code" in f["msg"] for f in res.freshness)


def test_mapping_reads_the_contract_only(c2):
    """The capacitor bank, cables, standoff keep-outs: all typed zones of the contract. No input file is read (the
    sandbox holds none) and none is an identity module."""
    assert not (c2 / FAM / "00_contract/inputs").exists()
    rep = LE.export(LIGHT, root=c2)
    mods = {m["path"] for m in load_json(c2 / rep["file"])["identity"]["modules"]}
    assert mods == set(DEPS)


@pytest.mark.slow
def test_keyhole_coverage_gap_is_refused(c2):
    """A 0.4 x 0.4 hole cut (by a zero-width keyhole slit) into every brain top zone that covers its point: between
    the old 0.5 mm grid points, found by the exact edge-split coverage test."""
    from pcbsys.limits_contract import point_in_polygon
    c = real_contract()
    bo = [tuple(q) for q in c["boards"]["brain"]["outline_xy"]["v"]]
    tops = [z for z in c["typed_zones"] if z["kind"] == "height_limit" and z["board"] == "brain" and z["side"] == "top"]
    hx, hy = next((x * 0.5 + 0.05, y * 0.5 + 0.05) for x in range(-40, 40) for y in range(-40, 40)
                  if all(point_in_polygon((x * 0.5 + 0.05 + dx, y * 0.5 + 0.05 + dy), bo) for dx in (0, 0.4) for dy in (0, 0.4)))
    hole = [[hx, hy], [hx, hy + 0.4], [hx + 0.4, hy + 0.4], [hx + 0.4, hy]]
    assert tops
    for z in c["typed_zones"]:
        if z["kind"] == "height_limit" and z["board"] == "brain" and z["side"] == "top":
            for pg in z["geometry"]["polygons"]:
                if point_in_polygon((hx + 0.2, hy + 0.2), [tuple(q) for q in pg]):
                    i = min(range(len(pg)), key=lambda k: math.hypot(pg[k][0] - hx, pg[k][1] - hy))
                    pg[i + 1:i + 1] = [[hx, hy]] + hole[1:] + [[hx, hy], list(pg[i])]
    publish(c2, c)
    with pytest.raises(LE.ExportError, match="missing coverage"):
        LE.export(BRAIN, root=c2, dry_run=True)
