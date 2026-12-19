"""`pcbsys flow --route` gaps found by the board's first routed flow (reports/flow/20250924_042911,).

1. R3b zone refill after the SES import (route4l's C8 logic, flow.refill_zones): the routed board is the refilled one,
   its fill is current, and the step runs before R4/R5 (stale pours gave hundreds of false clearance errors).
2. R3c schematic set: the routed folder gets root + sheets + lib tables (+ in-project libraries), so R5 parity compares
   the whole hierarchy. Real run: the 2-sheet sch_hier fixture as a flow (tests/fixtures/hier_flow), with a B.Cu GND
   pour that routing makes stale; a negative drops routed/sheets and parity reports every part as extra.
3. flow.json `route.timeout_s` / `route.passes` (Freerouting -mp) are read, validated and recorded; a timeout FAILs R2
   and stops routing.
4. The stray-SKiDL-file guard ignores reports/flow/** of designs the suite does not own (a real flow in parallel).
"""

import json
import pathlib
import shutil
import sys

import pytest

from pcbsys import flow, rules_check
from pcbsys.util import load_json

from conftest import DEMO, SYSTEM, _stray_skidl_files

HIER = SYSTEM / "pcbsys" / "tests" / "fixtures" / "hier_flow" / "flow.json"
REFILL_IDS = ["R3_ses_import", "R3b_stale_before_refill", "R3b_refill", "R3b_stale_after", "R3b_fill_current",
              "R3c_schematic_set"]


def _step(rec, sid):
    return next(s for s in rec["steps"] if s["id"] == sid)


def _ids(rec):
    return [s["id"] for s in rec["steps"]]


# ================================================================== 1. refill (shared demo run)

def test_demo_routed_flow_refills_before_r4_r5(demo_flow_routed):
    out, rec = demo_flow_routed
    assert rec["pass"], [s for s in rec["steps"] if not s["pass"]]
    ids = _ids(rec)
    pos = [ids.index(i) for i in REFILL_IDS]
    assert pos == sorted(pos)
    assert pos[-1] < ids.index("R4_routed_manifest") and pos[-1] < ids.index("R5_drc_routed_guard") \
        < ids.index("R5_drc_routed")
    fc = _step(rec, "R3b_fill_current")
    assert fc["pass"] and fc["detail"]["stale_after"] == [] and fc["detail"]["refilled"]
    # the routed board R4/R5 check IS the refill output (not the raw SES import)
    refill_out = _step(rec, "R3b_refill")["outputs"]
    assert [o["path"].replace("\\", "/") for o in refill_out] == ["routed/demo.kicad_pcb"]
    assert (out / "ses_import" / "demo.kicad_pcb").is_file()
    disk = load_json(out / "flow_record.json")
    assert [s["id"] for s in disk["steps"]] == ids and disk["route_settings"] == rec["route_settings"]


def test_demo_flow_records_default_route_settings(demo_flow_routed):
    _, rec = demo_flow_routed
    rs = rec["route_settings"]
    assert (rs["timeout_s"], rs["passes"], rs["timeout_source"], rs["passes_source"]) == (900, 20, "default", "default")
    r2 = _step(rec, "R2_freerouting")
    assert r2["argv"][r2["argv"].index("-mp") + 1] == "20" and r2["detail"] == {"timeout_s": 900, "passes": 20}
    cs = _step(rec, "R3c_schematic_set")["detail"]
    assert cs["files"] == ["demo.kicad_sch"] and cs["sheets"] == [] and not cs["problems"]


# ================================================================== 2. hierarchical parity (real routed run)

@pytest.fixture(scope="module")
def hier_run(tmp_path_factory):
    out = tmp_path_factory.mktemp("hier_flow") / "run"
    return out, flow.run_flow(HIER, out=out, route=True)


def test_hier_flow_parity_compares_every_sheet(hier_run):
    out, rec = hier_run
    assert rec["pass"], [s for s in rec["steps"] if not s["pass"]]
    cs = _step(rec, "R3c_schematic_set")
    assert cs["pass"] and cs["detail"]["sheets"] == ["sheets/logic.kicad_sch", "sheets/power_in.kicad_sch"]
    for rel in ("fixture.kicad_sch", "sheets/logic.kicad_sch", "sheets/power_in.kicad_sch", "sym-lib-table",
                "fp-lib-table", "fixture.kicad_pro", "fixture.kicad_dru"):
        assert (out / "routed" / rel).is_file(), rel
    assert (out / "routed/sheets/power_in.kicad_sch").read_bytes() == (out / "sheets/power_in.kicad_sch").read_bytes()
    r5 = _step(rec, "R5_drc_routed")["detail"]
    assert r5["parity_checked"] and r5["parity"] == 0 and r5["errors"] == 0 and r5["unconnected"] == 0
    assert _step(rec, "R5_drc_routed_guard")["detail"]["parity"] == 0


