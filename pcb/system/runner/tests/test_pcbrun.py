"""pcbrun tests: fixtures only (FixtureBoard + stand-in circuit.py / schematic.py / pcbsys boot / kicad-cli),
no KiCad, no network, no writes to real designs. See conftest.py (pcbrun_sb)."""
import copy
import hashlib
import json
import os
import pathlib
import subprocess
import sys

import pytest

pytestmark = pytest.mark.slow          # see pcb/pytest.ini: run with -m "slow or not slow"

import pcbrun

FIX = pathlib.Path(__file__).resolve().parent / "fixtures" / "pcbrun"


def g8_fixture():
    return tuple(json.loads((FIX / "g8" / n).read_text(encoding="utf-8"))
                 for n in ("record.json", "inputs.json", "g8_budget_check.json"))


def r14_only():
    """The trimmed real G8 record, edited so R14 is the only non-PASS row and D14b the only open item."""
    rec, inp, chk = copy.deepcopy(g8_fixture())
    for r in chk["rows"]:
        if r["id"] != "R14_usb_input_mA":
            r["status"] = "PASS"
            if "limit_violation" in r:
                r["limit_violation"] = False
    chk["open_intent_items_blocking_G8"] = [{"id": "D14b", "where": "design_intent.md:781"}]
    return rec, inp, chk


def row(chk, rid):
    return next(r for r in chk["rows"] if r["id"] == rid)


# ------------------------------------------------------------------------------------------- R14 rule (pure)

def test_r14_exact_only_needs_decision():
    rec, inp, chk = r14_only()
    status, facts = pcbrun.classify_g8(rec, inp, chk)
    assert status == "NEEDS_DECISION", facts["broken"]
    assert facts["broken"] == []
    assert rec["status"] == "FAIL"                       # G8 itself stays FAIL
    assert all("condition" in c and "value" in c for c in facts["conditions"])


def test_r14_plus_another_fail_row_fails():
    rec, inp, chk = r14_only()
    row(chk, "J2_connector_margin")["status"] = "FAIL"
    status, facts = pcbrun.classify_g8(rec, inp, chk)
    assert status == "FAIL"
    assert any("exactly one" in b for b in facts["broken"])
    assert {r["id"] for r in facts["non_pass_rows"]} == {"R14_usb_input_mA", "J2_connector_margin"}


def test_real_trimmed_record_fails_and_annotates_owner_decision():
    rec, inp, chk = g8_fixture()
    status, facts = pcbrun.classify_g8(rec, inp, chk, manifest={"decisions": [{"id": "D26", "status": "open"}]})
    assert status == "FAIL"
    r09 = next(r for r in facts["non_pass_rows"] if r["id"] == "R09_off_state_uA")
    assert r09["owner_decision"] == ["D26"] and r09["note"] == "owner decision"
    assert any("open_intent_items" in b for b in facts["broken"])


def test_r14_recomputed_not_stated_fails():
    rec, inp, chk = r14_only()
    row(chk, "R14_usb_input_mA")["recomputed"] = 502.0
    status, facts = pcbrun.classify_g8(rec, inp, chk)
    assert status == "FAIL"
    assert "|recomputed - stated| <= 0.05" in facts["broken"]


def test_r14_blocked_fails():
    rec, inp, chk = r14_only()
    row(chk, "R14_usb_input_mA")["status"] = "BLOCKED"
    status, facts = pcbrun.classify_g8(rec, inp, chk)
    assert status == "FAIL"
    assert "R14 status == FAIL" in facts["broken"]


def test_g8_record_blocked_fails():
    rec, inp, chk = r14_only()
    rec["status"] = "BLOCKED"
    assert pcbrun.classify_g8(rec, inp, chk)[0] == "FAIL"


def test_invalid_waiver_note_fails():
    rec, inp, chk = r14_only()
    chk["waiver_notes"] = ["waiver 0 (R14_usb_input_mA) invalid: no quote"]
    status, facts = pcbrun.classify_g8(rec, inp, chk)
    assert status == "FAIL"
    assert any("waiver" in b for b in facts["broken"])


def test_missing_inputs_fails():
    rec, inp, chk = r14_only()
    inp["missing_inputs"] = ["pcb/X/04_checks/electrical_budget.json"]
    status, facts = pcbrun.classify_g8(rec, inp, chk)
    assert status == "FAIL"
    assert "inputs.json missing_inputs empty" in facts["broken"]


def test_extra_open_intent_item_fails():
    rec, inp, chk = r14_only()
    chk["open_intent_items_blocking_G8"].append({"id": "D26", "where": "x"})
    status, facts = pcbrun.classify_g8(rec, inp, chk)
    assert status == "FAIL"
    assert any("open_intent_items" in b for b in facts["broken"])


def test_r14_operands_checked():
    rec, inp, chk = r14_only()
    row(chk, "R14_usb_input_mA")["vbus_domain_mA"] = 3.2
    assert pcbrun.classify_g8(rec, inp, chk)[0] == "FAIL"
    rec, inp, chk = r14_only()
    assert pcbrun.classify_g8(rec, inp, chk, expect={"ilim500_max_mA": 490.0})[0] == "FAIL"


# ------------------------------------------------------------------------------------------- pure helpers

def test_variant_enumeration_from_fixture():
    got = pcbrun.enumerate_variants(FIX / "FixtureBoard" / "02_circuit" / "src" / "circuit.py")
    assert got == ["pack=P_B", "nav_block=dnp", "protector=true"]


def test_spec_md_counts_parse(tmp_path):
    got = pcbrun.parse_spec_md_counts(FIX / "FixtureBoard" / "00_intent" / "circuit_spec_r6.md")
    assert got == {None: (4, 2, 2), "nav_dnp": (3, 1, 2)}
    p = tmp_path / "x.md"
    p.write_text("## 4. x\nno numbers\n## 5. y\n", encoding="utf-8")
    assert pcbrun.parse_spec_md_counts(p) == "unparsed"


def test_spec_md_counts_default_statement_mentioning_dnp(tmp_path):
    """Regression (first real verify,): the default statement's own context says 'navigation block
    populated, U3/Q1 DNP', which must not make it the nav_dnp statement."""
    p = tmp_path / "spec.md"
    p.write_text("## 4. Build\nDefault build (navigation block populated, U3/Q1 DNP): **52 assembled SUPPLIER_PN lines = 20 "
                 "Basic + 32 Extended** (r6.4); with the navigation block DNP: **47 lines = 18 Basic + 29 Extended**.\n"
                 "## 5. Next\n", encoding="utf-8")
    assert pcbrun.parse_spec_md_counts(p) == {None: (52, 20, 32), "nav_dnp": (47, 18, 29)}


def test_current_spec_md_is_newest_revision(tmp_path):
    """Regression: stage 30 read circuit_spec_r6.md even when circuit_spec_r7.md is the current spec."""
    (tmp_path / "00_intent").mkdir()
    assert pcbrun.current_spec_md(tmp_path) is None
    for n in ("circuit_spec_r6.md", "circuit_spec_r7.md", "circuit_spec_r10.md"):
        (tmp_path / "00_intent" / n).write_text("# x\n", encoding="utf-8")
    assert pcbrun.current_spec_md(tmp_path).name == "circuit_spec_r10.md"
    (tmp_path / "00_intent" / "circuit_spec_r10.md").unlink()
    assert pcbrun.current_spec_md(tmp_path).name == "circuit_spec_r7.md"


