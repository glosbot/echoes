"""G3 on a HIERARCHICAL schematic (root 02_circuit/<D>.kicad_sch + sheets/*.kicad_sch), before placement.

The 2-sheet sch_hier fixture (tests/fixtures/sch_hier_fixture.py, circuit venv) is laid out as a design folder in a
sandbox repo: pre-board G3 proves source == SKiDL netlist == KiCad's netlist of the hierarchy with ERC clean on every
sheet, labelled scope `pre_board` / board comparison NOT_RUN. Negatives: a mis-labelled net, an ERC violation, an ERC
exclusion, an orphan sheet, a missing sheet, a sheet outside the declared inputs, two roots, a missing SKiDL netlist.
Gate level: the record carries the scope, S5 does not accept a partial G3, and a board appearing makes it STALE.
Round-1 verifier defects: G3a the libraries ERC resolves through the project lib tables are fingerprinted (a
project-table footprint removed -> the check FAILs and a recorded G3 is STALE); G3b an ERC rule ignored or
downgraded in the.kicad_pro FAILs unless pcbsys/erc_policy.py allowlists exactly that rule with a written reason.
Round-2 attacker defects: G3b a lowered / malformed erc.pin_map FAILs; G3a the stock libraries are hashed into the
record (external_inputs) and KICAD9_SYMBOL_DIR from the process environment no longer reaches ERC (same id, same
PASS; the control run that does read the altered library FAILs), a stock edit stales the record.
Round-3 attacker defect: G3a the kicad-cli binary was a hidden, redirectable input (PCBSYS_KICAD_CLI to a fake
install passed an ERC the real one fails); G3 now runs only the lock's pinned install (location + sha256, hashed
into the manifest), a fake.bat or a byte copy elsewhere is BLOCKED.
"""

import json
import os
import pathlib
import shutil
import subprocess

import pytest

from pcbsys import checks, erc_policy, gates, hooks, sch_tree
from pcbsys.util import load_json

from conftest import DEMO, REPO, SYS_REL, SYSTEM

D = "fixture"
FIX = pathlib.Path(__file__).resolve().parent / "fixtures" / "sch_hier_fixture.py"


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    old = os.environ.get("ECHOES_REPO_ROOT")
    os.environ["ECHOES_REPO_ROOT"] = str(REPO)
    try:
        py = hooks.tool("circuit_python")
        work = tmp_path_factory.mktemp("g3h")        # SKiDL writes its log files into the cwd: never the tree
        r = subprocess.run([py, str(FIX), str(work / "out")], cwd=str(work), env=hooks.circuit_env(),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    finally:
        if old is None:
            os.environ.pop("ECHOES_REPO_ROOT", None)
        else:
            os.environ["ECHOES_REPO_ROOT"] = old
    assert r.returncode == 0 and "FIXTURE_OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]
    return work / "out"


@pytest.fixture
def design(sandbox_tools, built):
    root = sandbox_tools
    (root / SYS_REL / "setup").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SYSTEM / "setup/INTERFACE.md", root / SYS_REL / "setup/INTERFACE.md")
    c = root / "pcb" / D / "02_circuit"
    (c / "build").mkdir(parents=True)
    for name in ("fixture.kicad_sch", "fixture.kicad_pro", "fp-lib-table", "sym-lib-table"):
        shutil.copyfile(built / name, c / name)
    shutil.copytree(built / "sheets", c / "sheets")
    shutil.copyfile(built / "source_manifest.json", c / "build/source_manifest.json")
    shutil.copyfile(built / "fixture.net", c / "build/fixture.net")
    return root / "pcb" / D


def run(tmp_path, capsys):
    code = checks.main("G3", D, str(tmp_path / "ev"))
    out = capsys.readouterr().out
    res = json.loads(out.strip().splitlines()[-1][len("GATE_RESULT:"):])
    return code, res, out


def test_pre_board_pass_is_labelled_partial(design, tmp_path, capsys):
    code, res, out = run(tmp_path, capsys)
    assert code == checks.PASS, out
    assert res["scope"] == "pre_board" and res["board_comparison"] == "NOT_RUN"
    assert res["reason"].startswith("PARTIAL pre-board") and "NOT_RUN" in res["reason"]
    conn = load_json(tmp_path / "ev/connectivity.json")
    assert set(conn["comparisons"]) == {"skidl_netlist", "schematic"} and conn["pass"]
    assert conn["board_comparison"].startswith("NOT_RUN")
    tree = load_json(tmp_path / "ev/sch_sheets.json")
    assert [i["file"] for i in tree["instances"]] == ["sheets/power_in.kicad_sch", "sheets/logic.kicad_sch"]
    assert tree["project_rules"]["ignored_rules"] == ["global_label_dangling"]
    assert "3/3 sheet instance(s) checked" in out


