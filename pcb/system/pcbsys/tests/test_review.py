"""`pcbsys review record` (pcbsys.review): a reviewer's decision bound to an immutable preview folder (hashes.json),
the sources the preview declares and the prerequisite gates' inputs.

Positive: approved -> PASS, changes -> FAIL, findings -> PASS_WITH_NOTES (open must = FAIL); record write-once and
indexed; the preview folder is only read. Staleness: a bound source or gate input edited later -> STALE; tooling and
(for RG-schematic) 01_limits are context only. Refusals write nothing: altered / unlisted / missing preview files,
a folder outside reports/previews, a non-the owner reviewer, an unknown review, missing arguments. A source changed
between the preview and the decision records STALE at birth (exit 4). Tampering is NOT_RUN.
Round-1 verifier defects: RV1 the preview is sealed at creation (`pcbsys preview seal`, a write-once record outside
the folder); editing index.md and re-hashing hashes.json no longer passes, an unsealed preview is refused, a changed
preview cannot be re-sealed, a tampered seal refuses the review; RV2 `--dry-run` exits 4 when the write would be
STALE, and the output says the approval does not satisfy the gates S4 still needs.
Round-2 attacker defects: RV2 a preview without evidence/inputs_identity.json is refused, and a gate input the
preview does not declare that was modified after the preview makes the record STALE at birth (it was only printed);
RV1 a seal record moved into a subfolder of reports/seals/ with its index entry dropped is still found (seal and
review refused), and a preview is sealable only when fresh (nothing newer than hashes.json, within 2 h of it).
Round-3 attacker defects: RV2 undeclared gate inputs are compared BY CONTENT with the seal's snapshot (new bytes
with an old mtime are STALE at birth, a touch with the same bytes is not; a seal without a snapshot proves
nothing); a declared source changed before sealing refuses the seal; a gate input that appears after a review
makes it STALE; RV1 a seal record moved anywhere in the design folder (reports/) is still found.
Round 4 (final hardening): atk_rv the window between rendering and sealing is closed by `preview create` (snapshot,
render, re-snapshot, publish + seal; anything that moved refuses, nothing published); `preview seal` writes a NEW
seal only with --after-creation and the review prints the seal mode; a review binds design artifacts only, so a
pcbsys package change or a spec that starts reading an unchanged design file never makes it STALE (while an edit of
that file does).
"""

import datetime
import json
import os
import pathlib
import shutil

import pytest

pytestmark = pytest.mark.slow          # see pcb/pytest.ini: run with -m "slow or not slow"

from pcbsys import cli, gates, preview as pv, run_state as rs, util

D = "TestBoard"
STAMP = "20250923_rg_schematic"