def _active_intent(d, target="r8.0"):
    i = d / "00_intent"
    (i / "r8").mkdir(parents=True, exist_ok=True)
    (i / "circuit_spec_r8.md").write_text("# s\n\nRevision %s (2026-09-30, active): t.\n" % target, encoding="utf-8")
    (i / "circuit_spec_r8_x_newer_draft.md").write_text("# newer-numbered draft r8.9\n", encoding="utf-8")
    (i / "circuit_spec_r9.md").write_text("# r9 draft\n\nRevision r9.0 (2026-09-30, no): x.\n", encoding="utf-8")
    (i / "change_manifest_r8_0.json").write_text(json.dumps({"revision": target}), encoding="utf-8")
    (i / "r8" / "architecture.md").write_text("# arch\n", encoding="utf-8")
    (i / "active.json").write_text(json.dumps({
        "schema": "echoes.pcb.active_intent/1", "target_revision": target, "spec": "00_intent/circuit_spec_r8.md",
        "manifest": "00_intent/change_manifest_r8_0.json", "requirements": ["00_intent/r8/architecture.md"]}),
        encoding="utf-8")


def test_current_spec_md_is_the_declared_active_spec(tmp_path):
    """Regression  (E8-01): the newest-filename rule picked the superseded circuit_spec_r8_draft.md; with
    00_intent/active.json the declared spec wins over any higher-numbered file, and a broken declaration fails."""
    _active_intent(tmp_path)
    assert pcbrun.current_spec_md(tmp_path).name == "circuit_spec_r8.md"
    import validation_tab as vt
    assert vt.spec_revision(tmp_path) == ("r8.0", "circuit_spec_r8.md")
    (tmp_path / "00_intent" / "change_manifest_r8_0.json").write_text(json.dumps({"revision": "r8.0 draft"}),
                                                                       encoding="utf-8")
    with pytest.raises(pcbrun.RunnerError, match="active spec"):
        pcbrun.current_spec_md(tmp_path)
    rev, why = vt.spec_revision(tmp_path)
    assert rev is None and "r8.0 draft" in why                                # never a guessed revision


def test_source_inputs_bind_nested_active_requirements(tmp_path, monkeypatch):
    """(a) at the runner: the nested 00_intent/r8/architecture.md is a stage-10/20 input, so editing it changes the
    recorded input hashes (a resumed run re-runs instead of reusing r7.3-era records)."""
    d = tmp_path / "pcb" / "FixtureBoard"
    (d / "02_circuit" / "src").mkdir(parents=True)
    _active_intent(d)
    monkeypatch.setattr(pcbrun.util, "design_dir", lambda design: d)
    des = pcbrun.Design("FixtureBoard")
    arch = (d / "00_intent" / "r8" / "architecture.md").resolve()
    assert arch in {p.resolve() for p in des.source_inputs()}
    before = pcbrun.hash_map(des.source_inputs())
    arch.write_text("# arch\n\nR8-06 changed\n", encoding="utf-8")
    after = pcbrun.hash_map(des.source_inputs())
    assert [k for k in before if before[k] != after.get(k)] == [pcbrun.rel(arch)]


def test_failed_variant_does_not_hide_default_build(tmp_path):
    """Regression: a failed variant (no name) overwrote the default build in stage 50."""
    import types
    run = types.SimpleNamespace(d=types.SimpleNamespace(build=tmp_path / "build"), records={
        "10_circuit_default": {"facts": {"circuit": {"supplier_pn_lines": 4}}},
        "20_variants": {"facts": {"variants": [
            {"override": "pack=P_B", "name": None, "build": None, "circuit": None},
            {"override": "nav_block=dnp", "name": "nav_dnp", "build": str(tmp_path / "nav"), "circuit": {}}]}}})
    got = pcbrun.builds_by_name(run)
    assert got["default"] == (tmp_path / "build", {"supplier_pn_lines": 4})
    assert got["pack=P_B"] == (None, None)
    assert got["nav_dnp"][0] is not None


# ------------------------------------------------------------------------------------------- verify end to end

def test_verify_pass_gates_skip_current_and_run_stale(pcbrun_sb):
    sb = pcbrun_sb
    code, summ, out = sb.run("verify", "--design", "FixtureBoard", "--manifest", "00_intent/change_manifest.json")
    assert code == 0, out
    assert summ["status"] == "PASS"
    st = {s["stage"]: s["status"] for s in summ["stages"]}
    assert st == {"10_circuit_default": "PASS", "20_variants": "PASS", "30_line_counts": "PASS",
                  "40_schematic": "PASS", "50_expected": "PASS", "60_gates": "PASS", "70_g8_classify": "PASS",
                  pcbrun.LINES_STAGE: "PASS", "80_audit": "PASS", "90_approval_pack": "PASS"}
    order = [s["stage"] for s in summ["stages"]]
    assert order.index("70_g8_classify") + 1 == order.index("75_lines") == order.index("80_audit") - 1
    gates = {g["gate"]: g for g in sb.stage(summ, "60_gates")["facts"]["gates"]}
    assert gates["G3"]["action"] == "skipped_current" and gates["G3"]["stage_status"] == "SKIPPED_CURRENT"
    assert gates["G1"]["action"] == "run" and gates["G1"]["status"] == "PASS"
    calls = sb.calls()
    assert any(c.startswith("gate run G1") for c in calls)
    assert not any(c.startswith("gate run G3") for c in calls)
    raw = pathlib.Path(summ["run_dir"]) / "raw" / "gates"
    assert (raw / "G8" / "g8_budget_check.json").is_file() and (raw / "G3" / "record.json").is_file()
    s20 = sb.stage(summ, "20_variants")
    assert s20["facts"]["enumerated"] == ["pack=P_B", "nav_block=dnp", "protector=true"]
    assert {v["name"] for v in s20["facts"]["variants"]} == {"pack_P_B", "nav_dnp", "protector"}
    s50 = sb.stage(summ, "50_expected")
    assert "gates" in s50["facts"]["unchecked"] and all(c["ok"] for c in s50["facts"]["checks"])
    rec = sb.stage(summ, "10_circuit_default")
    for k in ("stage", "status", "started_at", "finished_at", "duration_s", "inputs", "outputs", "commands",
              "facts", "errors", "reused_from"):
        assert k in rec
    c = rec["commands"][0]
    for k in ("argv", "cwd", "exit_code", "timed_out", "duration_s", "stdout", "stderr"):
        assert k in c
    assert pathlib.Path(summ["run_dir"]).joinpath("run.json").is_file()


def test_resume_unchanged_stale_input_and_changed_output(pcbrun_sb):
    sb = pcbrun_sb
    code, summ, _ = sb.run("verify", "--design", "FixtureBoard")
    assert code == 0
    run_dir = summ["run_dir"]
    # unchanged -> RESUMED
    code, summ2, _ = sb.run("verify", "--design", "FixtureBoard", "--resume", run_dir)
    assert code == 0
    st = {s["stage"]: s["status"] for s in summ2["stages"]}
    for n in ("10_circuit_default", "20_variants", "30_line_counts", "40_schematic", "60_gates", "70_g8_classify",
              "75_lines", "80_audit", "90_approval_pack"):
        assert st[n] == "RESUMED", st
    assert {s["effective"] for s in summ2["stages"]} == {"PASS"}
    # changed output of 40 -> 40 and every later stage rerun, 10..30 still RESUMED
    rp = sb.design / "02_circuit" / "build" / "sch" / "sch_report.json"
    rp.write_text(rp.read_text(encoding="utf-8") + " ", encoding="utf-8")
    code, summ3, _ = sb.run("verify", "--design", "FixtureBoard", "--resume", run_dir)
    st = {s["stage"]: s["status"] for s in summ3["stages"]}
    assert [st[n] for n in ("10_circuit_default", "20_variants", "30_line_counts")] == ["RESUMED"] * 3
    assert st["40_schematic"] == "PASS"
    assert st["60_gates"] != "RESUMED" and st["70_g8_classify"] != "RESUMED" and st["90_approval_pack"] == "PASS"
    assert any("sch_report.json changed" in x for x in sb.stage(summ3, "40_schematic")["facts"]["rerun_because"])
    # stale input -> the stage reruns (and everything after it)
    (sb.design / "00_intent" / "design_intent.md").write_text("# changed\n", encoding="utf-8")
    code, summ4, _ = sb.run("verify", "--design", "FixtureBoard", "--resume", run_dir)
    st = {s["stage"]: s["status"] for s in summ4["stages"]}
    assert "RESUMED" not in st.values(), st
    assert any("design_intent.md changed" in x
               for x in sb.stage(summ4, "10_circuit_default")["facts"]["rerun_because"])


