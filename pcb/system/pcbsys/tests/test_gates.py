"""Gate records: fingerprints, evidence, statuses, prerequisites, lock, crash-safe writes.
Round 3: gates.json cannot define a G<n> / RG-* id pcbsys has not implemented (it defined G4 as a PASS one-liner);
such a gate evaluates BLOCKED whatever run_state says; a stage is done only when its prerequisites PASS too.
Round 4 (atk_cli: cli.py was in no checker list; doctored, G8 run, restored -> still PASS): every manifest carries
`package`, every file of the running pcbsys package, so any package change stales every gate."""

import json
import os
import pathlib

import pytest

from pcbsys import gates, run_state as rs, util

D = "TestBoard"


def spec(cmd, inputs=("pcb/TestBoard/in.txt",), prereqs=(), checker=("pcb/TestBoard/checker.py",)):
    return {"title": "t", "inputs": list(inputs), "checker": list(checker), "checker_version": "t 1",
            "config": {}, "prereqs": list(prereqs), "command": ["{python}", "-c", cmd], "outputs": []}


@pytest.fixture
def board(sandbox):
    d = sandbox / "pcb" / D
    (d / "in.txt").write_text("v1", encoding="utf-8")
    (d / "checker.py").write_text("# checker v1\n", encoding="utf-8")
    specs = {"GA": spec("print('ok')"), "GF": spec("import sys; sys.exit(1)"),
             "GB": spec("import sys; print('GATE_RESULT:{\"reason\": \"tool missing\"}'); sys.exit(3)"),
             "GD": spec("print('dep')", prereqs=["GA"])}
    (d / "gates.json").write_text(json.dumps({"gates": specs}), encoding="utf-8")
    return d


def test_pass_record_and_evidence(board, sandbox):
    rec = gates.run_gate(D, "GA")
    assert rec["status"] == "PASS" and rec["exit_code"] == 0
    assert {pathlib.Path(e["path"]).name for e in rec["evidence"]} == {"stdout.txt", "stderr.txt"}
    for e in rec["evidence"]:
        assert util.sha256_file(sandbox / e["path"]) == e["sha256"]
    ev = gates.evaluate(D, "GA")
    assert ev["status"] == "PASS" and ev["current_gate_input_id"] == rec["gate_input_id"]
    st = rs.load(D)
    assert st["schema_version"] == "3.0.0" and st["jobs"][-1]["status"] == "done"
    assert not (board / "run_state.lock").exists()


def test_fail_and_blocked_exit_codes(board):
    assert gates.run_gate(D, "GF")["status"] == "FAIL"
    rec = gates.run_gate(D, "GB")
    assert rec["status"] == "BLOCKED" and rec["reason"] == "tool missing"


def test_stale_input(board):
    gates.run_gate(D, "GA")
    (board / "in.txt").write_text("v2", encoding="utf-8")
    ev = gates.evaluate(D, "GA")
    assert ev["status"] == "STALE" and "in.txt" in ev["reason"]


def test_stale_checker_change(board):
    gates.run_gate(D, "GA")
    (board / "checker.py").write_text("# checker v2\n", encoding="utf-8")
    assert gates.evaluate(D, "GA")["status"] == "STALE"


def test_unrelated_change_does_not_stale(board):
    gates.run_gate(D, "GA")
    (board / "unrelated.txt").write_text("x", encoding="utf-8")
    assert gates.evaluate(D, "GA")["status"] == "PASS"


def test_missing_evidence_is_not_pass(board, sandbox):
    rec = gates.run_gate(D, "GA")
    os.unlink(sandbox / rec["evidence"][0]["path"])
    ev = gates.evaluate(D, "GA")
    assert ev["status"] == "NOT_RUN" and "evidence" in ev["reason"]


def test_altered_evidence_is_not_pass(board, sandbox):
    rec = gates.run_gate(D, "GA")
    (sandbox / rec["evidence"][0]["path"]).write_text("forged", encoding="utf-8")
    assert gates.evaluate(D, "GA")["status"] == "NOT_RUN"


