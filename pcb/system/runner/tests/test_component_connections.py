"""Geometry and evidence tests on compact native schematic fixtures."""
import hashlib
import json
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from component_connections import ConnectionDataError, build_connections


def pin(number, name, x, y):
    return f'(pin passive line (at {x} {y} 0) (length 2.54) (name "{name}") (number "{number}"))'


def library(name, *units):
    return f'(symbol "Test:{name}" ' + ''.join(
        f'(symbol "{name}_{i}_1" {body})' for i, body in enumerate(units, 1)) + ')'


def placed(ref, name, x, y, angle=0, mirror=None, unit=1):
    mir = f'(mirror {mirror})' if mirror else ''
    return (f'(symbol (lib_id "Test:{name}") (at {x} {y} {angle}) {mir} (unit {unit}) '
            f'(property "Reference" "{ref}") (property "Value" "{name}"))')


def wire(a, b):
    return f'(wire (pts (xy {a[0]} {a[1]}) (xy {b[0]} {b[1]})))'


def label(name, x, y, kind="label"):
    return f'({kind} "{name}" (at {x} {y} 0))'


def source_part(name, pins, nc=()):
    return {"symbol": "Test:" + name, "value": name, "pins": pins, "nc_pins": list(nc)}


def write_fixture(tmp_path, libs, objects, manifest, paper='"User" 100 100'):
    native = tmp_path / "fixture.kicad_sch"
    native.write_text(f'(kicad_sch (version 20250114) (paper {paper}) (lib_symbols {libs}) {objects})', encoding="utf-8")
    truth = tmp_path / "source_manifest.json"
    truth.write_text(json.dumps(manifest), encoding="utf-8")
    return native, truth


def fixture(tmp_path, junction=False, cross_net="OTHER", tee=False):
    libs = library("Controller", pin("1", "IO6", -5, 0) + pin("2", "GND", 0, -5) + pin("3", "IO35", 5, 0))
    libs += library("Peer", pin("1", "P", 0, 0))
    objects = placed("U1", "Controller", 30, 30) + placed("R1", "Peer", 70, 70) + placed("R2", "Peer", 20, 40)
    objects += wire((25, 30), (10, 30)) + label("LED", 10, 30, "global_label")
    objects += wire((30, 35), (30, 45)) + label("GND", 30, 45, "hierarchical_label")
    objects += '(no_connect (at 35 30))' + label("LED", 70, 70)
    cross_start = (20, 30) if tee else (20, 20)
    objects += wire(cross_start, (20, 40)) + label(cross_net, 20, 40)
    if junction:
        objects += '(junction (at 20 30))'
    manifest = {"U1": source_part("Controller", {"1": "LED", "2": "GND"}, ["3"]),
                "R1": source_part("Peer", {"1": "LED"}), "R2": source_part("Peer", {"1": cross_net}),
                "OFF_SHEET": source_part("Peer", {"1": "LED"})}
    return write_fixture(tmp_path, libs, objects, manifest)


def test_undotted_crossing_not_a_connection_and_labels_find_remote_peers(tmp_path):
    native, truth = fixture(tmp_path)
    records = build_connections(native, truth, {"ref": "U1"})
    assert records[0] == {"pin": "1", "name": "IO6", "net": "LED", "at": [25, 30],
                          "unit": 1, "nc": False, "segments": [[[25, 30], [10, 30]]], "peers": ["R1"]}
    assert records[2] == {"pin": "3", "name": "IO35", "net": None, "at": [35, 30],
                          "unit": 1, "nc": True, "segments": [], "peers": []}
    # R1 is joined by a label, never by an invented straight line; off-sheet peers are omitted.
    assert len(records[0]["segments"]) == 1


@pytest.mark.parametrize("tee", [False, True])
def test_junction_or_t_endpoint_joins_wires_and_rejects_source_short(tmp_path, tee):
    native, truth = fixture(tmp_path, junction=not tee, tee=tee)
    with pytest.raises(ConnectionDataError, match="net mismatch"):
        build_connections(native, truth, {"ref": "U1"})


@pytest.mark.parametrize("tee", [False, True])
def test_valid_junction_and_t_endpoint_highlight_existing_branches(tmp_path, tee):
    native, truth = fixture(tmp_path, junction=not tee, cross_net="LED", tee=tee)
    result = build_connections(native, truth, {"ref": "U1"})[0]
    assert len(result["segments"]) == 2
    assert result["peers"] == ["R1", "R2"]


# Native reader loads rotation first, then mirrors in sheet axes. See KiCad's
# SCH_IO_KICAD_SEXPR_PARSER::parseSchSymbol and SCH_SYMBOL::SetOrientation.
@pytest.mark.parametrize("angle,mirror,endpoint", [
    (0, None, (45, 48)), (90, None, (48, 55)), (180, None, (55, 52)), (270, None, (52, 45)),
    (0, "x", (45, 52)), (90, "x", (48, 45)), (180, "x", (55, 48)), (270, "x", (52, 55)),
    (0, "y", (55, 48)), (90, "y", (52, 55)), (180, "y", (45, 52)), (270, "y", (48, 45)),
])
def test_rotated_mirrored_pin_geometry_is_in_paper_percent(tmp_path, angle, mirror, endpoint):
    native, truth = write_fixture(tmp_path, library("Rotated", pin("6", "IO6", -5, 2)),
                                  placed("U1", "Rotated", 50, 50, angle, mirror) + label("LED", *endpoint),
                                  {"U1": source_part("Rotated", {"6": "LED"})}, '"User" 200 100')
    record = build_connections(native, truth, {"ref": "U1"})[0]
    assert record["at"] == [endpoint[0] / 2, endpoint[1]]
    assert record["pin"] == "6" and record["name"] == "IO6"