@pytest.mark.parametrize("mode,needle", [("exit1", "exit code 1"), ("nomarker", "no CIRCUIT_OK"),
                                         ("errors", "errors")])
def test_circuit_failures(pcbrun_sb, monkeypatch, mode, needle):
    monkeypatch.setenv("FAKE_CIRCUIT_MODE", mode)
    code, summ, _ = pcbrun_sb.run("verify", "--design", "FixtureBoard")
    assert code == 1 and summ["status"] == "FAIL"
    rec = pcbrun_sb.stage(summ, "10_circuit_default")
    assert rec["status"] == "FAIL"
    assert any(needle in e for e in rec["errors"]), rec["errors"]
    if mode == "exit1":
        assert rec["commands"][0]["exit_code"] == 1
    assert "20_variants" in summ["not_run"]          # hard stop after the default build
    assert "90_approval_pack" in summ["not_run"]     # no pack without a PASSing schematic
    assert not (pcbrun_sb.design / "07_approval").exists()


def test_timeout_fails_timed_out(pcbrun_sb, monkeypatch):
    monkeypatch.setenv("FAKE_CIRCUIT_MODE", "sleep")
    code, summ, _ = pcbrun_sb.run("verify", "--design", "FixtureBoard", "--cmd-timeout", "2")
    rec = pcbrun_sb.stage(summ, "10_circuit_default")
    assert code == 1 and rec["status"] == "FAIL"
    assert rec["commands"][0]["timed_out"] is True
    assert any("timed_out" in e for e in rec["errors"])


def test_sch_report_not_rewritten_fails(pcbrun_sb, monkeypatch):
    sb = pcbrun_sb
    assert sb.run("verify", "--design", "FixtureBoard")[0] == 0
    monkeypatch.setenv("FAKE_SCH_MODE", "norewrite")
    code, summ, _ = sb.run("verify", "--design", "FixtureBoard")
    rec = sb.stage(summ, "40_schematic")
    assert code == 1 and rec["status"] == "FAIL"
    assert any("not rewritten" in e for e in rec["errors"])


def test_line_count_mismatch_names_both(pcbrun_sb, monkeypatch):
    monkeypatch.setenv("FAKE_CIRCUIT_MODE", "wrongcount")
    code, summ, _ = pcbrun_sb.run("verify", "--design", "FixtureBoard")
    rec = pcbrun_sb.stage(summ, "30_line_counts")
    assert code == 1 and rec["status"] == "FAIL"
    msg = [e for e in rec["errors"] if e.startswith("default:")][0]
    assert "4 = 2 Basic + 2 Extended" in msg and "5 = 2 Basic + 3 Extended" in msg


def test_g8_r14_only_needs_decision_end_to_end(pcbrun_sb, tmp_path):
    sb = pcbrun_sb
    rec, inp, chk = r14_only()
    p = tmp_path / "g8_check.json"
    p.write_text(json.dumps(chk), encoding="utf-8")
    gates = dict(sb.gates)
    gates["G8"] = {"show": {"status": "NOT_RUN"}, "run_status": "FAIL", "check": str(p)}
    sb.set_gates(gates)
    code, summ, _ = sb.run("verify", "--design", "FixtureBoard", "--manifest", "00_intent/change_manifest.json")
    assert summ["status"] == "NEEDS_DECISION" and code == pcbrun.EXIT_NEEDS_DECISION
    g8 = [g for g in sb.stage(summ, "60_gates")["facts"]["gates"] if g["gate"] == "G8"][0]
    assert g8["status"] == "FAIL"                        # unchanged, never turned into PASS
    assert sb.stage(summ, "70_g8_classify")["status"] == "NEEDS_DECISION"
    # the same with the real-shaped record (R14 + J2 FAIL + R09 BLOCKED) -> FAIL
    gates["G8"]["check"] = str(FIX / "g8" / "g8_budget_check.json")
    sb.set_gates(gates)
    (sb.repo / "fake_pcbsys_state.json").unlink()
    code, summ, _ = sb.run("verify", "--design", "FixtureBoard")
    assert summ["status"] == "FAIL" and sb.stage(summ, "70_g8_classify")["status"] == "FAIL"


def test_g8_pass_is_pass(pcbrun_sb):
    code, summ, _ = pcbrun_sb.run("verify", "--design", "FixtureBoard")
    assert code == 0 and summ["status"] == "PASS"
    assert pcbrun_sb.stage(summ, "70_g8_classify")["status"] == "PASS"


def test_current_failing_gate_is_not_rerun(pcbrun_sb):
    """: a FAIL gate whose record is current for the inputs re-ran on every verify / resume, writing an
    identical record under a new id, so the approval pack (which cites the G8 record id) went stale each time. A
    current record is reused whatever its status; the gate's own status is copied and the stage still fails."""
    sb = pcbrun_sb
    gates = dict(sb.gates)
    gates["G1"] = dict(gates["G1"], run_status="FAIL", run_reason="intent has 1 open item(s): ['D14b']")
    sb.set_gates(gates)
    code, summ, _ = sb.run("verify", "--design", "FixtureBoard")
    assert code == 1 and summ["status"] == "FAIL"
    g1 = [g for g in sb.stage(summ, "60_gates")["facts"]["gates"] if g["gate"] == "G1"][0]
    assert g1["action"] == "run" and g1["status"] == "FAIL"
    records = sorted((sb.design / "reports" / "gates").glob("*_G1"))
    n_calls = len(sb.calls())
    code, summ2, _ = sb.run("verify", "--design", "FixtureBoard")
    assert code == 1 and summ2["status"] == "FAIL"
    g1b = [g for g in sb.stage(summ2, "60_gates")["facts"]["gates"] if g["gate"] == "G1"][0]
    assert g1b["action"] == "skipped_current" and g1b["status"] == "FAIL" and g1b["stage_status"] == "CURRENT_FAIL"
    assert g1b["record"] == g1["record"] and g1b["reason"] == g1["reason"]
    assert sorted((sb.design / "reports" / "gates").glob("*_G1")) == records       # no new record
    assert not any(c.startswith("gate run G1") for c in sb.calls()[n_calls:])
    assert sb.stage(summ2, "60_gates")["status"] == "FAIL"
    assert any("gate G1 status FAIL" in e for e in sb.stage(summ2, "60_gates")["errors"])


# ------------------------------------------------------------------------------------------- locks

def test_kicad_lock_refuses(pcbrun_sb):
    (pcbrun_sb.design / "02_circuit" / "~FixtureBoard.kicad_sch.lck").write_text("{}", encoding="utf-8")
    code, summ, _ = pcbrun_sb.run("verify", "--design", "FixtureBoard")
    assert code == 3 and summ["status"] == "REFUSED"
    assert any("KiCad lock" in r for r in summ["refused"])
    assert summ["stages"] == []