def test_mislabelled_net_fails(design, tmp_path, capsys):
    f = design / "02_circuit/sheets/power_in.kicad_sch"
    t = f.read_text(encoding="utf-8")
    f.write_text(t.replace('(global_label "LOCAL_A"', '(global_label "LOCAL_X"'), encoding="utf-8")
    code, res, _ = run(tmp_path, capsys)
    assert code == checks.FAIL and "schematic" in res["reason"]
    assert "LOCAL_A != LOCAL_X" in (tmp_path / "ev/connectivity.json").read_text()


def test_erc_violation_fails_even_with_equal_connectivity(design, tmp_path, capsys):
    f = design / "02_circuit/sheets/logic.kicad_sch"
    t = f.read_text(encoding="utf-8").rstrip()
    assert t.endswith(")")
    stub = ('\t(wire (pts (xy 250.19 180.34) (xy 262.89 180.34)) (stroke (width 0) (type default)) '
            '(uuid "0badc0de-0000-4000-8000-000000000001"))\n')
    f.write_text(t[:-1] + stub + ")\n", encoding="utf-8")
    code, res, _ = run(tmp_path, capsys)
    assert code == checks.FAIL and res["reason"].startswith("ERC")
    assert load_json(tmp_path / "ev/connectivity.json")["pass"]          # the netlist itself still matches


def test_erc_exclusion_in_project_fails(design, tmp_path, capsys):
    p = design / "02_circuit/fixture.kicad_pro"
    pro = load_json(p)
    pro["erc"]["erc_exclusions"] = [["wire_dangling|1|1|x|y", ""]]
    p.write_text(json.dumps(pro, indent=2), encoding="utf-8")
    code, res, _ = run(tmp_path, capsys)
    assert code == checks.FAIL and "exclusion" in res["reason"]


def test_orphan_sheet_fails(design, tmp_path, capsys):
    shutil.copyfile(design / "02_circuit/sheets/logic.kicad_sch", design / "02_circuit/sheets/old_logic.kicad_sch")
    code, res, _ = run(tmp_path, capsys)
    assert code == checks.FAIL and "orphan" in res["reason"] and "old_logic" in res["reason"]


def test_missing_sheet_fails(design, tmp_path, capsys):
    (design / "02_circuit/sheets/logic.kicad_sch").unlink()
    code, res, _ = run(tmp_path, capsys)
    assert code == checks.FAIL and "missing" in res["reason"]


def test_sheet_outside_declared_inputs_fails(design, tmp_path, capsys):
    c = design / "02_circuit"
    (c / "other").mkdir()
    shutil.move(str(c / "sheets/logic.kicad_sch"), str(c / "other/logic.kicad_sch"))
    root = c / "fixture.kicad_sch"
    t = root.read_text(encoding="utf-8")
    assert t.count('"sheets/logic.kicad_sch"') == 1
    root.write_text(t.replace('"sheets/logic.kicad_sch"', '"other/logic.kicad_sch"'), encoding="utf-8")
    code, res, _ = run(tmp_path, capsys)
    assert code == checks.FAIL and "not fingerprinted" in res["reason"]


def test_two_roots_are_ambiguous(design, tmp_path, capsys):
    shutil.copyfile(design / "02_circuit/fixture.kicad_sch", design / "02_circuit/build/fixture.kicad_sch")
    code, res, _ = run(tmp_path, capsys)
    assert code == checks.FAIL and "ambiguous" in res["reason"]


def test_missing_skidl_netlist_blocked(design, tmp_path, capsys):
    (design / "02_circuit/build/fixture.net").unlink()
    code, res, _ = run(tmp_path, capsys)
    assert code == checks.BLOCKED and "fixture.net" in res["reason"]


