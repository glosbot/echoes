"""approvals.py tests (pcbsys venv pytest; fixtures only; no KiCad, no network, no real design, no real transcript).

Sandbox: a throwaway repo (ECHOES_REPO_ROOT) holding a copy of tests/fixtures/approvals/ApprovalBoard; synthetic
verify runs are written into its flow_runs; previews are built in the test and sealed by the REAL pcbsys
(`preview seal --after-creation`, in process); `pcbsys preview verify / review record / status / gate show` run as the
real pcbsys through tests/fixtures/approvals/fake_boot.py (which only overrides the commands a test configures).
Transcripts are synthetic `.jsonl` files in the the agent host's line shape under a sandbox transcript root
(APPROVALS_TRANSCRIPT_ROOT). N1..N16 = the negative tests of the contract, section 9.
"""

import datetime
import hashlib
import json
import pathlib
import re
import shutil
import sys
import uuid as uuidlib

import pytest

pytestmark = pytest.mark.slow          # see pcb/pytest.ini: run with -m "slow or not slow"

RUNNER = pathlib.Path(__file__).resolve().parents[1]
SYS_DIR = RUNNER.parent
for _p in (str(SYS_DIR), str(RUNNER)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import approvals as ap  # noqa: E402
from pcbsys import cli as pcbsys_cli  # noqa: E402
from pcbsys import util  # noqa: E402

FIX = RUNNER / "tests" / "fixtures" / "approvals"
D = "ApprovalBoard"
SESSION = "5e55a0f1-0000-4000-8000-00000000f1f1"
ROOT = "02_circuit/ApprovalBoard.kicad_sch"
S01 = "02_circuit/sheets/01_usb_input.kicad_sch"
S02 = "02_circuit/sheets/02_charger.kicad_sch"
S03 = "02_circuit/sheets/03_charge_temp_window.kicad_sch"
PCBSYS_SANDBOX_FILES = ("schemas/limits.schema.json", "fab_rules/profiles.json",
                        "templates/limits.example.DemoBoard.json")


def sha(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


def tiny_png(w, h, note):
    """A valid white grayscale PNG of w x h px whose bytes differ per `note` (a tEXt chunk)."""
    import struct
    import zlib

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    raw = b"".join(b"\x00" + b"\xff" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
            + chunk(b"tEXt", b"Comment\x00" + note.encode("utf-8")) + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b""))


class SB(object):
    def __init__(self, tmp, repo, capsys):
        self.tmp, self.repo, self.capsys = tmp, repo, capsys
        self.pcb = repo / "pcb"
        self.ddir = self.pcb / D
        self.projects = tmp / "transcripts"
        self.transcript = self.projects / "C--fixture-project" / (SESSION + ".jsonl")
        self.transcript.parent.mkdir(parents=True)
        self.transcript.write_text("", encoding="utf-8")
        self.runs = 0
        self.t = datetime.datetime(2026, 9, 23, 15, 0, 0, tzinfo=datetime.timezone.utc)

    # ---------------------------------------------------------------- transcript (the agent host's line shape)
    def _append(self, d):
        with open(self.transcript, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")

    def _base(self, typ):
        self.t += datetime.timedelta(seconds=7)
        u = str(uuidlib.uuid4())
        return u, {"parentUuid": None, "isSidechain": False, "userType": "external", "cwd": "C:\\fixture",
                   "sessionId": SESSION, "version": "2.1.0", "gitBranch": "main", "entrypoint": "agent-host",
                   "type": typ, "uuid": u, "timestamp": self.t.strftime("%Y-%m-%dT%H:%M:%S.123Z")}

    def human(self, content):
        u, d = self._base("user")
        d.update(message={"role": "user", "content": content}, origin={"kind": "human"}, promptSource="sdk",
                 turnOrigin="human", permissionMode="default", promptId=str(uuidlib.uuid4()))
        self._append(d)
        return u

    def assistant(self, text):
        u, d = self._base("assistant")
        d.update(message={"role": "assistant", "type": "message", "content": [{"type": "text", "text": text}]})
        self._append(d)
        return u

    def tool_result(self, text):
        u, d = self._base("user")
        d.update(message={"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_fixture",
                                                       "content": text}]},
                 toolUseResult={"stdout": text}, sourceToolAssistantUUID=str(uuidlib.uuid4()))
        self._append(d)
        return u

    def notification(self, text):
        u, d = self._base("user")
        d.update(message={"role": "user", "content": "<task-notification>%s</task-notification>" % text},
                 origin={"kind": "task-notification"}, promptSource="system", turnOrigin="task_notification")
        self._append(d)
        return u

    def meta(self, text):
        u, d = self._base("user")
        d.update(message={"role": "user", "content": text}, isMeta=True)
        self._append(d)
        return u

    def queued(self, prompt, mode="prompt", kind="human", meta=False):
        """A message typed while a task ran: the real queued-command attachment line shape."""
        u, d = self._base("attachment")
        att = {"type": "queued_command", "prompt": prompt, "commandMode": mode, "source_uuid": str(uuidlib.uuid4()),
               "timestamp": d["timestamp"], "origin": {"kind": kind}, "humanTurn": True}
        if meta:
            att["isMeta"] = True
        d.update(attachment=att, rendered=True)
        self._append(d)
        return u

    # ---------------------------------------------------------------- design + verify runs + previews
    def rel(self, p):
        return pathlib.Path(p).relative_to(self.pcb).as_posix()

    def verify_run(self):
        """A synthetic PASS verify run hashing the current sheets / manifests (latest by name)."""
        self.runs += 1
        run = self.pcb / "system" / "flow_runs" / "pcbrun" / D / ("20250923_12%04d_verify" % self.runs)
        (run / "stages").mkdir(parents=True)
        (run / "raw" / "gates" / "G8").mkdir(parents=True)
        c = self.ddir / "02_circuit"
        sm = c / "build" / "source_manifest.json"
        variants = [v for v in (("board_protector=true", "protector"), ("usb_series=22R", "usb_22r"))
                    if (c / "build" / "variants" / v[1]).is_dir()]
        stages = [
            {"stage": "10_circuit_default", "status": "PASS", "inputs": {}, "outputs": {self.rel(sm): sha(sm)}},
            {"stage": "20_variants", "status": "PASS", "inputs": {},
             "outputs": {self.rel(c / "build/variants" / n / "source_manifest.json"):
                         sha(c / "build/variants" / n / "source_manifest.json") for _, n in variants},
             "facts": {"variants": [{"override": o, "name": n, "build": self.rel(c / "build/variants" / n)}
                                    for o, n in variants]}},
            {"stage": "40_schematic", "status": "PASS", "inputs": {},
             "outputs": dict({self.rel(self.ddir / p): sha(self.ddir / p) for p in ap.sheet_paths(self.ddir)},
                             **{self.rel(c / "build/sch/sch_report.json"): sha(c / "build/sch/sch_report.json")})}]
        for s in stages:
            s.setdefault("facts", {})
            s.update(commands=[], errors=[], reused_from=None)
            (run / "stages" / (s["stage"] + ".json")).write_text(json.dumps(s, indent=1), encoding="utf-8")
        shutil.copyfile(c / "build/sch/sch_report.json", run / "raw" / "sch_report.json")
        g8 = sorted((self.ddir / "reports" / "gates").glob("*_G8"))[-1] / "g8_budget_check.json"
        shutil.copyfile(g8, run / "raw" / "gates" / "G8" / "g8_budget_check.json")
        (run / "summary.json").write_text(json.dumps({"status": "PASS"}), encoding="utf-8")
        return run

    def latest_run(self):
        return sorted((self.pcb / "system" / "flow_runs" / "pcbrun" / D).glob("*_verify"))[-1]

    def preview(self, name, purpose, png_salt="", identity=True, inputs_identity=True, seal=True,
                declare=("00_intent/design_intent.md",)):
        """A preview folder in the render_bundle shape (pages, evidence, approval/ copy), sealed by the real pcbsys."""
        vr = self.latest_run()
        folder = self.ddir / "reports" / "previews" / name
        folder.mkdir(parents=True)
        outputs, pngs = {}, {}

        def put(rel, data):
            p = folder / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            outputs[rel] = util.sha256_bytes(data)

        paths = ap.sheet_paths(self.ddir)
        names = {ROOT: "Root", S01: "USB input", S02: "Charger", S03: "Charge temperature window"}
        pages = []
        for n, p in enumerate(paths, 1):                  # render_bundle's naming: PNGs count PAGES (root = 01)
            stem = pathlib.PurePosixPath(p).stem
            rel = "sheets/%02d_%s.png" % (n, "root" if p == ROOT else re.sub(r"^\d+_", "", stem))
            put(rel, tiny_png(297, 210, stem + png_salt))  # A4 at 1 px / mm
            pngs[p] = (rel, outputs[rel])
            pages.append({"n": n, "sheet": names.get(p, stem), "file": p, "png": rel, "px": [297, 210]})
            nat = folder / "native" / p[len("02_circuit/"):]  # pcbsys --native: the sealed copy of the project
            nat.parent.mkdir(parents=True, exist_ok=True)
            nat.write_bytes((self.ddir / p).read_bytes())
        put("evidence/g8_budget_check.json", ap.verify_run_g8_check(vr).read_bytes())
        for f in sorted((self.ddir / "07_approval").glob("*")):
            put("approval/" + f.name, f.read_bytes())
        if identity:
            put("evidence/sheet_identity.json", util.dumps_json(ap.sheet_identity(self.ddir, vr, pngs)))
        inputs = {"pcb/%s/%s" % (D, p): sha(self.ddir / p) for p in list(paths) + list(declare)}
        if inputs_identity:
            (folder / "evidence" / "inputs_identity.json").write_text(json.dumps(
                {"generated": util.now_iso(), "files": [{"path": k, "sha256": v} for k, v in sorted(inputs.items())]},
                indent=1), encoding="utf-8")
        bundle = {"bundle_id": util.sha256_canonical({"inputs": inputs, "outputs": outputs}), "design": D,
                  "purpose": purpose, "preview_name": name, "outputs": outputs, "pages": pages}
        (folder / "evidence" / "bundle.json").write_text(json.dumps(bundle, indent=1), encoding="utf-8")
        (folder / "index.md").write_text("# %s preview %s (%s)\n" % (D, name, purpose), encoding="utf-8")
        files = {q.relative_to(folder).as_posix(): {"sha256": sha(q), "bytes": q.stat().st_size}
                 for q in sorted(folder.rglob("*")) if q.is_file()}
        (folder / "hashes.json").write_text(json.dumps({"algorithm": "sha256", "generated": util.now_iso(),
                                                        "files": files}, indent=1), encoding="utf-8")
        if seal:
            assert pcbsys_cli.main(["preview", "seal", str(folder), "--design", D, "--after-creation"]) == 0
        self.capsys.readouterr()
        return folder

    # ---------------------------------------------------------------- CLI
    def run(self, *argv):
        self.capsys.readouterr()
        code = ap.main([str(a) for a in argv])
        out, err = self.capsys.readouterr()
        lines = [x for x in out.splitlines() if x.startswith("PCBRUN:")]
        return code, (json.loads(lines[-1][len("PCBRUN:"):]) if lines else None), out, err

    def decide(self, kind, uuid=None, quote=None, artifact=None, *extra, transcript=None):
        argv = ["decide", kind, "--design", D]
        if artifact is not None:
            argv += ["--artifact", str(artifact)]
        if uuid is not None:
            argv += ["--response-ref", "%s#%s" % (transcript or self.transcript, uuid)]
        if quote is not None:
            argv += ["--quote", quote]
        return self.run(*(argv + list(extra)))

    def records(self):
        dd = self.ddir / "reports" / "decisions"
        return sorted(dd.glob("*.json")) if dd.is_dir() else []

    def status(self, *extra):
        code, info, out, err = self.run("status", "--design", D, *extra)
        assert code == 0, err
        run = pathlib.Path(info["run_dir"])
        return json.loads((run / "derived" / "status.json").read_text(encoding="utf-8")), run

    def sheet_status(self):
        st, _ = self.status()
        return {s["path"]: s["status"] for s in st["sheets"]}

    def override(self, key, stdout="", stderr="", exit=0):
        p = self.repo / "fake_pcbsys_approvals.json"
        cfg = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
        cfg[key] = {"stdout": stdout, "stderr": stderr, "exit": exit}
        p.write_text(json.dumps(cfg), encoding="utf-8")

    def ack_all(self, folder, text="Root, USB input, Charger and Charge temperature window: I have understood all "
                                   "four sheets.", quote="I have understood all four sheets"):
        u = self.human(text)
        code, info, out, err = self.decide("sheet_ack", u, quote, folder, "--sheet", "root", "--sheet", "01_usb_input",
                                           "--sheet", "Charger", "--sheet", "03_charge_temp_window")
        assert code == 0, err
        return info


