"""Current schematic artifacts must be bound to their inputs, never to old approvals."""
import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import review_report as rr
from test_approvals import D, sb  # noqa: F401 - sandbox fixture, no real tool/device use


def fixture_progress(root):
    def artifact(path, content):
        destination = root / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        return hashlib.sha256(content).hexdigest()

    source_input = "02_circuit/src/circuit.py"
    source_hash = artifact(source_input, b"# Current engineering source\n")
    pdf = "02_circuit/build/sch/schematic.pdf"
    pdf_hash = artifact(pdf, b"%PDF-1.7 fixture only")
    progress = {"schema": "echoes.pcb.schematic_progress/1", "revision": "r7.0",
                "status": "Engineering draft", "detail": "Power and navigation remain provisional.",
                "inputs": [{"path": source_input, "sha256": source_hash}], "views": []}
    for n, (group, title) in enumerate(rr.SCHEMATIC_GROUPS, 1):
        source = f"02_circuit/sheets/0{n}_{group}.kicad_sch"
        image = f"02_circuit/build/sch/svg/0{n}_{group}.svg"
        source_hash = artifact(source, b'(kicad_sch (paper "A4") (title_block (rev "r7.0")))')
        image_hash = artifact(image, ('<svg xmlns="http://www.w3.org/2000/svg" width="297" height="210">'
                                       f'<title>{group}</title></svg>').encode())
        progress["views"].append({"id": group, "group": group, "title": title,
                                  "revision": "r7.0", "status": "Generated draft - not review ready",
                                  "detail": "Checks still pending", "source": source,
                                  "source_sha256": source_hash, "image": image, "image_sha256": image_hash,
                                  "pdf": pdf, "pdf_sha256": pdf_hash, "pdf_page": n + 1})
    return progress


def view_data(root, progress):
    return {"dir": root, "design": "Fixture", "schematic_progress": progress,
            "annotations": {}, "lines": {}, "previews": []}


def test_bound_current_views_show_large_sheets_and_no_inherited_ack(tmp_path):
    progress = fixture_progress(tmp_path)
    progress["views"][0]["review_points"] = ["Hold BOOT, then tap RESET.", "MODE <button> is separate."]
    store = []
    text = rr.schematics_section(view_data(tmp_path, progress), None,
                                 [{"status": "acknowledged", "path": progress["views"][0]["source"]}], {}, store)
    assert len(store) == 3 and text.count('class="sheet schematic-large"') == 3
    assert re.findall(r'data-schematic-group="([^"]+)"', text) == ["controller", "power", "navigation"]
    assert 'aria-controls="schematic-group-controller" aria-selected="true"' in text
    assert 'aria-labelledby="schematic-tab-power" hidden' in text
    assert "data:image/svg+xml;base64," in text and 'Open PDF · page 2' in text
    assert "Generated draft - not review ready" in text and "historical acknowledgements do not apply" in text
    assert "acknowledged" not in text and "G3" not in text
    assert [row["file"] for row in store] == [row["source"] for row in progress["views"]]
    assert 'href="#lines"' in text and "Open full screen" in text
    assert "Hold BOOT, then tap RESET." in text and "MODE &lt;button&gt; is separate." in text


@pytest.mark.parametrize("target", ["input", "source", "image", "pdf"])
def test_changed_binding_cannot_be_displayed_as_current_ready(tmp_path, target):
    progress = fixture_progress(tmp_path)
    progress["status"] = progress["views"][0]["status"] = "Ready for owner review"
    relative = progress["inputs"][0]["path"] if target == "input" else progress["views"][0][target]
    path = tmp_path / relative
    path.write_bytes(path.read_bytes() + b"\nchanged")
    views, _ = rr.current_schematic_views(view_data(tmp_path, progress))
    assert views[0]["problems"] and "uri" not in views[0] and "pdf_href" not in views[0]
    store = []
    text = rr.schematics_section(view_data(tmp_path, progress), None, [], {}, store)
    assert "Source/artifact binding failed" in text and "Unavailable · evidence mismatch" in text
    assert "Ready for owner review" not in text
    assert all(row["file"] != progress["views"][0]["source"] for row in store)


def test_native_revision_must_match_declared_revision(tmp_path):
    progress = fixture_progress(tmp_path)
    progress["views"][0]["revision"] = "r8.0"
    views, _ = rr.current_schematic_views(view_data(tmp_path, progress))
    assert "revision does not match" in " ".join(views[0]["problems"])
    assert "uri" not in views[0]


