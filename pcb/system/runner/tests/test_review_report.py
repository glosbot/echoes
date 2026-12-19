"""review_report.py (the owner's catch-up page <D>/08_review_gate/dashboard.html) on fixtures only: an empty design, and the
approvals sandbox (tests/test_approvals.py `sb`: a synthetic verify run, a preview sealed by the real pcbsys with its
native/ copy and bundle.json pages, owner records). The page must be ONE self-contained file (images as data: URIs,
inline scripts only - the sheet data and the zoom viewer - no external runtime assets) and must
never claim an approval: it never contains the word `approved`."""

import base64
import hashlib
import json
import pathlib
import re
import sys

RUNNER = pathlib.Path(__file__).resolve().parents[1]
for _p in (str(RUNNER.parent), str(RUNNER), str(RUNNER / "tests")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import review_report as rr  # noqa: E402
from test_approvals import D, S01, S02, S03, ROOT, sb  # noqa: E402,F401  (the approvals sandbox fixture)

def generate(design, capsys):
    capsys.readouterr()
    assert rr.main(["--design", design]) == 0
    out = capsys.readouterr().out
    m = re.search(r"^REVIEW_OK (.+?) \(\d+ KB\)$", out, re.M)
    assert m, out
    page = pathlib.Path(m.group(1))
    assert page.name == "dashboard.html" and not page.with_suffix(".tmp").exists()
    return page, page.read_text(encoding="utf-8")


def assert_self_contained(html, viewer=False):
    assert html.startswith("<!doctype html>") and html.rstrip().endswith("</html>")
    urls = re.findall(r"https?://[^\s\"'<>)]+", html)
    for u in urls:                                                   # only links to the fab pages (parts, fees)
        if u == "http://www.w3.org/2000/svg":
            continue  # SVG namespace used by createElementNS, not a network resource.
        assert u.startswith("https://fab.example/") and ('<a href="%s"' % u) in html, u
    assert re.findall(r"<link\b[^>]*>", html) == []                  # no external font/CSS dependency
    scripts = re.findall(r"<script\b([^>]*)>", html)
    assert all("src" not in s for s in scripts)                            # inline only
    assert (' type="application/json" id=sheet-data' in scripts) == viewer
    assert scripts[-1] == "" and "echoes.dashboard.tab.v1." in html         # the tabs script, always last
    assert "<iframe" not in html.lower() and "url(" not in html and "import(" not in html
    for v in re.findall(r"\bsrc\s*=\s*\"([^\"]*)\"", html):
        assert v.startswith("data:image/"), v[:40]                          # every image embedded
    assert "approved" not in html.lower()                                   # never claims an approval
    assert len(html.encode("utf-8")) < 10 * 1024 * 1024


def sheet_data(html):
    m = re.search(r'<script type="application/json" id=sheet-data>(.*?)</script>', html, re.S)
    return json.loads(m.group(1).replace("<\\/", "</"))


def figures(html):
    return re.findall(r'<figure class=sheet data-sheet="(\d+)" data-file="([^"]*)"[^>]*>(.*?)</figure>', html, re.S)


def test_empty_design_gives_a_complete_page(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    (repo / "pcb" / "EmptyBoard").mkdir(parents=True)
    monkeypatch.setenv("ECHOES_REPO_ROOT", str(repo))
    page, html = generate("EmptyBoard", capsys)
    assert page == (repo / "pcb" / "EmptyBoard" / "08_review_gate" / "dashboard.html").resolve()
    assert sorted(p.name for p in page.parent.iterdir()) == ["dashboard.html"]  # one file, nothing else written
    assert_self_contained(html)
    for text in ("EmptyBoard", "No agent review yet.", "No checkpoint run yet.", "your recorded answers <b>0</b>"):
        assert text in html, text
    assert "id=limits" not in html and "id=sheets" not in html and "id=workflow" not in html
    assert "id=vw" not in html                                               # no sheets, no viewer
    assert "No build BOM yet" in html and "No placement report yet" in html  # the two new tabs say why they are empty


def with_catch_up_data(s):
    """The inputs the page reads, on top of the approvals sandbox: a change manifest, review findings, owner
    questions, revision notes, a cost estimate, and gate results + title revision in the verify run."""
    rep = s.ddir / "reports"
    (s.ddir / "00_intent" / "change_manifest_r1_0.json").write_text(json.dumps({
        "revision": "r1.0", "changes": [{"what": "USB input sheet: CC resistors 5.1k"}, {"what": "Charger ISET 1k"}]}),
        encoding="utf-8")
    (rep / "20250923_150000_review_r1_0_findings.json").write_text(json.dumps({"status": "done", "groups": [
        {"severity": "major", "safety_critical": True}, {"severity": "major"}, {"severity": "minor"}]}),
        encoding="utf-8")
    (rep / "owner_questions.json").write_text(json.dumps({"questions": [
        {"id": "D28", "title": "Charge temperature window", "kind": "decision", "blocks": "RG-schematic",
         "question": "Keep the 0-45 C window <for now>?", "numbers": "0..45 C",
         "options": [{"text": "a) keep it", "recommended": True}, {"text": "b) widen it"}]}]}), encoding="utf-8")
    (rep / "revision_notes.json").write_text(json.dumps({"revisions": {"r1.0": ["First fixture revision."]}}),
                                             encoding="utf-8")
    (rep / "20250923_cost_estimate_r1_0.md").write_text(
        "| Item | 2 boards | 5 boards |\n| --- | --- | --- |\n| **Total** | ~$120-150 | ~$200-260 |\n", encoding="utf-8")
    vr = s.latest_run()
    s40 = json.loads((vr / "stages" / "40_schematic.json").read_text(encoding="utf-8"))
    s40["facts"]["title_revision"] = "r1.0"
    (vr / "stages" / "40_schematic.json").write_text(json.dumps(s40), encoding="utf-8")
    (vr / "stages" / "60_gates.json").write_text(json.dumps({"stage": "60_gates", "status": "FAIL", "facts": {
        "gates": [{"gate": "G1", "status": "PASS"}, {"gate": "G3", "status": "PASS"}, {"gate": "G8", "status": "FAIL"}]}}),
        encoding="utf-8")


ANNOTATIONS = {"schema": "echoes.pcb.annotations/1", "sheets": {
    "ApprovalBoard": {"title": "Root", "purpose": "How the four blocks connect."},
    "01_usb_input": {"title": "USB input", "purpose": "USB-C power in and the CC pull-downs.",
                     "parts": {"J1": {"what": "USB-C receptacle", "why": "the only power and data input"}},
                     "groups": [{"refs": ["R1", "C1"], "what": "CC pull-down and bulk cap", "why": "5 V advertised"}]},
    "02_charger": {"purpose": "Charges the cell at 330 mA.",
                   "parts": {"U2": {"what": "BQ25185 charger", "why": "linear charger with power path"}}}}}


def test_fixture_verify_run_and_preview(sb, capsys):
    with_catch_up_data(sb)
    prev = sb.preview("20250923_decision_schematic_r1_0", "owner_decision")
    page, html = generate(D, capsys)
    assert page == (sb.ddir / "08_review_gate" / "dashboard.html").resolve()
    assert_self_contained(html, viewer=True)
    for sec in ("id=decide", "id=progress", "id=limits", "id=safety", "id=changes", "id=sheets", "id=board"):
        assert sec in html, sec
    assert "ApprovalBoard &middot; schematic r1.0" in html
    assert "Keep the 0-45 C window &lt;for now&gt;?" in html                      # owner text is escaped
    assert "R14 usb input mA" in html                                            # the limit-margin chart
    assert "First fixture revision." in html                                     # plain notes win over the manifest
    assert '<span class="pill bad">G8 <b>FAIL</b></span>' in html and "$120-150" in html
    pngs = sorted((prev / "sheets").glob("*.png"))
    assert len(pngs) == 4 and html.count('src="data:image/') == len(pngs)        # every sheet once, embedded
    assert "S-05" in html                                                         # an open first-power blocker


def test_zoomable_sheets_markers_per_part_and_annotation_cards(sb, capsys):
    (sb.ddir / "08_review_gate").mkdir()
    (sb.ddir / "08_review_gate" / "annotations.json").write_text(json.dumps(ANNOTATIONS), encoding="utf-8")
    s02 = sb.ddir / S02                                  # C2 not fitted on the charger sheet
    s02.write_text(s02.read_text(encoding="utf-8").replace(
        '(property "Footprint" "Capacitor_SMD:C_0603_1608Metric"\n\t\t\t(at 90 59 0)\n\t\t)\n\t\t(dnp no)',
        '(property "Footprint" "Capacitor_SMD:C_0603_1608Metric"\n\t\t\t(at 90 59 0)\n\t\t)\n\t\t(dnp yes)'),
        encoding="utf-8")
    sb.verify_run()
    sb.preview("20250923_decision_schematic_r1_0", "owner_decision")
    _, html = generate(D, capsys)
    assert_self_contained(html, viewer=True)
    data = {s["file"]: s for s in sheet_data(html)}
    want = {ROOT: [], S01: ["C1", "J1", "R1"], S02: ["C2", "R3", "U2"], S03: ["R4", "TH1", "U3"]}
    for f, refs in want.items():
        assert [m["ref"] for m in data[f]["marks"]] == refs, f                  # one numbered marker per part
        assert [m["n"] for m in data[f]["marks"]] == list(range(1, len(refs) + 1))
    j1 = next(m for m in data[S01]["marks"] if m["ref"] == "J1")
    assert (j1["what"], j1["why"], j1["miss"], j1["value"]) == ("USB-C receptacle", "the only power and data input",
                                                                False, "USB-C 16P")
    # J1's Reference field sits at (50.8, 40) mm on the A4 sheet: the marker stands just above it
    [[x, y, side]] = j1["at"]
    assert (round(x, 2), side) == (round(50.8 / 297 * 100, 2), "t") and 40 / 210 * 100 - 1 < y < 40 / 210 * 100
    r1 = next(m for m in data[S01]["marks"] if m["ref"] == "R1")
    assert r1["gwhat"] == "CC pull-down and bulk cap" and not r1["miss"] and not r1["what"]
    c2 = next(m for m in data[S02]["marks"] if m["ref"] == "C2")
    assert c2["dnp"] is True and c2["miss"] is True                              # not fitted, annotation missing
    assert all(m["miss"] for m in data[S03]["marks"]) and data[S03]["purpose"] == ""
    assert data[S01]["purpose"] == "USB-C power in and the CC pull-downs."
    assert "purpose: annotation missing" in html and "How the four blocks connect." in html
    for needle in ('id=vw class=vw hidden', 'addEventListener("wheel"', '"pointerdown"', '"Escape"', "not fitted",
                   "annotation missing", "calc(1 / var(--z))"):
        assert needle in html, needle


def test_annotations_land_on_the_right_image_never_off_by_one(sb, capsys):
    """The PNG names count pages (root = 01_root, file 01_usb_input = 02_usb_input.png): every sheet's image and
    annotation are bound through the.kicad_sch stem the preview records, never the PNG index."""
    (sb.ddir / "08_review_gate").mkdir()
    (sb.ddir / "08_review_gate" / "annotations.json").write_text(json.dumps(ANNOTATIONS), encoding="utf-8")
    prev = sb.preview("20250923_decision_schematic_r1_0", "owner_decision")
    _, html = generate(D, capsys)
    png_of = {ROOT: "01_root", S01: "02_usb_input", S02: "03_charger", S03: "04_charge_temp_window"}
    figs = {f: body for _, f, body in figures(html)}
    assert sorted(figs) == sorted(png_of)
    for f, png in png_of.items():
        uri = "data:image/png;base64," + base64.b64encode((prev / "sheets" / (png + ".png")).read_bytes()).decode()
        assert ('src="%s"' % uri) in figs[f], f                                  # this sheet's own image
        others = [o for o in png_of.values() if o != png]
        assert not any(base64.b64encode((prev / "sheets" / (o + ".png")).read_bytes()).decode() in figs[f]
                       for o in others)
    assert "USB-C power in and the CC pull-downs." in figs[S01] and "Charges the cell at 330 mA." in figs[S02]
    assert "USB-C power in" not in figs[S02] and "Charges the cell" not in figs[S01] + figs[S03]
    assert "How the four blocks connect." in figs[ROOT]


WORKFLOW = {"schema": "echoes.pcb.workflow_log/1", "updated": "2026-09-23T18:55-07:00", "stages": [
    {"id": "intent", "name": "Requirements", "status": "done", "detail": "r6.6"},
    {"id": "schematic", "name": "Schematic", "status": "active", "detail": "round r6.7"},
    {"id": "parts", "name": "Parts", "status": "started", "detail": "G2 pending"},
    {"id": "layout", "name": "PCB layout", "status": "waiting", "detail": "after your sheet review"}],
    "time_spent": [{"phase": "Tooling hardening", "hours": 8.4, "when": "09-23 05:15-13:40", "why": "audit rounds"},
                   {"phase": "Schematic rounds", "hours": 1.9, "when": "09-23 13:40-15:36", "why": "r6.5 + r6.6"}],
    "loop": [{"step": "Fix round", "minutes": 42}, {"step": "Full check", "minutes": 1.5},
             {"step": "Independent review", "minutes": 25}],
    "why_no_layout": ["Layout waits for your schematic review.", "The battery position was open until today."]}


def test_workflow_section_right_after_the_decisions(sb, capsys):
    with_catch_up_data(sb)
    (sb.ddir / "reports" / "workflow_log.json").write_text(json.dumps(WORKFLOW), encoding="utf-8")
    _, html = generate(D, capsys)
    assert_self_contained(html)
    assert html.index("id=decide") < html.index("id=workflow") < html.index("id=progress")
    sec = html[html.index("<section id=workflow>"):html.index("</section>", html.index("<section id=workflow>"))]
    items = re.findall(r'<li class="(\w+)"', sec)
    assert items == ["done", "active", "started", "waiting"]
    for st in ("done", "active", "started", "waiting"):
        assert 'class="st %s"' % st in sec and 'class="st lg %s"' % st in sec   # shape + color, and the legend
    assert sec.count("<div class=hb ") == 5                                     # 2 time bars + 3 loop bars
    assert "Where the time went (10.3 h)" in sec and "One round of the loop (68.5 min)" in sec
    assert "8.4 h" in sec and "42 min" in sec and "1.5 min" in sec
    assert "Layout waits for your schematic review." in sec and "audit rounds" in sec


def test_decision_records_are_counted_never_called_approved(sb, capsys):
    prev = sb.preview("20250923_decision_schematic_r1_0", "owner_decision")
    sb.ack_all(prev)                                   # decide regenerates dashboard.html itself (after the records)
    html = (sb.ddir / "08_review_gate" / "dashboard.html").read_text(encoding="utf-8")
    assert_self_contained(html, viewer=True)
    assert "your recorded answers <b>%d</b>" % len(sb.records()) in html and len(sb.records()) == 4
    assert "sheets you acknowledged · sealed r1.0 <b>" in html   # from approvals.derive_status, not a file count


# ------------------------------------------------------------------------------------------- tabs, BOM, placement
BOM_HEAD = "Ref,Value,Symbol,Footprint,SUPPLIER_PN,MPN,Manufacturer,Class,Block,Assembled,DNP,BoardOnly,Note\n"


def bom_line(ref, supplier_pn, cls="base", dnp=False, board=False, value="v"):
    return "%s,%s,Device:X,FP:X_0402,%s,MPN-%s,Maker,%s,2.1 blk,%s,%s,%s,\n" % (
        ref, value, supplier_pn, supplier_pn or ref, cls, not dnp and not board, dnp or board, board)


def tiny_png(w=4, h=3):
    import struct
    import zlib

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    raw = b"".join(b"\x00" + b"\xff\x00\x00" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def ok_fields(c, stock, status="yes", lib="base"):
    return {"ok": True, "supplier_pn": c, "mpn": "MPN-" + c, "manufacturer": "Maker", "package": "0402", "library_type": lib,
            "stock": stock, "status": status, "assembly_process": "SMT"}


def parts_board(tmp_path, monkeypatch, evidence=True, age_days=0):
    """A sandbox design with a build BOM (+ one variant), a parts policy (5 boards) and, optionally, a snapshot whose
    lines cover every colour of the rule."""
    import datetime
    import hashlib
    repo = tmp_path / "repo"
    d = repo / "pcb" / "PartsBoard"
    build = d / "02_circuit" / "build"
    (build / "variants" / "alt").mkdir(parents=True)
    rows = [bom_line("R1", "C1001"), bom_line("R2", "C1001"), bom_line("R3", "C1001", dnp=True),
            bom_line("U1", "C1002", "ext"), bom_line("U2", "C1003", "ext"), bom_line("U3", "C1004", "ext"),
            bom_line("U4", "C1005", "ext"), bom_line("U5", "C1006", "ext"), bom_line("U6", "C1007", "ext"),
            bom_line("TP1", "", "board", board=True), bom_line("C9", "", "dnp", dnp=True)]
    (build / "PartsBoard_bom_full.csv").write_text(BOM_HEAD + "".join(rows), encoding="utf-8")
    (build / "build_info.json").write_text(json.dumps({"options": {"gnss_variant": "X1"}}), encoding="utf-8")
    (build / "variants" / "alt" / "build_info.json").write_text(json.dumps({"options": {"gnss_variant": "X2"}}),
                                                                encoding="utf-8")
    (d / "02_circuit" / "src").mkdir()
    (d / "02_circuit" / "src" / "circuit.py").write_text('OPTIONS = {\n    "gnss_variant": "X1",   # GPS choice\n}\n',
                                                         encoding="utf-8")
    (build / "variants" / "alt" / "PartsBoard_bom_full.csv").write_text(
        BOM_HEAD + "".join(rows) + bom_line("U7", "C1008", "ext", value="alt IC") +
        bom_line("U8", "C1009", "ext", value="absent IC"), encoding="utf-8")        # C1009: not in the snapshot
    (d / "08_review_gate").mkdir()
    (d / "08_review_gate" / "annotations.json").write_text(json.dumps({"sheets": {"01_in": {
        "parts": {"R1": {"what": "Top pull-up", "why": "holds the line high"},
                  "U1": {"what": "Lithium charger chip", "why": "fills the cell"}},
        "groups": [{"refs": ["R2", "R3"], "what": "Divider pair", "why": "scales the input"}]}}}), encoding="utf-8")
    (d / "04_checks").mkdir()
    (d / "04_checks" / "parts_policy.json").write_text(json.dumps({"build_qty": 5, "pcba_service": "Economic",
                                                                   "max_extended_lines": 10}), encoding="utf-8")
    pins = lambda n: {"pins": {str(i): "N%d" % i for i in range(1, n + 1)}, "nc_pins": []}
    (build / "source_manifest.json").write_text(json.dumps(dict(
        {r: pins(2) for r in ("R1", "R2", "R3")}, **{u: pins(5) for u in ("U1", "U2", "U3", "U4", "U5", "U6")})),
        encoding="utf-8")                                            # fitted joints: 2 x 2 + 6 x 5 = 34 per board
    (d / "01_limits").mkdir()
    (d / "01_limits" / "current.json").write_text(json.dumps({"cad_constraints": {"outline": {"polygon": [
        [-30, 0], [0, -30], [30, 0], [0, 30]]}}}), encoding="utf-8")
    rep = d / "reports"
    rep.mkdir()
    (rep / "20250923_prototype_cost_estimate.md").write_text(
        "# estimate\nDate: 2026-09-23. ESTIMATE\n- page https://fab.example/help/article/pcb-assembly-price (fetched "
        "today): Economic setup **$8.18**, Economic stencil **$1.53**, SMT **$0.0016/joint**.\n- the customary **$3 "
        "per Extended line** (Economic PCBA). Fee-exempt \"preferred Extended\" lines (C1002, C9999) per research.\n"
        "- 4-layer 5-pcs prototype sits in the **$7-$25** band.\n", encoding="utf-8")
    if evidence:
        raw_dir = rep / "parts_raw" / "20250924_000000"
        raw_dir.mkdir(parents=True)
        raw = json.dumps({"code": 200, "data": {
            "componentCode": "C1001", "secondSortName": "Chip Resistor - Surface Mount",
            "describe": "-55℃~+155℃ 1 10kΩ 50V 62.5mW Thick Film Resistor ±1% 0402 Chip Resistor - Surface Mount ROHS",
            "prices": [
            {"startNumber": 1, "endNumber": 9, "productPrice": 1.0},
            {"startNumber": 10, "endNumber": -1, "productPrice": 0.5}]}}).encode()
        (raw_dir / "C1001.json").write_bytes(raw)
        cap = datetime.datetime.now().astimezone() - datetime.timedelta(days=age_days)
        at = cap.isoformat(timespec="seconds")
        e = lambda c, f: {"url": "u", "fetched_at": at, "http_status": 200, "raw": "r", "raw_sha256": "x", "fields": f}
        parts = {"C1001": dict(e("C1001", ok_fields("C1001", 100000)),
                               raw="pcb/PartsBoard/reports/parts_raw/20250924_000000/C1001.json",
                               raw_sha256=hashlib.sha256(raw).hexdigest()),
                 "C1002": e("C1002", ok_fields("C1002", 20, lib="expand")),        # need 10: >= need, < 3x -> amber
                 "C1003": e("C1003", ok_fields("C1003", 9, lib="expand")),         # < need -> red
                 "C1004": e("C1004", ok_fields("C1004", 99999, status="no", lib="expand")),   # not assemblable
                 "C1005": {"url": "u", "fetched_at": at, "http_status": None, "error": "timed out"},
                 "C1007": e("C1007", {"ok": False, "error": "vendor code 404"}),
                 "C1008": e("C1008", ok_fields("C1008", 5000, lib="expand"))}  # C1006 absent: not in the snapshot
        (rep / "parts_evidence_20250924_000000.json").write_text(json.dumps({
            "kind": "parts_evidence", "design": "PartsBoard", "stamp": "20250924_000000", "captured_at": at,
            "parts": parts}), encoding="utf-8")
    (rep / "current_tasks.json").write_text(json.dumps({
        "updated": datetime.datetime.now().astimezone().isoformat(timespec="minutes"), "headline": "Parts check",
        "tasks": [{"status": "running", "title": "snapshot", "updates": [{"t": "00:01", "text": "fetched"}]}]}),
        encoding="utf-8")
    monkeypatch.setenv("ECHOES_REPO_ROOT", str(repo))
    return d


def bom_rows(html):
    """{SUPPLIER_PN or first ref: (colour, row html)} of the parts table."""
    out = {}
    for colour, body in re.findall(r'<tr class="br c-(\w+)"[^>]*>(.*?)</tr>', html, re.S):
        m = re.search(r"searchTxt=(C\d+)", body)
        out[m.group(1) if m else re.search(r"<td class=refs>([^<,]+)", body).group(1)] = (colour, body)
    return out


def test_tabs_under_the_header_and_now_panel(tmp_path, monkeypatch, capsys):
    parts_board(tmp_path, monkeypatch)
    _, html = generate("PartsBoard", capsys)
    assert_self_contained(html)
    tabs = re.findall(r'<a role=tab id="tab-(\w+)" data-tab="(\w+)" aria-controls="panel-(\w+)" '
                      r'aria-selected="(\w+)" tabindex=(-?\d) href="#\w+">', html)
    #decisions inside "Your decisions & validation", Now working on is a bar, no BOM tab (its view is
    # the "BOM per revision" row of PCB and Routing)
    order = ["architecture", "schematics", "validation", "review", "placement", "revisions"]
    assert tabs == [(k, k, k, "true" if i == 0 else "false", "0" if i == 0 else "-1")
                    for i, k in enumerate(order)]
    assert "BOM &amp; availability" not in html and "role=tablist" in html and "Your decisions &amp; validation" in html
    assert "id=panel-bom" not in html and 'id="tab-bom"' not in html
    assert "id=panel-now" not in html and "id=panel-decisions" not in html and 'id="tab-now"' not in html
    # the sticky tab bar sits right under the header; the Now bar right under it, outside every panel; closed by default
    assert html.index("<header>") < html.index("</header>") < html.index("role=tablist") < \
        html.index('<details id=now class=nowbar data-design="PartsBoard">') < html.index("id=panel-architecture") < \
        html.index("id=panel-validation") < html.index("id=reply-copy-all") < html.index("id=decisions") < \
        html.index("id=panel-review") < html.index("id=panel-placement")
    assert html.count("<details id=now ") == 1 and html.count("Now working on") == 1
    bar = html[html.index("<details id=now "):html.index("</details>", html.index("<details id=now "))]
    assert "<details id=now class=nowbar data-design=\"PartsBoard\"><summary>" in bar          # no `open`: collapsed
    assert '<span class=tst title="1 running">1 running</span>' in bar.split("</summary>")[0]  # status text, no badge
    assert "Parts check" in bar and "<ul class=nu><li><span class=nt>00:01</span> fetched</li></ul>" in bar
    for needle in ('localStorage.getItem(K)=="open")d.open=true;}catch(e){}', '"toggle"',
                   'localStorage.setItem(K,d.open?"open":"closed");}catch(e){}', "echoes.dashboard.now.v1."):
        assert needle in html, needle                          # the bar's state, remembered per viewer
    assert "if(p)show(p.getAttribute(" in html                 # #now / #decisions: reveal outside or inside a panel
    assert re.search(r"\.tabs\{position:sticky;top:0;[^}]*background:var\(--bg\);border-bottom:", html)
    assert html.index("role=tablist") < html.index("id=panel-review") < html.index("id=progress") < \
        html.index("id=panel-placement") < html.index("<section id=bom class=bomrevs>") < html.index("id=bom-parts") < \
        html.index("id=board") < html.index("id=panel-revisions")
    review = html[html.index("id=panel-review"):html.index("id=panel-placement")]
    assert 'href="#validation"' in review and 'href="#schematics"' in review and "id=board" not in review
    assert re.search(r"id=panel-architecture [^>]*>", html).group(0).count("hidden") == 0
    for t in ("validation", "review", "placement", "revisions"):
        assert "aria-labelledby=tab-%s hidden>" % t in html
    assert "show(name(tabs[0]))" in html                      # nothing remembered, no hash: the first tab
    for needle in ("localStorage.setItem(K,n);}catch(e){}", "localStorage.getItem(K);}catch(e){}", '"hashchange"',
                   '"ArrowRight"', '"Home"', "closest('[role=tabpanel][data-tab]')", "scrollIntoView"):
        assert needle in html, needle                          # remembered per viewer, #hash, keyboard, anchors


def test_bom_rows_coloured_by_the_g2_rule(tmp_path, monkeypatch, capsys):
    parts_board(tmp_path, monkeypatch)
    _, html = generate("PartsBoard", capsys)
    assert_self_contained(html)
    rows = bom_rows(html)
    # MAIN table: only what the fab places on the default build (+ one grey test-pad row); no variant, no empty spot
    assert {k: v[0] for k, v in rows.items()} == {
        "C1001": "green", "C1002": "amber", "C1003": "red", "C1004": "red", "C1005": "red", "C1006": "red",
        "C1007": "red", "TP1": "grey"}
    assert "1 test pad, no part" in rows["TP1"][1]
    tiles = re.findall(r'<div class="bk (\w+)"><b>(\d+)</b>', html)
    assert tiles == [("green", "1"), ("amber", "1"), ("red", "5"), ("grey", "1")]   # the main table only
    # ALTERNATIVES AND SPARES: variant parts and the default build's empty spots, same colours, outside every total
    alts = {re.search(r"searchTxt=(C\d+)", b).group(1) if "searchTxt=" in b else
            re.search(r"<td class=refs>([^<,]+)", b).group(1): (c, b)
            for c, b in re.findall(r'<tr class="ar c-(\w+)">(.*?)</tr>', html, re.S)}
    assert {k: v[0] for k, v in alts.items()} == {"C1008": "green", "C1009": "unk", "C1001": "green", "C9": "grey"}
    sec = html[html.index("<section id=bom-alts>"):]
    assert "Alternatives and spares: NOT on the board, NOT in the price" in sec
    assert html.index("<section id=bom-parts>") < html.index("<section id=bom-alts>")
    assert "not checked: not in the parts snapshot" in alts["C1009"][1]        # a variant part the snapshot lacks
    assert ("<div class=aw><b>alt:</b> GPS fallback: the X2 receiver with its own antenna instead of the chosen X1, "
            "kept in case the X1 cannot be bought (circuit.py: GPS choice)</div>") in alts["C1008"][1]
    assert "fitted in variant alt: U7" in alts["C1008"][1]
    assert "Empty spot on the default board" in alts["C1001"][1] and "<td class=refs>R3" in alts["C1001"][1]
    assert "Build alternatives (2)" in sec and "Empty spots on the default board (2 parts)" in sec
    # name (MPN + the fab category + plain specs), type, why we need it, block
    cells = lambda k: re.findall(r"<td class=(\w+)>(.*?)</td>", rows[k][1], re.S)
    c1 = dict(cells("C1001"))
    assert "<b>MPN-C1001</b> · Chip Resistor - Surface Mount" in c1["nmc"]
    assert "<div class=spec>10kΩ 50V 62.5mW Thick Film Resistor ±1% 0402</div>" in c1["nmc"]   # no ℃ range / ROHS
    assert c1["kd"] == "Resistor" and c1["blkc"] == "2.1 blk"
    assert c1["rsn"].startswith("<div class=rs><b>R1</b> Top pull-up <span class=ry>&mdash; holds the line high")
    assert "<details class=rmore><summary>+1 more</summary><div class=rs><b>R2</b> Divider pair" in c1["rsn"]
    u1 = dict(cells("C1002"))
    assert u1["kd"] == "Chip: charger" and "Lithium charger chip" in u1["rsn"] and "rmore" not in u1["rsn"]
    assert dict(cells("C1003"))["kd"] == "Chip" and "annotation missing" in dict(cells("C1003"))["rsn"]
    assert dict(cells("TP1"))["kd"] == "Test pad"
    why = {k: re.search(r"<div class=why>([^<]*)</div>", v[1]).group(1) for k, v in rows.items()}
    assert why["C1003"] == "only 9 in stock, need 10"                 # 1 x 5 boards + attrition max(ceil(0.5), 5)
    assert why["C1002"] == "thin: stock is under 3x the need"
    assert why["C1004"].startswith("the fab cannot assemble it (status no")
    assert why["C1005"] == "fetch error: timed out" and why["C1006"] == "not in the parts snapshot"
    assert why["C1007"].startswith("not found at the fab (vendor code 404")
    r1 = rows["C1001"][1]                                             # G2 counts the empty R3 spot too: 3 x 5 + 5
    assert "<td class=refs>R1, R2</td>" in r1 and "R3" not in r1 and "G2 counts 3" in r1
    assert "20<div class=why>15 + 5 spare" in r1
    assert "$0.500" in r1 and "100,000" in r1                        # the price tier that holds the need of 20
    # summary: red lines of the default build listed to be replaced; the variant-only line is kept apart
    rep = html[html.index("To be replaced (5)"):html.index("</div>", html.index("To be replaced (5)"))]
    assert all(c in rep for c in ("C1003", "C1004", "C1005", "C1006", "C1007")) and "C1008" not in rep
    assert "Basic <b>1</b> &middot; Extended <b>6</b> (limit 10)" in html and "build <b>5 boards</b>" in html
    assert "(today)" in html and "STALE" not in html[html.index("id=panel-placement"):]   # Validation has its own legend
    assert '<span class="tb r" title="5 red part lines">5 red</span></button>' in html   # on the BOM button
    assert 'id=bom-filter' in html and 'data-sort=stock' in html and "bom-shown" in html
    order = [c for c, _ in re.findall(r'<tr class="br c-(\w+)"[^>]*>(.*?)</tr>', html, re.S)]
    assert order == sorted(order, key=lambda c: rr.COLOR_RANK[c])    # red first, grey last


def test_bom_vendor_overlay_fills_lines_the_snapshot_lacks(tmp_path, monkeypatch, capsys):
    d = parts_board(tmp_path, monkeypatch)
    (d / "reports" / "20250924_x_vendor_overlay.json").write_text(json.dumps({"queried_at": "2026-09-24", "parts": {
        "C1006": {"mpn": "MPN-C1006", "class": "base", "stock": 1000, "queried_at": "2026-09-29"},
        "C1001": {"stock": 1}}}), encoding="utf-8")                 # in the snapshot: the overlay never overrides it
    _, html = generate("PartsBoard", capsys)
    rows = bom_rows(html)
    assert rows["C1006"][0] == "green" and rows["C1001"][0] == "green"
    why = re.search(r"<div class=why>([^<]*)</div>", rows["C1006"][1]).group(1)
    assert why.startswith("in stock; stock from the fab component query of 2026-09-29 "
                          "(reports/20250924_x_vendor_overlay.json), not the parts snapshot")
    assert "1,000" in rows["C1006"][1] and "query 2026-09-29" in rows["C1006"][1] and "100,000" in rows["C1001"][1]
    assert "To be replaced (4)" in html


def test_bom_stale_snapshot_is_flagged(tmp_path, monkeypatch, capsys):
    parts_board(tmp_path, monkeypatch, age_days=40)
    _, html = generate("PartsBoard", capsys)
    assert "<b>STALE</b> (over 30 days)" in html and "40 days old" in html


def test_bom_without_a_snapshot_says_so_and_paints_nothing(tmp_path, monkeypatch, capsys):
    parts_board(tmp_path, monkeypatch, evidence=False)
    _, html = generate("PartsBoard", capsys)
    assert_self_contained(html)
    assert "No parts snapshot yet: availability is NOT known." in html and "pcbsys parts-snapshot" in html
    colours = {c for c, _ in bom_rows(html).values()}
    assert colours == {"unk", "grey"}                                 # no fake green / red / amber
    assert "To be replaced" not in html and "Nothing to replace" not in html
    assert '<span class="tb r" title="no parts snapshot">?</span>' in html


def test_placement_cards_from_the_index(tmp_path, monkeypatch, capsys):
    d = parts_board(tmp_path, monkeypatch)
    pl = d / "reports" / "placement"
    pl.mkdir()
    (pl / "v1_top.png").write_bytes(tiny_png())
    (pl / "v1_NOTES.md").write_text("# notes\n", encoding="utf-8")
    (d / "00_intent").mkdir()
    (d / "00_intent" / "circuit_spec_r7.md").write_text("# spec r7.2\nRevision r7.2 (2026-09-29, pass two): D-F.\n",
                                                        encoding="utf-8")
    (pl / "index.json").write_text(json.dumps({"schema": "echoes.pcb.placement_report/1", "status": "v2 running",
                                               "updated": "2026-09-24T00:08-07:00", "studies": [   # newest first
        {"id": "v2", "title": "Study v2", "when": "running", "verdict": "running", "images": [], "notes_file": None,
         "findings": [], "circuit_rev": "r7.2"},
        {"id": "v1", "title": "Study v1 (r6.6 netlist)", "when": "09-23 19:30", "verdict": "rejected",
         "verdict_text": "too <cramped>",
         "images": [{"file": "v1_top.png", "caption": "v1 top view"}, {"file": "../escape.png", "caption": "bad"}],
         "notes_file": "v1_NOTES.md", "findings": ["U2 over the pack", "SW1 too close"]},
        {"id": "v3", "title": "Study v3", "verdict": "passed", "images": [{"file": "gone.png", "caption": "x"}],
         "netlist_rev": "r7.2"},
        {"id": "v4", "title": "Study v4", "verdict": "parked"}]}), encoding="utf-8")
    _, html = generate("PartsBoard", capsys)
    assert_self_contained(html)                                       # the image is embedded, not linked
    sec = html[html.index("id=panel-placement"):html.index("id=panel-revisions")]
    cards = re.findall(r'<article class=pcard id="placement-(\w+)">.*?<span class="vbadge (\w+)">(\w+)</span>', sec,
                       re.S)
    assert cards == [("v2", "running", "running"), ("v3", "passed", "passed")]   # current revision r7.2 only
    #every study of another (or no named) netlist revision is ARCHIVED, collapsed, images deferred
    arch = re.findall(r'<details class="pcard parch" id="placement-(\w+)"><summary><span class="vbadge archived">'
                      r'ARCHIVED</span> <b class=pt>[^<]*</b> <span class=sub>netlist ([\w.]+) ', sec)
    assert arch == [("v1", "r6.6"), ("v4", "unknown")] and "<details open" not in sec
    uri = "data:image/png;base64," + base64.b64encode(tiny_png()).decode()
    assert ('data-src="%s"' % uri) in sec and ('src="%s"' % uri) not in sec.replace("data-src=", "")
    assert "<figcaption>v1 top view</figcaption>" in sec and 'img[data-src]' in html
    assert 'data-zoom="pl-img-0"' in sec and "id=vw class=vw hidden" in html   # opens in the sheets' zoom viewer
    assert "too &lt;cramped&gt;" in sec and "<li>U2 over the pack</li>" in sec and "<li>SW1 too close</li>" in sec
    assert '<a href="../reports/placement/v1_NOTES.md">' in sec
    assert "image missing: <code>../escape.png</code>" in sec and "image missing: <code>gone.png</code>" in sec
    assert "v2 running" in sec and "No placement yet" not in sec
    assert '<span class=tst>running</span></a>' in html and "rejected</span></a>" not in html  # FIRST study
    tab = re.search(r'id="tab-placement"[^>]*>(.*?)</a>', html).group(1)
    assert tab.startswith("PCB and Routing") and "history" not in tab.lower()


def test_placement_without_current_studies_is_archived(tmp_path, monkeypatch, capsys):
    d = parts_board(tmp_path, monkeypatch)
    pl = d / "reports" / "placement"
    pl.mkdir()
    (d / "00_intent").mkdir()
    (d / "00_intent" / "circuit_spec_r7.md").write_text("# spec\nRevision r7.3 (2026-09-30, pass three): G.\n",
                                                        encoding="utf-8")
    (pl / "index.json").write_text(json.dumps({"history_label": "r6.11-era studies", "status": "on hold", "studies": [
        {"id": "a", "title": "Round 2 (184 parts)", "verdict": "on hold"}]}), encoding="utf-8")
    _, html = generate("PartsBoard", capsys)
    sec = html[html.index("id=panel-placement"):html.index("id=panel-revisions")]
    assert "<b>No placement yet for r7.3</b>" in sec and 'id="placement-a"><summary><span class="vbadge archived">' in sec
    assert "netlist r6.11" in sec and "Status at the time:" in sec
    tab = re.search(r'id="tab-placement"[^>]*>(.*?)</a>', html).group(1)
    assert "history" not in tab.lower() and "not started" in tab and "r7.3" in tab and "class=tst" in tab
    assert 'class="tb' not in tab                               # status text, not an alert (badges = owner actions)


def test_bom_snapshot_per_revision_is_saved_and_kept(tmp_path, monkeypatch, capsys):
    d = parts_board(tmp_path, monkeypatch)
    (d / "00_intent").mkdir()
    (d / "00_intent" / "circuit_spec_r2.md").write_text("# spec\nRevision r2.1 (2026-09-29, pass): x.\n",
                                                        encoding="utf-8")
    _, html1 = generate("PartsBoard", capsys)
    snap = d / "reports" / "bom" / "r2.1" / "bom.json"
    j = json.loads(snap.read_text(encoding="utf-8"))
    assert j["schema"] == "echoes.pcb.bom_snapshot/1" and j["revision"] == "r2.1" and j["fingerprint"]
    assert "raw_data" not in json.dumps(j) and j["model"]["csv"] == {"$path": "02_circuit/build/PartsBoard_bom_full.csv"}
    written = j["written"]
    _, html2 = generate("PartsBoard", capsys)                          # unchanged inputs: read, not rewritten
    assert json.loads(snap.read_text(encoding="utf-8"))["written"] == written
    assert bom_rows(html1) == bom_rows(html2)
    # an earlier revision's snapshot keeps its button (archived) and renders with its own ids
    old = d / "reports" / "bom" / "r1.0"
    old.mkdir()
    (old / "bom.json").write_text(snap.read_text(encoding="utf-8").replace('"r2.1"', '"r1.0"'), encoding="utf-8")
    _, html = generate("PartsBoard", capsys)
    btns = re.findall(r'<button type=button class="bomrev-b[^"]*" data-bomrev( data-current)? aria-expanded=false '
                      r'aria-controls="bom-rev-([\w-]+)">BOM ([\w.]+) <span class=bomtag>(\w+)', html)
    assert btns == [(" data-current", "r2_1", "r2.1", "current"), ("", "r1_0", "r1.0", "archived")]
    assert html.count("id=bom-table") == 1 and "id=bomr1_0-table" in html and 'id="bom-rev-r1_0" class=bomrev hidden' in html
    assert "data-bomrev" in html and 'e.detail=="bom"' in html


def test_revisions_merge_intent_rows(tmp_path, monkeypatch, capsys):
    d = parts_board(tmp_path, monkeypatch)
    (d / "00_intent").mkdir()
    (d / "00_intent" / "circuit_spec_r7.md").write_text(
        "# spec r7.2\nRevision r7.2 (2026-09-29, circuit pass two): budget,\nindicator.\n"
        "Revision r7.1 (2026-09-28, circuit pass one): block.\n", encoding="utf-8")
    (d / "00_intent" / "change_manifest_r7_2.json").write_text(json.dumps({
        "revision": "r7.2", "date": "2026-09-29", "trigger": {"brief": "manager brief two"},
        "open_for_owner": [{"id": "PD-1"}, {"id": "PD-2"}]}), encoding="utf-8")
    (d / "00_intent" / "change_manifest_r6_1.json").write_text(json.dumps({
        "revision": "r6.1", "date": "2026-09-20", "changes": [{"what": "old change"}]}), encoding="utf-8")
    (d / "reports" / "dashboard_revisions.json").write_text(json.dumps({"checkpoint": {"status": "ok", "note": "n"},
        "entries": [{"date": "2026-09-29", "title": "r7.2 circuit pass two", "detail": "x", "tag": "t1"},
                    {"date": "2026-09-25", "title": "Dashboard change", "detail": "y", "tag": "t1"},
                    {"date": "2026-09-24", "title": "Other", "detail": "z"}]}), encoding="utf-8")
    _, html = generate("PartsBoard", capsys)
    sec = html[html.index("id=panel-revisions"):]
    heads = re.findall(r"<div class=revrow[^>]*><h3>(.*?)</h3>", sec)
    assert heads == ["2026-09-29 · r7.2 circuit pass two", '2026-09-28 · r7.1<span class="rk intent">design intent</span>',
                     "2026-09-25 · Dashboard change", "2026-09-24 · Other",
                     '2026-09-20 · r6.1<span class="rk intent">design intent</span>']
    assert "r7.2 intent record · circuit pass two · 2 items open for you" in sec       # claimed by the ledger entry
    assert "budget, indicator." in sec and "old change" in sec and "Dashboard change" in sec
    assert sec.count("Git tag: t1") == 2                       # shared checkpoint, separate ledger events
    assert "minmax(0,1fr)" in html and "min-width:1240px" in html and ".scroll{overflow-x:auto" in html


def test_large_placement_images_are_recompressed(tmp_path):
    Image = __import__("pytest").importorskip("PIL.Image")
    import os as _os
    p = tmp_path / "big.png"
    Image.frombytes("RGB", (700, 500), _os.urandom(700 * 500 * 3)).save(p)
    assert p.stat().st_size > 200 * 1024
    uri = rr.encode_images([p])[p]
    assert uri.startswith("data:image/jpeg;base64,") and len(uri) < p.stat().st_size * 4 / 3


def test_cost_estimate_block_on_top_of_the_bom_tab(tmp_path, monkeypatch, capsys):
    parts_board(tmp_path, monkeypatch)
    _, html = generate("PartsBoard", capsys)
    assert_self_contained(html)
    sec = html[html.index("<section id=bom-cost>"):html.index("</section>", html.index("<section id=bom-cost>"))]
    assert html.index("id=panel-placement") < html.index("<section id=bom-cost>") < html.index("<section id=bom-parts>")
    assert "ESTIMATE, not a quote." in sec and "Shipping and import duty are <b>not</b> included" in sec
    # parts: only C1001 has a raw record (2 fitted; 2 boards: 4 at $1.. 4 + 5 spare at $1; 5 boards: 10.. 15 at $0.5)
    assert "6 of 7 part lines have no price in the snapshot" in sec
    rows = {re.search(r"<b>([^<]+)</b>", th).group(1): re.findall(r"<td class=n>([^<]*(?:<[^/][^>]*>[^<]*)*)</td>",
                                                                   tds)
            for th, tds in re.findall(r"<tr[^>]*><th class=cl>(.*?)</th>(.*?)</tr>", sec, re.S)}
    assert rows["Parts only"] == ["$4.00&ndash;$9.00", "$2.00&ndash;$4.50", "$5.00&ndash;$7.50", "$1.00&ndash;$1.50"]
    assert rows["PCB fabrication"][0] == "$7.00&ndash;$25.00"
    # fees: 8.18 + 1.53 + 34 joints x 2 x 0.0016 + Extended lines 6 x $3 (one line fee-free: 5 x $3)
    assert rows["Assembly service"][0] == "$24.82&ndash;$27.82"
    assert rows["Assembled boards, total"] == ["$35.82&ndash;$61.82", "$17.91&ndash;$30.91",
                                               "$36.98&ndash;$60.48", "$7.40&ndash;$12.10"]
    assert "34 solder joints per board" in sec and "6 Extended part lines" in sec and "1 of them may be fee-free" in sec
    assert "60.0 &times; 60.0 mm disc" in sec and "reports/20250923_prototype_cost_estimate.md</code> (dated 2026-09-23; the fab pages it cites: " in sec
    assert '<a href="https://fab.example/help/article/pcb-assembly-price"' in sec and "What dominates</b> (largest first): at 2 boards" in sec


def test_decisions_in_their_own_tab(tmp_path, monkeypatch, capsys):
    d = parts_board(tmp_path, monkeypatch)
    (d / "reports" / "owner_questions.json").write_text(json.dumps({"questions": [
        {"id": "D1", "title": "Pick a pack", "kind": "decision", "blocks": "G8", "question": "Which pack?",
         "options": [{"text": "a) small", "recommended": True}]},
        {"id": "D2", "title": "Done one", "kind": "answered (your message)", "blocks": "nothing", "question": "ok",
         "options": [], "answer": "b <please>", "answered": "2026-09-29", "follow_up": "wired as b"}]}),
        encoding="utf-8")
    _, html = generate("PartsBoard", capsys)
    assert_self_contained(html)
    tabs = re.findall(r'role=tab id="tab-(\w+)"', html)
    assert tabs == ["architecture", "schematics", "validation", "review", "placement", "revisions"]
    #the decisions are the top section of Your decisions & validation; tab badge = waiting count
    assert re.search(r'Your decisions &amp; validation <span class="tb r" title="1 decision waiting on you">1</span>'
                     r'</a>', html)                          # badges = owner actions only
    bar = html[html.index("<div id=vfilter"):html.index("</div>", html.index("<div id=vfilter"))]
    assert 'data-default="wait"' in bar and '<button type=button data-vf="wait" aria-pressed="true">' in bar
    assert '<article id="question-D1" data-vf-wait=1 data-vf-red=0 data-vf-acc=0>' in html
    assert '<article id="question-D2" data-vf-wait=0 data-vf-red=0 data-vf-acc=0>' in html
    panel = html[html.index("id=panel-validation"):html.index("id=panel-review")]
    assert panel.index("<div id=decisions class=vdecide><section id=decide class=dq>") < panel.index("id=validation")
    assert "Decisions only you can make" in panel and '1 waiting</span></h2>' in panel
    assert "Pick a pack" in panel and "Only your own message" in panel
    assert html.count("<section id=decide class=dq>") == 1
    assert 'Recorded in earlier discussion' in panel and '<h3>Done one</h3>' in panel
    assert 'Why it matters' in panel and 'Next action' in panel
    assert "aria-labelledby=tab-validation hidden>" in html            # architecture stays the first tab
    #a reply box under every decision / validation card, one Copy all, the recorded answer
    cards = panel.count('<article id="question-') + panel.count('<article class="vcard')
    assert cards >= 2 and panel.count("<textarea") == cards and panel.count("data-reply-id=") == cards
    assert panel.count("id=reply-copy-all") == 1 and panel.index("id=reply-copy-all") < panel.index("id=decide")
    assert 'data-reply-id="D1" data-reply-key="decision:D1" data-reply-title="Pick a pack" data-reply-q="Which pack?"' \
        in panel
    assert "<div class=oans><b>Your answer (2026-09-29)</b><p>b &lt;please&gt;</p></div>" in panel
    assert "<div class=ofu><b>Manager follow-up</b><p>wired as b</p></div>" in panel
    assert panel.count("class=oans") == 1                               # D1 has no answer fields: nothing shown
    for needle in ('"Reply: "+(v||"(none)")', "navigator.clipboard", 'execCommand("copy")',
                   'try{return window.localStorage.getItem(K+k)||"";}catch(e){return "";}', "Copied"):
        assert needle in html, needle
    # per-card button copies this card in full + every other non-empty reply; one shared builder for both buttons
    assert panel.count(">Copy question + all replies</button>") == cards and "Copy this reply" not in html
    assert html.count("function cardText(b,full)") == 1 and '"Other replies:"' in html
    assert 'data-reply-ans="Your answer (2026-09-29): b &lt;please&gt; / Manager follow-up: wired as b"' in panel

# ------------------------------------------------------------------ simple layoutr8.0)
import pytest  # noqa: E402

SIMPLE_KEYS = ["architecture", "connections", "considerations", "review", "schematic", "pcb", "pcb_routing",
               "revisions"]
SIMPLE_LABELS = ["Architecture", "Connections", "Considerations", "Review", "Schematic", "PCB design", "PCB routing",
                 "Revisions"]


def simple_board(tmp_path, monkeypatch, cfg=None, answer=True):
    """A design with <D>/08_review_gate/dashboard.json (simple layout) and the markdown it renders."""
    repo = tmp_path / "repo"
    d = repo / "pcb" / "SimpleBoard"
    c = d / "00_intent" / "r8"
    (c / "steps").mkdir(parents=True)
    (d / "08_review_gate").mkdir(parents=True)
    (d / "reports").mkdir(parents=True)
    (d / "08_review_gate" / "dashboard.json").write_text(json.dumps(cfg if cfg is not None else {
        "layout": "simple", "revision": "r8.0", "content_dir": "00_intent/r8", "tabs": SIMPLE_KEYS,
        "now": "Waiting for the review plan <soon>"}), encoding="utf-8")
    (c / "architecture.md").write_text(
        "# Brain board\n\nThe **brain** board <script>x</script> and `a|b`.\n\n"
        "| Block | Part | Why |\n|---|:-:|---|\n| GNSS | `MAX-M10S` | four systems |\n| IMU | ICM-20948 | motion |\n",
        encoding="utf-8")
    (c / "considerations.md").write_text("# Cut\n\n- no boost\n- no supervisor\n", encoding="utf-8")
    (c / "connections.md").write_text(   #every pad/pin explained (MIC CLK, probe pads, flashing)
        "# Connection points\n\n| Pad | Silk | What it is |\n|---|---|---|\n| 4 | MIC CLK | PDM microphone clock |\n",
        encoding="utf-8")
    (c / "review_prompt.md").write_text("# Review prompt\n\nStatus: ready.\n\n---\n\nYou are planning a **small** board."
                                        "\n\n## Deliverable 1\n- schematic plan\n", encoding="utf-8")
    if answer:
        (c / "review_answer.md").write_text("## Plan\n\nUse the LDO.\n", encoding="utf-8")
    (c / "steps" / "schematic.md").write_text("Not started — waiting for the review plan\n\n## What this step produces"
                                              "\n\n- SKiDL `circuit.py`\n- ERC 0\n", encoding="utf-8")
    (d / "reports" / "dashboard_revisions.json").write_text(json.dumps({"entries": [
        {"date": "2026-09-30", "title": "r8.0 simple dashboard", "detail": "r7.3 checkpointed at git 839f18f",
         "tag": "research-board-pcb-r7-3-full-feature-20260930", "commit": "839f18fb66722d27"}]}), encoding="utf-8")
    monkeypatch.setenv("ECHOES_REPO_ROOT", str(repo))
    return d


def test_simple_layout_config_parsing(tmp_path, monkeypatch):
    d = simple_board(tmp_path, monkeypatch)
    cfg = rr.dashboard_config(d)
    assert cfg["layout"] == "simple" and cfg["tabs"] == SIMPLE_KEYS and cfg["content_dir"] == "00_intent/r8"
    p = d / "08_review_gate" / "dashboard.json"
    p.write_text(json.dumps({"layout": "simple", "content_dir": "00_intent\\r8\\"}), encoding="utf-8")
    cfg = rr.dashboard_config(d)
    assert cfg["tabs"] == SIMPLE_KEYS and cfg["content_dir"] == "00_intent/r8"          # defaults, separators
    p.write_text(json.dumps({"layout": "full"}), encoding="utf-8")
    assert rr.dashboard_config(d)["layout"] == "full"
    for bad in ('{"layout": "fancy"}', '{"layout": "simple", "tabs": ["review", "bom"]}',
                '{"layout": "simple", "tabs": ["review", "review"]}', '{"layout": "simple", "tabs": []}',
                '{"layout": "simple", "content_dir": "../Other"}', '{"layout": "simple", "content_dir": "C:/x"}',
                '["simple"]', '{"layout": "simple",'):
        p.write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError):                                     # fails loudly, never falls back
            rr.dashboard_config(d)
    p.unlink()
    assert rr.dashboard_config(d) is None


def test_simple_layout_seven_tabs_in_order(tmp_path, monkeypatch, capsys):
    simple_board(tmp_path, monkeypatch)
    page, html = generate("SimpleBoard", capsys)
    assert re.findall(r'role=tab id="tab-(\w+)" data-tab="\w+"[^>]*>([^<]*)</a>', html) == \
        list(zip(SIMPLE_KEYS, SIMPLE_LABELS))
    assert re.findall(r"role=tabpanel id=panel-(\w+)", html) == SIMPLE_KEYS
    assert '<h1>SimpleBoard</h1>' in html and "Revision <b>r8.0</b>" in html and "<title>Simple Board Dashboard r8.0<" in html
    # optional display name (product name) replaces the design id in the header and the page title only
    p = tmp_path / "repo" / "pcb" / "SimpleBoard" / "08_review_gate" / "dashboard.json"
    cfg_named = json.loads(p.read_text(encoding="utf-8"))
    cfg_named["title"] = "Example brain board (SimpleBoard)"
    p.write_text(json.dumps(cfg_named), encoding="utf-8")
    _, html_named = generate("SimpleBoard", capsys)
    assert "<h1>Example brain board (SimpleBoard)</h1>" in html_named
    assert "<title>Example brain board (SimpleBoard) r8.0<" in html_named
    cfg_named["title"] = ""
    p.write_text(json.dumps(cfg_named), encoding="utf-8")
    with pytest.raises(ValueError):
        rr.dashboard_config(p.parent.parent)
    cfg_named.pop("title")
    p.write_text(json.dumps(cfg_named), encoding="utf-8")
    now = re.search(r"<details id=now class=nowbar[^>]*>(.*?)</details>", html, re.S).group(1)
    assert "Now working on" in now and "Waiting for the review plan &lt;soon&gt;" in now
    # Answer first; collapsed developer prompt still copies exactly the text after the first `---` line.
    rev = re.search(r"id=panel-review .*?</div>\n", html, re.S).group(0)
    assert "<details><summary>Developer prompt</summary>" in rev
    assert "data-copy-src=review-prompt-src>Copy developer prompt<" in rev
    assert rev.index("id=review-answer") < rev.index("id=review-prompt") and "<details open>" not in rev
    src = re.search(r"<textarea id=review-prompt-src[^>]*>(.*?)</textarea>", rev, re.S).group(1)
    assert src == "You are planning a **small** board.\n\n## Deliverable 1\n- schematic plan\n"
    assert "<p>Status: ready.</p>" in rev and "<b>small</b>" in rev
    assert "id=review-answer><h2>Reviewer&#39;s answer</h2><h3>Plan</h3><p>Use the LDO.</p>" in rev
    # revisions: the full layout's ledger function, with the new entry and its commit
    assert "r8.0 simple dashboard" in html and "839f18fb66722d27" in html and "id=revision-ledger" in html
    # no badges, filters, validation cards or BOM in the simple layout
    for gone in ('class="tb', "id=vfilter", "id=bom-table", "data-reply-id=", "id=decisions", "vcard"):
        assert gone not in html, gone
    scripts = re.findall(r"<script\b([^>]*)>", html)
    assert all("src" not in s for s in scripts) and "echoes.dashboard.tab.v1." in html
    assert html.rstrip().endswith("</script></body></html>") and html.count("<script>") == 3
    assert html.index("navigator.clipboard") < html.index("echoes.dashboard.tab.v1.")   # tabs script last
    assert "approved" not in html.lower()


def test_simple_layout_renders_markdown_tables(tmp_path, monkeypatch, capsys):
    simple_board(tmp_path, monkeypatch)
    _, html = generate("SimpleBoard", capsys)
    arch = re.search(r"id=panel-architecture .*?</div>\n", html, re.S).group(0)
    assert ("<div class=scroll><table><thead><tr><th>Block</th><th>Part</th><th>Why</th></tr></thead><tbody>"
            "<tr><td>GNSS</td><td><code>MAX-M10S</code></td><td>four systems</td></tr>") in arch
    assert "<h2>Brain board</h2>" in arch and "<b>brain</b>" in arch and "<code>a|b</code>" in arch
    conn = re.search(r"id=panel-connections .*?</div>\n", html, re.S).group(0)      #pads explained
    assert "<h2>Connection points</h2>" in conn and "<td>MIC CLK</td><td>PDM microphone clock</td>" in conn
    assert "&lt;script&gt;x&lt;/script&gt;" in arch and "<script>x" not in html        # source HTML is escaped
    assert "<ul><li>no boost</li><li>no supervisor</li></ul>" in html
    assert ".md table{min-width:520px}" in html and ".scroll{overflow-x:auto" in html  # long tables scroll sideways


def test_markdown_renderer_basics():
    h = rr.ds.markdown_html("a [x](javascript:alert) [y](https://e.x/?a=1&b=2) `p|q` \\| \n\n| h |\n|---|\n| `u|v` \\| w |"
                            "\n\n1. one\n   - sub\n2. two\n\n---\n\n> note")
    assert '<a href="https://e.x/?a=1&amp;b=2">y</a>' in h and "javascript" not in h
    assert "<td><code>u|v</code> | w</td>" in h and "<code>p|q</code>" in h
    assert "<ol><li>one<ul><li>sub</li></ul></li><li>two</li></ol>" in h
    assert "<hr>" in h and "<blockquote><p>note</p></blockquote>" in h


def test_simple_layout_step_status_line(tmp_path, monkeypatch, capsys):
    simple_board(tmp_path, monkeypatch)
    _, html = generate("SimpleBoard", capsys)
    sch = re.search(r"id=panel-schematic .*?</div>\n", html, re.S).group(0)
    assert "<h2>Schematic</h2><p class=stepstat>Status: Not started — waiting for the review plan</p>" in sch
    assert "<h3>What this step produces</h3>" in sch and "<li>SKiDL <code>circuit.py</code></li>" in sch
    pd = re.search(r"id=panel-pcb .*?</div>\n", html, re.S).group(0)     # no step file: says so, visibly
    assert "Status: not written yet" in pd and "Not written yet: <code>00_intent/r8/steps/pcb.md</code>" in pd
    assert rr.step_status("# Status: Running\nrest") == ("Running", "rest")
    assert rr.step_status("\n\nDone\n- a\n") == ("Done", "- a\n")


def test_simple_layout_without_answer_and_subset_of_tabs(tmp_path, monkeypatch, capsys):
    simple_board(tmp_path, monkeypatch, cfg={"layout": "simple", "content_dir": "00_intent/r8",
                                             "tabs": ["review", "revisions"]}, answer=False)
    _, html = generate("SimpleBoard", capsys)
    assert re.findall(r"role=tabpanel id=panel-(\w+)", html) == ["review", "revisions"]
    assert "review-answer" not in html and "id=now" not in html and "Revision <b>" not in html


def test_full_layout_when_the_config_is_absent_or_full(tmp_path, monkeypatch, capsys):
    d = simple_board(tmp_path, monkeypatch)
    (d / "08_review_gate" / "dashboard.json").unlink()
    _, html = generate("SimpleBoard", capsys)
    full_tabs = [k for k, _ in rr.TABS]
    assert re.findall(r"role=tabpanel id=panel-(\w+)", html) == full_tabs
    assert "data-copy-src" not in html and "id=vfilter" in html
    (d / "08_review_gate" / "dashboard.json").write_text('{"layout": "full"}', encoding="utf-8")
    _, html2 = generate("SimpleBoard", capsys)
    assert re.findall(r"role=tabpanel id=panel-(\w+)", html2) == full_tabs and "data-copy-src" not in html2


def test_simple_answer_survives_missing_prompt(tmp_path, monkeypatch, capsys):
    d = simple_board(tmp_path, monkeypatch)
    (d / "00_intent/r8/review_prompt.md").unlink()
    _, html = generate("SimpleBoard", capsys)
    assert "id=review-answer" in html and "<p>Use the LDO.</p>" in html
    assert "Not written yet: <code>00_intent/r8/review_prompt.md</code>" in html
    assert "data-copy-src=" not in html


def test_simple_optional_full_plan_between_answer_and_prompt(tmp_path, monkeypatch, capsys):
    d = simple_board(tmp_path, monkeypatch)
    _, without = generate("SimpleBoard", capsys)
    assert "id=implementation-plan" not in without and "Full implementation and order plan" not in without
    (d / "00_intent/r8/implementation_plan.md").write_text(
        "# Full plan\n\n1. Review the schematic\n2. Check the board <before> ordering\n", encoding="utf-8")
    _, html = generate("SimpleBoard", capsys)
    assert html.index("id=review-answer") < html.index("id=implementation-plan") < html.index("id=review-prompt")
    assert ("<details id=implementation-plan><summary>Full implementation and order plan</summary>"
            "<h2>Full plan</h2>") in html
    assert "<li>Check the board &lt;before&gt; ordering</li>" in html
    assert "id=review-prompt" in html and "<details><summary>Developer prompt</summary>" in html
    src = re.search(r"<textarea id=review-prompt-src[^>]*>(.*?)</textarea>", html, re.S).group(1)
    assert src == "You are planning a **small** board.\n\n## Deliverable 1\n- schematic plan\n"
    (d / "00_intent/r8/review_prompt.md").unlink()
    _, without_prompt = generate("SimpleBoard", capsys)
    assert "id=implementation-plan" in without_prompt and "id=review-answer" in without_prompt


def test_simple_state_diagram_and_labeled_assets(tmp_path, monkeypatch, capsys):
    cfg = {"layout": "simple", "content_dir": "00_intent/r8",
           "state": {"target": "r8 <plan>", "implemented": "r7.3 checkpoint", "readiness": "Not ready to order",
                     "evidence_date": "2026-09-30", "note": "Checks not rerun & no certification"},
           "diagram": "00_intent/r8/architecture.svg", "step_assets": {
               "schematic": [{"label": "r7.3 existing schematic", "path": "reports/legacy schematic.pdf",
                              "note": "Legacy reference; not r8"}],
               "pcb": [{"label": "r7.3 board image", "path": "reports/legacy.svg"},
                              {"label": "r8 board missing", "path": "reports/r8.kicad_pcb"}]}}
    d = simple_board(tmp_path, monkeypatch, cfg=cfg)
    svg = '<svg xmlns="http://www.w3.org/2000/svg"><text>Concept</text></svg>'
    (d / cfg["diagram"]).write_text(svg, encoding="utf-8")
    (d / "reports/legacy.svg").write_text(svg, encoding="utf-8")
    (d / "reports/legacy schematic.pdf").write_bytes(b"%PDF-fixture")
    (d / "00_intent/r8/architecture.md").write_text("[Board](#placement) [Sheets](#schematics)", encoding="utf-8")
    _, html = generate("SimpleBoard", capsys)
    assert 'data-layout="simple"' in html
    assert 'href="#pcb"' in html and 'href="#schematic"' in html
    assert 'href="#placement"' not in html and 'href="#schematics"' not in html
    assert "Current target</dt><dd>r8 &lt;plan&gt;" in html and "Implemented baseline</dt><dd>r7.3 checkpoint" in html
    assert "Evidence date</dt><dd>2026-09-30" in html and "Checks not rerun &amp; no certification" in html
    assert "not a test result or release certification" in html
    assert "Conceptual architecture — not a schematic" in html
    assert html.count('src="data:image/svg+xml;base64,') == 2 and svg not in html
    assert 'href="../reports/legacy%20schematic.pdf">r7.3 existing schematic</a>' in html
    assert "Legacy reference; not r8" in html and "Not written yet: <code>reports/r8.kicad_pcb</code>" in html
    assert "These links do not establish release readiness" in html


@pytest.mark.parametrize("extra", [
    {"content_dir": "/outside"}, {"content_dir": "\\\\host\\share"}, {"content_dir": 2},
    {"diagram": "../outside.svg"}, {"diagram": "/outside.svg"}, {"diagram": "C:\\outside.svg"},
    {"diagram": "https://example.com/a.svg"}, {"diagram": "00_intent/r8/code.html"},
    {"state": "ready"}, {"state": {"target": False}}, {"state": {"certified": "yes"}},
    {"step_assets": []}, {"step_assets": {"review": []}},
    {"step_assets": {"schematic": [{"label": "x", "path": "../outside.pdf"}]}},
    {"step_assets": {"schematic": [{"label": "x", "path": "reports/x.pdf", "note": 1}]}},
])
def test_simple_config_rejects_unsafe_or_ambiguous_assets(tmp_path, monkeypatch, extra):
    d = simple_board(tmp_path, monkeypatch, cfg={"layout": "simple", **extra})
    with pytest.raises(ValueError):
        rr.dashboard_config(d)


def test_design_path_rejects_symlink_escape(tmp_path):
    d = tmp_path / "design"
    d.mkdir()
    outside = tmp_path / "private.svg"
    outside.write_text("private")
    try:
        (d / "diagram.svg").symlink_to(outside)
    except OSError:
        pytest.skip("This host does not grant symlink creation")
    with pytest.raises(ValueError, match="outside the design"):
        rr.design_path(d, "diagram.svg", "diagram")


def run_dashboard_js(script):
    """Exercise our small browser handlers without a browser dependency or real clipboard."""
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node is needed to execute the dashboard JavaScript regression")
    result = subprocess.run([node, "-"], input=script, capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("layout,old,wanted", [("simple", "placement", "pcb"),
                                              ("simple", "schematics", "schematic"),
                                              ("full", "placement", "placement"),
                                              ("full", "schematics", "schematics")])
def test_tab_navigation_old_hash_click_and_storage(layout, old, wanted):
    keys = [k for k, _ in (rr.SIMPLE_TABS if layout == "simple" else rr.TABS)]
    setup = r'''
const assert=require("node:assert/strict");
const keys=KEYS, layout=LAYOUT, old=OLD, wanted=WANTED;
let saved=null, listeners={}, winListeners={}, elements={};
const tabs=keys.map(k=>{
  let t={attrs:{"data-tab":k,"aria-controls":"panel-"+k},getAttribute(n){return this.attrs[n]},
    setAttribute(n,v){this.attrs[n]=v},addEventListener(n,f){this[n]=f},focus(){}};
  elements["panel-"+k]={id:"panel-"+k,hidden:true,tagName:"DIV",parentElement:null,
    closest(){return this},getAttribute(n){return n==="data-tab"?k:null},scrollIntoView(){}};
  return t;
});
const bar={getAttribute(n){return n==="data-layout"?layout:"test"}};
global.location={hash:"#"+old,pathname:"/dashboard.html",search:""};
global.history={replaceState(_a,_b,s){location.hash=s.startsWith("#")?s:""}};
global.CustomEvent=function(n,args){this.type=n;this.detail=args.detail};
global.window={localStorage:{setItem(_k,v){saved=v},getItem(){return saved}},
  addEventListener(n,f){winListeners[n]=f}};
global.document={querySelectorAll(){return tabs},querySelector(){return bar},getElementById(n){return elements[n]},
  addEventListener(n,f){listeners[n]=f},dispatchEvent(){}};
'''.replace("KEYS", json.dumps(keys)).replace("LAYOUT", json.dumps(layout)).replace("OLD", json.dumps(old)).replace("WANTED", json.dumps(wanted))
    checks = r'''
assert.equal(elements["panel-"+wanted].hidden,false,"legacy hash selects the correct tab");
assert.equal(saved,wanted,"remembered tab uses the canonical key");
for(const event of [{ctrlKey:true},{metaKey:true},{button:1}]) {
  event.preventDefault=()=>{throw new Error("modified tab click must keep native link behavior")};
  tabs[0].click(event);
  assert.equal(saved,wanted,"modified tab clicks leave current tab unchanged");
}
tabs[0].click();
location.hash="#"+old; winListeners.hashchange();
assert.equal(elements["panel-"+wanted].hidden,false,"hash changes stay usable");
if(layout==="simple") {
  tabs[0].click();
  listeners.click({target:{closest(){return {getAttribute(){return "#"+old}}}}});
  assert.equal(elements["panel-"+wanted].hidden,false,"in-page old links reveal the simple panel");
}
'''
    run_dashboard_js(setup + rr.TABS_JS + checks)


@pytest.mark.parametrize("clipboard", [True, False])
def test_collapsed_prompt_copy_exact_text(clipboard):
    setup = r'''
const assert=require("node:assert/strict");
let copied=null, handler=null, status={textContent:""};
const src={value:"exact developer prompt\n\n- one\n",hidden:true,select(){copied=this.value}};
const button={parentElement:{querySelector(){return status}},getAttribute(){return "source"},
  addEventListener(_n,f){handler=f}};
global.document={querySelectorAll(){return [button]},getElementById(){return src},execCommand(){return true}};
Object.defineProperty(global,"navigator",{value:{clipboard:CLIPBOARD?{writeText(t){copied=t;return Promise.resolve()}}:null}});
'''.replace("CLIPBOARD", json.dumps(clipboard))
    run_dashboard_js(setup + rr.ds.COPY_JS + r'''
handler();
Promise.resolve().then(()=>{assert.equal(copied,src.value);assert.equal(src.hidden,true);assert.equal(status.textContent,"Copied")});
''')


# ------------------------------------------------------------------ revision identity (r8 Phase A)
def identity_board(tmp_path, monkeypatch, **fields):
    """simple_board + 00_intent/active.json (target r8.0) + a root schematic whose own title block says r7.3."""
    cfg = {"layout": "simple", "revision": "r8.0", "content_dir": "00_intent/r8", "tabs": SIMPLE_KEYS}
    cfg.update(fields)
    d = simple_board(tmp_path, monkeypatch, cfg=cfg)
    i = d / "00_intent"
    (i / "circuit_spec_r8.md").write_text("# s\n\nRevision r8.0 (2026-09-30, active): t.\n", encoding="utf-8")
    (i / "change_manifest_r8_0.json").write_text(json.dumps({"revision": "r8.0"}), encoding="utf-8")
    (i / "active.json").write_text(json.dumps({
        "schema": "echoes.pcb.active_intent/1", "target_revision": "r8.0", "spec": "00_intent/circuit_spec_r8.md",
        "manifest": "00_intent/change_manifest_r8_0.json", "requirements": ["00_intent/r8/architecture.md"]}),
        encoding="utf-8")
    (d / "02_circuit").mkdir()
    (d / "02_circuit" / "SimpleBoard.kicad_sch").write_text('(kicad_sch (title_block (rev "r7.3")))\n', encoding="utf-8")
    return d


def test_simple_header_shows_target_built_and_readiness_separately(tmp_path, monkeypatch, capsys):
    identity_board(tmp_path, monkeypatch, target_revision="r8.0", built_revision="r7.3", order_readiness="none")
    _, html = generate("SimpleBoard", capsys)
    head = re.search(r"<header>.*?</header>", html, re.S).group(0)
    assert re.findall(r"<span class=revid[^>]*>([^<]*)<b>([^<]*)</b>", head) == [
        ("Target ", "r8.0"), ("Built ", "r7.3"), ("Order readiness ", "none")]
    assert "02_circuit/SimpleBoard.kicad_sch title rev" in head and "Revision <b>" not in head


def test_simple_header_built_label_comes_from_the_artifact(tmp_path, monkeypatch, capsys):
    """(b) a built r7.3 artifact cannot be labelled r8: without built_revision the header still says r7.3 (the
    artifact's binding, not the target); a dashboard.json claiming r8.0 fails loudly instead of rendering."""
    d = identity_board(tmp_path, monkeypatch, target_revision="r8.0", order_readiness="none")
    _, html = generate("SimpleBoard", capsys)
    assert "Built <b>r7.3</b>" in html and "Built <b>r8.0</b>" not in html
    p = d / "08_review_gate" / "dashboard.json"
    for bad, needle in (({"built_revision": "r8.0"}, "build artifacts say"),
                        ({"target_revision": "r9.0"}, "contradicts 00_intent/active.json")):
        p.write_text(json.dumps(dict(json.loads(p.read_text(encoding="utf-8")), **bad)), encoding="utf-8")
        with pytest.raises(ValueError, match=needle):
            rr.main(["--design", "SimpleBoard"])
        p.write_text(json.dumps({k: v for k, v in json.loads(p.read_text(encoding="utf-8")).items() if k not in bad}),
                     encoding="utf-8")
    p.write_text(json.dumps(dict(json.loads(p.read_text(encoding="utf-8")), order_readiness="")), encoding="utf-8")
    with pytest.raises(ValueError, match="order_readiness"):
        rr.dashboard_config(d)


# ------------------------------------------------------------------ simple layout: Schematic viewer (r8.0)
def test_simple_schematic_tab_carries_the_source_bound_viewer(tmp_path, monkeypatch, capsys):
    """The Schematic tab keeps the step markdown first, then the full layout's viewer: large bound sheets, zoom /
    pan dialog, sheet data for part selection and pin layers, the group selector and the copy control script."""
    from test_schematics_dashboard import fixture_progress
    d = simple_board(tmp_path, monkeypatch)
    progress = fixture_progress(d)
    progress["revision"] = "r8.0"
    for v in progress["views"]:
        v["revision"] = "r8.0"
        src = d / v["source"]
        src.write_bytes(b'(kicad_sch (paper "A4") (title_block (rev "r8.0")))')
        v["source_sha256"] = hashlib.sha256(src.read_bytes()).hexdigest()
    progress["group_titles"] = {"navigation": "GNSS + IMU + NFC", "bogus": "ignored"}
    progress["detail"] = "Sheets </script><b>bound</b>"
    (d / "reports" / "schematic_progress.json").write_text(json.dumps(progress), encoding="utf-8")
    _, html = generate("SimpleBoard", capsys)
    panel = re.search(r"id=panel-schematic .*?(?=<div class=tp role=tabpanel id=panel-pcb)", html, re.S).group(0)
    assert panel.index("id=step-schematic") < panel.index("id=sheets")          # markdown first, drawings below
    assert panel.count('class="sheet schematic-large"') == 3 and "data:image/svg+xml;base64," in panel
    assert re.findall(r'data-schematic-group="([^"]+)"', panel) == ["controller", "power", "navigation"]
    assert ">GNSS + IMU + NFC</button>" in panel and ">ESP32 + USB + buttons</button>" in panel and "bogus" not in panel
    assert "Sheets &lt;/script&gt;&lt;b&gt;bound&lt;/b&gt;" in panel
    assert "id=parts-explained" in panel                     # the part cards (here: their explicit empty state)
    # one viewer dialog, the sheet data (no raw </script> inside) and the scripts it needs
    assert html.count("<div id=vw class=vw hidden") == 1 and html.count('id=sheet-data>') == 1
    data = re.search(r'id=sheet-data>(.*?)</script>', html, re.S).group(1)
    assert "</" not in data and len(json.loads(data)) == 3
    for js in ("Copy part name", "history.replaceState(null,\"\",\"#schematics/\"+key)", "echoes.dashboard.pe.beginner.v1"):
        assert js in html, js
    assert html.index("function partTitle(m)") < html.index("echoes.dashboard.tab.v1.")   # tabs script stays last
    assert "approved" not in html.lower()


def test_simple_schematic_tab_without_progress_has_no_viewer(tmp_path, monkeypatch, capsys):
    simple_board(tmp_path, monkeypatch)
    _, html = generate("SimpleBoard", capsys)
    assert "id=sheet-data" not in html and "<div id=vw" not in html and "id=sheets" not in html


def test_pending_physical_is_open_and_nothing_claims_all_closed(sb, capsys):
    """The fixture register has S-01 `pending_physical` (blocks fabrication): it is open until a bench test, so the
    page must neither call it closed nor claim that every safety item or review finding is closed / fixed."""
    with_catch_up_data(sb)
    _, html = generate(D, capsys)
    safety = re.search(r"<section id=safety>(.*?)</section>", html, re.S).group(1)
    assert "open, needs a bench test" in safety
    assert "closed by a bench test" not in html
    assert "0 of 3 safety items closed (mitigated); 3 open, 1 of them waiting for a bench test." in safety
    progress = re.search(r"<section id=progress>(.*?)</section>", html, re.S).group(1)
    assert "0 of 3 findings are recorded as closed; 3 are open or have no recorded status." in progress
    assert "are fixed" not in html and "All 3" not in html


def test_all_closed_only_when_every_status_is_closed():
    assert rr.safety_counts_line([{"status": "mitigated"}, {"status": "mitigated"}]) == \
        "All 2 safety items are closed (mitigated)."
    assert rr.safety_counts_line([{"status": "mitigated"}, {"status": "pending_physical"}]).startswith("1 of 2 ")
    assert rr.findings_counts_line([{"groups": [{"status": "closed"}, {"resolved": True}]}]) == \
        "All 2 findings are recorded as closed."
    assert rr.findings_counts_line([{"groups": [{"status": "closed"}, {"verdict": "confirmed"}]}]).startswith("1 of 2 ")
    assert rr.findings_counts_line([]) == ""


def test_finding_explicit_status_wins_over_resolved_flag():
    assert rr.findings_counts_line([{"groups": [{"status": "open", "resolved": True}]}]) == \
        "0 of 1 findings are recorded as closed; 1 are open or have no recorded status."
    assert rr.findings_counts_line([{"groups": [{"status": "closed", "resolved": False}]}]).startswith("0 of 1 ")
    assert rr.findings_counts_line([{"groups": [{"resolved": True}, {"status": "fixed"}]}]) == \
        "All 2 findings are recorded as closed."