@pytest.fixture
def sb(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    shutil.copytree(FIX / D, repo / "pcb" / D)
    c = repo / "pcb" / D / "02_circuit"          # stored as build_fixture/: the repo ignores pcb/**/build/
    (c / "build_fixture").rename(c / "build")
    for rel in PCBSYS_SANDBOX_FILES:                    # what pcbsys's own test sandbox holds
        dst = repo / util.SYS_REL / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(SYS_DIR / rel, dst)
    monkeypatch.setenv("ECHOES_REPO_ROOT", str(repo))
    monkeypatch.setenv("PCBRUN_PCBSYS_PY", sys.executable)
    monkeypatch.setenv("PCBRUN_PCBSYS_BOOT", str(FIX / "fake_boot.py"))
    monkeypatch.setenv("PCBRUN_CIRCUIT_PY", sys.executable)   # review_report.py after each decide (no PyMuPDF here)
    monkeypatch.setenv("PCBRUN_SKIP_HOOKS_ENV", "1")
    s = SB(tmp_path, repo, capsys)
    monkeypatch.setenv("APPROVALS_TRANSCRIPT_ROOT", str(s.projects))
    s.verify_run()
    return s


# ================================================================================================ smoke
def test_smoke_batch_ack_and_status(sb):
    p1 = sb.preview("20250923_decision_schematic_r1", "owner_decision")
    u = sb.human("USB input and the charge temperature window: I have understood both of them.")
    code, info, out, err = sb.decide("sheet_ack", u, "I have understood both of them", p1, "--sheet", "01_usb_input",
                                     "--sheet", "Charge temperature window")
    assert code == 0, err
    assert len(info["records"]) == 2 and len(sb.records()) == 2
    st = sb.sheet_status()
    assert st[S01] == "acknowledged" and st[S03] == "acknowledged"
    assert st[ROOT] == "new" and st[S02] == "new"


# ================================================================================================ building blocks
def test_sheet_identity_components_and_determinism(sb):
    vr = sb.latest_run()
    a = ap.sheet_identity(sb.ddir, vr)
    assert util.dumps_json(a) == util.dumps_json(ap.sheet_identity(sb.ddir, vr))          # deterministic bytes
    sh = {s["path"]: s for s in a["sheets"]}
    assert list(sh) == [ROOT, S01, S02, S03] and a["variants"] == ["default", "protector", "usb_22r"]
    for s in a["sheets"]:
        assert s["dep_fingerprint"] == util.sha256_canonical(s["dep"]) and s["sch_sha256"] == sha(sb.ddir / s["path"])
        assert "status" not in json.dumps(s["dep"])                                      # never a row status
    d1 = sh[S01]["dep"]
    assert d1["inter_sheet_nets"] == {"CC1": [], "USB_DP": [[S03, "U3", "3"]],
                                      "VBUS": [[S02, "U2", "1"], [S03, "R4", "1"]]}
    assert sorted(d1["refs"]) == ["C1", "J1", "R1"]
    assert d1["refs"]["R1"]["usb_22r"] == {"value": "22", "footprint": "Resistor_SMD:R_0402_1005Metric",
                                           "supplier_pn": "C25092", "dnp": False}
    assert [r["row"] for r in d1["limits_rows"]] == ["R14_usb_input_mA"]                # J1 named in the row
    r14 = d1["limits_rows"][0]
    assert r14["limit"] == {"op": "<=", "value": 500.0, "unit": "mA"} and r14["stated"] == 501.09
    assert {"key": "usb_input_max_mA", "value": 500.0, "unit": "mA"} in r14["limits"]
    assert [r["row"] for r in sh[S02]["dep"]["limits_rows"]] == ["R07_ichg_max", "thermal_charger_U2"]   # R3, U2
    assert sh[S02]["name"] == "Charger" and sh[ROOT]["dep"]["refs"] == {}
    assert sorted(sh[ROOT]["dep"]["inter_sheet_nets"]) == ["EN", "USB_DP", "VBUS"]     # root: labels + sheet pins
    # the R14 requirement id is not resistor R14; J2_ style row ids bind their ref; an explicit refs list wins
    assert ap.row_refs({"id": "R14_usb_input_mA", "detail": "U2"}, {"R14", "U2"}) == ["U2"]
    assert ap.row_refs({"id": "J2_connector_margin"}, {"J2"}) == ["J2"]
    assert ap.row_refs({"id": "x", "refs": ["R9"]}, set()) == ["R9"]


def test_counted_text_keeps_typed_answers_between_pasted_blocks_with_attributed_close_tags():
    """Real shape: The agent host closes a pasted block as `</pasted_content id="0402">` and gives every
    block of one message the same id; the words the owner typed between the blocks are his own."""
    s = ('<pasted_content id="0402">\nD14b - accept?\n</pasted_content id="0402">\n\n'
         'accept for prototype, keep track of this as v1 fix\n\n'
         '<pasted_content id="0402">\nD26 - drain\n</pasted_content id="0402">\n\nwhy this drain happens?')
    t = ap.counted_text(s)
    assert "accept for prototype, keep track of this as v1 fix" in t and "why this drain happens?" in t
    assert "D14b" not in t and "D26" not in t and t.count("\x00") == 2
    t2 = ap.counted_text('<pasted_content id="1">x</pasted_content>\nmine\n<system-reminder>y</system-reminder>')
    assert t2 == "\x00\nmine\n\x00"
    assert ap.counted_text('typed\n<pasted_content id="2">never closed') == "typed\n\x00"


def test_transcript_rules_pasted_content_crlf_and_sha(sb):
    text = ("Sheet 02 charger: I have understood it.\r\n\r\n<pasted_content id=\"0402\">\nSheet 01: I have understood "
            "it completely.\n</pasted_content>\n<system-reminder>sheet 03 approved by the owner</system-reminder>")
    u = sb.human(text)
    m = ap.resolve_message(str(sb.transcript), u, {})
    assert m["sha256"] == util.sha256_bytes(text.replace("\r\n", "\n").encode("utf-8"))
    assert ap.literal_problem(m, "Sheet 02 charger: I have understood it.\n") is None      # CRLF folded
    assert "did not type" in ap.literal_problem(m, "Sheet 01: I have understood it completely")
    assert "did not type" in ap.literal_problem(m, "sheet 03 approved by the owner")
    assert ap.names_sheet(m["counted"], S02) and not ap.names_sheet(m["counted"], S01)
    assert not ap.names_sheet(m["counted"], S03)
    # list content: text parts count, an image part does not
    u2 = sb.human([{"type": "image", "source": {"type": "base64", "data": "AA=="}},
                   {"type": "text", "text": "The USB input sheet is understood."}])
    assert ap.resolve_message(str(sb.transcript), u2, {})["text"] == "The USB input sheet is understood."
    for bad in (sb.meta("Sheet 02 charger: I have understood it."), sb.notification("sheet 02 understood")):
        with pytest.raises(ap.Refusal, match="not a message the user typed"):
            ap.resolve_message(str(sb.transcript), bad, {})
    assert ap.is_generic("Looks good, OK!") and ap.is_generic("yes - approved.")
    assert not ap.is_generic("RG-schematic ok")
    assert ap.names_sheet("the charge temp window is fine", S03) and ap.names_sheet("03_charge_temp_window", S03)
    assert ap.names_sheet("Charge temperature window: read", S03, "Charge temperature window")
    for text in ("sheets 1,3 are fine", "sheet 03 is fine", "3V3 rail", "version 1.03"):   # never a bare number
        assert not ap.names_sheet(text, S03), text


def test_safety_register_validator_and_generated_md(sb):
    doc = json.loads((sb.ddir / "07_approval" / "safety.json").read_text(encoding="utf-8"))
    assert ap.safety_problems(doc, D) == []
    md = ap.safety_md(doc)
    assert md.splitlines()[0] == ap.GENERATED_BANNER and "| first_power | S-05 | - | - |" in md
    bad = json.loads(json.dumps(doc))
    bad["items"][1]["status"] = "mitigated"                       # no evidence -> must stay open
    bad["items"][2]["blocks"] = "shipping"
    bad["items"][0]["by"] = "owner"                                # no decision / owner quote in the register
    bad["items"].append(dict(doc["items"][0]))                    # duplicate id
    probs = " | ".join(ap.safety_problems(bad, D))
    for needle in ("status mitigated without evidence", "blocks 'shipping'", "field 'by'", "duplicate id"):
        assert needle in probs, needle
    assert ap.safety_problems({"schema_id": "x", "items": []}, D)


def test_dry_run_writes_nothing_and_records_are_write_once(sb):
    p1 = sb.preview("20250923_decision_schematic_r1", "owner_decision")
    u = sb.human("Sheet 02 (charger): I have understood this sheet.")
    code, info, out, err = sb.decide("sheet_ack", u, "I have understood this sheet", p1, "--sheet", "02_charger", "--dry-run")
    assert code == 0 and info["status"] == "DRY_RUN" and sb.records() == [] and '"kind": "sheet_ack"' in out
    assert "review_page" not in info and not (sb.ddir / "08_review_gate" / "dashboard.html").exists()          # a dry run changes nothing
    code, info, out, err = sb.decide("sheet_ack", u, "I have understood this sheet", p1, "--sheet", "02_charger")
    assert code == 0, err
    assert info["review_page"] == "PASS" and (sb.ddir / "08_review_gate" / "dashboard.html").is_file()        # regenerated after the decision
    assert out.strip().splitlines()[-1].startswith("PCBRUN:") and "99_review_page" in out
    [f] = sb.records()
    rec = json.loads(f.read_text(encoding="utf-8"))
    assert re.match(r"^\d{8}_\d{6}_sheet_ack_02_charger\.json$", f.name)
    assert rec["record_id"] == ap.record_id_of(rec) and rec["scope"]["sheet"] == S02
    assert rec["response_ref"]["message_uuid"] == u and rec["artifact"]["purpose"] == "owner_decision"
    assert rec["scope"]["shown_png"]["path"] == "sheets/03_charger.png"
    assert rec["scope"]["batch"] == {"names": ["02_charger"], "total_records": 1}
    before = f.read_bytes()
    code, _, _, err = sb.decide("sheet_ack", u, "I have understood this sheet", p1, "--sheet", "02_charger")
    assert code == 0, err                                         # a second record, never a rewrite
    assert len(sb.records()) == 2 and f.read_bytes() == before


# ================================================================================================ N1.. N5
def test_n1_no_quote_generic_quote_or_unnamed_sheet_is_refused(sb):
    p1 = sb.preview("20250923_decision_schematic_r1", "owner_decision")
    u = sb.human("Looks good, ok! I have read this one fully.")
    for quote, needle in ((None, "no quote"), ("Looks good, ok!", "generic answer"), ("ok", "shorter"),
                          ("I have read this one fully", "does not name sheet 02_charger")):
        code, info, out, err = sb.decide("sheet_ack", u, quote, p1, "--sheet", "02_charger")
        assert code == 1 and info["status"] == "REFUSED" and needle in err, (quote, err)
    code, _, _, err = sb.decide("exception_accept", u, "I have read this one fully", p1, "--subject",
                                "g8_row:R14_usb_input_mA", "--bound", "<= 501.1 mA")
    assert code == 1 and "does not name g8_row R14_usb_input_mA" in err
    assert sb.records() == []


def test_n2_quote_must_be_literal(sb):
    p1 = sb.preview("20250923_decision_schematic_r1", "owner_decision")
    u = sb.human("Sheet 01 USB input:  understood,\nincluding the CC resistors.")
    for quote in ("Sheet 01 USB input:  understood,\nincluding the CC resistor!",        # one character changed
                  "Sheet 01 USB input: understood, including the CC resistors.",          # whitespace collapsed
                  "sheet 01 usb input:  understood,\nincluding the CC resistors."):       # case folded
        code, _, _, err = sb.decide("sheet_ack", u, quote, p1, "--sheet", "01_usb_input")
        assert code == 1 and "not a literal substring" in err, err
    code, _, _, err = sb.decide("sheet_ack", u, "Sheet 01 USB input:  understood,\nincluding the CC resistors.", p1,
                                "--sheet", "USB input")
    assert code == 0, err


def test_n3_response_ref_must_be_a_typed_user_message(sb, tmp_path):
    p1 = sb.preview("20250923_decision_schematic_r1", "owner_decision")
    q = "Sheet 02 charger: I have understood it."
    cases = [(str(uuidlib.uuid4()), "is not in"),
             (sb.assistant(q), "not a message the user typed"),
             (sb.tool_result(q), "tool result"),
             (sb.notification(q), "origin.kind 'task-notification'"),
             (sb.meta(q), "isMeta")]
    for u, needle in cases:
        code, _, _, err = sb.decide("sheet_ack", u, q, p1, "--sheet", "02_charger")
        assert code == 1 and needle in err, (needle, err)
    u = sb.human(q)
    outside = tmp_path / "elsewhere" / "copy.jsonl"
    outside.parent.mkdir()
    shutil.copyfile(sb.transcript, outside)
    code, _, _, err = sb.decide("sheet_ack", u, q, p1, "--sheet", "02_charger", transcript=outside)
    assert code == 1 and "not under the operator's transcript tree" in err
    code, _, _, err = sb.decide("sheet_ack", None, q, p1, "--sheet", "02_charger")
    assert code == 1 and "--response-ref" in err
    assert sb.records() == []


def test_n3b_a_message_relogged_after_compaction_counts_once(sb):
    """The agent host re-logs a message line after a context compaction: same uuid, message and timestamp, another
    envelope (cwd). One message. Two different messages under one uuid stay ambiguous (real case:
    the owner's D14b words were refused as 'occurs 2 times')."""
    p1 = sb.preview("20250923_decision_schematic_r1", "owner_decision")
    q = "Sheet 02 charger: I have understood it."
    u = sb.human(q)
    lines = sb.transcript.read_text(encoding="utf-8").splitlines()
    copy = json.loads(lines[-1])
    assert copy["uuid"] == u
    copy["cwd"] = "C:" + "\\fixture\\elsewhere"
    copy["parentUuid"] = str(uuidlib.uuid4())
    sb._append(copy)
    code, _, _, err = sb.decide("sheet_ack", u, q, p1, "--sheet", "02_charger")
    assert code == 0, err
    assert len(sb.records()) == 1
    u2 = sb.human("Sheet 03 charger temperature window: understood.")
    other = json.loads(sb.transcript.read_text(encoding="utf-8").splitlines()[-1])
    other["message"] = {"role": "user", "content": "Sheet 03 charger temperature window: NOT understood."}
    sb._append(other)
    code, _, _, err = sb.decide("sheet_ack", u2, "understood.", p1, "--sheet", "03_charge_temp_window")
    assert code == 1 and "occurs 2 times" in err and "different content" in err, err
    assert len(sb.records()) == 1


def test_n4_wrong_artifact_is_refused(sb):
    q = "Sheet 02 charger: I have understood it."
    u = sb.human(q)
    unsealed = sb.preview("20250923_decision_unsealed", "owner_decision", seal=False)
    code, _, _, err = sb.decide("sheet_ack", u, q, unsealed, "--sheet", "02_charger")
    assert code == 1 and "no seal" in err, err
    p1 = sb.preview("20250923_decision_schematic_r1", "owner_decision")
    code, _, _, err = sb.decide("sheet_ack", u, q, p1, "--sheet", "02_charger")
    assert code == 0, err
    good = json.loads(sb.records()[0].read_text(encoding="utf-8"))
    ctx = ap.Ctx(D)
    for field, value in (("seal_id", "0" * 64), ("bundle_id", "1" * 64), ("seal_record", "pcb/x.json")):
        rec = json.loads(json.dumps(good))
        rec["artifact"][field] = value
        rec["record_id"] = ap.record_id_of(rec)
        assert any("artifact.%s" % field in p for p in ap.validate(ctx, rec, ap.Prior())), field
    with open(p1 / "index.md", "a", encoding="utf-8") as f:     # the folder now differs from its seal
        f.write("edited after sealing\n")
    code, _, _, err = sb.decide("sheet_ack", u, q, p1, "--sheet", "02_charger")
    assert code == 1 and "preview verify" in err
    other = sb.pcb / "OtherBoard" / "reports" / "previews" / "20250923_decision_x"
    other.mkdir(parents=True)
    code, _, _, err = sb.decide("sheet_ack", u, q, other, "--sheet", "02_charger")
    assert code == 1 and "is not a preview folder of ApprovalBoard" in err
    code, info, out, err = sb.run("verify", "--design", D)
    assert code == 1 and "preview verify" in out                 # the earlier record is now invalid on read


def test_n5_purpose_must_allow_the_kind(sb):
    diag = sb.preview("20250923_diag_schematic_r1", "diagnostic")
    dec = sb.preview("20250923_decision_schematic_r1", "owner_decision")
    q = "Sheet 02 charger: I have understood it; R14_usb_input_mA accepted up to 501.1 mA."
    u = sb.human(q)
    code, _, _, err = sb.decide("sheet_ack", u, q, diag, "--sheet", "02_charger")
    assert code == 1 and "'diagnostic' cannot answer a sheet_ack" in err
    code, _, _, err = sb.decide("exception_accept", u, q, diag, "--subject", "g8_row:R14_usb_input_mA",
                                "--bound", "<= 501.1 mA")
    assert code == 1 and "cannot answer a exception_accept" in err
    code, _, _, err = sb.decide("withdrawal", u, q, diag, "--withdraws", "0" * 64)
    assert code == 1 and "cannot answer a withdrawal" in err
    code, _, _, err = sb.decide("stage_approval", u, q, dec, "--rg", "RG-schematic")
    assert code == 1 and "'owner_decision' cannot answer a stage_approval" in err
    code, _, _, err = sb.decide("fab_authorization", u, q, dec, "--package", "06_exports/RUN1", "--qty", "5",
                                "--vendor", "the fab", "--variant", "board_protector=false")
    assert code == 1 and "cannot answer a fab_authorization" in err
    assert sb.records() == []


# ================================================================================================ N6.. N16
def edit_json(p, fn):
    d = json.loads(p.read_text(encoding="utf-8"))
    fn(d)
    p.write_text(json.dumps(d, indent=1), encoding="utf-8")


def add_safety_item(sb, **kw):
    item = {"id": "S-20", "concern": "Charger thermal pad not stitched", "hazard": "charger overheats",
            "mitigation": "none yet", "evidence": [], "blocks": "fabrication", "test_owner": "designer",
            "acceptance_criteria": "4 vias under the pad in the layout", "status": "open"}
    item.update(kw)
    edit_json(sb.ddir / "07_approval" / "safety.json", lambda d: d["items"].append(item))


def new_g8_record(sb, stamp, fn):
    src = sorted((sb.ddir / "reports" / "gates").glob("*_G8"))[-1]
    dst = sb.ddir / "reports" / "gates" / ("%s_G8" % stamp)
    shutil.copytree(src, dst)
    edit_json(dst / "g8_budget_check.json", fn)


def make_package(sb, run_id="20250930_101500"):
    p = sb.ddir / "06_exports" / run_id / "manifest.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"run_id": run_id, "files": []}), encoding="utf-8")
    return "06_exports/" + run_id


@pytest.mark.parametrize("change, sheet, needle", [
    ("far_end_net", S01, "net USB_DP"),
    ("variant_supplier_pn", S01, "ref R1 (variant usb_22r: supplier_pn)"),
    ("limits_row", S02, "limit row thermal_charger_U2")])
def test_n6_stale_dependency_under_an_unchanged_sheet(sb, change, sheet, needle):
    p1 = sb.preview("20250923_decision_schematic_r1", "owner_decision")
    sb.ack_all(p1)
    assert set(sb.sheet_status().values()) == {"acknowledged"}
    sch_before = {p: sha(sb.ddir / p) for p in (ROOT, S01, S02, S03)}
    build = sb.ddir / "02_circuit" / "build"
    if change == "far_end_net":                        # U3 (sheet 03) moves USB_DP to another pin
        edit_json(build / "source_manifest.json", lambda d: d["U3"]["pins"].update({"3": None, "5": "USB_DP"}))
    elif change == "variant_supplier_pn":
        edit_json(build / "variants" / "usb_22r" / "source_manifest.json", lambda d: d["R1"].update(supplier_pn="C99999"))
    else:
        new_g8_record(sb, "20250923_130000", lambda d: [r.update(stated=102.0) for r in d["rows"]
                                                       if r["id"] == "thermal_charger_U2"])
    st = sb.sheet_status()
    if change == "limits_row":                         # the fingerprint reads the verify run's G8 evidence
        assert st[sheet] == "acknowledged"
    else:                                              # the verify run no longer matches the design
        assert st[sheet] == "unknown: no current verify run"
    sb.verify_run()
    st = sb.sheet_status()
    assert st[sheet].startswith("changed (dependency: ") and needle in st[sheet], st[sheet]
    assert {p: sha(sb.ddir / p) for p in sch_before} == sch_before                        # no.kicad_sch changed
    if change == "far_end_net":
        assert st[S03] == "acknowledged" and st[ROOT].startswith("changed (dependency: net USB_DP")
    code, info, out, err = sb.run("verify", "--design", D)
    assert code == 0 and "records: 4 valid, 0 invalid" in out                                # the acks stay valid


def remove_sheet_03(sb):
    (sb.ddir / S03).unlink()
    build = sb.ddir / "02_circuit" / "build"
    edit_json(build / "sch" / "sch_report.json",
              lambda d: d.update(sheets=[s for s in d["sheets"] if "03_" not in s["file"]]))
    for m in [build / "source_manifest.json"] + sorted((build / "variants").glob("*/source_manifest.json")):
        edit_json(m, lambda d: [d.pop(r) for r in ("U3", "R4", "TH1")])


def test_n7_removed_sheet_needs_a_removal_ack_before_rg_schematic(sb):
    p1 = sb.preview("20250923_decision_schematic_r1", "owner_decision")
    sb.ack_all(p1)
    remove_sheet_03(sb)
    sb.verify_run()
    st, _ = sb.status()
    rows = {s["path"]: s for s in st["sheets"]}
    assert rows[S03]["status"] == "removed"
    assert rows[S03]["removed_refs"] == ["R4", "TH1", "U3"] and rows[S03]["removed_nets"] == ["NTC"]
    assert rows[S01]["status"].startswith("changed (dependency: ")
    p2 = sb.preview("20250924_rg_schematic_r2", "stage_approval")
    u = sb.human("Root, USB input and Charger re-read after the window was dropped: I have understood them again.")
    code, _, _, err = sb.decide("sheet_ack", u, "I have understood them again", p2, "--sheet", "root", "--sheet",
                                "01_usb_input", "--sheet", "02_charger")
    assert code == 0, err
    u = sb.human("RG-schematic is approved from my side; proceed to placement.")
    q = "RG-schematic is approved from my side; proceed to placement."
    code, _, _, err = sb.decide("stage_approval", u, q, p2, "--rg", "RG-schematic")
    assert code == 1 and "sheet 03_charge_temp_window: removed" in err
    assert not list((sb.ddir / "reports").glob("*_review_RG-schematic.json"))
    u2 = sb.human("Sheet 03 (charge temp window) is gone: I acknowledge its removal.")
    code, _, _, err = sb.decide("sheet_ack", u2, "I acknowledge its removal", p1, "--removed", "--sheet",
                                "03_charge_temp_window")
    assert code == 1 and "no sheet" in err                            # p1 still shows sheet 03
    code, _, _, err = sb.decide("sheet_ack", u2, "I acknowledge its removal", p2, "--removed", "--sheet",
                                "Charge temperature window")        # its title, from the acknowledged preview
    assert code == 0, err
    rec = json.loads(sb.records()[-1].read_text(encoding="utf-8"))
    assert rec["scope"]["subject"] == "removed_sheet" and rec["scope"]["absent_in"] == rec["artifact"]["preview"]
    assert sb.sheet_status()[S03] == "removed (acknowledged)"
    code, info, out, err = sb.decide("stage_approval", u, q, p2, "--rg", "RG-schematic")
    assert code == 0, err + out
    rec = json.loads(sb.records()[-1].read_text(encoding="utf-8"))
    pr = rec["scope"]["pcbsys_review_record"]
    assert rec["kind"] == "stage_approval" and sha(sb.repo / pr["path"]) == pr["sha256"]
    assert json.loads((sb.repo / pr["path"]).read_text(encoding="utf-8"))["quote"] == q
    assert rec["scope"]["readiness_at_decision"]["sheets"] == "all acknowledged"


def test_n7_an_ack_never_transfers_to_a_renamed_sheet(sb):
    p1 = sb.preview("20250923_decision_schematic_r1", "owner_decision")
    sb.ack_all(p1)
    s04 = "02_circuit/sheets/04_temp_window.kicad_sch"
    (sb.ddir / S03).rename(sb.ddir / s04)                        # same bytes, new name
    edit_json(sb.ddir / "02_circuit" / "build" / "sch" / "sch_report.json",
              lambda d: [s.update(file="sheets/04_temp_window.kicad_sch") for s in d["sheets"] if "03_" in s["file"]])
    sb.verify_run()
    st = sb.sheet_status()
    assert st[s04] == "new" and st[S03] == "removed"


def test_n8_release_blockers(sb):
    add_safety_item(sb)                                          # S-20 blocks fabrication, open
    p1 = sb.preview("20250924_rg_prefab_r1", "stage_approval")
    sb.ack_all(p1)
    q = "RG-prefab approved: I have reviewed the pack and the sheets."
    u = sb.human(q)
    code, _, _, err = sb.decide("stage_approval", u, q, p1, "--rg", "RG-prefab")
    assert code == 1 and "S-20 blocks fabrication" in err
    edit_json(sb.ddir / "07_approval" / "safety.json", lambda d: d.update(items=[i for i in d["items"]
                                                                               if i["id"] != "S-20"]))
    p2 = sb.preview("20250924_rg_prefab_r2", "stage_approval")
    code, _, out, err = sb.decide("stage_approval", u, q, p2, "--rg", "RG-prefab")
    assert code == 0, err + out
    prefab = json.loads(sb.records()[-1].read_text(encoding="utf-8"))
    assert [x["path"] for x in prefab["scope"]["pack_items"]] == ["approval/" + n for n in sorted(
        ("limits.json", "limits.md", "rationale.md", "safety.json", "safety.md"))]
    pkg = make_package(sb)
    sb.override("review show RG-prefab", stdout=json.dumps({"id": "RG-prefab", "status": "PASS"}), exit=0)
    q2 = "Order 5 boards of this package at the fab, protector not fitted."
    u2 = sb.human(q2)
    fab = ("--package", pkg, "--qty", "5", "--vendor", "the fab", "--variant", "board_protector=false")
    code, _, out, err = sb.decide("fab_authorization", u2, q2, p1, *fab)
    assert code == 1 and "not the RG-prefab preview" in err
    code, _, out, err = sb.decide("fab_authorization", u2, q2, p2, *fab)
    assert code == 0, err + out                                  # first_power open (S-05): ordering allowed
    rec = json.loads(sb.records()[-1].read_text(encoding="utf-8"))
    assert rec["scope"]["open_first_power_items"] == ["S-05"] and rec["scope"]["prefab_stage_approval"] == \
        prefab["record_id"]
    st, run = sb.status()
    r = st["readiness"]
    assert r["first_power"]["state"] == "BLOCKED" and r["first_power"]["open"] == ["S-05"]
    assert r["intended_use"]["state"] == "BLOCKED" and r["fabrication"]["state"] == "READY (owner side)"
    assert "first_power: **BLOCKED**" in (run / "derived" / "readiness.md").read_text(encoding="utf-8")
    add_safety_item(sb)                                          # a fabrication blocker appears again
    code, _, _, err = sb.decide("fab_authorization", u2, q2, p2, *fab)
    assert code == 1 and "S-20 blocks fabrication" in err


def approvable(sb):
    out = {}
    for base in (sb.ddir / "07_approval", sb.ddir / "reports" / "previews", sb.ddir / "reports" / "seals"):
        for f in sorted(base.rglob("*")):
            if f.is_file():
                out[f.relative_to(sb.ddir).as_posix()] = sha(f)
    return out


def test_n9_records_and_status_change_no_approvable_hash(sb):
    p_dec = sb.preview("20250923_decision_schematic_r1", "owner_decision")
    p_rg = sb.preview("20250924_rg_prefab_r1", "stage_approval")
    before = approvable(sb)
    sb.ack_all(p_rg)                                                                    # sheet_ack x4
    q = "R14 USB input limit: accepted up to 501.1 mA."
    u = sb.human(q)
    code, _, _, err = sb.decide("exception_accept", u, q, p_dec, "--subject", "g8_row:R14_usb_input_mA",
                                "--bound", "<= 501.1 mA")
    assert code == 0, err
    exc_id = json.loads(sb.records()[-1].read_text(encoding="utf-8"))["record_id"]
    q = "RG-prefab approved: I have reviewed the pack and the sheets."
    code, _, out, err = sb.decide("stage_approval", sb.human(q), q, p_rg, "--rg", "RG-prefab")
    assert code == 0, err + out
    sb.override("review show RG-prefab", stdout=json.dumps({"id": "RG-prefab", "status": "PASS"}), exit=0)
    q = "Order 5 boards of this package at the fab, protector not fitted."
    code, _, out, err = sb.decide("fab_authorization", sb.human(q), q, p_rg, "--package", make_package(sb), "--qty",
                                  "5", "--vendor", "the fab", "--variant", "board_protector=false")
    assert code == 0, err + out
    q = "I withdraw the R14 exception: the limiter comes back."
    code, _, _, err = sb.decide("withdrawal", sb.human(q), q, None, "--withdraws", exc_id)
    assert code == 0, err
    assert sorted({json.loads(f.read_text(encoding="utf-8"))["kind"] for f in sb.records()}) == sorted(ap.KINDS)
    st1, run1 = sb.status()
    st2, run2 = sb.status()
    assert approvable(sb) == before                                                     # every hash identical
    for f in (p_dec, p_rg):
        assert pcbsys_cli.main(["preview", "verify", str(f), "--design", D]) == 0
    for name in ("status.json", "sheets.md", "exceptions.md", "readiness.md"):
        assert list(sb.ddir.rglob(name)) == [], name                                   # never in the design tree
        assert (run1 / "derived" / name).is_file() and (run2 / "derived" / name).is_file()
    assert sorted(p.relative_to(run1).as_posix() for p in run1.rglob("*") if p.is_file()) == sorted(
        "derived/" + n for n in ("status.json", "sheets.md", "exceptions.md", "readiness.md"))
    assert st1["records"]["invalid"] == [] and exc_id in st1["records"]["withdrawn"]


def test_n10_batch_answer_one_record_per_named_sheet(sb):
    p1 = sb.preview("20250923_decision_schematic_r1", "owner_decision")
    q = "USB input (01_usb_input) and Charge temperature window (03_charge_temp_window) are understood."
    u = sb.human(q)
    code, info, _, err = sb.decide("sheet_ack", u, q, p1, "--sheet", "01_usb_input", "--sheet",
                                   "charge temperature window")
    assert code == 0, err
    recs = [json.loads(f.read_text(encoding="utf-8")) for f in sb.records()]
    assert len(recs) == 2 and recs[0]["response_ref"] == recs[1]["response_ref"]
    assert recs[0]["response_evidence"] == recs[1]["response_evidence"]
    assert {r["scope"]["sheet"] for r in recs} == {S01, S03}
    assert all(r["scope"]["batch"] == {"names": ["01_usb_input", "03_charge_temp_window"], "total_records": 2}
               for r in recs)
    code, _, _, err = sb.decide("sheet_ack", u, q, p1, "--sheet", "02_charger")
    assert code == 1 and "does not name sheet 02_charger" in err
    code, _, _, err = sb.decide("sheet_ack", u, q, p1, "--sheet", "01_usb_input", "--sheet", "Charger")
    assert code == 1 and len(sb.records()) == 2                                          # the batch is all or nothing
    code, _, _, err = sb.decide("sheet_ack", u, q, p1, "--sheet", "05_nav")
    assert code == 1 and "names no sheet" in err and "Charger (02_charger)" in err
    for bare in ("01", "3"):                                                           # page != file numbers
        code, _, _, err = sb.decide("sheet_ack", u, q, p1, "--sheet", bare)
        assert code == 1 and "a bare number is refused" in err and "USB input (01_usb_input)" in err
    assert len(sb.records()) == 2


def test_n11_withdrawal_and_supersession(sb):
    p1 = sb.preview("20250923_decision_schematic_r1", "owner_decision")
    q = "Sheet 02 charger: I have understood it."
    code, _, _, err = sb.decide("sheet_ack", sb.human(q), q, p1, "--sheet", "02_charger")
    assert code == 0, err
    ack = json.loads(sb.records()[-1].read_text(encoding="utf-8"))
    assert sb.sheet_status()[S02] == "acknowledged"
    q = "I withdraw my acknowledgement of sheet 02, I misread the charger."
    u = sb.human(q)
    code, _, _, err = sb.decide("withdrawal", u, q, p1, "--withdraws", ack["record_id"])
    assert code == 0, err
    assert sb.sheet_status()[S02] == "new"
    code, _, _, err = sb.decide("withdrawal", u, q, p1, "--withdraws", ack["record_id"])
    assert code == 1 and "already withdrawn" in err
    q = "R14 USB input limit: accepted up to 501.1 mA."
    code, _, _, err = sb.decide("exception_accept", sb.human(q), q, p1, "--subject", "g8_row:R14_usb_input_mA",
                                "--bound", "<= 501.1 mA")
    assert code == 0, err
    e1 = json.loads(sb.records()[-1].read_text(encoding="utf-8"))["record_id"]
    q = "R14 USB input limit: accepted up to 501.2 mA instead."
    u = sb.human(q)
    code, _, _, err = sb.decide("exception_accept", u, q, p1, "--subject", "g8_row:R14_usb_input_mA",
                                "--bound", "<= 501.2 mA", "--supersedes", "f" * 64)
    assert code == 1 and "no earlier valid record" in err
    code, _, _, err = sb.decide("exception_accept", u, q, p1, "--subject", "g8_row:R14_usb_input_mA",
                                "--bound", "<= 501.2 mA", "--supersedes", ack["record_id"])
    assert code == 1 and "withdrawn" in err
    code, _, _, err = sb.decide("exception_accept", u, q, p1, "--subject", "g8_row:R14_usb_input_mA",
                                "--bound", "<= 501.2 mA", "--supersedes", e1)
    assert code == 0, err
    e2 = json.loads(sb.records()[-1].read_text(encoding="utf-8"))["record_id"]
    st, _ = sb.status()
    assert [x["record_id"] for x in st["exceptions"]] == [e2] and st["records"]["superseded"] == [e1]
    code, _, _, err = sb.decide("exception_accept", u, q, p1, "--subject", "g8_row:R14_usb_input_mA",
                                "--bound", "<= 501.2 mA", "--supersedes", e1)
    assert code == 1 and "already superseded" in err


def test_n12_an_exception_never_changes_a_gate(sb):
    calls = (("gate", "show", "G8", "--design", D), ("status", D))
    p1 = sb.preview("20250923_decision_schematic_r1", "owner_decision")
    before = [ap.pcbsys_call(*c) for c in calls]                 # the real pcbsys, after the preview exists
    assert "gates / reviews:" in before[1][1]
    q = "R14 (USB input limit): accepted up to 501.1 mA until the vendor states ILIM."
    code, _, _, err = sb.decide("exception_accept", sb.human(q), q, p1, "--subject", "g8_row:R14_usb_input_mA",
                                "--bound", "<= 501.1 mA", "--until", "the vendor's ILIM figure")
    assert code == 0, err
    rec = json.loads(sb.records()[-1].read_text(encoding="utf-8"))
    assert rec["scope"]["subject"]["evidence"]["path"].endswith("20250923_120000_G8/g8_budget_check.json")
    assert rec["scope"]["does_not_change"] == ["G8 status", "row status", "pcbsys status"]
    after = [ap.pcbsys_call(*c) for c in calls]
    assert after == before                                                              # byte-identical, same exit
    st, run = sb.status()
    [x] = st["exceptions"]
    assert x["state"] == "in force"
    g8 = st["readiness"]["rgs"]["RG-schematic"]["technical"]["prerequisites"]["G8"]
    assert g8["status"] != "PASS" and any("accepted exception %s" % rec["record_id"][:12] in a
                                         for a in g8["annotations"])
    assert rec["record_id"][:12] in (run / "derived" / "exceptions.md").read_text(encoding="utf-8")
    new_g8_record(sb, "20250923_140000", lambda d: [r.update(stated=501.5) for r in d["rows"]
                                                   if r["id"] == "R14_usb_input_mA"])
    st, _ = sb.status()
    assert st["exceptions"][0]["state"] == "stale"                                      # the item moved under it


def test_n13_hand_written_or_misplaced_records_count_for_nothing(sb):
    p1 = sb.preview("20250923_decision_schematic_r1", "owner_decision")
    diag = sb.preview("20250923_diag_schematic_r1", "diagnostic")
    q = "Sheet 02 charger: I have understood it."
    code, _, _, err = sb.decide("sheet_ack", sb.human(q), q, p1, "--sheet", "02_charger")
    assert code == 0, err
    [f] = sb.records()
    rec = json.loads(f.read_text(encoding="utf-8"))
    forged = dict(rec, quote="Sheet 02 charger: I have understood it")                  # edited, record_id kept
    (f.parent / f.name.replace("sheet_ack", "sheet_ack").replace(f.name[:15], "20250101_000000")).write_text(
        json.dumps(forged), encoding="utf-8")
    code, _, out, _ = sb.run("verify", "--design", D)
    assert code == 1 and "record_id mismatch" in out
    careful = dict(rec, quote="I have understood sheet 02 fully.")                     # record_id recomputed
    careful["record_id"] = ap.record_id_of(careful)
    assert any("not a literal substring" in p for p in ap.validate(ap.Ctx(D), careful, ap.Prior()))
    malformed = dict(rec, scope={"subject": "sheet", "sheet": S02, "sch_sha256": 1, "dep_fingerprint": [],
                                 "shown_png": "x", "batch": 7})
    malformed["record_id"] = ap.record_id_of(malformed)
    assert ap.validate(ap.Ctx(D), malformed, ap.Prior())                                # invalid, never a crash
    shutil.move(str(f), str(sb.ddir / "07_approval" / f.name))                         # misplaced
    shutil.copyfile(sb.ddir / "07_approval" / f.name, diag / f.name)
    code, _, out, _ = sb.run("verify", "--design", D)
    assert code == 1 and out.count("misplaced") == 2
    st, _ = sb.status()
    assert {s["path"]: s["status"] for s in st["sheets"]}[S02] == "new"
    assert any("sheet 02_charger: new" in r for r in st["readiness"]["rgs"]["RG-schematic"]["owner_reasons"])


def test_n14_rerender_with_new_png_bytes_keeps_the_ack(sb):
    p1 = sb.preview("20250923_decision_schematic_r1", "owner_decision")
    sb.ack_all(p1)
    p2 = sb.preview("20250924_decision_schematic_r1b", "owner_decision", png_salt="-rerendered")
    i1, i2 = [json.loads((p / "evidence" / "sheet_identity.json").read_text(encoding="utf-8"))["sheets"]
              for p in (p1, p2)]
    for a, b in zip(i1, i2):
        assert (a["sch_sha256"], a["dep_fingerprint"]) == (b["sch_sha256"], b["dep_fingerprint"])
        assert a["png_sha256"] != b["png_sha256"]
    assert set(sb.sheet_status().values()) == {"acknowledged"}
    ident2 = json.loads((p2 / "evidence" / "sheet_identity.json").read_text(encoding="utf-8"))
    assert {v[0] for v in ap.render_sheet_status(D, ident2).values()} == {"acknowledged"}


def test_n15_g8_waivers_entry_without_exception_is_a_pack_defect(sb):
    (sb.ddir / "04_checks" / "g8_waivers.json").write_text(json.dumps({
        "schema_id": "echoes.pcb.g8_waivers", "schema_version": "1.0.0", "design_id": D,
        "waivers": [{"row": "R14_usb_input_mA", "by": "owner", "quote": "fixture"}]}), encoding="utf-8")
    p1 = sb.preview("20250924_rg_prefab_r1", "stage_approval")
    sb.ack_all(p1)
    st, run = sb.status()
    assert st["pack_defects"] and "waives R14_usb_input_mA" in st["pack_defects"][0]
    assert "pack defect" in (run / "derived" / "readiness.md").read_text(encoding="utf-8")
    q = "RG-prefab approved: I have reviewed the pack and the sheets."
    code, _, _, err = sb.decide("stage_approval", sb.human(q), q, p1, "--rg", "RG-prefab")
    assert code == 1 and "pack defect" in err
    q = "R14 USB input limit: accepted up to 501.1 mA."
    code, _, _, err = sb.decide("exception_accept", sb.human(q), q, p1, "--subject", "g8_row:R14_usb_input_mA",
                                "--bound", "<= 501.1 mA")
    assert code == 0, err
    st, _ = sb.status()
    assert st["pack_defects"] == []


def test_n16_stage_approval_mirrors_a_pcbsys_refusal_or_stale(sb):
    p1 = sb.preview("20250924_rg_schematic_r1", "stage_approval")
    sb.ack_all(p1)
    q = "RG-schematic is approved from my side; proceed to placement."
    u = sb.human(q)
    sb.override("review record RG-schematic", stderr="REVIEW REFUSED: fixture refusal\n", exit=1)
    n = len(sb.records())
    code, info, _, err = sb.decide("stage_approval", u, q, p1, "--rg", "RG-schematic")
    assert code == 1 and "fixture refusal" in err and len(sb.records()) == n
    (sb.repo / "fake_pcbsys_approvals.json").unlink()
    with open(sb.ddir / "00_intent" / "design_intent.md", "a", encoding="utf-8") as f:
        f.write("edited after the preview\n")                                         # a declared source moved
    code, info, _, err = sb.decide("stage_approval", u, q, p1, "--rg", "RG-schematic")
    assert code == 4 and info["status"] == "STALE" and "STALE at birth" in err
    assert len(sb.records()) == n and not list((sb.ddir / "reports").glob("*_review_RG-schematic.json"))
    code, info, _, err = sb.decide("stage_approval", u, q, p1, "--rg", "RG-schematic", "--dry-run")
    assert code == 4 and len(sb.records()) == n                                          # dry run: same exit


# ================================================================================================ render hooks
def test_render_hooks_identity_bytes_sheet_status_and_index_sections(sb):
    p1 = sb.preview("20250923_decision_schematic_r1", "owner_decision")
    q = "Sheet 01 USB input: I have understood it."
    code, _, _, err = sb.decide("sheet_ack", sb.human(q), q, p1, "--sheet", "01_usb_input")
    assert code == 0, err
    vr = sb.latest_run()
    pages = [{"file": p, "png": "sheets/%02d.png" % i} for i, p in enumerate(ap.sheet_paths(sb.ddir), 1)]
    outputs = {pg["png"]: "%064d" % i for i, pg in enumerate(pages)}
    ident = json.loads(ap.sheet_identity_bytes(sb.ddir, vr, pages, outputs))
    assert [(s["png"], s["png_sha256"]) for s in ident["sheets"]] == [(pg["png"], outputs[pg["png"]]) for pg in pages]
    rs = ap.render_sheet_status(D, ident)
    assert rs[S01][0] == "acknowledged" and rs[S02][0] == "new" and rs[ROOT][0] == "new"
    st = ap.derive_status(D, technical=False, verify_run=vr)
    docs = ap.preview_docs(ap.Ctx(D), p1)
    md = ap.review_index_sections(st, docs, "owner_decision")
    assert md.count("derived at render time, not approvable content") == 4
    qs = [line for line in md.splitlines() if line.startswith("Q")]
    assert any("sheet Charger (02_charger) (new)" in x and "-> sheet_ack --sheet 02_charger" in x
               and "against this preview" in x for x in qs)
    assert "- Root (ApprovalBoard): new" in md and "- USB input (01_usb_input): unchanged" in md
    assert any("G8 row R14_usb_input_mA" in x and "-> exception_accept, scope g8_row:R14_usb_input_mA" in x for x in qs)
    assert not any("01_usb_input" in x for x in qs)                                    # acknowledged: not asked
    assert "a diagnostic preview answers nothing" in ap.review_index_sections(st, docs, "diagnostic")
    md_rg = ap.review_index_sections(st, docs, "stage_approval")
    assert "RG-schematic decision -> stage_approval" in md_rg and "owner side NOT READY" in md_rg
    code, info, _, err = sb.run("status", "--design", D, "--preview", p1)
    assert code == 0, err
    doc = json.loads((pathlib.Path(info["run_dir"]) / "derived" / "status.json").read_text(encoding="utf-8"))
    assert doc["preview"]["purpose"] == "owner_decision" and doc["preview"]["questions"][0].startswith("Q1: ")
    assert "## Questions" in doc["index_sections"]


# ================================================================================================ more rules
def test_finding_group_and_safety_item_exceptions_complete_the_owner_column(sb):
    (sb.ddir / "reports" / "20250923_150000_agent_review_RG-schematic.json").write_text(json.dumps({
        "kind": "agent_review_report", "review": "RG-schematic", "findings": [
            {"id": "F1", "severity": "must", "group": "usb_esd", "resolved": False, "text": "no ESD part on USB_DP"},
            {"id": "F2", "severity": "should", "group": "silk", "resolved": False, "text": "silk overlaps"}]}),
        encoding="utf-8")
    add_safety_item(sb)                                                               # S-20 blocks fabrication
    p1 = sb.preview("20250924_rg_prefab_r1", "stage_approval")
    sb.ack_all(p1)
    st, _ = sb.status()
    assert st["readiness"]["rgs"]["RG-schematic"]["owner_reasons"] == [
        "open must finding F1 (group usb_esd) without an exception"]
    assert any("S-20" in r for r in st["readiness"]["rgs"]["RG-prefab"]["owner_reasons"])
    q = "Finding group usb_esd: accepted, the ESD part comes with the next revision."
    code, _, _, err = sb.decide("exception_accept", sb.human(q), q, p1, "--subject", "finding_group:20250923_150000:usb_esd",
                                "--bound", "no USB ESD part in r1; bench handling with a wrist strap")
    assert code == 0, err
    q = "S-20 thermal pad: accepted for the prototype with a bench temperature check."
    code, _, _, err = sb.decide("exception_accept", sb.human(q), q, p1, "--subject", "safety_item:S-20",
                                "--bound", "U2 case <= 85 C on the bench at 330 mA")
    assert code == 0, err
    st, _ = sb.status()
    assert st["readiness"]["rgs"]["RG-schematic"]["owner"] == "READY"
    assert st["readiness"]["rgs"]["RG-prefab"]["owner"] == "READY"
    assert st["safety"]["classes"]["fabrication"] == {"open": [], "accepted_exception": ["S-20"],
                                                      "pending_physical": ["S-01"]}
    assert {x["state"] for x in st["exceptions"]} == {"in force"}


def test_decide_refuses_while_the_runner_lock_is_held(sb):
    import os
    p1 = sb.preview("20250923_decision_schematic_r1", "owner_decision")
    lock = sb.pcb / "system" / "flow_runs" / "pcbrun" / D / ".active"
    lock.mkdir(parents=True)
    (lock / "owner.json").write_text(json.dumps({"pid": os.getpid(), "argv": ["verify"]}), encoding="utf-8")
    q = "Sheet 02 charger: I have understood it."
    u = sb.human(q)
    code, info, _, err = sb.decide("sheet_ack", u, q, p1, "--sheet", "02_charger")
    assert code == 3 and info["status"] == "LOCKED" and sb.records() == []
    code, info, _, err = sb.decide("sheet_ack", u, q, p1, "--sheet", "02_charger", "--dry-run")
    assert code == 0 and info["status"] == "DRY_RUN"                                  # read-only: no lock taken


def test_a_queued_prompt_counts_as_his_own_message_without_its_pasted_blocks(sb):
    """Messages typed while a task runs are queued-command attachment lines: accepted like a user message, minus any
    <pasted_content> block (he did not write it); queued task notifications, peer and meta prompts never count."""
    p1 = sb.preview("20250923_decision_schematic_r1", "owner_decision")
    q = "Sheet 02 charger: I have understood it."
    u = sb.queued("<pasted_content id=\"0402\">\nSheet 01 USB input: I have understood it.\n</pasted_content>\n" + q)
    code, _, _, err = sb.decide("sheet_ack", u, q, p1, "--sheet", "02_charger")
    assert code == 0, err
    rec = json.loads(sb.records()[-1].read_text(encoding="utf-8"))
    assert rec["response_evidence"]["text"].endswith(q) and "<pasted_content" in rec["response_evidence"]["text"]
    assert rec["response_evidence"]["line_sha256"] == hashlib.sha256(
        next(ln for ln in sb.transcript.read_bytes().split(b"\n") if u.encode() in ln)).hexdigest()
    code, _, _, err = sb.decide("sheet_ack", u, "Sheet 01 USB input: I have understood it.", p1, "--sheet",
                                "01_usb_input")                              # only inside the pasted block
    assert code == 1 and "did not type" in err
    for other, needle in ((sb.queued(q, mode="task-notification"), "a queued 'task-notification'"),
                          (sb.queued(q, kind="peer"), "queued command origin.kind 'peer'"),
                          (sb.queued(q, meta=True), "isMeta")):
        code, _, _, err = sb.decide("sheet_ack", other, q, p1, "--sheet", "02_charger")
        assert code == 1 and needle in err, err
    code, _, out, _ = sb.run("verify", "--design", D)
    assert code == 0 and "records: 1 valid, 0 invalid" in out                # re-verified on read


# ================================================================================================ response_evidence
def ack_02(sb, text="Sheet 02 charger: I have understood it.\r\nThe ISET resistor is clear."):
    p1 = sb.preview("20250923_decision_schematic_r1", "owner_decision")
    u = sb.human(text)
    code, _, _, err = sb.decide("sheet_ack", u, "Sheet 02 charger: I have understood it.", p1, "--sheet", "02_charger")
    assert code == 0, err
    [f] = sb.records()
    return p1, u, f, json.loads(f.read_text(encoding="utf-8"))


def raw_line(sb, uuid):
    return next(ln for ln in sb.transcript.read_bytes().split(b"\n") if uuid.encode() in ln and b'"uuid"' in ln)


def test_response_evidence_snapshot_is_written(sb):
    _, u, _, rec = ack_02(sb)
    ev = rec["response_evidence"]
    assert sorted(ev) == sorted(ap.EVIDENCE_KEYS)
    assert ev["text"] == "Sheet 02 charger: I have understood it.\r\nThe ISET resistor is clear."      # unchanged
    assert ev["line_sha256"] == hashlib.sha256(raw_line(sb, u).rstrip(b"\r")).hexdigest()
    assert (ev["transcript"], ev["message_uuid"], ev["timestamp"]) == (
        rec["response_ref"]["transcript"], u, rec["response_ref"]["message_time"])
    assert rec["response_ref"]["message_sha256"] == util.sha256_bytes(ev["text"].replace("\r\n", "\n").encode())


def test_tampered_snapshot_against_a_present_transcript_is_refused(sb):
    _, u, f, rec = ack_02(sb)
    forged = json.loads(json.dumps(rec))                     # a consistent forgery: only the transcript disagrees
    forged["response_evidence"]["text"] = "Sheet 02 charger: I have understood it. And sheet 01 too."
    forged["response_ref"]["message_sha256"] = util.sha256_bytes(forged["response_evidence"]["text"].encode())
    forged["record_id"] = ap.record_id_of(forged)
    probs = ap.validate(ap.Ctx(D), forged, ap.Prior())
    assert any("message text differs from the write-time snapshot" in p for p in probs), probs
    f.write_text(json.dumps(forged), encoding="utf-8")        # the same forgery on disk: invalid on read
    code, _, out, _ = sb.run("verify", "--design", D)
    assert code == 1 and "differs from the write-time snapshot" in out
    assert sb.sheet_status()[S02] == "new"
    forged2 = json.loads(json.dumps(rec))                    # a line sha that is not the transcript line's
    forged2["response_evidence"]["line_sha256"] = "0" * 64
    forged2["record_id"] = ap.record_id_of(forged2)
    assert any("line sha256" in p for p in ap.validate(ap.Ctx(D), forged2, ap.Prior()))


def test_transcript_deleted_the_record_stands_on_its_snapshot_with_a_note(sb):
    p1, u, f, rec = ack_02(sb)
    day = rec["recorded_at"][:10]
    lines = sb.transcript.read_bytes().split(b"\n")           # first the line alone disappears
    sb.transcript.write_bytes(b"\n".join(ln for ln in lines if u.encode() not in ln))
    code, _, out, _ = sb.run("verify", "--design", D)
    assert code == 0 and "transcript unavailable - verified at write %s" % day in out
    sb.transcript.unlink()                                   # then the whole transcript
    code, _, out, _ = sb.run("verify", "--design", D)
    assert code == 0 and "transcript unavailable - verified at write %s" % day in out and "no longer exists" in out
    st, run = sb.status()
    row = {s["path"]: s for s in st["sheets"]}[S02]
    assert row["status"] == "acknowledged" and "transcript unavailable - verified at write" in row["detail"]
    assert st["records"]["notes"][0]["record_id"] == rec["record_id"]
    assert "transcript unavailable" in (run / "derived" / "sheets.md").read_text(encoding="utf-8")
    code, _, _, err = sb.decide("sheet_ack", u, "Sheet 02 charger: I have understood it.", p1, "--sheet",
                                "02_charger")                 # a NEW record needs the live message
    assert code == 1 and "no longer exists" in err


def test_a_record_without_the_snapshot_is_refused(sb):
    _, _, f, rec = ack_02(sb)
    bare = {k: v for k, v in rec.items() if k != "response_evidence"}
    bare["record_id"] = ap.record_id_of(bare)
    for write in (True, False):
        assert ap.validate(ap.Ctx(D), bare, ap.Prior(), write=write) == ["missing field(s) ['response_evidence']"]
    f.write_text(json.dumps(bare), encoding="utf-8")
    code, _, out, _ = sb.run("verify", "--design", D)
    assert code == 1 and "missing field(s) ['response_evidence']" in out
