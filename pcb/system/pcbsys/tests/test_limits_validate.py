import copy
import json

import pytest

from pcbsys import identity, limits_validate as LV
from pcbsys.util import atomic_write_json, sha256_file

from conftest import REPO, SYS_REL, SYSTEM


def rules(res):
    return {e["rule"] for e in res.errors}


def reid(doc, root):
    return identity.reidentify(doc, sha256_file(root / SYS_REL / "schemas/limits.schema.json"))


# ------------------------------------------------------------------ positive controls

@pytest.mark.parametrize("name", ["limits.example.DemoBoard.json"])
def test_templates_valid_against_current_schema(name):
    res = LV.validate_file(SYSTEM / "templates" / name, root=REPO)
    assert res.valid, res.errors
    assert {"V1", "V2", "V3", "V5", "V06", "V7", "V9", "V14"} <= {c.split(" ")[0] for c in res.checked}


def test_strict_formats_registered_and_strict():
    fc = LV.format_checker()
    assert fc.conforms("2026-09-22T19:00:00-07:00", "date-time")
    assert not fc.conforms("2026-02-30T19:00:00Z", "date-time")        # calendar
    assert not fc.conforms("2026-09-22T19:00:00", "date-time")         # no timezone
    assert not fc.conforms("2026-09-22T24:00:00Z", "date-time")
    assert not fc.conforms("2026-13-01", "date")


# ------------------------------------------------------------------ template masquerading

def test_template_as_current_json_is_refused(sandbox, demo_doc):
    lim = sandbox / "pcb/TestBoard/01_limits"
    doc = dict(demo_doc, design_id="TestBoard")
    doc = reid(doc, sandbox)
    atomic_write_json(lim / (doc["identity"]["limits_id"] + ".json"), doc)
    atomic_write_json(lim / "current.json", doc)
    res = LV.validate_design_current("TestBoard", root=sandbox)
    assert not res.valid
    assert any("template masquerading" in e["msg"] for e in res.errors)


def test_template_relabelled_generated_is_schema_invalid(sandbox, demo_doc):
    doc = copy.deepcopy(demo_doc)
    doc["artifact_kind"] = "generated"          # claim stays illustrative_only, exporter null
    res = LV.validate_doc(reid(doc, sandbox), root=sandbox, operational=True)
    assert not res.valid and "schema" in rules(res)


def test_missing_current_json_is_not_valid(sandbox):
    res = LV.validate_design_current("TestBoard", root=sandbox)
    assert not res.valid and "no current.json" in res.errors[0]["msg"]


# ------------------------------------------------------------------ invalid limits (arithmetic rules)

def _mut(doc, fn):
    d = copy.deepcopy(doc)
    fn(d)
    return d


MUTATIONS = {
    "V1_thickness": (lambda d: d["cad_constraints"]["board"].__setitem__("z_top", d["cad_constraints"]["board"]["z_top"] + 0.1), "V1"),
    "V1_hole_keepout": (lambda d: d["cad_constraints"]["holes"][0].__setitem__("keepout_dia_mm", 0.1), "V1"),
    "V2_clockwise": (lambda d: d["cad_constraints"]["cutouts"][0].__setitem__("polygon", d["cad_constraints"]["cutouts"][0]["polygon"][::-1]), "V2"),
    "V2_closed_ring": (lambda d: d["cad_constraints"]["cutouts"][0]["polygon"].append(list(d["cad_constraints"]["cutouts"][0]["polygon"][0])), "V2"),
    "V3_cutout_outside": (lambda d: d["cad_constraints"]["cutouts"][0].__setitem__("polygon", [[100, 100], [110, 100], [110, 110], [100, 110]]), "V3"),
    "V4_height": (lambda d: d["cad_constraints"]["height_envelopes"][0].__setitem__("available_height_mm", 9.0), "V4"),
    "V4_coverage": (lambda d: d["cad_constraints"].__setitem__("height_envelopes", [e for e in d["cad_constraints"]["height_envelopes"] if e["side"] != "top"] + [dict(d["cad_constraints"]["height_envelopes"][0], id="tiny", side="top", polygon=[[0, 0], [1, 0], [1, 1], [0, 1]], z_limit_abs=d["cad_constraints"]["board"]["z_top"] + 1, available_height_mm=1.0)]), "V4"),
    "V5_layer": (lambda d: d["cad_constraints"]["keepouts"][0].__setitem__("layers", ["In3.Cu"]), "V5"),
    "V6_dup_role": (lambda d: d["cad_constraints"]["anchors"].append(copy.deepcopy(d["cad_constraints"]["anchors"][0])), "V06"),
    "V9_choice_contradicts": (lambda d: d["pcb_choices"].append({"id": "t", "decision_id": "X", "key": "layer_count", "value": 2, "rationale": "x"}), "V9"),
    "V14_abs_path": (lambda d: d["identity"]["modules"].__setitem__(0, {"path": "C:/abs/x.py", "sha256": "0" * 64}), "V14"),
}


