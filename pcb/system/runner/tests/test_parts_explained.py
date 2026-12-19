"""Parts, explained: every part of the bound build gets a plain-language card, or the layer says loudly why not."""
import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import parts_explained as pe  # noqa: E402
import review_report as rr  # noqa: E402
from test_schematics_dashboard import fixture_progress, view_data  # noqa: E402

MANIFEST = "02_circuit/build/source_manifest.json"


def entry(ref, value, **extra):
    item = {"ref": ref, "group": "Controller, reset and buttons", "kind": "Resistor", "value": value,
            "plain_name": "Pull-up for the <BOOT> pin", "what_it_does": "Holds GPIO0 high.",
            "why_it_is_here": "The ESP32 would start in programming mode.", "analogy": "Like a door spring.",
            "value_meaning": "10 kΩ lets only a trickle through.", "connected_to": "Between 3.3 V and GPIO0.",
            "can_it_be_removed": "No: normal start needs it.", "evidence": "Line catalogue: S20"}
    item.update(extra)
    return item


def write(root, components, manifest=None):
    manifest = manifest or {"R17": {"value": "10k 1%", "pins": {}}, "C12": {"value": "1uF 25V", "pins": {}}}
    path = root / MANIFEST
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest), encoding="utf-8")
    record = {"schema": "echoes.pcb.component_explanations/1",
              "sources": [{"path": MANIFEST, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}],
              "groups": ["Controller, reset and buttons"], "components": components}
    (root / "reports").mkdir(exist_ok=True)
    (root / "reports" / "component_explanations.json").write_text(json.dumps(record), encoding="utf-8")


def complete(root):
    write(root, [entry("R17", "10k 1%"), entry("C12", "1uF 25V", kind="Capacitor", analogy="")])


def test_fixture_cards_rendered_with_primer_search_and_beginner_toggle(tmp_path):
    progress = fixture_progress(tmp_path)
    complete(tmp_path)
    text = rr.schematics_section(view_data(tmp_path, progress), None, [], {}, [])
    assert text.index("id=parts-explained") > text.index("schematic-group-navigation")   # after the drawings
    assert re.findall(r'<article class=pe-card id="pe-(\w+)"', text) == ["C12", "R17"]   # natural ref order
    assert re.findall(r'data-pe-ref="(\w+)"', text) == ["C12", "R17"]
    card = text[text.index('id="pe-R17"'):]
    card = card[:card.index("</article>")]
    for label in ("What it does", "Why it is here", "Think of it like", "Where it connects", "Could we remove it?"):
        assert "<dt>%s</dt>" % label in card
    assert "class=pe-adv><dt>What the number means" in card and "class=pe-adv><dt>Where this comes from" in card
    assert "Pull-up for the &lt;BOOT&gt; pin" in card and "<BOOT>" not in text                 # escaped
    assert "Think of it like" not in text[text.index('id="pe-C12"'):text.index('id="pe-R17"')]  # optional analogy
    assert "pe-beginner-toggle" in card and 'id=pe-search' in text and 'id=pe-group' in text
    assert "Show on the drawing" not in card        # the fixture sheets carry no marks: no guessed drawing link
    assert "no acknowledgement" in text


def test_show_on_drawing_uses_the_current_sheet_that_carries_the_part():
    res = {"exists": True, "errors": [], "notices": [], "groups": [], "entries": [entry("R17", "10k 1%")]}
    assert '<button type=button data-sheet="2" data-part="R17">Show on the drawing</button>' in pe.section(res, {"R17": 2})


def test_primer_explains_six_kinds_and_three_patterns_with_inline_svgs():
    text = pe.primer()
    for kind in ("Resistor (R)", "Capacitor (C)", "Inductor (L)", "Diode (D)", "Transistor (Q)", "Regulator"):
        assert "<b>%s" % kind in text
    assert all(len(rows) == 5 for _, rows in pe.KINDS)
    assert re.findall(r'data-pattern="(\w+)"', text) == ["pull", "decouple", "divider"]
    assert text.count("<svg class=pe-svg") == 3 and text.count("role=img aria-label=") == 3
    assert "https://" not in text and "url(" not in text


def test_missing_ref_is_reported_loudly_and_no_partial_set_is_shown(tmp_path):
    write(tmp_path, [entry("R17", "10k 1%")])
    res = rr.part_explanations(tmp_path)
    assert res["errors"][0] == "No explanation for 1 part of the current build: C12" and not res["entries"]
    text = pe.section(res)
    assert "role=alert" in text and "switched off" in text and "C12" in text and "pe-card id=" not in text
    assert "pe-primer" in text                                                   # the primer still helps


@pytest.mark.parametrize("bad", ["stale_value", "extra_ref", "duplicate", "empty_field", "changed_build", "schema"])
def test_stale_or_incomplete_explanations_switch_the_cards_off(tmp_path, bad):
    complete(tmp_path)
    path = tmp_path / "reports" / "component_explanations.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    if bad == "stale_value":
        record["components"][0]["value"] = "4.7k 1%"
    elif bad == "extra_ref":
        record["components"].append(entry("R99", "1k"))
    elif bad == "duplicate":
        record["components"].append(entry("R17", "10k 1%"))
    elif bad == "empty_field":
        record["components"][0]["why_it_is_here"] = " "
    elif bad == "schema":
        record["schema"] = "echoes.pcb.component_explanations/0"
    path.write_text(json.dumps(record), encoding="utf-8")
    if bad == "changed_build":
        (tmp_path / MANIFEST).write_text(json.dumps({"R17": {"value": "10k 1%"}}), encoding="utf-8")
    res = rr.part_explanations(tmp_path)
    assert res["errors"] and not res["entries"], res


def test_changed_provenance_file_is_a_notice_not_a_silent_pass(tmp_path):
    complete(tmp_path)
    path = tmp_path / "reports" / "component_explanations.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    (tmp_path / "00_intent").mkdir()
    (tmp_path / "00_intent" / "spec.md").write_text("old", encoding="utf-8")
    record["sources"].append({"path": "00_intent/spec.md", "sha256": "0" * 64})
    path.write_text(json.dumps(record), encoding="utf-8")
    res = rr.part_explanations(tmp_path)
    assert not res["errors"] and len(res["entries"]) == 2 and res["notices"]
    assert "Written against an earlier copy" in pe.section(res)


def test_absent_file_says_so(tmp_path):
    res = rr.part_explanations(tmp_path)
    assert not res["exists"] and "No plain-language part explanations yet" in pe.section(res)


def test_page_carries_the_panel_script_only_with_the_panel(tmp_path):
    progress = fixture_progress(tmp_path)
    complete(tmp_path)
    assert "id=parts-explained" in rr.schematics_section(view_data(tmp_path, progress), None, [], {}, [])
    assert "echoes:part" in pe.JS and "echoes:part" in rr.VIEWER_JS and 'getElementById("pe-"+ref)' in rr.VIEWER_JS
    assert "dataset.part" in rr.VIEWER_JS                                        # "Show on the drawing" selects it


@pytest.mark.parametrize("script", [pe.JS], ids=["parts_explained"])
def test_parts_javascript_parses(script):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is unavailable for JavaScript syntax validation")
    result = subprocess.run([node, "--check"], input=script, text=True, encoding="utf-8", capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr
