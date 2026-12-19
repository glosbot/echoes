"""Validation tab: one card per engineering question, with its evidence status (brief, section 5).

Inputs under <Design>/:
  reports/validation.json            schema echoes.pcb.validation/1 (manager/engineer-kept cards, see DASHBOARD.md)
  reports/simulation/cases/*.json and reports/simulation/results/<id>/result.json (run_sim.py; folders starting with _ are
  superseded and skipped)    schema echoes.pcb.sim_case/1 (simulation engineer); every file becomes a card
  reports/r7_limits.json             acceptance-limit ids cited by the cards (value, unit, source)
  00_intent/active.json              the ACTIVE target_revision + spec (pcbsys.active_intent) is the CURRENT revision;
                                     only a design without active.json falls back to the newest circuit_spec_r*.md

Status comes from evidence only. A card whose evidence revision differs from the current spec revision, whose bound
evidence file changed or went missing, or that claims a result without a revision, is stale internally (shown ==
"stale"); the owner sees it muted with its last known status and a grey "re-check pending" note, never a STALE badge
and never in a countstale evidence is an engineering state, not his concern). A simulated result
is not a measurement and nothing here makes the board safe to manufacture. Reading a card records nothing.
"""
import base64
import hashlib
import html
import json
import pathlib
import re

import sys

SYS_DIR = pathlib.Path(__file__).resolve().parents[1]      # pcb/system: pcbsys.active_intent (stdlib only)
if str(SYS_DIR) not in sys.path:
    sys.path.insert(0, str(SYS_DIR))

import dashboard_sections as ds  # noqa: E402
from pcbsys import active_intent  # noqa: E402

E = html.escape
STATUSES = ("planned", "completed", "failed", "blocked", "stale")
METHODS = ("calculation", "simulation", "inspection", "bench")
REQUIRED = ("id", "question", "expected", "method", "status", "result", "evidence", "uncertainty", "next_action",
            "updated")
STATUS_WORD = {"planned": "Planned", "completed": "Completed", "failed": "Failed", "blocked": "Blocked",
               "stale": "STALE"}
STATUS_TEXT = {
    "planned": "not checked yet; the method is chosen",
    "completed": "the check was carried out on the current revision; read its result and margin",
    "failed": "the check shows the circuit misses the expectation",
    "blocked": "the check cannot run yet; the reason is on the card",
    "stale": "the evidence belongs to an older revision or changed files: it proves nothing about the current circuit"}
