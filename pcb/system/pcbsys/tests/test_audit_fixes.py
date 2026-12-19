"""Audit fixes: M4 rules-loaded guard, M6/M7 constrained 4-layer round trip, M5 library import
checks, and the owner's C:\\c path rule. Real KiCad / Freerouting / OCP are used; nothing is mocked
except where a negative needs a deliberately broken input."""

import copy
import json
import pathlib
import re
import shutil
import subprocess

import pytest

from pcbsys import checks, hooks, libimport, route4l, rules_check
from pcbsys.util import load_json

from conftest import DEMO, REPO, SYSTEM

RULES = SYSTEM / "fab_rules/fab_4l_std_1oz_v1.kicad_dru"
SCRIPTS = SYSTEM / "pcbsys/kicad_scripts"
LIB = SYSTEM / "libs/fab"


@pytest.fixture(autouse=True)
def real_repo(monkeypatch):
    monkeypatch.setenv("ECHOES_REPO_ROOT", str(REPO))


# ================================================================== M4 rules guard

def test_profile_rule_file_parses_with_sentinel():
    names = rules_check.parse_dru(RULES)
    assert rules_check.SENTINEL in names and "fab4l track width" in names


@pytest.mark.parametrize("mutate,needle", [
    (lambda t: t.replace('(rule "fab4l clearance"', '(rule "fab4l clearance" (', 1), "unbalanced"),
    (lambda t: t.replace("(constraint track_width (min 0.15mm))", "(constraint trak_width (min 0.15mm))", 1), "unknown constraint"),
    (lambda t: t.split("# pcbsys rules-loaded sentinel")[0], "lacks"),
    (lambda t: t.replace("(version 1)", "", 1), "version"),
])
def test_malformed_rule_files_rejected(tmp_path, mutate, needle):
    p = tmp_path / "x.kicad_dru"
    p.write_text(mutate(RULES.read_text(encoding="utf-8")), encoding="utf-8")
    with pytest.raises(rules_check.RulesError, match=needle):
        rules_check.parse_dru(p)


def _base_board(tmp_path, case="base"):
    pcb = tmp_path / "b.kicad_pcb"
    r = hooks.run_kicad([hooks.tool("kicad_python"), str(SCRIPTS / "rule_cases.py"), case, str(pcb)])
    assert r.returncode == 0, r.stderr
    return pcb


def test_guarded_drc_clean_board_passes(tmp_path):
    pcb = _base_board(tmp_path)
    shutil.copyfile(RULES, pcb.with_suffix(".kicad_dru"))
    g = rules_check.guarded_drc(pcb, RULES, tmp_path / "w")
    assert not g["problems"] and g["canary"]["sentinel_violations"] == 1
    assert g["errors"] == 0 and g["unconnected"] == 0


def test_guarded_drc_detects_silently_dropped_rule_file(tmp_path):
    """A file our parser accepts but KiCad drops (bad unit) must fail via the canary, not pass."""
    pcb = _base_board(tmp_path, "track_width")
    bad = tmp_path / "bad.kicad_dru"
    bad.write_text(RULES.read_text(encoding="utf-8").replace("(min 0.15mm))", "(min 0.15mmm))", 1), encoding="utf-8")
    rules_check.parse_dru(bad)                      # structurally fine
    shutil.copyfile(bad, pcb.with_suffix(".kicad_dru"))
    g = rules_check.guarded_drc(pcb, bad, tmp_path / "w")
    assert any("rules not loaded" in p for p in g["problems"]), g


def test_guarded_drc_requires_byte_copy_next_to_board(tmp_path):
    pcb = _base_board(tmp_path)
    g = rules_check.guarded_drc(pcb, RULES, tmp_path / "w")
    assert any("byte copy" in p for p in g["problems"])


def test_profile_calibration_all_rule_classes():
    r = rules_check.check_profile(write=False)
    assert r["pass"], r["problems"]
    assert r["cases"]["base"]["with_rules"]["exit_code"] == 0
    assert r["cases"]["track_width"]["without_rules"]["types"] == []       # the rule file is what flags it


def test_flow_local_rule_file_gets_sentinel(tmp_path):
    src = DEMO / "src/demo.kicad_dru"
    if not src.is_file():
        pytest.skip("demo rule file absent")
    out = rules_check.with_sentinel(src, tmp_path / "r.kicad_dru")
    assert rules_check.SENTINEL in rules_check.parse_dru(out)


# ================================================================== M6 / M7