@pytest.mark.parametrize("case", sorted(MUTATIONS))
def test_invalid_limits_rejected(sandbox, demo_doc, case):
    fn, rule = MUTATIONS[case]
    doc = reid(_mut(demo_doc, fn), sandbox)          # identity consistent: only the rule fails
    res = LV.validate_doc(doc, root=sandbox, sources=False)
    assert not res.valid
    assert rule in rules(res), res.errors


def test_V7_tampered_identity(sandbox, demo_doc):
    doc = reid(demo_doc, sandbox)
    doc["cad_constraints"]["board"]["layer_count"] = 4        # unchanged value: still consistent
    assert LV.validate_doc(doc, root=sandbox, sources=False).valid
    doc["transforms"]["kicad"]["note"] = "edited after hashing"
    res = LV.validate_doc(doc, root=sandbox, sources=False)
    assert "V7" in rules(res)


def test_V7_schema_hash_must_match_bytes(sandbox, demo_doc):
    doc = identity.reidentify(demo_doc, "a" * 64)
    assert "V7" in rules(LV.validate_doc(doc, root=sandbox, sources=False))


@pytest.mark.parametrize("stamp_", ["2026-09-22T19:00:00", "2026-02-30T10:00:00Z"])
def test_bad_exported_at_rejected(sandbox, demo_doc, stamp_):
    doc = copy.deepcopy(demo_doc)                    # generated branch: exported_at is a string
    doc["artifact_kind"] = "generated"
    doc["describes"] = {"claim": "parameters_only", "source_function": "x check=True"}
    doc["identity"].update(exporter={"path": "a.py", "sha256": "0" * 64, "version": "t"},
                           pcb_side_inputs_sha256="0" * 64, exported_at="2026-09-22T10:00:00Z")
    assert LV.validate_doc(reid(doc, sandbox), root=sandbox, sources=False).valid
    doc["identity"]["exported_at"] = stamp_
    res = LV.validate_doc(reid(doc, sandbox), root=sandbox, sources=False)
    assert any("exported_at" in e["msg"] for e in res.errors), res.errors


def test_V8_matches_built_document_fails_closed(sandbox, demo_doc):
    doc = copy.deepcopy(demo_doc)
    doc["artifact_kind"] = "generated"
    doc["describes"] = {"claim": "matches_built_document", "source_function": "x check=True",
                        "fusion_evidence": {"owned_document_token": "t", "build_job_id": "1", "probe_job_id": "2",
                                            "probe_report_sha256": "0" * 64, "build_report_path": "r/b.json",
                                            "probe_report_path": "r/p.json", "build_report_sha256": "0" * 64}}
    doc["identity"].update(exporter={"path": "a.py", "sha256": "0" * 64, "version": "t"},
                           pcb_side_inputs_sha256="0" * 64, exported_at="2026-09-22T10:00:00Z")
    res = LV.validate_doc(reid(doc, sandbox), root=sandbox, sources=False)
    assert "V8" in rules(res)


def test_unsupported_schema_version(sandbox, demo_doc):
    doc = dict(demo_doc, schema_version="2.0.0")
    assert not LV.validate_doc(doc, root=sandbox).valid


def test_cad_link_embedded_example_status():
    """Documents the known state of the design-owned embedded example (schema 2.0.0)."""
    p = REPO / "tmp/pcb-review-20260922/contract2_1_pending/board_embedded.original.json"
    if not p.is_file():
        pytest.skip("review aid not present")
    res = LV.validate_file(p, root=REPO)
    assert not res.valid
