"""G1 intent, G2 parts, G3 connectivity checkers and the circuit -> schematic -> board flow."""

import datetime
import json
import pathlib
import shutil
import subprocess

import pytest

from pcbsys import checks, connectivity, flow, hooks, intent_check, limits_validate, parts
from pcbsys.util import atomic_write_json, load_json

from conftest import DEMO, REPO, SYS_REL, SYSTEM

D = "TestBoard"
DEMO_WORK = DEMO / "results/20250922_194716/work"


# ================================================================== G1 intent

def write_intent(sandbox, text, name="design_intent.md"):
    d = sandbox / "pcb" / D / "00_intent"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(text, encoding="utf-8")
    return d


LEGEND = "Tags: **[FACT]** read, **[MISSING]** nobody has it, **[PHYS]** hardware only.\n"
TABLE = "| id | Choice | Status |\n| --- | --- | --- |\n| D1/D1b | MCU | resolved |\n| D2 | pack | the owner to pick |\n"


def test_intent_markers_tables_tags(sandbox):
    d = write_intent(sandbox, LEGEND + TABLE + "Cell height [PHYS] measured later.\n"
                     "```\nexample [MISSING] inside code is ignored\n```\n")
    r = intent_check.check(d)
    assert [i["id"] for i in r["open"]] == ["D2"]
    assert set(r["resolved_ids"]) == {"D1", "D1b"} and r["counts"]["physical"] == 1 and not r["complete"]


def test_intent_explicit_marker_overrides_table(sandbox):
    d = write_intent(sandbox, TABLE + "<!-- pcbsys:item id=D2 status=resolved -->\n")
    assert intent_check.check(d)["complete"]


def test_intent_open_tag_and_malformed_marker(sandbox):
    d = write_intent(sandbox, "Pack capacity [MISSING].\n<!-- pcbsys:item id=X status=maybe -->\n")
    r = intent_check.check(d)
    assert r["open"] and r["errors"] and not r["complete"]


class _Valid(limits_validate.Result):
    pass


@pytest.fixture
def limits_ok(monkeypatch):
    monkeypatch.setattr(limits_validate, "validate_design_current", lambda design, root=None: _Valid("x"))


def test_g1_fails_on_open_intent(sandbox, limits_ok, tmp_path):
    write_intent(sandbox, TABLE)
    assert checks.main("G1", D, str(tmp_path)) == checks.FAIL


def test_g1_passes_only_when_complete(sandbox, limits_ok, tmp_path):
    write_intent(sandbox, TABLE.replace("the owner to pick", "resolved (the owner 09-22)"))
    assert checks.main("G1", D, str(tmp_path)) == checks.PASS


def test_g1_fails_on_invalid_limits_even_with_complete_intent(sandbox, tmp_path):
    write_intent(sandbox, TABLE.replace("the owner to pick", "resolved"))
    assert checks.main("G1", D, str(tmp_path)) == checks.FAIL           # no current.json


# ================================================================== G2 parts

VENDOR = {
    "C25804": {"componentCode": "C25804", "componentModelEn": "0603WAF1002T5E",
               "componentBrandEn": "UNI-ROYAL(Uniroyal Elec)", "componentSpecificationEn": "0603",
               "componentLibraryType": "base", "stockCount": 25000000, "componentStatus": "yes",
               "assemblyProcess": "SMT", "dataManualUrl": "x"},
    "C165948": {"componentCode": "C165948", "componentModelEn": "TYPE-C-31-M-12",
                "componentBrandEn": "Korean Hroparts Elec", "componentSpecificationEn": "SMD",
                "componentLibraryType": "expand", "stockCount": 103528, "componentStatus": "yes",
                "assemblyProcess": "SMT", "dataManualUrl": "x"},
}
MANIFEST = {
    "R1": {"value": "10k", "footprint": "Resistor_SMD:R_0603_1608Metric", "supplier_pn": "C25804",
           "mpn": "0603WAF1002T5E", "manufacturer": "UNI-ROYAL(Uniroyal Elec)", "pins": {"1": "A", "2": "B"}},
    "R2": {"value": "10k", "footprint": "Resistor_SMD:R_0603_1608Metric", "supplier_pn": "C25804",
           "mpn": "0603WAF1002T5E", "manufacturer": "UNI-ROYAL(Uniroyal Elec)", "pins": {"1": "A", "2": "B"}},
    "J1": {"value": "USB", "footprint": "Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12", "supplier_pn": "C165948",
           "mpn": "TYPE-C-31-M-12", "manufacturer": "Korean Hroparts Elec", "pins": {"A4": "VBUS"}},
}