def test_constrained_4l_round_trip_and_negatives():
    rep = route4l.capability(write=False)
    assert rep["pass"], rep["problems"]
    pos = rep["runs"]["positive"]["checks"]
    assert pos["C3_dsn_contents"]["fix_wires"] and pos["C5_ses_excludes_critical"]["critical_nets_in_ses"] == []
    assert pos["C7_round_trip_preserved"]["critical_equal"] and pos["C9_drc_4l"]["unconnected"] == 0
    assert len(pos["C10_copper_layers"]["gbrjob_copper"]) == 4
    for dev in ("unlocked", "tamper", "no_refill", "bad_rules", "drop_layers"):
        assert rep["runs"][dev]["negative_ok"], (dev, rep["runs"][dev])


# ================================================================== G0 capability evidence

def test_g0_capabilities_present_and_blocked_without(monkeypatch, tmp_path):
    cap = checks.g0_capabilities()
    if not any(v["ok"] for v in cap.values()):
        pytest.skip("no G0 calibration reports in this checkout (system/calibration/ is written by running the "
                    "calibrations, see pcb/README.md)")
    assert all(v["ok"] for v in cap.values()), cap
    monkeypatch.setattr(checks, "G0_CAPABILITIES", dict(checks.G0_CAPABILITIES, missing=("*_nothing.json", lambda r: True)))
    assert not checks.g0_capabilities()["missing"]["ok"]


# ================================================================== the owner's C:\c rule

@pytest.mark.parametrize("path,in_repo,needle", [
    ("/c/" + "Users/x/uv-cache", False, "absolute Windows"),
    ("pcb\\.tools\\uv-cache", True, "absolute Windows"),
    ("C:\\c\\Users\\x", False, "C:\\c"),
    ("C:" + "\\Temp\\uv", True, "not inside"),
])
def test_unsafe_paths_rejected(path, in_repo, needle):
    e = hooks.check_path(path, must_be_in_repo=in_repo)
    assert e and needle in e


def test_repo_tool_paths_are_safe():
    for key in hooks.REPO_LOCAL_TOOLS:
        assert hooks.check_path(hooks.tool_config()[key], must_be_in_repo=True) is None


def test_relative_or_git_bash_uv_dirs_fail():
    cfg = dict(hooks.tool_config())
    cfg["uv_env.UV_CACHE_DIR"] = "/c/" + "Users/x/.tools/uv-cache"
    cfg["uv_env.UV_PYTHON_BIN_DIR"] = r"pcb\.tools\uv-python-bin"
    probs = hooks.check_tool_paths(cfg)
    assert any("UV_CACHE_DIR" in p for p in probs) and any("UV_PYTHON_BIN_DIR" in p for p in probs)


def test_tool_refuses_git_bash_path(monkeypatch):
    monkeypatch.setenv("PCBSYS_KICAD_CLI", "/c/" + "Users/x/kicad-cli.exe")
    with pytest.raises(hooks.UnsafePath):
        hooks.tool("kicad_cli")


# ================================================================== M5 library import checks (offline)

def _fp(name):
    return libimport.parse_footprint(LIB / "echoes_fab.pretty" / (name + ".kicad_mod"))["pads"]


EXP = load_json(LIB / "package_expectations.json")["parts"] if (LIB / "package_expectations.json").is_file() else {}


@pytest.mark.skipif(not EXP, reason="library not imported")
def test_tps63802_footprint_matches_datasheet():
    r = libimport.check_datasheet(_fp("VSON-10_L3.0-W2.0-P0.50-TL"), EXP["C2845237"])
    assert r["ok"], r


@pytest.mark.skipif(not EXP, reason="library not imported")
@pytest.mark.parametrize("mut", ["swap_pin1", "short_pad8", "drop_pad", "pitch"])
def test_datasheet_check_negatives(mut):
    pads = copy.deepcopy(_fp("VSON-10_L3.0-W2.0-P0.50-TL"))
    by = {p["num"]: p for p in pads}
    if mut == "swap_pin1":
        by["1"]["num"], by["5"]["num"] = "5", "1"
    elif mut == "short_pad8":
        by["8"]["w"] = 0.9
    elif mut == "drop_pad":
        pads = [p for p in pads if p["num"] != "3"]
    else:
        by["2"]["y"] += 0.05
    assert not libimport.check_datasheet(pads, EXP["C2845237"])["ok"]


BQ_FP = "Texas_DLH0010A_WSON-10-1EP_2.2x2mm_P0.4mm_EP0.9x1.5mm_ThermalVias_FAB"


@pytest.mark.skipif(not EXP, reason="library not imported")
def test_bq25185_footprint_matches_datasheet_with_vias():
    pads = _fp(BQ_FP)
    assert libimport.check_datasheet(pads, EXP["C19725033"])["ok"]
    no_vias = [p for p in pads if not (p["num"] == "11" and p["kind"] == "thru_hole")]
    assert not libimport.check_datasheet(no_vias, EXP["C19725033"])["ok"]       # the 2 vias are part of the record
    shifted = copy.deepcopy(pads)
    [p for p in shifted if p["num"] == "2"][0]["y"] += 0.05
    assert not libimport.check_datasheet(shifted, EXP["C19725033"])["ok"]