def test_live_runner_lock_refuses_and_stale_is_reclaimed(pcbrun_sb):
    lock = pcbrun_sb.pcb / "system" / "flow_runs" / "pcbrun" / "FixtureBoard" / ".active"
    lock.mkdir(parents=True)
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        (lock / "owner.json").write_text(json.dumps({"pid": p.pid, "argv": ["x"]}), encoding="utf-8")
        code, summ, _ = pcbrun_sb.run("verify", "--design", "FixtureBoard")
        assert code == 3 and any("runner lock" in r for r in summ["refused"])
    finally:
        p.kill()
        p.wait()
    code, summ, _ = pcbrun_sb.run("verify", "--design", "FixtureBoard")
    assert code == 0
    info = json.loads((pathlib.Path(summ["run_dir"]) / "run.json").read_text(encoding="utf-8"))
    assert any("reclaimed" in n for n in info["invocations"][-1]["lock_notes"])
    assert not lock.exists()                             # released after the run


def test_active_writer_process_refuses(pcbrun_sb, monkeypatch):
    monkeypatch.setattr(pcbrun, "list_processes", lambda: [
        {"ProcessId": 999991, "ParentProcessId": 1, "Name": "python.exe",
         "CommandLine": "python.exe C:/x/pcb/FixtureBoard/02_circuit/src/schematic.py"}])
    code, summ, _ = pcbrun_sb.run("verify", "--design", "FixtureBoard")
    assert code == 3 and any("active process" in r for r in summ["refused"])


PCBSYS_VENV_PY = r"<REPO>\pcb\.tools\venvs\pcbsys\Scripts\python.exe"
SYSTEM_DIR = r"<REPO>\pcb\system"


def proc(pid, cmd):
    return {"ProcessId": pid, "ParentProcessId": 1, "Name": "python.exe", "CommandLine": cmd}


def test_writer_probe_matches_scripts_not_the_pcbsys_venv(pcbrun_sb, monkeypatch):
    """Regression: the bare substring "pcbsys" made any process run by the pcbsys VENV python a writer (a
    read-only `python -m http.server` refused the r6.7 iterate with exit 3; pytest would be next). A writer is matched
    by the script / module it runs, at a path boundary."""
    readers = [
        PCBSYS_VENV_PY + r" -m http.server 8000 --directory C:\x\pcb\FixtureBoard\08_review_gate",
        PCBSYS_VENV_PY + r" -I -B -m pytest -q -p no:cacheprovider " + SYSTEM_DIR + r"\runner\tests -k FixtureBoard",
        PCBSYS_VENV_PY + r" -I -B -m pytest " + SYSTEM_DIR + r"\pcbsys\tests\test_gates.py -k FixtureBoard",
        r"python.exe C:\y\boot.py --design FixtureBoard",                          # not the pcbsys boot.py
    ]
    writers = {
        '"%s" -I -B -X utf8 "%s\\pcbsys\\boot.py" gate run G8 --design FixtureBoard' % (PCBSYS_VENV_PY, SYSTEM_DIR):
            "pcbsys/boot.py",
        PCBSYS_VENV_PY + r" -I -B -X utf8 " + SYSTEM_DIR + r"\pcbsys\boot.py gate run G1 --design FixtureBoard":
            "pcbsys/boot.py",
        PCBSYS_VENV_PY + " -m pcbsys status FixtureBoard": "-m pcbsys",
        r"C:\v\python.exe -B C:\x\pcb\FixtureBoard\02_circuit\src\circuit.py nav_block=dnp": "circuit.py",
    }
    for c in readers:
        assert pcbrun.writer_script(c) is None, c
    for c, want in writers.items():
        assert pcbrun.writer_script(c) == want, c
    monkeypatch.setattr(pcbrun, "list_processes", lambda: [proc(999990 + i, c) for i, c in enumerate(readers)])
    code, summ, out = pcbrun_sb.run("iterate", "--design", "FixtureBoard", "--views", "2")
    assert code == 0 and summ["status"] == "UNVERIFIED", out                    # read-only venv processes: no refusal
    boot = next(c for c in writers if "gate run G8" in c)
    monkeypatch.setattr(pcbrun, "list_processes", lambda: [proc(999980, readers[0]), proc(999981, boot)])
    code, summ, _ = pcbrun_sb.run("verify", "--design", "FixtureBoard")
    assert code == 3 and summ["status"] == "REFUSED"
    assert len(summ["refused"]) == 1 and "999981" in summ["refused"][0]        # the boot.py writer only


# ------------------------------------------------------------------------------------------- other actions

def test_state_is_read_only(pcbrun_sb):
    before = sorted(str(p) for p in pcbrun_sb.design.rglob("*"))
    code, summ, _ = pcbrun_sb.run("state", "--design", "FixtureBoard", "--manifest", "00_intent/change_manifest.json")
    assert code == 0
    f = pcbrun_sb.stage(summ, "00_state")["facts"]
    assert set(f["gates"]) == {"G1", "G2", "G3", "G8"} and f["manifest"]["open_decisions"] == ["D14b"]
    assert sorted(str(p) for p in pcbrun_sb.design.rglob("*")) == before


def test_iterate_views_unverified(pcbrun_sb):
    code, summ, _ = pcbrun_sb.run("iterate", "--design", "FixtureBoard", "--views", "2,02_mcu")
    assert code == 0 and summ["status"] == "UNVERIFIED"
    views = pathlib.Path(summ["run_dir"]) / "views"
    assert sorted(p.name for p in views.iterdir()) == ["02_01_power.svg", "03_02_mcu.svg", "UNVERIFIED.txt"]
    assert "not a checkpoint" in (views / "UNVERIFIED.txt").read_text(encoding="utf-8")
    assert not (pcbrun_sb.design / "02_circuit" / "FixtureBoard.kicad_sch").exists()   # the design was only read


def test_preview_dry_run_and_stale_refusal(pcbrun_sb):
    sb = pcbrun_sb
    code, summ, _ = sb.run("verify", "--design", "FixtureBoard")
    assert code == 0
    vr = summ["run_dir"]
    code, ps, out = sb.run("preview", "--design", "FixtureBoard", "--kind", "diagnostic", "--verify-run", vr,
                           "--dry-run")
    assert code == 0, out
    argv = sb.stage(ps, "10_preview_preconditions")["facts"]["argv"]
    assert argv[argv.index("--name") + 1].endswith("_diag_schematic_r1_0")
    assert "render_bundle.py" in " ".join(argv) and argv[-1] == "{out}"
    code, ps, _ = sb.run("preview", "--design", "FixtureBoard", "--kind", "release", "--verify-run", vr, "--dry-run")
    assert code == 3 and any("G2" in r for r in ps["refused"])
    root = sb.design / "02_circuit" / "FixtureBoard.kicad_sch"
    root.write_text(root.read_text(encoding="utf-8") + ";edit\n", encoding="utf-8")
    code, ps, _ = sb.run("preview", "--design", "FixtureBoard", "--kind", "diagnostic", "--verify-run", vr,
                         "--dry-run")
    assert code == 3 and any("re-verify" in r for r in ps["refused"])


def test_preview_accepts_file_regenerated_by_a_later_stage(pcbrun_sb):
    """Regression (r6.5,): stage 10 records lib/<D>_local.kicad_sym as an INPUT, stage 40 (schematic.py)
    rewrites it as an OUTPUT; the preview must compare with the last recorded hash, not refuse."""
    sb = pcbrun_sb
    code, summ, _ = sb.run("verify", "--design", "FixtureBoard")
    assert code == 0
    vr = pathlib.Path(summ["run_dir"])
    s40 = json.loads((vr / "stages" / "40_schematic.json").read_text(encoding="utf-8"))
    key = sorted(s40["outputs"])[0]
    p10 = vr / "stages" / "10_circuit_default.json"
    s10 = json.loads(p10.read_text(encoding="utf-8"))
    s10["inputs"][key] = "0" * 64                     # what the file held before stage 40 regenerated it
    p10.write_text(json.dumps(s10), encoding="utf-8")
    code, ps, out = sb.run("preview", "--design", "FixtureBoard", "--kind", "diagnostic", "--verify-run", str(vr),
                           "--dry-run")
    assert code == 0, out


