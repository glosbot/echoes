"""pcbsys.sch_hier on a 2-sheet SKiDL fixture (tests/fixtures/sch_hier_fixture.py, run in the circuit venv):
the hierarchical KiCad project is ERC-clean at all severities, and KiCad's own netlist of the schematic equals
the SKiDL source manifest and the SKiDL netlist pin for pin (pcbsys.connectivity, names included). A negative
case proves the comparison catches a mis-named label. Tools missing while pinned in the lock FAIL (no skip)."""

import json
import os
import pathlib
import re
import shutil
import subprocess

import pytest

from pcbsys import connectivity, hooks

from conftest import REPO

FIX = pathlib.Path(__file__).resolve().parent / "fixtures" / "sch_hier_fixture.py"


@pytest.fixture(autouse=True)
def real_repo(monkeypatch):
    monkeypatch.setenv("ECHOES_REPO_ROOT", str(REPO))


def need(key):
    try:
        return hooks.tool(key)
    except hooks.ToolMissing as exc:
        if hooks.load_lock() is not None:
            pytest.fail("pinned tool missing: %s" % exc)
        pytest.skip(str(exc))


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    os.environ["ECHOES_REPO_ROOT"] = str(REPO)
    need("kicad_cli")
    py = need("circuit_python")
    work = tmp_path_factory.mktemp("sch_hier")          # SKiDL writes its log files into the cwd: never the tree
    out = work / "out"
    r = subprocess.run([py, str(FIX), str(out)], cwd=str(work), env=hooks.circuit_env(), capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=600)
    assert r.returncode == 0 and "FIXTURE_OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]
    return out


def _nets(path):
    return dict((m.group(2), m.group(1)) for m in
                re.finditer(r'\(net \(code "(\d+)"\) \(name "([^"]*)"', pathlib.Path(path).read_text(encoding="utf-8")))


def test_project_structure(built):
    rep = json.loads((built / "sch_report.json").read_text(encoding="utf-8"))
    assert [s["name"] for s in rep["sheets"]] == ["Power in", "Logic"]
    for s in rep["sheets"]:
        assert (built / s["file"]).is_file()
        assert s["unrouted_pins"] == [] and s["wires"] > 0
    assert rep["root"]["inter_sheet_nets"] == ["SIG_IN"]
    root = (built / "fixture.kicad_sch").read_text(encoding="utf-8")
    assert root.count("\t(sheet\n") == 2 and '(pin "SIG_IN"' in root
    sub = (built / "sheets/power_in.kicad_sch").read_text(encoding="utf-8")
    assert '(hierarchical_label "SIG_IN"' in sub and '(global_label "LOCAL_A"' in sub
    assert '(rev "T1")' in sub and '(date "2026-09-22")' in sub and "Power in" in sub   # title block
    assert '(property "SUPPLIER_PN" "C5446"' in sub                                            # visible SUPPLIER_PN field
    assert rep["pwr_flags"] == ["GND", "VIN"]          # +3V3 has a power output (the LDO), so no flag
    pro = json.loads((built / "fixture.kicad_pro").read_text(encoding="utf-8"))
    assert pro["erc"]["rule_severities"]["global_label_dangling"] == "ignore"


def test_erc_clean_all_severities(built, tmp_path):
    r = hooks.erc(built / "fixture.kicad_sch", tmp_path / "erc.json")
    rep = json.loads((tmp_path / "erc.json").read_text(encoding="utf-8"))
    viol = [(s["path"], v["severity"], v["type"], v["description"]) for s in rep["sheets"] for v in s["violations"]]
    assert r["exit_code"] == 0 and viol == [], viol
    assert len(rep["sheets"]) == 3                       # root + 2 sub-sheets were checked


