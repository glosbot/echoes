"""00_intent/active.json: the explicit active target + its requirement files are gate inputs, and the BUILT revision
comes from the build artifacts, never from the target (ExampleBoardPCB r8 Phase A, finding E8-01).

Regressions: (a) editing an active requirement file - including a nested one the `00_intent/*.md` glob never saw -
stales the dependent gate evidence; (b) evidence of a built r7.3 artifact cannot pass for an r8.0 target."""

import json

import pytest

from pcbsys import active_intent, gates

D = "TestBoard"


def write_intent(d, target="r8.0", spec_rev="r8.0", manifest_rev="r8.0"):
    i = d / "00_intent"
    (i / "r8").mkdir(parents=True, exist_ok=True)
    (i / "circuit_spec_r7.md").write_text("# spec r7\n\nRevision r7.3 (2026-09-29, old): built.\n", encoding="utf-8")
    (i / "circuit_spec_r9_draft.md").write_text("# a newer-numbered draft\n\nRevision r9.0 (2026-09-30, x): no.\n",
                                                encoding="utf-8")
    (i / "circuit_spec_r8.md").write_text("# spec\n\nRevision %s (2026-09-30, active): target.\n" % spec_rev,
                                          encoding="utf-8")
    (i / "change_manifest_r8_0.json").write_text(json.dumps({"schema": "echoes.pcb.change_manifest/1",
                                                             "revision": manifest_rev}), encoding="utf-8")
    (i / "r8" / "architecture.md").write_text("# arch\n\nR8-06 TP4056 600 mA\n", encoding="utf-8")
    (i / "r8" / "considerations.md").write_text("# cuts\n", encoding="utf-8")
    (i / "active.json").write_text(json.dumps({
        "schema": active_intent.SCHEMA, "target_revision": target, "spec": "00_intent/circuit_spec_r8.md",
        "manifest": "00_intent/change_manifest_r8_0.json",
        "requirements": ["00_intent/r8/architecture.md", "00_intent/r8/considerations.md"]}), encoding="utf-8")


def write_build(d, sch_rev="r7.3", info_rev="r7.3"):
    c = d / "02_circuit"
    (c / "build").mkdir(parents=True, exist_ok=True)
    (c / (D + ".kicad_sch")).write_text('(kicad_sch (title_block (title "t") (rev "%s")))\n' % sch_rev, encoding="utf-8")
    if info_rev:
        (c / "build" / "build_info.json").write_text(json.dumps({"spec": "00_intent/circuit_spec_r7.md (intent %s)"
                                                                          % info_rev}), encoding="utf-8")


def gate_spec(**extra):
    return dict({"title": "t", "inputs": ["pcb/TestBoard/in.txt"], "checker": ["pcb/TestBoard/checker.py"],
                 "checker_version": "t 1", "config": {}, "prereqs": [], "command": ["{python}", "-c", "print('ok')"],
                 "outputs": [], "resolved_inputs": ["active_intent"]}, **extra)


@pytest.fixture
def board(sandbox):
    d = sandbox / "pcb" / D
    (d / "in.txt").write_text("v1", encoding="utf-8")
    (d / "checker.py").write_text("# checker v1\n", encoding="utf-8")
    (d / "gates.json").write_text(json.dumps({"gates": {"GI": gate_spec(), "GBB": gate_spec(build_bound=True)}}),
                                  encoding="utf-8")
    return d


def test_load_binds_the_declared_files_not_the_newest_filename(board):
    write_intent(board)
    act = active_intent.load(board)
    assert act["target_revision"] == "r8.0" and act["spec"] == "00_intent/circuit_spec_r8.md"
    assert act["files"] == ["00_intent/active.json", "00_intent/circuit_spec_r8.md",
                            "00_intent/change_manifest_r8_0.json", "00_intent/r8/architecture.md",
                            "00_intent/r8/considerations.md"]
    assert active_intent.load(board.parent / "NoSuchDesign") is None           # no declaration: no target


@pytest.mark.parametrize("kw,needle", [({"spec_rev": "r8.1"}, "says Revision r8.1"),
                                       ({"manifest_rev": "r8.0 draft"}, "has revision"),
                                       ({"target": "8"}, "target_revision")])