def fake_fetch(vendor):
    def f(url):
        code = url.rsplit("=", 1)[1]
        if code not in vendor:
            return 200, json.dumps({"code": 500, "data": None}).encode()
        return 200, json.dumps({"code": 200, "data": vendor[code]}).encode()
    return f


def g2_design(sandbox, manifest=None, vendor=None, policy=None, equiv=True):
    d = sandbox / "pcb" / D
    atomic_write_json(d / "02_circuit/build/source_manifest.json", manifest or MANIFEST)
    if policy is not False:
        atomic_write_json(d / "04_checks/parts_policy.json",
                          policy or {"build_qty": 5, "pcba_service": "Economic", "max_extended_lines": 1})
    if equiv:
        atomic_write_json(d / "04_checks/package_equivalence.json", {"equivalences": {"C165948": {
            "footprint": "USB_C_Receptacle_HRO_TYPE-C-31-M-12", "source": "HRO drawing via SUPPLIER_PN datasheet",
            "reason": "vendor lists the package only as SMD"}}})
    ev = parts.snapshot(D, fetch=fake_fetch(vendor or VENDOR))
    return d, ev


def test_g2_pass(sandbox, tmp_path):
    g2_design(sandbox)
    res = parts.check(D)
    assert not res["fail"] and not res["blocked"], res
    assert {l["line"]: l["required"] for l in res["lines"]} == {"C25804": 15, "C165948": 10}
    assert checks.main("G2", D, str(tmp_path)) == checks.PASS


def _mod(**kw):
    m = json.loads(json.dumps(MANIFEST))
    for ref, fields in kw.items():
        m[ref].update(fields)
    return m


@pytest.mark.parametrize("case,kwargs,needle", [
    ("no_supplier_pn", {"manifest": _mod(R2={"supplier_pn": None})}, "missing/invalid SUPPLIER_PN"),
    ("mpn", {"manifest": _mod(J1={"mpn": "TYPE-C-31-M-13"})}, "mpn"),
    ("no_mpn", {"manifest": _mod(J1={"mpn": None})}, "not declared"),
    ("package", {"manifest": _mod(R1={"footprint": "Resistor_SMD:R_0402_1005Metric"},
                                  R2={"footprint": "Resistor_SMD:R_0402_1005Metric"})}, "package"),
    ("no_equivalence", {"equiv": False}, "package"),
    ("stock", {"vendor": dict(VENDOR, C165948=dict(VENDOR["C165948"], stockCount=3))}, "stock"),
    ("not_assemblable", {"vendor": dict(VENDOR, C165948=dict(VENDOR["C165948"], componentStatus="no"))}, "assemblable"),
    ("extended_cap", {"policy": {"build_qty": 5, "pcba_service": "Economic", "max_extended_lines": 0}}, "extended"),
])
def test_g2_negative_fail(sandbox, tmp_path, case, kwargs, needle):
    g2_design(sandbox, **kwargs)
    res = parts.check(D)
    assert any(needle in f for f in res["fail"]), res["fail"]
    assert checks.main("G2", D, str(tmp_path)) == checks.FAIL


VARIANT_PART = {"componentCode": "C92014", "componentModelEn": "ANT016008LCD1575MA1", "componentBrandEn": "TDK",
                "componentSpecificationEn": "0603", "componentLibraryType": "expand", "stockCount": 3,
                "componentStatus": "no", "assemblyProcess": "SMT", "dataManualUrl": "x"}


