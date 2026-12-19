"""fab_4l_fine_1oz_v1: the std profile plus FP_ rule-area relaxations, additive only."""
import json
import pathlib
import shutil

from conftest import SYSTEM
from pcbsys import hooks, rules_check

RULES = SYSTEM / "fab_rules"
SCRIPTS = SYSTEM / "pcbsys/kicad_scripts"


def _profiles():
    return {p["id"]: p for p in json.loads((RULES / "profiles.json").read_text(encoding="utf-8"))["profiles"]}


def test_fine_profile_extends_std_unchanged():
    prof = _profiles()
    std, fine = prof["fab_4l_std_1oz_v1"], prof["fab_4l_fine_1oz_v1"]
    assert std["rule_file"].endswith("fab_4l_std_1oz_v1.kicad_dru")
    assert fine["extends"] == "fab_4l_std_1oz_v1"
    for k in ("design_values_mm", "vendor_minimums_mm", "thickness_set_mm", "layer_count", "finish"):
        assert fine[k] == std[k], k
    fp = fine["fine_pitch_areas"]["design_values_mm"]
    assert fp["track"] >= 0.09 and fp["clearance"] >= 0.09          # vendor multilayer 1 oz 0.09 / 0.09
    assert fp["via_diameter"] >= 0.45 and fp["via_drill"] >= 0.2     # no small-via surcharge
    assert fp["via_hole_to_copper"] >= 0.2                           # 'Via hole to Track 0.2mm'


def test_fine_rule_file_is_std_plus_fp_rules():
    std_names = rules_check.parse_dru(RULES / "fab_4l_std_1oz_v1.kicad_dru")
    fine_names = rules_check.parse_dru(RULES / "fab_4l_fine_1oz_v1.kicad_dru")
    head = [n for n in std_names if n != rules_check.SENTINEL]
    assert fine_names[:len(head)] == head                            # std rules first, same order
    extra = fine_names[len(head):]
    assert extra[-1] == rules_check.SENTINEL
    assert all(n.startswith("fp ") or n == "fab4l hole clearance" for n in extra[:-1])
    text = (RULES / "fab_4l_fine_1oz_v1.kicad_dru").read_text(encoding="utf-8")
    for block in (RULES / "fab_4l_std_1oz_v1.kicad_dru").read_text(encoding="utf-8").split("(rule ")[1:]:
        assert "(rule " + block.split("\n# ")[0].strip() in text      # every std rule body unchanged


def _drc_case(case, tmp_path, area="FP_A1"):
    pcb = tmp_path / ("%s_%s" % (case, area)) / "b.kicad_pcb"
    pcb.parent.mkdir()
    r = hooks.run_kicad([hooks.tool("kicad_python"), str(SCRIPTS / "fine_pitch_case.py"), case, str(pcb), area])
    assert r.returncode == 0, r.stderr[-400:]
    shutil.copyfile(RULES / "fab_4l_fine_1oz_v1.kicad_dru", pcb.with_suffix(".kicad_dru"))
    code, rep = rules_check._drc(pcb, pcb.with_suffix(".json"))
    return sorted({v["type"] for v in rep.get("violations", []) if v["severity"] == "error"})


def test_fp_area_relaxes_inside_only(tmp_path):
    assert _drc_case("inside", tmp_path) == []
    assert set(_drc_case("outside", tmp_path)) >= {"track_width", "clearance", "via_diameter", "annular_width"}


def test_fp_area_names_profile_and_rule_file_agree():
    """Every FP_ name of profiles.json appears in every FP rule condition (A and, for two-item rules, B) and nowhere
    else; the light-board areas (FP_B1 / FP_B2 / FP_B3,) sit beside the brain ones."""
    names = _profiles()["fab_4l_fine_1oz_v1"]["fine_pitch_areas"]["area_names"]
    assert names == ["FP_A1", "FP_A2", "FP_A3", "FP_A4", "FP_B1", "FP_B2", "FP_B3"]
    text = (RULES / "fab_4l_fine_1oz_v1.kicad_dru").read_text(encoding="utf-8")
    conds = [ln for ln in text.splitlines() if "intersectsArea" in ln]
    assert len(conds) == 8
    import re
    for ln in conds:
        for side in ("A", "B"):
            used = re.findall(r"%s\.intersectsArea\('([^']+)'\)" % side, ln)
            assert used in ([], names), (side, used, ln)
        assert re.findall(r"A\.intersectsArea", ln)


def test_fp_light_board_area_relaxes_and_unknown_name_does_not(tmp_path):
    assert _drc_case("inside", tmp_path, "FP_B1") == []
    assert set(_drc_case("inside", tmp_path, "FP_X9")) >= {"track_width", "clearance", "via_diameter"}


def test_fine_profile_rule_cases_still_fire():
    rep = rules_check.check_profile("fab_4l_fine_1oz_v1", write=False)
    assert rep["pass"], rep["problems"]
