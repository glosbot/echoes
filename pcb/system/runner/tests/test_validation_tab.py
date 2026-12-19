"""Validation tab (brief  section 5): cards from reports/validation.json, simulation-case ingestion, the
stale rule against the current circuit_spec revision, the tab order, product-only decisions and the r7.1 ledger entry."""
import hashlib
import json
import pathlib
import re
import sys

import pytest

RUNNER = pathlib.Path(__file__).resolve().parents[1]
for _p in (str(RUNNER.parent), str(RUNNER)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import dashboard_sections as ds  # noqa: E402
import review_report as rr  # noqa: E402
import validation_tab as vt  # noqa: E402

REAL = RUNNER.parents[1] / "ExampleMainPCB"


def card(cid, status, rev=None, files=(), **kw):
    c = {"id": cid, "question": "Q %s <b>?" % cid, "expected": {"text": "ok", "limits": ["CHG.BAT_absmin", "NOPE.x"]},
         "method": "calculation", "status": status, "result": {"text": "r", "numbers": {"I": "1 mA"}, "margin": "2 mA"},
         "plot": None, "evidence": {"revision": rev, "files": list(files)}, "uncertainty": "u", "next_action": "n",
         "updated": "2026-09-29"}
    c.update(kw)
    return c


def board(tmp_path, cases=True):
    d = tmp_path / "pcb" / "VBoard"
    (d / "00_intent").mkdir(parents=True)
    (d / "reports").mkdir()
    (d / "00_intent" / "circuit_spec_r7.md").write_text("# VBoard, r7.1\n\nRevision r7.1 (2026-09-29): test.\n",
                                                        encoding="utf-8")
    (d / "00_intent" / "circuit_spec_r6.md").write_text("# old\n\nRevision r6.12\n", encoding="utf-8")
    (d / "reports" / "r7_limits.json").write_text(json.dumps({"limits": [
        {"id": "CHG.BAT_absmin", "value": -0.3, "unit": "V", "source": "TI", "page": "5"}]}), encoding="utf-8")
    ev = d / "reports" / "model.py"
    ev.write_text("x = 1\n", encoding="utf-8")
    good = {"path": "reports/model.py", "sha256": hashlib.sha256(ev.read_bytes()).hexdigest()}
    cards = [card("plan", "planned"), card("done", "completed", "r7.1", [good]),
             card("old", "completed", "r7.0", [good]), card("moved", "completed", "r7.1",
                                                            [{"path": "reports/model.py", "sha256": "0" * 64}]),
             card("norev", "completed", None), card("bad", "failed", "r7.1"),
             {"id": "half", "question": "incomplete", "status": "completed", "method": "guess"}]
    (d / "reports" / "validation.json").write_text(json.dumps({"schema": "echoes.pcb.validation/1", "updated": "t",
                                                               "cards": cards}), encoding="utf-8")
    if cases:
        cdir = d / "reports" / "simulation" / "cases"
        cdir.mkdir(parents=True)
        base = {"schema": "echoes.pcb.sim_case/1", "question": "Rail holds?", "model_provenance": "TI model",
                "tool": "ngspice", "params": {"step": "1 A"}, "inputs_sha256": "ab" * 32, "plot": None,
                "limitations": "ideal battery"}
        (cdir / "a.json").write_text(json.dumps(dict(base, id="rail", circuit_rev="r7.1", result={
            "status": "pass", "numbers": {"min": "3.1 V"}, "limit_ids": ["CHG.BAT_absmin"]})), encoding="utf-8")
        (cdir / "b.json").write_text(json.dumps(dict(base, id="blk", circuit_rev="r7.1", result={
            "status": "blocked", "reason": "no vendor model for U2"})), encoding="utf-8")
        (cdir / "c.json").write_text(json.dumps(dict(base, id="oldsim", circuit_rev="r7.0", result={
            "status": "fail"})), encoding="utf-8")
        (cdir / "d.json").write_text("{not json", encoding="utf-8")
    return d


def shown(m):
    return {c["id"]: c["shown"] for c in m["cards"] + m["sim_cards"]}


def test_cards_status_and_stale_rule(tmp_path):
    d = board(tmp_path)
    m = vt.load(d)
    assert m["spec_rev"] == "r7.1"                                     # the newest spec, not r6
    st = shown(m)
    assert st["plan"] == "planned" and st["done"] == "completed" and st["bad"] == "failed"
    assert st["old"] == "stale" and st["moved"] == "stale" and st["norev"] == "stale"
    assert st["half"] == "stale"                  # incomplete record claiming completed without evidence: never completed
    html = vt.section(m)
    assert "evidence is for r7.0; the current circuit_spec is r7.1" in html
    assert "evidence file changed since the card was written" in html
    assert "Card record problem: missing: expected" in html and "unknown method" in html
    assert "Q plan &lt;b&gt;?" in html and "<b>?" not in html.replace("<b>?</b>", "")   # escaped
    assert "not in reports/r7_limits.json" in html and "TI p.5" in html
    assert "Simulated is not measured" in html and "safe to manufacture" in html
    for s in vt.OWNER_STATUSES:
        assert 'class="vs %s"' % s in html                            # the legend lists the four owner statuses
    assert 'class="vs stale"' not in html and "STALE" not in html     #stale is internal only


def test_simulation_cases_ingested(tmp_path):
    m = vt.load(board(tmp_path))
    st = shown(m)
    assert st["sim:rail"] == "completed" and st["sim:blk"] == "blocked" and st["sim:oldsim"] == "stale"
    assert st["sim:d"] == "blocked"                                    # unreadable file: loud, never silent
    html = vt.section(m)
    assert "Blocked: no vendor model for U2" in html and 'id="validation-sim_rail"' in html
    assert "ngspice" in html and "ideal battery" in html
    assert "not a readable echoes.pcb.sim_case/1 file" in html


def test_missing_inputs_are_loud(tmp_path):
    d = board(tmp_path, cases=False)
    (d / "reports" / "validation.json").unlink()
    html = vt.section(vt.load(d))
    assert "reports/validation.json is missing" in html and "No simulation cases folder" in html


def test_tab_order_and_validation_panel(tmp_path, monkeypatch, capsys):
    board(tmp_path)
    monkeypatch.setenv("ECHOES_REPO_ROOT", str(tmp_path))
    capsys.readouterr()
    assert rr.main(["--design", "VBoard"]) == 0
    html = (tmp_path / "pcb" / "VBoard" / "08_review_gate" / "dashboard.html").read_text(encoding="utf-8")
    assert [k for k, _ in rr.TABS] == ["architecture", "schematics", "validation", "review", "placement",
                                       "revisions"]                   #no BOM tab
    tabs = re.findall(r'role=tab id="tab-(\w+)"', html)
    assert tabs[:3] == ["architecture", "schematics", "validation"] and tabs[-1] == "revisions"
    assert dict(rr.TABS)["validation"] == "Your decisions &amp; validation"
    panel = html[html.index("id=panel-validation"):html.index("id=panel-review")]
    assert 'id="validation-done"' in panel and 'id="validation-sim_rail"' in panel
    vcards = panel.count('<article class="vcard')                     # a reply box under every validation card
    assert vcards >= 2 and panel.count("<textarea") == vcards + panel.count('<article id="question-')
    assert 'data-reply-key="validation:done"' in panel
    #badges = owner actions only; stale is internal: muted card, last status, grey note, no STALE
    tab = re.search(r'id="tab-validation"[^>]*>(.*?)</a>', html).group(1)       # tab_bar renders <a role=tab> links
    assert "tb w" not in tab and "failed or stale" not in html and "&#10007;" not in tab
    assert "STALE" not in panel and 'class="vs stale"' not in panel and "Stale" not in panel
    assert panel.count(" vold\"") == 5 and "re-check pending</p>" in panel   # old, moved, norev, half + sim oldsim
    assert 'id="validation-bad" data-vf-wait=0 data-vf-red=1 data-vf-acc=0>' in panel      # a current failure is Red
    assert 'id="validation-sim_oldsim" data-vf-wait=0 data-vf-red=0 data-vf-acc=0>' in panel   # stale is never counted as red
    assert 'class="vcard st-blocked vold" id="validation-half"' in panel      # incomplete: never shown completed
    assert "evidence from r7.0, re-check pending</p>" in panel                               # sim oldsim
    # filter bar: plain buttons, default All when nothing waits, data attributes on every card
    bar = panel[panel.index("<div id=vfilter"):panel.index("</div>", panel.index("<div id=vfilter"))]
    assert 'data-default="all"' in bar and [b for b in re.findall(r'data-vf="(\w+)"', bar)] == ["wait", "red", "acc", "all"]
    assert ">Accepted errors</button>" in bar and 'm=="acc"' in html
    assert ">Needs my reply</button>" in bar and ">Red</button>" in bar and ">All</button>" in bar and "class=vfn" in bar
    assert panel.count('<article class="vcard') == panel.count("data-vf-wait=0 data-vf-red=")
    assert "echoes.dashboard.vfilter.v1." in html and 'n+" shown"' in html
    assert "approved" not in html.lower()


def test_decisions_product_choices_and_manifest_items():
    items = [{"id": "O1", "title": "t", "question": "q", "dashboard": {"section": "product", "status": "Waiting",
              "title": "Cold charging", "question": "q", "why": "w", "next": "n",
              "options": [{"text": "a", "consequence": "no parts", "recommended": True}]}},
             {"id": "A01", "title": "old", "question": "q", "dashboard": {"section": "history", "status": "done",
              "title": "Antenna", "question": "q", "why": "w", "next": "n", "options": []}}]
    mq = ds.manifest_questions([{"_file": "change_manifest_r7_2.json", "open_for_owner": [
        {"id": "L1", "kind": "product trade-off", "question": "LED cap?", "manager_default": "20 %"},
        {"id": "O2", "kind": "record housekeeping (manager)", "question": "x"},
        {"id": "O1", "kind": "product trade-off", "question": "dup"}]}], {"O1", "A01"})
    assert [q["id"] for q in mq] == ["L1"]
    html = ds.questions(items, mq)
    assert html.index('id="question-O1"') < html.index('id="question-L1"') < html.index("class=qhist") < \
        html.index('id="question-A01"')
    assert "Consequence: no parts" in html and "Suggested: 20 %" in html and "change_manifest_r7_2.json" in html


def test_revisions_ledger_has_the_r7_1_entry():
    """Checks one design's own revisions ledger. That design is not part of this repository, so the test skips here;
    it runs again wherever `pcb/ExampleMainPCB/reports/dashboard_revisions.json` exists."""
    if not (REAL / "reports" / "dashboard_revisions.json").is_file():
        pytest.skip("design-owned data not shipped: %s/reports/dashboard_revisions.json" % REAL.name)
    led = json.loads((REAL / "reports" / "dashboard_revisions.json").read_text(encoding="utf-8"))
    entry = next(e for e in led["entries"] if "r7.1" in e["title"])
    for text in ("Q14", "15-45 C", "300 mA", "research-board-pcb-pre-simplification-20260924", "e9015b9",
                 "uncommitted"):
        assert text in entry["detail"], text
    # the ledger's checkpoint field moves with each real git checkpoint (r7.3: 839f18f,)
    assert led["checkpoint"]["commit"].startswith("839f18f")
    assert "r7.1 circuit pass one" in ds.revisions(led)


def test_red_filter_kinds():
    """Red = limit shortfall or safety item; "(not electrical safety)" is not one."""
    assert ds.is_red({"kind": "limit shortfall (margin rule)"}) and ds.is_red({"kind": "safety item"})
    assert not ds.is_red({"kind": "product trade-off (not electrical safety)"}) and not ds.is_red({"kind": "CAD"})
    html = ds.questions([{"id": "L9", "title": "t", "question": "q", "kind": "limit shortfall"}], waiting=1)
    assert '<article id="question-L9" data-vf-wait=1 data-vf-red=1 data-vf-acc=0>' in html


def test_error_accepted_validation_card(tmp_path):
    """a failed card linked (owner_item) to an item he answered is "Error - accepted" (amber), keeps its
    result, quotes his answer, says "formal record pending", and is counted apart from Failed."""
    d = board(tmp_path, cases=False)
    j = json.loads((d / "reports" / "validation.json").read_text(encoding="utf-8"))
    j["cards"].append(card("usb", "failed", "r7.1", owner_item="D14b"))
    j["cards"].append(card("open", "failed", "r7.1", owner_item="D99"))        # linked but unanswered: stays red
    (d / "reports" / "validation.json").write_text(json.dumps(j), encoding="utf-8")
    ans = {"D14b": {"id": "D14b", "kind": "exception", "waiting": False, "answer": "ok <for> v0", "answered": "2026-09-29"},
           "D99": {"id": "D99", "kind": "exception", "waiting": True}}
    html = vt.section(vt.load(d), ans)
    acc = html[html.index('id="validation-usb"'):html.index("</article>", html.index('id="validation-usb"'))]
    assert 'class="vcard st-acc" id="validation-usb" data-vf-wait=0 data-vf-red=0 data-vf-acc=1>' in html
    assert '<span class="vs acc">Error \u2013 accepted</span>' in acc and "<b>Result:</b> r" in acc
    assert "Accepted by you 2026-09-29:</b> ok &lt;for&gt; v0" in acc and "formal record pending" in acc
    assert 'id="validation-open" data-vf-wait=0 data-vf-red=1 data-vf-acc=0>' in html
    assert 'id="validation-bad" data-vf-wait=0 data-vf-red=1 data-vf-acc=0>' in html        # no owner_item: red
    assert "Failed <b>2</b>" in html and "Error \u2013 accepted <b" in html and html.count('class="vs acc"') == 2
    rec = d / "reports" / "decisions"
    rec.mkdir()
    (rec / "x.json").write_text(json.dumps({"kind": "exception_accept", "scope": {"subject": {"id": "D14b"}}}),
                                encoding="utf-8")
    assert "formal record pending" not in vt.section(vt.load(d), ans)


def test_red_filter_excludes_accepted_errors():
    """An answered error item (Red kind, or blocks names a G8 row / safety item) is "Error - accepted": acc=1, red=0."""
    items = [{"id": "J1", "title": "t", "question": "q", "kind": "limit shortfall (margin rule)", "waiting": False,
              "answer": "fine for v0", "answered": "2026-09-29", "blocks": "safety register S-08"},
             {"id": "D26", "title": "t", "question": "q", "kind": "ruling", "waiting": False, "answer": "yes",
              "blocks": "G8 row R09"},
             {"id": "L9", "title": "t", "question": "q", "kind": "limit shortfall"},
             {"id": "O1", "title": "t", "question": "q", "kind": "product trade-off (not electrical safety)",
              "waiting": False, "answer": "a", "blocks": "nothing now"}]
    html = ds.questions(items, formal={"R09"})
    assert '<article id="question-J1" data-vf-wait=0 data-vf-red=0 data-vf-acc=1>' in html
    assert '<article id="question-D26" data-vf-wait=0 data-vf-red=0 data-vf-acc=1>' in html
    assert '<article id="question-L9" data-vf-wait=1 data-vf-red=1 data-vf-acc=0>' in html
    assert '<article id="question-O1" data-vf-wait=0 data-vf-red=0 data-vf-acc=0>' in html
    assert html.count('<span class="ds acc">Error \u2013 accepted</span>') == 2
    assert html.count("formal record pending") == 1                # D26 has a record naming its G8 row R09


def test_plain_title_and_plain_words(tmp_path):
    """Optional plain_title (heading; the technical question moves inside) and plain ("In plain words")."""
    d = board(tmp_path)
    (d / "reports" / "simulation" / "cases" / "e.json").write_text(json.dumps({
        "schema": "echoes.pcb.sim_case/1", "id": "pl", "question": "V(out) > 3.1 V at 1 A step?", "circuit_rev": "r7.1",
        "plain_title": "Does the light stay steady?", "plain": "The LEDs do not flicker.",
        "result": {"status": "pass"}}), encoding="utf-8")
    html = vt.section(vt.load(d))
    c = html[html.index('id="validation-sim_pl"'):html.index("</article>", html.index('id="validation-sim_pl"'))]
    assert ("<h3>Does the light stay steady?</h3><p class=vplain><b>In plain words:</b> The LEDs do not flicker.</p>"
            "<p class=vtq><b>Technical question:</b> V(out) &gt; 3.1 V at 1 A step?</p>") in c
    r = html[html.index('id="validation-sim_rail"'):html.index("</article>", html.index('id="validation-sim_rail"'))]
    assert "<h3>Rail holds?</h3>" in r and "In plain words" not in r and "Technical question" not in r


def test_sim_group_renders_as_one_card(tmp_path):
    """Owner request: result.json cards sharing `group.id` are ONE card (group title + plain, worst member
    status, one line per member, one reply box); a group of one stays a plain card; no doubled "Result:" prefix."""
    d = board(tmp_path)
    grp = {"id": "refg", "title": "Group title <x>", "plain": "Both checks, in plain words."}
    base = {"schema": "echoes.pcb.sim_case/1", "question": "Model matches?", "circuit_rev": "r7.1",
            "generated": "2026-09-29T19:12:19", "limitations": "digitized"}
    for cid, st, g in (("m1", "fail", grp), ("m2", "pass", grp), ("solo", "pass", dict(grp, id="solo"))):
        f = d / "reports" / "simulation" / "results" / cid / "result.json"
        f.parent.mkdir(parents=True)
        f.write_text(json.dumps(dict(base, id=cid, plain_title="Member %s" % cid, group=g, result={
            "status": st, "numbers": {"x": 1}, "text": "Result: %s: 1 us, TI 2 us" % st})), encoding="utf-8")
    m = vt.load(d)
    st = shown(m)
    assert st["group:refg"] == "failed" and "sim:m1" not in st and st["sim:solo"] == "completed"
    assert vt.counts(m)["failed"] == 2                                  # "bad" + the group, the group counted once
    html = vt.section(m)
    assert html.count("<h3>Group title &lt;x&gt;</h3>") == 1 and html.count("</b> Both checks, in plain words.</p>") == 1
    assert 'data-reply-plain="Both checks, in plain words."' in html     # the copy text carries it too
    assert html.count('data-reply-id="group:refg"') == 1 and 'data-reply-id="sim:m1"' not in html
    assert html.count('id="validation-group_refg"') == 1
    assert 'id="validation-sim_m1"' in html and "Member m2" in html and "fail: 1 us, TI 2 us" in html
    assert "Result: Result" not in html and "Result:</b> Result" not in html
    assert "updated 2026-09-29 19:12" in html