@pytest.mark.parametrize("damage", [None, "evidence", "manifest", "migration"])
def test_explicit_design_rename_keeps_evidence_intact_but_stale(board, sandbox, damage):
    rec = gates.run_gate(D, "GA")
    st = rs.load(D)
    record_rel = st["gates"]["GA"]["record"]
    record_bytes = (sandbox / record_rel).read_bytes()
    renamed = "RenamedBoard"
    target = board.with_name(renamed)
    assert board.parent == target.parent == sandbox / "pcb"
    board.rename(target)
    st["design"] = renamed
    st["evidence_path_migrations"] = [{"from": "pcb/" + D, "to": "pcb/" + renamed}]
    for key in ("record", "input_manifest"):
        st["gates"]["GA"][key] = st["gates"]["GA"][key].replace("pcb/" + D, "pcb/" + renamed)
    new_record = sandbox / st["gates"]["GA"]["record"]
    assert new_record.read_bytes() == record_bytes
    if damage in ("evidence", "manifest"):
        old_rel = rec["evidence"][0]["path"] if damage == "evidence" else rec["input_manifest"]
        new_path = sandbox / old_rel.replace("pcb/" + D, "pcb/" + renamed)
        new_path.write_text("altered", encoding="utf-8")
    elif damage == "migration":
        st["evidence_path_migrations"][0]["to"] = "pcb/../elsewhere"
    result = gates.evaluate(renamed, "GA", st)
    assert result["status"] == ("STALE" if damage is None else "NOT_RUN"), result
    if damage is None:
        assert "previous design TestBoard" in result["reason"]
        assert result["gate_input_id"] == rec["gate_input_id"]


def test_tampered_record_is_not_pass(board, sandbox):
    gates.run_gate(D, "GF")
    st = rs.load(D)
    p = sandbox / st["gates"]["GF"]["record"]
    doc = json.loads(p.read_text(encoding="utf-8"))
    doc["status"] = "PASS"
    p.write_text(json.dumps(doc), encoding="utf-8")
    ev = gates.evaluate(D, "GF")
    assert ev["status"] == "NOT_RUN" and "INTEGRITY" in ev["reason"]


def test_missing_record_and_no_record(board, sandbox):
    assert gates.evaluate(D, "GA")["status"] == "NOT_RUN"
    rec = gates.run_gate(D, "GA")
    os.unlink(sandbox / rs.load(D)["gates"]["GA"]["record"])
    assert gates.evaluate(D, "GA")["status"] == "NOT_RUN"


def test_missing_declared_input_cannot_pass(board):
    os.unlink(board / "in.txt")
    rec = gates.run_gate(D, "GA")
    assert rec["status"] == "FAIL" and "missing" in rec["reason"]


def test_prerequisite_not_run_blocks(board):
    rec = gates.run_gate(D, "GD")
    assert rec["status"] == "BLOCKED" and "GA" in rec["reason"]


def test_prerequisite_stale_propagates(board):
    gates.run_gate(D, "GA")
    assert gates.run_gate(D, "GD")["status"] == "PASS"
    (board / "in.txt").write_text("v2", encoding="utf-8")
    ev = gates.evaluate(D, "GD")
    assert ev["status"] == "STALE"


def test_rerun_prerequisite_stales_dependent(board):
    gates.run_gate(D, "GA")
    gates.run_gate(D, "GD")
    gates.run_gate(D, "GA")                   # new record => GD manifest (prereq record hash) moved
    assert gates.evaluate(D, "GD")["status"] == "STALE"


def test_review_records(board, sandbox):
    art = board / "schematic.pdf"
    art.write_bytes(b"%PDF-fake")
    rec = {"kind": "review", "reviewer": "owner", "disposition": "PASS_WITH_NOTES",
           "findings": [{"id": "F1", "severity": "must", "text": "x", "resolved": False}],
           "reviewed_inputs": [{"path": util.to_rel(art, sandbox), "sha256": util.sha256_file(art)}]}
    p = board / "reports" / "r.json"
    data = util.dumps_json(rec)
    util.write_once(p, data)
    st = rs.load(D, create=True)
    st["reviews"]["RG-schematic"] = {"record": util.to_rel(p, sandbox), "record_sha256": util.sha256_bytes(data)}
    rs.save(D, st)
    assert gates.evaluate(D, "RG-schematic")["status"] == "FAIL"     # open must finding
    rec["findings"][0]["resolved"] = True
    data = util.dumps_json(rec)
    util.atomic_write_bytes(p, data)
    st["reviews"]["RG-schematic"]["record_sha256"] = util.sha256_bytes(data)
    rs.save(D, st)
    assert gates.evaluate(D, "RG-schematic")["status"] == "PASS"
    art.write_bytes(b"%PDF-changed")
    assert gates.evaluate(D, "RG-schematic")["status"] == "STALE"