def test_preview_passes_the_verify_run_manifest_and_its_base(pcbrun_sb):
    """r6.5 P-03: render_bundle gets the verify run's --manifest (run.json invocations) and the manifest's
    base.preview; a verify run without a manifest passes neither and says so; a missing base refuses."""
    sb = pcbrun_sb
    base = sb.design / "reports" / "previews" / "20250101_rg_schematic_r0"
    base.mkdir(parents=True)
    mp = sb.design / "00_intent" / "change_manifest.json"
    doc = json.loads(mp.read_text(encoding="utf-8"))
    doc["base"] = {"preview": "reports/previews/20250101_rg_schematic_r0"}
    mp.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    code, summ, out = sb.run("verify", "--design", "FixtureBoard", "--manifest", "00_intent/change_manifest.json")
    assert code == 0, out
    code, ps, out = sb.run("preview", "--design", "FixtureBoard", "--kind", "owner_decision", "--verify-run",
                           summ["run_dir"], "--dry-run")
    assert code == 0, out
    f = sb.stage(ps, "10_preview_preconditions")["facts"]
    argv = f["argv"]
    assert pathlib.Path(argv[argv.index("--manifest") + 1]) == mp.resolve()
    assert pathlib.Path(argv[argv.index("--base") + 1]) == base.resolve() and argv[-1] == "{out}"
    assert f["manifest"] == "FixtureBoard/00_intent/change_manifest.json"
    assert f["base_preview"] == "FixtureBoard/reports/previews/20250101_rg_schematic_r0" and f["manifest_note"] is None
    code, summ2, _ = sb.run("verify", "--design", "FixtureBoard")
    code, ps, out = sb.run("preview", "--design", "FixtureBoard", "--kind", "owner_decision", "--verify-run",
                           summ2["run_dir"], "--dry-run")
    assert code == 0, out
    f = sb.stage(ps, "10_preview_preconditions")["facts"]
    assert "--manifest" not in f["argv"] and "--base" not in f["argv"] and f["manifest"] is None
    assert "the verify run had no --manifest" in f["manifest_note"]
    doc["base"]["preview"] = "reports/previews/missing"
    mp.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    code, summ3, _ = sb.run("verify", "--design", "FixtureBoard", "--manifest", "00_intent/change_manifest.json")
    code, ps, _ = sb.run("preview", "--design", "FixtureBoard", "--kind", "owner_decision", "--verify-run",
                         summ3["run_dir"], "--dry-run")
    assert code == 3 and any("base.preview reports/previews/missing is not a folder" in r for r in ps["refused"])


def all_recorded_paths(run_dir):
    out = set()
    for p in (pathlib.Path(run_dir) / "stages").glob("*.json"):
        rec = json.loads(p.read_text(encoding="utf-8"))
        out |= set(rec.get("inputs") or {}) | set(rec.get("outputs") or {})
    return out


def test_verify_report_preview_sequence_review_html_is_derived(pcbrun_sb):
    """dashboard.html is regenerated after verify, is never a stage input / output, and a later change of it never
    refuses a preview; `pcbrun report` regenerates it on its own (REVIEW_OK)."""
    sb = pcbrun_sb
    page = sb.design / "08_review_gate" / "dashboard.html"
    code, summ, out = sb.run("verify", "--design", "FixtureBoard")
    assert code == 0 and summ["status"] == "PASS"
    assert summ["review_page"]["status"] == "PASS" and page.is_file()
    assert summ["review_page"]["page"] == "FixtureBoard/08_review_gate/dashboard.html"
    assert sb.stage(summ, "99_review_page")["status"] == "PASS"
    assert "99_review_page" not in [s["stage"] for s in summ["stages"]]              # never part of the verify status
    assert not [k for k in all_recorded_paths(summ["run_dir"]) if "REVIEW" in k]     # never hashed into a record
    assert out.strip().splitlines()[-1].startswith("PCBRUN:") and '"review_page": "PASS"' in out.splitlines()[-1]
    page.write_text(page.read_text(encoding="utf-8") + "<!-- changed after verify -->", encoding="utf-8")
    code, ps, out = sb.run("preview", "--design", "FixtureBoard", "--kind", "diagnostic", "--verify-run",
                           summ["run_dir"], "--dry-run")
    assert code == 0, out                                                             # not refused by dashboard.html
    assert sb.stage(ps, "99_review_page")["status"] == "SKIPPED"                    # a dry run changes nothing
    before = page.read_bytes()
    code, rs, out = sb.run("report", "--design", "FixtureBoard")
    assert code == 0 and rs["status"] == "PASS" and "REVIEW_OK " in out and page.read_bytes() != before
    assert sb.stage(rs, "99_review_page")["facts"]["review_ok"].startswith("REVIEW_OK ")


def test_review_page_runs_only_after_the_preview_is_sealed(pcbrun_sb, monkeypatch):
    sb = pcbrun_sb
    code, summ, _ = sb.run("verify", "--design", "FixtureBoard")
    assert code == 0
    calls, real = [], pcbrun.EXEC

    def fake(argv, cwd, timeout, env):
        s = " ".join(str(x) for x in argv)
        if "preview create" in s:
            calls.append("create")
            folder = sb.design / "reports" / "previews" / argv[argv.index("--name") + 1]
            (folder / "evidence").mkdir(parents=True)
            (folder / "evidence" / "bundle.json").write_text(json.dumps({"bundle_id": "b1", "purpose": "diagnostic"}),
                                                             encoding="utf-8")
            derived = pathlib.Path(argv[argv.index("--derived-dir") + 1])
            derived.mkdir(parents=True, exist_ok=True)
            (derived / "sheet_status.json").write_text("{}", encoding="utf-8")
            seal = sb.design / "reports" / "seals" / "20250101_000000_seal_x.json"
            seal.parent.mkdir(parents=True)
            seal.write_text(json.dumps({"kind": "preview_seal", "seal_id": "s1"}), encoding="utf-8")
            return 0, "CREATED AND SEALED x: record pcb/FixtureBoard/reports/seals/%s (render exit 0)" \
                % seal.name, "", False
        if "preview verify" in s:
            calls.append("verify")
            return 0, "OK", "", False
        if "review_report.py" in s:
            calls.append("report")
        return real(argv, cwd, timeout, env)

    monkeypatch.setattr(pcbrun, "EXEC", fake)
    code, ps, out = sb.run("preview", "--design", "FixtureBoard", "--kind", "diagnostic", "--verify-run",
                           summ["run_dir"])
    assert code == 0, out
    assert calls == ["create", "verify", "report"]                                 # never inside the create window
    assert ps["review_page"]["status"] == "PASS" and not (sb.pcb / "system" / "flow_runs" / "pcbrun" /
                                                          "FixtureBoard" / ".active").exists()


def test_review_page_failure_is_only_a_warning(pcbrun_sb, monkeypatch, tmp_path):
    sb = pcbrun_sb
    bad = tmp_path / "review_report.py"
    bad.write_text("import sys\nprint('boom', file=sys.stderr)\nsys.exit(3)\n", encoding="utf-8")
    monkeypatch.setattr(pcbrun, "REVIEW_REPORT", bad)
    code, summ, out = sb.run("verify", "--design", "FixtureBoard")
    assert code == 0 and summ["status"] == "PASS"                                   # the action is unchanged
    assert summ["review_page"]["status"] == "WARNING" and sb.stage(summ, "99_review_page")["status"] == "WARNING"
    assert "exit code 3" in " ".join(summ["review_page"]["errors"])
    assert any("99_review_page" in ln and "WARNING" in ln for ln in out.splitlines())
    code, rs, _ = sb.run("report", "--design", "FixtureBoard")
    assert code == 1 and rs["status"] == "FAIL"                                     # the report itself fails
    lock = sb.pcb / "system" / "flow_runs" / "pcbrun" / "FixtureBoard" / ".active"
    lock.mkdir(parents=True)
    (lock / "owner.json").write_text(json.dumps({"pid": os.getpid(), "argv": ["x"]}), encoding="utf-8")
    code, rs, _ = sb.run("report", "--design", "FixtureBoard")
    assert code == 3 and rs["status"] == "REFUSED"                                  # never inside another action


