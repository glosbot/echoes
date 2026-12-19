"""render_bundle.py tests (pcbsys venv pytest; no PyMuPDF, no KiCad, no network, no writes to real designs).

Synthetic design: tests/fixtures/render/FixturePCB, copied into a sandbox repo (ECHOES_REPO_ROOT) per test; the
verify run dir is synthesized with the sha256 of the copied files. PNG rendering is injected (fake renderer) except
in the two circuit-venv subprocess tests, which skip with a stated reason when that venv is absent.
"""

import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time

import pytest

RUNNER = pathlib.Path(__file__).resolve().parents[1]           # pcb/system/runner
SYS_DIR = RUNNER.parent
PCB = SYS_DIR.parent
for p in (str(RUNNER), str(SYS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import render_bundle as rb  # noqa: E402

FIXTURE = RUNNER / "tests" / "fixtures" / "render" / "FixturePCB"
DESIGN = "FixturePCB"
NAME = "20250923_diag_schematic_r1_2"
CIRCUIT_PY = PCB / ".tools" / "venvs" / "circuit" / "Scripts" / "python.exe"


def sha(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


def fake_renderer(pdf):
    """Stands in for PyMuPDF: 3 pages (root, Power, MCU), deterministic bytes, text with the unit refs."""
    assert pathlib.Path(pdf).read_bytes().startswith(b"%PDF-fixture")
    texts = ["FixturePCB root Power MCU", "R1 10k C1 1uF GND VBUS", "U1A U1B R2 4.7k GND"]
    return [{"png": b"\x89PNG-fake-page-%d" % i, "text": t, "px": [100, 70]} for i, t in enumerate(texts, 1)]


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    ddir = repo / "pcb" / DESIGN
    shutil.copytree(FIXTURE, ddir)
    monkeypatch.setenv("ECHOES_REPO_ROOT", str(repo))
    monkeypatch.setenv("RENDER_BUNDLE_SKIP_KICAD", "1")
    run = make_verify_run(tmp_path / "verify_run", ddir)
    return {"repo": repo, "ddir": ddir, "run": run, "tmp": tmp_path}


def make_verify_run(run, ddir, stage40_status="PASS", with_manifest=True):
    c = ddir / "02_circuit"
    (run / "stages").mkdir(parents=True)
    (run / "raw").mkdir()
    rel = lambda p: p.relative_to(ddir).as_posix()  # noqa: E731
    s10 = {"stage": "10_circuit_default", "status": "PASS", "inputs": {rel(c / "src" / "circuit.py"): sha(c / "src" / "circuit.py")},
           "outputs": {rel(c / "build" / "source_manifest.json"): sha(c / "build" / "source_manifest.json")},
           "commands": [], "facts": {}, "errors": [], "reused_from": None}
    outs40 = {rel(p): sha(p) for p in [c / "FixturePCB.kicad_sch", *sorted((c / "sheets").glob("*.kicad_sch")),
                                         c / "FixturePCB.kicad_pro", c / "build" / "sch" / "sch_report.json"]}
    outs40["02_circuit\\build\\sch\\FixturePCB.pdf"] = sha(c / "build" / "sch" / "FixturePCB.pdf")   # backslash key
    s40 = {"stage": "40_schematic", "status": stage40_status, "inputs": {}, "outputs": outs40, "commands": [],
           "facts": {"checks_pass": True}, "errors": [], "reused_from": None}
    s60 = {"stage": "60_gates", "status": "FAIL", "inputs": {}, "outputs": {}, "commands": [], "errors": [],
           "facts": {"gates": {"G1": {"status": "FAIL", "reason": "intent has 1 open item (D2)",
                                      "open_items": [{"id": "D2", "text": "open fixture decision"}]},
                               "G3": {"status": "PASS", "stage_status": "SKIPPED_CURRENT"},
                               "G8": {"status": "FAIL", "reason": "1 FAIL row", "exit_code": 1}}}}
    s70 = {"stage": "70_g8_classify", "status": "NEEDS_DECISION", "inputs": {}, "outputs": {}, "commands": [],
           "facts": {}, "errors": ["R14_usb_input_mA is an owner decision"]}
    s20 = {"stage": "20_variants", "status": "PASS", "inputs": {}, "outputs": {}, "commands": [], "errors": [],
           "facts": {"variants": []}}                  # sheet identity: the variants stage 20 enumerated (none here)
    for rec in (s10, s20, s40, s60, s70):
        (run / "stages" / (rec["stage"] + ".json")).write_text(json.dumps(rec, indent=1), encoding="utf-8")
    (run / "raw" / "g8_budget_check.json").write_text(json.dumps({"rows": [
        {"id": "R14_usb_input_mA", "status": "FAIL", "recomputed": 501.09, "stated": 501.1, "limit": "<= 500.0"},
        {"id": "reproduce", "status": "PASS"}], "open_intent_items_blocking_G8": [{"id": "D2"}]}), encoding="utf-8")
    (run / "summary.json").write_text(json.dumps({"status": "NEEDS_DECISION", "stages": {}, "blockers": []}),
                                      encoding="utf-8")
    runj = {"design": DESIGN, "action": "verify", "argv": ["verify", "--design", DESIGN]}
    if with_manifest:
        runj["argv"] += ["--manifest", "00_intent/change_manifest_r1_2.json"]
    (run / "run.json").write_text(json.dumps(runj), encoding="utf-8")
    return run


def render(sb, out_parent="out", kind="diagnostic", **kw):
    out = sb["tmp"] / out_parent / NAME
    out.mkdir(parents=True)
    res = rb.build(DESIGN, kind, sb["run"], out, repo=sb["repo"], page_renderer=fake_renderer, config_home=None, **kw)
    return out, res


def listing(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def section(text, start, end):
    return text[text.index(start):text.index(end, text.index(start))]


def open_issues_section(idx):
    return section(idx, "## Open issues", "## Gates")


# ------------------------------------------------------------------------------------------------ contract
def test_diagnostic_banner_and_outputs(sandbox):
    out, res = render(sandbox)
    files = listing(out)
    assert sorted(files) == sorted([
        "CONTEXT.md", "index.md", "schematic.pdf",
        "evidence/bundle.json", "evidence/g8_budget_check.json", "evidence/inputs_identity.json",
        "evidence/sch_report.json", "evidence/sheet_identity.json", "evidence/verify_summary.json",
        "sheets/01_root.png", "sheets/02_power.png", "sheets/03_mcu.png",
        "tables/01_root_nets.csv", "tables/01_root_refs.csv", "tables/02_power_nets.csv", "tables/02_power_refs.csv",
        "tables/03_mcu_nets.csv", "tables/03_mcu_refs.csv"])
    assert not (out / "native").exists() and not (out / "hashes.json").exists()
    idx = (out / "index.md").read_text(encoding="utf-8")
    ctx = (out / "CONTEXT.md").read_text(encoding="utf-8")
    assert rb.DIAG_BANNER in idx.splitlines()[0]
    assert rb.DIAG_BANNER in "\n".join(ctx.splitlines()[:3])
    assert idx.splitlines().count("*%s*" % rb.DIAG_BANNER) == 3          # one caption line per page image
    assert len(ctx.splitlines()) <= rb.CONTEXT_MAX_LINES
    assert files["schematic.pdf"] == (sandbox["ddir"] / "02_circuit/build/sch/FixturePCB.pdf").read_bytes()
    # tables: units deduplicated, power symbols skipped, manifest join, other sheets
    refs = (out / "tables/03_mcu_refs.csv").read_text(encoding="utf-8").splitlines()
    assert refs == ["ref,value,supplier_pn,mpn,class,dnp,block", "R2,4.7k,C25900,0402WGF4701TCE,Extended,no,mcu",
                    "U1,MCU2,C9999,MCU2-X,Extended,no,mcu"]
    nets = (out / "tables/02_power_nets.csv").read_text(encoding="utf-8").splitlines()
    assert nets == ["net,pins_on_this_sheet,other_sheets", "EN,R1.2,03_mcu", "GND,C1.2,03_mcu", "VBUS,C1.1 R1.1,"]
    assert "yes" in (out / "tables/02_power_refs.csv").read_text(encoding="utf-8").splitlines()[1]   # C1 DNP
    # open issues: gates, G8 row, the open manifest decision (named by the G1 / G8 open items), 70's verdict;
    # 60_gates restates only the gates, so it is not listed again; resolved / deferred decisions are not issues
    issues = open_issues_section(idx)
    for needle in ("- **G8** FAIL: 1 FAIL row", "- **G1** FAIL: intent has 1 open item (D2)",
                   "- **R14_usb_input_mA** FAIL: stated 501.1 vs limit <= 500.0; recomputed 501.09",
                   "- **D2** open: open fixture decision (by: fixture owner); named by: G1 open item, G8 open intent "
                   "item", "- **70_g8_classify** NEEDS_DECISION: R14 rule met"):
        assert needle in issues, needle
    assert "60_gates" not in issues and "**D1**" not in idx and "**D3**" not in idx
    # no approval pack in the design: nothing copied, the index says so; the sheet status is derived at render time
    assert "No `07_approval/` folder in the design: nothing copied" in idx
    table = section(idx, "## Sheet status", "## Sheets")
    assert table.startswith("## Sheet status (derived status at render time, not approvable content)")
    assert table.count("| new |") == 3 and "approved" not in table                    # no owner record yet
    assert "| Root (FixturePCB) | 1 |" in table and "| Power (01_power) | 2 |" in table   # title + file stem
    assert "### Power (01_power)" in idx and "### 02 Power" not in idx
    assert "## Questions" not in idx                                                   # diagnostic: answers nothing
    bundle = json.loads((out / "evidence/bundle.json").read_text(encoding="utf-8"))
    assert bundle["purpose"] == "diagnostic" and "sheet_status" not in bundle and res["derived_sheet_status"] is None
    assert bundle["sheet_identity"] == "evidence/sheet_identity.json"
    sid = json.loads((out / "evidence/sheet_identity.json").read_text(encoding="utf-8"))
    assert [(s["path"], s["png"]) for s in sid["sheets"]] == [
        ("02_circuit/FixturePCB.kicad_sch", "sheets/01_root.png"), ("02_circuit/sheets/01_power.kicad_sch",
                                                                   "sheets/02_power.png"),
        ("02_circuit/sheets/02_mcu.kicad_sch", "sheets/03_mcu.png")]
    assert all(s["png_sha256"] == bundle["outputs"][s["png"]] for s in sid["sheets"])
    assert "Change manifest: `pcb/FixturePCB/00_intent/change_manifest_r1_2.json` (revision r1.2; from the " \
           "verify run's --manifest)" in idx
    assert "r1.2" in idx and res["bundle_id"] in idx and res["bundle_id"] in ctx
    assert "preview checkout" in idx and "preview checkout" in ctx
    assert "VBUS (1 sheet)" in ctx and "PWR_FLAG" not in ctx


def test_inputs_identity_complete(sandbox):
    t0 = time.time()
    out, res = render(sandbox)
    doc = json.loads((out / "evidence/inputs_identity.json").read_text(encoding="utf-8"))
    paths = {f["path"]: f["sha256"] for f in doc["files"]}
    base = "pcb/%s/" % DESIGN
    want = ["02_circuit/FixturePCB.kicad_sch", "02_circuit/sheets/01_power.kicad_sch", "02_circuit/sheets/02_mcu.kicad_sch",
            "02_circuit/FixturePCB.kicad_pro", "02_circuit/sym-lib-table", "02_circuit/fp-lib-table",
            "02_circuit/lib/FixturePCB_local.kicad_sym", "02_circuit/src/circuit.py", "02_circuit/src/schematic.py",
            "00_intent/design_intent.md", "00_intent/circuit_spec_r1.md", "00_intent/change_manifest_r1_2.json",
            "02_circuit/build/FixturePCB_bom_full.csv", "02_circuit/build/source_manifest.json",
            "02_circuit/build/build_info.json", "02_circuit/build/sch/FixturePCB.pdf",
            "02_circuit/build/sch/sch_report.json", "04_checks/electrical_budget.json", "04_checks/g8_limits.json",
            "04_checks/parts_policy.json", "reports/fab_strings.json",
            "reports/previews/20250101_rg_schematic_r1_1/evidence/inputs_identity.json"]
    missing = [w for w in want if base + w not in paths]
    assert not missing, missing
    for p, h in paths.items():
        assert "\\" not in p and not p.startswith("/") and h == sha(sandbox["repo"] / p)
    assert list(paths) == sorted(paths)
    # pcbsys's own acceptance rules for a rendered preview
    from pcbsys import preview
    assert preview._identity_problems(out, t0) == []
    assert preview.declared_source_changes(out) == []
    bundle = json.loads((out / "evidence/bundle.json").read_text(encoding="utf-8"))
    from pcbsys import util
    assert bundle["bundle_id"] == util.sha256_canonical({"inputs": paths, "outputs": bundle["outputs"]})
    assert bundle["outputs"]["schematic.pdf"] == sha(out / "schematic.pdf")
    assert bundle["tools"]["kicad_cli_commit"].startswith("skipped")
    # changes since the base preview: the base's bogus hash / old path show up
    idx = (out / "index.md").read_text(encoding="utf-8")
    assert "`00_intent/design_intent.md`" in idx and "`02_circuit/old_sheet.kicad_sch`" in idx


def test_review_page_is_never_copied_declared_or_listed(sandbox):
    """dashboard.html (and pcbrun's 99_review_page stage record) is derived status: never copied into a preview,
    never a declared source, never listed among the verify run's stages, and a change of it never refuses."""
    page = sandbox["ddir"] / "08_review_gate" / "dashboard.html"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text("<!doctype html><title>catch-up page</title>", encoding="utf-8")
    (sandbox["run"] / "stages" / "99_review_page.json").write_text(json.dumps(
        {"stage": "99_review_page", "status": "WARNING", "errors": ["generator failed"]}), encoding="utf-8")
    out, _ = render(sandbox, kind="owner_decision")
    files = listing(out)
    assert not [f for f in files if "REVIEW" in f]
    ident = json.loads(files["evidence/inputs_identity.json"])["files"]
    assert not [f for f in ident if "REVIEW" in f["path"]]
    assert b"99_review_page" not in files["index.md"] and b"99_review_page" not in files["CONTEXT.md"]
    page.write_text("<!doctype html><title>regenerated</title>", encoding="utf-8")   # changed after the verify run
    render(sandbox, "out_after_page_change", kind="owner_decision")                  # not refused


def add_lines_stage(sb, lines_exists=True):
    """pcbrun's 75_lines record in the verify run: lines.json hashed as an input (or listed absent, as pcbrun does)."""
    lp = sb["ddir"] / "08_review_gate" / "lines.json"
    key = "%s/08_review_gate/lines.json" % DESIGN                     # pcbrun keys: relative to pcb
    if lines_exists:
        lp.parent.mkdir(parents=True, exist_ok=True)
        lp.write_text('{"schema": "echoes.pcb.lines/1"}', encoding="utf-8")
    rec = {"stage": "75_lines", "status": "PASS" if lines_exists else "FAIL", "inputs": {key: sha(lp)}
           if lines_exists else {}, "outputs": {}, "commands": [], "errors": [] if lines_exists else [
               "5 parts / 4 nets without an explained line; no lines.json"],
           "facts": {"absent_inputs": [] if lines_exists else [key]}, "reused_from": None}
    (sb["run"] / "stages" / "75_lines.json").write_text(json.dumps(rec), encoding="utf-8")
    return lp


@pytest.mark.parametrize("kind", ["diagnostic", "owner_decision"])
def test_lines_json_edited_after_verify_refuses_every_kind(sandbox, kind):
    """08_review_gate/lines.json is a 75_lines input: rechecked like every hashed file (no 08_review_gate/ skip), so a
    catalogue edited after the verify run refuses the render -> re-verify."""
    lp = add_lines_stage(sandbox)
    render(sandbox, "before", kind=kind)                                   # unchanged: renders
    lp.write_text('{"schema": "echoes.pcb.lines/1", "edited": true}', encoding="utf-8")
    with pytest.raises(rb.RenderRefused, match=r"08_review_gate/lines.json \(stage 75_lines\) changed since the "
                                               r"verify run"):
        render(sandbox, "after", kind=kind)


def test_lines_json_appearing_after_verify_refuses(sandbox):
    lp = add_lines_stage(sandbox, lines_exists=False)
    out, _ = render(sandbox, "before")                                     # absent then and now: renders
    assert "75_lines" in open_issues_section((out / "index.md").read_text(encoding="utf-8"))
    lp.parent.mkdir(parents=True, exist_ok=True)
    lp.write_text("{}", encoding="utf-8")
    with pytest.raises(rb.RenderRefused, match=r"08_review_gate/lines.json \(stage 75_lines\) appeared after the "
                                               r"verify run"):
        render(sandbox, "after")


@pytest.mark.parametrize("victim",["02_circuit/sheets/01_power.kicad_sch", "02_circuit/build/sch/FixturePCB.pdf",
                                    "02_circuit/build/source_manifest.json"])
def test_hash_mismatch_refuses(sandbox, victim):
    p = sandbox["ddir"] / victim
    p.write_bytes(p.read_bytes() + b"\n")
    out = sandbox["tmp"] / "out" / NAME
    out.mkdir(parents=True)
    with pytest.raises(rb.RenderRefused, match="changed since the verify run"):
        rb.build(DESIGN, "diagnostic", sandbox["run"], out, repo=sandbox["repo"], page_renderer=fake_renderer,
                 config_home=None)
    assert list(out.iterdir()) == []                                      # nothing written


def test_missing_file_and_stage_not_pass_refuse(sandbox, tmp_path):
    (sandbox["ddir"] / "02_circuit/sheets/02_mcu.kicad_sch").unlink()
    with pytest.raises(rb.RenderRefused, match="missing now"):
        render(sandbox)
    run2 = make_verify_run(tmp_path / "run_fail40", sandbox["ddir"], stage40_status="FAIL")
    out = tmp_path / "o2" / NAME
    out.mkdir(parents=True)
    with pytest.raises(rb.RenderRefused, match="stage 40 is FAIL"):
        rb.build(DESIGN, "diagnostic", run2, out, repo=sandbox["repo"], page_renderer=fake_renderer, config_home=None)


def test_page_count_and_order_mismatch_refuse(sandbox):
    with pytest.raises(rb.RenderRefused, match="PDF has 2 pages"):
        rb.build(DESIGN, "diagnostic", sandbox["run"], _empty(sandbox, "a"), repo=sandbox["repo"],
                 page_renderer=lambda pdf: fake_renderer(pdf)[:2], config_home=None)
    swapped = lambda pdf: [fake_renderer(pdf)[i] for i in (0, 2, 1)]  # noqa: E731
    with pytest.raises(rb.RenderRefused, match="page order mismatch"):
        rb.build(DESIGN, "diagnostic", sandbox["run"], _empty(sandbox, "b"), repo=sandbox["repo"],
                 page_renderer=swapped, config_home=None)


def _empty(sb, parent):
    out = sb["tmp"] / parent / NAME
    out.mkdir(parents=True)
    return out


def test_out_must_be_empty(sandbox):
    out = _empty(sandbox, "busy")
    (out / "x.txt").write_text("x")
    with pytest.raises(rb.RenderRefused, match="empty folder"):
        rb.build(DESIGN, "diagnostic", sandbox["run"], out, repo=sandbox["repo"], page_renderer=fake_renderer,
                 config_home=None)


def test_deterministic_outputs(sandbox):
    a, ra = render(sandbox, "a")
    b, rbb = render(sandbox, "b")
    fa, fb = listing(a), listing(b)
    assert sorted(fa) == sorted(fb)
    differ = sorted(k for k in fa if fa[k] != fb[k])
    assert set(differ) <= {"evidence/inputs_identity.json", "evidence/bundle.json"}, differ
    assert ra["bundle_id"] == rbb["bundle_id"]
    ja, jb = (json.loads(x["evidence/bundle.json"]) for x in (fa, fb))
    for j in (ja, jb):
        j.pop("rendered_at")
    assert ja == jb


def test_release_has_no_diagnostic_banner(sandbox):
    out, _ = render(sandbox, kind="release")
    idx = (out / "index.md").read_text(encoding="utf-8")
    assert rb.DIAG_BANNER not in idx and rb.DIAG_BANNER not in (out / "CONTEXT.md").read_text(encoding="utf-8")
    assert rb.OWNER_BANNER not in idx and "presented, not reviewed" in idx
    assert json.loads((out / "evidence/bundle.json").read_text(encoding="utf-8"))["purpose"] == "stage_approval"
    assert "- Purpose (sealed in evidence/bundle.json): **stage_approval**" in idx


def test_owner_decision_purpose_and_banner(sandbox):
    out, res = render(sandbox, kind="owner_decision")
    idx = (out / "index.md").read_text(encoding="utf-8")
    ctx = (out / "CONTEXT.md").read_text(encoding="utf-8")
    assert rb.OWNER_BANNER == ("OWNER DECISION REQUEST - answers only the listed questions; technical gate statuses "
                               "unchanged")
    assert idx.splitlines()[0] == "> **%s**" % rb.OWNER_BANNER and rb.OWNER_BANNER in "\n".join(ctx.splitlines()[:3])
    assert rb.DIAG_BANNER not in idx and "presented, not reviewed" not in idx
    bundle = json.loads((out / "evidence/bundle.json").read_text(encoding="utf-8"))
    assert bundle["purpose"] == "owner_decision" and bundle["kind"] == "owner_decision" and res["purpose"] == bundle["purpose"]
    assert "- **D2** open" in open_issues_section(idx)                     # the listed question
    with pytest.raises(rb.RenderRefused, match="--kind must be one of"):
        render(sandbox, "out_bad", kind="approval")


def test_cli_exit_codes(sandbox):
    out = _empty(sandbox, "cli")
    (sandbox["ddir"] / "00_intent/design_intent.md").write_text("changed", encoding="utf-8")   # not verify-hashed
    code = rb.main(["--design", DESIGN, "--kind", "diagnostic", "--verify-run", str(sandbox["run"]), str(out)])
    assert code == 1            # PyMuPDF is absent in the pcbsys venv or the fixture PDF is fake: refused, not crashed
    assert not (out / "index.md").exists()


# ------------------------------------------------------------------------------------------------ approval pack
def add_pack(sb):
    """A pcbrun-shaped 07_approval/ (limits + rationale.md; no safety.json, so no safety.md) + a stage 90 record
    hashing it in the verify run."""
    a = sb["ddir"] / "07_approval"
    a.mkdir()
    (a / "limits.json").write_text('{"_generated": "generated by pcbrun - do not hand-edit"}\n', encoding="utf-8")
    (a / "limits.md").write_text("> generated by pcbrun - do not hand-edit\n| R14 | FAIL |\n", encoding="utf-8")
    (a / "rationale.md").write_bytes(b"# Rationale (hand-kept)\r\n")
    s90 = {"stage": "90_approval_pack", "status": "PASS",
           "inputs": {"07_approval/rationale.md": sha(a / "rationale.md")},
           "outputs": {"07_approval/%s" % n: sha(a / n) for n in ("limits.json", "limits.md")},
           "commands": [], "facts": {}, "errors": []}
    (sb["run"] / "stages" / "90_approval_pack.json").write_text(json.dumps(s90), encoding="utf-8")
    return a


def test_render_copies_approval_pack_and_derives_sheet_status(sandbox):
    a = add_pack(sandbox)
    ddir = sandbox["ddir"]
    for kind in ("diagnostic", "owner_decision", "release"):
        derived_dir = sandbox["tmp"] / ("run_" + kind) / "derived"
        out, res = render(sandbox, "out_" + kind, kind=kind, derived_dir=derived_dir)
        files = listing(out)
        for p in sorted(a.iterdir()):
            assert files["approval/" + p.name] == p.read_bytes()             # byte copies, every kind
        assert "approval/safety.md" not in files
        ident = {f["path"] for f in json.loads(files["evidence/inputs_identity.json"])["files"]}
        assert {"pcb/FixturePCB/07_approval/" + p.name for p in a.iterdir()} <= ident
        bundle = json.loads(files["evidence/bundle.json"])
        assert bundle["approval_pack"]["missing"] == ["safety.md", "safety.json"]
        assert bundle["approval_pack"]["verify_stage_90"] == "PASS"
        assert all(bundle["outputs"]["approval/" + p.name] == sha(p) for p in a.iterdir())
        assert bundle["purpose"] == rb.KIND_PURPOSE[kind] and "sheet_status" not in bundle
        idx = files["index.md"].decode("utf-8")
        pk = section(idx, "## Approval pack", "## Sheet status")
        assert "[`approval/limits.md`](approval/limits.md) - generated" in pk
        assert "[`approval/rationale.md`](approval/rationale.md) - hand-kept" in pk
        assert "`safety.json` - hand-kept: **MISSING**" in pk and "`safety.md` - generated: **MISSING**" in pk
        assert "not an approval" in pk and "stage 90_approval_pack of the verify run (status PASS)" in pk
        # the sheet status: derived at render time, index.md + <run>/derived only, never in {out} data or the design
        table = section(idx, "## Sheet status", "## Sheets")
        assert "derived status at render time, not approvable content" in table.splitlines()[0]
        rows = [ln for ln in table.splitlines() if ln.startswith("| ")][2:]
        png = {n: bundle["outputs"]["sheets/%s.png" % n][:12] for n in ("01_root", "02_power", "03_mcu")}
        want = [(1, "Root (FixturePCB)", "02_circuit/FixturePCB.kicad_sch", "01_root"),
                (2, "Power (01_power)", "02_circuit/sheets/01_power.kicad_sch", "02_power"),
                (3, "MCU (02_mcu)", "02_circuit/sheets/02_mcu.kicad_sch", "03_mcu")]
        assert rows == ["| %s | %d | `%s` | %s | %s | new | new since base |"
                        % (s, n, f, sha(ddir / f)[:12], png[k]) for n, s, f, k in want] + [
            "| old_sheet | - | `02_circuit/old_sheet.kicad_sch` | - | - | - | removed since base (was "
            "111111111111) |"]
        dj = json.loads((derived_dir / "sheet_status.json").read_text(encoding="utf-8"))
        assert res["derived_sheet_status"] == str(derived_dir / "sheet_status.json")
        assert dj["label"] == rb.DERIVED_LABEL and dj["bundle_id"] == res["bundle_id"] and dj["purpose"] == bundle["purpose"]
        assert [(r["path"], r["status"]) for r in dj["sheets"]][:3] == [(f, "new") for _, _, f, _ in want]
        if kind == "diagnostic":
            assert "## Questions" not in idx
        else:                                             # the derived review-index sections name title + stem
            qs = section(idx, "## Questions", "## Sheets")
            assert "derived at render time, not approvable content" in qs.splitlines()[0]
            assert "Q1: Have you understood sheet Root (FixturePCB) (new)? -> sheet_ack --sheet FixturePCB" in qs
            assert "sheet Power (01_power) (new)? -> sheet_ack --sheet 01_power" in qs and "against this preview" in qs
            assert "G8 row R14_usb_input_mA" in qs and ("stage_approval, scope RG-schematic" in qs) == (kind == "release")
            assert "safety item" not in qs and "07_approval/safety.json missing" not in qs
        assert not [f for f in files if "sheet_status" in f]
        assert not [p for p in ddir.rglob("*") if "sheet_status" in p.name or p.name.startswith("sheets.")]
        assert "approval/" in files["CONTEXT.md"].decode("utf-8")
    # a withdrawn revision-1 sheet-approval file is misplaced: the status is `unknown`, never guessed
    rec = ddir / "reports" / "20250102_000000_sheet_approvals_RG-schematic.json"
    rec.write_text("{}", encoding="utf-8")
    out, _ = render(sandbox, "out_with_record")
    table = section((out / "index.md").read_text(encoding="utf-8"), "## Sheet status", "## Sheets")
    assert table.count("unknown: 1 withdrawn revision-1 sheet-approval file(s) exist") == 3 and "| new |" not in table
    rec.unlink()
    # a hand-kept file that appeared after stage 90 refuses (the pack says missing)
    (a / "safety.md").write_text("# Safety\n", encoding="utf-8")
    with pytest.raises(rb.RenderRefused, match="appeared after .*07_approval/safety.md"):
        render(sandbox, "out_late_safety")
    (a / "safety.md").unlink()
    # the pack is part of the verified bytes: a later edit refuses the render
    (a / "limits.md").write_text("edited by hand\n", encoding="utf-8")
    with pytest.raises(rb.RenderRefused, match="07_approval/limits.md"):
        render(sandbox, "out_edited")

def test_sheet_table_compares_with_base_render_hashes(sandbox):
    """When the base preview's evidence/bundle.json lists its pages, the table also compares the rendered PNG."""
    ddir = sandbox["ddir"]
    base = ddir / "reports/previews/20250101_rg_schematic_r1_1/evidence"
    power = "02_circuit/sheets/01_power.kicad_sch"
    ident = json.loads((base / "inputs_identity.json").read_text(encoding="utf-8"))
    ident["files"].append({"path": "pcb/FixturePCB/" + power, "sha256": sha(ddir / power)})
    (base / "inputs_identity.json").write_text(json.dumps(ident), encoding="utf-8")
    (base / "bundle.json").write_text(json.dumps({
        "pages": [{"n": 2, "file": power, "png": "sheets/02_power.png"}],
        "outputs": {"sheets/02_power.png": hashlib.sha256(b"old render").hexdigest()}}), encoding="utf-8")
    out, _ = render(sandbox)
    idx = (out / "index.md").read_text(encoding="utf-8")
    row = [ln for ln in section(idx, "## Sheet status", "## Sheets").splitlines() if "01_power" in ln][0]
    assert row.endswith("| unchanged since base; render changed (%s -> %s) |" % (
        hashlib.sha256(b"old render").hexdigest()[:12], hashlib.sha256(b"\x89PNG-fake-page-2").hexdigest()[:12]))
    assert "pcb/FixturePCB/reports/previews/20250101_rg_schematic_r1_1/evidence/bundle.json" in {
        f["path"] for f in json.loads((out / "evidence/inputs_identity.json").read_text(encoding="utf-8"))["files"]}


def make_noisy_run(sb):
    """The same problems restated the ways pcbrun records them: 60's gate lines, summary BLOCKER entries for the
    stages and gates, 70's message repeating the rows, G1 / G8 open items that are also manifest decisions."""
    run = sb["run"]
    st = run / "stages"
    s60 = json.loads((st / "60_gates.json").read_text(encoding="utf-8"))
    s60["errors"] = ["gate G1 status FAIL: intent has 1 open item (D2)", "G2 parts-snapshot: ['exit code 1']"]
    (st / "60_gates.json").write_text(json.dumps(s60), encoding="utf-8")
    s70 = {"stage": "70_g8_classify", "status": "FAIL", "inputs": {}, "outputs": {}, "commands": [],
           "errors": ["G8 FAIL; R14 rule not met: exactly one row with status != PASS; non-PASS rows "
                      "['R14_usb_input_mA FAIL', 'R09_off_state_uA BLOCKED (owner decision [\"D26\"])', "
                      "'J2_connector_margin FAIL']"],
           "facts": {"g8_status": "FAIL", "broken": ["exactly one row with status != PASS"],
                     "non_pass_rows": [{"id": "R14_usb_input_mA", "owner_decision": []},
                                       {"id": "R09_off_state_uA", "owner_decision": ["D26"]},
                                       {"id": "J2_connector_margin", "owner_decision": []}]}}
    (st / "70_g8_classify.json").write_text(json.dumps(s70), encoding="utf-8")
    (st / "80_audit.json").write_text(json.dumps({"stage": "80_audit", "status": "SKIPPED", "errors": [],
                                                  "facts": {"reason": "audit not due"}}), encoding="utf-8")
    (run / "raw" / "g8_budget_check.json").write_text(json.dumps({"rows": [
        {"id": "reproduce", "status": "PASS"},
        {"id": "R14_usb_input_mA", "status": "FAIL", "recomputed": 501.09, "stated": 501.1, "limit": "<= 500.0"},
        {"id": "R09_off_state_uA", "status": "BLOCKED", "stated": 10.5, "limit": "<= 15.0"},
        {"id": "J2_connector_margin", "status": "FAIL", "stated": 26.2, "limit": ">= 30.0"}],
        "open_intent_items_blocking_G8": [{"id": "D2"}, {"id": "D26"}, {"id": "K5"}]}), encoding="utf-8")
    (run / "summary.json").write_text(json.dumps({"status": "FAIL", "blockers": [
        {"stage": "60_gates", "owner": "gate evidence", "errors": s60["errors"]},
        {"stage": "70_g8_classify", "owner": "G8 rows", "errors": s70["errors"]},
        {"gate": "G1", "status": "FAIL", "owner": "gate G1", "reason": "intent has 1 open item (D2)"},
        {"gate": "G8", "status": "FAIL", "owner": "gate G8", "reason": "1 FAIL row"},
        {"owner": "runner", "note": "stray blocker naming no stage or gate"}]}), encoding="utf-8")


def test_open_issues_dedup_keeps_each_distinct_item_once(sandbox):
    make_noisy_run(sandbox)
    vr = rb.load_verify_run(sandbox["run"])
    gates, _ = rb.gate_rows(vr)
    g8 = json.loads((sandbox["run"] / "raw" / "g8_budget_check.json").read_text(encoding="utf-8"))
    man = json.loads((sandbox["ddir"] / "00_intent/change_manifest_r1_2.json").read_text(encoding="utf-8"))
    issues = rb.open_issues(vr, gates, g8, man)
    assert [(i["group"], i["id"]) for i in issues] == [
        ("gate", "G1"), ("gate", "G8"), ("G8 row", "R14_usb_input_mA"), ("G8 row", "R09_off_state_uA"),
        ("G8 row", "J2_connector_margin"), ("decision", "D2"), ("decision", "D26"), ("decision", "K5"),
        ("stage", "60_gates"), ("stage", "70_g8_classify"), ("stage", "80_audit"), ("blocker", "-")]
    by = {i["id"]: i for i in issues}
    assert by["D2"]["also"] == ["G1 open item", "G8 open intent item"] and by["D26"]["also"] == ["G8 open intent item"]
    assert "owner decision D26" in by["R09_off_state_uA"]["detail"]
    assert by["60_gates"]["detail"] == "G2 parts-snapshot: ['exit code 1']"          # only what no gate line says
    assert by["70_g8_classify"]["detail"] == "R14 rule not met: exactly one row with status != PASS"
    out, _ = render(sandbox)
    sec = open_issues_section((out / "index.md").read_text(encoding="utf-8"))
    for iid in ("G1", "G8", "R14_usb_input_mA", "R09_off_state_uA", "J2_connector_margin", "D2", "D26", "K5",
                "60_gates", "70_g8_classify", "80_audit"):
        assert sum(1 for ln in sec.splitlines() if ln.startswith("- **%s** " % iid)) == 1, iid
    assert sec.count("BLOCKER") == 1 and "stray blocker" in sec
    assert "gate G1 status" not in sec and "non-PASS rows" not in sec
    assert sec.count("R14_usb_input_mA") == 1 and sec.count("intent has 1 open item (D2)") == 1


def test_manifest_from_a_pcbrun_run_json_or_none_said_explicitly(sandbox):
    """r6.5 P-03: pcbrun's run.json keeps argv under invocations[]; the ledger and the base diff must still come."""
    run = sandbox["run"]
    (run / "run.json").write_text(json.dumps({"design": DESIGN, "invocations": [
        {"action": "verify", "argv": ["verify", "--design", DESIGN, "--manifest", "00_intent/change_manifest_r1_2.json"]},
        {"action": "verify", "argv": ["verify", "--design", DESIGN, "--resume", "x"]}]}), encoding="utf-8")
    out, _ = render(sandbox, "out_pcbrun_json")
    idx, ctx = ((out / n).read_text(encoding="utf-8") for n in ("index.md", "CONTEXT.md"))
    bundle = json.loads((out / "evidence/bundle.json").read_text(encoding="utf-8"))
    assert bundle["change_manifest"] == "pcb/FixturePCB/00_intent/change_manifest_r1_2.json"
    assert bundle["change_manifest_source"] == "the verify run's --manifest"
    assert bundle["base_preview"] == "pcb/FixturePCB/reports/previews/20250101_rg_schematic_r1_1"
    assert "from the verify run's --manifest" in ctx and "| D2 |" in section(ctx, "## Decision ledger", "## Gates")
    assert "- Base preview: `pcb/FixturePCB/reports/previews/20250101_rg_schematic_r1_1`" in idx
    assert "No base preview declared" not in idx
    (run / "run.json").write_text(json.dumps({"design": DESIGN, "invocations": [
        {"action": "verify", "argv": ["verify", "--design", DESIGN]}]}), encoding="utf-8")
    out, _ = render(sandbox, "out_no_manifest")
    idx, ctx = ((out / n).read_text(encoding="utf-8") for n in ("index.md", "CONTEXT.md"))
    assert json.loads((out / "evidence/bundle.json").read_text(encoding="utf-8"))["change_manifest"] is None
    for text in (idx, ctx):
        assert "Change manifest: none: the verify run `" in text and "ran without --manifest" in text
    assert "no change manifest: the verify run ran without --manifest" in idx
    assert "no decision ledger: none: the verify run" in ctx
    out, _ = render(sandbox, "out_explicit", manifest="00_intent/change_manifest_r1_2.json")
    assert "(revision r1.2; from --manifest)" in (out / "index.md").read_text(encoding="utf-8")


def test_open_owner_decisions_list_every_open_intent_item(sandbox):
    """r6.5 P-04: every open item G1 counts (intent_check over 00_intent/*.md), with or without blocks=, once."""
    with open(sandbox["ddir"] / "00_intent/design_intent.md", "a", encoding="utf-8") as f:
        f.write("\n<!-- pcbsys:item id=D28 status=open -->\n<!-- pcbsys:item id=D29 status=open blocks=G4 -->\n"
                "<!-- pcbsys:item id=D30 status=resolved -->\n")
    out, _ = render(sandbox)
    idx = (out / "index.md").read_text(encoding="utf-8")
    sec = open_issues_section(idx)
    for iid in ("D2", "D28", "D29"):
        assert sum(1 for ln in sec.splitlines() if ln.startswith("- **%s** " % iid)) == 1, iid
    assert "- **D28** open: open intent item at design_intent.md:" in sec and "blocks no gate" in sec
    assert "blocks G4 (not in the change manifest)" in sec and "D30" not in sec
    assert "Open intent items (pcbsys intent_check over `00_intent/*.md`, what G1 counts): 2 - D28, D29" in idx


# ------------------------------------------------------------------------------------------------ circuit venv
def _circuit_env():
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("KICAD", "PYTHON", "ECHOES_REPO"))}
    env.update(KICAD_CONFIG_HOME=str(PCB / ".tools" / "kicad_config"),
               ECHOES_FAB_3D=str(SYS_DIR / "libs" / "fab" / "echoes_fab.3dshapes"),
               PYTHONDONTWRITEBYTECODE="1", RENDER_BUNDLE_SKIP_KICAD="1")
    return env


@pytest.mark.skipif(not CIRCUIT_PY.is_file(), reason="circuit venv (PyMuPDF) not installed at %s" % CIRCUIT_PY)
def test_pymupdf_page_renderer_subprocess(tmp_path):
    script = tmp_path / "probe.py"
    script.write_text(
        "import sys, json, hashlib\n"
        "sys.path.insert(0, %r)\n"
        "import fitz, render_bundle as rb\n"
        "doc = fitz.open()\n"
        "for t in ('ROOT page', 'R1 C1', 'U1A R2'):\n"
        "    p = doc.new_page(width=595, height=842); p.insert_text((72, 72), t)\n"
        "doc.save(%r); doc.close()\n"
        "a = rb.render_pdf_pages(%r); b = rb.render_pdf_pages(%r)\n"
        "print(json.dumps({'n': len(a), 'png': all(x['png'][:8] == b'\\x89PNG\\r\\n\\x1a\\n' for x in a),\n"
        "  'same': [x['png'] == y['png'] for x, y in zip(a, b)], 'text': [x['text'].strip() for x in a],\n"
        "  'px': a[0]['px']}))\n" % (str(RUNNER), str(tmp_path / "t.pdf"), str(tmp_path / "t.pdf"), str(tmp_path / "t.pdf")),
        encoding="utf-8")
    r = subprocess.run([str(CIRCUIT_PY), "-B", str(script)], capture_output=True, text=True, timeout=300,
                       cwd=str(tmp_path), env=_circuit_env())
    assert r.returncode == 0, r.stderr[-2000:]
    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert got["n"] == 3 and got["png"] and all(got["same"])
    assert got["text"] == ["ROOT page", "R1 C1", "U1A R2"]
    assert abs(got["px"][0] - 595 * 150 / 72) <= 1 and abs(got["px"][1] - 842 * 150 / 72) <= 1   # ~150 dpi


REAL = "ExampleMainPCB"


@pytest.mark.skipif(not CIRCUIT_PY.is_file(), reason="circuit venv (PyMuPDF) not installed at %s" % CIRCUIT_PY)
def test_smoke_real_build_read_only(tmp_path):
    """Renders the CURRENT real build (read-only) into a temp dir from a synthetic verify run; skips when the build is
    absent or moves while the test runs (other agents may be editing the design)."""
    ddir = PCB / REAL
    c = ddir / "02_circuit"
    pdf, rep = c / "build" / "sch" / (REAL + ".pdf"), c / "build" / "sch" / "sch_report.json"
    if not (pdf.is_file() and rep.is_file() and (c / "build" / "source_manifest.json").is_file()):
        pytest.skip("%s has no complete schematic build to render" % REAL)
    tracked = [c / (REAL + ".kicad_sch"), *sorted((c / "sheets").glob("*.kicad_sch")), c / (REAL + ".kicad_pro"),
               pdf, rep, c / "build" / "source_manifest.json"]
    before = {p: sha(p) for p in tracked}
    rel = lambda p: p.relative_to(ddir).as_posix()  # noqa: E731
    run = tmp_path / "verify_run"
    (run / "stages").mkdir(parents=True)
    (run / "stages" / "10_circuit_default.json").write_text(json.dumps({
        "stage": "10_circuit_default", "status": "PASS", "inputs": {},
        "outputs": {rel(c / "build" / "source_manifest.json"): before[c / "build" / "source_manifest.json"]}}))
    (run / "stages" / "40_schematic.json").write_text(json.dumps({
        "stage": "40_schematic", "status": "PASS", "inputs": {},
        "outputs": {rel(p): h for p, h in before.items() if p != c / "build" / "source_manifest.json"}}))
    (run / "summary.json").write_text(json.dumps({"status": "PASS (synthetic smoke run)"}))
    out = tmp_path / "20250923_diag_schematic_smoke"
    out.mkdir()
    r = subprocess.run([str(CIRCUIT_PY), "-B", str(RUNNER / "render_bundle.py"), "--design", REAL, "--kind",
                        "diagnostic", "--verify-run", str(run), str(out)], capture_output=True, text=True,
                       timeout=900, cwd=str(tmp_path), env=_circuit_env())
    moved = [p.name for p in tracked if not p.is_file() or sha(p) != before[p]]
    if moved:
        pytest.skip("real build moved during the smoke test (another agent is editing it): %s" % moved)
    assert r.returncode == 0, (r.stdout[-1500:], r.stderr[-3000:])
    res = json.loads(r.stdout.strip().splitlines()[-1].split(" ", 1)[1])
    report = json.loads(rep.read_text(encoding="utf-8"))
    assert res["pages"] == 1 + len(report["sheets"])
    assert len(list((out / "sheets").glob("*.png"))) == res["pages"]
    assert rb.DIAG_BANNER in (out / "index.md").read_text(encoding="utf-8").splitlines()[0]
    assert len((out / "CONTEXT.md").read_text(encoding="utf-8").splitlines()) <= rb.CONTEXT_MAX_LINES
    assert {p: sha(p) for p in tracked} == before                          # the design was only read
