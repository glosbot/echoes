"""G0-closing items: profile + rule file, rotations mechanism, STEP Z calibration."""

import copy
import json

import pytest

from pcbsys import cpl, hooks, rules_check, step_cal
from pcbsys.util import load_json, sha256_file

from conftest import REPO, SYSTEM


@pytest.fixture(autouse=True)
def real_repo(monkeypatch):
    monkeypatch.setenv("ECHOES_REPO_ROOT", str(REPO))


def test_profile_cites_captured_capabilities_page():
    prof = load_json(SYSTEM / "fab_rules/profiles.json")
    src = prof["capabilities_source"]
    if not src.get("snapshot") or not (REPO / src["snapshot"]).is_file():
        pytest.skip("the capabilities-page snapshot is not shipped; capture one and set snapshot / snapshot_sha256")
    assert src["url"] == "https://fab.example/capabilities/pcb-capabilities"
    assert sha256_file(REPO / src["snapshot"]) == src["snapshot_sha256"]
    html = (REPO / src["snapshot"]).read_text(encoding="utf-8", errors="replace")
    assert "0.09 / 0.09 mm" in html and "1.0/1.2/1.6/2.0" in html
    p = {x["id"]: x for x in prof["profiles"]}["fab_4l_std_1oz_v1"]
    assert p["thickness_set_mm"] == [0.8, 1.0, 1.2, 1.6, 2.0]
    # 0.8 is not confirmed for 4 layers: it must stay flagged for verification at quote
    prov = p["thickness_provenance"]
    assert "verify at quote" in prov["0.8"]
    assert set(prov) == {"1.0/1.2/1.6/2.0", "0.8"} and "1.0/1.2/1.6/2.0 mm" in prov["1.0/1.2/1.6/2.0"]
    assert (REPO / p["rule_file"]).is_file()
    v = p["design_values_mm"]
    assert v["track"] >= 0.09 and v["clearance"] >= 0.09 and v["annular_ring"] >= 0.15 and v["copper_to_edge"] >= 0.2


def test_rule_file_enforced_by_kicad():
    r = rules_check.check_profile(write=False)
    assert r["pass"], r
    assert "track_width" in r["cases"]["track_width"]["with_rules"]["types"]


# ------------------------------------------------------------------ rotations

def test_rotations_file_valid_and_nothing_verified_without_evidence():
    idx = cpl.load_rotations(root=REPO)
    assert idx and all(e["status"] == "NOT_VERIFIED" for e in idx.values())


def _rot_doc(entry):
    return {"schema_id": "echoes.pcb.cpl_rotations", "schema_version": "1.0.0", "convention": "x", "entries": [entry]}


VERIFIED = {"supplier_pn": "C1", "footprint": "SOT-23", "status": "VERIFIED", "rotation_offset_deg": 180,
            "rotation_offset_bottom_deg": None, "offset_xy_mm": [0.5, 0.0],
            "evidence": {"source": "reports/fab_preview_C1.png", "source_sha256": "0" * 64,
                         "verified_at": "2026-09-22", "verified_by": "test"}}


def test_rotation_correction_applied(tmp_path):
    p = tmp_path / "r.json"
    p.write_text(json.dumps(_rot_doc(VERIFIED)))
    idx = cpl.load_rotations(p, root=REPO)
    rows = cpl.apply([{"designator": "Q1", "supplier_pn": "C1", "footprint": "Package_TO_SOT_SMD:SOT-23", "x": 1.0,
                       "y": 2.0, "rot": 270, "side": "top"},
                      {"designator": "Q2", "supplier_pn": "C9", "footprint": "SOT-23", "x": 0, "y": 0, "rot": 90,
                       "side": "top"}], idx)
    assert rows[0]["correction"] == "VERIFIED" and rows[0]["cpl_rot"] == 90.0
    assert (rows[0]["cpl_x"], rows[0]["cpl_y"]) == (1.0, 1.5)       # 0.5 mm along the part x at 270 deg
    assert rows[1]["correction"] == "NOT_VERIFIED" and rows[1]["cpl_rot"] == 90
    assert cpl.summary(rows)["not_verified"] == ["Q2"]


@pytest.mark.parametrize("mut", ["bool_offset", "verified_no_source", "verified_null_offset", "dup"])
def test_rotation_entries_without_evidence_rejected(tmp_path, mut):
    e = copy.deepcopy(VERIFIED)
    doc = _rot_doc(e)
    if mut == "bool_offset":
        e["rotation_offset_deg"] = True
    elif mut == "verified_no_source":
        e["evidence"]["source"] = None
    elif mut == "verified_null_offset":
        e["rotation_offset_deg"] = None
    else:
        doc["entries"].append(copy.deepcopy(e))
    p = tmp_path / "r.json"
    p.write_text(json.dumps(doc))
    with pytest.raises(cpl.RotationsError):
        cpl.load_rotations(p, root=REPO)


# ------------------------------------------------------------------ STEP Z

def test_step_z_calibration_1p2(tmp_path):
    try:
        step_cal.step_python()
    except hooks.ToolMissing as exc:
        pytest.fail(str(exc))
    r = step_cal.measure(1.2, tmp_path)
    assert not r["problems"], r
    assert abs(r["measured_step_z_of_board_top_mm"] - 1.15) < 1e-3
    assert abs(r["measured_step_z_of_board_bottom_mm"] + 0.04) < 1e-3


def test_step_z_report_on_record():
    reps = sorted((SYSTEM / "calibration").glob("*_step_z.json"))
    if not reps:
        pytest.skip("no STEP Z calibration report in this checkout (run `pcbsys step-cal`)")
    rep = load_json(reps[-1])
    assert rep["pass"] and {r["thickness_mm"] for r in rep["results"]} == {1.0, 1.2, 1.6, 2.0}