def test_pcbrun_routes_decide_and_approvals_to_approvals_py(pcbrun_sb):
    sb = pcbrun_sb
    sb.capsys.readouterr()
    assert sb.mod.main(["approvals", "verify", "--design", "FixtureBoard"]) == 0
    assert '"status": "VERIFIED"' in sb.capsys.readouterr().out
    assert sb.mod.main(["decide", "withdrawal", "--design", "FixtureBoard", "--withdraws", "0" * 64]) == 1
    assert "no quote" in sb.capsys.readouterr().err
    assert not (sb.design / "reports" / "decisions").exists()


# ------------------------------------------------------------------------------------------- 90 approval pack

def pack(sb):
    a = sb.design / "07_approval"
    return json.loads((a / "limits.json").read_text(encoding="utf-8")), (a / "limits.md").read_text(encoding="utf-8")


def g8_fail(sb):
    gates = dict(sb.gates)
    gates["G8"] = dict(gates["G8"], run_status="FAIL")
    sb.set_gates(gates)


STATUS_WORDS = ("approved", "acknowledged", "sheet_status", "sheets.json", "changes requested")


@pytest.mark.skip(reason="needs the design-specific G8 limits reader, which is not shipped (pcbsys/g8_limits.py is an extension point)")
def test_approval_pack_limits_rows_and_no_status_in_design_tree(pcbrun_sb):
    sb = pcbrun_sb
    g8_fail(sb)
    code, summ, _ = sb.run("verify", "--design", "FixtureBoard")
    assert code == 1 and summ["status"] == "FAIL"             # the G8 FAIL fails the run; the pack is still written
    rec = sb.stage(summ, "90_approval_pack")
    assert rec["status"] == "PASS"
    lim, lmd = pack(sb)
    a = sb.design / "07_approval"
    # only limits.json / limits.md: no sheet table, no approval / decision status anywhere in the design tree
    assert sorted(p.name for p in a.iterdir()) == ["limits.json", "limits.md"]
    assert set(rec["outputs"]) == {"FixtureBoard/07_approval/limits.json", "FixtureBoard/07_approval/limits.md"}
    assert not [p for p in sb.design.rglob("*") if "sheet_status" in p.name or p.name.startswith("sheets.")]
    body = json.dumps(lim) + lmd.replace("It is not an approval", "")
    assert not [w for w in STATUS_WORDS if w in body.replace("not_an_approval", "")], "status inside the pack"
    assert lim["_generated"] == pcbrun.GENERATED_BANNER and pcbrun.GENERATED_BANNER in lmd.splitlines()[0]
    # G8: every row of this run's evidence, status unchanged, the gate status on every row
    _, _, chk = g8_fixture()
    g8 = lim["g8"]
    assert g8["gate_status"] == "FAIL" and g8["gate_action"] == "run" and g8["record"].endswith("/record.json")
    assert [r["id"] for r in g8["rows"]] == [r["id"] for r in chk["rows"]]
    assert [r["status"] for r in g8["rows"]] == [r["status"] for r in chk["rows"]]
    assert {r["gate_status"] for r in g8["rows"]} == {"FAIL"}
    rows = {r["id"]: r for r in g8["rows"]}
    r14 = rows["R14_usb_input_mA"]
    assert (r14["op"], r14["limit_value"], r14["unit"], r14["stated"], r14["recomputed"], r14["margin"]) == \
        ("<=", 500.0, "mA", 501.1, 501.09, -1.1)
    assert r14["limit_keys"] == [] and r14["source_note"]
    assert rows["J2_connector_margin"]["margin"] == -3.8 and rows["J1_connector_margin"]["margin"] == 21.7
    r09 = rows["R09_off_state_uA"]
    assert r09["limit_keys"] == ["R09_off_state_max_uA"] and r09["status"] == "BLOCKED"
    assert r09["sources"][0]["quote"] == "cell drain <= **15 uA** | fixture"
    assert r09["sources"][0]["path"] == "pcb/FixtureBoard/00_intent/design_intent.md"
    assert rows["thermal_charger_U2"]["limit_keys"] == ["U2_tj_max_C", "ambient_max_C"]   # budget.py _lim join
    assert rows["J2_connector_margin"]["limit_keys"] == ["J2_contact_rating_A"]
    ent = {e["key"]: e for e in g8["limits_file_entries"]}
    assert len(ent) == 5 and ent["fixture_unused_limit_V"]["used_by_rows"] == []
    assert ent["U2_tj_max_C"]["used_by_rows"] == ["thermal_charger_U2"]
    assert {e["gate_status"] for e in ent.values()} == {"FAIL"}
    # CAD limits with limits_id and the G1 status
    cad = lim["cad"]
    assert cad["limits_id"] == "fx_20250101_r1_abcdef012345" and cad["gate_status"] == "PASS"
    assert [(r["section"], r["item"]) for r in cad["rows"]] == [
        ("board", "thickness_mm"), ("board", "layer_count"), ("outline", "outline"), ("cutouts", "battery_B1"),
        ("keepouts", "antenna"), ("height_envelopes", "cavity_top"), ("anchors", "USB_J3"),
        ("clearances", "board_edge_to_wall_mm")]
    assert cad["not_tabulated"] == ["z_levels"] and {r["gate"] for r in cad["rows"]} == {"G1"}
    # the md table and the header
    assert "| R14_usb_input_mA | FAIL | **FAIL** |" in lmd
    assert "cell drain <= **15 uA** \\| fixture" in lmd                    # pipe escaped inside a table cell
    head = "\n".join(lmd.splitlines()[:12])
    assert "`safety.json` **MISSING**" in head and "`rationale.md` **MISSING**" in head
    assert "- `safety.md`: missing (no safety.json)" in head
    assert rec["facts"]["hand_kept_missing"] == ["07_approval/safety.json", "07_approval/rationale.md"]
    assert summ["approval_pack"]["hand_kept_missing"] == rec["facts"]["hand_kept_missing"]
    assert summ["approval_pack"]["files"] == ["limits.json", "limits.md"]
    # deterministic: a second run writes the same bytes, and reuses the current G8 record
    # instead of writing an identical one under a new id
    code, summ2, _ = sb.run("verify", "--design", "FixtureBoard")
    lim2, lmd2 = pack(sb)
    rec1, rec2 = lim["g8"].pop("record"), lim2["g8"].pop("record")
    act1, act2 = lim["g8"].pop("gate_action"), lim2["g8"].pop("gate_action")
    assert rec1 == rec2 and (act1, act2) == ("run", "skipped_current") and lim2 == lim
    assert lmd2.replace("skipped_current", "run") == lmd