def test_schematic_netlist_equals_source(built, tmp_path):
    r = hooks.sch_export_netlist(built / "fixture.kicad_sch", tmp_path / "sch.net")
    assert r["exit_code"] == 0, r["stderr"]
    res = connectivity.compare(("source", built / "source_manifest.json"),
                               [("skidl_netlist", built / "fixture.net"), ("schematic", tmp_path / "sch.net")])
    assert res["pass"], {k: v["differences"] for k, v in res["comparisons"].items()}
    assert res["pins_compared"] == 26 and res["parts"] == 11
    names = _nets(tmp_path / "sch.net")
    assert "/SIG_IN" in names                            # inter-sheet: root label -> /NET
    assert {"LOCAL_A", "Y_BUF", "OUT", "GND", "VIN", "+3V3"} <= set(names)   # flat names, no /<sheet>/ prefix


def test_mislabelled_net_is_caught(built, tmp_path):
    bad = tmp_path / "bad"
    shutil.copytree(built, bad)
    f = bad / "sheets/power_in.kicad_sch"
    text = f.read_text(encoding="utf-8")
    assert text.count('(global_label "LOCAL_A"') == 1
    f.write_text(text.replace('(global_label "LOCAL_A"', '(global_label "LOCAL_X"'), encoding="utf-8")
    assert hooks.sch_export_netlist(bad / "fixture.kicad_sch", tmp_path / "bad.net")["exit_code"] == 0
    res = connectivity.compare(("source", built / "source_manifest.json"), [("schematic", tmp_path / "bad.net")])
    assert not res["pass"]
    assert any("LOCAL_A != LOCAL_X" in d for d in res["comparisons"]["schematic"]["differences"])


def test_drawing_metrics_and_ports(built):
    """readability numbers are reported per sheet and for the root; the fixture draws without crossings,
    collinear near-misses or rotated labels; sheet-pin shapes are complementary (output -> input)."""
    rep = json.loads((built / "sch_report.json").read_text(encoding="utf-8"))
    for d in [s["drawing"] for s in rep["sheets"]] + [rep["root"]["drawing"]]:
        assert d["crossings"] == 0 and d["near_collinear"] == [] and d["rotated_labels"] == [], d
    assert rep["root"]["port_shapes"]["SIG_IN"] == {"Power in": "output", "Logic": "input"}
    assert rep["root"]["port_shape_issues"] == []
    root = (built / "fixture.kicad_sch").read_text(encoding="utf-8")
    assert '(pin "SIG_IN" output' in root and '(pin "SIG_IN" input' in root
    sub = (built / "sheets/logic.kicad_sch").read_text(encoding="utf-8")
    assert '(hierarchical_label "SIG_IN" (shape input)' in sub


def test_root_hub_row_and_power_tree(built):
    """the hub's SIG_IN pin takes its partner's row (one straight wire); the power tree is drawn and every
    non-ground rail appears on an arrow."""
    root = (built / "fixture.kicad_sch").read_text(encoding="utf-8")
    ys = [float(m.group(1)) for m in re.finditer(r'\(pin "SIG_IN" \w+ \(at [-0-9.]+ ([-0-9.]+) ', root)]
    assert len(ys) == 2 and ys[0] == ys[1]
    wires = re.findall(r"\(wire \(pts \(xy [-0-9.]+ ([-0-9.]+)\) \(xy [-0-9.]+ ([-0-9.]+)\)\)", root)
    assert wires and all(a == b for a, b in wires)          # horizontal only
    rep = json.loads((built / "sch_report.json").read_text(encoding="utf-8"))
    assert rep["root"]["power_tree"]["edges"] == [["J1", "U1", "VIN"], ["U1", "U2", "+3V3"]]
    assert root.count("	(polyline ") >= 3 + 2 * 2            # 3 boxes, 2 arrows with heads


def test_power_tree_rejects_wrong_rail(tmp_path):
    """a power-tree edge whose rail is not on a pin of its end part fails loud."""
    os.environ["ECHOES_REPO_ROOT"] = str(REPO)
    py = need("circuit_python")
    r = subprocess.run([py, str(FIX), str(tmp_path / "out"), "--bad-tree"], cwd=str(tmp_path),
                       env=hooks.circuit_env(), capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=600)
    assert r.returncode == 0 and "FIXTURE_BADTREE_OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]
    assert "has no pin on VIN" in r.stdout