def wt(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


@pytest.fixture
def preview(sandbox):
    d = sandbox / "pcb" / D
    src = {"pcb/%s/02_circuit/%s.kicad_sch" % (D, D): "(kicad_sch root)\n",
           "pcb/%s/02_circuit/sheets/a.kicad_sch" % D: "(kicad_sch a)\n",
           "pcb/%s/02_circuit/src/circuit.py" % D: "# circuit\n",
           "pcb/%s/01_limits/current.json" % D: "{}\n",
           util.SYS_REL + "/pcbsys/fake_tool.py": "# tool\n"}
    for rel, text in src.items():
        wt(sandbox / rel, text)
    # the SKiDL side of G3 exists, so G3's current manifest contributes gate inputs
    wt(d / "02_circuit/build/source_manifest.json", '{"R1": {"pins": {"1": "A", "2": "B"}}}\n')
    wt(d / ("02_circuit/build/%s.net" % D), "(export)\n")
    p = d / "reports/previews" / STAMP
    wt(p / "index.md", "# preview\n")
    wt(p / "schematic.pdf", "%PDF-fake\n")
    wt(p / "native/sheets/a.kicad_sch", "(kicad_sch a)\n")
    ident = {"generated": util.now_iso(),
             "files": [{"path": rel, "sha256": util.sha256_file(sandbox / rel)} for rel in sorted(src)]}
    wt(p / "evidence/inputs_identity.json", json.dumps(ident, indent=1))
    rehash(p)
    assert cli.main(["preview", "seal", str(p), "--design", D, "--after-creation"]) == 0          # sealed when created
    return p


def rehash(p, generated=None):
    files = {f.relative_to(p).as_posix(): {"sha256": util.sha256_file(f), "bytes": f.stat().st_size}
             for f in sorted(p.rglob("*")) if f.is_file() and f.name != "hashes.json"}
    (p / "hashes.json").write_text(json.dumps({"preview": "x", "generated": generated or util.now_iso(),
                                               "algorithm": "sha256", "files": files}, indent=1), encoding="utf-8")


def snapshot(p):
    return {f.relative_to(p).as_posix(): util.sha256_file(f) for f in p.rglob("*") if f.is_file()}


def rec_cmd(preview, *extra, decision="approved", by="owner", rg="RG-schematic"):
    argv = ["review", "record", rg, "--design", D, "--artifact", str(preview)]
    if decision:
        argv += ["--decision", decision]
    if by:
        argv += ["--by", by]
    return cli.main(argv + list(extra))


def records(sandbox):
    return sorted((sandbox / "pcb" / D / "reports").glob("*_review_*.json"))


def no_review_indexed():
    st = rs.load(D)
    return st is None or not st.get("reviews")


def test_approved_binds_preview_sources_and_gate_inputs(sandbox, preview, capsys):
    before = snapshot(preview)
    assert rec_cmd(preview, "--quote", "Approved as shown.") == 0
    out = capsys.readouterr().out
    assert "status now PASS" in out
    assert snapshot(preview) == before                                   # the preview is only read
    [path] = records(sandbox)
    rec = json.loads(path.read_text(encoding="utf-8"))
    assert rec["decision"] == "approved" and rec["disposition"] == "PASS" and rec["quote"] == "Approved as shown."
    assert rec["reviewer"] == {"name": "owner", "role": "owner"}
    bound = {r["path"] for r in rec["reviewed_inputs"]}
    base = "pcb/%s/" % D
    assert base + "reports/previews/%s/hashes.json" % STAMP in bound
    assert base + "reports/previews/%s/schematic.pdf" % STAMP in bound
    seal = rec["review_manifest"]["artifact"]["seal"]
    assert seal["record"] in bound and rec["review_manifest"]["sources"][seal["record"]] == "preview seal"
    assert base + "02_circuit/sheets/a.kicad_sch" in bound                  # declared by the preview
    assert base + "02_circuit/build/source_manifest.json" in bound          # G3 input at decision time
    assert base + "01_limits/current.json" not in bound                     # RG-schematic context only
    assert util.SYS_REL + "/pcbsys/fake_tool.py" not in bound          # tooling context only
    assert [g["id"] for g in rec["review_manifest"]["gates"]] == ["G2", "G3", "G8"]
    assert rec["gate_input_id"] == util.sha256_canonical(rec["review_manifest"])
    st = rs.load(D)
    assert st["reviews"]["RG-schematic"]["record"] == util.to_rel(path) and st["reviews"]["RG-schematic"]["status"] == "PASS"
    assert gates.evaluate(D, "RG-schematic")["status"] == "PASS"
    rows = {r["stage"]: r for r in gates.stage_table(D)}
    assert "RG-schematic" not in rows["S4"]["state"] and "G3" in rows["S4"]["state"]   # gates still gate S4


def test_changes_is_fail(sandbox, preview):
    assert rec_cmd(preview, decision="changes") == 0
    assert gates.evaluate(D, "RG-schematic")["status"] == "FAIL"


def test_findings(sandbox, preview):
    assert rec_cmd(preview, "--finding", "should:rename R5") == 0
    assert gates.evaluate(D, "RG-schematic")["status"] == "PASS"
    assert rec_cmd(preview, "--finding", "must:fix the title block") == 0
    rec = json.loads(records(sandbox)[-1].read_text(encoding="utf-8"))
    assert rec["disposition"] == "PASS_WITH_NOTES" and rec["unresolved_count"] == 1
    assert gates.evaluate(D, "RG-schematic")["status"] == "FAIL"
    assert rec_cmd(preview, "--finding", "blocker without severity") == 1


def test_later_edits_stale_bound_inputs_only(sandbox, preview):
    assert rec_cmd(preview) == 0
    d = sandbox / "pcb" / D
    wt(d / "01_limits/current.json", '{"re": "exported"}\n')                  # context: no effect
    wt(sandbox / util.SYS_REL / "pcbsys/fake_tool.py", "# tool v2\n")
    assert gates.evaluate(D, "RG-schematic")["status"] == "PASS"
    wt(d / "02_circuit/build/source_manifest.json", "{}\n")                   # a G3 input moved
    ev = gates.evaluate(D, "RG-schematic")
    assert ev["status"] == "STALE" and "source_manifest.json" in ev["reason"]


def test_source_changed_since_preview_is_stale_at_birth(sandbox, preview, capsys):
    wt(sandbox / "pcb" / D / "02_circuit/sheets/a.kicad_sch", "(kicad_sch a regenerated)\n")
    assert rec_cmd(preview) == 4
    out = capsys.readouterr().out
    assert "CHANGED SINCE PREVIEW pcb/%s/02_circuit/sheets/a.kicad_sch" % D in out
    rec = json.loads(records(sandbox)[0].read_text(encoding="utf-8"))
    assert [c["path"] for c in rec["changed_since_preview"]] == ["pcb/%s/02_circuit/sheets/a.kicad_sch" % D]
    ev = gates.evaluate(D, "RG-schematic")
    assert ev["status"] == "STALE" and "a.kicad_sch" in ev["reason"]


@pytest.mark.parametrize("damage", ["alter", "unlisted", "missing"])
def test_refuses_a_preview_that_differs_from_its_hashes(sandbox, preview, capsys, damage):
    if damage == "alter":
        (preview / "schematic.pdf").write_text("%PDF-other\n", encoding="utf-8")
    elif damage == "unlisted":
        wt(preview / "late_note.md", "added later\n")
    else:
        (preview / "index.md").unlink()
    assert rec_cmd(preview) == 1
    assert "REVIEW REFUSED" in capsys.readouterr().err
    assert records(sandbox) == [] and no_review_indexed()


def test_refusals_write_nothing(sandbox, preview, capsys):
    d = sandbox / "pcb" / D
    assert rec_cmd(d / "02_circuit") == 1                                   # not a preview folder
    assert rec_cmd(preview, by="manager") == 1                              # the owner decides RG-schematic
    assert rec_cmd(preview, by=None) == 1
    assert rec_cmd(preview, decision=None) == 1
    assert rec_cmd(preview, rg="RG-bogus") == 1
    assert rec_cmd(preview, "--dry-run") == 0 and "DRY RUN" in capsys.readouterr().out
    assert records(sandbox) == [] and no_review_indexed()
    assert not (d / "run_state.lock").exists()


def test_tampered_record_is_not_run(sandbox, preview):
    assert rec_cmd(preview) == 0
    [path] = records(sandbox)
    rec = json.loads(path.read_text(encoding="utf-8"))
    rec["decision"], rec["disposition"] = "approved", "PASS"
    rec["review_manifest"]["reviewed_inputs"] = rec["review_manifest"]["reviewed_inputs"][1:]
    rec["reviewed_inputs"] = rec["review_manifest"]["reviewed_inputs"]
    data = util.dumps_json(rec)
    util.atomic_write_bytes(path, data)
    assert gates.evaluate(D, "RG-schematic")["status"] == "NOT_RUN"         # record hash no longer matches the index
    st = rs.load(D)
    st["reviews"]["RG-schematic"]["record_sha256"] = util.sha256_bytes(data)
    rs.save(D, st)
    ev = gates.evaluate(D, "RG-schematic")
    assert ev["status"] == "NOT_RUN" and "INTEGRITY" in ev["reason"]


def test_rg_intent_accepts_a_named_agent(sandbox, preview):
    assert rec_cmd(preview, rg="RG-intent", by="agent-reviewer") == 0
    rec = json.loads(records(sandbox)[0].read_text(encoding="utf-8"))
    assert rec["reviewer"]["role"] == "reviewer" and [g["id"] for g in rec["review_manifest"]["gates"]] == ["G1"]


# ----------------------------------------------------------------------------- RV1: sealed previews

def test_seal_is_outside_the_folder_write_once_and_idempotent(sandbox, preview, capsys):
    before = snapshot(preview)
    st = rs.load(D)
    [(folder_rel, ent)] = st["previews"].items()
    assert folder_rel == util.to_rel(preview)
    seal = json.loads((sandbox / ent["record"]).read_text(encoding="utf-8"))
    assert ent["record"].startswith("pcb/%s/reports/seals/" % D) and seal["kind"] == "preview_seal"
    assert set(seal["files"]) == set(before) and "hashes.json" in seal["files"]      # every file, hashes.json too
    assert util.sha256_file(sandbox / ent["record"]) == ent["record_sha256"]
    assert cli.main(["preview", "seal", str(preview), "--design", D, "--after-creation"]) == 0             # identical: no-op
    assert "ALREADY SEALED" in capsys.readouterr().out
    assert len(list((sandbox / "pcb" / D / "reports/seals").glob("*.json"))) == 1
    assert snapshot(preview) == before                                                 # never writes inside
    assert cli.main(["preview", "verify", str(preview), "--design", D]) == 0


def test_edited_and_rehashed_preview_is_refused(sandbox, preview, capsys):
    """Verifier attack c5: index.md edited AND hashes.json re-hashed -> consistent with itself, not with the seal."""
    f = preview / "index.md"
    f.write_text(f.read_text(encoding="utf-8") + "an edit after the seal\n", encoding="utf-8")
    rehash(preview)
    assert rec_cmd(preview) == 1
    err = capsys.readouterr().err
    assert "differs from its seal" in err and "altered index.md" in err and "altered hashes.json" in err
    assert rec_cmd(preview, "--dry-run") == 1
    assert records(sandbox) == [] and no_review_indexed()
    assert cli.main(["preview", "seal", str(preview), "--design", D, "--after-creation"]) == 1              # no re-seal
    assert "never a re-seal" in capsys.readouterr().err
    assert cli.main(["preview", "verify", str(preview), "--design", D]) == 1


def test_unsealed_preview_is_refused(sandbox, preview, capsys):
    other = preview.parent / "20250923_unsealed"
    for f in preview.rglob("*"):
        if f.is_file():
            wt(other / f.relative_to(preview), f.read_text(encoding="utf-8"))
    assert rec_cmd(other) == 1 and "has no seal" in capsys.readouterr().err
    assert records(sandbox) == []


def test_seal_refuses_a_folder_that_differs_from_its_hashes(sandbox, preview, capsys):
    other = preview.parent / "20250923_bad"
    wt(other / "index.md", "# x\n")
    rehash(other)
    wt(other / "late.md", "added after hashing\n")
    assert cli.main(["preview", "seal", str(other), "--design", D, "--after-creation"]) == 1
    assert "unlisted" in capsys.readouterr().err and util.to_rel(other) not in rs.load(D)["previews"]


def test_tampered_seal_refuses_and_stales(sandbox, preview, capsys):
    assert rec_cmd(preview) == 0
    assert gates.evaluate(D, "RG-schematic")["status"] == "PASS"
    ent = rs.load(D)["previews"][util.to_rel(preview)]
    sp = sandbox / ent["record"]
    seal = json.loads(sp.read_text(encoding="utf-8"))
    seal["sealed_at"] = "2000-01-01T00:00:00+00:00"
    util.atomic_write_bytes(sp, util.dumps_json(seal))
    assert gates.evaluate(D, "RG-schematic")["status"] == "STALE"                     # the seal is a bound input
    assert rec_cmd(preview) == 1 and "INTEGRITY" in capsys.readouterr().err


# ----------------------------------------------------------------------------- RV2: dry run exit + S4 note

def test_dry_run_exits_4_when_the_write_would_be_stale(sandbox, preview, capsys):
    wt(sandbox / "pcb" / D / "02_circuit/sheets/a.kicad_sch", "(kicad_sch a regenerated)\n")
    assert rec_cmd(preview, "--dry-run") == 4
    out = capsys.readouterr().out
    assert "DRY RUN: nothing written; the record would evaluate STALE" in out and "a.kicad_sch" in out
    assert records(sandbox) == [] and no_review_indexed()


def test_output_says_approval_does_not_satisfy_s4_gates(sandbox, preview, capsys):
    assert rec_cmd(preview, "--dry-run") == 0
    out = capsys.readouterr().out
    assert "does NOT satisfy the gates S4 still needs: G2 NOT_RUN, G3 NOT_RUN, G8 NOT_RUN" in out
    assert "a review never replaces a gate" in out


# ----------------------------------------------------------------------------- round 2: attacker repros

def _copy_preview(preview, name, drop=()):
    other = preview.parent / name
    shutil.copytree(preview, other)
    for rel in drop:
        (other / rel).unlink()
    rehash(other)
    return other


def test_r2_preview_without_declared_sources_is_refused(sandbox, preview, capsys):
    """Attack rv_noid: the preview copied without evidence/inputs_identity.json, re-hashed and sealed."""
    other = _copy_preview(preview, "20250923_rg_noid", drop=["evidence/inputs_identity.json"])
    assert cli.main(["preview", "seal", str(other), "--design", D, "--after-creation"]) == 0
    capsys.readouterr()
    assert rec_cmd(other, "--dry-run") == 1
    assert "declares no sources" in capsys.readouterr().err
    assert rec_cmd(other) == 1 and records(sandbox) == [] and no_review_indexed()


def test_r2_undeclared_gate_input_modified_after_the_preview_is_stale_at_birth(sandbox, preview, capsys):
    """The G3 input source_manifest.json is not declared by the preview; changed after it -> STALE at birth (4).
    Round 3 (atk_review step 2: `shutil.copy2` of older content kept an OLD mtime and passed): judged by content
    against the seal's snapshot, so the file here gets new bytes AND an mtime from before the preview."""
    ident = json.loads((preview / "evidence/inputs_identity.json").read_text(encoding="utf-8"))
    t0 = datetime.datetime.fromisoformat(ident["generated"]).timestamp()
    f = sandbox / "pcb" / D / "02_circuit/build/source_manifest.json"
    assert util.to_rel(f) not in {e["path"] for e in ident["files"]}
    f.write_text('{"R1": {"pins": {"1": "A", "2": "C"}}}\n', encoding="utf-8")
    os.utime(f, (t0 - 3600, t0 - 3600))                             # older than the preview
    assert rec_cmd(preview, "--dry-run") == 4
    assert "would evaluate STALE" in capsys.readouterr().out
    assert rec_cmd(preview) == 4
    out = capsys.readouterr().out
    assert "GATE INPUT MODIFIED AFTER THE PREVIEW" in out and "source_manifest.json" in out
    assert "content differs from the seal's snapshot" in out
    rec = json.loads(records(sandbox)[0].read_text(encoding="utf-8"))
    assert rec["gate_inputs_modified_after_preview"] == [util.to_rel(f)]
    assert rec["review_manifest"]["late_gate_inputs"] == [util.to_rel(f)]
    ev = gates.evaluate(D, "RG-schematic")
    assert ev["status"] == "STALE" and "modified after the preview" in ev["reason"]


def test_r2_moved_seal_record_without_index_entry_is_still_found(sandbox, preview, capsys):
    """Attack rv_reseal: edit + re-hash, drop the run_state index entry, move the seal record into seals/old/."""
    f = preview / "index.md"
    f.write_text(f.read_text(encoding="utf-8") + "approved wording changed\n", encoding="utf-8")
    rehash(preview)
    st = rs.load(D)
    ent = st["previews"].pop(util.to_rel(preview))
    rs.save(D, st)
    rec = sandbox / ent["record"]
    (rec.parent / "old").mkdir()
    shutil.move(str(rec), str(rec.parent / "old" / ("renamed_" + rec.name)))
    assert cli.main(["preview", "seal", str(preview), "--design", D, "--after-creation"]) == 1
    assert "no index entry" in capsys.readouterr().err
    assert rec_cmd(preview, "--dry-run") == 1 and "no index entry" in capsys.readouterr().err
    assert records(sandbox) == [] and util.to_rel(preview) not in (rs.load(D).get("previews") or {})


def test_r2_only_a_fresh_preview_can_be_sealed(sandbox, preview, capsys):
    old = _copy_preview(preview, "20250923_rg_old")
    past = datetime.datetime.now().astimezone() - datetime.timedelta(hours=3)
    rehash(old, generated=past.replace(microsecond=0).isoformat())
    for q in old.rglob("*"):
        if q.is_file():
            os.utime(q, (past.timestamp() - 10, past.timestamp() - 10))
    assert cli.main(["preview", "seal", str(old), "--design", D, "--after-creation"]) == 1
    assert "after hashes.json was generated" in capsys.readouterr().err
    edited = _copy_preview(preview, "20250923_rg_edited")
    gen = json.loads((edited / "hashes.json").read_text(encoding="utf-8"))["generated"]
    t0 = datetime.datetime.fromisoformat(gen).timestamp()
    os.utime(edited / "index.md", (t0 + 60, t0 + 60))                   # edited after hashing, same bytes
    assert cli.main(["preview", "seal", str(edited), "--design", D, "--after-creation"]) == 1
    assert "modified" in capsys.readouterr().err
    assert util.to_rel(old) not in rs.load(D)["previews"] and util.to_rel(edited) not in rs.load(D)["previews"]


def test_r2_seal_record_with_inconsistent_times_refuses_the_review(sandbox, preview, capsys):
    """A seal whose sealed_at is far from hashes_json.generated is not a creation-time seal (index re-hashed too)."""
    st = rs.load(D)
    ent = st["previews"][util.to_rel(preview)]
    sp = sandbox / ent["record"]
    seal = json.loads(sp.read_text(encoding="utf-8"))
    seal["sealed_at"] = (datetime.datetime.fromisoformat(seal["hashes_json"]["generated"])
                         + datetime.timedelta(hours=5)).isoformat()
    data = util.dumps_json(seal)
    util.atomic_write_bytes(sp, data)
    ent["record_sha256"] = util.sha256_bytes(data)
    rs.save(D, st)
    assert rec_cmd(preview, "--dry-run") == 1
    assert "not written when the preview was created" in capsys.readouterr().err


# ----------------------------------------------------------------------------- round 3: attacker repros

def test_r3_touched_but_identical_gate_input_is_not_late(sandbox, preview, capsys):
    """Content, not mtime, decides: a gate input touched after the preview with the same bytes is what existed."""
    f = sandbox / "pcb" / D / "02_circuit/build/source_manifest.json"
    later = datetime.datetime.now().timestamp() + 120
    os.utime(f, (later, later))
    assert rec_cmd(preview) == 0 and "status now PASS" in capsys.readouterr().out
    rec = json.loads(records(sandbox)[0].read_text(encoding="utf-8"))
    assert rec["gate_inputs_modified_after_preview"] == []


def test_r3_seal_without_a_gate_input_snapshot_proves_nothing(sandbox, preview, capsys):
    """A seal written before round 3 has no snapshot: the undeclared gate inputs are unprovable -> STALE at birth."""
    st = rs.load(D)
    ent = st["previews"][util.to_rel(preview)]
    sp = sandbox / ent["record"]
    seal = json.loads(sp.read_text(encoding="utf-8"))
    assert util.to_rel(sandbox / "pcb" / D / "02_circuit/build/source_manifest.json") in \
        seal["gate_inputs"]["files"]
    del seal["gate_inputs"]
    del seal["design_files"]                                        # round 4: the design-file snapshot proves it too
    data = util.dumps_json(seal)
    util.atomic_write_bytes(sp, data)
    ent["record_sha256"] = util.sha256_bytes(data)
    rs.save(D, st)
    assert rec_cmd(preview, "--dry-run") == 4
    out = capsys.readouterr().out
    assert "no gate-input snapshot" in out and "source_manifest.json" in out


def test_r3_seal_refuses_a_preview_whose_declared_source_already_changed(sandbox, preview, capsys):
    other = _copy_preview(preview, "20250923_rg_changed")
    wt(sandbox / "pcb" / D / "02_circuit/sheets/a.kicad_sch", "(kicad_sch a edited before sealing)\n")
    assert cli.main(["preview", "seal", str(other), "--design", D, "--after-creation"]) == 1
    assert "declared source pcb/%s/02_circuit/sheets/a.kicad_sch changed" % D in capsys.readouterr().err


def test_r3_gate_input_appearing_after_the_review_stales_it(sandbox, preview):
    """atk_review step 3: after a PASS review a waiver file and a new intent note (status=resolved marker) were
    added; both became G8 inputs but the review, which re-checked only its bound files, stayed PASS."""
    assert rec_cmd(preview) == 0 and gates.evaluate(D, "RG-schematic")["status"] == "PASS"
    d = sandbox / "pcb" / D
    w = wt(d / "04_checks/g8_waivers.json", '{"waivers": []}\n')
    ev = gates.evaluate(D, "RG-schematic")
    assert ev["status"] == "STALE" and "added since the review" in ev["reason"] and "g8_waivers.json" in ev["reason"]
    w.unlink()
    assert gates.evaluate(D, "RG-schematic")["status"] == "PASS"
    wt(d / "00_intent/zz_after_review.md", "<!-- pcbsys:item id=D99 status=resolved -->\nadded after the review\n")
    ev = gates.evaluate(D, "RG-schematic")
    assert ev["status"] == "STALE" and "zz_after_review.md" in ev["reason"]
    assert gates.stage_table(D)[4]["state"] != "done"


def test_r3_seal_record_moved_anywhere_in_the_design_folder_is_still_found(sandbox, preview, capsys):
    """atk_seal: index.md edited + re-hashed, the seal record moved to reports/ (outside reports/seals/), its index
    entry dropped -> `preview seal` wrote a second seal and the review proceeded. Any preview_seal record in the
    design folder counts now (a record deleted or moved out of the design folder is the stated residual)."""
    f = preview / "index.md"
    f.write_text(f.read_text(encoding="utf-8").replace("preview", "preview r9", 1), encoding="utf-8")
    rehash(preview)
    st = rs.load(D)
    ent = st["previews"].pop(util.to_rel(preview))
    rs.save(D, st)
    rec = sandbox / ent["record"]
    shutil.move(str(rec), str(sandbox / "pcb" / D / "reports" / ("moved_" + rec.name)))
    assert cli.main(["preview", "seal", str(preview), "--design", D, "--after-creation"]) == 1
    assert "no index entry" in capsys.readouterr().err
    assert rec_cmd(preview, "--dry-run") == 1 and "no index entry" in capsys.readouterr().err
    assert records(sandbox) == [] and util.to_rel(preview) not in (rs.load(D).get("previews") or {})


# ----------------------------------------------------------------------------- round 4: final hardening

RENDER = r"""import datetime, hashlib, json, os, pathlib, sys
out, cfg = pathlib.Path(sys.argv[1]), json.loads(pathlib.Path(sys.argv[2]).read_text(encoding="utf-8"))
root = pathlib.Path(os.environ["ECHOES_REPO_ROOT"])
assert os.environ["PCBSYS_PREVIEW_OUT"] == str(out)
for rel, text in cfg["files"].items():
    (out / rel).parent.mkdir(parents=True, exist_ok=True)
    (out / rel).write_text(text, encoding="utf-8")
if cfg.get("touch"):
    (root / cfg["touch"]).write_text(cfg["touch_text"], encoding="utf-8")
if cfg.get("identity", True):
    ident = {"generated": datetime.datetime.now().astimezone().replace(microsecond=0).isoformat(),
             "files": [{"path": r, "sha256": hashlib.sha256((root / r).read_bytes()).hexdigest()}
                       for r in cfg["sources"]]}
    (out / "evidence").mkdir(exist_ok=True)
    (out / "evidence/inputs_identity.json").write_text(json.dumps(ident), encoding="utf-8")
sys.exit(cfg.get("exit", 0))
"""


def _create(preview, tmp_path, name, **cfg):
    import sys
    script = tmp_path / "render_preview.py"
    script.write_text(RENDER, encoding="utf-8")
    ident = json.loads((preview / "evidence/inputs_identity.json").read_text(encoding="utf-8"))
    conf = dict({"files": {"index.md": "# created preview\n", "schematic.pdf": "%PDF-created\n"},
                 "sources": [e["path"] for e in ident["files"]]}, **cfg)
    cp = tmp_path / ("render_%s.json" % name)
    cp.write_text(json.dumps(conf), encoding="utf-8")
    return cli.main(["preview", "create", "--design", D, "--name", name, "--", sys.executable, str(script), "{out}",
                     str(cp)])


def test_r4_preview_create_renders_and_seals_with_no_window(sandbox, preview, tmp_path, capsys):
    name = "20250923_rg_created"
    assert _create(preview, tmp_path, name) == 0
    assert "CREATED AND SEALED" in capsys.readouterr().out
    folder = preview.parent / name
    st = rs.load(D)
    ent = st["previews"][util.to_rel(folder)]
    seal = json.loads((sandbox / ent["record"]).read_text(encoding="utf-8"))
    assert seal["mode"] == "create" and seal["render"]["exit_code"] == 0 and seal["file_count"] == 4
    assert json.loads((folder / "hashes.json").read_text(encoding="utf-8"))["written_by"] == "pcbsys preview create"
    assert seal["gate_inputs"]["taken_at"] <= seal["render"]["started_at"]         # snapshot BEFORE the render
    assert util.to_rel(sandbox / "pcb" / D / "02_circuit/build/source_manifest.json") in \
        seal["design_files"]["files"]
    assert cli.main(["preview", "verify", str(folder), "--design", D]) == 0
    capsys.readouterr()
    assert rec_cmd(folder) == 0
    out = capsys.readouterr().out
    assert "status now PASS" in out and "NOTE: seal mode" not in out
    assert _create(preview, tmp_path, name) == 1                                  # a name is used once
    assert "already exists" in capsys.readouterr().err


def test_r4_create_refuses_when_a_gate_input_changes_during_the_render(sandbox, preview, tmp_path, capsys):
    """atk_rv (1): g8_limits.json edited after the preview was generated and before `preview seal` was bound as seen.
    With `preview create` the only moment left is DURING the render, and that refuses; nothing is published."""
    f = util.to_rel(sandbox / "pcb" / D / "02_circuit/build/source_manifest.json")     # an undeclared G3 input
    name = "20250923_rg_moved"
    before = set(rs.load(D)["previews"])
    assert _create(preview, tmp_path, name, touch=f, touch_text='{"R1": {"pins": {"1": "A", "2": "Z"}}}\n') == 1
    err = capsys.readouterr().err
    assert "changed while the preview was rendered" in err and f in err
    assert not (preview.parent / name).exists() and set(rs.load(D)["previews"]) == before
    assert not list((sandbox / "pcb" / D / "reports/seals").glob("*%s*" % name))


@pytest.mark.parametrize("cfg,needle", [
    ({"exit": 2}, "render command exit 2"),
    ({"identity": False}, "no evidence/inputs_identity.json"),
    ({"files": {}, "identity": False}, "wrote nothing"),
])
def test_r4_create_refuses_a_failed_or_undeclared_render(sandbox, preview, tmp_path, capsys, cfg, needle):
    name = "20250923_rg_bad"
    assert _create(preview, tmp_path, name, **cfg) == 1
    assert needle in capsys.readouterr().err
    assert not (preview.parent / name).exists()


def test_r4_a_new_seal_needs_after_creation_and_the_review_names_the_mode(sandbox, preview, capsys):
    other = _copy_preview(preview, "20250923_rg_elsewhere")
    assert cli.main(["preview", "seal", str(other), "--design", D]) == 1
    assert "preview create" in capsys.readouterr().err and util.to_rel(other) not in rs.load(D)["previews"]
    assert cli.main(["preview", "seal", str(other), "--design", D, "--after-creation"]) == 0
    capsys.readouterr()
    assert rec_cmd(other, "--dry-run") == 0
    assert "NOTE: seal mode 'seal_after_creation'" in capsys.readouterr().out


def test_r4_a_checker_change_never_stales_a_review_of_an_unchanged_design(sandbox, preview, capsys, monkeypatch):
    """Manager's rule: a review binds the DESIGN artifacts the reviewer saw and the gates' DESIGN inputs, never checker
    implementation. A pcbsys package change, or a pcbsys spec that starts reading a design file that existed
    unchanged at sealing / decision time, stales the GATES (re-run), not the review; editing that file does."""
    d = sandbox / "pcb" / D
    notes = wt(d / "04_checks/notes.md", "budget notes, not a gate input yet\n")
    other = _copy_preview(preview, "20250923_rg_r4")
    assert cli.main(["preview", "seal", str(other), "--design", D, "--after-creation"]) == 0
    g8 = dict(gates.BUILTIN["G8"])
    g8["inputs"] = g8["inputs"] + ["pcb/{design}/04_checks/*.md"]           # a later pcbsys reads it
    monkeypatch.setitem(gates.BUILTIN, "G8", g8)
    capsys.readouterr()
    assert rec_cmd(other) == 0                                                     # not "absent when sealed"
    assert "status now PASS" in capsys.readouterr().out
    rec = json.loads(records(sandbox)[0].read_text(encoding="utf-8"))
    bound = {r["path"] for r in rec["reviewed_inputs"]}
    assert util.to_rel(notes) in bound and rec["gate_inputs_modified_after_preview"] == []
    assert not any(p.startswith((util.SYS_REL + "/", "pcbsys/")) for p in bound)   # no checker code bound
    g8b = dict(g8, inputs=g8["inputs"] + ["pcb/{design}/02_circuit/src/*.py"])   # existed at the decision
    monkeypatch.setitem(gates.BUILTIN, "G8", g8b)
    monkeypatch.setattr(gates, "package_rows", lambda: [{"path": "pcbsys/cli.py", "sha256": "0" * 64}])
    assert gates.evaluate(D, "RG-schematic")["status"] == "PASS"
    wt(d / "02_circuit/src/extra.py", "# a new design file a gate reads\n")
    ev = gates.evaluate(D, "RG-schematic")
    assert ev["status"] == "STALE" and "extra.py" in ev["reason"]
    (d / "02_circuit/src/extra.py").unlink()
    notes.write_text("budget notes, edited after the review\n", encoding="utf-8")
    ev = gates.evaluate(D, "RG-schematic")
    assert ev["status"] == "STALE" and "notes.md" in ev["reason"]