def test_hier_flow_without_sheets_parity_fails(hier_run, tmp_path):
    """The negative that the board hit: only the root.kicad_sch next to the routed board."""
    out, _ = hier_run
    neg = tmp_path / "routed"
    shutil.copytree(out / "routed", neg)
    shutil.rmtree(neg / "sheets")
    code, rep = rules_check._drc(neg / "fixture.kicad_pcb", tmp_path / "neg.json", parity=True)
    par = rep.get("schematic_parity", [])
    assert len(par) == 11 and {v["type"] for v in par} == {"extra_footprint"}, (code, par[:3])


def test_hier_flow_refill_fixes_stale_pour(hier_run):
    _, rec = hier_run
    d = _step(rec, "R3b_fill_current")["detail"]
    assert d["stale_before_refill"] == ["GND" + "@B.Cu"] and d["stale_after"] == [] and d["zones"] == ["GND" + "@B.Cu"]


def test_hier_flow_route_settings_from_flow_json(hier_run):
    _, rec = hier_run
    rs = rec["route_settings"]
    assert (rs["timeout_s"], rs["passes"], rs["timeout_source"], rs["passes_source"]) == (600, 12, "flow.json", "flow.json")
    r2 = _step(rec, "R2_freerouting")
    assert r2["argv"][r2["argv"].index("-mp") + 1] == "12" and r2["argv"].count("-mp") == 1


# ================================================================== 3. route settings + timeout

def _flow_file(tmp_path, route):
    f = load_json(DEMO / "flow.json")
    f["root"] = str(DEMO / "src")
    if route is not None:
        f["route"] = route
    p = tmp_path / "flow.json"
    p.write_text(json.dumps(f), encoding="utf-8")
    return p


def test_route_settings_read_and_defaults(tmp_path):
    rs = flow.load_flow(_flow_file(tmp_path, None))["_route"]
    assert rs["timeout_s"] == 900 and rs["passes"] == 20 and rs["freerouting_flags"] == flow.FR_FLAGS
    rs = flow.load_flow(_flow_file(tmp_path, {"timeout_s": 2400, "passes": 40, "note": "big board"}))["_route"]
    assert rs["timeout_s"] == 2400 and rs["passes"] == 40
    assert rs["freerouting_flags"] == ["-mp", "40"] + flow.FR_FLAGS[2:]
    assert flow.FR_FLAGS[:2] == ["-mp", "20"]                                   # the module default is not mutated
    assert flow.load_flow(_flow_file(tmp_path, {"timeout_s": 1860.5}))["_route"]["passes"] == 20


@pytest.mark.parametrize("route", [{"timeout_s": 0}, {"timeout_s": -5}, {"timeout_s": "1800"}, {"timeout_s": True},
                                   {"passes": 0}, {"passes": 2.5}, {"passes": "30"}, {"passes": True},
                                   {"timeout": 1800}, {"max_passes": 30}, [1800], "1800"])
def test_route_settings_bad_values_fail_loudly(tmp_path, route):
    with pytest.raises(flow.FlowError):
        flow.load_flow(_flow_file(tmp_path, route))


def test_run_timeout_fails_the_step(tmp_path):
    R = flow.Run(tmp_path)
    s = R.run("X_slow", [sys.executable, "-c", "import time; time.sleep(30)"], [tmp_path / "never"], timeout=1)
    assert s["exit_code"] == "TIMEOUT" and not s["pass"] and s["duration_s"] < 25
    assert "timeout after 1s" in (tmp_path / "logs/X_slow.stderr.txt").read_text(encoding="utf-8")


class _StubRun(flow.Run):
    """R1 passes, R2 times out; records the timeout each step got."""

    def __init__(self, out):
        super().__init__(out)
        self.timeouts = {}

    def run(self, sid, argv, outputs=(), expect=(0,), env=None, cwd=None, timeout=900, check=None):
        self.timeouts[sid] = timeout
        step = {"id": sid, "argv": [str(a) for a in argv], "exit_code": "TIMEOUT" if sid == "R2_freerouting" else 0,
                "pass": sid != "R2_freerouting", "detail": None}
        self.steps.append(step)
        return step


def test_route_timeout_uses_flow_value_and_stops_routing(tmp_path):
    f = flow.load_flow(_flow_file(tmp_path, {"timeout_s": 1860, "passes": 30}))
    out = tmp_path / "run"
    out.mkdir()
    R = _StubRun(out)
    m = {"board": str(out / "demo.kicad_pcb"), "sch": str(out / "demo.kicad_sch")}
    flow._route(R, f, m, out, "kicad-cli", "kicad-python", tmp_path / "rules.kicad_dru")
    assert [s["id"] for s in R.steps] == ["R1_dsn", "R2_freerouting"] and R.timeouts["R2_freerouting"] == 1860
    r2 = R.steps[-1]
    assert not r2["pass"] and "1860" in r2["detail"]["error"] and r2["detail"]["passes"] == 30
    assert r2["argv"][r2["argv"].index("-mp") + 1] == "30"


# ================================================================== R3c copy_schematic_set (unit)