def test_approval_pack_hand_kept_files_untouched(pcbrun_sb):
    sb = pcbrun_sb
    a = sb.design / "07_approval"
    a.mkdir()
    (a / "rationale.md").write_bytes(b"# Rationale (hand-kept)\r\nPending: none.\r\n")
    (a / "notes.txt").write_bytes(b"other file\n")
    before = {n: ((a / n).read_bytes(), (a / n).stat().st_mtime_ns) for n in ("rationale.md", "notes.txt")}
    code, summ, _ = sb.run("verify", "--design", "FixtureBoard")
    assert code == 0
    for n, (data, mt) in before.items():
        assert (a / n).read_bytes() == data and (a / n).stat().st_mtime_ns == mt
    assert not (a / "safety.md").exists()
    rec = sb.stage(summ, "90_approval_pack")
    assert rec["facts"]["hand_kept"] == {"safety.json": "missing", "rationale.md": "present"}
    assert rec["facts"]["hand_kept_missing"] == ["07_approval/safety.json"]
    assert "FixtureBoard/07_approval/rationale.md" in rec["inputs"]                # hashed, never written
    assert not any("rationale" in k or "safety" in k for k in rec["outputs"])
    _, lmd = pack(sb)
    head = "\n".join(lmd.splitlines()[:12])
    assert "`rationale.md` present" in head and "`safety.json` **MISSING**" in head
    # a later edit of the hand-kept file makes the resumed stage 90 rerun (it is an input), still untouched
    (a / "rationale.md").write_bytes(b"# Rationale (hand-kept)\r\nPending: D14b.\r\n")
    code, summ2, _ = sb.run("verify", "--design", "FixtureBoard", "--resume", summ["run_dir"])
    st = {s["stage"]: s["status"] for s in summ2["stages"]}
    assert st["80_audit"] == "RESUMED" and st["90_approval_pack"] == "PASS"
    assert (a / "rationale.md").read_bytes() == b"# Rationale (hand-kept)\r\nPending: D14b.\r\n"
    assert not (a / "safety.md").exists()
    # the interim hand-kept safety.md (no safety.json yet) appearing also reruns it, and stays untouched
    (a / "safety.md").write_bytes(b"# Safety register (interim, hand-kept)\n")
    code, summ3, _ = sb.run("verify", "--design", "FixtureBoard", "--resume", summ["run_dir"])
    rec3 = sb.stage(summ3, "90_approval_pack")
    assert rec3["status"] == "PASS" and any("safety.md now exists" in x for x in rec3["facts"]["rerun_because"])
    assert rec3["facts"]["safety_md"] == "interim, hand-kept (no safety.json yet)"
    assert (a / "safety.md").read_bytes() == b"# Safety register (interim, hand-kept)\n"
    code, summ4, _ = sb.run("verify", "--design", "FixtureBoard", "--resume", summ["run_dir"])
    assert {s["stage"]: s["status"] for s in summ4["stages"]}["90_approval_pack"] == "RESUMED"


def test_approval_pack_generates_safety_md_from_safety_json(pcbrun_sb):
    sb = pcbrun_sb
    a = sb.design / "07_approval"
    a.mkdir()
    (a / "safety.md").write_bytes(b"# interim hand-kept register\n")               # replaced once safety.json exists
    reg = {"schema_id": "echoes.pcb.safety", "schema_version": "1.0.0", "design_id": "FixtureBoard", "items": [
        {"id": "S-01", "concern": "Charging current too high", "hazard": "pack heats", "mitigation": "R3 sets 330 mA",
         "evidence": [{"kind": "gate_row", "ref": "G8 R07 PASS"}], "blocks": "fabrication", "test_owner": "bench",
         "acceptance_criteria": "E3: <= 350 mA at 25 C", "status": "pending_physical"}]}
    (a / "safety.json").write_text(json.dumps(reg), encoding="utf-8")
    code, summ, _ = sb.run("verify", "--design", "FixtureBoard")
    assert code == 0
    rec = sb.stage(summ, "90_approval_pack")
    md = (a / "safety.md").read_text(encoding="utf-8")
    assert md.splitlines()[0] == pcbrun.GENERATED_BANNER and "| fabrication | - | S-01 | - |" in md
    assert "FixtureBoard/07_approval/safety.md" in rec["outputs"] and "FixtureBoard/07_approval/safety.json" in rec["inputs"]
    assert rec["facts"]["safety_md"] == "generated from safety.json" and rec["facts"]["safety_json_problems"] == []
    assert summ["approval_pack"]["files"] == ["limits.json", "limits.md", "safety.md"]
    reg["items"][0]["status"] = "mitigated"
    reg["items"][0]["evidence"] = []                                               # no evidence -> never mitigated
    reg["items"][0]["by"] = "owner"                                                 # no decision in the register
    (a / "safety.json").write_text(json.dumps(reg), encoding="utf-8")
    before = (a / "safety.md").read_bytes()
    code, summ, _ = sb.run("verify", "--design", "FixtureBoard")
    rec = sb.stage(summ, "90_approval_pack")
    assert code == 1 and rec["status"] == "FAIL" and (a / "safety.md").read_bytes() == before
    errs = " | ".join(rec["errors"])
    assert "status mitigated without evidence" in errs and "field 'by'" in errs


def test_approval_pack_runs_on_gate_fail_and_shows_not_run_g8(pcbrun_sb):
    sb = pcbrun_sb
    gates = dict(sb.gates)
    gates["G1"] = dict(gates["G1"], run_status="FAIL")
    sb.set_gates(gates)
    code, summ, _ = sb.run("verify", "--design", "FixtureBoard", "--gates", "G1,G3")
    assert code == 1 and sb.stage(summ, "60_gates")["status"] == "FAIL"
    assert sb.stage(summ, "90_approval_pack")["status"] == "PASS"
    lim, lmd = pack(sb)
    assert lim["g8"]["gate_status"] == "NOT_RUN" and lim["g8"]["rows"] == []
    assert {e["gate_status"] for e in lim["g8"]["limits_file_entries"]} == {"NOT_RUN"}
    assert {r["gate_status"] for r in lim["cad"]["rows"]} == {"FAIL"}          # G1 FAIL printed on every CAD row
    assert "G8 gate status: **NOT_RUN**" in lmd and "No G8 rows" in lmd


@pytest.mark.parametrize("kind,tag,purpose", [("diagnostic", "diag", "diagnostic"),
                                              ("owner_decision", "decision", "owner_decision"),
                                              ("release", "rg", "stage_approval")])
def test_preview_kind_purpose_and_derived_dir(pcbrun_sb, kind, tag, purpose):
    sb = pcbrun_sb
    gates = dict(sb.gates)
    gates["G2"] = {"show": {"status": "NOT_RUN"}, "run_status": "PASS"}
    sb.set_gates(gates)
    code, summ, _ = sb.run("verify", "--design", "FixtureBoard", "--with-g2")
    assert code == 0
    code, ps, out = sb.run("preview", "--design", "FixtureBoard", "--kind", kind, "--verify-run", summ["run_dir"],
                           "--dry-run")
    assert code == 0, out
    f = sb.stage(ps, "10_preview_preconditions")["facts"]
    argv = f["argv"]
    assert f["purpose"] == purpose and pcbrun.PREVIEW_PURPOSE[kind] == purpose
    assert argv[argv.index("--name") + 1].endswith("_%s_schematic_r1_0" % tag)
    assert argv[argv.index("--kind") + 1] == kind and argv[-1] == "{out}"
    derived = pathlib.Path(argv[argv.index("--derived-dir") + 1])
    assert derived == pathlib.Path(ps["run_dir"]) / "derived"                  # the preview run dir, not the design
    assert sb.design not in derived.parents

# ------------------------------------------------------------------------------------------- 75 lines

LINES_REL = "FixtureBoard/08_review_gate/lines.json"


def lines_doc(sb):
    return json.loads((sb.design / "08_review_gate" / "lines.json").read_text(encoding="utf-8"))


def write_lines(sb, doc):
    (sb.design / "08_review_gate" / "lines.json").write_text(json.dumps(doc, indent=1), encoding="utf-8")


def drop_tp1(sb):
    """The fixture catalogue without TP1's tap: one part on no line (TP1 is on no other line)."""
    doc = lines_doc(sb)
    p01 = next(ln for ln in doc["lines"] if ln["id"] == "P01")
    p01["taps"] = [t for t in p01["taps"] if t["ref"] != "TP1"]
    write_lines(sb, doc)