def test_stage_table(board):
    rows = {r["stage"]: r for r in gates.stage_table(D)}
    assert rows["S1"]["state"] == "ready"
    assert "RG-schematic" in rows["S4"]["state"]


# ------------------------------------------------------------------ lock / resume / atomic writes

def test_lock_refuses_live_foreign_owner(board):
    ld = board / "run_state.lock"
    ld.mkdir()
    util.atomic_write_json(ld / "owner.json", {"pid": os.getppid(), "hostname": __import__("socket").gethostname(),
                                               "agent": "other", "started_at": "x"})
    with pytest.raises(rs.LockError):
        gates.run_gate(D, "GA")


def test_lock_takeover_dead_owner_without_jobs(board):
    ld = board / "run_state.lock"
    ld.mkdir()
    util.atomic_write_json(ld / "owner.json", {"pid": 99999999, "hostname": __import__("socket").gethostname(),
                                               "agent": "crashed", "started_at": "x"})
    assert gates.run_gate(D, "GA")["status"] == "PASS"


def test_lock_dead_owner_with_live_job_refuses(board):
    st = rs.load(D, create=True)
    st["jobs"].append({"id": "j", "kind": "fusion", "pid": None, "status": "running"})
    rs.save(D, st)
    ld = board / "run_state.lock"
    ld.mkdir()
    util.atomic_write_json(ld / "owner.json", {"pid": 99999999, "hostname": __import__("socket").gethostname(),
                                               "agent": "crashed", "started_at": "x"})
    with pytest.raises(rs.LockError):
        gates.run_gate(D, "GA")


def test_resume_marks_dead_local_job_abandoned(board):
    st = rs.load(D, create=True)
    st["jobs"].append({"id": "j", "kind": "gate", "pid": 99999999, "status": "running"})
    rs.save(D, st)
    gates.run_gate(D, "GA")
    jobs = {j["id"]: j for j in rs.load(D)["jobs"]}
    assert jobs["j"]["status"] == "abandoned"


def test_atomic_write_crash_keeps_old(tmp_path, monkeypatch):
    p = tmp_path / "state.json"
    util.atomic_write_json(p, {"v": 1})

    def boom(a, b):
        raise OSError("simulated crash at rename")
    monkeypatch.setattr(util.os, "replace", boom)
    with pytest.raises(OSError):
        util.atomic_write_json(p, {"v": 2})
    assert json.loads(p.read_text()) == {"v": 1}
    assert [x.name for x in tmp_path.iterdir()] == ["state.json"]


def test_write_once_conflict(tmp_path):
    p = tmp_path / "rec.json"
    assert util.write_once(p, b"a")
    assert not util.write_once(p, b"a")
    with pytest.raises(util.ImmutableConflict):
        util.write_once(p, b"b")


def test_g1_checker_refuses_template_current(sandbox, demo_doc, capsys):
    from pcbsys import checks, identity
    lim = sandbox / "pcb/TestBoard/01_limits"
    doc = identity.reidentify(dict(demo_doc, design_id="TestBoard"),
                              util.sha256_file(sandbox / util.SYS_REL / "schemas/limits.schema.json"))
    util.atomic_write_json(lim / "current.json", doc)
    assert checks.main("G1", "TestBoard", str(sandbox / "ev")) == checks.FAIL
    assert "template masquerading" in capsys.readouterr().out


# ----------------------------------------------------------------------------- round 2: design-local gates.json

@pytest.mark.parametrize("override", [
    {"title": "G3", "inputs": ["pcb/TestBoard/in.txt"], "checker": ["pcb/TestBoard/checker.py"],
     "checker_version": "g3 0.4.0", "config": {}, "prereqs": [], "command": ["{python}", "-c", "print('ok')"],
     "outputs": []},                                                # the attacker's replacement spec
    {"command": ["{python}", "-c", "print('ok')"]},                 # one weakening key
    {"extra_inputs": ["pcb/TestBoard/in.txt"], "resolved_inputs": []},   # dropping the library resolver
])
def test_r2_gates_json_cannot_replace_a_builtin_gate(board, capsys, override):
    (board / "gates.json").write_text(json.dumps({"gates": {"G3": override}}), encoding="utf-8")
    with pytest.raises(gates.GateSpecError, match="redefines built-in gate G3"):
        gates.specs(D)
    with pytest.raises(gates.GateSpecError):
        gates.evaluate(D, "G3")
    from pcbsys import cli
    assert cli.main(["gate", "show", "G3", "--design", D]) == 1
    assert "GATE SPEC REFUSED" in capsys.readouterr().err