def test_gate_record_scope_stage_and_board_stales(design, sandbox_checkers):
    rec = gates.run_gate(D, "G3")
    assert rec["status"] == "PASS" and rec["scope"] == "pre_board" and rec["board_comparison"] == "NOT_RUN", rec
    ev = gates.evaluate(D, "G3")
    assert ev["status"] == "PASS" and ev["scope"] == "pre_board"
    man = load_json(pathlib.Path(os.environ["ECHOES_REPO_ROOT"]) / rec["input_manifest"])
    paths = {r["path"] for r in man["inputs"]}
    assert "pcb/fixture/02_circuit/sheets/logic.kicad_sch" in paths
    assert "pcb/fixture/02_circuit/fixture.kicad_pro" in paths
    assert "pcb/fixture/03_layout/fixture.kicad_pcb" in man["optional_absent"]
    rows = {r["stage"]: r for r in gates.stage_table(D)}
    assert "G3:full" in rows["S5"]["state"] and "G3:full" in rows["S8"]["state"]
    # the board appears: the pre-board record can no longer be current
    (design / "03_layout").mkdir()
    (design / "03_layout/fixture.kicad_pcb").write_text("(kicad_pcb)", encoding="utf-8")
    ev = gates.evaluate(D, "G3")
    assert ev["status"] == "STALE" and "03_layout/fixture.kicad_pcb" in ev["reason"]
    # a sheet edit stales it as well
    (design / "03_layout/fixture.kicad_pcb").unlink()
    assert gates.evaluate(D, "G3")["status"] == "PASS"
    f = design / "02_circuit/sheets/logic.kicad_sch"
    f.write_text(f.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    ev = gates.evaluate(D, "G3")
    assert ev["status"] == "STALE" and "sheets/logic.kicad_sch" in ev["reason"]


# ----------------------------------------------------------------------------- G3b: ERC rule policy

@pytest.mark.parametrize("rule,sev", [("no_connect_connected", "ignore"), ("pin_not_connected", "warning"),
                                      ("made_up_rule", "ignore"), ("wire_dangling", "off")])
def test_weakened_erc_rule_fails(design, tmp_path, capsys, rule, sev):
    p = design / "02_circuit/fixture.kicad_pro"
    pro = load_json(p)
    pro["erc"]["rule_severities"][rule] = sev
    p.write_text(json.dumps(pro, indent=2), encoding="utf-8")
    code, res, _ = run(tmp_path, capsys)
    assert code == checks.FAIL and "weakens ERC beyond the allowlist" in res["reason"] and rule in res["reason"]


def test_erc_policy_allowlist_is_exact():
    ok = erc_policy.evaluate({"global_label_dangling": "ignore", "pin_to_pin": "error", "footprint_filter": "ignore"})
    assert ok["violations"] == [] and list(ok["allowlisted"]) == ["global_label_dangling"]
    assert all(len(r) > 40 for _, r in erc_policy.ALLOWLIST.values())
    bad = erc_policy.evaluate({"global_label_dangling": "ignore", "label_dangling": "warning", "similar_labels": "ignore"})
    assert [v.split(":")[0].split(" ")[0] for v in bad["violations"]] == ["label_dangling", "similar_labels"]


# ----------------------------------------------------------------------------- G3a: libraries are inputs

def _project_footprint_override(design):
    """Resolve the fixture's resistor footprints through a PROJECT fp-lib-table library (project tables win over
    the global ones in KiCad), with a copy of the stock footprint file."""
    stock = pathlib.Path(hooks.tool("kicad_cli")).parents[1] / "share/kicad/footprints/Resistor_SMD.pretty"
    c = design / "02_circuit"
    (c / "fp/Resistor_SMD.pretty").mkdir(parents=True)
    shutil.copyfile(stock / "R_0402_1005Metric.kicad_mod", c / "fp/Resistor_SMD.pretty/R_0402_1005Metric.kicad_mod")
    (c / "fp-lib-table").write_text('(fp_lib_table\n  (version 7)\n  (lib (name "Resistor_SMD")(type "KiCad")'
                                    '(uri "${KIPRJMOD}/fp/Resistor_SMD.pretty")(options "")(descr ""))\n)\n',
                                    encoding="utf-8")
    return "pcb/%s/02_circuit/fp/Resistor_SMD.pretty/R_0402_1005Metric.kicad_mod" % D


def test_project_library_footprint_is_fingerprinted_and_removal_fails(design, sandbox_checkers, tmp_path, capsys):
    rel = _project_footprint_override(design)
    rec = gates.run_gate(D, "G3")
    assert rec["status"] == "PASS", rec
    man = load_json(pathlib.Path(os.environ["ECHOES_REPO_ROOT"]) / rec["input_manifest"])
    by = {r["path"]: r.get("resolved_by") for r in man["inputs"]}
    assert by[rel] == "g3_libraries"
    assert by["pcb/.tools/kicad_config/9.0/fp-lib-table"] == "g3_libraries"     # global tables too
    assert gates.evaluate(D, "G3")["status"] == "PASS"
    (design / "02_circuit/fp/Resistor_SMD.pretty/R_0402_1005Metric.kicad_mod").unlink()
    ev = gates.evaluate(D, "G3")
    assert ev["status"] == "STALE", ev
    code, res, out = run(tmp_path, capsys)
    assert code == checks.FAIL and "schematic libraries" in res["reason"] and "R_0402_1005Metric" in res["reason"]


def _mini(tmp_path, sym_uri, fp_uri, global_fp=None):
    root = tmp_path / "repo"
    c = root / "pcb/X/02_circuit"
    (c / "lib").mkdir(parents=True)
    (c / "fpl.pretty").mkdir()
    (c / "X.kicad_sch").write_text(
        '(kicad_sch (lib_symbols (symbol "cache:ONLY" (property "Footprint" "gone:NOPE")))\n'
        '  (symbol (lib_id "mylib:U") (property "Footprint" "myfp:F1"))\n'
        '  (symbol (lib_id "Device:R") (property "Footprint" "Resistor_SMD:R_0402"))\n'
        '  (symbol (lib_id "power:GND") (property "Footprint" "")))\n', encoding="utf-8")
    (c / "lib/mylib.kicad_sym").write_text("(kicad_symbol_lib)\n", encoding="utf-8")
    (c / "fpl.pretty/F1.kicad_mod").write_text("(footprint F1)\n", encoding="utf-8")
    (c / "sym-lib-table").write_text('(sym_lib_table (lib (name "mylib")(type "KiCad")(uri "%s")(options "")(descr "")))'
                                     % sym_uri, encoding="utf-8")
    (c / "fp-lib-table").write_text('(fp_lib_table (lib (name "myfp")(type "KiCad")(uri "%s")(options "")(descr "")))'
                                    % fp_uri, encoding="utf-8")
    home = root / "pcb/.tools/kicad_config"
    (home / "9.0").mkdir(parents=True)
    (home / "9.0/sym-lib-table").write_text(
        "(sym_lib_table (lib (name Device)(type KiCad)(uri ${KICAD9_SYMBOL_DIR}/Device.kicad_sym)(options \"\")(descr \"\"))"
        " (lib (name power)(type KiCad)(uri ${KICAD9_SYMBOL_DIR}/power.kicad_sym)(options \"\")(descr \"\")))",
        encoding="utf-8")
    (home / "9.0/fp-lib-table").write_text(
        '(fp_lib_table (lib (name "Resistor_SMD")(type "KiCad")(uri "%s")(options "")(descr "")))'
        % (global_fp or "${KICAD9_FOOTPRINT_DIR}/Resistor_SMD.pretty"), encoding="utf-8")
    return root, c, home


def test_library_resolution_rules(tmp_path):
    root, c, home = _mini(tmp_path, "${KIPRJMOD}/lib/mylib.kicad_sym", "${KIPRJMOD}/fpl.pretty")
    lib = sch_tree.libraries(c / "X.kicad_sch", c, ["X.kicad_sch"], root, home)
    assert lib["problems"] == [], lib
    assert lib["files"] == ["pcb/.tools/kicad_config/9.0/fp-lib-table",
                            "pcb/.tools/kicad_config/9.0/sym-lib-table",
                            "pcb/X/02_circuit/fpl.pretty/F1.kicad_mod",
                            "pcb/X/02_circuit/lib/mylib.kicad_sym"]
    assert lib["stock"] == ["footprint:Resistor_SMD", "symbol:Device", "symbol:power"]
    assert "gone" not in lib["refs"]["footprints"] and "cache" not in lib["refs"]["symbols"]  # cache skipped
    (c / "fpl.pretty/F1.kicad_mod").unlink()
    lib = sch_tree.libraries(c / "X.kicad_sch", c, ["X.kicad_sch"], root, home)
    assert any("footprint myfp:F1 missing" in p for p in lib["problems"])


@pytest.mark.parametrize("sym_uri,fp_uri,global_fp,expect", [
    ("${OTHER}/mylib.kicad_sym", "${KIPRJMOD}/fpl.pretty", None, "does not resolve"),
    ("${KIPRJMOD}/lib/mylib.kicad_sym", "${KIPRJMOD}/fpl.pretty", "C:/elsewhere/Resistor_SMD.pretty",
     "not a stock KiCad library"),
    ("${KIPRJMOD}/../../../../../outside.kicad_sym", "${KIPRJMOD}/fpl.pretty", None, "outside the repo"),
])
def test_library_resolution_problems(tmp_path, sym_uri, fp_uri, global_fp, expect):
    root, c, home = _mini(tmp_path, sym_uri, fp_uri, global_fp)
    lib = sch_tree.libraries(c / "X.kicad_sch", c, ["X.kicad_sch"], root, home)
    assert any(expect in p for p in lib["problems"]), lib["problems"]


# ----------------------------------------------------------------------------- round 2: attacker repros

@pytest.mark.parametrize("pin_map,expect", [
    ([[0] * 12 for _ in range(12)], "pin_map input-no_connect lowered to ok"),       # attack: all-zero matrix
    ([[0] * 12], "is not a 12 x 12 matrix"),
    (None, "is not a 12 x 12 matrix"),
])
def test_r2_lowered_pin_conflict_matrix_fails(design, tmp_path, capsys, pin_map, expect):
    """G3b: KiCad's erc.pin_map narrows ERC like rule_severities; an all-zero matrix hid a power_out conflict."""
    p = design / "02_circuit/fixture.kicad_pro"
    pro = load_json(p)
    pro["erc"]["pin_map"] = pin_map
    p.write_text(json.dumps(pro, indent=2), encoding="utf-8")
    code, res, _ = run(tmp_path, capsys)
    assert code == checks.FAIL and "weakens ERC beyond the allowlist" in res["reason"] and expect in res["reason"]


def test_r2_erc_policy_pin_map_rules():
    assert erc_policy.evaluate({}, erc_policy.KICAD9_PIN_MAP)["violations"] == []          # the default is fine
    stricter = [[2] * 12 for _ in range(12)]
    assert erc_policy.evaluate({}, stricter)["violations"] == []                           # raising is fine
    one = [row[:] for row in erc_policy.KICAD9_PIN_MAP]
    one[8][8] = 1                                                                          # power_out-power_out
    assert erc_policy.evaluate({}, one)["violations"] == [
        "pin_map power_out-power_out lowered to warning (KiCad default error)"]
    assert erc_policy.evaluate({}, erc_keys=["rule_severities", "pin_map_override"])["violations"] == [
        "project erc key 'pin_map_override' is not one pcbsys knows (it could change what ERC reports)"]
    captured = DEMO / "results/20250922_194716/work/release/demo.kicad_pro"
    if not captured.is_file():                 # the rules above ran; only the cross-check with a KiCad-written project is left
        pytest.skip("capability-demo evidence not present (%s): run the demo to produce it"
                    % captured.relative_to(DEMO.parent).as_posix())
    demo = load_json(captured)
    assert demo["erc"]["pin_map"] == erc_policy.KICAD9_PIN_MAP                             # captured from KiCad 9


def _stock_copy(dst, ids, patch_r=False):
    """Copies of the stock symbol libraries the manifest lists; optionally Device:R's first pin -> power_out."""
    src = pathlib.Path(hooks.stock_dirs()["KICAD9_SYMBOL_DIR"])
    dst.mkdir()
    for i in ids:
        shutil.copyfile(src / i.split("/", 1)[1], dst / i.split("/", 1)[1])
    if patch_r:
        f = dst / "Device.kicad_sym"
        t = f.read_text(encoding="utf-8")
        i = t.index('(symbol "R"')
        j = t.index("(pin passive", i)
        f.write_text(t[:j] + "(pin power_out" + t[j + len("(pin passive"):], encoding="utf-8")
    return dst


def test_r2_stock_libraries_are_fingerprinted_and_the_env_cannot_redirect_them(design, sandbox_checkers, tmp_path,
                                                                                capsys, monkeypatch):
    """G3a: the stock libraries were hidden ERC inputs: KICAD9_SYMBOL_DIR pointed at a copy with Device:R's pin type
    changed left `gate show G3` PASS with the same gate_input_id while `check G3` FAILed."""
    rec = gates.run_gate(D, "G3")
    assert rec["status"] == "PASS", rec
    man = load_json(pathlib.Path(os.environ["ECHOES_REPO_ROOT"]) / rec["input_manifest"])
    ext = {r["id"]: r["sha256"] for r in man["external_inputs"]}
    sym = sorted(i for i in ext if i.startswith("${KICAD9_SYMBOL_DIR}/"))
    assert "${KICAD9_SYMBOL_DIR}/Device.kicad_sym" in sym and "${KICAD9_SYMBOL_DIR}/Connector.kicad_sym" in sym
    assert any(i.startswith("${KICAD9_FOOTPRINT_DIR}/Resistor_SMD.pretty/") for i in ext)
    assert "pcb/.tools/kicad_config/9.0/kicad_common.json#environment.vars" in ext
    # 1. the process environment no longer reaches ERC: same id, same result
    alt = _stock_copy(tmp_path / "alt_symbols", sym, patch_r=True)
    monkeypatch.setenv("KICAD9_SYMBOL_DIR", str(alt))
    assert hooks.kicad_env()["KICAD9_SYMBOL_DIR"] == hooks.stock_dirs()["KICAD9_SYMBOL_DIR"] != str(alt)
    ev = gates.evaluate(D, "G3")
    assert ev["status"] == "PASS" and ev["current_gate_input_id"] == rec["gate_input_id"]
    code, res, _ = run(tmp_path, capsys)
    assert code == checks.PASS, res
    monkeypatch.delenv("KICAD9_SYMBOL_DIR")
    # 2. a change of a used stock file stales the record (the pinned dir itself is simulated by a copy)
    same = _stock_copy(tmp_path / "pinned_copy", sym)
    real = hooks.stock_dirs()
    monkeypatch.setattr(hooks, "stock_dirs", lambda cfg=None: dict(real, KICAD9_SYMBOL_DIR=str(same)))
    assert gates.evaluate(D, "G3")["status"] == "PASS"
    (same / "Device.kicad_sym").write_text((alt / "Device.kicad_sym").read_text(encoding="utf-8"), encoding="utf-8")
    ev = gates.evaluate(D, "G3")
    assert ev["status"] == "STALE" and "external_inputs ~${KICAD9_SYMBOL_DIR}/Device.kicad_sym" in ev["reason"]
    (same / "Device.kicad_sym").unlink()
    ev = gates.evaluate(D, "G3")
    assert ev["status"] == "STALE" and "missing_inputs" in ev["reason"]
    # 3. control: an ERC that DOES read the altered library fails (so step 1's PASS proves the env was ignored)
    monkeypatch.setattr(hooks, "stock_dirs", lambda cfg=None: dict(real, KICAD9_SYMBOL_DIR=str(alt)))
    code, res, _ = run(tmp_path, capsys)
    assert code == checks.FAIL and res["reason"].startswith("ERC"), res


def test_r2_kicad_env_forces_stock_dirs_and_drops_inherited_kicad_vars(monkeypatch, tmp_path):
    monkeypatch.setenv("KICAD9_SYMBOL_DIR", str(tmp_path))
    monkeypatch.setenv("KICAD9_FOOTPRINT_DIR", str(tmp_path))
    monkeypatch.setenv("KICAD_USER_TEMPLATE_DIR", str(tmp_path))
    env = hooks.kicad_env()
    pinned = hooks.stock_dirs()
    assert env["KICAD9_SYMBOL_DIR"] == pinned["KICAD9_SYMBOL_DIR"] and env["KICAD9_FOOTPRINT_DIR"] == \
        pinned["KICAD9_FOOTPRINT_DIR"]
    assert pathlib.Path(pinned["KICAD9_SYMBOL_DIR"]).parent.parent.parent == \
        pathlib.Path(hooks.tool_config()["kicad_cli"]).resolve().parent.parent
    assert "KICAD_USER_TEMPLATE_DIR" not in env
    assert hooks.circuit_env()["KICAD9_SYMBOL_DIR"] == pinned["KICAD9_SYMBOL_DIR"]


def test_r2_stock_resolution_rules(tmp_path):
    root, c, home = _mini(tmp_path, "${KIPRJMOD}/lib/mylib.kicad_sym", "${KIPRJMOD}/fpl.pretty")
    sd, fd = tmp_path / "share/symbols", tmp_path / "share/footprints"
    (fd / "Resistor_SMD.pretty").mkdir(parents=True)
    sd.mkdir(parents=True)
    for f in (sd / "Device.kicad_sym", sd / "power.kicad_sym", fd / "Resistor_SMD.pretty/R_0402.kicad_mod"):
        f.write_text("(x)\n", encoding="utf-8")
    dirs = {"KICAD9_SYMBOL_DIR": str(sd), "KICAD9_FOOTPRINT_DIR": str(fd)}
    lib = sch_tree.libraries(c / "X.kicad_sch", c, ["X.kicad_sch"], root, home, dirs)
    assert lib["problems"] == [] and [e["id"] for e in lib["external"]] == [
        "${KICAD9_FOOTPRINT_DIR}/Resistor_SMD.pretty/R_0402.kicad_mod", "${KICAD9_SYMBOL_DIR}/Device.kicad_sym",
        "${KICAD9_SYMBOL_DIR}/power.kicad_sym"]
    (sd / "power.kicad_sym").unlink()
    lib = sch_tree.libraries(c / "X.kicad_sch", c, ["X.kicad_sch"], root, home, dirs)
    assert any("power.kicad_sym missing in the pinned KiCad install" in p for p in lib["problems"])
    (home / "9.0/kicad_common.json").write_text(json.dumps({"environment": {"vars": {"KICAD9_SYMBOL_DIR": "C:/x"}}}),
                                                encoding="utf-8")
    lib = sch_tree.libraries(c / "X.kicad_sch", c, ["X.kicad_sch"], root, home)
    assert any("kicad_common.json defines ['KICAD9_SYMBOL_DIR']" in p for p in lib["problems"])


# ----------------------------------------------------------------------------- round 3: the KiCad binaries are pinned

@pytest.mark.parametrize("kind", ["fake_bat", "byte_copy"])
def test_r3_g3_runs_only_the_pinned_kicad_install(design, sandbox_checkers, tmp_path, capsys, monkeypatch, kind):
    """atk_g3_tool: PCBSYS_KICAD_CLI (or tools.json) pointed kicad-cli, and through it KICAD9_*_DIR, at a fake install
    (a kicad-cli.bat replaying a clean ERC + byte copies of the used stock libraries): same gate_input_id, and G3
    PASSed a schematic the real kicad-cli fails. The binaries are lock-verified now (location + sha256) and hashed
    into the manifest; a byte-identical kicad-cli elsewhere is refused too (its stock dirs are not the pinned ones)."""
    spec = gates.specs(D)["G3"]
    man, gin = gates.build_manifest(D, "G3", spec, None)
    ext = {r["id"]: r["sha256"] for r in man["external_inputs"]}
    lock = load_json(pathlib.Path(os.environ["ECHOES_REPO_ROOT"]) / SYS_REL / "toolchain.lock.json")
    assert ext["kicad_cli (pinned install, lock kicad_cli)"] == lock["tools"]["kicad_cli"]["sha256"]
    assert not man["missing_inputs"]
    fake = tmp_path / "fakekicad/bin"
    fake.mkdir(parents=True)
    for sub in ("symbols", "footprints", "3dmodels"):
        (tmp_path / "fakekicad/share/kicad" / sub).mkdir(parents=True)
    if kind == "fake_bat":
        cli_path = fake / "kicad-cli.bat"
        cli_path.write_text("@echo b09c98053a892ff12d5c4f3c2070ca9bfca20106\r\n", encoding="ascii")
    else:
        cli_path = fake / "kicad-cli.exe"
        shutil.copyfile(hooks.tool("kicad_cli"), cli_path)
    monkeypatch.setenv("PCBSYS_KICAD_CLI", str(cli_path))
    ident = hooks.pinned_tool("kicad_cli")
    assert any("not the lock's pinned install" in p for p in ident["problems"])
    assert (kind == "byte_copy") == (ident["sha256"] == lock["tools"]["kicad_cli"]["sha256"])
    code, res, _ = run(tmp_path, capsys)
    assert code == checks.BLOCKED and "not the pinned install" in res["reason"], res
    man2, gin2 = gates.build_manifest(D, "G3", spec, None)
    assert gin2 != gin and any("g3_kicad_tools" in m for m in man2["missing_inputs"])
    rec = gates.run_gate(D, "G3")                                    # the gate passes the environment through
    assert rec["status"] == "BLOCKED" and "not the pinned install" in rec["reason"], rec