def test_multiple_units_use_their_own_embedded_pin_geometry(tmp_path):
    native, truth = write_fixture(tmp_path, library("Dual", pin("1", "A", -5, 0), pin("2", "B", 5, 0)),
                                  placed("U1", "Dual", 20, 20, unit=1) + placed("U1", "Dual", 60, 60, unit=2)
                                  + label("FIRST", 15, 20) + label("SECOND", 65, 60),
                                  {"U1": source_part("Dual", {"1": "FIRST", "2": "SECOND"})})
    records = build_connections(native, truth, {"ref": "U1"})
    assert [(r["pin"], r["unit"], r["at"]) for r in records] == [("1", 1, [15, 20]), ("2", 2, [65, 60])]


@pytest.mark.parametrize("change,message", [
    ('(no_connect (at 35 30))', "no-connect mismatch"),
    ('(no_connect (at 35 30))|wire', "no-connect mismatch"),
    ('(no_connect (at 35 30))|connected', "net mismatch"),
])
def test_no_connect_evidence_must_agree_with_manifest(tmp_path, change, message):
    native, truth = fixture(tmp_path)
    text = native.read_text()
    if change.endswith("|wire"):
        text = text[:-1] + wire((35, 30), (40, 30)) + ')'
    elif change.endswith("|connected"):
        text = text[:-1] + '(no_connect (at 25 30)))'
    else:
        text = text.replace(change, '')
    native.write_text(text)
    with pytest.raises(ConnectionDataError, match=message):
        build_connections(native, truth, {"ref": "U1"})


def test_native_label_mismatch_is_not_overwritten_by_source_truth(tmp_path):
    native, truth = fixture(tmp_path)
    native.write_text(native.read_text().replace('(global_label "LED"', '(global_label "WRONG"'))
    with pytest.raises(ConnectionDataError, match="net mismatch"):
        build_connections(native, truth, {"ref": "U1"})


def test_pin_at_undotted_crossing_fails_as_ambiguous(tmp_path):
    native, truth = fixture(tmp_path)
    native.write_text(native.read_text().replace('(label "LED" (at 70 70 0))', '(label "LED" (at 20 30 0))'))
    with pytest.raises(ConnectionDataError, match="ambiguous undotted crossing"):
        build_connections(native, truth, {"ref": "U1"})


def test_source_hash_and_pin_metadata_are_bound(tmp_path):
    native, truth = fixture(tmp_path)
    metadata = {"ref": "U1", "symbol": "Test:Controller", "value": "Controller",
                "source_sha256": hashlib.sha256(native.read_bytes()).hexdigest(),
                "manifest_sha256": hashlib.sha256(truth.read_bytes()).hexdigest(),
                "pins": [{"pin": "1", "name": "IO6", "net": "LED", "why": "Drive LED data"},
                         {"pin": "2", "name": "GND", "net": "GND"},
                         {"pin": "3", "name": "IO35", "net": None}]}
    assert len(build_connections(native, truth, metadata)) == 3
    metadata["pins"][0]["net"] = "WRONG"
    with pytest.raises(ConnectionDataError, match="Stale pin metadata"):
        build_connections(native, truth, metadata)
    metadata["pins"][0]["net"] = "LED"
    native.write_text(native.read_text() + '\n')
    with pytest.raises(ConnectionDataError, match="Stale source_sha256"):
        build_connections(native, truth, metadata)


@pytest.mark.parametrize("record,message", [
    ({"ref": "UNKNOWN"}, "Unknown source component"),
    ({"ref": "U1", "symbol": "Wrong:Device"}, "Stale component symbol"),
    ({"ref": "U1", "pins": []}, "inventory mismatch"),
    ({"ref": "U1", "manifest_sha256": "0" * 64}, "Stale manifest_sha256"),
])
def test_unknown_or_stale_metadata_fails_explicitly(tmp_path, record, message):
    native, truth = fixture(tmp_path)
    with pytest.raises(ConnectionDataError, match=message):
        build_connections(native, truth, record)


# ------------------------------------------------------------------ r8.0: design-local copies, no_connect pins
def test_design_local_symbol_copy_is_the_same_part(tmp_path):
    """sch_hier writes typed copies / placeholders as <project>_local:<name>; the source keeps <lib>:<name>."""
    native, truth = fixture(tmp_path)
    native.write_text(native.read_text().replace('"Test:Controller"', '"Board_local:Controller"'))
    pins = build_connections(native, truth, {"ref": "U1"})
    assert [p["pin"] for p in pins] == ["1", "2", "3"]
    native.write_text(native.read_text().replace('"Board_local:Controller"', '"Board_local:Other"', 1))
    with pytest.raises(ConnectionDataError):
        build_connections(native, truth, {"ref": "U1"})
    import component_connections as cc
    assert cc.same_symbol("X_local:Controller", "Test:Controller") and not cc.same_symbol("X:Controller", "Test:Controller")
    assert not cc.same_symbol("X_local:", "Test:") and not cc.same_symbol(None, "Test:Controller")


def test_no_connect_typed_pin_needs_no_flag_but_other_pins_do(tmp_path):
    native, truth = fixture(tmp_path)
    text = native.read_text().replace('(no_connect (at 35 30))', '')
    native.write_text(text.replace('(pin passive line (at 5 0 0) (length 2.54) (name "IO35")',
                                   '(pin no_connect line (at 5 0 0) (length 2.54) (name "IO35")'))
    pins = build_connections(native, truth, {"ref": "U1"})
    assert next(p for p in pins if p["pin"] == "3")["nc"] is True
    native.write_text(text)                                   # passive pin without its NC flag still fails
    with pytest.raises(ConnectionDataError, match="no-connect mismatch"):
        build_connections(native, truth, {"ref": "U1"})
