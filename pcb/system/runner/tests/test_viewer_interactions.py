"""Execute the shipped viewer callbacks with an event-capable DOM double.

These tests do not restate renderer source strings: they dispatch user gestures
and inspect selection, scroll requests and image transforms. No browser/device,
network access or external npm package is needed.
"""
import json
import pathlib
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import review_report as rr


@pytest.mark.parametrize("case", [
    "list_selection_and_explanations",
    "multi_unit_focus",
    "marker_and_body_selection",
    "keyboard_canvas_selection",
    "right_button_pan",
    "drag_is_not_selection",
    "pinch_is_not_selection",
    "cancel_is_not_selection",
    "sheet_switch_resets_state",
    "marker_only_focus",
    "readable_names_and_copy_controls",
    "copy_name_success",
    "copy_fallback_success",
    "copy_failure_feedback",
    "copy_without_mpn",
    "connection_layer_switch_and_return",
    "connection_pin_selection_and_empty_net",
    "connection_layer_reopen_defaults_and_unavailable_sheet",
])
def test_viewer_gestures(case):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for the viewer callback behavioral tests")
    harness = pathlib.Path(__file__).with_name("viewer_interactions_harness.cjs")
    result = subprocess.run(
        [node, str(harness)], input=json.dumps({"script": rr.VIEWER_JS, "case": case}),
        text=True, encoding="utf-8", capture_output=True, timeout=15,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"PASS {case}" in result.stdout