def _sheet(name, file):
    return ('\t(sheet (at 10 10) (size 20 10)\n\t\t(property "Sheetname" "%s" (at 10 9 0))\n'
            '\t\t(property "Sheetfile" "%s" (at 10 21 0))\n\t)\n' % (name, file))


def _project(tmp_path):
    src = tmp_path / "run"
    (src / "sheets").mkdir(parents=True)
    (src / "lib").mkdir()
    (tmp_path / "ext/ext.pretty").mkdir(parents=True)
    (tmp_path / "ext/ext.pretty/FP1.kicad_mod").write_text("(footprint FP1)", encoding="utf-8")
    (src / "top.kicad_sch").write_text("(kicad_sch\n%s)\n" % _sheet("A", "sheets/a.kicad_sch"), encoding="utf-8")
    (src / "sheets/a.kicad_sch").write_text("(kicad_sch\n%s)\n" % _sheet("B", "sheets/b.kicad_sch"), encoding="utf-8")
    (src / "sheets/b.kicad_sch").write_text("(kicad_sch)\n", encoding="utf-8")
    (src / "sheets/orphan.kicad_sch").write_text("(kicad_sch)\n", encoding="utf-8")
    (src / "lib/local.kicad_sym").write_text("(kicad_symbol_lib)\n", encoding="utf-8")
    (src / "sym-lib-table").write_text(
        '(sym_lib_table\n  (version 7)\n  (lib (name "local")(type "KiCad")(uri "${KIPRJMOD}/lib/local.kicad_sym")'
        '(options "")(descr ""))\n)\n', encoding="utf-8")
    (src / "fp-lib-table").write_text(
        '(fp_lib_table\n  (version 7)\n  (lib (name "ext")(type "KiCad")(uri "${KIPRJMOD}/../ext/ext.pretty")'
        '(options "")(descr ""))\n  (lib (name "R")(type "KiCad")(uri "${KICAD9_FOOTPRINT_DIR}/Resistor_SMD.pretty")'
        '(options "")(descr ""))\n)\n', encoding="utf-8")
    return src


def test_copy_schematic_set_full_hierarchy_and_tables(tmp_path):
    src = _project(tmp_path)
    dst = src / "routed"
    dst.mkdir()
    r = flow.copy_schematic_set(src, dst, "top.kicad_sch")
    assert not r["problems"], r["problems"]
    assert r["sheets"] == ["sheets/a.kicad_sch", "sheets/b.kicad_sch"]                 # nested sheet reached
    assert r["files"] == ["fp-lib-table", "lib/local.kicad_sym", "sheets/a.kicad_sch", "sheets/b.kicad_sch",
                          "sym-lib-table", "top.kicad_sch"]
    assert not (dst / "sheets/orphan.kicad_sch").exists()                                # hierarchy, not a glob
    fp = (dst / "fp-lib-table").read_text(encoding="utf-8")
    assert "${KIPRJMOD}/../../ext/ext.pretty" in fp and "${KICAD9_FOOTPRINT_DIR}/Resistor_SMD.pretty" in fp
    assert (dst / "../../ext/ext.pretty/FP1.kicad_mod").resolve().is_file()
    assert (dst / "sym-lib-table").read_bytes() == (src / "sym-lib-table").read_bytes()
    assert r["rewritten_uris"] == {"fp-lib-table:ext": {"from": "${KIPRJMOD}/../ext/ext.pretty",
                                                        "to": "${KIPRJMOD}/../../ext/ext.pretty"}}


def test_copy_schematic_set_problems_are_loud(tmp_path):
    src = _project(tmp_path)
    (src / "sheets/b.kicad_sch").unlink()
    (src / "lib/local.kicad_sym").unlink()
    shutil.rmtree(tmp_path / "ext")
    dst = src / "routed"
    dst.mkdir()
    probs = " | ".join(flow.copy_schematic_set(src, dst, "top.kicad_sch")["problems"])
    assert "sheets/b.kicad_sch" in probs and "missing" in probs
    assert "local" in probs and "ext" in probs
    assert flow.copy_schematic_set(src, dst, "nope.kicad_sch")["problems"]


# ================================================================== 4. stray-file guard scoping

def test_stray_guard_ignores_foreign_flow_runs_only(tmp_path):
    root = tmp_path / "pcb"
    files = {
        "ExampleBoardPCB/reports/flow/20250924_042911/build_sch/skidl/circuit.erc": False,   # a real flow's run
        "ExampleBoardPCB/reports/flow/20250924_042911/x_sklib.py": False,
        "ExampleBoardPCB/02_circuit/src/circuit.log": True,                                  # not a flow run dir
        "ExampleBoardPCB/reports/circuit.log": True,
        "CapabilityDemoPCB/reports/flow/s1/demo.erc": True,                                     # suite-owned design
        "CapabilityDemoPCB/src/demo_sklib.py": True,
        "Other/results/s1/x.log": False,                                                        # existing skips
    }
    for rel in files:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("x", encoding="utf-8")
    got = {pathlib.Path(p).relative_to(root).as_posix() for p in _stray_skidl_files(root)}
    assert got == {rel for rel, flagged in files.items() if flagged}