def test_snapshot_covers_variant_builds_g2_verdict_unchanged(sandbox, tmp_path):
    d = sandbox / "pcb" / D
    vm = dict(json.loads(json.dumps(MANIFEST)), ANT1={
        "value": "ANT", "footprint": "Echoes_FAB:ANT016008LCD1575MA1", "supplier_pn": "C92014",
        "mpn": "ANT016008LCD1575MA1", "manufacturer": "TDK", "pins": {"1": "RF"}})
    atomic_write_json(d / "02_circuit/build/variants/gnss/source_manifest.json", vm)
    atomic_write_json(d / "02_circuit/build/variants/alt/source_manifest.json", {"R1": MANIFEST["R1"]})
    fetched = []
    base = fake_fetch(dict(VENDOR, C92014=VARIANT_PART))

    def spy(url):
        fetched.append(url.rsplit("=", 1)[1])
        return base(url)
    # a variant-only line that is Extended, low-stock and not assemblable must not touch the default G2 verdict
    atomic_write_json(d / "02_circuit/build/source_manifest.json", MANIFEST)
    atomic_write_json(d / "04_checks/parts_policy.json",
                      {"build_qty": 5, "pcba_service": "Economic", "max_extended_lines": 1})
    atomic_write_json(d / "04_checks/package_equivalence.json", {"equivalences": {"C165948": {
        "footprint": "USB_C_Receptacle_HRO_TYPE-C-31-M-12", "source": "HRO drawing via SUPPLIER_PN datasheet",
        "reason": "vendor lists the package only as SMD"}}})
    ev = load_json(parts.snapshot(D, fetch=spy))
    assert sorted(fetched) == ["C165948", "C25804", "C92014"]                  # union, each fetched once
    assert ev["builds_covered"] == ["default", "alt", "gnss"]
    assert ev["parts"]["C25804"]["builds"] == ["default", "alt", "gnss"]
    assert ev["parts"]["C165948"]["builds"] == ["default", "gnss"]
    assert ev["parts"]["C92014"]["builds"] == ["gnss"]
    assert ev["parts"]["C92014"]["fields"]["ok"] and ev["parts"]["C92014"]["fields"]["stock"] == 3
    assert ev["source_manifest"].endswith("02_circuit/build/source_manifest.json")
    res = parts.check(D)
    assert not res["fail"] and not res["blocked"] and res["extended_lines"] == 1, res
    assert {l["line"] for l in res["lines"]} == {"C25804", "C165948"}
    assert checks.main("G2", D, str(tmp_path)) == checks.PASS


def test_g2_vendor_unknown_is_blocked(sandbox, tmp_path):
    g2_design(sandbox, vendor={"C25804": VENDOR["C25804"]})
    assert checks.main("G2", D, str(tmp_path)) == checks.BLOCKED


def test_g2_altered_raw_snapshot_is_blocked(sandbox, tmp_path):
    _, ev = g2_design(sandbox)
    raw = sandbox / load_json(ev)["parts"]["C25804"]["raw"]
    raw.write_text(raw.read_text().replace("25000000", "99999999"))
    assert checks.main("G2", D, str(tmp_path)) == checks.BLOCKED


def test_g2_missing_policy_or_snapshot_blocked(sandbox, tmp_path):
    g2_design(sandbox, policy=False)
    assert checks.main("G2", D, str(tmp_path)) == checks.BLOCKED


def test_g2_old_snapshot_is_stale(sandbox, tmp_path):
    g2_design(sandbox)
    later = datetime.datetime.now().astimezone() + datetime.timedelta(days=40)
    assert parts.check(D, today=later)["stale"]


def test_snapshot_is_get_only(monkeypatch):
    seen = {}

    class R(object):
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"{}"

    def fake_urlopen(req, timeout=0):
        seen["method"], seen["data"] = req.get_method(), req.data
        return R()
    monkeypatch.setattr(parts.urllib.request, "urlopen", fake_urlopen)
    parts._get("https://parts.example.invalid/detail?code=C1")
    assert seen == {"method": "GET", "data": None}


# ================================================================== G3 + flow (real KiCad, SKiDL)

@pytest.fixture(scope="module")
def flow_run(demo_flow_routed):
    return demo_flow_routed                     # one routed demo run per session (conftest), shared with G4/G5/G9


def test_flow_end_to_end_routed(flow_run):
    out, rec = flow_run
    assert rec["pass"], [s for s in rec["steps"] if not s["pass"]]
    ids = [s["id"] for s in rec["steps"]]
    for sid in ("F2_erc", "F8_G3_connectivity", "F9_drc_placed", "R4_G3_routed_connectivity", "R5_drc_routed"):
        assert sid in ids
    r5 = next(s for s in rec["steps"] if s["id"] == "R5_drc_routed")["detail"]
    assert r5["unconnected"] == 0 and r5["errors"] == 0 and r5["parity_checked"]
    assert (out / "board_top.png").read_bytes()[:4] == b"\x89PNG" and (out / "schematic.pdf").is_file()


def test_flow_refuses_bad_file_and_nonempty_out(tmp_path):
    bad = tmp_path / "f.json"
    bad.write_text(json.dumps({"schema_id": "x"}))
    with pytest.raises(flow.FlowError):
        flow.run_flow(bad, out=tmp_path / "o")
    (tmp_path / "o2").mkdir()
    (tmp_path / "o2" / "junk").write_text("x")
    with pytest.raises(flow.FlowError):
        flow.run_flow(DEMO / "flow.json", out=tmp_path / "o2")