@pytest.mark.parametrize("path", ["../outside.svg", "C:/outside.svg", "/outside.svg", "..\\outside.svg"])
def test_artifact_paths_cannot_escape_design(tmp_path, path):
    progress = fixture_progress(tmp_path)
    progress["views"][0]["image"] = path
    views, _ = rr.current_schematic_views(view_data(tmp_path, progress))
    assert views[0]["problems"] and "uri" not in views[0]


def test_missing_inputs_or_missing_views_are_not_ready(tmp_path):
    progress = fixture_progress(tmp_path)
    progress["inputs"] = []
    views, errors = rr.current_schematic_views(view_data(tmp_path, progress))
    assert errors and all("uri" not in row for row in views)
    progress["views"] = []
    assert "No generated views are recorded" in rr.current_schematic_views(view_data(tmp_path, progress))[1]


def test_historical_sheets_only_in_collapsed_schematics_panel(sb):
    sb.preview("20250923_decision_schematic_r1_0", "owner_decision")
    progress = fixture_progress(sb.ddir)
    (sb.ddir / "reports" / "schematic_progress.json").write_text(json.dumps(progress), encoding="utf-8")
    _, body = rr.page(rr.load(D))
    current = body[body.index("id=panel-schematics"):body.index("id=panel-validation")]
    review = body[body.index("id=panel-review"):body.index("id=panel-placement")]
    assert "ESP32 + USB + buttons" in current and "Earlier sealed circuit · r1.0" in current
    assert '<details class=schematic-history id=schematic-history>' in current
    assert 'data-sheet="' not in review and 'href="#sheets"' in review
    assert "They do not validate the newer r7.0 drawings" in review
    assert "Sheet acknowledgements belong to the sealed r1.0 preview" in review
    assert "sheets you acknowledged · sealed r1.0" in review
    assert body.count('type="application/json" id=sheet-data') == 1
    blob = re.search(r'id=sheet-data>(.*?)</script>', body, re.S).group(1)
    images = json.loads(blob)
    assert len(images) == 7 and len({entry["img"] for entry in images}) == 7
    assert images[0]["file"] == progress["views"][0]["source"]
    assert 'document.dispatchEvent(new CustomEvent("echoes:navigate",{detail:x.id}))' in body
    assert "closest('[role=tabpanel][data-tab]')" in body
    assert 'history.replaceState(null,"","#schematics/"+key)' in body
    assert 'schematics\\/(controller|power|navigation)' in body


def test_unknown_group_is_reported_not_silently_hidden(tmp_path):
    progress = fixture_progress(tmp_path)
    progress["views"][0]["group"] = "typo"
    text = rr.schematics_section(view_data(tmp_path, progress), None, [], {}, [])
    assert "View must belong to controller, power or navigation" in text
    assert "generated sheet pending" in text


@pytest.mark.parametrize("key", ["02_circuit/sheets/01_controller_usb_buttons.kicad_sch",
                                  "sheets/01_controller_usb_buttons.kicad_sch",
                                  "01_controller_usb_buttons"])
def test_current_sheet_annotations_accept_full_path_or_stem(key):
    note = {"purpose": "Native USB and buttons", "parts": {"SW3": {"what": "MODE button"}}}
    assert rr.sheet_note({"sheets": {key: note}},
                         "02_circuit/sheets/01_controller_usb_buttons.kicad_sch", "Fixture") == note


@pytest.mark.parametrize("script", [rr.VIEWER_JS, rr.SCHEMATICS_JS, rr.TABS_JS],
                         ids=["viewer", "schematics", "tabs"])