def with_g2(sb):
    gates = dict(sb.gates)
    gates["G2"] = {"show": {"status": "NOT_RUN"}, "run_status": "PASS"}
    sb.set_gates(gates)


def preview_dry(sb, kind, vr):
    return sb.run("preview", "--design", "FixtureBoard", "--kind", kind, "--verify-run", vr, "--dry-run")


def test_lines_stage_pass_facts_and_summary(pcbrun_sb):
    sb = pcbrun_sb
    code, summ, out = sb.run("verify", "--design", "FixtureBoard")
    assert code == 0, out
    rec = sb.stage(summ, "75_lines")
    assert rec["status"] == "PASS" and rec["errors"] == []
    keys = set(rec["inputs"])                                                          # hash-bound: netlist + lines
    validator = [k for k in keys if k.endswith("/runner/lines.py")]
    assert len(validator) == 1 and keys - set(validator) == {"FixtureBoard/02_circuit/build/FixtureBoard.net",
                                                             LINES_REL}
    f = rec["facts"]
    assert (f["status"], f["parts"], f["nets"], f["lines"], f["absent_inputs"]) == ("PASS", "5/5", "4/4", 3, [])
    assert f["marker"].startswith("LINES_PASS ") and f["result"].endswith("/raw/lines_check.json")
    assert f["netlist_sha256"] == lines_doc(sb)["netlist"]["sha256"]
    assert summ["lines"]["status"] == "PASS" and summ["lines"]["stage_status"] == "PASS"
    assert summ["lines"]["reason"] == "0 parts / 0 nets without an explained line"


def test_lines_missing_or_uncovered_fails_verify_and_resume_reruns(pcbrun_sb):
    sb = pcbrun_sb
    lp = sb.design / "08_review_gate" / "lines.json"
    keep = lp.read_bytes()
    lp.unlink()
    code, summ, _ = sb.run("verify", "--design", "FixtureBoard")
    assert code == pcbrun.EXIT_FAIL and summ["status"] == "FAIL"
    rec = sb.stage(summ, "75_lines")
    assert rec["status"] == "FAIL" and rec["facts"]["absent_inputs"] == [LINES_REL]
    assert rec["errors"][0].startswith("5 parts / 4 nets without an explained line; no lines.json")
    assert summ["lines"]["missing"] is True and summ["lines"]["reason"].startswith("5 parts / 4 nets without an")
    blk = next(b for b in summ["blockers"] if b.get("stage") == "75_lines")
    assert blk["owner"] == "line catalogue (08_review_gate/lines.json)"
    st = {s["stage"]: s["status"] for s in summ["stages"]}
    assert st["80_audit"] != "NOT_RUN" and st["90_approval_pack"] == "PASS" and summ["not_run"] == []  # no hard stop
    # the catalogue appears, one part short: the resumed run reruns 75 (a FAIL is never reused), 10..70 reused
    lp.write_bytes(keep)
    drop_tp1(sb)
    code, ps, _ = preview_dry(sb, "diagnostic", summ["run_dir"])        # the verify run no longer describes it
    assert code == 3 and any("lines.json now exists" in r for r in ps["refused"]), ps["refused"]
    code, summ2, _ = sb.run("verify", "--design", "FixtureBoard", "--resume", summ["run_dir"])
    st = {s["stage"]: s["status"] for s in summ2["stages"]}
    assert code == 1 and st["70_g8_classify"] == "RESUMED" and st["75_lines"] == "FAIL"
    rec = sb.stage(summ2, "75_lines")
    assert rec["facts"]["rerun_because"] == ["status FAIL is not reusable"] and rec["facts"]["absent_inputs"] == []
    assert rec["errors"][0] == "1 parts / 0 nets without an explained line"
    assert rec["facts"]["uncovered_parts"] == ["TP1"] and rec["facts"]["parts"] == "4/5"
    # fixed: PASS again, exit 0
    lp.write_bytes(keep)
    code, summ3, _ = sb.run("verify", "--design", "FixtureBoard", "--resume", summ["run_dir"])
    assert code == 0 and sb.stage(summ3, "75_lines")["status"] == "PASS"


def test_lines_stale_netlist_binding_fails(pcbrun_sb):
    sb = pcbrun_sb
    doc = lines_doc(sb)
    doc["netlist"]["sha256"] = "0" * 64
    write_lines(sb, doc)
    code, summ, _ = sb.run("verify", "--design", "FixtureBoard")
    rec = sb.stage(summ, "75_lines")
    assert code == 1 and rec["status"] == "FAIL" and rec["facts"]["stale"] is True
    assert rec["errors"][0].startswith("0 parts / 0 nets without an explained line; stale: written for another")
    assert rec["facts"]["parts"] == "5/5"                               # coverage still counted on this netlist


def test_lines_fail_blocks_answerable_previews_not_diagnostic(pcbrun_sb):
    sb = pcbrun_sb
    with_g2(sb)
    drop_tp1(sb)
    code, summ, _ = sb.run("verify", "--design", "FixtureBoard", "--with-g2")
    assert code == 1 and sb.stage(summ, "75_lines")["status"] == "FAIL"
    vr = summ["run_dir"]
    for kind, purpose in (("owner_decision", "owner_decision"), ("release", "stage_approval")):
        code, ps, out = preview_dry(sb, kind, vr)
        assert code == pcbrun.EXIT_REFUSED and ps["status"] == "REFUSED", out
        msg = [r for r in ps["refused"] if "75_lines" in r]
        assert len(msg) == 1 and msg[0].startswith("a %s preview needs 75_lines PASS, it is FAIL: 1 parts / 0 nets "
                                                   "without an explained line" % purpose), ps["refused"]
    code, ps, out = preview_dry(sb, "diagnostic", vr)
    assert code == 0, out                                               # a diagnostic preview stays allowed
    lf = sb.stage(ps, "10_preview_preconditions")["facts"]["lines"]
    assert lf["stage_status"] == "FAIL" and lf["required"] is False


def test_lines_edit_after_verify_needs_reverify_for_every_preview(pcbrun_sb):
    sb = pcbrun_sb
    code, summ, _ = sb.run("verify", "--design", "FixtureBoard")
    assert code == 0
    vr = summ["run_dir"]
    assert preview_dry(sb, "owner_decision", vr)[0] == 0
    doc = lines_doc(sb)
    doc["lines"][1]["why"] = "Gives the pin a known level at power-up."                  # still a valid catalogue
    write_lines(sb, doc)
    for kind in ("owner_decision", "diagnostic"):
        code, ps, _ = preview_dry(sb, kind, vr)
        assert code == pcbrun.EXIT_REFUSED, kind
        assert any("changed since the verify run" in r and "lines.json changed" in r for r in ps["refused"]), ps
    code, summ2, _ = sb.run("verify", "--design", "FixtureBoard", "--resume", vr)
    st = {s["stage"]: s["status"] for s in summ2["stages"]}
    assert code == 0 and st["70_g8_classify"] == "RESUMED" and st["75_lines"] == "PASS"
    assert any("lines.json changed" in x for x in sb.stage(summ2, "75_lines")["facts"]["rerun_because"])
    assert preview_dry(sb, "owner_decision", vr)[0] == 0                                 # current again


def test_lines_verify_run_without_stage_75(pcbrun_sb):
    """A verify run older than the line check: answerable previews refuse, a diagnostic one goes ahead."""
    sb = pcbrun_sb
    code, summ, _ = sb.run("verify", "--design", "FixtureBoard")
    assert code == 0
    (pathlib.Path(summ["run_dir"]) / "stages" / "75_lines.json").unlink()
    code, ps, _ = preview_dry(sb, "owner_decision", summ["run_dir"])
    assert code == 3 and any("predates the line check" in r for r in ps["refused"])
    assert preview_dry(sb, "diagnostic", summ["run_dir"])[0] == 0