@pytest.mark.skipif(not EXP, reason="library not imported")
def test_hro_usb_c_signal_row_matches_drawing():
    assert libimport.check_datasheet(_fp("USB_C_Receptacle_HRO_TYPE-C-31-M-12_2022"), EXP["C165948"])["ok"]


_THT = re.compile(r'\(pad\s+"([^"]*)"\s+thru_hole\s+\w+\s+\(at\s+([-\d.]+)\s+([-\d.]+)[^)]*\)\s*'
                  r'\(size\s+([-\d.]+)\s+([-\d.]+)\)\s*\(drill\s+(?:oval\s+)?([-\d.]+)(?:\s+([-\d.]+))?\)')


def _tht_problems(text):
    """fab_4l_std_1oz_v1 on plated holes: drill >= 0.30, annular ring >= 0.20 (narrowest side)."""
    probs = []
    for num, x, y, w, h, d1, d2 in _THT.findall(text):
        w, h, d1 = float(w), float(h), float(d1)
        d2 = float(d2) if d2 else d1
        ring = min(w - d1, h - d2) / 2
        if min(d1, d2) < 0.30 - 1e-9 or ring < 0.20 - 1e-9:
            probs.append((num, x, y, min(d1, d2), round(ring, 4)))
    return probs


@pytest.mark.skipif(not (LIB / "echoes_fab.pretty").is_dir(), reason="library not imported")
def test_library_plated_holes_meet_fab_profile():
    #: the board's first placed-board DRC found d0.20 / ring 0.15 EP vias (U2) and 0.15 slot rings (J3)
    names = [p.stem for p in (LIB / "echoes_fab.pretty").glob("*.kicad_mod")]
    assert BQ_FP in names and "USB_C_Receptacle_HRO_TYPE-C-31-M-12_2022" in names
    bad = {n: _tht_problems((LIB / "echoes_fab.pretty" / (n + ".kicad_mod")).read_text(encoding="utf-8")) for n in names}
    assert not {n: b for n, b in bad.items() if b}
    # negative: the KiCad stock footprint it replaces, and the drawing's 0.90-wide shell pads, are both caught
    fp_root = pathlib.Path(hooks.tool("kicad_cli")).resolve().parent.parent / "share/kicad/footprints"
    stock = (fp_root / "Package_DFN_QFN.pretty" / (BQ_FP[:-len("_FAB")] + ".kicad_mod")).read_text(encoding="utf-8")
    assert len(_tht_problems(stock)) == 2
    usb = (LIB / "echoes_fab.pretty/USB_C_Receptacle_HRO_TYPE-C-31-M-12_2022.kicad_mod").read_text(encoding="utf-8")
    assert len(_tht_problems(usb.replace("(size 1 2.1)", "(size 0.9 2)").replace("(size 1 1.8)", "(size 0.9 1.7)"))) == 4


@pytest.mark.skipif(not EXP, reason="library not imported")
def test_stock_compare_positive_and_mirrored_negative():
    fp_root = pathlib.Path(hooks.tool("kicad_cli")).resolve().parent.parent / "share/kicad/footprints"
    stock = libimport.parse_footprint(fp_root / "Package_TO_SOT_SMD.pretty/SOT-23-6.kicad_mod")["pads"]
    imp = _fp("SOT-23-6_L2.9-W1.6-P0.95-LS2.8-BL")
    assert libimport.compare_stock(imp, stock)["ok"]
    mirrored = [dict(p, x=-p["x"]) for p in imp]          # pin numbering mirrored
    assert not libimport.compare_stock(mirrored, stock)["ok"]


@pytest.mark.skipif(not (LIB / "manifest.json").is_file(), reason="library not imported")
def test_manifest_records_real_findings():
    m = load_json(LIB / "manifest.json")["parts"]
    # C0000000 (TPS63802 VSON-10): the raw EasyEDA STEP sits 0.95 mm below the board; the footprint model offset
    # corrects it and the KiCad 9 headless cross-check of  re-verified the part. The raw finding stays
    # recorded in the model notes (never silently dropped), the status is VERIFIED.
    c = m["C2845237"]
    assert c["status"] == "VERIFIED", c["problems"]
    assert c["problems"] == []
    assert any("below the board" in n for n in c["checks"]["model"]["notes"])   # EasyEDA model Z offset, explained
    assert any("cross-check" in n for n in c["checks"]["model"]["notes"])
    for c in ("C19725033", "C919459", "C111738"):
        assert m[c]["status"] == "VERIFIED", (c, m[c]["problems"])
    for c, e in m.items():
        assert all(model.startswith("${ECHOES_FAB_3D}/") and model.endswith(".step") for model in e["models"])