def test_inconsistent_declaration_fails_loudly(board, kw, needle):
    write_intent(board, **kw)
    with pytest.raises(active_intent.ActiveIntentError, match=needle):
        active_intent.load(board)


def test_missing_or_escaping_files_fail_loudly(board):
    write_intent(board)
    (board / "00_intent" / "r8" / "considerations.md").unlink()
    with pytest.raises(active_intent.ActiveIntentError, match="missing files"):
        active_intent.load(board)
    write_intent(board)
    p = board / "00_intent" / "active.json"
    doc = json.loads(p.read_text(encoding="utf-8"))
    doc["requirements"] = ["../Other/x.md"]
    p.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(active_intent.ActiveIntentError, match="inside the design"):
        active_intent.load(board)


@pytest.mark.parametrize("rel", ["00_intent/r8/architecture.md", "00_intent/r8/considerations.md",
                                 "00_intent/change_manifest_r8_0.json", "00_intent/circuit_spec_r8.md"])
def test_a_editing_an_active_requirement_stales_dependent_evidence(board, rel):
    write_intent(board)
    rec = gates.run_gate(D, "GI")
    inputs = json.loads((board.parents[1] / rec["input_manifest"]).read_text(encoding="utf-8"))["inputs"]
    assert "pcb/TestBoard/00_intent/r8/architecture.md" in {r["path"] for r in inputs}
    assert gates.evaluate(D, "GI")["status"] == "PASS"
    p = board / rel
    p.write_text(p.read_text(encoding="utf-8") + "\n<!-- edited -->\n"
                 if p.suffix == ".md" else json.dumps(dict(json.loads(p.read_text(encoding="utf-8")), date="x")),
                 encoding="utf-8")
    ev = gates.evaluate(D, "GI")
    assert ev["status"] == "STALE" and rel.split("/")[-1] in ev["reason"]


def test_a_steps_and_history_are_not_requirements(board):
    write_intent(board)
    gates.run_gate(D, "GI")
    (board / "00_intent" / "r8" / "steps").mkdir()
    (board / "00_intent" / "r8" / "steps" / "schematic.md").write_text("Phase A done\n", encoding="utf-8")
    assert gates.evaluate(D, "GI")["status"] == "PASS"                        # dashboard step text: no stale


def test_b_built_r73_evidence_is_not_r8_evidence(board, sandbox):
    write_intent(board)
    write_build(board)
    assert active_intent.built_revision(board)[0] == "r7.3"                  # the artifact's binding, not the target
    rec = gates.run_gate(D, "GBB")
    assert rec["status"] == "PASS" and rec["revision"] == {
        "target": "r8.0", "built": "r7.3",
        "built_source": "02_circuit/TestBoard.kicad_sch title rev + 02_circuit/build/build_info.json spec"}
    ev = gates.evaluate(D, "GBB")
    assert ev["status"] == "STALE" and "built r7.3" in ev["reason"] and "not r8.0 evidence" in ev["reason"]
    gates.run_gate(D, "GI")
    assert gates.evaluate(D, "GI")["status"] == "PASS"                        # not build-bound: intent only
    write_build(board, sch_rev="r8.0", info_rev="r7.3")                      # half-relabelled: inconsistent
    assert active_intent.built_revision(board)[0] is None
    assert gates.evaluate(D, "GBB")["status"] == "STALE"
    write_build(board, sch_rev="r8.0", info_rev="r8.0")                      # a real r8 build
    assert gates.evaluate(D, "GBB")["status"] == "PASS"


def test_b_design_without_active_intent_is_unaffected(board):
    write_build(board)
    assert gates.evaluate(D, "GBB")["status"] == "NOT_RUN"
    assert gates.run_gate(D, "GBB")["status"] == "PASS" and gates.evaluate(D, "GBB")["status"] == "PASS"
    assert active_intent.revision_state(board)["target"] is None


def test_builtin_design_gates_resolve_active_intent():
    sp = gates.BUILTIN
    for g in ("G1", "G2", "G3", "G4", "G5", "G8", "G9"):
        assert "active_intent" in sp[g]["resolved_inputs"], g
    assert {g for g, s in sp.items() if s.get("build_bound")} == {"G2", "G3", "G4", "G5", "G8", "G9"}
    assert "active_intent" not in sp["G0"].get("resolved_inputs", [])