def test_flow_failing_circuit_stops_dependents(tmp_path):
    root = tmp_path / "src"
    root.mkdir()
    (root / "circuit.py").write_text("import sys; sys.exit(2)\n")
    f = load_json(DEMO / "flow.json")
    f["root"] = str(root)
    fp = tmp_path / "flow.json"
    fp.write_text(json.dumps(f))
    rec = flow.run_flow(fp, out=tmp_path / "out")
    assert not rec["pass"] and [s["id"] for s in rec["steps"]] == ["F1_circuit"]


def test_connectivity_demo_evidence_positive_and_negative():
    if not DEMO_WORK.is_dir():
        pytest.skip("S0 demo work dir not present")
    ok = connectivity.compare(("source", DEMO_WORK / "source_manifest.json"),
                              [("skidl", DEMO_WORK / "demo.net"), ("sch", DEMO_WORK / "sch.net"),
                               ("board", DEMO_WORK / "board_manifest.json")])
    assert ok["pass"]
    bad = connectivity.compare(("source", DEMO_WORK / "source_manifest.json"),
                               [("board", DEMO_WORK / "neg_conn_manifest.json")])
    assert not bad["pass"] and any("R1.1" in e for e in bad["comparisons"]["board"]["differences"])


def g3_design(sandbox, out):
    (sandbox / SYS_REL / "setup").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SYSTEM / "setup/INTERFACE.md", sandbox / SYS_REL / "setup/INTERFACE.md")
    d = sandbox / "pcb" / D
    (d / "02_circuit/build").mkdir(parents=True, exist_ok=True)
    (d / "03_layout").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(out / "source_manifest.json", d / "02_circuit/build/source_manifest.json")
    shutil.copyfile(out / "demo.net", d / ("02_circuit/build/%s.net" % D))
    shutil.copyfile(out / "demo.kicad_sch", d / ("02_circuit/build/%s.kicad_sch" % D))
    shutil.copyfile(out / "demo.kicad_pcb", d / ("03_layout/%s.kicad_pcb" % D))
    return d


def _g3_result(capsys):
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1][len("GATE_RESULT:"):])


def test_g3_pass(sandbox_tools, sandbox, flow_run, tmp_path, capsys):
    g3_design(sandbox, flow_run[0])
    assert checks.main("G3", D, str(tmp_path)) == checks.PASS
    res = _g3_result(capsys)
    assert res["scope"] == "full" and res["board_comparison"] == "EQUAL" and res["reason"].startswith("FULL")
    assert set(load_json(tmp_path / "connectivity.json")["comparisons"]) == {"skidl_netlist", "schematic", "board"}


def test_g3_without_board_is_partial(sandbox_tools, sandbox, flow_run, tmp_path, capsys):
    d = g3_design(sandbox, flow_run[0])
    (d / ("03_layout/%s.kicad_pcb" % D)).unlink()
    assert checks.main("G3", D, str(tmp_path)) == checks.PASS
    res = _g3_result(capsys)
    assert res["scope"] == "pre_board" and res["board_comparison"] == "NOT_RUN" and "PARTIAL" in res["reason"]


def test_g3_board_connectivity_break_fails(sandbox_tools, sandbox, flow_run, tmp_path):
    d = g3_design(sandbox, flow_run[0])
    pcb = d / ("03_layout/%s.kicad_pcb" % D)
    r = hooks.run_kicad([hooks.tool("kicad_python"), str(SYSTEM / "pcbsys/kicad_scripts/board_io.py"), "break_conn",
                         str(pcb), str(pcb), "R1", "1", "/GND"])
    assert r.returncode == 0, r.stderr
    assert checks.main("G3", D, str(tmp_path)) == checks.FAIL
    assert "R1.1" in (tmp_path / "connectivity.json").read_text()


def test_g3_source_edit_fails(sandbox_tools, sandbox, flow_run, tmp_path):
    d = g3_design(sandbox, flow_run[0])
    p = d / "02_circuit/build/source_manifest.json"
    m = load_json(p)
    m["R3"]["pins"]["2"] = "GND"
    atomic_write_json(p, m)
    assert checks.main("G3", D, str(tmp_path)) == checks.FAIL


def test_g3_missing_input_blocked(sandbox_tools, sandbox, flow_run, tmp_path):
    d = g3_design(sandbox, flow_run[0])
    (d / ("02_circuit/build/%s.kicad_sch" % D)).unlink()
    assert checks.main("G3", D, str(tmp_path)) == checks.BLOCKED