def test_schematic_navigation_javascript_parses(script):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is unavailable for JavaScript syntax validation")
    result = subprocess.run([node, "--check"], input=script, text=True,
                            encoding="utf-8", capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_click_boxes_follow_native_units_rotation_and_mirror(tmp_path):
    sheet = tmp_path / "geometry.kicad_sch"
    sheet.write_text('''(kicad_sch (paper "User" 100 100)
      (lib_symbols (symbol "Test:Multi"
        (property "Reference" "U" (at 900 900 0))
        (symbol "Multi_1_1" (rectangle (start 0 0) (end 4 2))
          (pin input line (at 700 700 0) (length 2)))
        (symbol "Multi_2_1" (circle (center 2 0) (radius 1)))
        (symbol "Multi_1_2" (rectangle (start 800 800) (end 900 900)))))
      (symbol (lib_id "Test:Multi") (at 20 30 90) (unit 1)
        (property "Reference" "U1" (at 20 25 0)) (property "Value" "Multi"))
      (symbol (lib_id "Test:Multi") (at 60 40 0) (mirror y) (unit 2)
        (property "Reference" "U1" (at 60 35 0)))
      (symbol (lib_id "Unknown") (at 5 5 0) (unit 1)
        (property "Reference" "R1" (at 5 4 0)) (property "Value" "10k"))
      (symbol (lib_id "Test:Multi") (at 10 10 0) (unit 1)
        (property "Reference" "#PWR01" (at 10 10 0))))''', encoding="utf-8")
    paper, parts = rr.sheet_parts(sheet)
    assert paper == (100, 100)
    assert [p["ref"] for p in parts] == ["R1", "U1"]
    assert parts[0]["boxes"] == []  # Unknown body still has an accurate reference marker.
    assert parts[1]["boxes"] == [[17.3, 25.3, 3.4, 5.4], [56.3, 38.3, 3.4, 3.4]]
    assert len(parts[1]["anchors"]) == 2
    marks = rr.part_marks(parts, {"parts": {"U1": {"what": "Control", "why": "Run firmware"}}})
    assert marks[1]["boxes"] == parts[1]["boxes"]
    assert marks[1]["why"] == "Run firmware"


def layer_fixture(root, monkeypatch):
    import component_connections as cc
    progress = fixture_progress(root)
    source = progress["views"][0]["source"]
    manifest = "reports/source_manifest.json"
    (root / "reports").mkdir(exist_ok=True)
    (root / manifest).write_text(json.dumps({"U1": {"mpn": "ESP32", "pins": {"6": "LED_DATA"}}}), encoding="utf-8")
    sources = [{"path": p, "sha256": hashlib.sha256((root / p).read_bytes()).hexdigest()} for p in (source, manifest)]
    pin = {"pin": "6", "name": "IO6", "gpio": "GPIO6", "net": "LED_DATA", "role": "LED data",
           "why": "Controls the lights", "status": "connected"}
    connections = {"schema": "echoes.pcb.component_connections/1", "sources": sources,
                   "components": [{"ref": "U1", "title": "ESP32 pins", "pins": [pin]}]}
    labels = {"schema": "echoes.pcb.component_labels/1", "sources": sources,
              "components": {"U1": {"name": "Pattern controller", "type": "Microcontroller module", "mpn": "ESP32"}}}
    for name, value in (("component_connections", connections), ("component_labels", labels)):
        (root / "reports" / (name + ".json")).write_text(json.dumps(value), encoding="utf-8")
    native_pin = dict(pin)
    monkeypatch.setattr(cc, "build_connections", lambda *args: [dict(native_pin, at=[10, 20], segments=[], peers=[])])
    return progress, connections, labels


def test_optional_pin_layer_and_part_labels_are_source_checked(tmp_path, monkeypatch):
    progress, _, _ = layer_fixture(tmp_path, monkeypatch)
    marks = [{"ref": "U1", "what": "Controller"}]
    layers, errors = rr.schematic_layer_data(tmp_path, progress["views"][0]["source"], marks)
    assert not errors and len(layers) == 1
    assert layers[0]["pins"][0]["why"] == "Controls the lights"
    assert marks[0]["type"] == "Microcontroller module" and marks[0]["mpn"] == "ESP32"
    # A changed explanation source suppresses the layer, not the correctly bound base drawing.
    (tmp_path / "reports/source_manifest.json").write_text("{}", encoding="utf-8")
    views, errors = rr.current_schematic_views(view_data(tmp_path, progress))
    assert not errors and "uri" in views[0]
    assert views[0]["layer_errors"] and not views[0]["connections"]


@pytest.mark.parametrize("bad", ["mpn", "net", "missing_reason", "duplicate_pin"])
def test_pin_layer_rejects_inaccurate_or_incomplete_explanations(tmp_path, monkeypatch, bad):
    progress, connections, labels = layer_fixture(tmp_path, monkeypatch)
    if bad == "mpn":
        labels["components"]["U1"]["mpn"] = "WRONG-PART"
        path, record = "component_labels", labels
    else:
        pin = connections["components"][0]["pins"][0]
        if bad == "net":
            pin["net"] = "WRONG-NET"
        elif bad == "missing_reason":
            pin["why"] = ""
        else:
            connections["components"][0]["pins"].append(dict(pin))
        path, record = "component_connections", connections
    (tmp_path / "reports" / (path + ".json")).write_text(json.dumps(record), encoding="utf-8")
    marks = [{"ref": "U1"}]
    layers, errors = rr.schematic_layer_data(tmp_path, progress["views"][0]["source"], marks)
    assert errors
    if bad == "mpn":
        assert "mpn" not in marks[0]
    else:
        assert not layers