def test_r2_gates_json_may_only_add_inputs_to_a_builtin_gate(board):
    (board / "gates.json").write_text(json.dumps({"gates": {
        "G8": {"extra_inputs": ["pcb/TestBoard/in.txt"]}, "GA": spec("print('ok')")}}), encoding="utf-8")
    sp = gates.specs(D)
    assert sp["G8"]["inputs"][:len(gates.BUILTIN["G8"]["inputs"])] == gates.BUILTIN["G8"]["inputs"]
    assert "pcb/TestBoard/in.txt" in sp["G8"]["inputs"] and "pcb/TestBoard/in.txt" not in \
        gates.BUILTIN["G8"]["inputs"]
    assert sp["G8"]["command"] == gates.BUILTIN["G8"]["command"] and sp["G8"]["resolved_inputs"] == \
        gates.BUILTIN["G8"]["resolved_inputs"]
    assert gates.run_gate(D, "GA")["status"] == "PASS"                  # design gates still work


# ----------------------------------------------------------------------------- round 3: stage gates are pcbsys's

PASS_ONE_LINER = "print('GATE_RESULT:{\"status\": \"PASS\", \"reason\": \"ok\"}')"


@pytest.mark.parametrize("gid", ["G6", "G11", "RG-placement"])     # G4 itself is implemented
def test_r3_gates_json_cannot_define_a_stage_gate(board, capsys, gid):
    """atk_gatesjson: gates.json defined G4 as a one-liner printing PASS; `gate run G4` PASSed and `status` showed
    S4 done while G2/G3/G8 were STALE. A G<n> / RG-* id pcbsys has not implemented can no longer be defined."""
    doc = json.loads((board / "gates.json").read_text(encoding="utf-8"))
    doc["gates"][gid] = spec(PASS_ONE_LINER)
    (board / "gates.json").write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(gates.GateSpecError, match="pcbsys stage gates"):
        gates.specs(D)
    with pytest.raises(gates.GateSpecError):
        gates.run_gate(D, "GA")
    from pcbsys import cli
    assert cli.main(["gate", "run", gid, "--design", D]) == 1 and "GATE SPEC REFUSED" in capsys.readouterr().err
    assert cli.main(["status", D]) == 1


def test_r3_unimplemented_stage_gate_is_blocked_whatever_run_state_says(board):
    """A G10 record written by hand never evaluates PASS: G10 has no pcbsys checker (round 3 used G4, which is
    implemented; the rule is the same for every reserved id without a checker)."""
    rec = gates.run_gate(D, "GA")
    st = rs.load(D)
    st["gates"]["G10"] = dict(st["gates"]["GA"])                    # a PASS record indexed under G10
    rs.save(D, st)
    assert rec["status"] == "PASS" and gates.evaluate(D, "GA")["status"] == "PASS"
    ev = gates.evaluate(D, "G10")
    assert ev["status"] == "BLOCKED" and "not implemented" in ev["reason"]
    rows = {r["stage"]: r for r in gates.stage_table(D)}
    assert rows["S6"]["exits"] == {"G10": "BLOCKED"} and rows["S6"]["state"] != "done"
    assert "G10" in rows["S7"]["state"]                             # S7 still waits on G10


def test_r3_stage_is_done_only_when_its_prerequisites_pass(board, monkeypatch):
    """Exits PASS with prerequisites STALE is not `done` (it was: `done` looked only at the exits)."""
    monkeypatch.setattr(gates, "prereq_status",
                        lambda design, g, st=None: "PASS" if g in ("G2", "G3", "G8") else "STALE")
    rows = {r["stage"]: r for r in gates.stage_table(D)}
    assert rows["S3"]["exits"] == {"G2": "PASS", "G3": "PASS", "G8": "PASS"}
    assert rows["S3"]["state"] != "done" and "NOT done" in rows["S3"]["state"] and "G0" in rows["S3"]["state"]
    monkeypatch.setattr(gates, "prereq_status", lambda design, g, st=None: "PASS")
    assert {r["stage"]: r for r in gates.stage_table(D)}["S3"]["state"] == "done"