SIM_MAP = {"pass": "completed", "fail": "failed", "blocked": "blocked"}
_MIME = {".png": "image/png", ".svg": "image/svg+xml", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
PLOT_MAX = 1536 * 1024

CSS = """
.vt-legend{display:flex;flex-wrap:wrap;gap:8px 16px;margin:10px 0;font-size:13px}
.vt-legend span{display:inline-flex;gap:6px;align-items:baseline}
.vs{display:inline-block;font-size:11.5px;font-weight:600;border-radius:4px;padding:1px 7px;color:#fff;white-space:nowrap}
.vs.planned{background:var(--blk)} .vs.completed{background:var(--ok)} .vs.failed{background:var(--bad)}
.vs.blocked{background:var(--warn)} .vs.muted{background:var(--na);color:var(--mut)} .vs.acc{background:var(--accd)}
.vt-warn{font-weight:600;margin:8px 0}
.vcards{display:grid;gap:12px;margin-top:12px}
.vcard{border:1px solid var(--line);border-radius:8px;padding:12px 14px;background:var(--card);scroll-margin-top:64px}
.vcard.st-failed{border-color:var(--bad)} .vcard.st-blocked{border-color:var(--warn)} .vcard.st-acc{border-color:var(--accd)}
.vcard .vplain{font-size:14.5px} .vcard .vtq{font-size:13px;color:var(--mut)}
.vcard.vold{border-color:var(--line);color:var(--mut)} .vcard.vold h3{color:var(--mut)}
.vcard .vold-note{color:var(--mut);font-size:12px;margin:2px 0}
.vcard h3{margin:6px 0 4px;font-size:16px} .vcard .vk{font-size:12px;color:var(--mut);display:flex;gap:8px;
flex-wrap:wrap;align-items:center} .vcard p{margin:4px 0;font-size:14px}
.vcard details{margin-top:6px} .vcard summary{cursor:pointer;font-size:13px;color:var(--acc)}
.vcard dl{display:grid;grid-template-columns:minmax(0,9em) minmax(0,1fr);gap:4px 12px;font-size:13px;margin:8px 0}
.vcard dt{color:var(--mut)} .vcard dd{margin:0} .vcard ul{margin:2px 0;padding-left:18px}
.vcard table{border-collapse:collapse;font-size:12.5px;width:100%} .vcard td,.vcard th{border-bottom:1px solid
var(--line);padding:3px 6px;text-align:left;vertical-align:top}
.vcard .vwhy{color:var(--bad);font-size:13px;font-weight:600} .vcard img{max-width:100%;height:auto;
border:1px solid var(--line);border-radius:6px;background:#fff}
.vcard .vgm{list-style:none;padding:0;margin:8px 0} .vcard .vgm>li{border-top:1px solid var(--line);padding:6px 0;
font-size:14px}
@media (max-width:640px){.vcard dl{grid-template-columns:minmax(0,1fr)}}
"""


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _revkey(s):
    return tuple(int(x) for x in re.findall(r"\d+", str(s or "")))


def spec_revision(d):
    """(revision, spec file name) of the ACTIVE spec: 00_intent/active.json's target_revision + spec when the design
    declares one (an invalid declaration -> (None, reason), never a guess); only without active.json the newest
    00_intent/circuit_spec_r*.md by numeric revision ("Revision rX.Y" line, else the H1's trailing rX.Y)."""
    try:
        act = active_intent.load(d)
    except active_intent.ActiveIntentError as e:
        return None, str(e)
    if act is not None:
        return act["target_revision"], pathlib.PurePosixPath(act["spec"]).name
    specs = sorted((d / "00_intent").glob("circuit_spec_r*.md"), key=lambda p: _revkey(p.stem))
    if not specs:
        return None, "no 00_intent/circuit_spec_r*.md"
    p = specs[-1]
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as e:
        return None, "%s cannot be read (%s)" % (p.name, e)
    m = re.search(r"^Revision (r\d+(?:\.\d+)*)\b", text, re.M) or \
        re.search(r"\A#[^\n]*?\b(r\d+(?:\.\d+)+)\s*$", text, re.M)
    return (m.group(1), p.name) if m else (None, "%s names no revision" % p.name)


def _limits(d):
    j = None
    try:
        j = json.loads((d / "reports" / "r7_limits.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return {}
    return {x["id"]: x for x in (j.get("limits") or []) if isinstance(x, dict) and x.get("id")}


def _file_check(d, f):
    """(path, problem or None) of one evidence file {path, sha256?} relative to the design."""
    f = f if isinstance(f, dict) else {"path": f}
    rel = str(f.get("path") or "")
    if not rel or ".." in pathlib.PurePosixPath(rel).parts or ":" in rel:
        return rel or "?", "invalid evidence path"
    p = d / rel
    if not p.is_file():
        return rel, "evidence file missing"
    want = f.get("sha256")
    if want and _sha(p) != str(want).lower():
        return rel, "evidence file changed since the card was written"
    return rel, None


def _plot(d, rel, base=None):
    """(data URI or None, problem or None) of a plot path (relative to the design, else to `base`)."""
    if not rel:
        return None, None
    for root in (d, base):
        if root is None:
            continue
        p = root / str(rel)
        if p.is_file():
            mime = _MIME.get(p.suffix.lower())
            if not mime:
                return None, "plot %s is not an image (png / svg / jpg)" % rel
            if p.stat().st_size > PLOT_MAX:
                return None, "plot %s is over 1.5 MB: not embedded" % rel
            return "data:%s;base64,%s" % (mime, base64.b64encode(p.read_bytes()).decode()), None
    return None, "plot missing: %s" % rel


def _stale(card, spec_rev, d):
    """Reasons this card is STALE (empty = current). Planned cards carry no evidence and are never stale."""
    if card["status"] == "planned":
        return []
    ev = card.get("evidence") if isinstance(card.get("evidence"), dict) else {}
    why = []
    rev = ev.get("revision")
    if spec_rev is None:
        why.append("the current circuit_spec revision cannot be read")
    elif not rev:
        why.append("no evidence revision recorded")
    elif str(rev) != spec_rev:
        why.append("evidence is for %s; the current circuit_spec is %s" % (rev, spec_rev))
    for f in ev.get("files") or []:
        rel, prob = _file_check(d, f)
        if prob:
            why.append("%s: %s" % (prob, rel))
    return why


def _card(raw, spec_rev, d, source):
    """One normalised card: the raw fields + problems / effective status / stale reasons."""
    c = dict(raw) if isinstance(raw, dict) else {}
    probs = ["missing: " + k for k in REQUIRED if k not in c or c.get(k) in (None, "", [], {})]
    if c.get("method") and c["method"] not in METHODS:
        probs.append("unknown method %r" % c["method"])
    if c.get("status") and c["status"] not in STATUSES:
        probs.append("unknown status %r" % c["status"])
    c.setdefault("id", "?")
    c["source"] = source
    c["problems"] = probs
    if probs and c.get("status") not in STATUSES:
        c["status"] = "blocked"
    c["stale_why"] = _stale(c, spec_rev, d) if not probs or c.get("status") in STATUSES else []
    c["shown"] = "stale" if c["stale_why"] or c.get("status") == "stale" else c["status"]
    if probs and c["shown"] == "completed":
        c["shown"] = "blocked"                                  # an incomplete record never shows as completed
    return c


def _strip_result(t):
    """A result text without a leading "Result:" (the card already labels it)."""
    return re.sub(r"^(\s*result\s*:\s*)+", "", str(t or ""), flags=re.I)


WORST = ("failed", "blocked", "planned", "completed")        # a group card's status: the worst of its members


def _worst(sts):
    sts = [x for x in sts if x in WORST]
    return min(sts, key=WORST.index) if sts else "blocked"


def _group(cards):
    """Collapse sim cards that share result.json `group.id` into ONE group card (owner request); a group of
    one stays a plain card. The group card counts and filters as one; its members keep their own records."""
    out, grp = [], {}
    for c in cards:
        g = c.get("group")
        if not g:
            out.append(c)
            continue
        gid = str(g["id"])
        if gid not in grp:
            grp[gid] = {"id": "group:" + gid, "group": g, "members": [], "method": "simulation", "problems": [],
                        "stale_why": [], "source": c["source"]}
            out.append(grp[gid])
        grp[gid]["members"].append(c)
    for i, c in enumerate(out):
        ms = c.get("members")
        if ms is None:
            continue
        if len(ms) == 1:
            out[i] = ms[0]
            continue
        cur = [x["shown"] for x in ms if x["shown"] != "stale"]
        c["status"] = _worst([x.get("status") for x in ms])
        c["shown"] = _worst(cur) if cur else "stale"
        c["updated"] = max(str(x.get("updated") or "") for x in ms) or "not stated"
    return out


def _sim_card(path, j, spec_rev, d):
    """A sim_case JSON (echoes.pcb.sim_case/1) as a card; an unreadable one becomes a loud blocked card."""
    rel = path.relative_to(d).as_posix()
    if not isinstance(j, dict) or j.get("schema") != "echoes.pcb.sim_case/1":
        return _card({"id": "sim:" + path.stem, "question": "Simulation case %s" % path.name, "method": "simulation",
                      "status": "blocked"}, spec_rev, d, rel) | {
            "problems": ["not a readable echoes.pcb.sim_case/1 file"], "shown": "blocked", "stale_why": []}
    res = j.get("result") if isinstance(j.get("result"), dict) else {}
    raw = str(res.get("status") or res.get("verdict") or res.get("outcome") or res.get("result") or "").lower()
    status = SIM_MAP.get(raw)
    limit_ids = res.get("limit_ids") or res.get("limits") or res.get("limit_id") or []
    limit_ids = [limit_ids] if isinstance(limit_ids, str) else [x for x in limit_ids if isinstance(x, str)]
    why = res.get("reason") or res.get("blocked_reason") or res.get("why") or ""
    text = _strip_result(res.get("text") or res.get("summary") or "") or (
        (raw + "; the numbers are under Details") if raw else "")
    when = j.get("updated") or j.get("written") or j.get("generated") or j.get("date")
    grp = j.get("group") if isinstance(j.get("group"), dict) and j["group"].get("id") else None
    files = [{"path": rel}]
    card = {"id": "sim:" + str(j.get("id") or path.stem), "question": j.get("question"),
            "expected": {"text": "Acceptance limits cited by the simulation case.", "limits": limit_ids},
            "method": "simulation", "status": status or "blocked",
            "result": {"text": ("Blocked: " + str(why)) if status == "blocked" else text,
                       "numbers": res.get("numbers"), "margin": res.get("margin")},
            "plot": j.get("plot"),
            "plain_title": j.get("plain_title") or res.get("plain_title"), "plain": j.get("plain") or res.get("plain"),
            "evidence": {"revision": j.get("circuit_rev"), "files": files, "inputs_sha256": j.get("inputs_sha256"),
                         "tool": j.get("tool"), "model_provenance": j.get("model_provenance"),
                         "params": j.get("params")},
            "uncertainty": j.get("limitations") or "not stated in the case",
            "next_action": ("Unblock: " + str(why)) if status == "blocked" else "see the case file",
            "updated": str(when).replace("T", " ")[:16] if when else "not stated", "group": grp}
    c = _card(card, spec_rev, d, rel)
    if status is None:
        c["problems"].append("result status %r is not pass / fail / blocked" % raw)
        c["shown"] = "stale" if c["stale_why"] else "blocked"
    c["plot_base"] = path.parent
    return c


def load(d):
    """The tab's model: {spec_rev, spec_note, file, file_error, cards, sim_dir_exists, sim_errors, limits}."""
    d = pathlib.Path(d)
    spec_rev, spec_note = spec_revision(d)
    m = {"spec_rev": spec_rev, "spec_note": spec_note, "file": d / "reports" / "validation.json",
         "file_error": None, "cards": [], "sim_cards": [], "limits": _limits(d), "d": d}
    if not m["file"].is_file():
        m["file_error"] = "reports/validation.json is missing: no validation card is shown"
    else:
        try:
            j = json.loads(m["file"].read_text(encoding="utf-8"))
            if j.get("schema") != "echoes.pcb.validation/1":
                raise ValueError("schema is not echoes.pcb.validation/1")
            m["meta"] = {k: j.get(k) for k in ("updated", "note")}
            ids = set()
            for raw in j.get("cards") or []:
                c = _card(raw, spec_rev, d, "reports/validation.json")
                if c["id"] in ids:
                    c["problems"].append("duplicate card id")
                ids.add(c["id"])
                m["cards"].append(c)
        except (OSError, ValueError, UnicodeError, AttributeError) as e:
            m["file_error"] = "reports/validation.json cannot be read: %s" % e
    # sim cases: reports/simulation/cases/*.json (flat) and/or run_sim.py's reports/simulation/results/<id>/result.json
    sim = d / "reports" / "simulation" / "cases"
    res = d / "reports" / "simulation" / "results"
    m["sim_dir_exists"] = sim.is_dir() or res.is_dir()
    if m["sim_dir_exists"]:
        files = sorted(sim.glob("*.json")) if sim.is_dir() else []
        files += sorted(q for q in res.glob("*/result.json") if not q.parent.name.startswith("_")) if res.is_dir() else []
        for p in files:
            try:
                j = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError, UnicodeError):
                j = None
            m["sim_cards"].append(_sim_card(p, j, spec_rev, d))
        m["sim_cards"] = _group(m["sim_cards"])
    return m


def _plain(v):
    """Numbers / lists / dicts as short escaped HTML."""
    if v in (None, "", [], {}):
        return "<span class=muted>none recorded</span>"
    if isinstance(v, dict):
        return "<ul>%s</ul>" % "".join("<li><b>%s</b>: %s</li>" % (E(str(k)), _inline(x)) for k, x in v.items())
    if isinstance(v, list):
        return "<ul>%s</ul>" % "".join("<li>%s</li>" % _inline(x) for x in v)
    return E(str(v))


def _inline(v):
    if isinstance(v, (dict, list)):
        return E(json.dumps(v, ensure_ascii=False))
    return E(str(v))


def _limit_rows(ids, limits):
    rows = []
    for x in ids:
        lid = x.get("id") if isinstance(x, dict) else x
        row = limits.get(lid)
        if row is None:
            rows.append('<tr><td><code>%s</code></td><td colspan=2 class=vwhy>not in reports/r7_limits.json</td></tr>'
                        % E(str(lid)))
            continue
        rows.append('<tr><td><code>%s</code></td><td>%s %s%s</td><td>%s p.%s</td></tr>' % (
            E(lid), E(str(row.get("value"))), E(str(row.get("unit") or "")),
            (" (%s)" % E(str(row["tol"]))) if row.get("tol") else "", E(str(row.get("source") or "")),
            E(str(row.get("page") or "?"))))
    return ('<table><tr><th>Limit id</th><th>Value</th><th>Source</th></tr>%s</table>' % "".join(rows)) if rows else \
        "<span class=muted>no limit id cited</span>"


def accepted_item(c, answers):
    """The owner item behind an accepted errorthe card is currently failed and its `owner_item`
    names an owner_questions.json item he answered; else None."""
    it = (answers or {}).get(str(c.get("owner_item"))) if c.get("owner_item") else None
    return it if c.get("shown") == "failed" and ds.is_accepted(it) else None


def _details(c, m, old, summary):
    """The collapsed Details block of a card: limits, numbers, evidence, uncertainty, plot."""
    d = m["d"]
    exp = c.get("expected") if isinstance(c.get("expected"), dict) else {"text": c.get("expected")}
    res = c.get("result") if isinstance(c.get("result"), dict) else {"text": c.get("result")}
    ev = c.get("evidence") if isinstance(c.get("evidence"), dict) else {}
    files = []
    for f in ev.get("files") or []:
        rel, prob = _file_check(d, f)
        files.append("<li><code>%s</code>%s</li>" % (E(rel), (" <span class=vwhy>%s</span>" % E(prob)) if prob else
                                                      (" <span class=muted>sha256 checked</span>" if isinstance(f, dict)
                                                       and f.get("sha256") else "")))
    extra = "".join("<dt>%s</dt><dd>%s</dd>" % (E(k.replace("_", " ")), _plain(ev[k])) for k in
                    ("tool", "model_provenance", "params", "inputs_sha256") if ev.get(k))
    uri, perr = _plot(d, c.get("plot"), c.get("plot_base"))
    return ('<details><summary>%s</summary><dl>'
               '<dt>Acceptance limits</dt><dd>%s</dd><dt>Numbers</dt><dd>%s</dd>'
               '<dt>Evidence revision</dt><dd>%s <span class=muted>(current circuit_spec: %s)</span></dd>'
               '<dt>Evidence files</dt><dd>%s</dd>%s<dt>Uncertainty</dt><dd>%s</dd><dt>Next action</dt><dd>%s</dd>'
               '<dt>Card source</dt><dd><code>%s</code></dd>%s%s</dl>%s</details>' % (
                   E(summary), _limit_rows(exp.get("limits") or [], m["limits"]), _plain(res.get("numbers")),
                   E(str(ev.get("revision") or "none")), E(str(m["spec_rev"] or "unknown")),
                   ("<ul>%s</ul>" % "".join(files)) if files else "<span class=muted>none</span>", extra,
                   _plain(c.get("uncertainty")), _plain(c.get("next_action")), E(c["source"]),
                   ('<dt>Linked simulation cases</dt><dd>%s</dd>' % ", ".join(
                       '<a href="#validation-sim_%s">%s</a>' % (E(re.sub(r"[^A-Za-z0-9_-]", "_", str(s))), E(str(s)))
                       for s in c["sim_cases"])) if isinstance(c.get("sim_cases"), list) and c["sim_cases"] else "",
                   ('<dt>Re-check pending</dt><dd class=muted><ul>%s</ul></dd>' % "".join(
                       "<li>%s</li>" % E(w) for w in c["stale_why"])) if old and c["stale_why"] else "",
                   ('<figure><img alt="plot for %s" src="%s"></figure>' % (E(str(c["id"])), uri)) if uri else
                   ('<p class=vwhy>%s</p>' % E(perr)) if perr else ""))


def _card_html(c, m, answers=None):
    if c.get("members"):
        return _group_html(c, m, answers)
    st = c["shown"]
    acc = accepted_item(c, answers)
    old = st == "stale"                     #muted, last known status, grey note, no STALE badge
    last = c.get("status") if c.get("status") in STATUS_WORD and c.get("status") != "stale" else None
    if last == "completed" and c["problems"]:
        last = "blocked"                                        # an incomplete record never shows as completed
    exp = c.get("expected") if isinstance(c.get("expected"), dict) else {"text": c.get("expected")}
    res = c.get("result") if isinstance(c.get("result"), dict) else {"text": c.get("result")}
    ev = c.get("evidence") if isinstance(c.get("evidence"), dict) else {}
    recorded = "" if old or st == c.get("status") else ' <span class=muted>(recorded: %s)</span>' % E(str(c.get("status")))
    word = (STATUS_WORD[last] if last else "Re-check pending") if old else ds.ACCEPTED_WORD if acc else STATUS_WORD[st]
    # filter bar dataa validation card never waits on the owner's reply; red = a current failure
    # he has not accepted; acc = an accepted error (amber, "Error - accepted")
    shown_cls = "acc" if acc else st
    out = ['<article class="vcard st-%s%s" id="validation-%s" data-vf-wait=0 data-vf-red=%d data-vf-acc=%d><div class=vk>'
           '<span class="vs %s">%s</span>%s<code>%s</code><span>%s</span><span>updated %s</span></div><h3>%s</h3>' % (
               (last or "planned") if old else shown_cls, " vold" if old else "",
               E(re.sub(r"[^A-Za-z0-9_-]", "_", str(c["id"]))), 1 if st == "failed" and not acc else 0, 1 if acc else 0,
               "muted" if old else shown_cls, word, recorded, E(str(c["id"])),
               E(str(c.get("method") or "?")), E(str(c.get("updated") or "?")),
               E(str(c.get("plain_title") or c.get("question") or "?")))]
    # optional plain-language fields (validation.json cards and sim result.json): heading + "In plain words"
    if c.get("plain"):
        out.append('<p class=vplain><b>In plain words:</b> %s</p>' % E(str(c["plain"])))
    if c.get("plain_title"):
        out.append('<p class=vtq><b>Technical question:</b> %s</p>' % E(str(c.get("question") or "?")))
    if old:
        out.append('<p class=vold-note>evidence from %s, re-check pending</p>' % E(str(ev.get("revision") or
                                                                                          "an earlier revision")))
    for p in c["problems"]:
        out.append('<p class=vwhy>Card record problem: %s</p>' % E(p))
    out.append('<p><b>Expected:</b> %s</p><p><b>Result:</b> %s</p>' % (
        E(str(exp.get("text") or "not stated")), E(_strip_result(res.get("text")) or "not assessed yet")))
    if acc:
        out.append(ds.accepted_block(acc, m.get("formal", ())))
    if res.get("margin"):
        out.append('<p><b>Margin:</b> %s</p>' % _inline(res["margin"]))
    out.append(_details(c, m, old, "Details: limits, numbers, evidence") + "</article>")
    #the recorded answer (owner_questions.json entry with this id) and "Your reply" under every card
    out[-1] = out[-1][:-len("</article>")]
    out.append(ds.answer_block((answers or {}).get(str(c["id"]))))
    out.append(ds.reply_block("validation", c["id"], "Validation: %s (%s, %s)" % (c["id"], c.get("method") or "?",
                                                                                 word),
                              c.get("question") or "?", plain=c.get("plain") or "",
                              expected=str(exp.get("text") or "not stated"),
                              result=_strip_result(res.get("text")) or "not assessed yet",
                              answer=ds.answer_text((answers or {}).get(str(c["id"])))))
    out.append("</article>")
    return "".join(out)


def _word(c):
    """(owner word, css class) of a card's shown status; stale reads as a muted "Re-check pending"."""
    return ("Re-check pending", "muted") if c["shown"] == "stale" else (STATUS_WORD[c["shown"]], c["shown"])


def _group_html(c, m, answers=None):
    """ONE card for a result.json group: group title, one "In plain words", worst member status, one compact line per
    member (plain_title, status, result numbers) with its technical question and details collapsed; one reply box."""
    g, (word, cls) = c["group"], _word(c)
    old = c["shown"] == "stale"
    out = ['<article class="vcard st-%s%s" id="validation-%s" data-vf-wait=0 data-vf-red=%d data-vf-acc=0><div class=vk>'
           '<span class="vs %s">%s</span><code>%s</code><span>simulation, %d checks</span><span>updated %s</span></div>'
           '<h3>%s</h3>' % ("planned" if old else cls, " vold" if old else "",
                            E(re.sub(r"[^A-Za-z0-9_-]", "_", str(c["id"]))), 1 if c["shown"] == "failed" else 0,
                            cls, word, E(str(c["id"])), len(c["members"]), E(str(c["updated"])),
                            E(str(g.get("title") or c["id"])))]
    if g.get("plain"):
        out.append('<p class=vplain><b>In plain words:</b> %s</p>' % E(str(g["plain"])))
    out.append('<ul class=vgm>')
    for x in c["members"]:
        xw, xc = _word(x)
        res = x.get("result") if isinstance(x.get("result"), dict) else {"text": x.get("result")}
        out.append('<li id="validation-%s"><span class="vs %s">%s</span> <b>%s</b>: %s<details><summary>Technical '
                   'question and details</summary><p class=vtq><b>Technical question:</b> %s</p>%s%s</details></li>' % (
                       E(re.sub(r"[^A-Za-z0-9_-]", "_", str(x["id"]))), xc, xw,
                       E(str(x.get("plain_title") or x["id"])), E(_strip_result(res.get("text")) or "not assessed yet"),
                       E(str(x.get("question") or "?")),
                       "".join('<p class=vwhy>Card record problem: %s</p>' % E(q) for q in x["problems"]),
                       _details(x, m, x["shown"] == "stale", "Limits, numbers, evidence (%s)" % x["id"])))
    out.append('</ul>')
    out.append(ds.answer_block((answers or {}).get(str(c["id"]))))
    out.append(ds.reply_block("validation", c["id"], "Validation: %s (simulation, %s)" % (c["id"], word),
                              g.get("title") or "?", plain=g.get("plain") or "",
                              result="; ".join("%s: %s, %s" % (x.get("plain_title") or x["id"], _word(x)[0],
                                                               _strip_result((x.get("result") if isinstance(
                                                                   x.get("result"), dict) else {"text": x.get("result")}
                                                               ).get("text")) or "not assessed yet")
                                               for x in c["members"]),
                              answer=ds.answer_text((answers or {}).get(str(c["id"])))))
    out.append("</article>")
    return "".join(out)


def counts(m):
    """Internal counts per shown status, "stale" included (engineering state; never rendered to the owner)."""
    allc = m["cards"] + m["sim_cards"]
    return {s: sum(1 for c in allc if c["shown"] == s) for s in STATUSES}


OWNER_STATUSES = tuple(s for s in STATUSES if s != "stale")     # what the owner sees in the legend and the pills


def section(m, answers=None):
    """The Validation section of the "Your decisions & validation" tab; `answers` = {id: owner_questions.json item}
    for the recorded answers shown on matching cards."""
    n = counts(m)
    m["formal"] = ds.formal_record_ids(m["d"])
    nacc = sum(1 for c in m["cards"] + m["sim_cards"] if accepted_item(c, answers))
    n["failed"] -= nacc                                    # an accepted error is counted apart, never as Failed
    out = ['<section id=validation><h2>Validation</h2><p>Each card asks one plain question about the circuit, says '
           'what result would be acceptable (with the limit ids from <code>reports/r7_limits.json</code>), how it is '
           'checked, and what the evidence shows. Status follows the evidence only.</p>'
           '<div class=vt-legend>%s</div><p class=vt-warn>Simulated is not measured, and none of this makes the board '
           'safe to manufacture: only the bench and the release checks can.</p>' % "".join(
               '<span><span class="vs %s">%s</span> %s</span>' % (s, STATUS_WORD[s], E(STATUS_TEXT[s]))
               for s in OWNER_STATUSES) + '<span><span class="vs acc">%s</span> %s</span>' % (
               E(ds.ACCEPTED_WORD), E("the check failed and you accepted it in your own words; the result stays as "
                                      "found"))]
    out.append('<div class=pills>%s<span class=pill>current circuit_spec <b>%s</b></span></div>' % (
        "".join('<span class=pill>%s <b>%d</b></span>' % (STATUS_WORD[s], n[s]) for s in OWNER_STATUSES) +
        '<span class=pill>%s <b style="color:var(--accd)">%d</b></span>' % (E(ds.ACCEPTED_WORD), nacc),
        E(m["spec_rev"] or "unknown")))
    if m["spec_rev"] is None:
        out.append('<div class=alarm><b>Current revision unknown:</b> %s. Every card with evidence is shown as re-check pending.'
                   '</div>' % E(m["spec_note"]))
    if m["file_error"]:
        out.append('<div class=alarm><b>%s</b></div>' % E(m["file_error"]))
    if m["cards"]:
        out.append('<h3>Questions</h3><div class=vcards>%s</div>' % "".join(_card_html(c, m, answers) for c in m["cards"]))
    out.append('<h3>Simulation cases</h3>')
    if not m["sim_dir_exists"]:
        out.append('<div class=alarm><b>No simulation cases folder</b> (<code>reports/simulation/cases/</code> or <code>results/</code> is '
                   'absent): no simulation result is shown and none is assumed.</div>')
    elif not m["sim_cards"]:
        out.append('<p class=muted>The folder <code>reports/simulation/cases/</code> holds no case yet.</p>')
    else:
        out.append('<div class=vcards>%s</div>' % "".join(_card_html(c, m, answers) for c in m["sim_cards"]))
    meta = m.get("meta") or {}
    out.append('<p class=sub>Cards: <code>reports/validation.json</code>%s; simulation cases are read from '
               '<code>reports/simulation/cases/*.json</code> on every generation. Opening a card records nothing.'
               '</p></section>' % ((", updated %s" % E(str(meta["updated"]))) if meta.get("updated") else ""))
    return "".join(out)