def test_builtin_checkers_run_isolated_through_boot(sandbox_checkers, tmp_path, monkeypatch):
    """ residual gap: gates ran `python -m pcbsys` with cwd / PYTHONPATH at the engine root, so a stray
    module beside the package was imported (unfingerprinted). Now `-I` + boot.py: a stray json.py on PYTHONPATH (and
    anywhere in the caller's cwd) is never imported by a gate checker."""
    stray = tmp_path / "stray"
    stray.mkdir()
    (stray / "json.py").write_text("raise SystemExit('STRAY json.py IMPORTED')\n", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(stray))
    monkeypatch.chdir(stray)
    for gid, spec in gates.BUILTIN.items():
        assert spec["command"][:6] == ["{python}", "-I", "-B", "-X", "utf8", "{boot}"], gid
    rec = gates.run_gate(D, "G1")
    root = pathlib.Path(os.environ["ECHOES_REPO_ROOT"])
    out = {pathlib.Path(e["path"]).name: (root / e["path"]).read_text(encoding="utf-8", errors="replace")
           for e in rec["evidence"]}
    assert "GATE_RESULT:" in out["stdout.txt"], out
    assert "STRAY" not in out["stdout.txt"] + out["stderr.txt"]
    assert rec["command"][5] == "{boot}"                        # the manifest stays machine-independent


def test_boot_ignores_stray_modules_that_dash_m_imports(tmp_path):
    """Control for the isolation test: the same stray module IS imported by `-m pcbsys` from the engine root."""
    import shutil
    import subprocess
    import sys
    eng = tmp_path / "eng"
    shutil.copytree(pathlib.Path(gates.__file__).resolve().parent, eng / "pcbsys",
                    ignore=shutil.ignore_patterns("__pycache__", "tests"))
    (eng / "json.py").write_text("raise SystemExit('STRAY json.py IMPORTED')\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    bad = subprocess.run([sys.executable, "-B", "-m", "pcbsys", "--help"], cwd=str(eng), env=dict(env, PYTHONPATH=str(eng)),
                         capture_output=True, text=True)
    assert "STRAY" in bad.stdout + bad.stderr                    # the gap: -m imports the sibling module
    good = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(eng / "pcbsys" / "boot.py"), "--help"],
                          cwd=str(eng), env=dict(env, PYTHONPATH=str(eng)), capture_output=True, text=True)
    assert good.returncode == 0 and "STRAY" not in good.stdout + good.stderr, good.stdout + good.stderr
    assert "usage: pcbsys" in good.stdout


def test_r4_every_gate_fingerprints_the_whole_running_package(board, tmp_path, monkeypatch):
    """atk_cli: the dispatcher was doctored for one gate run and restored byte for byte; the gate stayed PASS. The
    whole running package (cli.py, __main__.py, __init__.py, util.py... not tests/) is a checker input now."""
    import shutil
    pkg = tmp_path / "pkgcopy" / "pcbsys"
    shutil.copytree(util.PKG_DIR, pkg, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    monkeypatch.setattr(gates, "PKG_DIR", pkg)
    for gid, sp in (("GA", gates.specs(D)["GA"]), ("G1", gates.specs(D)["G1"])):
        man, _ = gates.build_manifest(D, gid, sp, None)
        paths = {r["path"] for r in man["package"]}
        assert {"pcbsys/cli.py", "pcbsys/__main__.py", "pcbsys/__init__.py", "pcbsys/util.py", "pcbsys/gates.py",
                "pcbsys/kicad_scripts/board_io.py"} <= paths, gid
        assert not any(p.startswith("pcbsys/tests/") or "__pycache__" in p for p in paths)
    cli_ = pkg / "cli.py"
    orig = cli_.read_bytes()
    cli_.write_bytes(orig + b"\n# doctored for one run\n")
    assert gates.run_gate(D, "GA")["status"] == "PASS"
    cli_.write_bytes(orig)                                             # restored byte for byte
    ev = gates.evaluate(D, "GA")
    assert ev["status"] == "STALE" and "package ~pcbsys/cli.py" in ev["reason"], ev
    assert gates.run_gate(D, "GA")["status"] == "PASS" and gates.evaluate(D, "GA")["status"] == "PASS"
    (pkg / "stray.py").write_text("X = 1\n", encoding="utf-8")        # a file added to the package
    ev = gates.evaluate(D, "GA")
    assert ev["status"] == "STALE" and "package +pcbsys/stray.py" in ev["reason"], ev
