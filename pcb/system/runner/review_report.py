"""owner's catch-up page: one self-contained HTML file per design, regenerated after every verify / preview /
decision. One page, top to bottom, short text, pictures and plots first.

usage (circuit venv: PyMuPDF renders the sheets from the sealed schematic.pdf as full-resolution JPEG within
IMAGE_BUDGET; without it the sealed PNGs are embedded as they are):
    <circuit python> -B review_report.py --design ExampleMainPCB [--out <file>] [--fragment <file>]
Writes the product dashboard mapped by <repo>/designs/registry.json, or <design>/08_review_gate/dashboard.html for
unmapped designs (full document, opens offline), and optionally a fragment (no html/head/body) for publishing.
Mapped designs retain hash-preserving redirects at their old dashboard/REVIEW paths. Reads only: change manifests,
review findings JSON, pcbrun verify runs, sealed previews (pages from
evidence/bundle.json, part positions from their native/*.kicad_sch), 07_approval, reports/owner_questions.json,
reports/workflow_log.json, reports/decisions/ (through approvals.derive_status), 08_review_gate/annotations.json, the
cost estimate. Derived status only: this page is never approvable content and is never copied into a preview (no hash
cycle, CONVENTIONS 4a).
Sheets: every sheet of the
newest SEALED preview, bound to its.kicad_sch through the page map the render recorded (never the PNG index: PNG names
count pages); one numbered marker per part at its Reference field (sheet mm / paper size = image fraction; checked on
overlays of two r6.6 sheets), cards from annotations.json (part, its group, `not fitted` for DNP, `annotation missing`);
a vanilla-JS viewer (wheel / pinch zoom, drag pan, Esc). Workflow: reports/workflow_log.json as a stage strip,
time bars, the loop timings and why there is no layout yet.
Tabs: requirements-first System architecture, Schematics (with Parts, explained and the Circuit
lines), Your decisions & validation (the owner's decisions on top, #decisions / #decide, a reply box on every card),
engineering Review, PCB and Routing (current placement, archived studies, BOM per revision) and Revisions; a
collapsible "Now working on" bar (#now) sits under the tab bar on every tab. See DASHBOARD.md for the workflow
and persistent inputs. Placement images come from reports/placement/index.json and remain dated evidence.
Simple layout<D>/08_review_gate/dashboard.json {"layout": "simple",...} renders the markdown tabs
of simple_page instead (DASHBOARD.md "Simple layout"); no file or "layout": "full" = the page above.
Conceptual architecture content never changes formal approvals or engineering state.
"""
import argparse
import base64
import csv
import datetime
import glob
import hashlib
import html
from html.parser import HTMLParser
import io
import json
import math
import os
import pathlib
import re
import sys
import urllib.parse
import dashboard_sections as ds
import parts_explained as pe
import validation_tab as vt

HERE = pathlib.Path(__file__).resolve().parent
PCB = HERE.parent.parent                                       # pcb
RUNS = PCB / "system" / "flow_runs" / "pcbrun"
E = html.escape
REVIEW_DIR = "08_review_gate"                                 # 


def pcb_root():
    """pcb, resolved at call time: ECHOES_REPO_ROOT (the sandbox repo of the tests, as pcbsys.util.repo_root)
    overrides it, so a test never reads or writes the real designs."""
    env = os.environ.get("ECHOES_REPO_ROOT")
    return pathlib.Path(env).resolve() / "pcb" if env else PCB


def jload(p, default=None):
    try:
        return json.loads(pathlib.Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def revkey(s):
    m = re.search(r"r(\d+)[._](\d+)", s or "")
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def revlabel(s):
    m = re.search(r"r(\d+)[._](\d+)", s or "")
    return "r%s.%s" % m.groups() if m else (s or "?")


# ------------------------------------------------------------------------------------------------- data
def load(design):
    d = pcb_root() / design
    runs_root = pcb_root() / "system" / "flow_runs" / "pcbrun"
    rep = d / "reports"
    data = {"design": design, "dir": d}
    data["manifests"] = sorted((jload(p, {}) | {"_file": p.name}
                                for p in (d / "00_intent").glob("change_manifest_r*.json")),
                               key=lambda m: revkey(m.get("revision") or m["_file"]))
    data["findings"] = sorted(({"rev": revlabel(p.name), "file": p.name, **(jload(p, {}) or {})}
                               for p in rep.glob("*_review_r*_findings.json")), key=lambda f: revkey(f["rev"]))
    runs = []
    for s in sorted((runs_root / design).glob("*_verify*/summary.json")):
        run = s.parent
        st40 = jload(run / "stages" / "40_schematic.json", {}) or {}
        st60 = jload(run / "stages" / "60_gates.json", {}) or {}
        summ = jload(s, {}) or {}
        runs.append({"dir": run, "name": run.name, "summary": summ,
                     "rev": ((st40.get("facts") or {}).get("title_revision")),
                     "gates": {g.get("gate"): g.get("status") for g in (st60.get("facts") or {}).get("gates", [])},
                     "g8": jload(run / "raw" / "gates" / "G8" / "g8_budget_check.json"),
                     "secs": sum((x.get("duration_s") or 0) for x in summ.get("stages", []))})
    data["runs"] = runs
    data["previews"] = prevs = load_previews(rep)
    data["questions"] = (jload(rep / "owner_questions.json", {}) or {}).get("questions", [])
    data["decisions"] = sorted(p.name for p in (rep / "decisions").glob("*.json")) if (rep / "decisions").is_dir() \
        else []
    data["derived"] = derived_status(design)
    data["safety"] = jload(d / "07_approval" / "safety.json")
    data["notes"] = (jload(rep / "revision_notes.json", {}) or {}).get("revisions", {})
    data["workflow"] = jload(rep / "workflow_log.json")
    data["now"] = jload(rep / "current_tasks.json")
    data["schematic_progress"] = jload(rep / "schematic_progress.json")
    data["architecture"] = jload(rep / "system_architecture.json")
    if data["architecture"]:
        data["architecture"]["battery_research"] = jload(rep / "battery_research.json")
        data["architecture"]["battery_fit"] = jload(rep / "battery_cad_fit.json")
        data["architecture"]["part_choices"] = jload(rep / "architecture_parts.json")
    data["pcb_progress"] = jload(rep / "pcb_progress.json")
    data["ledger"] = jload(rep / "dashboard_revisions.json")
    data["annotations"] = jload(d / REVIEW_DIR / "annotations.json")
    data["lines"] = lines_model(design)
    seals = {p.name for p in (rep / "seals").glob("*.json")} if (rep / "seals").is_dir() else set()
    for p in prevs:
        p["sealed"] = any(s.endswith("_seal_%s.json" % p["name"]) for s in seals)
    cost = sorted(rep.glob("*cost_estimate*.md"))
    data["cost"] = parse_cost(cost[-1]) if cost else None
    data["cost_file"] = cost[-1].name if cost else None
    data["layout_started"] = (d / "03_layout").is_dir()
    try:
        data["bom"] = bom_model(design)
    except Exception as exc:  # noqa: BLE001 - the page must still render, and say why the tab is empty
        data["bom"] = {"error": "%s: %s" % (type(exc).__name__, exc)}
    data["placement"] = placement_model(design)
    data["spec_rev"], data["spec_note"] = vt.spec_revision(d)       # the CURRENT circuit revision (validation rule)
    data["bom_revs"] = bom_revisions(design, data["bom"], data["spec_rev"])
    data["intent_revs"] = intent_revisions(d)
    return data


def load_previews(rep):
    prevs = []
    for p in sorted((rep / "previews").glob("*"), key=lambda q: (revkey(q.name), q.name)):
        b = jload(p / "evidence" / "bundle.json", {}) or {}
        prevs.append({"dir": p, "name": p.name, "purpose": b.get("purpose") or ("stage_approval" if "_rg_" in p.name
                                                                               else "diagnostic"),
                      "bundle_id": b.get("bundle_id"), "rev": revlabel(p.name), "ident": jload(
                          p / "evidence" / "inputs_identity.json", {}) or {}})
    return prevs


def derived_status(design):
    """approvals.derive_status (the ONE derivation of sheet acknowledgements / valid records), or None when it cannot
    run (the page then says so instead of guessing)."""
    try:
        import sys
        if str(HERE) not in sys.path:
            sys.path.insert(0, str(HERE))
        import approvals
        return approvals.derive_status(design, technical=False)
    except Exception as exc:  # noqa: BLE001 - the page must still render
        return {"error": "%s: %s" % (type(exc).__name__, exc)}


def lines_model(design):
    """runner/lines.py `page_model` for the design (the default build netlist, 08_review_gate/lines.json): None when
    neither file exists, {"error":...} when it cannot run (the page then says so instead of guessing)."""
    try:
        if str(HERE) not in sys.path:
            sys.path.insert(0, str(HERE))
        import lines
        _, net, lp, _ = lines.design_paths(design)
        if not net.is_file() and not lp.is_file():
            return None
        return lines.page_model(design)
    except Exception as exc:  # noqa: BLE001 - the page must still render
        return {"error": "%s: %s" % (type(exc).__name__, exc)}


def page_title(design):
    words = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", design).split()
    return " ".join(words[-3:] if len(words) > 3 else words) + " Dashboard"


def parse_cost(p):
    t = p.read_text(encoding="utf-8")
    m = re.search(r"Total[^|]*\|\s*\**~?\$(\d+)-(\d+)\**\s*\|\s*\**~?\$(\d+)-(\d+)", t)
    return {"2": (int(m.group(1)), int(m.group(2))), "5": (int(m.group(3)), int(m.group(4)))} if m else None


def preview_parts(prev):
    """{ref: row} from a runner preview's per-sheet tables (older previews without tables -> {})."""
    out = {}
    for f in sorted((prev["dir"] / "tables").glob("*_refs.csv")) if (prev["dir"] / "tables").is_dir() else []:
        sheet = f.name[:-len("_refs.csv")]
        with open(f, encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                out[r["ref"]] = dict(r, sheet=sheet)
    return out


def sheet_hashes(prev):
    return {pathlib.PurePosixPath(f["path"]).name: f.get("sha256")
            for f in prev["ident"].get("files", []) if f.get("path", "").endswith(".kicad_sch")}


# ------------------------------------------------------------------------------------------------- svg helpers
def bar_findings(findings):
    """Stacked horizontal bars: review findings per revision by severity."""
    rows = []
    for f in findings:
        gs = f.get("groups") or []
        c = {"safety": sum(1 for g in gs if g.get("safety_critical") and g.get("severity") in ("blocker", "major")),
             "major": sum(1 for g in gs if g.get("severity") in ("blocker", "major") and not g.get("safety_critical")),
             "minor": sum(1 for g in gs if g.get("severity") == "minor")}
        rows.append((f["rev"], c, f.get("status")))
    if not rows:
        return "<p class=muted>No agent review yet.</p>"
    mx = max(1, max(sum(c.values()) for _, c, _ in rows))
    W, rowh, left = 560, 34, 70
    scale = (W - left - 60) / mx
    h = rowh * len(rows) + 30
    s = ['<svg viewBox="0 0 %d %d" class=chart role=img aria-label="review findings per revision">' % (W, h)]
    for i in range(0, mx + 1, max(1, mx // 5 or 1)):
        x = left + i * scale
        s.append('<line x1="%.1f" x2="%.1f" y1="4" y2="%d" class=grid />' % (x, x, h - 22))
        s.append('<text x="%.1f" y="%d" class=tick text-anchor=middle>%d</text>' % (x, h - 8, i))
    for k, (rev, c, _) in enumerate(rows):
        y, x = 8 + k * rowh, left
        s.append('<text x="%d" y="%d" class=lab text-anchor=end>%s</text>' % (left - 8, y + 15, E(rev)))
        for key, cls in (("safety", "sev-s"), ("major", "sev-m"), ("minor", "sev-n")):
            w = c[key] * scale
            if w:
                s.append('<rect x="%.1f" y="%d" width="%.1f" height="20" class="%s" rx=2 />' % (x, y, w, cls))
                if w > 14:
                    s.append('<text x="%.1f" y="%d" class=inbar text-anchor=middle>%d</text>' % (x + w / 2, y + 14,
                                                                                               c[key]))
                x += w
        s.append('<text x="%.1f" y="%d" class=lab>%d</text>' % (x + 6, y + 15, sum(c.values())))
    s.append("</svg>")
    return "".join(s)


def num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def limit_rows(g8):
    """(id, status, value, limit, op, margin %) for numeric G8 rows; blocked/unparsed rows with margin None."""
    out = []
    for r in (g8 or {}).get("rows", []):
        lim = r.get("limit")
        m = re.match(r"\s*(<=|>=|<|>)\s*(-?[\d.]+)", lim) if isinstance(lim, str) else None
        v = num(r.get("stated")) if num(r.get("stated")) is not None else num(r.get("recomputed"))
        if isinstance(r.get("stated"), dict):        # e.g. the charge window: {cold_trip_min_C, hot_trip_max_C}
            st = r["stated"]
            hot, cold = st.get("hot_trip_max_C"), st.get("cold_trip_min_C")
            if hot is not None:
                out.append((r["id"] + " hot", r.get("status"), hot, 45.0, "<=", (45.0 - hot) / 45.0 * 100))
            if cold is not None:
                out.append((r["id"] + " cold", r.get("status"), cold, 10.0, ">=", (cold - 10.0) / 10.0 * 100))
            continue
        if not m or v is None:
            continue
        op, L = m.group(1), float(m.group(2))
        marg = ((L - v) if op in ("<=", "<") else (v - L)) / abs(L) * 100 if L else None
        out.append((r["id"], r.get("status"), v, L, op, marg))
    return sorted(out, key=lambda t: (t[1] == "PASS", t[5] if t[5] is not None else -1e9))


def bar_limits(g8):
    rows = limit_rows(g8)
    if not rows:
        return "<p class=muted>No power-budget check yet.</p>"
    W, rowh, mid, half = 640, 26, 330, 150
    top = 26
    h = top + rowh * len(rows) + 14
    cap = 60.0
    s = ['<svg viewBox="0 0 %d %d" class=chart role=img aria-label="limit margins">' % (W, h)]
    s.append('<text x="%d" y="14" class=tick text-anchor=middle>over the limit</text>' % (mid - half / 2))
    s.append('<text x="%d" y="14" class=tick text-anchor=middle>margin to the limit (capped at %d %%)</text>'
             % (mid + half / 2 + 20, cap))
    s.append('<line x1="%d" x2="%d" y1="%d" y2="%d" class=axis />' % (mid, mid, top - 4, h - 10))
    for k, (rid, st, v, L, op, marg) in enumerate(rows):
        y = top + k * rowh
        s.append('<text x="%d" y="%d" class=lab text-anchor=end>%s</text>' % (mid - half - 8, y + 14,
                                                                              E(rid.replace("_", " ")[:34])))
        cls = {"PASS": "ok", "FAIL": "bad", "BLOCKED": "blk"}.get(st, "blk")
        if marg is None:
            s.append('<rect x="%d" y="%d" width="%d" height="16" class=blk rx=2 />' % (mid - 30, y + 2, 60))
        else:
            w = min(abs(marg), cap) / cap * half
            if marg < 0:
                s.append('<rect x="%.1f" y="%d" width="%.1f" height="16" class=bad rx=2 />' % (mid - max(w, 3), y + 2,
                                                                                            max(w, 3)))
            else:
                s.append('<rect x="%d" y="%d" width="%.1f" height="16" class="%s" rx=2 />'
                         % (mid, y + 2, max(w, 3), cls if st != "PASS" or marg >= 5 else "warn"))
        tag = "%s %s %s %s" % (fmtv(v), op, fmtv(L), st if st != "PASS" else "")
        s.append('<text x="%d" y="%d" class=val>%s</text>' % (mid + half + 30, y + 14, E(tag.strip())))
    s.append("</svg>")
    return "".join(s)


def fmtv(v):
    return ("%.1f" % v).rstrip("0").rstrip(".") if isinstance(v, float) else str(v)


def gate_matrix(runs, revs):
    by = {}
    for r in runs:
        if r["rev"]:
            by[revlabel(r["rev"])] = r            # latest run per revision wins (sorted by name = time)
    cols = [rv for rv in revs if rv in by]
    if not cols:
        return "<p class=muted>No checkpoint run yet.</p>"
    gates = ["G1", "G2", "G3", "G8"]
    t = ['<table class=gm><tr><th></th>%s</tr>' % "".join("<th>%s</th>" % E(c) for c in cols)]
    names = {"G1": "intent complete", "G2": "parts orderable", "G3": "schematic = circuit", "G8": "power budget"}
    for g in gates:
        t.append("<tr><th class=gl>%s <span>%s</span></th>" % (g, names[g]))
        for c in cols:
            st = by[c]["gates"].get(g)
            t.append('<td><span class="dot %s" title="%s"></span></td>' % (
                {"PASS": "ok", "FAIL": "bad", "BLOCKED": "blk", "STALE": "blk"}.get(st, "na"), E(st or "not run")))
        t.append("</tr>")
    t.append("</table>")
    return "".join(t)


def safety_matrix(saf):
    items = (saf or {}).get("items") if isinstance(saf, dict) else (saf if isinstance(saf, list) else None)
    if not items:
        return "<p class=muted>No structured safety register (07_approval/safety.json) yet.</p>", []
    rows = [("fabrication", "Blocks ordering"), ("first_power", "Blocks first power-on"),
            ("intended_use", "Blocks wearing it"), ("none", "Blocks nothing")]
    # safety.json status vocabulary (approvals.py validator); an owner acceptance is a separate decision record.
    # Only `mitigated` is closed; `pending_physical` is still open until its bench test is done.
    cols = [("open", "open"), ("pending_physical", "open, needs a bench test"), ("mitigated", "closed (mitigated)")]
    cnt = {}
    for it in items:
        b = it.get("blocks") or "none"
        b = b[0] if isinstance(b, list) and b else b
        cnt[(b, it.get("status"))] = cnt.get((b, it.get("status")), 0) + 1
    t = ['<table class=sm><tr><th></th>%s</tr>' % "".join("<th>%s</th>" % E(n) for _, n in cols)]
    for key, name in rows:
        t.append("<tr><th class=gl>%s</th>" % E(name))
        for ck, _ in cols:
            n = cnt.get((key, ck), 0)
            cls = "z" if not n else ("bad" if ck == "open" and key != "none" else
                                    "warn" if ck in ("pending_physical", "open") else "ok")
            t.append('<td><span class="cell %s">%s</span></td>' % (cls, n or ""))
        t.append("</tr>")
    t.append("</table>")
    t.append("<p class=sub>%s</p>" % E(safety_counts_line(items)))
    blockers = [it for it in items if it.get("status") == "open" and it.get("blocks") in ("fabrication", "first_power")]
    return "".join(t), blockers


def safety_counts_line(items):
    """Real counts; "all closed" only when every item is mitigated."""
    n = len(items)
    closed = sum(1 for it in items if it.get("status") == "mitigated")
    bench = sum(1 for it in items if it.get("status") == "pending_physical")
    if closed == n:
        return "All %d safety item%s closed (mitigated)." % (n, " is" if n == 1 else "s are")
    return "%d of %d safety items closed (mitigated); %d open, %d of them waiting for a bench test." % (
        closed, n, n - closed, bench)


FINDING_CLOSED = ("closed", "fixed", "resolved")


def finding_is_closed(g):
    """An explicit status always wins; `resolved: true` counts only when no status is given. Conflicting data
    (a closed status with `resolved: false`) counts as open."""
    status = str(g.get("status") or "").strip().lower()
    if status:
        return status in FINDING_CLOSED and g.get("resolved") is not False
    return g.get("resolved") is True


def findings_counts_line(findings):
    """Real counts of review findings by their recorded status; "all closed" only when every one is."""
    gs = [g for f in findings for g in (f.get("groups") or []) if isinstance(g, dict)]
    if not gs:
        return ""
    closed = sum(1 for g in gs if finding_is_closed(g))
    if closed == len(gs):
        return "All %d findings are recorded as closed." % len(gs)
    return "%d of %d findings are recorded as closed; %d are open or have no recorded status." % (
        closed, len(gs), len(gs) - closed)


def cost_chart(cost):
    if not cost:
        return ""
    W, left, mx = 560, 90, 450
    s = ['<svg viewBox="0 0 %d 96" class=chart role=img aria-label="prototype cost range">' % W]
    sc = (W - left - 30) / mx
    for v in range(0, mx + 1, 100):
        x = left + v * sc
        s.append('<line x1="%.1f" x2="%.1f" y1="6" y2="72" class=grid /><text x="%.1f" y="88" class=tick '
                 'text-anchor=middle>$%d</text>' % (x, x, x, v))
    for k, n in enumerate(("2", "5")):
        lo, hi = cost[n]
        y = 12 + k * 30
        s.append('<text x="%d" y="%d" class=lab text-anchor=end>%s boards</text>' % (left - 8, y + 13, n))
        s.append('<rect x="%.1f" y="%d" width="%.1f" height="18" class=acc rx=3 />' % (left + lo * sc, y,
                                                                                      (hi - lo) * sc))
        s.append('<text x="%.1f" y="%d" class=val>$%d-%d</text>' % (left + hi * sc + 6, y + 13, lo, hi))
    s.append("</svg>")
    return "".join(s)


# ------------------------------------------------------------------------------------------------- sheet positions
# KiCad paper sizes in mm (landscape); `(paper "User" w h)` gives its own; `portrait` swaps them. The PDF page is the
# paper, so a point at (x, y) mm on the sheet is at (x / W, y / H) of the rendered page image (origin top left).
PAPER_MM = {"A5": (210.0, 148.0), "A4": (297.0, 210.0), "A3": (420.0, 297.0), "A2": (594.0, 420.0),
            "A1": (841.0, 594.0), "A0": (1189.0, 841.0), "A": (279.4, 215.9), "B": (431.8, 279.4),
            "C": (558.8, 431.8), "D": (863.6, 558.8), "E": (1117.6, 863.6), "USLetter": (279.4, 215.9),
            "USLegal": (355.6, 215.9), "USLedger": (431.8, 279.4)}
CHAR_W = 0.95                                                  # KiCad stroke font: advance per char / text size
IMAGE_BUDGET = 9 * 1024 * 1024                                 # sheet images, base64 bytes (page stays < ~10 MB)
_SYM = re.compile(r'\(symbol\s*\(lib_id\s+"((?:[^"\\]|\\.)*)"')
_NUM = r"(-?\d+(?:\.\d+)?)"


def _block_end(text, i):
    """Index after the s-expression that opens at text[i] (strings and escapes respected)."""
    depth, n, in_str = 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            if c == "\\":
                i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


def paper_mm(text):
    """(width, height) mm of a.kicad_sch `(paper...)`, or None."""
    m = re.search(r'\(paper\s+"([^"]+)"((?:\s+-?[\d.]+){0,2})(\s+portrait)?\s*\)', text)
    if not m:
        return None
    if m.group(1) == "User":
        nums = [float(x) for x in m.group(2).split()]
        wh = tuple(nums[:2]) if len(nums) >= 2 else None
    else:
        wh = PAPER_MM.get(m.group(1))
    if wh and m.group(3):
        wh = (wh[1], wh[0])
    return wh


def _symbol_bodies(library):
    """Embedded KiCad graphics bounds by library id / unit / body style, in symbol mm.

    Only graphics contribute: property text and pins must not create oversized click targets.
    No KiCad runtime or external library is needed to read a historical sealed sheet.
    """
    stack, node = [], []
    for token in re.findall(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()]+', library):
        if token == "(":
            stack.append(node)
            node = []
        elif token == ")":
            done, node = node, stack.pop()
            node.append(done)
        else:
            node.append(token[1:-1] if token.startswith('"') else token)

    def points(item):
        if not isinstance(item, list) or not item or item[0] in ("property", "text", "text_box", "pin"):
            return []
        if item[0] in ("start", "end", "center", "mid", "xy"):
            return [(float(item[1]), float(item[2]))]
        if item[0] == "circle":
            center = next(n for n in item if isinstance(n, list) and n[0] == "center")
            radius = float(next(n[1] for n in item if isinstance(n, list) and n[0] == "radius"))
            x, y = float(center[1]), float(center[2])
            return [(x - radius, y - radius), (x + radius, y + radius)]
        return [p for child in item if isinstance(child, list) for p in points(child)]

    result = {}
    for symbol in node[0][1:] if node else []:
        if not isinstance(symbol, list) or symbol[0] != "symbol":
            continue
        units = {}
        for unit in symbol[2:]:
            if isinstance(unit, list) and unit[0] == "symbol":
                match = re.search(r'_(\d+)_(\d+)$', unit[1])
                if match:
                    units[tuple(map(int, match.groups()))] = points(unit)
        result[symbol[1]] = units
    return result


def _body_box(blk, bodies, paper):
    """Placed symbol's clickable body rectangle as image percentages; padding is 0.7 mm."""
    placed = re.search(r"\(at\s+%s\s+%s(?:\s+%s)?" % (_NUM, _NUM, _NUM), blk)
    if not placed or not paper:
        return None
    unit = re.search(r'\(unit\s+(\d+)\)', blk)
    style = re.search(r'\(convert\s+(\d+)\)', blk)
    unit, style = int(unit.group(1)) if unit else 1, int(style.group(1)) if style else 1
    coords = [p for (u, s), pts in bodies.items() if u in (0, unit) and s in (0, style) for p in pts]
    if not coords:
        return None  # Marker selection remains available; do not invent unknown symbol geometry.
    x, y, angle = map(float, (placed.group(1), placed.group(2), placed.group(3) or 0))
    mirror = re.search(r'\(mirror\s+([xy])\)', blk)
    mx, my = (-1 if mirror and mirror.group(1) == "y" else 1), (-1 if mirror and mirror.group(1) == "x" else 1)
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    xy = [(x + px * mx * c - py * my * s, y - px * mx * s - py * my * c) for px, py in coords]
    left, top = min(p[0] for p in xy) - .7, min(p[1] for p in xy) - .7
    right, bottom = max(p[0] for p in xy) + .7, max(p[1] for p in xy) + .7
    return [round(v, 4) for v in (100 * left / paper[0], 100 * top / paper[1],
                                 100 * (right - left) / paper[0], 100 * (bottom - top) / paper[1])]


def sheet_parts(path):
    """(paper (w, h) mm, [{ref, value, anchors: [[x %, y %, side]]}]) of one schematic file: every placed symbol
    except power / flag symbols (#...). The marker anchor is the Reference field (its text's leading edge, from the
    field's justify and size; side `l` = the marker sits left of the text, `t` = above a vertical text), else the
    symbol's own `at`. A multi-unit part gets one anchor per unit."""
    text = pathlib.Path(path).read_text(encoding="utf-8")
    paper = paper_mm(text)
    bodies = {}
    m = re.search(r"\(lib_symbols\b", text)
    if m:
        bodies = _symbol_bodies(text[m.start():_block_end(text, m.start())])
        text = text[:m.start()] + text[_block_end(text, m.start()):]
    parts = {}
    for m in _SYM.finditer(text):
        blk = text[m.start():_block_end(text, m.start())]
        rm = re.search(r'\(property\s+"Reference"\s+"((?:[^"\\]|\\.)*)"', blk)
        if not rm or not rm.group(1) or rm.group(1).startswith("#"):
            continue
        ref = rm.group(1)
        vm = re.search(r'\(property\s+"Value"\s+"((?:[^"\\]|\\.)*)"', blk)
        pblk = blk[rm.start():_block_end(blk, rm.start())]
        at = re.search(r"\(at\s+%s\s+%s(?:\s+%s)?" % (_NUM, _NUM, _NUM), pblk)
        if at and not re.search(r"\(hide\s+yes\)|\(effects[^()]*\bhide\b", pblk):
            # the field's `at` is one end of its text, which end depends on justify AND the symbol's rotation /
            # mirror (checked on overlays of the r6.6 sheets): so the marker sits just ABOVE the text's anchor
            # point (horizontal text) or just LEFT of it (vertical text), never on the reference itself
            x, y, rot = float(at.group(1)), float(at.group(2)), float(at.group(3) or 0)
            size = re.search(r"\(size\s+%s\s+%s\)" % (_NUM, _NUM), pblk)
            h = float(size.group(2)) if size else 1.27
            anchor = [x, y - 0.6 * h, "t"] if int(round(rot)) % 180 == 0 else [x - 0.6 * h, y, "l"]
        else:
            sa = re.search(r"\(at\s+%s\s+%s" % (_NUM, _NUM), blk)
            if not sa:
                continue
            anchor = [float(sa.group(1)), float(sa.group(2)), "l"]
        p = parts.setdefault(ref, {"ref": ref, "value": vm.group(1) if vm else "", "anchors": [], "boxes": [], "dnp": False})
        box = _body_box(blk, bodies.get(m.group(1), {}), paper)
        if box:
            p["boxes"].append(box)
        p["dnp"] = p["dnp"] or bool(re.search(r"\(dnp\s+yes\)", blk))
        if paper:
            p["anchors"].append([round(anchor[0] / paper[0] * 100, 3), round(anchor[1] / paper[1] * 100, 3),
                                 anchor[2]])
    return paper, sorted(parts.values(), key=lambda p: natref(p["ref"]))


def png_size(p):
    """(width, height) px from a PNG's IHDR (stdlib), or None."""
    head = pathlib.Path(p).read_bytes()[:24]
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return None
    import struct
    return struct.unpack(">II", head[16:24])


def sheet_images(prev, pages):
    """{png rel: data URI} for the preview's sheets at full resolution: rendered from the sealed schematic.pdf with
    PyMuPDF as JPEG (the highest dpi / quality that keeps every image within IMAGE_BUDGET), else the sealed PNGs as
    they are (no PyMuPDF, or no PDF)."""
    pngs = {pg["png"]: prev["dir"] / pg["png"] for pg in pages}
    pdf = prev["dir"] / "schematic.pdf"
    try:
        import fitz  # PyMuPDF (circuit venv)
        doc = fitz.open(str(pdf))
        try:
            if doc.page_count == len(pages):
                for dpi, q in ((220, 72), (200, 66), (170, 62), (150, 60), (120, 55)):
                    out, total = {}, 0
                    for pg in pages:
                        pix = doc[pg["n"] - 1].get_pixmap(matrix=fitz.Matrix(dpi / 72.0, dpi / 72.0), alpha=False)
                        uri = "data:image/jpeg;base64," + base64.b64encode(pix.tobytes("jpg", jpg_quality=q)).decode()
                        out[pg["png"]] = uri
                        total += len(uri)
                    if total <= IMAGE_BUDGET:
                        return out
        finally:
            doc.close()
    except Exception as e:  # noqa: BLE001 - no PyMuPDF / no PDF: the sealed PNGs, unchanged, and said out loud
        print("REVIEW_WARN sheets fall back to the sealed low-res PNGs (%s: %s); run with the circuit venv for "
              "full-resolution zoom" % (type(e).__name__, e), file=sys.stderr)
    return {k: "data:image/png;base64," + base64.b64encode(v.read_bytes()).decode() for k, v in pngs.items()
            if v.is_file()}


# ------------------------------------------------------------------------------------------------- sheets + viewer
def preview_pages(prev):
    """[{n, sheet, file, png}] of a preview: evidence/bundle.json `pages` (the render's own page ->.kicad_sch map),
    else evidence/sheet_identity.json; never the PNG order (PNG names count pages, the files are numbered apart)."""
    b = jload(prev["dir"] / "evidence" / "bundle.json", {}) or {}
    pages = [p for p in b.get("pages") or [] if isinstance(p, dict) and p.get("png") and p.get("file")]
    if not pages:
        ident = jload(prev["dir"] / "evidence" / "sheet_identity.json", {}) or {}
        pages = [{"n": i, "sheet": s.get("name"), "file": s["path"], "png": s["png"]}
                 for i, s in enumerate(ident.get("sheets") or [], 1) if s.get("png") and s.get("path")]
    return sorted(pages, key=lambda p: p.get("n") or 0)


def sheet_note(ann, file_rel, design):
    """Look up design-relative, circuit-relative or stem sheet keys; root also accepts root/design."""
    sheets = ann.get("sheets") if isinstance(ann, dict) else None
    if not isinstance(sheets, dict):
        return {}
    relative = file_rel.replace("\\", "/")
    stem = pathlib.PurePosixPath(relative).stem
    circuit_relative = relative.removeprefix("02_circuit/")
    keys = [relative, circuit_relative, stem] + (["root", design] if "/sheets/" not in "/" + relative else [])
    return next((sheets[k] for k in keys if isinstance(sheets.get(k), dict)), {})


def part_marks(parts, note, part_lines=None):
    """Numbered markers: one per part (natural ref order), with the part's own what / why, its group's, `not
    fitted` for a DNP part, and `miss` when neither the part nor a group explains it. `lines`: the ids of the circuit
    lines the part is on (lines.json; None when there is no line catalogue)."""
    pn = note.get("parts") if isinstance(note.get("parts"), dict) else {}
    groups = [g for g in note.get("groups") or [] if isinstance(g, dict)]
    out = []
    for n, p in enumerate(parts, 1):
        own = pn.get(p["ref"]) if isinstance(pn.get(p["ref"]), dict) else {}
        grp = next((g for g in groups if p["ref"] in (g.get("refs") or [])), {})
        m = {"n": n, "ref": p["ref"], "value": p["value"], "at": p["anchors"], "what": own.get("what") or "",
             "why": own.get("why") or "", "gwhat": grp.get("what") or "", "gwhy": grp.get("why") or "",
             "dnp": p.get("dnp", False), "boxes": p.get("boxes", []),
             "lines": None if part_lines is None else list(part_lines.get(p["ref"]) or [])}
        m["miss"] = not (m["what"] or m["why"] or m["gwhat"])
        out.append(m)
    return out


def sheets_section(data, prev, sheet_rows, der, sheet_store=None, section_id="sheets"):
    """The sealed preview's sheets: one full-resolution image each (the thumbnail and the zoom viewer share it), the
    sheet purpose under it, and the numbered part markers + cards (annotations.json) as JSON for the viewer."""
    pages = preview_pages(prev)
    if not pages:
        pages = [{"n": i, "sheet": p.stem, "file": None, "png": "sheets/" + p.name}
                 for i, p in enumerate(sorted((prev["dir"] / "sheets").glob("*.png")), 1)]
    images = sheet_images(prev, pages)
    older = [p for p in data["previews"][:data["previews"].index(prev)] if p["ident"].get("files")]
    old_f = {f["path"]: f.get("sha256") for f in (older[-1]["ident"].get("files", []) if older else [])
             if f.get("path", "").endswith(".kicad_sch")}
    cur_f = {f["path"]: f.get("sha256") for f in prev["ident"].get("files", []) if f.get("path", "").endswith(".kicad_sch")}
    tprev = next((p for p in reversed(older) if (p["dir"] / "tables").is_dir()), None)
    rows = {str(r.get("path")): r for r in sheet_rows}
    ann = data.get("annotations")
    lm = data.get("lines") or {}
    part_lines = lm.get("part_lines") if lm.get("exists") else None
    sheets, figs = sheet_store if sheet_store is not None else [], []
    for i, pg in enumerate(pages):
        uri = images.get(pg["png"])
        if not uri:
            continue
        file_rel = pg.get("file") or ""
        stem = pathlib.PurePosixPath(file_rel).stem if file_rel else pathlib.PurePosixPath(pg["png"]).stem
        note = sheet_note(ann, file_rel, data["design"]) if file_rel else {}
        parts = []
        native = prev["dir"] / "native" / file_rel[len("02_circuit/"):] if file_rel.startswith("02_circuit/") else None
        if native is not None and native.is_file():
            _, parts = sheet_parts(native)
        marks = part_marks(parts, note, part_lines)
        row = rows.get(file_rel)
        label = (row or {}).get("label") or ("%s (%s)" % (pg.get("sheet"), stem) if pg.get("sheet") else stem)
        full = "pcb/%s/%s" % (data["design"], file_rel)
        png_stem = pathlib.PurePosixPath(pg["png"]).stem
        tab = lambda pv, kind: ((pv["dir"] / "tables" / ("%s_%s.csv" % (png_stem, kind))).read_bytes()
                                if pv and (pv["dir"] / "tables" / ("%s_%s.csv" % (png_stem, kind))).is_file() else None)
        if old_f and full in cur_f and full not in old_f:
            what = "new"
        elif tprev and (tab(tprev, "refs"), tab(tprev, "nets")) != (tab(prev, "refs"), tab(prev, "nets")):
            what = "parts/wiring changed"
        elif old_f and full in cur_f and old_f.get(full) != cur_f.get(full):
            what = "notes changed"
        else:
            what = ""
        ack = row.get("status") if row else ("status unavailable" if "error" in der else "not yet acknowledged")
        purpose = note.get("purpose") or ""
        n_ann = sum(1 for m in marks if not m["miss"])
        image_id = "sheet-img-%d" % len(sheets)
        sheets.append({"img": image_id, "label": label, "file": file_rel, "purpose": purpose,
                       "marks": marks})
        figs.append(
            '<figure class=sheet data-sheet="%d" data-file="%s" tabindex=0 role=button aria-label="Open sheet %s">'
            '<img id="%s" loading=lazy alt="%s" src="%s"><div><span>%s</span><span class="badge%s">%s</span>'
            '</div><div class=sub style="padding-top:0">%s &middot; %d parts, %d explained</div><p class=purpose%s>'
            '%s</p></figure>' % (
                len(sheets) - 1, E(file_rel), E(label), image_id, E(label), uri, E(label),
                " chg" if what in ("new", "parts/wiring changed") else "",
                E("%s in %s" % (what, prev["rev"])) if what else "unchanged", E(ack), len(marks), n_ann,
                "" if purpose else " miss", E(purpose or "purpose: annotation missing")))
    blob = ('<script type="application/json" id=sheet-data>%s</script>' %
            json.dumps(sheets, ensure_ascii=False).replace("</", "<\\/")) if sheet_store is None else ""
    return ('<section id=%s><h2>Schematic sheets (%s preview, %s)</h2><p class=sub>Tap a sheet to open it: '
            'wheel or pinch to zoom, drag to pan, Esc to close. Each number marks a part; tap it for what it is and '
            'why it is there.</p><div class=sheets>%s</div><p class=sub>Full resolution: <code>%s</code> (PDF + '
            'images); KiCad copy via <code>pcbsys preview checkout</code>. Per-sheet approval: you will be asked '
            'sheet by sheet.</p>%s</section>' % (
                E(section_id), E(prev["rev"]), E(prev["purpose"].replace("_", " ")), "".join(figs),
                E(os.path.relpath(prev["dir"], data["dir"])), blob))


SCHEMATIC_GROUPS = (("controller", "ESP32 + USB + buttons"),
                    ("power", "Battery + power + LED"), ("navigation", "GNSS + IMU"))


def schematic_groups(progress):
    """SCHEMATIC_GROUPS with optional display titles from schematic_progress.json `group_titles` ({key: title}; the
    three keys stay fixed,  r8.0: e.g. "GNSS + IMU + NFC")."""
    over = (progress or {}).get("group_titles") if isinstance(progress, dict) else None
    over = over if isinstance(over, dict) else {}
    return tuple((k, over[k] if isinstance(over.get(k), str) and over[k].strip() else t) for k, t in SCHEMATIC_GROUPS)


def bound_schematic_file(root, relative, expected, suffixes):
    """Read only a hash-bound artifact inside this design; stale exports never become current views."""
    if not isinstance(relative, str) or not relative or "\\" in relative:
        raise ValueError("missing or invalid artifact path")
    rel = pathlib.PurePosixPath(relative)
    if rel.is_absolute() or ":" in relative or ".." in rel.parts:
        raise ValueError("artifact path must stay within this design: " + relative)
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()) or path.suffix.lower() not in suffixes:
        raise ValueError("invalid artifact location or format: " + relative)
    if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
        raise ValueError("missing SHA-256 binding: " + relative)
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != expected.lower():
        raise ValueError("source/artifact changed since generation: " + relative)
    return path, content


def schematic_layer_data(root, source, marks):
    """Optional explanation layers with their own source bindings; never hide a valid base drawing."""
    errors, layers = [], []
    for filename, schema in (("component_labels.json", "component_labels"),
                             ("component_connections.json", "component_connections")):
        path = root / "reports" / filename
        if not path.exists():
            continue
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            if record.get("schema") != "echoes.pcb.%s/1" % schema or not record.get("sources"):
                raise ValueError("missing schema or source bindings")
            sources = {}
            for item in record["sources"]:
                location, _ = bound_schematic_file(root, item.get("path"), item.get("sha256"), (".json", ".kicad_sch", ".py"))
                sources[item["path"]] = location
            manifest_path = next((p for p in sources if p.endswith("/source_manifest.json")), None)
            if not manifest_path:
                raise ValueError("missing source-manifest binding")
            manifest = json.loads(sources[manifest_path].read_text(encoding="utf-8"))
            if schema == "component_labels":
                for mark in marks:
                    label = record.get("components", {}).get(mark["ref"])
                    if not label:
                        continue
                    if not label.get("name") or not label.get("type"):
                        raise ValueError("component needs a readable name and type: " + mark["ref"])
                    if (label.get("mpn") or "") != (manifest.get(mark["ref"], {}).get("mpn") or ""):
                        raise ValueError("part number differs from source: " + mark["ref"])
                    mark.update({key: str(label.get(key) or "") for key in ("name", "type", "mpn")})
            else:
                import component_connections as cc
                for component in record.get("components", []):
                    mark = next((m for m in marks if m["ref"] == component.get("ref")), None)
                    if not mark:
                        continue
                    if source not in sources:
                        raise ValueError("current sheet has no binding")
                    pins = cc.build_connections(sources[source], sources[manifest_path], component)
                    notes = {str(p["pin"]): p for p in component.get("pins", [])}
                    if len(notes) != len(component.get("pins", [])) or len(notes) != len(pins) or set(notes) != {p["pin"] for p in pins}:
                        raise ValueError("pin explanations must cover each native pin exactly once")
                    for pin in pins:
                        note = notes[pin["pin"]]
                        if note.get("net") != pin["net"] or note.get("name") != pin["name"]:
                            raise ValueError("pin explanation differs from native connection: " + pin["pin"])
                        if not note.get("why") or not note.get("role"):
                            raise ValueError("pin needs a purpose and reason: " + pin["pin"])
                        pin.update({key: str(note.get(key) or "") for key in ("gpio", "role", "why", "status", "note")})
                        pin["peer_names"] = [{"ref": ref, "name": next((m.get("name") or m.get("what")
                                               for m in marks if m["ref"] == ref), "Other sheet")}
                                             for ref in pin.get("peers", [])]
                    layers.append({"ref": mark["ref"], "title": component.get("title") or mark["ref"] + " connections",
                                   "pins": pins})
        except (OSError, ValueError, KeyError, TypeError) as error:
            errors.append(filename + ": " + str(error))
            if schema == "component_labels":
                for mark in marks:
                    for key in ("name", "type", "mpn"):
                        mark.pop(key, None)
    return layers, errors


def _ref_order(ref):
    m = re.fullmatch(r"([A-Za-z_#]+)(\d+)(.*)", ref)
    return (m.group(1), int(m.group(2)), m.group(3)) if m else (ref, 0, "")


def part_explanations(root):
    """Plain-language part cards, schema echoes.pcb.component_explanations/1.

    {schema, sources[{path, sha256}], groups[], components[{ref, group, plain_name, what_it_does, why_it_is_here,
    value_meaning, connected_to, can_it_be_removed, evidence, value, optional analogy/kind/sheet/block}]}.
    The source-manifest binding is the contract: every reference of that build needs exactly one complete entry
    whose value matches the build. A missing, extra, duplicate, incomplete or stale entry switches all cards off
    with the reasons listed. Other bindings are provenance: a changed file only adds a visible notice.
    """
    path = root / "reports" / "component_explanations.json"
    res = {"exists": path.exists(), "entries": [], "errors": [], "notices": [], "groups": []}
    if not path.exists():
        return res
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("schema") != "echoes.pcb.component_explanations/1":
            raise ValueError("unsupported schema (expected echoes.pcb.component_explanations/1)")
        sources = record.get("sources") or []
        binding = next((s for s in sources if str(s.get("path", "")).endswith("source_manifest.json")), None)
        if not binding:
            raise ValueError("missing source-manifest binding")
        _, raw = bound_schematic_file(root, binding.get("path"), binding.get("sha256"), (".json",))
        manifest = json.loads(raw.decode("utf-8"))
        for item in sources:
            if item is binding:
                continue
            try:
                bound_schematic_file(root, item.get("path"), item.get("sha256"),
                                     (".json", ".md", ".py", ".kicad_sch"))
            except (OSError, ValueError) as error:
                res["notices"].append(str(error))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, UnicodeError) as error:
        res["errors"].append("component_explanations.json: " + str(error))
        return res
    refs = {ref for ref, part in manifest.items() if isinstance(part, dict)}
    seen, errors = {}, []
    for item in record.get("components") or []:
        ref = item.get("ref") if isinstance(item, dict) else None
        if not ref:
            errors.append("An entry has no reference")
            continue
        if ref in seen:
            errors.append("Duplicate explanation: " + ref)
            continue
        seen[ref] = item
        if ref not in refs:
            errors.append("Explains a part that is not in the current build: " + ref)
            continue
        empty = [key for key in pe.REQUIRED if not str(item.get(key) or "").strip()]
        if empty:
            errors.append("%s is missing: %s" % (ref, ", ".join(empty)))
        if str(item.get("value") or "") != str(manifest[ref].get("value") or ""):
            errors.append("%s: value %r differs from the current build %r (explanation is stale)"
                          % (ref, item.get("value"), manifest[ref].get("value")))
    missing = sorted(refs - set(seen), key=_ref_order)
    if missing:
        errors.insert(0, "No explanation for %d part%s of the current build: %s"
                      % (len(missing), "" if len(missing) == 1 else "s", ", ".join(missing)))
    res["errors"] = errors
    if not errors:
        res["entries"] = [seen[ref] for ref in sorted(seen, key=_ref_order)]
        res["groups"] = [str(g) for g in record.get("groups") or []]
        # optional design-specific primer text (r8.0): [[title, [rows]]] and {pattern: example}
        kinds = record.get("primer_kinds")
        if isinstance(kinds, list) and kinds and all(
                isinstance(k, list) and len(k) == 2 and isinstance(k[0], str) and isinstance(k[1], list)
                and all(isinstance(r, str) for r in k[1]) for k in kinds):
            res["primer_kinds"] = [(k[0], tuple(k[1])) for k in kinds]
        examples = record.get("primer_examples")
        if isinstance(examples, dict) and all(isinstance(v, str) for v in examples.values()):
            res["primer_examples"] = {str(k): v for k, v in examples.items()}
    return res


def current_schematic_views(data):
    """Read the manager's artifact index, verify its inputs, and keep all failure reasons visible.

    Schema echoes.pcb.schematic_progress/1: revision/status/detail, inputs[{path,sha256}],
    views[{id,group,title,status,revision,source,source_sha256,image,image_sha256,
    optional pdf,pdf_sha256,pdf_page,detail,review_points}]. Status describes engineering readiness;
    it is never an acknowledgement and is never inherited from the historical preview.
    """
    progress = data.get("schematic_progress")
    if not progress:
        return [], []
    root = data["dir"]
    problems = []
    if progress.get("schema") != "echoes.pcb.schematic_progress/1":
        problems.append("Unsupported schematic progress schema")
    inputs = progress.get("inputs") or []
    if not inputs:
        problems.append("Generated sheets have no source-input bindings")
    if not progress.get("views"):
        problems.append("No generated views are recorded")
    for item in inputs:
        try:
            bound_schematic_file(root, item.get("path"), item.get("sha256"),
                                 (".py", ".json", ".md", ".kicad_sch", ".kicad_sym", ".kicad_mod"))
        except (OSError, ValueError) as error:
            problems.append(str(error))
    result, seen = [], set()
    for item in progress.get("views") or []:
        view = dict(item)
        view["problems"] = list(problems)
        ident = str(view.get("id") or "")
        if not re.fullmatch(r"[a-z][a-z0-9_-]*", ident) or ident in seen:
            view["problems"].append("Missing, invalid or duplicate view identifier")
        seen.add(ident)
        view["group"] = view.get("group") or ident
        if view["group"] not in dict(SCHEMATIC_GROUPS):
            view["problems"].append("View must belong to controller, power or navigation")
        view["revision"] = view.get("revision") or progress.get("revision") or "not recorded"
        try:
            source, raw = bound_schematic_file(root, view.get("source"), view.get("source_sha256"),
                                               (".kicad_sch",))
            # The rendered view must carry the same revision as its native sheet.
            revision = re.search(r'\(rev\s+"([^"]+)"\)', raw.decode("utf-8"))
            if not revision or revision.group(1) != view["revision"]:
                raise ValueError("Native sheet revision does not match the view: " + view["source"])
            _, image = bound_schematic_file(root, view.get("image"), view.get("image_sha256"),
                                            (".svg", ".png", ".jpg", ".jpeg"))
            mime = {".svg": "svg+xml", ".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg"}[
                pathlib.PurePosixPath(view["image"]).suffix.lower()]
            view["uri"] = "data:image/%s;base64,%s" % (mime, base64.b64encode(image).decode())
            _, parts = sheet_parts(source)
            note = sheet_note(data.get("annotations"), view["source"], data["design"])
            # Historical line catalogues can be stale: only offer links from a valid current catalogue.
            lm = data.get("lines") or {}
            part_lines = lm.get("part_lines") if lm.get("exists") and (lm.get("result") or {}).get("status") == "PASS" else None
            view["marks"] = part_marks(parts, note, part_lines)
            view["connections"], view["layer_errors"] = schematic_layer_data(root, view["source"], view["marks"])
            view["purpose"] = note.get("purpose") or view.get("detail") or ""
        except (OSError, ValueError, UnicodeError) as error:
            view["problems"].append(str(error))
        if view.get("pdf"):
            try:
                bound_schematic_file(root, view["pdf"], view.get("pdf_sha256"), (".pdf",))
                page = view.get("pdf_page")
                if type(page) is not int or page < 1:
                    raise ValueError("PDF page number is missing or invalid")
                view["pdf_href"] = "../" + urllib.parse.quote(view["pdf"], safe="/") + "#page=" + str(page)
            except (OSError, ValueError) as error:
                view["problems"].append(str(error))
        if view["problems"]:
            view.pop("uri", None)
            view.pop("pdf_href", None)
        result.append(view)
    return result, problems


def schematics_section(data, prev, sheet_rows, der, sheet_store):
    """Current engineering views first; sealed earlier sheets remain explicitly historical."""
    progress = data.get("schematic_progress") or {}
    if not progress and not prev:
        return ('<section><h2>Schematics</h2><p>No generated schematic views yet.</p></section>' +
                lines_section(data.get("lines"), data["design"]))
    views, problems = current_schematic_views(data)
    first_sheet = len(sheet_store)                       # only current views can answer "Show on the drawing"
    out = ['<section id=sheets><h2>Schematics</h2>']
    if progress:
        out.append('<p class=schematic-readiness><b>%s · %s</b></p><p>%s</p>' % (
            E(str(progress.get("revision") or "Revision not recorded")),
            "Source/artifact binding failed" if problems or any(v["problems"] for v in views) else
            E(progress.get("status") or "Engineering draft · review pending"), E(progress.get("detail") or "")))
    else:
        out.append('<p class=schematic-readiness>Current architecture sheets have not been generated yet. '
                   'Earlier circuit sheets are available in the history below.</p>')
    out.append('<p class=sub>Choose a group, then a sheet. Each selected sheet fills the page width. '
               'Open it full screen for zoom, pan and component explanations. Viewing a sheet records no acknowledgement.</p>')
    out.append('<div class=schematic-tabs role=tablist aria-label="Schematic groups">')
    groups = schematic_groups(progress)
    for index, (key, title) in enumerate(groups):
        out.append('<button type=button role=tab id="schematic-tab-%s" data-schematic-group="%s" '
                   'aria-controls="schematic-group-%s" aria-selected="%s" tabindex="%d">%s</button>' %
                   (key, key, key, "true" if index == 0 else "false", 0 if index == 0 else -1, E(title)))
    out.append('</div>')
    for index, (key, title) in enumerate(groups):
        out.append('<div id="schematic-group-%s" class=schematic-group data-schematic-panel="%s" '
                   'role=tabpanel aria-labelledby="schematic-tab-%s"%s>' %
                   (key, key, key, " hidden" if index else ""))
        group = [v for v in views if v["group"] == key]
        if not group:
            out.append('<p class=schematic-empty>%s: generated sheet pending. No earlier circuit is presented '
                       'as its replacement.</p>' % E(title))
        else:
            out.append('<div class=schematic-selectors aria-label="Sheets in %s"%s>' %
                       (E(title), " hidden" if len(group) == 1 else ""))
            for n, view in enumerate(group):
                ident = "%s-%d" % (key, n)
                view["panel_id"] = "schematic-view-" + ident
                out.append('<button type=button data-schematic-view="%s" aria-controls="%s" '
                           'aria-pressed="%s">%s</button>' %
                           (ident, view["panel_id"], "false" if n else "true", E(view.get("title") or view["id"])))
            out.append('</div>')
            for n, view in enumerate(group):
                label = view.get("title") or view["id"]
                out.append('<article class=schematic-view id="%s"%s><h3>%s</h3><p class=schematic-readiness>'
                           '<b>%s · %s</b></p>' % (view["panel_id"], " hidden" if n else "", E(label),
                           E(view["revision"]), "Unavailable · evidence mismatch" if view["problems"] else
                           E(view.get("status") or "Generated draft · not review ready")))
                if view.get("detail"):
                    out.append('<p>%s</p>' % E(view["detail"]))
                if view.get("review_points"):
                    out.append('<ul class=schematic-review-points>%s</ul>' % ''.join(
                        '<li>%s</li>' % E(point) for point in view["review_points"]))
                if view["problems"]:
                    out.append('<ul class=schematic-errors>%s</ul>' % ''.join(
                        '<li>%s</li>' % E(reason) for reason in dict.fromkeys(view["problems"])))
                else:
                    image_id = "sheet-img-%d" % len(sheet_store)
                    sheet_index = len(sheet_store)
                    sheet_store.append({"img": image_id, "label": label + " · " + view["revision"],
                                        "file": view["source"], "purpose": view["purpose"], "marks": view["marks"],
                                        "connections": view.get("connections", []), "layer_errors": view.get("layer_errors", [])})
                    out.append('<div class=schematic-actions><button type=button data-sheet="%d">Open full screen</button>'
                               '<a href="../%s">Open exported sheet</a>%s<a href="#lines">Circuit line review</a></div>' %
                               (sheet_index, E(urllib.parse.quote(view["image"], safe="/")),
                                '<a href="%s">Open PDF · page %d</a>' % (E(view["pdf_href"]), view["pdf_page"])
                                if view.get("pdf_href") else ""))
                    for layer in view.get("connections", []):
                        out.append('<button type=button class=schematic-layer-open data-sheet="%d" data-layer="%s">%s</button>' %
                                   (sheet_index, E(layer["ref"]), E(layer["title"])))
                    for error in view.get("layer_errors", []):
                        out.append('<p class=schematic-errors>Explanation layer unavailable: %s</p>' % E(error))
                    out.append('<figure class="sheet schematic-large" data-sheet="%d" data-file="%s" '
                               'tabindex=0 role=button aria-label="Open %s full screen">'
                               '<img id="%s" alt="%s" loading=lazy src="%s"></figure>' %
                               (sheet_index, E(view["source"]), E(label), image_id, E(label), view["uri"]))
                    out.append('<p class=sub>This drawing matches its recorded source files. '
                               'Engineering readiness is stated above; historical acknowledgements do not apply '
                               'to this generated view.</p>')
                out.append('</article>')
        out.append('</div>')
    # Invalid group names are never silently omitted.
    for view in views:
        if view["group"] not in dict(SCHEMATIC_GROUPS):
            out.append('<p class=schematic-errors>%s: %s</p>' % (E(view.get("title") or view["id"]),
                       E('; '.join(view["problems"]))))
    if problems:
        out.append('<ul class=schematic-errors>%s</ul>' % ''.join('<li>%s</li>' % E(p) for p in problems))
    if progress:
        # Owner's plain-language layer; "Show on the drawing" reuses the current sheet that carries the part.
        sheet_for_ref = {}
        for index, row in enumerate(sheet_store[first_sheet:], first_sheet):
            for mark in row.get("marks") or []:
                sheet_for_ref.setdefault(mark["ref"], index)
        out.append(pe.section(part_explanations(data["dir"]), sheet_for_ref))
    #the circuit-line catalogue lives here, after Parts, explained (it left the Review tab)
    out.append(lines_section(data.get("lines"), data["design"]))
    if prev and (prev["dir"] / "sheets").is_dir():
        out.append('<details class=schematic-history id=schematic-history><summary>Earlier sealed circuit · %s '
                   '· history</summary><p>These sheets describe the earlier circuit. They do not implement the '
                   'current architecture. Their recorded acknowledgements and checks belong to that revision.</p>' % E(prev["rev"]))
        out.append(sheets_section(data, prev, sheet_rows, der, sheet_store, "historical-sheets"))
        out.append('</details>')
    out.append('</section>')
    return ''.join(out)


VIEWER_HTML = """<div id=vw class=vw hidden role=dialog aria-modal=true aria-labelledby=vw-title>
<div class=vw-bar><div class=sp><b id=vw-title></b> <span id=vw-purpose class=sub></span></div>
<button id=vw-out type=button aria-label="zoom out">&minus;</button><button id=vw-in type=button aria-label="zoom in">+</button>
<button id=vw-fit type=button>fit</button><button id=vw-close type=button aria-label=close>&times;</button></div>
<div class=vw-layers id=vw-layers hidden role=group aria-label="Schematic explanation layer">
<span>View layer</span><button type=button id=vw-components aria-pressed=true>Components</button>
<button type=button id=vw-connections aria-pressed=false>ESP32 pin connections</button>
<span id=vw-layer-note></span></div>
<div class=vw-body><div class=vw-stage id=vw-stage><div class=vw-pan id=vw-pan><img id=vw-img alt="" draggable=false>
<svg id=vw-wire-overlay viewBox="0 0 100 100" preserveAspectRatio=none aria-hidden=true></svg><div id=vw-marks></div></div></div>
<aside class=vw-side><div id=vw-card class=vw-card aria-live=polite></div><ol id=vw-list class=vw-list aria-label="Schematic components"></ol></aside></div></div>"""

VIEWER_JS = r"""(function(){
var el=function(i){return document.getElementById(i);},src=el("sheet-data");
if(!src&&!document.querySelector("[data-zoom]"))return;
var sheets=src?JSON.parse(src.textContent):[],vw=el("vw"),stage=el("vw-stage"),pan=el("vw-pan"),img=el("vw-img"),
marks=el("vw-marks"),card=el("vw-card"),list=el("vw-list"),z=1,tx=0,ty=0,zmin=0.05,opener=null,pts={},pinch=null,
active=[],selected=null,currentSheet=null,currentLayer=null;
function apply(){pan.style.transform="translate("+tx+"px,"+ty+"px) scale("+z+")";pan.style.setProperty("--z",z);}
function fit(){var w=stage.clientWidth,h=stage.clientHeight,iw=img.naturalWidth||1,ih=img.naturalHeight||1;
z=Math.min(w/iw,h/ih);zmin=z/2;tx=(w-iw*z)/2;ty=(h-ih*z)/2;apply();}
function zoomAt(f,cx,cy){var nz=Math.min(Math.max(z*f,zmin),8);tx=cx-(cx-tx)*nz/z;ty=cy-(cy-ty)*nz/z;z=nz;apply();}
function mid(){return [stage.clientWidth/2,stage.clientHeight/2];}
function t(tag,cls,s){var e=document.createElement(tag);if(cls)e.className=cls;if(s!=null)e.textContent=s;return e;}
function partTitle(m){return m.kind==="pin"?"Pad "+m.pin+" · "+(m.gpio||m.name):
m.n+"  "+m.ref+" · "+(m.name||m.what||m.value||"Component");}
function copyButton(m){var value=m.mpn||m.value||m.name||m.ref,b=t("button","part-copy","Copy part name");
b.type="button";b.dataset.copy=value;b.title="Copy "+value;b.setAttribute("aria-label","Copy part name: "+value);
b.addEventListener("click",async function(e){e.stopPropagation();var ok=false;
try{if(typeof navigator!=="undefined"&&navigator.clipboard&&navigator.clipboard.writeText){await navigator.clipboard.writeText(value);ok=true;}}catch(error){}
if(!ok){var restore=document.activeElement,ta=t("textarea","copy-buffer");ta.value=value;ta.setAttribute("readonly","");
document.body.appendChild(ta);try{ta.select();ok=!!document.execCommand("copy");}catch(error){}document.body.removeChild(ta);
if(restore)restore.focus();}b.textContent=ok?"Copied":"Copy unavailable";b.setAttribute("aria-live","polite");
setTimeout(function(){b.textContent="Copy part name";},2200);});return b;}
function drawConnections(m){var svg=el("vw-wire-overlay");svg.textContent="";
if(m.kind!=="pin")return;(m.segments||[]).forEach(function(seg){var line=document.createElementNS("http://www.w3.org/2000/svg","line");
line.setAttribute("x1",seg[0][0]);line.setAttribute("y1",seg[0][1]);line.setAttribute("x2",seg[1][0]);line.setAttribute("y2",seg[1][1]);
line.setAttribute("class","wire-highlight");line.setAttribute("vector-effect","non-scaling-stroke");svg.appendChild(line);});}
function focusPart(m){var iw=img.naturalWidth,ih=img.naturalHeight;if(!iw||!ih)return;
var xs=[],ys=[];(m.at||[]).forEach(function(p){xs.push(p[0]*iw/100);ys.push(p[1]*ih/100);});
(m.boxes||[]).forEach(function(b){xs.push(b[0]*iw/100,(b[0]+b[2])*iw/100);ys.push(b[1]*ih/100,(b[1]+b[3])*ih/100);});
if(!xs.length)return;var x0=Math.min.apply(null,xs),x1=Math.max.apply(null,xs),y0=Math.min.apply(null,ys),y1=Math.max.apply(null,ys);
z=Math.max(zmin,Math.min(8,stage.clientWidth/Math.max((x1-x0)*1.6,iw*.09),
stage.clientHeight/Math.max((y1-y0)*1.6,ih*.09)));tx=stage.clientWidth/2-(x0+x1)*z/2;
ty=stage.clientHeight/2-(y0+y1)*z/2;apply();}
function pick(m,zoom){selected=m;drawConnections(m);[].forEach.call(marks.children,function(b){var on=b.dataset.n==m.n;
b.classList.toggle("on",on);b.setAttribute("aria-pressed",String(on));});
[].forEach.call(list.children,function(li){var b=li.firstElementChild,on=b.dataset.n==m.n;
b.classList.toggle("on",on);b.setAttribute("aria-pressed",String(on));if(on)b.scrollIntoView({block:"nearest",inline:"nearest"});});
if(zoom)focusPart(m);
card.textContent="";card.appendChild(t("b",null,partTitle(m)));
if(m.kind==="pin"){
card.appendChild(t("p","part-meta",m.ref+" module pad "+m.pin+" · native pin "+m.name));
card.appendChild(t("p","part-net",m.net?"Connected net: "+m.net:"No board connection · "+m.status));
card.appendChild(t("p",null,"Purpose: "+m.role));card.appendChild(t("p","why","Why: "+m.why));
if(m.note)card.appendChild(t("p","pin-note",m.note));
if((m.peer_names||[]).length)card.appendChild(t("p","grp","Same net on this sheet: "+m.peer_names.map(function(p){return p.ref+" — "+p.name;}).join("; ")));
card.appendChild(t("p","grp","Highlight follows this pin's existing local wires. Matching net labels connect elsewhere; this is not a new wire."));
card.scrollTop=0;return;}
card.appendChild(t("p","part-meta",(m.type||"Component")+(m.mpn?" · "+m.mpn:"")+(m.value?" · "+m.value:"")));
card.appendChild(copyButton(m));
if(m.dnp)card.appendChild(t("p","dnp","not fitted"));card.appendChild(t("p",null,"What it does: "+(m.what||m.gwhat||"Annotation missing.")));
card.appendChild(t("p","why","Why we need it: "+(m.why||m.gwhy||"Reason not documented yet.")));
if(m.gwhat)card.appendChild(t("p","grp","Part of: "+m.gwhat+(m.gwhy?" — "+m.gwhy:"")));
if(m.miss)card.appendChild(t("p","miss","annotation missing"));
if(m.lines){var lp=t("p","lns",m.lines.length?"On line"+(m.lines.length>1?"s":"")+": ":"On no circuit line yet");
m.lines.forEach(function(id){var b=t("button","lnk",id);b.type="button";b.title="show line "+id;
b.addEventListener("click",function(){toLine(id);});lp.appendChild(b);});if(!m.lines.length)lp.className="lns miss";
card.appendChild(lp);}plain(m.ref);card.scrollTop=0;}
function plain(ref){var src=document.getElementById("pe-"+ref),body=src&&src.querySelector&&src.querySelector(".pe-body");
if(body&&body.cloneNode){card.appendChild(t("p","pe-in-viewer","In plain words"));card.appendChild(body.cloneNode(true));}
if(typeof CustomEvent==="function")document.dispatchEvent(new CustomEvent("echoes:part",{detail:ref}));}
function toLine(id){var x=el("line-"+id);if(!x)return;close();
document.dispatchEvent(new CustomEvent("echoes:navigate",{detail:x.id}));x.scrollIntoView({block:"start"});
try{x.focus({preventScroll:true});}catch(e){}x.classList.add("flash");setTimeout(function(){x.classList.remove("flash");},1800);}
function resetGesture(){Object.keys(pts).forEach(function(id){if(stage.hasPointerCapture(+id))stage.releasePointerCapture(+id);});pts={};pinch=null;}
function renderLayer(ref){resetGesture();selected=null;var s=currentSheet;
currentLayer=(s.connections||[]).find(function(layer){return layer.ref===ref;})||null;
active=currentLayer?currentLayer.pins.map(function(p){return Object.assign({},p,{kind:"pin",n:"pin-"+p.pin,ref:currentLayer.ref,
at:[p.at],what:p.role,boxes:[]});}):s.marks;marks.textContent="";list.textContent="";el("vw-wire-overlay").textContent="";
el("vw-layers").hidden=!(s.connections||[]).length;
el("vw-components").setAttribute("aria-pressed",String(!currentLayer));el("vw-connections").setAttribute("aria-pressed",String(!!currentLayer));
el("vw-connections").textContent=(s.connections||[]).length?s.connections[0].title:"Pin connections";
el("vw-layer-note").textContent=currentLayer?"Module pad numbers differ from GPIO numbers. Select a pin for its reason and local wiring.":"Select a component for its purpose and part name.";
list.setAttribute("aria-label",currentLayer?currentLayer.title:"Schematic components");
function canvasButton(b,m){b.type="button";b.dataset.n=m.n;b.setAttribute("aria-pressed","false");
b.setAttribute("aria-label",partTitle(m)+": "+(m.what||m.gwhat||"component"));
b.addEventListener("click",function(e){e.stopPropagation();if(e.detail===0)pick(m,false);});marks.appendChild(b);}
active.forEach(function(m){(m.boxes||[]).forEach(function(r){var b=t("button","part-hit");b.style.left=r[0]+"%";
b.style.top=r[1]+"%";b.style.width=r[2]+"%";b.style.height=r[3]+"%";b.tabIndex=-1;canvasButton(b,m);});
m.at.forEach(function(p){var b=t("button",m.kind==="pin"?"pin-hit "+m.status:"mk"+(m.miss?" miss":"")+(m.dnp?" dnp":"")+
(p[2]=="l"?" left":""),String(m.kind==="pin"?m.pin:m.n));b.type="button";b.style.left=p[0]+"%";b.style.top=p[1]+"%";b.dataset.n=m.n;
b.title=partTitle(m)+": "+(m.why||m.what||m.gwhat||"Annotation missing");
canvasButton(b,m);});
var li=t("li",m.miss?"miss":null),bt=t("button");bt.type="button";bt.dataset.n=m.n;bt.setAttribute("aria-pressed","false");
bt.appendChild(t("b","part-name",partTitle(m)+(m.dnp?" (not fitted)":"")));
bt.appendChild(t("span","part-meta",m.kind==="pin"?(m.net||m.status):
(m.type||"Component")+(m.mpn?" · "+m.mpn:(m.value?" · "+m.value:""))));
bt.appendChild(t("span","part-what",m.what||m.gwhat||"Annotation missing."));
bt.appendChild(t("span","part-why","Why: "+(m.why||m.gwhy||"Reason not documented yet.")));
bt.addEventListener("click",function(){pick(m,true);});
li.appendChild(bt);if(m.kind!=="pin")li.appendChild(copyButton(m));list.appendChild(li);});
list.scrollTop=0;card.textContent=currentLayer?"Select a module pad on the drawing or in the list. Connected, unused and PSRAM-reserved pads each have an explanation.":s.pic?s.label:s.marks.length?
"Choose a part in the list to zoom to it. Tap a symbol or number to reveal its explanation. Drag to pan, including right-click drag; scroll or pinch to zoom.":"No part positions for this sheet.";
if(currentLayer){var main=s.marks.find(function(m){return m.ref===currentLayer.ref;});if(main)focusPart(main);}}
function open(i,from){var s=typeof i=="object"?i:sheets[i];currentSheet=s;opener=from;el("vw-title").textContent=s.label;
el("vw-purpose").textContent=s.pic?"":(s.purpose||"annotation missing");
vw.hidden=false;document.body.style.overflow="hidden";
renderLayer(from&&from.dataset.layer);var want=from&&from.dataset.part;
if(want){var wm=active.find(function(x){return x.ref===want;});if(wm)pick(wm,false);}img.onload=function(){pan.style.width=img.naturalWidth+"px";pan.style.height=img.naturalHeight+"px";fit();
if(selected)focusPart(selected);else if(currentLayer){var main=s.marks.find(function(m){return m.ref===currentLayer.ref;});if(main)focusPart(main);}};
img.src=el(s.img).src;if(img.complete&&img.naturalWidth)img.onload();el("vw-close").focus();}
function close(){resetGesture();selected=null;vw.hidden=true;document.body.style.overflow="";img.onload=null;img.removeAttribute("src");if(opener)opener.focus();}
[].forEach.call(document.querySelectorAll("[data-sheet]"),function(f){function go(){open(+f.dataset.sheet,f);}
f.addEventListener("click",go);f.addEventListener("keydown",function(e){if(e.key=="Enter"||e.key==" "){e.preventDefault();go();}});});
[].forEach.call(document.querySelectorAll("[data-zoom]"),function(f){function go(){open({label:f.getAttribute("data-label")||"",
img:f.getAttribute("data-zoom"),marks:[],pic:true},f);}
f.addEventListener("click",go);f.addEventListener("keydown",function(e){if(e.key=="Enter"||e.key==" "){e.preventDefault();go();}});});
el("vw-close").addEventListener("click",close);el("vw-fit").addEventListener("click",fit);
el("vw-components").addEventListener("click",function(){renderLayer(null);});
el("vw-connections").addEventListener("click",function(){if((currentSheet.connections||[]).length)renderLayer(currentSheet.connections[0].ref);});
el("vw-in").addEventListener("click",function(){var c=mid();zoomAt(1.4,c[0],c[1]);});
el("vw-out").addEventListener("click",function(){var c=mid();zoomAt(1/1.4,c[0],c[1]);});
stage.addEventListener("wheel",function(e){e.preventDefault();var r=stage.getBoundingClientRect();
zoomAt(e.deltaY<0?1.15:1/1.15,e.clientX-r.left,e.clientY-r.top);},{passive:false});
stage.addEventListener("contextmenu",function(e){e.preventDefault();});
stage.addEventListener("dragstart",function(e){e.preventDefault();});
stage.addEventListener("pointerdown",function(e){if(e.button!==0&&e.button!==2)return;if(e.button===2)e.preventDefault();
stage.setPointerCapture(e.pointerId);pts[e.pointerId]={x:e.clientX,y:e.clientY,sx:e.clientX,sy:e.clientY,
button:e.button,target:e.target.closest(".mk,.part-hit,.pin-hit"),moved:false};pinch=null;
if(Object.keys(pts).length>1)Object.keys(pts).forEach(function(id){pts[id].moved=true;});});
stage.addEventListener("pointermove",function(e){if(!pts[e.pointerId])return;var ids=Object.keys(pts),r=stage.getBoundingClientRect();
var p=pts[e.pointerId];if(Math.hypot(e.clientX-p.sx,e.clientY-p.sy)>6)p.moved=true;
if(ids.length==1){if(p.moved){tx+=e.clientX-p.x;ty+=e.clientY-p.y;apply();}p.x=e.clientX;p.y=e.clientY;return;}
p.x=e.clientX;p.y=e.clientY;var a=pts[ids[0]],b=pts[ids[1]],d=Math.hypot(a.x-b.x,a.y-b.y),
mx=(a.x+b.x)/2-r.left,my=(a.y+b.y)/2-r.top;if(pinch&&pinch.d>0&&d>0){zoomAt(d/pinch.d,mx,my);tx+=mx-pinch.mx;ty+=my-pinch.my;apply();}
pinch={d:d,mx:mx,my:my};});
function up(e){var p=pts[e.pointerId];delete pts[e.pointerId];pinch=null;
if(stage.hasPointerCapture(e.pointerId))stage.releasePointerCapture(e.pointerId);
if(e.type==="pointerup"&&p&&!p.moved&&p.button===0&&p.target&&Math.hypot(e.clientX-p.sx,e.clientY-p.sy)<=6){
var m=active.find(function(m){return String(m.n)===p.target.dataset.n;});if(m)pick(m,false);}}
stage.addEventListener("pointerup",up);stage.addEventListener("pointercancel",up);stage.addEventListener("lostpointercapture",up);
document.addEventListener("keydown",function(e){if(vw.hidden)return;var c=mid();if(e.key=="Escape")close();
else if(e.key=="+"||e.key=="=")zoomAt(1.4,c[0],c[1]);else if(e.key=="-")zoomAt(1/1.4,c[0],c[1]);else if(e.key=="0")fit();});
window.addEventListener("resize",function(){if(!vw.hidden)fit();});
})();"""

# ------------------------------------------------------------------------------------------------- circuit lines
#. runner/lines.py validates 08_review_gate/lines.json; this section draws it: coverage bars, then one card per
# line (a vertical chain: part boxes with pin names, net labels on the links, taps as side stubs).
KIND_NAMES = {"power": "power", "ground": "ground", "signal": "signal", "analog": "analog", "rf": "radio",
              "control": "control", "config": "setting"}


def trunc(s, n):
    s = str(s or "")
    return s if len(s) <= n else s[:max(1, n - 1)] + "…"


def pins_txt(pins):
    txt = ["%s%s" % (p.get("pin"), " " + p["name"] if p.get("name") else "") for p in pins]
    return ("pin " if len(txt) == 1 else "pins ") + " → ".join(txt)


def chain_svg(v):
    """One line as a vertical chain (phone-width safe: the viewBox is 320 wide and scales down)."""
    W, X0, LX = 320, 6, 24
    s, y, desc, ch = [], 4, [], v["chain"]
    gnd_line = v.get("kind") == "ground"

    def pill(y0, nd):
        name = str(nd["name"])
        gnd = gnd_line or name.upper() in ("GND", "AGND", "PGND", "0V")
        w = min(W - X0 - 6, 22 + 6.7 * len(trunc(name, 40)))
        s.append('<rect x="%d" y="%.1f" width="%.1f" height="20" rx="10" class="lpill%s%s"/>' % (
            X0, y0, w, " gnd" if gnd else "", "" if nd["known"] else " unk"))
        s.append('<text x="%d" y="%.1f" class=lnet>%s</text>' % (X0 + 11, y0 + 14, E(trunc(name, 40))))

    for i, nd in enumerate(ch):
        if nd["t"] == "part":
            head = "%s · %s" % (nd["ref"], nd["value"]) if nd.get("value") else nd["ref"]
            head += " · test pad" if nd.get("tp") else (" · not fitted" if nd.get("dnp") else "")
            head, pt = trunc(head, 44), trunc(pins_txt(nd["pins"]), 46)
            w = min(W - X0 - 4, max(112, 20 + 6.4 * max(len(head), len(pt))))
            s.append('<rect x="%d" y="%.1f" width="%.1f" height="34" rx="5" class="lbox%s%s"/>' % (
                X0, y, w, " dnp" if nd.get("dnp") and not nd.get("tp") else "", "" if nd.get("known") else " unk"))
            s.append('<text x="%d" y="%.1f" class=lref>%s</text>' % (X0 + 9, y + 14, E(head)))
            s.append('<text x="%d" y="%.1f" class=lpin>%s</text>' % (X0 + 9, y + 28, E(pt)))
            desc.append("%s %s" % (nd["ref"], pins_txt(nd["pins"])))
            y += 34
            continue
        first, last, taps = i == 0, i == len(ch) - 1, nd.get("taps") or []
        if first:
            pill(y, nd)
            y += 20
        mid = not first and not last
        seg = (26 if mid else 10) + 16 * len(taps) + (4 if taps else 0)
        if first and last:
            seg = 8 + 16 * len(taps) if taps else 0
        if seg:
            s.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" class="llink%s"/>' % (
                LX, y, LX, y + seg, "" if nd["known"] else " unk"))
        if mid:
            s.append('<text x="%d" y="%.1f" class=lnet>%s</text>' % (LX + 9, y + 17, E(trunc(nd["name"], 40))))
        ty = y + (26 if mid else 6)
        for k, tp in enumerate(taps):
            yy = ty + 16 * k + 5
            label = "%s%s: %s" % (tp.get("ref"), " " + tp["value"] if tp.get("value") else "", tp.get("role") or "")
            tip = "%s (%s) %s on %s: %s%s" % (tp.get("ref"), tp.get("value") or "?", "pin %s%s" % (
                tp.get("pin"), " " + tp["name"] if tp.get("name") else "") if tp.get("pin") else "no pin",
                nd["name"], tp.get("role") or "", " - test pad" if tp.get("tp") else " - not fitted" if tp.get("dnp")
                else "")
            off = "" if tp.get("tp") or not tp.get("dnp") else " (not fitted)"
            s.append('<g class="ltap%s%s"><title>%s</title><line x1="%d" y1="%.1f" x2="%d" y2="%.1f"/>'
                     '<circle cx="%d" cy="%.1f" r="2.6"/><text x="%d" y="%.1f">%s</text></g>' % (
                         " dnp" if off else "", "" if tp.get("ok") else " unk", E(tip), LX, yy, LX + 16,
                         yy, LX + 16, yy, LX + 22, yy + 3.8, E(trunc(label + off, 46))))
        y += seg
        if last and not first:
            pill(y, nd)
            y += 20
        desc.append(str(nd["name"]))
    return ('<svg viewBox="0 0 %d %d" class=lchain role=img aria-label="%s">%s</svg>' % (
        W, y + 4, E("line %s: %s" % (v["id"], " -> ".join(desc))), "".join(s)))


def line_card(v, gid):
    fit = v.get("fitted") or ""
    fit_txt = {"always": "always fitted", "not fitted": "not fitted"}.get(fit) or (
        "fitted in variant %s" % fit[len("variant:"):] if fit.startswith("variant:") else "fitted: %s" % (fit or "?"))
    extra = "".join('<p class=lerr>check: %s</p>' % E(e) for e in v["errors"][:3])
    extra += "".join('<p class=lnote>%s</p>' % E(n) for n in v["notes"][:2])
    return ('<article class=lcard id="line-%s" tabindex=-1><div class=lh><b class=lid>%s</b><span class=lt>%s</span>'
            '</div><div class=lmeta><span class="kchip k-%s">%s</span><span class="fchip%s">%s</span></div>%s'
            '<p class=lw>%s</p><p class=ly><b>Why:</b> %s</p>%s%s<label class=rd><input type=checkbox data-read="%s"'
            ' data-h="%s" data-group="%s" aria-label="line %s read (personal reading aid)"> read</label></article>' % (
                E(v["id"]), E(v["id"]), E(v["title"]), E(re.sub(r"[^a-z]", "", str(v["kind"]))),
                E(KIND_NAMES.get(v["kind"], v["kind"] or "kind?")), "" if fit == "always" else " off", E(fit_txt),
                chain_svg(v), E(v["what"]), E(v["why"]),
                '<p class=lnum>%s</p>' % E(v["numbers"]) if v.get("numbers") else "", extra, E(v["id"]), E(v["hash"]),
                E(gid), E(v["id"])))


def cover_bar(label, got, total):
    pct = got / total * 100 if total else 0
    return ('<div class=hb><span class=hl>%s</span><span class=ht><i class="%s" style="width:%.1f%%"></i></span>'
            '<span class=hv>%d / %d</span></div>' % (E(label), "ok" if total and got == total else "bad",
                                                     max(pct, 1.5), got, total))


def lines_section(lm, design):
    """The line catalogue: coverage (parts / nets on a line, stale flag), lines per group, then each group's cards.
    Empty when the design has neither a build netlist nor a lines.json."""
    if not lm:
        return ""
    head = '<section id=lines data-design="%s"><h2>Circuit lines</h2>' % E(design)
    if "error" in lm and "result" not in lm:
        return head + '<p class=muted>The line check could not run: %s</p></section>' % E(lm["error"])
    res = lm["result"]
    c = res["counts"]
    L = [head, '<p class=sub>Every part sits on at least one line: the path something takes from where it enters (USB, '
               'the battery, a controller pin) through the parts it passes to where it ends. Parts that hang on a line '
               '(capacitors, pull-ups, test pads) are the side stubs.</p>']
    nlines = sum(len(g["lines"]) for g in lm["groups"])
    pills = ['<span class="pill %s">line check <b>%s</b></span>' % ("ok" if res["status"] == "PASS" else "bad",
                                                                    E(res["status"]))]
    if res.get("stale"):
        pills.append('<span class="pill bad">written for <b>another netlist</b></span>')
    if nlines:
        pills.append('<span class=pill>lines <b>%d</b></span><span class=pill>you read <b data-read-count="*">0'
                     '</b> / %d</span>' % (nlines, nlines))
    L.append('<div class=pills>%s</div>' % "".join(pills))
    per_group = [(g["title"], len(g["lines"]), g["id"]) for g in lm["groups"] if g["lines"]]
    L.append('<div class=two><div><h3 class=h3>Coverage (current build)</h3><div class=hbars>%s%s</div></div>%s</div>' % (
        cover_bar("Parts on a line", c["parts_covered"], c["parts_total"]),
        cover_bar("Nets on a line", c["nets_covered"], c["nets_total"]),
        '<div><h3 class=h3>Lines per group</h3>%s</div>' % hbars(per_group, "") if per_group else ""))
    if not lm.get("exists"):
        L.append('<p class=muted>No line catalogue yet (<code>%s/lines.json</code>).</p>' % REVIEW_DIR)
    if res.get("stale"):
        L.append('<p class=lerr>%s. Coverage is counted against the current build, so the gaps below are the '
                 'difference.</p>' % E(res.get("stale_reason") or "stale"))
    gaps = [("not on any line yet", res.get("uncovered_parts") or [], "rem"),
            ("nets on no line yet", res.get("uncovered_nets") or [], "rem"),
            ("in the lines, not in this build", (res.get("unknown_refs") or []) + (res.get("unknown_nets") or []), "chg")]
    for label, items, cls in gaps:
        if items:
            L.append('<p class=sub style="margin:10px 0 0">%d %s</p><div class=chips>%s%s</div>' % (
                len(items), E(label), "".join('<span class="chip %s">%s</span>' % (cls, E(x)) for x in items[:60]),
                '<span class=chip>+%d more</span>' % (len(items) - 60) if len(items) > 60 else ""))
    probs = [(k, e) for k, v in res.get("lines", {}).items() for e in v.get("errors", [])]
    top = [e for e in res.get("errors", []) if not e.endswith("without an explained line")]
    if probs or top:
        L.append('<details><summary>%d problem%s the line check found</summary><ul class=blockers>%s</ul></details>' % (
            len(probs) + len(top), "" if len(probs) + len(top) == 1 else "s",
            "".join("<li>%s</li>" % E(e) for e in top[:15]) +
            "".join("<li><b>%s</b> %s</li>" % (E(k), E(e)) for k, e in probs[:40])))
    if nlines:
        L.append('<p class=sub>The <b>read</b> ticks are your personal reading aid: they live only in this browser, '
                 'nothing else reads them, and they are not an approval record.</p>')
        for g in lm["groups"]:
            if not g["lines"]:
                continue
            L.append('<h3 class="h3 lgh" id="lines-%s">%s <span class=sub>%d line%s &middot; <span data-read-count='
                     '"%s">0</span> read</span></h3><div class=lcards>%s</div>' % (
                         E(g["id"]), E(g["title"]), len(g["lines"]), "" if len(g["lines"]) == 1 else "s", E(g["id"]),
                         "".join(line_card(v, g["id"]) for v in g["lines"])))
    L.append('<p class=sub>From <code>%s/lines.json</code>, checked against <code>%s</code> (sha256 %s).</p>'
             '</section>' % (E(REVIEW_DIR), E(pathlib.Path((res.get("netlist") or {}).get("path") or "?").name),
                             E(((res.get("netlist") or {}).get("sha256") or "?")[:12])))
    return "".join(L)


LINES_JS = r"""(function(){var sec=document.getElementById("lines");if(!sec)return;
var K="echoes.lines.read."+(sec.getAttribute("data-design")||"")+".";
function get(k){try{return window.localStorage.getItem(k);}catch(e){return null;}}
function put(k,v){try{if(v)window.localStorage.setItem(k,"1");else window.localStorage.removeItem(k);}catch(e){}}
var boxes=[].slice.call(document.querySelectorAll("input[data-read]"));
function tally(){var rd={},all=0;boxes.forEach(function(b){if(b.checked){all++;rd[b.getAttribute("data-group")]=(rd[b.getAttribute("data-group")]||0)+1;}});
[].forEach.call(document.querySelectorAll("[data-read-count]"),function(e){var g=e.getAttribute("data-read-count");e.textContent=g=="*"?all:(rd[g]||0);});}
boxes.forEach(function(b){var k=K+b.getAttribute("data-read")+"."+b.getAttribute("data-h"),c=b.closest(".lcard");
b.checked=get(k)==="1";if(c)c.classList.toggle("isread",b.checked);
b.addEventListener("change",function(){put(k,b.checked);if(c)c.classList.toggle("isread",b.checked);tally();});});tally();
})();"""


STATUS_ICON = {
    "done": '<svg viewBox="0 0 20 20" class="st done" aria-hidden=true><circle cx=10 cy=10 r=8.5 />'
            '<path d="M6 10.4l2.7 2.7L14.2 7.6" /></svg>',
    "active": '<svg viewBox="0 0 20 20" class="st active" aria-hidden=true><path d="M10 1.5L18.5 10 10 18.5 1.5 10z" />'
              '</svg>',
    "started": '<svg viewBox="0 0 20 20" class="st started" aria-hidden=true><circle cx=10 cy=10 r=7.8 />'
               '<path d="M10 2.2a7.8 7.8 0 0 0 0 15.6z" /></svg>',
    "waiting": '<svg viewBox="0 0 20 20" class="st waiting" aria-hidden=true><circle cx=10 cy=10 r=7.8 /></svg>'}


def hbars(rows, unit, fmt=lambda v: ("%.1f" % v).rstrip("0").rstrip(".")):
    """Horizontal HTML bars [(label, value, tooltip)] (they stay readable at phone width)."""
    mx = max([v for _, v, _ in rows] + [1e-9])
    return "<div class=hbars>%s</div>" % "".join(
        '<div class=hb title="%s"><span class=hl>%s</span><span class=ht><i style="width:%.1f%%"></i></span>'
        '<span class=hv>%s %s</span></div>' % (E(tip or ""), E(lab), max(1.5, v / mx * 100), fmt(v), unit)
        for lab, v, tip in rows)


def workflow_section(wf):
    """`reports/workflow_log.json` (manager-kept): the stage pipeline, where the time went, one round of the loop,
    and why layout has not started. Charts first, short text."""
    if not isinstance(wf, dict):
        return ""
    L = ['<section id=workflow><h2>How the work flows</h2>']
    stages = [s for s in wf.get("stages") or [] if isinstance(s, dict)]
    if stages:
        L.append("<ol class=flow>%s</ol>" % "".join(
            '<li class="%s"%s>%s<b>%s</b><span>%s</span></li>' % (
                E(str(s.get("status"))), ' title="%s"' % E(s.get("detail") or "") if s.get("detail") else "",
                STATUS_ICON.get(s.get("status"), STATUS_ICON["waiting"]), E(s.get("name") or s.get("id") or "?"),
                E(str(s.get("status") or "?"))) for s in stages))
        L.append('<div class=legend>%s</div>' % "".join('<span>%s %s</span>' % (STATUS_ICON[k].replace(
            "class=\"st", "class=\"st lg"), k) for k in ("done", "active", "started", "waiting")))
    ts = [t for t in wf.get("time_spent") or [] if isinstance(t, dict) and isinstance(t.get("hours"), (int, float))]
    loop = [s for s in wf.get("loop") or [] if isinstance(s, dict) and isinstance(s.get("minutes"), (int, float))]
    if ts or loop:
        L.append("<div class=two>")
        if ts:
            L.append('<div><h3 class=h3>Where the time went (%s h)</h3>%s</div>' % (
                ("%.1f" % sum(t["hours"] for t in ts)).rstrip("0").rstrip("."),
                hbars([(t.get("phase") or "?", t["hours"], " - ".join(x for x in (t.get("when"), t.get("why")) if x))
                       for t in ts], "h")))
        if loop:
            L.append('<div><h3 class=h3>One round of the loop (%s min)</h3>%s</div>' % (
                ("%.1f" % sum(s["minutes"] for s in loop)).rstrip("0").rstrip("."),
                hbars([(s.get("step") or "?", s["minutes"], None) for s in loop], "min")))
        L.append("</div>")
        why = [t for t in ts if t.get("why")]
        if why:
            L.append("<details><summary>why the time went there</summary><ul class=blockers>%s</ul></details>" %
                     "".join("<li><b>%s</b> (%s): %s</li>" % (E(t.get("phase") or ""), E(t.get("when") or ""),
                                                              E(t["why"])) for t in why))
    nl = [x for x in wf.get("why_no_layout") or [] if isinstance(x, str)]
    if nl:
        L.append('<h3 class=h3>Why there is no PCB layout yet</h3><ul class=blockers>%s</ul>'
                 % "".join("<li>%s</li>" % E(x) for x in nl))
    if wf.get("updated"):
        L.append('<p class=sub>Kept by the manager; updated %s.</p>' % E(str(wf["updated"])))
    L.append("</section>")
    return "".join(L)


# ------------------------------------------------------------------------------------------------- BOM & availability
#. One row per SUPPLIER_PN line of the default build (refs grouped), the variant-only lines tagged with
# their variant, the test pads / unnumbered not-fitted parts as grey rows. The need and the eligibility rule are G2's
# (pcbsys/parts.py `check`): need = qty_per_board x build_qty + attrition max(ceil(0.1 x base), 5), where qty_per_board
# counts every ref on the line in the default build, fitted or not (as G2 does); eligible = componentStatus "yes", process
# SMT/THT, integer stock >= need. On top of G2: AMBER when the stock is under 3x the need (thin).
FAB_PART = "https://fab.example/parts/componentSearch?searchTxt=%s"     # the fab's own part search (lands on the part)
COLOR_RANK = {"red": 0, "amber": 1, "unk": 2, "green": 3, "grey": 4}
COLOR_WORD = {"green": "available", "amber": "available, thin", "red": "not available", "grey": "nothing to buy",
              "unk": "not checked"}
THIN_FACTOR = 3


def parts_rules():
    """(required_qty, research_days, source): pcbsys.parts (the G2 engine) when it imports, else the same formula
    re-implemented (SYSTEM_DESIGN 8.1 item 4) and named as such on the page."""
    try:
        if str(HERE.parent) not in sys.path:
            sys.path.insert(0, str(HERE.parent))
        from pcbsys import parts
        return parts.required_qty, parts.RESEARCH_DAYS, "pcbsys.parts.required_qty (G2)"
    except Exception:  # noqa: BLE001

        def required_qty(qty_per_board, build_qty):          # == pcbsys.parts.required_qty
            base = qty_per_board * build_qty
            return base, max(int(math.ceil(0.1 * base)), 5)
        return required_qty, 30, "review_report re-implementation of pcbsys.parts.required_qty"


def truthy(v):
    return str(v or "").strip().lower() in ("true", "1", "yes")


def read_bom(p):
    with open(p, encoding="utf-8", newline="") as fh:
        return [r for r in csv.DictReader(fh) if (r.get("Ref") or "").strip()]


def refkey(r):
    k = natref(r)
    return "%s%08d" % k if isinstance(k[1], int) else str(r)


def vendor_raw(entry):
    """(the raw the fab record's `data` dict, None) as the snapshot stored it under reports/parts_raw/<stamp>/ (its
    sha256 checked), or (None, reason)."""
    raw = (entry or {}).get("raw")
    if not raw:
        return None, "no raw record"
    try:
        b = (pcb_root().parent / raw).read_bytes()
    except OSError:
        return None, "raw record missing"
    if entry.get("raw_sha256") and hashlib.sha256(b).hexdigest() != entry["raw_sha256"]:
        return None, "raw record altered"
    try:
        data = json.loads(b.decode("utf-8")).get("data")
    except (ValueError, AttributeError):
        return None, "raw record unreadable"
    return (data, None) if isinstance(data, dict) else (None, "raw record has no data")


def vendor_price(data, need):
    """Unit price (USD, the fab list) of the price tier that holds `need`, from a raw record's `prices`, or
    (None, reason)."""
    tiers = [t for t in data.get("prices") or [] if isinstance(t, dict) and isinstance(t.get("productPrice"),
                                                                                           (int, float))]
    if not tiers:
        return None, "no price in the record"
    for t in sorted(tiers, key=lambda t: t.get("startNumber") or 0):
        lo, hi = t.get("startNumber") or 0, t.get("endNumber")
        if lo <= need and (hi in (None, -1) or need <= hi):
            return float(t["productPrice"]), None
    return float(min(tiers, key=lambda t: t.get("startNumber") or 0)["productPrice"]), None


_CJK = re.compile(r"[　-〿㐀-鿿＀-￯]+")


def vendor_name(data):
    """(category, short plain spec line) from a raw the fab record: the category is
    `secondSortName` (e.g. "Battery Management"); the specs are `describe` without the temperature range, the
    category repeated at its end, ROHS, Chinese feature words and bare counts, cut to ~90 characters."""
    cat = str(data.get("secondSortName") or data.get("secondTypeNameEn") or "").strip()
    d = str(data.get("describe") or "")
    d = re.sub(r"-?\d+(?:\.\d+)?℃\s*~\s*\+?\d+(?:\.\d+)?℃(?:@\(T[jJ]\))?", " ", d)
    d = _CJK.sub(" ", d)
    if cat:
        d = d.replace(cat, " ")
    d = re.sub(r"\bROHS\b", " ", d)
    d = re.sub(r"(?<!\S)\d{1,2}(?!\S)", " ", d)                   # bare counts ("1 1 2"); keeps 0402 etc.
    d = re.sub(r"\s+", " ", d).strip(" ,;/(")
    return cat, (d[:88].rsplit(" ", 1)[0] + "…" if len(d) > 90 else d)


def ref_notes(ann):
    """{ref: {what, why}} from 08_review_gate/annotations.json: a part's own card, else its group's."""
    out = {}
    sheets = ann.get("sheets") if isinstance(ann, dict) else None
    for sh in (sheets or {}).values() if isinstance(sheets, dict) else []:
        if not isinstance(sh, dict):
            continue
        for g in sh.get("groups") or []:
            if isinstance(g, dict):
                for ref in g.get("refs") or []:
                    out.setdefault(ref, {"what": str(g.get("what") or ""), "why": str(g.get("why") or "")})
        for ref, p in (sh.get("parts") or {}).items() if isinstance(sh.get("parts"), dict) else []:
            if isinstance(p, dict) and (p.get("what") or p.get("why")):
                out[ref] = {"what": str(p.get("what") or ""), "why": str(p.get("why") or "")}
    return out


def reasons_for(refs, notes):
    """[(refs, what, why)] for one BOM line: refs sharing the same card text are merged (a group card), in ref order;
    refs without a card are collected as `annotation missing` (what = None)."""
    out = {}
    for ref in refs:
        n = notes.get(ref)
        key = (n["what"], n["why"]) if n else (None, None)
        out.setdefault(key, []).append(ref)
    return [(rs, k[0], k[1]) for k, rs in out.items()]


ROLE_WORDS = (("buck-boost", "buck-boost"), ("boost", "boost"), ("charg", "charger"), ("current-limit", "current limiter"),
              ("current limit", "current limiter"), ("electronic fuse", "current limiter"), ("protector", "battery protector"),
              ("protection ic", "battery protector"), ("gentle-ramp", "power switch"), ("load switch", "power switch"),
              ("power distribution", "power switch"), ("supervisor", "reset supervisor"), ("level shift", "level shifter"),
              ("buffer", "buffer"), ("comparator", "comparator"), ("gnss", "GNSS"), ("gps", "GNSS"),
              ("esp32", "Wi-Fi MCU"), ("wi-fi", "Wi-Fi"), ("imu", "motion sensor"), ("accelerometer", "motion sensor"),
              ("gyroscope", "motion sensor"), ("magnet", "magnetometer"), ("regulator", "regulator"))


def part_kind(symbol, ref, text, board_only=False):
    """A plain one- or two-word kind of part from the KiCad symbol and the reference prefix; chips and modules get
    their role word from `text` (the annotation card, then the vendor category / description)."""
    s = (symbol or "").lower()
    m = re.match(r"[A-Za-z]+", ref or "")
    p = m.group(0).upper() if m else ""
    if board_only or "testpoint" in s or p == "TP":
        return "Test pad"
    if "thermistor" in s or p in ("RT", "TH", "NTC"):
        return "Thermistor"
    if s in ("device:r", "device:r_small") or s.startswith("device:r_") or p == "R":
        return "Resistor"
    if s.startswith("device:c") or p == "C":
        return "Capacitor"
    if s.startswith("device:l") or p in ("L", "FB"):
        return "Inductor"
    if "led" in s.split(":")[-1] or p == "LED":
        return "LED"
    if p == "D" or "diode" in s or "protection" in s:
        return "ESD diode" if re.search(r"protection|tvs|esd", s + " " + text.lower()) else "Diode"
    if p == "Q" or "transistor" in s or "fet" in s:
        return "Transistor"
    if p in ("J", "P", "CN") or s.startswith("connector"):
        return "Connector"
    if p in ("SW", "S", "BTN") or ":sw_" in s:
        return "Switch"
    if p in ("ANT", "AE"):
        return "Antenna"
    if p in ("Y", "X"):
        return "Crystal"
    t = text.lower()
    base = "Module" if "module" in s or "module" in t else "Chip"
    role = next((w for k, w in ROLE_WORDS if k in t), "")
    return base + (": " + role if role else "")


def judge(entry, need):
    """(colour, plain reason) for one SUPPLIER_PN line: the G2 rule + the thin-stock amber."""
    if entry is None:
        return "red", "not in the parts snapshot"
    if entry.get("error") or entry.get("http_status") not in (200, None) and not (entry.get("fields") or {}).get("ok"):
        return "red", "fetch error: %s" % (entry.get("error") or "HTTP %s" % entry.get("http_status"))
    f = entry.get("fields") or {}
    if not f.get("ok"):
        return "red", "not found at the fab (%s)" % (f.get("error") or "no record")
    if f.get("status") != "yes" or f.get("assembly_process") not in ("SMT", "THT"):
        return "red", "the fab cannot assemble it (status %s, process %s)" % (f.get("status"), f.get("assembly_process"))
    stock = f.get("stock")
    if not isinstance(stock, int) or isinstance(stock, bool):
        return "red", "stock unknown"
    if need is None:
        return "unk", "need unknown: no build_qty in 04_checks/parts_policy.json"
    if stock < need:
        return "red", "only %d in stock, need %d" % (stock, need)
    if stock < THIN_FACTOR * need:
        return "amber", "thin: stock is under %dx the need" % THIN_FACTOR
    return "green", "in stock and assemblable"


OPTION_WHY = {                                            # plain words for the build options (circuit.py OPTIONS)
    "gnss_variant": "GPS fallback: the {v} receiver with its own antenna instead of the chosen {d}, kept in case the "
                    "{d} cannot be bought",
    "usb_series": "USB option: {v} resistors in the two USB data lines instead of {d}, only if the USB signal ever "
                  "needs damping",
    "board_protector": "a battery protector on the board itself instead of relying on the protector inside the pack",
    "nav_block": "navigation block {v} instead of {d}"}


def variant_why(vn, info0, info, circ_t):
    """One plain sentence why build variant `vn` exists: its build options that differ from the default build
    (OPTION_WHY, with the circuit.py OPTIONS comment as the source) and a different battery pack."""
    out = []
    do, vo = info0.get("options") or {}, info.get("options") or {}
    for k in sorted(vo):
        if vo.get(k) != do.get(k):
            s = OPTION_WHY.get(k, "build option %s = {v} instead of {d}" % k).format(v=vo[k], d=do.get(k))
            mm = re.search(r'"%s":\s*[^#\n]*#\s*(.+)' % re.escape(k), circ_t)
            out.append(s + (" (circuit.py: %s)" % mm.group(1).strip() if mm else ""))
    dp, vp = (info0.get("pack") or {}), (info.get("pack") or {})
    if vp.get("select") and vp.get("select") != dp.get("select"):
        out.append("for the other battery pack %s (%s) instead of %s: parts matched to the pack change with it" % (
            vp["select"], vp.get("note") or "", dp.get("select") or "the default pack"))
    return "%s: %s" % (vn, "; ".join(out) if out else "differs from the default build")


def bom_model(design):
    """The BOM tab's data: None without a build BOM; else lines + snapshot facts (see the block comment above)."""
    d = pcb_root() / design
    build = d / "02_circuit" / "build"
    csvp = build / ("%s_bom_full.csv" % design)
    if not csvp.is_file():
        return None
    required_qty, research_days, rule_src = parts_rules()
    rows = read_bom(csvp)
    variants = {p.parent.name: read_bom(p) for p in sorted((build / "variants").glob("*/%s_bom_full.csv" % design))}
    pol = jload(d / "04_checks" / "parts_policy.json")
    bq = pol.get("build_qty") if isinstance(pol, dict) else None
    build_qty = bq if isinstance(bq, int) and not isinstance(bq, bool) and bq > 0 else None
    evs = sorted((d / "reports").glob("parts_evidence_*.json"))
    ev = jload(evs[-1]) if evs else None
    m = {"csv": csvp, "variants": sorted(variants), "policy": pol, "build_qty": build_qty, "rule_src": rule_src,
         "research_days": research_days, "evidence_file": evs[-1] if evs else None, "evidence": None, "age_days": None,
         "stale": False, "lines": [], "grey": []}
    if evs and not isinstance(ev, dict):
        m["evidence_error"] = "the newest snapshot %s cannot be read" % evs[-1].name
    elif isinstance(ev, dict):
        m["evidence"] = ev
        try:
            cap = datetime.datetime.fromisoformat(ev["captured_at"])
            m["captured_at"] = cap
            m["age_days"] = (datetime.datetime.now().astimezone() - cap).days
            m["stale"] = m["age_days"] > research_days
        except (KeyError, TypeError, ValueError):
            m["evidence_error"] = "snapshot %s has no readable captured_at" % evs[-1].name
    parts = (ev or {}).get("parts") or {} if isinstance(ev, dict) else {}
    # dated additive vendor queries (reports/*_vendor_overlay.json, newest name wins per SUPPLIER_PN code): they only fill
    # lines the snapshot does not hold, and every such row names its query
    overlay, overlay_meta = {}, {}
    for p in sorted((d / "reports").glob("*_vendor_overlay.json")):
        ov = jload(p)
        if isinstance(ov, dict) and isinstance(ov.get("parts"), dict):
            overlay.update({k: dict(v, queried_at=v.get("queried_at") or ov.get("queried_at"))
                            for k, v in ov["parts"].items() if isinstance(v, dict)})
            overlay_meta = {"file": "reports/" + p.name, "queried_at": ov.get("queried_at")}
    m["overlay_file"] = overlay_meta.get("file")
    notes = ref_notes(jload(d / REVIEW_DIR / "annotations.json"))
    src = jload(build / "source_manifest.json")                 # pins per part: the solder-joint count
    m["required_qty"] = required_qty

    def fitted(r):
        return not truthy(r.get("DNP")) and not truthy(r.get("BoardOnly"))

    def line_row(c, r0, fitted_refs, other_refs, qty_need, main):
        """One table row: an SUPPLIER_PN line (or a part without one) and its availability for `qty_need` per board."""
        refs = list(fitted_refs) + [x for x in other_refs if x not in fitted_refs]
        row = {"supplier_pn": c, "refs": sorted(set(refs), key=natref), "fitted": sorted(fitted_refs, key=natref), "dnp": [],
               "value": r0.get("Value") or "", "mpn": r0.get("MPN") or "", "maker": r0.get("Manufacturer") or "",
               "block": r0.get("Block") or "", "bom_class": r0.get("Class") or "", "variants": {}, "extra": {},
               "default": main, "qty_board": len(fitted_refs), "qty_g2": qty_need, "need": None, "base": None,
               "attr": None}
        e = parts.get(c) if c else None
        f = (e or {}).get("fields") or {}
        row["entry"], row["vendor"] = e, f
        if not c:
            row["colour"], row["why"] = ("red", "fitted, but has no SUPPLIER_PN part number") if main else \
                ("grey", "no part number: nothing to buy")
        else:
            if build_qty and qty_need:
                row["base"], row["attr"] = required_qty(qty_need, build_qty)
                row["need"] = row["base"] + row["attr"]
            if m["evidence"] is None:
                row["colour"], row["why"] = "unk", "no parts snapshot"
            elif e is None and not main:               # an alternative the snapshot did not look up
                row["colour"], row["why"] = "unk", "not checked: not in the parts snapshot"
            else:
                row["colour"], row["why"] = judge(e, row["need"])
        row["stock"] = f.get("stock") if isinstance(f.get("stock"), int) and not isinstance(f.get("stock"), bool) \
            else None
        ov = overlay.get(c) if c and e is None and m["evidence"] is not None else None
        if isinstance(ov, dict) and isinstance(ov.get("stock"), int) and not isinstance(ov.get("stock"), bool):
            # a line the snapshot never looked up, but a dated vendor query did: stock only (no price, no assembly
            # status), so the colour follows stock vs need and the reason names the query
            row["overlay"], row["stock"] = True, ov["stock"]
            when = str(ov.get("queried_at") or overlay_meta.get("queried_at") or "?")
            ovsrc = "stock from the fab component query of %s (%s), not the parts snapshot; price and assembly status " \
                  "not recorded there" % (when, overlay_meta.get("file", "vendor overlay"))
            if row["need"] is None:
                row["colour"], row["why"] = "unk", ovsrc
            elif ov["stock"] < row["need"]:
                row["colour"], row["why"] = "red", "only %d in stock, need %d; %s" % (ov["stock"], row["need"], ovsrc)
            elif ov["stock"] < THIN_FACTOR * row["need"]:
                row["colour"], row["why"] = "amber", "thin: stock is under %dx the need; %s" % (THIN_FACTOR, ovsrc)
            else:
                row["colour"], row["why"] = "green", "in stock; " + ovsrc
            row["fetched"] = "query " + when
            f = {"library_type": {"base": "base", "expand": "expand"}.get(ov.get("class"))} if ov.get("class") else {}
        lt = f.get("library_type")
        row["lib"] = ("Basic" if lt == "base" else "Extended") if lt else \
            {"base": "Basic", "ext": "Extended"}.get(row["bom_class"])
        row["lib_src"] = "the fab" if lt else "BOM"
        data, raw_err = vendor_raw(e) if e and f.get("ok") else (None, None)
        if data and row.get("need"):
            row["price"], row["price_note"] = vendor_price(data, row["need"])
        else:
            row["price"], row["price_note"] = None, raw_err if row.get("need") else None
        row["category"], row["spec"] = vendor_name(data) if data else ("", "")
        row["fetched"] = row.get("fetched") or (e or {}).get("fetched_at")
        if f.get("ok") and f.get("mpn") and row["mpn"] and f.get("mpn") != row["mpn"]:
            row["mpn_note"] = "the fab lists %s" % f.get("mpn")
        own = notes.get(refs[0], {}) if refs else {}
        row["kind"] = part_kind(r0.get("Symbol"), refs[0] if refs else "", " ".join(
            (own.get("what", ""), row["category"], str((data or {}).get("describe") or ""))))
        row["reasons"] = reasons_for(refs, notes)
        row["raw_data"] = data
        row["joints"] = sum(len((src.get(x) or {}).get("pins") or {}) + len((src.get(x) or {}).get("nc_pins") or [])
                            for x in row["fitted"]) if main and isinstance(src, dict) and \
            all(x in src for x in row["fitted"]) else None
        return row

    # ---- MAIN table: only the parts the fab
    # places on the default build; the test pads fold into one grey row
    main_lines, dnp_rows, pads = {}, [], []
    for r in rows:
        if truthy(r.get("BoardOnly")):
            pads.append(r)
        elif truthy(r.get("DNP")):
            dnp_rows.append(r)
        else:
            c = (r.get("SUPPLIER_PN") or "").strip()
            main_lines.setdefault(c or "NO_SUPPLIER_PN:" + r["Ref"], []).append(r)
    dnp_on_line = {}
    for r in dnp_rows:
        c = (r.get("SUPPLIER_PN") or "").strip()
        if c:
            dnp_on_line[c] = dnp_on_line.get(c, 0) + 1
    out = []
    for key, rs in main_lines.items():
        c = (rs[0].get("SUPPLIER_PN") or "").strip()
        fr = [r["Ref"] for r in rs]
        # the need follows G2, which also counts the line's empty (not fitted) spots
        out.append(line_row(c, rs[0], fr, [], len(fr) + dnp_on_line.get(c, 0), True))
    if pads:
        refs = sorted((r["Ref"] for r in pads), key=natref)
        out.append({"supplier_pn": "", "refs": refs, "fitted": [], "dnp": [], "value": "%d test pad%s, no part" % (len(refs), "" if len(refs) == 1 else "s"),
                    "mpn": "", "maker": "", "block": ", ".join(sorted({r.get("Block") or "" for r in pads} - {""})),
                    "bom_class": "", "variants": {}, "extra": {}, "default": True, "qty_board": 0, "need": None,
                    "stock": None, "lib": None, "price": None, "fetched": None, "colour": "grey",
                    "why": "bare copper pads on the board: nothing to buy or place", "entry": None, "vendor": {},
                    "grey_group": "board", "category": "", "spec": "", "reasons": reasons_for(refs, notes),
                    "kind": "Test pad"})
    m["lines"] = sorted(out, key=lambda r: (COLOR_RANK[r["colour"]], refkey(r["refs"][0]) if r["refs"] else ""))

    # ---- ALTERNATIVES AND SPARES: NOT on the board, NOT in any count or price
    info0 = jload(build / "build_info.json") or {}
    circ = d / "02_circuit" / "src" / "circuit.py"
    circ_t = circ.read_text(encoding="utf-8") if circ.is_file() else ""
    default_fit = {(r["Ref"], (r.get("SUPPLIER_PN") or "").strip()) for r in rows if fitted(r)}
    default_dnp = {r["Ref"] for r in dnp_rows}
    alt = {}
    for vn, vrows in variants.items():
        for r in vrows:
            c = (r.get("SUPPLIER_PN") or "").strip()
            if not c or not fitted(r) or (r["Ref"], c) in default_fit or r["Ref"] in default_dnp:
                continue
            a = alt.setdefault(c, {"row": r, "variants": {}})
            a["variants"].setdefault(vn, []).append(r["Ref"])
    alts = []
    for c, a in alt.items():
        refs = sorted({x for v in a["variants"].values() for x in v}, key=natref)
        row = line_row(c, a["row"], [], refs, max(len(v) for v in a["variants"].values()), False)
        row["variants"], row["alt_kind"] = a["variants"], "variant"
        row["alt_why"] = [variant_why(vn, info0, jload(build / "variants" / vn / "build_info.json") or {}, circ_t)
                          for vn in sorted(a["variants"])]
        alts.append(row)
    groups = {}
    for r in dnp_rows:
        c = (r.get("SUPPLIER_PN") or "").strip()
        groups.setdefault(c or "none:" + ((notes.get(r["Ref"]) or {}).get("what") or r["Ref"]), []).append(r)
    for key, rs in groups.items():
        c = (rs[0].get("SUPPLIER_PN") or "").strip()
        refs = sorted((r["Ref"] for r in rs), key=natref)
        row = line_row(c, rs[0], [], refs, len(refs), False)
        fits = {vn: sorted((x for x in refs if any(vr["Ref"] == x and fitted(vr) for vr in vrows)), key=natref)
                for vn, vrows in variants.items()}
        row["variants"] = {k: v for k, v in fits.items() if v}
        row["alt_kind"] = "dnp"
        row["alt_why"] = ["Empty spot on the default board: the footprint is there, the fab does not place the part" + (
            "; it is fitted in build variant %s" % ", ".join(sorted(row["variants"])) if row["variants"] else "")]
        alts.append(row)
    m["alts"] = sorted(alts, key=lambda r: (r["alt_kind"] != "variant", refkey(r["refs"][0]) if r["refs"] else ""))
    m["cost"] = cost_model(m, d)
    fit = [r for r in rows if fitted(r)]
    lines_ = {}
    for r in fit:
        if (r.get("SUPPLIER_PN") or "").strip():
            lines_.setdefault(r["SUPPLIER_PN"].strip(), (r.get("Class") or "").strip().lower())
    gen_s = str(info0.get("generated") or "")
    try:
        gen_dt = datetime.datetime.fromisoformat(gen_s)
        gen_dt = gen_dt if gen_dt.tzinfo else gen_dt.astimezone()
    except ValueError:
        gen_dt = None
    spec = str(info0.get("spec") or "")
    rm = re.search(r"intent (r\d+(?:\.\d+)*)", spec)
    m["count"] = {"parts": len(rows), "assembled": len(fit), "board_only": sum(1 for r in rows if truthy(r.get("BoardOnly"))),
                  "dnp": sum(1 for r in rows if truthy(r.get("DNP")) and not truthy(r.get("BoardOnly"))),
                  "lines": len(lines_), "basic": sum(1 for v in lines_.values() if v == "base"),
                  "extended": sum(1 for v in lines_.values() if v != "base"), "generated": gen_s or None,
                  "generated_dt": gen_dt, "revision": rm.group(1) if rm else None,
                  "not_in_snapshot": sorted(c for c in lines_ if c not in parts) if isinstance(ev, dict) else []}
    m["count"]["from_overlay"] = [c for c in m["count"]["not_in_snapshot"]
                                  if any(r.get("overlay") and r["supplier_pn"] == c for r in m["lines"])]
    return m


# ------------------------------------------------------------------------------------------------- cost estimate
# Part prices come from the snapshot's raw fab records; every fee comes from the newest reports/*cost_estimate*.md
# (cited figures); nothing is invented: a figure the report does not hold is shown as missing.
COST_QTYS = (2, 5)                                                # the fab PCBA minimum is 2; D24 = 5 boards
_FEES = {"setup": r"setup \*\*\$([\d.]+)\*\*", "stencil": r"stencil \*\*\$([\d.]+)\*\*",
         "joint": r"\*\*\$([\d.]+)/joint\*\*", "ext": r"\*\*\$([\d.]+) per Extended line\*\*"}


def cost_fees(p):
    """The fee figures of a cost-estimate report: setup, stencil, per-joint, per-Extended-line, the 4-layer
    prototype PCB band (lo, hi), the fee-exempt preferred-Extended SUPPLIER_PN numbers, the report date and the fab page
    URLs it cites; {"missing": [...]} for every figure it does not hold."""
    t = p.read_text(encoding="utf-8")
    f = {"file": p.name, "missing": []}
    for k, rx in _FEES.items():
        mm = re.search(rx, t)
        f[k] = float(mm.group(1)) if mm else None
        if not mm:
            f["missing"].append(k)
    mm = re.search(r"\*\*\$(\d+(?:\.\d+)?)-\$(\d+(?:\.\d+)?)\*\* band", t)
    f["pcb"] = (float(mm.group(1)), float(mm.group(2))) if mm else None
    if not mm:
        f["missing"].append("pcb")
    mm = re.search(r'fee-exempt "preferred Extended" lines \(([^)]*)\)', t, re.I)
    f["exempt"] = re.findall(r"C\d+", mm.group(1)) if mm else []
    mm = re.search(r"^Date:\s*(\d{4}-\d{2}-\d{2})", t, re.M)
    f["date"] = mm.group(1) if mm else None
    f["urls"] = list(dict.fromkeys(re.findall(r"https://fab\.example/(?:help/article/pcb-assembly-price|quote|news/"
                                             r"[a-z0-9-]+)", t)))
    return f


def board_outline(d):
    """(width, height) mm of the board outline's bounding box from 01_limits/current.json, or None."""
    lim = jload(d / "01_limits" / "current.json")
    try:
        pts = lim["cad_constraints"]["outline"]["polygon"]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return max(xs) - min(xs), max(ys) - min(ys)
    except (KeyError, TypeError, ValueError, IndexError):
        return None


def cost_model(m, d):
    reps = sorted((d / "reports").glob("*cost_estimate*.md"), key=lambda p: p.stat().st_mtime)
    fees = cost_fees(reps[-1]) if reps else None
    lines = [r for r in m["lines"] if r["default"] and r["fitted"] and not r.get("grey_group")]
    rq = m["required_qty"]
    c = {"fees": fees, "outline": board_outline(d), "lines": len(lines), "per_qty": {}}
    c["unpriced"] = sorted(r["supplier_pn"] for r in lines if not r.get("raw_data"))
    c["joints"] = sum(r["joints"] for r in lines) if all(r.get("joints") is not None for r in lines) else None
    c["ext"] = sorted(r["supplier_pn"] for r in lines if r.get("lib") == "Extended")
    c["exempt"] = [x for x in (fees or {}).get("exempt", []) if x in c["ext"]]
    c["tht"] = sorted(r["supplier_pn"] for r in lines if (r.get("vendor") or {}).get("assembly_process") == "THT")
    for n in COST_QTYS:
        # low: exactly the placed parts; high: + the G2 spare (max(10 %, 5) per line). the fab publishes no per-line
        # spare figure (04_checks/parts_policy.json attrition_rule), so the truth sits in between.
        lo, hi, top = 0.0, 0.0, []
        for r in lines:
            if not r.get("raw_data"):
                continue
            base, attr = rq(len(r["fitted"]), n)
            u_lo, _ = vendor_price(r["raw_data"], base)
            u_hi, _ = vendor_price(r["raw_data"], base + attr)
            if u_lo is not None and u_hi is not None:
                lo += u_lo * base
                hi += u_hi * (base + attr)
                top.append((u_lo * base, r))
        q = {"parts": (lo, hi), "top": [x[1] for x in sorted(top, key=lambda x: -x[0])[:3]]}
        if fees and not fees["missing"] and c["joints"] is not None:
            ext_hi = fees["ext"] * len(c["ext"])
            ext_lo = fees["ext"] * (len(c["ext"]) - len(c["exempt"]))
            joints = fees["joint"] * c["joints"] * n
            q["fees"] = (fees["setup"] + fees["stencil"] + joints + ext_lo, fees["setup"] + fees["stencil"] + joints
                         + ext_hi)
            q["ext"], q["joints_fee"] = (ext_lo, ext_hi), joints
            q["pcb"] = fees["pcb"]
            q["total"] = (lo + q["pcb"][0] + q["fees"][0], hi + q["pcb"][1] + q["fees"][1])
        c["per_qty"][n] = q
    return c


def money(v):
    return "$%.4f" % v if v < 0.1 else "$%.3f" % v if v < 10 else "$%.2f" % v


def when_short(s):
    try:
        return datetime.datetime.fromisoformat(s).strftime("%m-%d %H:%M")
    except (TypeError, ValueError):
        return s or ""


def row_cells(r):
    """The HTML of each cell of a parts row (shared by the main table and the alternatives list)."""
    c = {}
    c["status"] = '<span class="avail %s">%s</span><div class=why>%s</div>' % (
        r["colour"], E(COLOR_WORD[r["colour"]]), E(r["why"]))
    if r.get("grey_group"):
        name = '<div class=pt>%s</div>' % E(r["value"])
    else:
        head = r["mpn"] or r["value"] or r["supplier_pn"]
        name = '<div class=nm><b>%s</b>%s</div>%s<div class=pm>%s</div>' % (
            E(head), (" · " + E(r["category"])) if r.get("category") else "",
            '<div class=spec>%s</div>' % E(r["spec"]) if r.get("spec") else "",
            E(" · ".join(x for x in (r["value"] if r["value"] != head else "", r["maker"]) if x)))
    c["name"] = name + ('<div class=why>%s</div>' % E(r["mpn_note"]) if r.get("mpn_note") else "")
    c["kind"] = E(r.get("kind") or "Part")
    c["reasons"] = reasons_html(r.get("reasons") or [])
    c["block"] = E(r.get("block") or "")
    c["refs"] = E(", ".join(r["fitted"] or r["refs"]))
    per = str(r["qty_board"]) if r["qty_board"] else "&ndash;"
    if r.get("qty_g2") and r["qty_g2"] != r["qty_board"] and r["fitted"]:
        per += ('<div class=why title="G2 buys for every spot on the line, empty ones included">G2 counts %d</div>'
                % r["qty_g2"])
    c["per"] = per
    c["need"] = ('%d<div class=why>%d + %d spare</div>' % (r["need"], r["base"], r["attr"])) if r.get("need") \
        else "&ndash;"
    c["stock"] = "{:,}".format(r["stock"]) if r["stock"] is not None else "&ndash;"
    c["price"] = money(r["price"]) if r.get("price") is not None else (
        '<span class=why>%s</span>' % E(r["price_note"]) if r.get("price_note") else "&ndash;")
    c["lib"] = (E(r["lib"]) + ("" if r.get("lib_src") == "the fab" else ' <span class=why>(BOM)</span>')) \
        if r["lib"] else "&ndash;"
    c["link"] = ('<a href="%s" target=_blank rel="noopener noreferrer">%s</a><div class=why>%s</div>' % (
        E(FAB_PART % urllib.parse.quote(r["supplier_pn"])), E(r["supplier_pn"]), E(when_short(r["fetched"])))) if r["supplier_pn"] \
        else "&ndash;"
    return c


def bom_row(r):
    """One row of the MAIN table."""
    c = row_cells(r)
    return ('<tr class="br c-%s" data-col=%d data-ref="%s" data-stock=%d><td>%s</td><td class=nmc>%s</td>'
            '<td class=kd>%s</td><td class=rsn>%s</td><td class=blkc>%s</td><td class=refs>%s</td><td class=n>%s</td>'
            '<td class=n>%s</td><td class=n>%s</td><td class=n>%s</td><td>%s</td><td class=mono>%s</td></tr>' % (
                r["colour"], COLOR_RANK[r["colour"]], E(refkey(r["refs"][0]) if r["refs"] else "~"),
                r["stock"] if r["stock"] is not None else -1, c["status"], c["name"], c["kind"], c["reasons"],
                c["block"], c["refs"], c["per"], c["need"], c["stock"], c["price"], c["lib"], c["link"]))


def reasons_html(reasons):
    """Why we need it (annotations.json cards): the first ref (or group of refs with one card) inline, the rest in a
    "+N more" disclosure."""
    if not reasons:
        return "&ndash;"

    def one(rs, what, why):
        refs = E(", ".join(rs))
        if what is None:
            return '<div class=rs><b>%s</b> <span class=miss>annotation missing</span></div>' % refs
        return '<div class=rs><b>%s</b> %s%s</div>' % (refs, E(what), ' <span class=ry>&mdash; %s</span>' % E(why)
                                                       if why else "")
    first, rest = reasons[0], reasons[1:]
    h = one(*first)
    if rest:
        n = sum(len(rs) for rs, _, _ in rest)
        h += '<details class=rmore><summary>+%d more</summary>%s</details>' % (n, "".join(one(*x) for x in rest))
    return h


def usd(v):
    return "$%.2f" % v if v < 1000 else "${:,.0f}".format(v)


def usd_range(lo, hi):
    return usd(lo) if abs(hi - lo) < 0.005 else "%s&ndash;%s" % (usd(lo), usd(hi))


def cost_section(bm):
    """The cost ESTIMATE block (top of the BOM tab): parts only, PCB fabrication, assembly service and the assembled
    total, each for 2 and 5 boards, per board and in total."""
    c = (bm or {}).get("cost") if isinstance(bm, dict) else None
    if not c:
        return ""
    fees, pq = c["fees"], c["per_qty"]
    L = ['<section id=bom-cost><h2>Cost estimate: assembled boards from the fab</h2><p class=estim><b>ESTIMATE, not '
         'a quote.</b> Everything made and assembled by the fab: nothing for you to solder. Shipping and import duty '
         'are <b>not</b> included; the battery packs are not included either.</p>']
    probs = []
    if not fees:
        probs.append("no cost-estimate report (reports/*cost_estimate*.md) holds the fab fee figures")
    elif fees["missing"]:
        probs.append("%s does not state: %s" % (fees["file"], ", ".join(fees["missing"])))
    if c["joints"] is None:
        probs.append("solder-joint count unknown (02_circuit/build/source_manifest.json pins missing)")
    if c["unpriced"]:
        probs.append("%d of %d part lines have no price in the snapshot (%s): the parts figure is incomplete" % (
            len(c["unpriced"]), c["lines"], ", ".join(c["unpriced"][:8]) + (" ..." if len(c["unpriced"]) > 8 else "")))
    if probs:
        L.append('<div class=alarm><b>Incomplete estimate:</b><ul class=blockers>%s</ul></div>' % "".join(
            "<li>%s</li>" % E(p) for p in probs))

    def cell(n, key):
        q = pq[n]
        v = q.get(key)
        if v is None:
            return "<td class=n>&ndash;</td><td class=n>&ndash;</td>"
        lo, hi = v if isinstance(v, tuple) else (v, v)
        return "<td class=n>%s</td><td class=n>%s</td>" % (usd_range(lo, hi), usd_range(lo / n, hi / n))
    ol = c["outline"]
    size = "%.1f &times; %.1f mm disc" % ol if ol else "board size unknown"
    ok = fees and not fees["missing"] and c["joints"] is not None
    rows = [("Parts only", "every fitted part at the fab list price; low = exactly the parts placed, high = "
                           "plus spares for machine losses (10 %, at least 5 per part line; the fab publishes no "
                           "exact figure)", "parts"),
            ("PCB fabrication", "4-layer, 1.2 mm, %s; the fab makes 5 bare boards minimum" % size, "pcb"),
            ("Assembly service", ("setup %s + stencil %s + %d solder joints per board &times; %s + %d Extended part "
                                  "lines &times; %s%s" % (usd(fees["setup"]), usd(fees["stencil"]), c["joints"],
                                                          "$%g" % fees["joint"], len(c["ext"]), usd(fees["ext"]),
                                                          " (%d of them may be fee-free &ldquo;preferred&rdquo; lines)"
                                                          % len(c["exempt"]) if c["exempt"] else ""))
             if ok else "fee figures missing (see above)", "fees")]
    body = "".join('<tr><th class=cl><b>%s</b><div class=why>%s</div></th>%s%s</tr>' % (
        E(t), d, cell(COST_QTYS[0], k), cell(COST_QTYS[1], k)) for t, d, k in rows)
    body += '<tr class=tot><th class=cl><b>Assembled boards, total</b><div class=why>parts + PCB + assembly</div></th>' \
            '%s%s</tr>' % (cell(COST_QTYS[0], "total"), cell(COST_QTYS[1], "total"))
    L.append('<div class=scroll><table class=cost><thead><tr><th></th><th colspan=2>%d boards</th><th colspan=2>%d '
             'boards</th></tr><tr><th></th><th>total</th><th>per board</th><th>total</th><th>per board</th></tr>'
             '</thead><tbody>%s</tbody></table></div>' % (COST_QTYS[0], COST_QTYS[1], body))
    L.append('<p class=sub><b>Board only:</b> the %d part lines the fab places on the default build; alternatives '
             'and spares (the list at the bottom of this tab) are excluded.</p>' % c["lines"])
    if ok:
        notes = []
        for n in COST_QTYS:
            q = pq[n]
            fixed = fees["setup"] + fees["stencil"] + q["joints_fee"]
            items = sorted([("parts", q["parts"]), ("Extended-line fees", q["ext"]), ("bare PCBs", q["pcb"]),
                            ("setup + stencil + joints", (fixed, fixed))], key=lambda x: -(x[1][0] + x[1][1]))
            notes.append("at %d boards %s" % (n, ", ".join("%s %s" % (k, usd_range(*v)) for k, v in items)))
        top = pq[COST_QTYS[1]]["top"]
        L.append('<p class=sub><b>What dominates</b> (largest first): %s. Most expensive parts: %s.</p>' % (
            "; ".join(notes), E(", ".join("%s %s" % (r["fitted"][0], r["mpn"] or r["value"]) for r in top))))
        L.append('<p class=sub>Fee figures from <code>reports/%s</code> (dated %s; the fab pages it cites%s): setup, '
                 'stencil and the per-joint fee from the assembly-price page; the %s per Extended line is carried from '
                 'the earlier '
                 'estimate (not re-read); the PCB price is the band that report gives for a 4-layer prototype '
                 '(the exact figure needs the live quote with the Gerbers, after layout). Part prices: the parts '
                 'snapshot%s. Joints counted from the pins in the circuit source (shield and mounting pads can add a '
                 'few).%s</p>' % (
                     E(fees["file"]), E(fees["date"] or "?"),
                     ": %s" % ", ".join('<a href="%s" target=_blank rel="noopener noreferrer">%s</a>' % (E(u), E(
                         u.split("fab.example/")[1])) for u in fees["urls"]) if fees["urls"] else "",
                     usd(fees["ext"]), (" " + E(bm["evidence_file"].name)) if bm.get("evidence_file") else "",
                     (" Through-hole lines (%s) cost more per joint than shown." % E(", ".join(c["tht"])))
                     if c["tht"] else ""))
    L.append("</section>")
    return "".join(L)


def bom_section(bm, design):
    L = [cost_section(bm), '<section id=bom-parts><h2>Parts and availability at the fab</h2>']
    if bm is None:
        L.append('<p class=alarm><b>No build BOM yet</b> (<code>02_circuit/build/%s_bom_full.csv</code>): the parts '
                 'cannot be listed until the circuit is built.</p></section>' % E(design))
        return "".join(L)
    if "error" in bm and "lines" not in bm:
        L.append('<p class=alarm><b>The parts list could not be read:</b> %s</p></section>' % E(bm["error"]))
        return "".join(L)
    rows = bm["lines"]                                     # the MAIN table: the default build as the fab places it
    alts = bm.get("alts") or []                            # alternatives and spares: never counted, never priced
    dflt = [r for r in rows if not r.get("grey_group") and r["colour"] != "grey"]
    cnt = {c: sum(1 for r in rows if r["colour"] == c) for c in COLOR_RANK}
    L.append('<p class=sub>Every part the fab places on the board (the default build), one row per part number '
             '(SUPPLIER_PN). <b>Green</b> = the fab can assemble it and has enough in stock for the build; <b>amber</b> = '
             'enough, but under %dx what we need (it could run out); <b>red</b> = not enough stock, cannot be '
             'assembled, not found, or the lookup failed: it has to be replaced or re-checked; <b>grey</b> = nothing '
             'to buy (test pads). Backups, build variants and empty spots are in the separate list below and never '
             'in a count or price. Name and price come from the fab record of the part; <b>Why we need it</b> is '
             'its card from the schematic annotations.</p>' % THIN_FACTOR)
    ev = bm.get("evidence")
    if ev is None:
        L.append('<div class=alarm><b>No parts snapshot yet: availability is NOT known.</b> %s. No colours are shown '
                 'until one exists; run <code>pcbsys parts-snapshot --design %s</code> (public the fab lookups, read '
                 'only).</div>' % (E(bm["evidence_error"]) if bm.get("evidence_error") else
                                   "<code>reports/parts_evidence_&lt;stamp&gt;.json</code> is missing", E(design)))
    elif bm.get("evidence_error"):
        L.append('<div class=alarm><b>Snapshot problem:</b> %s</div>' % E(bm["evidence_error"]))
    if bm["build_qty"] is None:
        L.append('<div class=alarm><b>No build quantity</b> (<code>04_checks/parts_policy.json</code> '
                 '<code>build_qty</code>): the need per part cannot be worked out.</div>')
    # summary strip: the MAIN table only
    tiles = "".join('<div class="bk %s"><b>%d</b><span>%s</span></div>' % (c, cnt[c], E(COLOR_WORD[c]))
                    for c in ("green", "amber", "red", "grey", "unk") if cnt[c] or (ev is not None and c in
                                                                                   ("green", "red")))
    basic = sum(1 for r in dflt if r["lib"] == "Basic")
    ext = sum(1 for r in dflt if r["lib"] == "Extended")
    mx = (bm.get("policy") or {}).get("max_extended_lines") if isinstance(bm.get("policy"), dict) else None
    snap = "none"
    if ev is not None and bm.get("captured_at"):
        snap = "%s (%s)" % (bm["captured_at"].strftime("%Y-%m-%d %H:%M"), "today" if bm["age_days"] == 0 else
                            "%d day%s old" % (bm["age_days"], "" if bm["age_days"] == 1 else "s"))
    L.append(build_count_html(bm))
    L.append('<div class=bsum>%s</div>' % tiles)
    L.append('<div class=pills style="margin-top:10px"><span class=pill>part lines on the board <b>%d</b></span>'
             '<span class=pill>Basic <b>%d</b> &middot; Extended <b>%d</b>%s</span>'
             '<span class=pill>build <b>%s boards</b></span><span class="pill%s">snapshot <b>%s</b>%s</span></div>' % (
                 len(dflt), basic, ext, " (limit %d)" % mx if isinstance(mx, int) else "",
                 bm["build_qty"] if bm["build_qty"] else "?", " bad" if bm["stale"] or ev is None else "", E(snap),
                 " &middot; <b>STALE</b> (over %d days)" % bm["research_days"] if bm["stale"] else ""))
    red_d = [r for r in dflt if r["colour"] == "red"]
    if red_d:
        L.append('<div class=alarm><b>To be replaced (%d):</b><ul class=blockers>%s</ul></div>' % (len(red_d), "".join(
            '<li><b>%s</b> %s (%s): %s</li>' % (E(r["supplier_pn"] or "no SUPPLIER_PN"), E(r["value"]),
                                               E(", ".join(r["fitted"] or r["refs"])), E(r["why"])) for r in red_d)))
    elif ev is not None and dflt:
        L.append('<p class=okline><b>Nothing to replace on the board</b>: every part line is available for %s '
                 'boards.</p>' % (bm["build_qty"] or "?"))
    # the MAIN table
    L.append('<div class=bomtools><input type=search id=bom-filter placeholder="Filter: ref, value, part number, SUPPLIER_PN" '
             'aria-label="filter the parts table"><span class=sub>Sort:</span><button type=button data-sort=col '
             'aria-pressed=true>colour</button><button type=button data-sort=ref aria-pressed=false>ref</button>'
             '<button type=button data-sort=stock aria-pressed=false>stock</button><span class=sub><b id=bom-shown>%d'
             '</b> rows</span></div>' % len(rows))
    L.append('<p class="sub phone">Wide table: swipe sideways inside it.</p><div class=scroll><table class=bom '
             'id=bom-table><thead><tr><th>Status</th><th>Name</th><th>Type</th><th>Why we need it</th><th>Block</th>'
             '<th>Where (refs)</th><th>Per board</th><th>Needed</th><th>In stock</th><th>Unit price</th>'
             '<th>Basic / Ext.</th><th>the fab</th></tr></thead><tbody>%s</tbody></table></div>'
             % "".join(bom_row(r) for r in rows))
    src = [E(os.path.relpath(bm["csv"], pcb_root() / design).replace(os.sep, "/"))]
    if bm["variants"]:
        src.append("%d variants (%s)" % (len(bm["variants"]), E(", ".join(bm["variants"]))))
    if bm.get("evidence_file"):
        src.append(E("reports/" + bm["evidence_file"].name))
    if (bm.get("count") or {}).get("from_overlay"):
        src.append(E(bm["overlay_file"]) + " (stock only, lines not in the snapshot)")
    L.append('<p class=sub>Needed = parts per board &times; %s boards + spare for machine losses (the larger of 10 %% '
             'and 5 parts), the same rule as the parts gate G2 (<code>%s</code>); G2 also counts the empty spots that '
             'share a part number. Unit price: the fab list price in USD at the needed quantity, parts only (no '
             'assembly or Extended-line fees). Sources: <code>%s</code>.</p></section>' % (
                 bm["build_qty"] or "?", E(bm["rule_src"]), "</code>, <code>".join(src)))
    L.append(alts_section(alts, bm["build_qty"]))
    return "".join(L)


def build_count_html(bm):
    """The part count of the CURRENT build (the BOM CSV itself: every reference, assembled / not fitted / board-only,
    SUPPLIER_PN lines by the BOM's Basic / Extended class) and a notice when the parts snapshot predates the build."""
    c = bm.get("count") or {}
    if not c:
        return ""
    out = ['<p class=sub><b>Current build %s</b> (<code>02_circuit/build</code>, generated %s): <b>%d parts</b> = %d '
           'assembled + %d not fitted (DNP) + %d board-only; <b>%d SUPPLIER_PN lines</b> = %d Basic + %d Extended (BOM class).'
           '</p>' % (E(c.get("revision") or "?"), E(c.get("generated") or "?"), c["parts"], c["assembled"], c["dnp"],
                     c["board_only"], c["lines"], c["basic"], c["extended"])]
    cap, gen = bm.get("captured_at"), c.get("generated_dt")
    if bm.get("evidence") is not None and cap and gen and cap < gen:
        miss = c.get("not_in_snapshot") or []
        ovl = [x for x in miss if x in (c.get("from_overlay") or [])]
        rest = [x for x in miss if x not in ovl]
        txt = []
        if ovl:
            txt.append("%d line%s not in it take%s stock only from the dated vendor query <code>%s</code> (no price, "
                       "no assembly status): %s." % (len(ovl), "" if len(ovl) == 1 else "s", "s" if len(ovl) == 1
                                                     else "", E(bm.get("overlay_file") or "?"), E(", ".join(ovl))))
        if rest:
            txt.append("%d line%s of this build %s in neither and show%s as not in the snapshot: %s." % (
                len(rest), "" if len(rest) == 1 else "s", "is" if len(rest) == 1 else "are",
                "s" if len(rest) == 1 else "", E(", ".join(rest))))
        out.append('<div class="alarm soft"><b>The parts snapshot (%s) is older than this build (%s).</b> Stock, price '
                   'and the Basic / Extended split in the table come from that snapshot; %s</div>' % (
                       E(cap.strftime("%Y-%m-%d %H:%M")), E(gen.strftime("%Y-%m-%d %H:%M")),
                       " ".join(txt) if miss else
                       "every line of this build is in it, but its figures may have moved since."))
    return "".join(out)


def alts_section(alts, build_qty):
    """Alternatives and spares: build-variant parts and the default build's empty spots. Same colour
    rule; nothing here enters a count, a tile, the badge or the cost."""
    if not alts:
        return ""
    var = [r for r in alts if r.get("alt_kind") == "variant"]
    dnp = [r for r in alts if r.get("alt_kind") == "dnp"]

    def rows_html(rs):
        return "".join(alt_row(r) for r in rs)
    head = ('<thead><tr><th>Status</th><th>Name</th><th>Type</th><th>Why it exists / why it is not fitted</th>'
            '<th>Where (refs)</th><th>Needed if used</th><th>In stock</th><th>Unit price</th><th>Basic / Ext.</th>'
            '<th>the fab</th></tr></thead>')
    L = ['<section id=bom-alts><h2>Alternatives and spares: NOT on the board, NOT in the price</h2>'
         '<p class=sub>Parts that are only used if a build option is chosen, and the empty spots of the board. the fab '
         'places none of them in the default build; they are checked for availability (same colours) so a switch '
         'stays possible, and none of them is in any count, tile or cost above.</p>']
    if var:
        L.append('<h3 class=h3>Build alternatives (%d)</h3><div class=scroll><table class="bom alts">%s<tbody>%s'
                 '</tbody></table></div>' % (len(var), head, rows_html(var)))
    if dnp:
        L.append('<h3 class=h3 style="margin-top:14px">Empty spots on the default board (%d part%s)</h3>'
                 '<div class=scroll><table class="bom alts">%s<tbody>%s</tbody></table></div>' % (
                     sum(len(r["refs"]) for r in dnp), "" if sum(len(r["refs"]) for r in dnp) == 1 else "s", head,
                     rows_html(dnp)))
    if build_qty:
        L.append('<p class=sub>Needed if used = the parts it would take on %s boards, spare included.</p>' % build_qty)
    L.append("</section>")
    return "".join(L)


def alt_row(r):
    """One row of the alternatives and spares list: why it exists (the variant sentence) or why the spot is empty,
    the part's own card, and where it would go."""
    c = row_cells(r)
    whys = "".join(('<div class=aw><b>%s:</b> %s</div>' % tuple(E(x) for x in w.split(": ", 1)))
                   if r.get("alt_kind") == "variant" and ": " in w else '<div class=aw>%s</div>' % E(w)
                   for w in r.get("alt_why") or [])
    where = E(", ".join(r["refs"])) + "".join('<div class=why>fitted in variant %s: %s</div>' % (E(v), E(", ".join(x)))
                                              for v, x in sorted(r["variants"].items()))
    return ('<tr class="ar c-%s"><td>%s</td><td class=nmc>%s</td><td class=kd>%s</td><td class=rsn>%s%s</td>'
            '<td class=refs>%s</td><td class=n>%s</td><td class=n>%s</td><td class=n>%s</td><td>%s</td>'
            '<td class=mono>%s</td></tr>' % (r["colour"], c["status"], c["name"], c["kind"], whys, c["reasons"], where,
                                             c["need"], c["stock"], c["price"], c["lib"], c["link"]))


BOM_JS = r"""(function(){var tb=document.getElementById("bom-table");if(!tb)return;var body=tb.tBodies[0],
rows=[].slice.call(body.rows),f=document.getElementById("bom-filter"),cnt=document.getElementById("bom-shown"),
btns=[].slice.call(document.querySelectorAll("[data-sort]"));
function byRef(a,b){var x=a.getAttribute("data-ref"),y=b.getAttribute("data-ref");return x<y?-1:x>y?1:0;}
function sort(k){rows.sort(function(a,b){var x,y;if(k!="ref"){x=+a.getAttribute(k=="stock"?"data-stock":"data-col");
y=+b.getAttribute(k=="stock"?"data-stock":"data-col");if(x!=y)return x-y;}return byRef(a,b);});
rows.forEach(function(r){body.appendChild(r);});
btns.forEach(function(b){b.setAttribute("aria-pressed",b.getAttribute("data-sort")==k?"true":"false");});}
btns.forEach(function(b){b.addEventListener("click",function(){sort(b.getAttribute("data-sort"));});});
if(f)f.addEventListener("input",function(){var q=f.value.trim().toLowerCase(),n=0;rows.forEach(function(r){
var on=!q||r.textContent.toLowerCase().indexOf(q)>=0;r.hidden=!on;if(on)n++;});if(cnt)cnt.textContent=n;});
})();"""


# ------------------------------------------------------------------------------------------------- placement
#. reports/placement/
# index.json (manager-kept, schema echoes.pcb.placement_report/1) + the images beside it, one card per study.
PLACEMENT_BUDGET = 4 * 1024 * 1024                              # placement images, base64 bytes
VERDICT_CLASS = {"rejected": "rejected", "running": "running", "passed": "passed"}
_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif",
         ".svg": "image/svg+xml"}


def plain_name(s):
    """A file name that stays inside its folder (no separators, no '..'), or None."""
    return s if isinstance(s, str) and s and s == pathlib.PurePath(s).name and s not in (".", "..") \
        and "/" not in s and "\\" not in s else None


def placement_model(design):
    pdir = pcb_root() / design / "reports" / "placement"
    idx = pdir / "index.json"
    if not idx.is_file():
        return None
    j = jload(idx)
    if not isinstance(j, dict):
        return {"error": "reports/placement/index.json cannot be read", "dir": pdir}
    return {"dir": pdir, "index": j}


def encode_images(paths, budget=PLACEMENT_BUDGET):
    """{path: data URI}: images over 200 KB re-encoded as JPEG with PIL (the largest size / quality that keeps the set
    within `budget`); without PIL (or for a file PIL cannot open) the file as it is, said on stderr."""
    try:
        from PIL import Image
    except ImportError:
        Image = None
        if any(p.stat().st_size > 200 * 1024 for p in paths):
            print("REVIEW_WARN placement images embedded unrecompressed (no PIL: run with the circuit venv)",
                  file=sys.stderr)
    out = {}
    for maxpx, q in ((2400, 85), (2000, 80), (1600, 74), (1200, 68), (900, 60)):
        out, total = {}, 0
        for p in paths:
            raw = p.read_bytes()
            mime, data = _MIME.get(p.suffix.lower(), "image/png"), raw
            if Image is not None and len(raw) > 200 * 1024 and p.suffix.lower() != ".svg":
                try:
                    im = Image.open(io.BytesIO(raw))
                    im.load()
                    if im.mode in ("RGBA", "LA", "P"):
                        rgba = im.convert("RGBA")
                        bg = Image.new("RGB", rgba.size, (255, 255, 255))
                        bg.paste(rgba, mask=rgba.split()[3])
                        im = bg
                    elif im.mode != "RGB":
                        im = im.convert("RGB")
                    im.thumbnail((maxpx, maxpx))
                    buf = io.BytesIO()
                    im.save(buf, "JPEG", quality=q, optimize=True, progressive=True)
                    if buf.tell() < len(raw):
                        mime, data = "image/jpeg", buf.getvalue()
                except Exception as e:  # noqa: BLE001 - embed the file as it is, and say so
                    print("REVIEW_WARN %s embedded as is (%s: %s)" % (p.name, type(e).__name__, e), file=sys.stderr)
            uri = "data:%s;base64,%s" % (mime, base64.b64encode(data).decode())
            out[p] = uri
            total += len(uri)
        if total <= budget or Image is None:
            break
    return out


def study_revision(s, j):
    """The circuit (netlist) revision a placement study places: its `circuit_rev` / `netlist_rev` / `revision` field,
    else the first rX.Y in its title, else the rX.Y of the index's `history_label`; None when none names one."""
    for k in ("circuit_rev", "netlist_rev", "revision"):
        if s.get(k):
            return str(s[k])
    for txt in (str(s.get("title") or ""), str(j.get("history_label") or "")):
        m = re.search(r"\b(r\d+(?:\.\d+)*)", txt)
        if m:
            return m.group(1)
    return None


def _study_body(s, pdir, uris, k, lazy):
    """The inside of one study card; `lazy` keeps the image data in data-src until the card is expanded."""
    body = []
    if s.get("verdict_text"):
        body.append('<p class=vt>%s</p>' % E(str(s["verdict_text"])))
    figs = []
    for im in s.get("images") or []:
        im = im if isinstance(im, dict) else {}
        n = plain_name(im.get("file"))
        cap = str(im.get("caption") or n or "")
        if not n or (pdir / n) not in uris:
            figs.append('<p class=lerr>image missing: <code>%s</code></p>' % E(str(im.get("file"))))
            continue
        figs.append('<figure class=pimg data-zoom="pl-img-%d" data-label="%s" tabindex=0 role=button '
                    'aria-label="Open image: %s"><img id="pl-img-%d" loading=lazy alt="%s" %s="%s">'
                    '<figcaption>%s</figcaption></figure>' % (k, E(cap), E(cap), k, E(cap), "data-src" if lazy else "src",
                                                             uris[pdir / n], E(cap)))
        k += 1
    if figs:
        body.append('<div class=pimgs>%s</div>' % "".join(figs))
    elif not s.get("images"):
        body.append('<p class=muted>No images yet.</p>')
    fs = [x for x in s.get("findings") or [] if isinstance(x, str)]
    if fs:
        body.append('<h3 class=h3>Findings</h3><ul class=blockers>%s</ul>' % "".join("<li>%s</li>" % E(x) for x in fs))
    nf = s.get("notes_file")
    if nf:
        n = plain_name(nf)
        if n and (pdir / n).is_file():
            body.append('<p class=sub>Notes: <a href="%s">%s</a></p>' % (
                E("../reports/placement/" + urllib.parse.quote(n)), E("reports/placement/" + n)))
        else:
            body.append('<p class=lerr>notes file missing: <code>%s</code></p>' % E(str(nf)))
    return "".join(body), k


def placement_split(pm, cur_rev):
    """(current studies, archived studies) of the placement index: a study is current only when its netlist revision
    equals the current circuit_spec revision; everything else (older circuit, unknown revision, unknown current
    revision) is ARCHIVED."""
    j = (pm or {}).get("index") or {}
    studies = [s for s in j.get("studies") or [] if isinstance(s, dict)]
    cur = [s for s in studies if cur_rev and study_revision(s, j) == cur_rev]
    return cur, [s for s in studies if not any(s is c for c in cur)]


def placement_section(pm, design, cur_rev=None):
    L = ['<section id=placement-studies><h2>Placement: where the parts go on the board</h2>']
    head = ('<div class=pnone><b>No placement yet for %s</b><p>The current circuit has not been placed on the board. '
            'Earlier studies placed an earlier circuit and are archived below.</p></div>' % E(cur_rev or "the current "
                                                                                             "circuit"))
    if cur_rev is None:
        head = ('<div class=alarm><b>Current circuit revision unknown</b> (newest <code>00_intent/circuit_spec_r*.md'
                '</code> names none): every study is shown as archived.</div>')
    if pm is None:
        L.append(head + '<p class=muted>No placement report yet (<code>reports/placement/index.json</code>).</p>'
                 '</section>')
        return "".join(L)
    if "error" in pm:
        L.append('<p class=alarm><b>%s</b></p></section>' % E(pm["error"]))
        return "".join(L)
    j, pdir = pm["index"], pm["dir"]
    cur, arch = placement_split(pm, cur_rev)
    want = []
    for s in cur + arch:
        for im in s.get("images") or []:
            n = plain_name((im or {}).get("file")) if isinstance(im, dict) else None
            if n and (pdir / n).is_file():
                want.append(pdir / n)
    uris = encode_images(list(dict.fromkeys(want)))
    k = 0
    status = []
    if j.get("status"):
        status.append('<div class=next><b>%s</b> %s</div>' % ("Status:" if cur else "Status at the time:",
                                                              E(str(j["status"]))))
    if j.get("note"):
        status.append('<p class=sub>%s</p>' % E(str(j["note"])))
    if cur:                                                      # file order: the manager keeps it newest first
        L.append('<p class=sub>Current circuit <b>%s</b>: %d placement stud%s.</p>' % (
            E(cur_rev), len(cur), "y" if len(cur) == 1 else "ies"))
        L.extend(status)
        cards = []
        for s in cur:
            v = str(s.get("verdict") or "?")
            body, k = _study_body(s, pdir, uris, k, False)
            cards.append('<article class=pcard id="placement-%s"><div class=ph><b class=pt>%s</b><span class="vbadge %s">'
                         '%s</span></div><div class=sub>%s &middot; netlist %s</div>%s</article>' % (
                             E(re.sub(r"[^A-Za-z0-9_-]", "_", str(s.get("id") or k))),
                             E(str(s.get("title") or s.get("id") or "study")), VERDICT_CLASS.get(v, "other"), E(v),
                             E(str(s.get("when") or "")), E(cur_rev), body))
        L.append('<div class=pcards>%s</div>' % "".join(cards))
    else:
        L.append(head)
    if arch:
        rows = []
        for s in arch:
            v = str(s.get("verdict") or "?")
            body, k = _study_body(s, pdir, uris, k, True)
            rows.append('<details class="pcard parch" id="placement-%s"><summary><span class="vbadge archived">ARCHIVED'
                        '</span> <b class=pt>%s</b> <span class=sub>netlist %s &middot; %s &middot; verdict then: %s'
                        '</span></summary>%s</details>' % (
                            E(re.sub(r"[^A-Za-z0-9_-]", "_", str(s.get("id") or k))),
                            E(str(s.get("title") or s.get("id") or "study")), E(study_revision(s, j) or "unknown"),
                            E(str(s.get("when") or "")), E(v), body))
        L.append('<h3 class=h3>Archived studies (%d): an earlier circuit, not the current %s</h3>%s%s'
                 '<div class=parchs>%s</div>' % (
                     len(arch), E(cur_rev or "circuit"),
                     '<p class="alarm soft">%s</p>' % E(str(j["history_label"])) if j.get("history_label") else "",
                     "" if cur else "".join(status), "".join(rows)))
    elif not cur:
        L.append('<p class=muted>No placement studies yet.</p>')
    L.append('<p class=sub>Tap an image to zoom; archived images load when their card is opened. Kept by the manager in '
             '<code>reports/placement/index.json</code>%s.</p></section>' % (
                 ", updated %s" % E(str(j["updated"])) if j.get("updated") else ""))
    return "".join(L)


PLACE_JS = r"""(function(){[].forEach.call(document.querySelectorAll("details.parch"),function(d){
function load(){if(!d.open)return;[].forEach.call(d.querySelectorAll("img[data-src]"),function(i){
i.src=i.getAttribute("data-src");i.removeAttribute("data-src");});}d.addEventListener("toggle",load);load();});})();"""


# ------------------------------------------------------------------------------------------------- BOM per revision
#no BOM tab; the PCB and Routing tab carries one button per circuit revision that has a BOM snapshot
# reports/bom/<rev>/bom.json (schema echoes.pcb.bom_snapshot/1). The current build's snapshot is (re)written when it is
# missing or its input fingerprint changed, and every button renders from the file it reads back, so a revision keeps
# its BOM after it is archived. A build whose revision is unknown is shown live and not saved.
BOM_SNAP_SCHEMA = "echoes.pcb.bom_snapshot/1"
_BOM_DROP = {"entry", "vendor", "raw_data", "required_qty"}
_REV_DIR = re.compile(r"^r\d+(?:\.\d+)*$")


def _bom_inputs(design, bm):
    """sha256 over the name + sha256 of every input the BOM view is computed from (the snapshot fingerprint)."""
    d = pcb_root() / design
    build = d / "02_circuit" / "build"
    ps = [bm.get("csv"), bm.get("evidence_file"), d / "04_checks" / "parts_policy.json", d / REVIEW_DIR /
          "annotations.json", build / "source_manifest.json", build / "build_info.json"]
    ps += sorted(build.glob("variants/*/%s_bom_full.csv" % design)) + sorted((d / "reports").glob("*_vendor_overlay.json"))
    ps += sorted((d / "reports").glob("*cost_estimate*.md"))
    h = hashlib.sha256()
    for p in ps:
        if p and pathlib.Path(p).is_file():
            h.update(("%s:%s\n" % (pathlib.Path(p).name,
                                   hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest())).encode())
    return h.hexdigest()


def _bom_dump(x, d):
    if isinstance(x, dict):
        return {str(k): _bom_dump(v, d) for k, v in x.items() if k not in _BOM_DROP and not callable(v)}
    if isinstance(x, (list, tuple)):
        return [_bom_dump(v, d) for v in x]
    if isinstance(x, pathlib.PurePath):
        try:
            return {"$path": pathlib.Path(x).relative_to(d).as_posix()}
        except ValueError:
            return {"$path": str(x)}
    if isinstance(x, datetime.datetime):
        return {"$dt": x.isoformat()}
    if x is None or isinstance(x, (str, int, float, bool)):
        return x
    return str(x)


def _bom_revive(x, d):
    if isinstance(x, dict):
        if set(x) == {"$path"}:
            return d / x["$path"]
        if set(x) == {"$dt"}:
            return datetime.datetime.fromisoformat(x["$dt"])
        return {k: _bom_revive(v, d) for k, v in x.items()}
    if isinstance(x, list):
        v = [_bom_revive(y, d) for y in x]
        return tuple(v) if len(v) == 2 and all(isinstance(y, (int, float)) and not isinstance(y, bool) for y in v) else v
    return x


def bom_snapshot_model(j, design):
    """The BOM view model of a reports/bom/<rev>/bom.json: paths / datetimes / (lo, hi) pairs restored, the G2 rule
    function re-attached and the snapshot age recomputed for today."""
    d = pcb_root() / design
    m = _bom_revive(j["model"], d)
    m["required_qty"], research_days, _ = parts_rules()
    if isinstance(m.get("cost"), dict) and isinstance(m["cost"].get("per_qty"), dict):
        m["cost"]["per_qty"] = {int(k): v for k, v in m["cost"]["per_qty"].items()}
    cap = m.get("captured_at")
    if isinstance(cap, datetime.datetime):
        m["age_days"] = (datetime.datetime.now().astimezone() - cap).days
        m["stale"] = m["age_days"] > (m.get("research_days") or research_days)
    return m


def bom_revisions(design, bm, spec_rev):
    """[{rev, bm, live, file, written, error}] newest revision first: every reports/bom/<rev>/bom.json, the current
    build's (re)written first when missing or out of date. `live` marks the current build's revision."""
    d = pcb_root() / design
    root = d / "reports" / "bom"
    out, live_rev, err = [], None, None
    if isinstance(bm, dict) and "lines" in bm:
        live_rev = (bm.get("count") or {}).get("revision") or spec_rev
        if live_rev and not _REV_DIR.match(live_rev):
            live_rev = None
        if live_rev:
            f = root / live_rev / "bom.json"
            fp = _bom_inputs(design, bm)
            old = jload(f)
            if not (isinstance(old, dict) and old.get("schema") == BOM_SNAP_SCHEMA and old.get("fingerprint") == fp):
                snap = {"schema": BOM_SNAP_SCHEMA, "design": design, "revision": live_rev,
                        "written": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                        "fingerprint": fp, "note": "Generated by review_report.py from the build BOM, the parts snapshot "
                        "and the cost report of this revision; never hand-edited. Kept after the revision is archived.",
                        "source": {"bom_csv": _bom_dump(bm.get("csv"), d), "parts_snapshot":
                                   bm["evidence_file"].name if bm.get("evidence_file") else None},
                        "model": _bom_dump(bm, d)}
                try:
                    f.parent.mkdir(parents=True, exist_ok=True)
                    tmp = f.with_suffix(".tmp")
                    tmp.write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8")
                    os.replace(tmp, f)
                except OSError as e:
                    err = "the BOM snapshot %s could not be written (%s): shown live, not saved" % (f, e)
                    print("REVIEW_WARN " + err, file=sys.stderr)
    if live_rev is None and isinstance(bm, dict) and "lines" in bm:
        out.append({"rev": None, "bm": bm, "live": True, "file": None, "written": None})
    elif err:
        out.append({"rev": live_rev, "bm": bm, "live": True, "file": None, "written": None, "error": err})
    snaps = sorted(root.glob("*/bom.json"), key=lambda p: tuple(int(x) for x in re.findall(r"\d+", p.parent.name)),
                   reverse=True) if root.is_dir() else []
    for f in snaps:
        rev = f.parent.name
        if not _REV_DIR.match(rev) or (err and rev == live_rev):
            continue
        j = jload(f)
        row = {"rev": rev, "live": rev == live_rev, "file": f,
               "written": j.get("written") if isinstance(j, dict) else None}
        try:
            if not (isinstance(j, dict) and j.get("schema") == BOM_SNAP_SCHEMA and isinstance(j.get("model"), dict)):
                raise ValueError("not an %s file" % BOM_SNAP_SCHEMA)
            row["bm"] = bom_snapshot_model(j, design)
        except Exception as e:  # noqa: BLE001 - the button stays and says why it is empty
            row["bm"], row["error"] = None, "reports/bom/%s/bom.json cannot be read: %s" % (rev, e)
        out.append(row)
    return out


BOMREV_JS = r"""(function(){var bs=[].slice.call(document.querySelectorAll("[data-bomrev]"));if(!bs.length)return;
function set(b,on){b.setAttribute("aria-expanded",on?"true":"false");var p=document.getElementById(b.getAttribute("aria-controls"));
if(p)p.hidden=!on;}
bs.forEach(function(b){b.addEventListener("click",function(){var on=b.getAttribute("aria-expanded")!="true";
bs.forEach(function(x){set(x,x===b&&on);});});});
document.addEventListener("echoes:reveal",function(e){var x=document.getElementById(e.detail);if(!x)return;var p=x.closest(".bomrev");
if(!p&&e.detail=="bom"){var c=document.querySelector("[data-bomrev][data-current]");if(c)p=document.getElementById(c.getAttribute("aria-controls"));}
if(!p)return;bs.forEach(function(b){set(b,b.getAttribute("aria-controls")==p.id);});});})();"""


def bom_revisions_section(revs, design, spec_rev, bm_live, extra_current=""):
    """The "BOM per revision" button row (PCB and Routing tab) and one toggled panel per button; the current one holds
    the full BOM view (cost estimate, parts and availability, alternatives and spares)."""
    L = ['<section id=bom class=bomrevs><h2>BOM per revision</h2><p class=sub>One button per circuit revision with a '
         'saved parts list (<code>reports/bom/&lt;rev&gt;/bom.json</code>). The current revision opens the full view: '
         'the fab / SUPPLIER_PN availability, the cost estimate and the main list apart from the alternatives and spares. '
         'Archived placement studies of earlier circuits have no BOM.</p>']
    if isinstance(bm_live, dict) and "error" in bm_live and "lines" not in bm_live:
        L.append('<p class=alarm><b>The current parts list could not be read:</b> %s</p>' % E(bm_live["error"]))
    if not revs:
        L.append('<p class=alarm><b>No build BOM yet</b> (<code>02_circuit/build/%s_bom_full.csv</code>) and no saved '
                 'BOM snapshot: the parts cannot be listed until the circuit is built.</p>%s</section>' % (
                     E(design), extra_current))
        return "".join(L)
    cur_i = next((i for i, r in enumerate(revs) if r["rev"] and r["rev"] == spec_rev), None)
    if cur_i is None:
        cur_i = next((i for i, r in enumerate(revs) if r["live"]), 0)
    buttons, panels = [], []
    for i, r in enumerate(revs):
        rev = r["rev"]
        slug = re.sub(r"[^A-Za-z0-9_-]", "_", rev or "current")
        pid = "bom-rev-" + slug
        cur = i == cur_i
        tag = "current" if cur and (rev == spec_rev or rev is None) else "latest build" if cur else "archived"
        b = r.get("bm") if isinstance(r.get("bm"), dict) else None
        nred = sum(1 for x in (b or {}).get("lines") or [] if x["colour"] == "red" and x["default"]) if b else 0
        badge = (' <span class="tb r" title="%d red part line%s">%d red</span>' % (nred, "" if nred == 1 else "s", nred)
                 if nred else "")
        if b is not None and "lines" in b and b.get("evidence") is None:
            badge = ' <span class="tb r" title="no parts snapshot">?</span>'
        buttons.append('<button type=button class="bomrev-b%s" data-bomrev%s aria-expanded=false aria-controls="%s">'
                       'BOM %s <span class=bomtag>%s</span>%s</button>' % (
                           " cur" if cur else "", " data-current" if cur else "", pid, E(rev or "(revision unknown)"),
                           E(tag), badge))
        note = []
        if r.get("error"):
            note.append('<div class=alarm><b>%s</b></div>' % E(r["error"]))
        if r.get("file"):
            note.append('<p class=sub>Saved snapshot <code>%s</code>, written %s.%s</p>' % (
                E(os.path.relpath(r["file"], pcb_root() / design).replace(os.sep, "/")), E(str(r.get("written") or "?")),
                "" if cur else " An earlier circuit revision: kept as it was, not re-checked."))
        elif rev is None:
            note.append('<p class=sub>The current build names no circuit revision, so this list is shown live and not '
                        'saved.</p>')
        body = bom_section(b, design) if b is not None else ""
        if cur:
            body = ds.exports() + body + extra_current
        else:                                     # unique ids; the sort / filter script drives the current table only
            body = body.replace("id=bom-", "id=bom%s-" % slug).replace("data-sort=", "data-sortx=")
        panels.append('<div id="%s" class=bomrev hidden>%s%s</div>' % (pid, "".join(note), body))
    L.append('<div class=bomrow role=group aria-label="BOM per revision">%s</div>%s</section>' % (
        "".join(buttons), "".join(panels)))
    return "".join(L)


def intent_revisions(d):
    """One row per circuit revision from 00_intentthe Revisions tab must track every design-intent
    change): the "Revision rX.Y (date, title): summary" headers of circuit_spec_r*.md (an older spec without them: its
    H1 revision and first date) merged with change_manifest_r*.json (date, revision, trigger, open_for_owner count)."""
    rows = {}

    def row(rev):
        return rows.setdefault(rev, {"revision": rev, "date": None, "title": "", "summary": "", "open_for_owner": None,
                                     "sources": []})
    for p in sorted((d / "00_intent").glob("circuit_spec_r*.md")):
        try:
            lines = p.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError):
            continue
        hit = False
        for i, ln in enumerate(lines):
            m = re.match(r"^Revision (r\d+(?:\.\d+)*) \((\d{4}-\d{2}-\d{2})[,;]?\s*([^)]*)\):?\s*(.*)$", ln)
            if not m:
                continue
            hit = True
            cont, k = [m.group(4).strip()], i + 1
            while k < len(lines) and lines[k].strip() and not lines[k].startswith(("Revision ", "#", ">")):
                cont.append(lines[k].strip())
                k += 1
            r = row(m.group(1))
            summ = " ".join(x for x in cont if x)
            r.update(date=r["date"] or m.group(2), title=m.group(3).strip() or r["title"],
                     summary=summ[:320] + ("..." if len(summ) > 320 else ""))
            r["sources"].append("00_intent/" + p.name)
        if not hit and lines:
            m = re.search(r"\b(r\d+(?:\.\d+)*)\b", lines[0])
            dm = next((x for x in (re.search(r"\d{4}-\d{2}-\d{2}", ln) for ln in lines[:12]) if x), None)
            if m:
                r = row(m.group(1))
                r["date"] = r["date"] or (dm.group(0) if dm else None)
                r["title"] = r["title"] or lines[0].lstrip("# ").strip()
                r["sources"].append("00_intent/" + p.name)
    for p in sorted((d / "00_intent").glob("change_manifest_r*_*.json")):
        j = jload(p)
        if not isinstance(j, dict):
            continue
        rev = revlabel(str(j.get("revision") or p.stem))
        r = row(rev)
        r["date"] = r["date"] or j.get("date")
        trig = j.get("trigger") if isinstance(j.get("trigger"), dict) else {}
        t = trig.get("brief") or next((v for v in trig.values() if isinstance(v, str)), "") or next(
            (c.get("what") for c in j.get("changes") or [] if isinstance(c, dict) and c.get("what")), "")
        if t and not r["title"]:
            r["title"] = t[:200]
        elif t and not r["summary"]:
            r["summary"] = t[:320]
        if isinstance(j.get("open_for_owner"), list):
            r["open_for_owner"] = len(j["open_for_owner"])
        r["sources"].append("00_intent/" + p.name)
    return sorted(rows.values(), key=lambda r: tuple(int(x) for x in re.findall(r"\d+", r["revision"])), reverse=True)


# ------------------------------------------------------------------------------------------------- tabs
SCHEMATICS_JS = r"""(function(){var root=document.getElementById("sheets");if(!root)return;
var tabs=Array.from(root.querySelectorAll("[data-schematic-group]"));
function group(key,focus,persist){tabs.forEach(function(t){var on=t.dataset.schematicGroup===key;
t.setAttribute("aria-selected",on?"true":"false");t.tabIndex=on?0:-1;
document.getElementById(t.getAttribute("aria-controls")).hidden=!on;if(on&&focus)t.focus();});
if(persist)try{history.replaceState(null,"","#schematics/"+key);}catch(e){}}
function view(button,focus){var p=button.closest("[data-schematic-panel]");
p.querySelectorAll("[data-schematic-view]").forEach(function(b){var on=b===button;
b.setAttribute("aria-pressed",on?"true":"false");document.getElementById(b.getAttribute("aria-controls")).hidden=!on;});
if(focus)button.focus();}
function keys(items,index,e,select){var n=e.key==="ArrowRight"?index+1:e.key==="ArrowLeft"?index-1:
e.key==="Home"?0:e.key==="End"?items.length-1:null;if(n===null)return;
e.preventDefault();select(items[(n+items.length)%items.length]);}
tabs.forEach(function(t,i){t.addEventListener("click",function(){group(t.dataset.schematicGroup,false,true);});
t.addEventListener("keydown",function(e){keys(tabs,i,e,function(b){group(b.dataset.schematicGroup,true,true);});});});
root.querySelectorAll(".schematic-selectors").forEach(function(p){var choices=Array.from(p.querySelectorAll("button"));
choices.forEach(function(b,i){b.addEventListener("click",function(){view(b);});
b.addEventListener("keydown",function(e){keys(choices,i,e,function(x){view(x,true);});});});});
document.addEventListener("echoes:reveal",function(e){var x=document.getElementById(e.detail);if(!x||!root.contains(x))return;
var p=x.closest("[data-schematic-panel]");if(!p)return;group(p.dataset.schematicPanel);
var selected=x.closest(".schematic-view");if(selected)p.querySelectorAll("[data-schematic-view]").forEach(function(b){
if(b.getAttribute("aria-controls")===selected.id)view(b);});});
})();"""

# (fewer tabs): the decisions live at the top of the Validation tab (#decisions still jumps there) and
# "Now working on" is a collapsible bar under the tab bar on every tab (#now opens it), not a tab
# (second pass): "Your decisions & validation" (tab id stays `validation`), the BOM tab is gone (its
# view is the "BOM per revision" row of PCB and Routing, #bom), the circuit lines moved to Schematics
TABS = (("architecture", "System architecture"), ("schematics", "Schematics"),
        ("validation", "Your decisions &amp; validation"), ("review", "Review"),
        ("placement", "PCB and Routing"), ("revisions", "Revisions"))
OLD_TAB_NAMES = (("Validation & decisions", "Your decisions & validation"),)   # texts written before the rename
TABS_JS = r"""(function(){var tabs=[].slice.call(document.querySelectorAll('[role=tab][data-tab]'));if(!tabs.length)return;
var bar=document.querySelector('[role=tablist]'),K="echoes.dashboard.tab.v1."+(bar.getAttribute("data-design")||"");
var aliases=bar.getAttribute("data-layout")==="simple"?{placement:"pcb",schematics:"schematic"}:{};
function canonical(n){return aliases[n]||n;}
function name(t){return t.getAttribute("data-tab");}
function panel(t){return document.getElementById(t.getAttribute("aria-controls"));}
function show(n,focus){n=canonical(n);var hit=null;tabs.forEach(function(t){if(name(t)==n)hit=t;});if(!hit)return false;
tabs.forEach(function(t){var on=t===hit;t.setAttribute("aria-selected",on?"true":"false");t.tabIndex=on?0:-1;
panel(t).hidden=!on;});try{window.localStorage.setItem(K,n);}catch(e){}if(focus)hit.focus();return true;}
function target(id){if(aliases[id])return document.getElementById("panel-"+canonical(id));
var m=/^schematics\/(controller|power|navigation)$/.exec(id);
return document.getElementById(m?"schematic-group-"+m[1]:id);}
function reveal(id){var x=target(id),p=x&&x.closest('[role=tabpanel][data-tab]');if(!x)return false;
if(p)show(p.getAttribute("data-tab"));for(var a=x;a;a=a.parentElement)if(a.tagName=="DETAILS")a.open=true;
document.dispatchEvent(new CustomEvent("echoes:reveal",{detail:x.id}));return true;}
function fromHash(){var h="";try{h=decodeURIComponent((location.hash||"").slice(1));}catch(e){}if(!h)return false;
if(show(h))return true;if(!reveal(h))return false;target(h).scrollIntoView();return true;}
function setHash(n){n=canonical(n);try{history.replaceState(null,"",n==name(tabs[0])?location.pathname+location.search:"#"+n);}catch(e){}}
function top(){var h=document.querySelector("header");if(!h||!window.scrollTo)return;var y=h.getBoundingClientRect().bottom+
(window.pageYOffset||0);if((window.pageYOffset||0)>y)window.scrollTo(0,y);}
tabs.forEach(function(t,i){t.addEventListener("click",function(e){if(e&&(e.button>0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey))return;
if(e)e.preventDefault();show(name(t));setHash(name(t));top();});
t.addEventListener("keydown",function(e){var j=e.key=="ArrowRight"?i+1:e.key=="ArrowLeft"?i-1:e.key=="Home"?0:
e.key=="End"?tabs.length-1:null;if(j==null)return;e.preventDefault();j=(j+tabs.length)%tabs.length;show(name(tabs[j]),true);
setHash(name(tabs[j]));top();});});
document.addEventListener("click",function(e){if(e.button>0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;
var a=e.target.closest&&e.target.closest('a[href^="#"]');if(!a)return;
try{reveal(decodeURIComponent(a.getAttribute("href").slice(1)));}catch(e){}});
document.addEventListener("echoes:navigate",function(e){if(reveal(e.detail))setHash(e.detail);});
window.addEventListener("hashchange",fromHash);
if(!fromHash()){var s=null;try{s=window.localStorage.getItem(K);}catch(e){}if(!s||!show(s))show(name(tabs[0]));}
})();"""


def tab_bar(design, badges, shown, all_tabs=TABS, layout=None):
    """The sticky tab bar: the tabs in `shown` (`all_tabs` order); the first one is selected without JS."""
    tabs = [(k, label) for k, label in all_tabs if k in shown]
    return ('<nav class=tabs role=tablist aria-label="page sections" data-design="%s"%s>%s</nav>' % (E(design),
        ' data-layout="simple"' if layout == "simple" else "", "".join(
        '<a role=tab id="tab-%s" data-tab="%s" aria-controls="panel-%s" aria-selected="%s" '
        'tabindex=%d href="#%s">%s%s</a>' % (k, k, k, "true" if i == 0 else "false", 0 if i == 0 else -1, k, label,
                                        badges.get(k, "")) for i, (k, label) in enumerate(tabs))))


# ------------------------------------------------------------------------------------------------- page
CSS = """
:root{--bg:#f3f5f2;--card:#ffffff;--ink:#17211d;--mut:#5f6b66;--line:#d9dfdb;--acc:#1d6b56;--acc2:#e3efe9;
--ok:#2f8a57;--warn:#c28a17;--bad:#c23b33;--blk:#8a8f8c;--na:#d3d8d5;--info:#2f6db5;color-scheme:light}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#0f1512;--card:#161e1a;--ink:#e3eae6;
--mut:#9aa7a1;--line:#2a3530;--acc:#4fb394;--acc2:#1c2c25;--ok:#4cb57a;--warn:#e0a93a;--bad:#e5645b;--blk:#7d8581;
--na:#2c3631;--info:#6aa3e6;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#0f1512;--card:#161e1a;--ink:#e3eae6;--mut:#9aa7a1;--line:#2a3530;--acc:#4fb394;
--acc2:#1c2c25;--ok:#4cb57a;--warn:#e0a93a;--bad:#e5645b;--blk:#7d8581;--na:#2c3631;--info:#6aa3e6;color-scheme:dark}
body{background:var(--bg);color:var(--ink);font:15px/1.5 "IBM Plex Sans",system-ui,-apple-system,"Segoe UI",sans-serif;
margin:0;padding-inline:16px;padding-block:20px 60px}
main{max-width:1040px;margin:0 auto;display:grid;gap:28px;grid-template-columns:minmax(0,1fr)}
html{overflow-x:clip} main>*,section{min-width:0;max-width:100%}
section,header{overflow-wrap:anywhere} section[id],[id^=line-],.lgh,.pcard{scroll-margin-top:64px}
h1{font-size:26px;margin:0;letter-spacing:-.01em;text-wrap:balance}
h2{font-size:13px;text-transform:uppercase;letter-spacing:.08em;color:var(--acc);margin:0 0 10px}
section{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:18px 20px}
.muted,.sub{color:var(--mut)} .sub{font-size:13px}
code,.mono{font-family:"IBM Plex Mono",ui-monospace,Consolas,monospace;font-size:12.5px}
header{display:grid;gap:10px}
.pills{display:flex;flex-wrap:wrap;gap:8px}
.pill{display:inline-flex;gap:6px;align-items:center;border:1px solid var(--line);border-radius:999px;
padding:3px 10px;font-size:13px;background:var(--card)}
.pill b{font-weight:600} .pill.ok b{color:var(--ok)} .pill.bad b{color:var(--bad)} .pill.blk b{color:var(--blk)}
.next{background:var(--acc2);border-radius:8px;padding:10px 14px;font-size:14px}
.nowbar{background:var(--card);border:1.5px solid var(--acc);border-radius:10px;padding:0;scroll-margin-top:64px}
.nowbar>summary{display:flex;gap:10px;align-items:center;padding:8px 14px;cursor:pointer;font-size:13.5px;min-width:0;
list-style:none} .nowbar>summary::-webkit-details-marker{display:none}
.nowbar>summary::before{content:"\\25B8";color:var(--acc);flex:none} .nowbar[open]>summary::before{content:"\\25BE"}
.nowk{font-weight:600;color:var(--acc);flex:none;white-space:nowrap} .nowh{flex:1 1 auto;min-width:0;overflow:hidden;
text-overflow:ellipsis;white-space:nowrap} .nowbar>summary .tb,.nowbar>summary .tst,.nowbar>summary .nt,.nowbar>summary .badge{flex:none;
white-space:nowrap} .nowbody{padding:4px 16px 14px;border-top:1px solid var(--line)}
@media (max-width:640px){.nowbar>summary .nt{display:none}}
.nh{margin:0 0 8px;font-size:14.5px} .nt{font-size:12px;color:var(--mut);
font-weight:400} .nl{list-style:none;margin:0;padding:0;display:grid;gap:6px}
.nw{display:grid;grid-template-columns:18px minmax(0,1fr);gap:8px;align-items:start;font-size:13.5px}
.ni{font-size:14px;line-height:1.3} .nd{color:var(--mut);font-size:12.5px} .nw.s-done b{color:var(--mut);font-weight:500}
.nu{margin:4px 0 0;padding:0 0 0 14px;font-size:12.5px;display:grid;gap:2px} .nu li{list-style:disc;color:var(--ink)}
.nu li:last-child{font-weight:600} .nu .nt{font-family:"IBM Plex Mono",Consolas,monospace}
.qs{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,300px),1fr));gap:12px}
.q{border:1px solid var(--line);border-radius:8px;padding:12px 14px;display:grid;gap:6px;align-content:start}
.q h3{margin:0;font-size:15px} .q.done{opacity:.72} .q .k{font-size:12px;color:var(--mut)} .q p{margin:0;font-size:13.5px}
.q ul{margin:0;padding-left:18px;font-size:13px} .q li.rec{font-weight:600}
.q li.rec::after{content:"  suggested";font-weight:400;color:var(--acc);font-size:12px}
.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:18px}
.two>*{min-width:0}
.chart{width:100%;height:auto;display:block}
.chart text{fill:var(--ink);font:11.5px "IBM Plex Sans",system-ui,sans-serif}
.chart .tick{fill:var(--mut);font-size:10.5px} .chart .val{font-family:"IBM Plex Mono",Consolas,monospace;font-size:11px}
.chart .inbar{fill:#fff;font-size:10.5px;font-weight:600}
.chart .grid{stroke:var(--line);stroke-width:1} .chart .axis{stroke:var(--mut);stroke-width:1.2}
.chart .ok,.dot.ok,.cell.ok{fill:var(--ok);background:var(--ok)} .chart .warn,.cell.warn{fill:var(--warn);background:var(--warn)}
.chart .bad,.dot.bad,.cell.bad{fill:var(--bad);background:var(--bad)} .chart .blk,.dot.blk{fill:var(--blk);background:var(--blk)}
.chart .acc{fill:var(--acc)} .sev-s{fill:var(--bad)} .sev-m{fill:var(--warn)} .sev-n{fill:var(--blk)}
.legend{display:flex;flex-wrap:wrap;gap:14px;font-size:12px;color:var(--mut);margin-top:6px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px;vertical-align:-1px}
table{border-collapse:collapse;font-size:13px} th{font-weight:500;color:var(--mut);text-align:center;padding:4px 10px}
th.gl{text-align:left;color:var(--ink);font-weight:600;white-space:nowrap} th.gl span{color:var(--mut);font-weight:400}
td{text-align:center;padding:5px 10px}
.dot{display:inline-block;width:14px;height:14px;border-radius:50%;background:var(--na)} .dot.na{background:var(--na)}
.cell{display:inline-grid;place-items:center;min-width:30px;height:24px;border-radius:5px;color:#fff;font-weight:600;
font-size:12.5px} .cell.z{background:var(--na)}
.scroll{overflow-x:auto;max-width:100%;overflow-wrap:normal}
.tl{display:grid;gap:12px}
.tl .r{display:grid;grid-template-columns:70px 1fr;gap:12px}
.tl .r b{color:var(--acc);font-family:"IBM Plex Mono",Consolas,monospace}
.tl ul{margin:0;padding-left:18px;font-size:13.5px}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}
.chip{font-family:"IBM Plex Mono",Consolas,monospace;font-size:12px;border-radius:5px;padding:2px 7px;
border:1px solid var(--line)} .chip.add{border-color:var(--ok);color:var(--ok)} .chip.rem{border-color:var(--bad);
color:var(--bad)} .chip.chg{border-color:var(--warn);color:var(--warn)}
.sheets{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,230px),1fr));gap:12px}
.schematic-tabs{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin:18px 0}
.schematic-tabs button,.schematic-selectors button,.schematic-actions button{font:inherit;color:var(--ink);
border:1px solid var(--line);background:var(--card);border-radius:8px;padding:12px;cursor:pointer;min-height:44px}
.schematic-tabs button[aria-selected=true],.schematic-selectors button[aria-pressed=true]{background:var(--acc);color:var(--card)}
.schematic-tabs button{font-size:15px;font-weight:600}.schematic-selectors,.schematic-actions{display:flex;gap:10px;flex-wrap:wrap;
align-items:center;margin:12px 0}.schematic-selectors button{padding:8px 12px}.schematic-actions a{font-size:13px}
.schematic-group[hidden],.schematic-view[hidden],.schematic-selectors[hidden]{display:none}
.schematic-view h3{font-size:20px;margin:18px 0 8px}
.schematic-readiness{border-left:3px solid var(--info);padding:10px 14px;background:var(--card);font-size:13px}
.schematic-errors{color:var(--bad);overflow-wrap:anywhere}.schematic-empty{padding:28px;border:1px dashed var(--line);
border-radius:8px;color:var(--mut)}.schematic-large{margin:14px 0;width:100%}.schematic-large img{width:100%;height:auto}
.schematic-history{margin-top:28px;border-top:1px solid var(--line);padding-top:18px}.schematic-history summary{font-size:14px}
.schematic-history section{padding:14px 0}.schematic-history .sheet{margin:0}
@media(max-width:650px){.schematic-tabs{grid-template-columns:1fr;gap:6px}.schematic-tabs button{text-align:left}
.schematic-actions{gap:12px}.schematic-selectors button{flex:1 1 140px}.schematic-view h3{font-size:17px}}
.sheet{border:1px solid var(--line);border-radius:8px;overflow:hidden;background:var(--card)}
.sheet img{display:block;width:100%;height:auto;background:#f5f4ee}
.sheet div{display:flex;justify-content:space-between;gap:8px;padding:6px 10px;font-size:12.5px}
.badge{font-size:11px;border-radius:4px;padding:1px 6px;background:var(--acc2);color:var(--acc);white-space:nowrap}
.badge.chg{background:var(--warn);color:#fff}
details summary{cursor:pointer;color:var(--acc);font-size:13px}
.h3{font-size:14px;margin:0 0 8px}
.sheet{cursor:zoom-in} .sheet:hover{border-color:var(--acc)}
.sheet p.purpose{margin:0;padding:0 10px 8px;font-size:12.5px;color:var(--ink)} .sheet p.purpose.miss{color:var(--warn)}
.flow{list-style:none;margin:0 0 6px;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));
gap:8px}
.flow li{border:1px solid var(--line);border-radius:8px;padding:8px 10px;display:grid;grid-template-columns:22px 1fr;
gap:0 8px;align-items:center} .flow li.active{border-color:var(--acc);background:var(--acc2)}
.flow li svg{width:20px;height:20px;grid-row:span 2} .flow b{font-size:13px;font-weight:600;line-height:1.25}
.flow span{font-size:12px;color:var(--mut)}
.st circle,.st path{stroke-width:2} .st.done circle{fill:var(--ok)}
.st.done path{fill:none;stroke:#fff;stroke-linecap:round;stroke-linejoin:round} .st.active path{fill:var(--acc)}
.st.started circle{fill:none;stroke:var(--warn)} .st.started path{fill:var(--warn)}
.st.waiting circle{fill:none;stroke:var(--blk);stroke-dasharray:3 2.6}
.legend .st{width:13px;height:13px;vertical-align:-2px;margin-right:4px}
.hbars{display:grid;gap:7px} .hb{display:grid;grid-template-columns:minmax(0,1.2fr) minmax(0,2fr) auto;gap:10px;
align-items:center;font-size:13px} .hl{line-height:1.25}
.ht{height:14px;background:var(--acc2);border-radius:3px;overflow:hidden} .ht i{display:block;height:100%;
background:var(--acc)} .hv{font-family:"IBM Plex Mono",Consolas,monospace;font-size:12px;white-space:nowrap}
@media (max-width:560px){.hb{grid-template-columns:1fr auto}.hb .ht{grid-column:1/-1;grid-row:2}}
.vw{position:fixed;inset:0;z-index:50;background:var(--bg);display:grid;grid-template-rows:auto auto minmax(0,1fr);
grid-template-columns:minmax(0,1fr)}
.vw[hidden]{display:none}
.vw-bar{display:flex;gap:8px;align-items:center;padding:8px 12px;border-bottom:1px solid var(--line);
background:var(--card)} .vw-bar .sp{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.vw-bar button{font:inherit;min-width:36px;height:34px;border:1px solid var(--line);border-radius:6px;
background:var(--card);color:var(--ink);cursor:pointer}
.vw-layers{display:flex;flex-wrap:wrap;gap:6px;align-items:center;padding:7px 12px;border-bottom:1px solid var(--line);font-size:12px}
.vw-layers[hidden]{display:none}.vw-layers button,.schematic-layer-open{font:inherit;border:1px solid var(--line);border-radius:6px;
background:var(--card);color:var(--ink);padding:7px 10px;cursor:pointer}
.vw-layers button[aria-pressed=true]{background:var(--acc2);border-color:var(--acc);font-weight:600}
#vw-layer-note{color:var(--mut)}.schematic-layer-open{margin:0 0 12px}
.vw-body{grid-row:3;display:grid;grid-template-columns:minmax(0,1fr) 350px;min-height:0}
@media (max-width:760px){.vw-body{grid-template-columns:minmax(0,1fr);grid-template-rows:minmax(0,1fr) minmax(0,40vh)}
.vw-side{border-left:0;border-top:1px solid var(--line)}}
.vw-stage{position:relative;overflow:hidden;touch-action:none;background:#f5f4ee;cursor:grab}
.vw-stage:active{cursor:grabbing}
.vw-pan{position:absolute;left:0;top:0;transform-origin:0 0;--z:1;user-select:none} .vw-pan img{display:block;width:100%;height:100%}
#vw-wire-overlay{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;overflow:visible}
.wire-highlight{stroke:#008fa8;stroke-width:4;stroke-linecap:round;opacity:.8}
.pin-hit{position:absolute;transform:translate(-50%,-50%) scale(calc(1 / var(--z)));transform-origin:center;
width:18px;height:18px;padding:0;border-radius:50%;border:1.5px solid white;background:#087c91;color:white;
font:600 10px/14px "IBM Plex Mono",Consolas,monospace;cursor:pointer;z-index:2}
.pin-hit.unconnected{background:#687078}.pin-hit.reserved{background:#986d12}
.pin-hit.on{background:var(--bad);outline:2px solid var(--ink);z-index:3}
.part-hit{position:absolute;display:block;margin:0;padding:0;border:0;border-radius:2px;background:transparent;cursor:pointer}
.part-hit:hover,.part-hit.on{background:#1688a318;outline:calc(2px / var(--z)) solid var(--acc);outline-offset:calc(2px / var(--z))}
.mk{position:absolute;transform:translate(-50%,-100%) scale(calc(1 / var(--z)));transform-origin:50% 100%;
min-width:20px;height:20px;padding:0 5px;border-radius:10px;border:1.5px solid var(--card);background:var(--acc);
color:var(--card);font:600 11px/16px "IBM Plex Mono",Consolas,monospace;cursor:pointer;box-shadow:0 1px 3px #0006;z-index:1}
.mk.left{transform:translate(-100%,-50%) scale(calc(1 / var(--z)));transform-origin:100% 50%}
.mk.miss{background:var(--warn)} .mk.dnp{background:var(--blk)}
.mk.on{background:var(--bad);z-index:2;outline:2px solid var(--ink)}
.vw-side{overflow:hidden;min-height:0;border-left:1px solid var(--line);background:var(--card);padding:12px;display:grid;gap:10px;
grid-template-columns:minmax(0,1fr);grid-template-rows:auto minmax(0,1fr)}
.vw-card{max-height:30vh;overflow:auto;font-size:14px;border:1px solid var(--line);border-radius:8px;padding:10px 12px}
.vw-card p{margin:5px 0 0;font-size:13.5px} .vw-card .why,.vw-card .grp{color:var(--mut)}
.vw-card .dnp{color:var(--blk);font-weight:600} .miss{color:var(--warn)}
.vw-list{margin:0;padding:0;list-style:none;display:grid;align-content:start;gap:5px;font-size:12.5px;overflow:auto;min-height:0;overscroll-behavior:contain}
.vw-list button{font:inherit;background:none;border:1px solid transparent;color:var(--ink);text-align:left;padding:8px;width:100%;
cursor:pointer;border-radius:6px} .vw-list button:hover{background:var(--acc2)} .vw-list li.miss button{color:var(--warn)}
.vw-list button.on{background:var(--acc2);border-color:var(--acc);box-shadow:inset 3px 0 var(--acc)}
.vw-list .part-name,.vw-list .part-what,.vw-list .part-why{display:block}
.part-meta{display:block;font-size:12px;color:var(--mut);margin-top:3px;overflow-wrap:anywhere}
.part-net{font-family:"IBM Plex Mono",Consolas,monospace;overflow-wrap:anywhere}.pin-note{border-left:3px solid var(--warn);padding-left:8px}
.vw-list .part-copy,.part-copy{font:11px "IBM Plex Sans",sans-serif;width:auto;min-height:26px;padding:3px 8px;margin:3px 0 5px 8px;
border:1px solid var(--line);border-radius:5px;color:var(--ink);background:var(--card);cursor:pointer}
.copy-buffer{position:fixed;left:-10000px;top:0}
.vw-list .part-what{margin-top:3px}.vw-list .part-why{margin-top:4px;color:var(--mut);font-size:12px}
@media(max-width:760px){.vw-card{max-height:13vh}.vw-side{padding:8px;gap:6px}}
.blockers{margin:10px 0 0;padding-left:18px;font-size:13.5px}
a{color:var(--acc)} :focus-visible{outline:2px solid var(--acc);outline-offset:2px}
.ht i.ok{background:var(--ok)} .ht i.bad{background:var(--bad)}
.lgh{margin-top:18px} .lgh .sub{font-weight:400}
.lcards{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,290px),1fr));gap:12px}
.lcard{border:1px solid var(--line);border-radius:8px;padding:10px 12px;display:grid;gap:5px;align-content:start;
min-width:0} .lcard.isread{border-color:var(--ok)} .lcard.flash{outline:3px solid var(--acc)}
.lh{display:flex;gap:8px;align-items:baseline} .lid{font-family:"IBM Plex Mono",Consolas,monospace;color:var(--acc);
font-size:13px} .lt{font-weight:600;font-size:14px;line-height:1.3}
.lmeta{display:flex;flex-wrap:wrap;gap:6px} .kchip,.fchip{font-size:11.5px;border:1px solid var(--line);
border-radius:999px;padding:0 8px;color:var(--mut)} .k-power{border-color:var(--warn);color:var(--warn)}
.k-ground{border-color:var(--blk)} .k-signal,.k-control,.k-rf{border-color:var(--acc);color:var(--acc)}
.k-analog{border-color:var(--ok);color:var(--ok)} .fchip.off{border-style:dashed}
.lcard p{margin:0;font-size:13.5px} .lcard .ly{color:var(--mut)}
.lcard .lnum{font-family:"IBM Plex Mono",Consolas,monospace;font-size:12px}
.lerr{color:var(--bad);font-size:12.5px;margin:6px 0 0} .lnote{color:var(--warn);font-size:12.5px}
.rd{display:flex;gap:6px;align-items:center;font-size:12.5px;color:var(--mut);cursor:pointer;justify-self:start}
.lchain{width:100%;max-width:360px;height:auto;display:block;margin:4px 0}
.lchain text{fill:var(--ink);font:11px "IBM Plex Sans",system-ui,sans-serif} .lchain .lref{font-weight:600}
.lchain .lpin{fill:var(--mut);font:10.5px "IBM Plex Mono",Consolas,monospace}
.lchain .lnet{fill:var(--acc);font:600 10.5px "IBM Plex Mono",Consolas,monospace}
.lchain .lbox{fill:var(--card);stroke:var(--acc);stroke-width:1.3} .lchain .lbox.dnp{stroke:var(--blk);
stroke-dasharray:4 3} .lchain .llink{stroke:var(--acc);stroke-width:2}
.lchain .lpill{fill:var(--acc2);stroke:var(--acc);stroke-width:1} .lchain .lpill.gnd{fill:var(--na);stroke:var(--blk)}
.lchain .ltap line{stroke:var(--mut);stroke-width:1.2} .lchain .ltap circle{fill:var(--mut)}
.lchain .ltap text{fill:var(--mut);font-size:10.5px} .lchain .ltap.dnp line{stroke-dasharray:3 2}
.lchain .unk,.lchain .ltap.unk line{stroke:var(--bad)} .lchain .ltap.unk text{fill:var(--bad)}
.vw-card .lns{color:var(--ink)} .vw-card .lns.miss{color:var(--warn)}
.vw-card .lnk{font:12px "IBM Plex Mono",Consolas,monospace;margin:2px 4px 0 0;padding:1px 7px;border-radius:5px;
border:1px solid var(--acc);background:var(--acc2);color:var(--acc);cursor:pointer}
.tabs{position:sticky;top:0;z-index:20;display:flex;gap:2px;background:var(--bg);border-bottom:1.5px solid var(--line);
overflow-x:auto;overflow-y:hidden;scrollbar-width:thin;margin:-6px -16px -12px;padding:6px 16px 0;
box-shadow:0 6px 8px -8px #0004}
.tabs [role=tab]{text-decoration:none;font:inherit;font-size:14.5px;font-weight:600;background:none;border:0;border-bottom:3px solid
transparent;color:var(--mut);padding:9px 14px 7px;cursor:pointer;white-space:nowrap;display:inline-flex;gap:7px;
align-items:center} .tabs [role=tab]:hover{color:var(--ink)}
.tabs [role=tab][aria-selected=true]{color:var(--acc);border-bottom-color:var(--acc)}
.tb{font-size:11px;border-radius:999px;padding:0 7px;background:var(--na);color:var(--ink);font-weight:600}
.tb.r{background:var(--bad);color:#fff} .tb.i{background:var(--info);color:#fff} .tb.w{background:var(--warn);color:#fff}
.tst{font-size:11px;color:var(--mut);font-weight:400}
.tp{display:grid;gap:28px;min-width:0;grid-template-columns:minmax(0,1fr)} .tp[hidden]{display:none}
#decisions{scroll-margin-top:64px;min-width:0}
.alarm{border:1.5px solid var(--bad);background:color-mix(in srgb,var(--bad) 9%,var(--card));border-radius:8px;
padding:10px 14px;margin:10px 0;font-size:14px} .alarm.soft{border-color:var(--warn);
background:color-mix(in srgb,var(--warn) 9%,var(--card))} .alarm .blockers{margin-top:4px}
.okline{border-left:4px solid var(--ok);padding:6px 12px;margin:10px 0;font-size:14px}
.bsum{display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:10px;margin-top:6px}
.bk{border:1px solid var(--line);border-radius:8px;padding:8px 12px;display:grid;gap:0}
.bk b{font:600 24px/1.2 "IBM Plex Mono",Consolas,monospace} .bk span{font-size:12.5px;color:var(--mut)}
.bk.green{border-color:var(--ok)} .bk.green b{color:var(--ok)} .bk.amber{border-color:var(--warn)}
.bk.amber b{color:var(--warn)} .bk.red{border-color:var(--bad)} .bk.red b{color:var(--bad)} .bk.grey b{color:var(--blk)}
.bk.unk{border-style:dashed} .bk.unk b{color:var(--mut)}
.bk.vred{border-style:dashed;border-color:var(--warn)} .bk.vred b{color:var(--bad)}
.pill{overflow-wrap:normal;flex-wrap:wrap} .pill b{white-space:nowrap}
.avail{display:inline-block;font-size:11.5px;font-weight:600;border-radius:4px;padding:1px 7px;color:#fff;
white-space:nowrap} .avail.green{background:var(--ok)} .avail.amber{background:var(--warn)}
.avail.red{background:var(--bad)} .avail.grey{background:var(--blk)}
.avail.unk{background:none;color:var(--mut);border:1px dashed var(--mut)}
.bomtools{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:14px 0 8px}
.bomtools input{font:inherit;font-size:14px;flex:1 1 220px;min-width:0;padding:6px 10px;border:1px solid var(--line);
border-radius:6px;background:var(--card);color:var(--ink)}
.bomtools button{font:inherit;font-size:13px;padding:4px 10px;border:1px solid var(--line);border-radius:6px;
background:var(--card);color:var(--ink);cursor:pointer}
.bomtools button[aria-pressed=true]{border-color:var(--acc);background:var(--acc2);color:var(--acc)}
table.bom{width:100%;font-size:12.5px;min-width:1240px} table.bom th{text-align:left;white-space:nowrap;
border-bottom:1.5px solid var(--line);padding:6px 8px}
table.bom td{text-align:left;vertical-align:top;border-bottom:1px solid var(--line);padding:6px 8px}
table.bom td.n{text-align:right;font-family:"IBM Plex Mono",Consolas,monospace;white-space:nowrap}
table.bom td.refs{font-family:"IBM Plex Mono",Consolas,monospace;font-size:11.5px;max-width:190px}
table.bom tr.c-red td:first-child{box-shadow:inset 4px 0 var(--bad)}
table.bom tr.c-amber td:first-child{box-shadow:inset 4px 0 var(--warn)}
table.bom tr.c-green td:first-child{box-shadow:inset 4px 0 var(--ok)}
table.bom tr.c-grey td:first-child{box-shadow:inset 4px 0 var(--blk)}
table.bom tr.c-red{background:color-mix(in srgb,var(--bad) 6%,transparent)}
.bom .why{font:11.5px/1.35 "IBM Plex Sans",system-ui,sans-serif;color:var(--mut);margin-top:2px;white-space:normal}
.bom .pt{font-weight:600} .bom .pm{font-size:11.5px;color:var(--mut)}
.bom td.nmc{min-width:190px;max-width:240px} .bom .nm{line-height:1.35} .bom .nm b{font-family:"IBM Plex Mono",
Consolas,monospace;font-size:12px} .bom .spec{font-size:11.5px;color:var(--ink);opacity:.85;margin-top:1px}
.bom td.kd{min-width:92px;font-weight:600} .bom td.blkc{min-width:100px;font-size:12px;color:var(--mut)}
.bom td.rsn{min-width:260px;max-width:340px} .bom .rs{margin:0 0 3px;line-height:1.35} .bom .rs b{font-family:
"IBM Plex Mono",Consolas,monospace;font-size:11.5px;margin-right:3px} .bom .ry{color:var(--mut)}
.bom .rmore summary{font-size:12px;margin:2px 0} .bom .aw{margin:0 0 4px;line-height:1.35}
table.bom.alts{min-width:1080px} #bom-alts{border-style:dashed} .bom .rmore[open] summary{margin-bottom:4px}
.phone{display:none;margin:0 0 4px} @media (max-width:760px){.phone{display:block}}
.estim{border-left:4px solid var(--warn);padding:4px 12px;margin:0 0 10px;font-size:14px}
table.cost{width:100%;min-width:560px;font-size:13px} table.cost th{padding:5px 8px}
table.cost thead th{border-bottom:1px solid var(--line)} table.cost th.cl{text-align:left;font-weight:400;
color:var(--ink);max-width:300px;vertical-align:top} table.cost td{border-bottom:1px solid var(--line);
padding:6px 8px;vertical-align:top} table.cost td.n{text-align:right;font-family:"IBM Plex Mono",Consolas,monospace;
white-space:nowrap} table.cost .why{font-size:11.5px;color:var(--mut)} table.cost tr.tot td,table.cost tr.tot th{
border-top:2px solid var(--ink);font-weight:600} table.cost tr.tot td.n{font-size:14px;color:var(--acc)}
.vchip{display:inline-block;font-size:11px;border:1px dashed var(--acc);color:var(--acc);border-radius:999px;
padding:0 7px;margin:3px 4px 0 0} .vchip.x{border-color:var(--line);color:var(--mut)}
.pcards{display:grid;gap:16px}
.pcard{border:1px solid var(--line);border-radius:10px;padding:14px 16px;display:grid;gap:8px;min-width:0;
} .ph{display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:space-between}
.ph .pt{font-size:15.5px} .pcard p{margin:0} .pcard .vt{font-size:14px}
.vbadge{font-size:12px;font-weight:600;border-radius:999px;padding:2px 10px;color:#fff;background:var(--blk);
text-transform:uppercase;letter-spacing:.04em} .vbadge.rejected{background:var(--bad)}
.vbadge.running{background:var(--info)} .vbadge.passed{background:var(--ok)}
.vbadge.archived{background:var(--mut)} .pnone{border:2px dashed var(--warn);border-radius:10px;padding:14px 16px;margin:10px 0 16px;font-size:15px} .pnone p{margin:6px 0 0;font-size:13px;color:var(--mut)}
details.parch{margin:8px 0;padding:10px 14px} details.parch summary{cursor:pointer;display:flex;flex-wrap:wrap;gap:8px;align-items:center} details.parch[open] summary{margin-bottom:10px}
.bomrevs{border:2px solid var(--acc)} .bomrow{display:flex;flex-wrap:wrap;gap:10px;margin:12px 0} .bomrow button{font:inherit;font-size:15px;font-weight:600;padding:10px 16px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--ink);cursor:pointer} .bomrow button.cur{border-color:var(--acc);background:var(--acc2);color:var(--acc)} .bomrow button[aria-expanded=true]{box-shadow:inset 0 -3px 0 var(--acc)} .bomtag{font-size:11px;font-weight:500;text-transform:uppercase;letter-spacing:.05em;opacity:.8;margin-left:4px}
.pimgs{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,300px),1fr));gap:10px}
.pimg{margin:0;border:1px solid var(--line);border-radius:8px;overflow:hidden;cursor:zoom-in;background:var(--card)}
.pimg:hover{border-color:var(--acc)} .pimg img{display:block;width:100%;height:auto;background:#fff}
.pimg figcaption{font-size:12.5px;padding:6px 10px}
"""


NOW_ICON = {"running": ("&#9679;", "var(--acc)"), "next": ("&#9675;", "var(--warn)"),
            "waiting": ("&#9711;", "var(--blk)"), "done": ("&#10003;", "var(--ok)"), "blocked": ("&#9632;", "var(--bad)")}


NOW_JS = r"""(function(){var d=document.getElementById("now");if(!d||d.tagName!="DETAILS")return;
var K="echoes.dashboard.now.v1."+(d.getAttribute("data-design")||"");
try{if(window.localStorage.getItem(K)=="open")d.open=true;}catch(e){}
d.addEventListener("toggle",function(){try{window.localStorage.setItem(K,d.open?"open":"closed");}catch(e){}});})();"""


def now_section(now, design=""):
    """`reports/current_tasks.json` (manager-kept; the current task sits at the top of the page): one headline + the running / next / done tasks with start and ETA. Flagged stale after 45 min.a collapsible bar under the tab bar on every tab, one line (headline + running count) until opened;
    the open / closed state is remembered per viewer (NOW_JS, localStorage in try/catch)."""
    if not now:
        return ""

    def fix(v):                                     # the old tab name in texts written before the rename (display only)
        if isinstance(v, str):
            for a, b in OLD_TAB_NAMES:
                v = v.replace(a, b)
            return v
        if isinstance(v, list):
            return [fix(x) for x in v]
        return {k: fix(x) for k, x in v.items()} if isinstance(v, dict) else v
    now = fix(now)
    rows, stale = [], ""
    try:
        upd = datetime.datetime.fromisoformat(now["updated"])
        age = (datetime.datetime.now().astimezone() - upd).total_seconds() / 60
        if age > 45:
            stale = ' <span class=tst>%d min old</span>' % age       # status text, not an alert (badges = owner actions)
        upd_s = upd.strftime("%H:%M")
    except (KeyError, ValueError, TypeError):
        upd_s = "?"
    for t in now.get("tasks", []):
        ic, col = NOW_ICON.get(t.get("status"), ("&#9675;", "var(--blk)"))
        when = " &middot; ".join(x for x in (
            ("started " + E(t["started"])) if t.get("started") else "",
            ("ETA " + E(t["eta"])) if t.get("eta") else "") if x)
        ups = t.get("updates") or []                      # progress updates, shown as nested sub-bullets
        ul = ('<ul class=nu>%s</ul>' % "".join('<li><span class=nt>%s</span> %s</li>' % (E(u.get("t", "")), E(u.get("text", "")))
                                              for u in ups)) if ups else ""
        rows.append('<li class="nw s-%s"><span class=ni style="color:%s">%s</span><div><b>%s</b>%s<div class=nd>%s</div>%s'
                    '</div></li>' % (E(t.get("status", "")), col, ic, E(t.get("title", "")),
                                     (' <span class=nt>%s</span>' % when) if when else "", E(t.get("detail", "")), ul))
    nrun = sum(1 for t in now.get("tasks", []) if isinstance(t, dict) and t.get("status") == "running")
    return ('<details id=now class=nowbar data-design="%s"><summary><span class=nowk>Now working on</span>'
            '<span class=nowh>%s</span><span class=tst title="%d running">%d running</span>'
            '<span class=nt>updated %s</span>%s</summary><div class=nowbody><p class=nh>%s</p><ul class=nl>%s</ul>'
            '</div></details>' % (E(design), E(now.get("headline", "")), nrun, nrun,
                                  E(upd_s), stale, E(now.get("headline", "")), "".join(rows)))


waiting_on_owner = ds.waiting_on_owner       # one rule for the tab badge and the filter bar's "Needs my reply"


def decisions_section(questions):
    """reports/owner_questions.json as cards (its own tab), with the closing line on how to answer."""
    if not questions:
        return ""
    q = ['<section id=decide><h2>Decisions only you can make</h2><div class=qs>']
    for it in questions:
        opts = "".join('<li%s>%s</li>' % (" class=rec" if o.get("recommended") else "", E(o["text"]))
                       for o in it.get("options", []))
        q.append('<div class="q%s"><h3>%s</h3><div class=k>%s &middot; %s &middot; blocks: %s</div><p>%s</p>'
                 '<ul>%s</ul><div class="k mono">%s</div></div>' % (
                     " done" if not waiting_on_owner(it) else "", E(it["title"]), E(it["id"]), E(it.get("kind", "")),
                     E(it.get("blocks", "")), E(it["question"]), opts, E(it.get("numbers", ""))))
    q.append("</div><p class=sub>Answer in your own words in chat, naming the id (e.g. \"D28: a\"). Only your "
             "own message is ever recorded as a decision.</p></section>")
    return "".join(q)


def changes_timeline(data):
    """The What changed timeline (newest first) and the parts delta of the last two runner previews; shown under the
    revisions ledger in both layouts."""
    tl = ['<section id=changes><h2>What changed</h2><div class=tl>']
    for m in reversed(data["manifests"]):
        plain = data["notes"].get(revlabel(m.get("revision")))
        if plain:
            tl.append('<div class=r><b>%s</b><ul>%s</ul></div>' % (E(revlabel(m.get("revision"))),
                                                                  "".join("<li>%s</li>" % E(x) for x in plain)))
            continue
        items = []
        for c in (m.get("changes") or [])[:6]:
            w = c.get("what") or ""
            items.append("<li>%s</li>" % E(w[:150] + ("..." if len(w) > 150 else "")))
        more = len(m.get("changes") or []) - 6
        if more > 0:
            items.append("<li class=muted>+%d more (manifest <code>%s</code>)</li>" % (more, E(m["_file"])))
        tl.append('<div class=r><b>%s</b><ul>%s</ul></div>' % (E(revlabel(m.get("revision"))), "".join(items)))
    tl.append("</div>")
    runner_prevs = [p for p in data["previews"] if (p["dir"] / "tables").is_dir()]
    if len(runner_prevs) >= 2:
        a, b = runner_prevs[-2], runner_prevs[-1]
        pa, pb = preview_parts(a), preview_parts(b)
        add = sorted(set(pb) - set(pa), key=natref)
        rem = sorted(set(pa) - set(pb), key=natref)
        chg = sorted((r for r in set(pa) & set(pb) if (pa[r]["value"], pa[r]["supplier_pn"], pa[r]["dnp"]) !=
                      (pb[r]["value"], pb[r]["supplier_pn"], pb[r]["dnp"])), key=natref)
        chips = "".join('<span class="chip add">+ %s %s</span>' % (E(r), E(pb[r]["value"])) for r in add)
        chips += "".join('<span class="chip rem">&minus; %s</span>' % E(r) for r in rem)
        chips += "".join('<span class="chip chg">%s %s &rarr; %s</span>' % (E(r), E(pa[r]["value"]),
                                                                         E(pb[r]["value"])) for r in chg)
        lines = lambda P: (len({x["supplier_pn"] for x in P.values() if x["dnp"] == "no" and x["class"] == "Basic"}),
                           len({x["supplier_pn"] for x in P.values() if x["dnp"] == "no" and x["class"] != "Basic"
                                and x["supplier_pn"]}))
        bl_, ex_ = lines(pb)
        tl.append('<p class=sub style="margin-top:14px">Parts %s &rarr; %s: %d added, %d removed, %d changed. '
                  'Assembled part lines now %d Basic + %d Extended (%d parts).</p><div class=chips>%s</div>'
                  % (E(a["rev"]), E(b["rev"]), len(add), len(rem), len(chg), bl_, ex_, len(pb), chips))
    tl.append("</section>")
    return "".join(tl)

def page(data):
    d = data["design"]
    revs = sorted({revlabel(m.get("revision")) for m in data["manifests"]} |
                  {f["rev"] for f in data["findings"]} | {revlabel(r["rev"]) for r in data["runs"] if r["rev"]},
                  key=revkey)
    last = data["runs"][-1] if data["runs"] else None
    cur_rev = revlabel(last["rev"]) if last and last["rev"] else (revs[-1] if revs else "?")
    newest_manifest = data["manifests"][-1] if data["manifests"] else {}
    in_progress = revlabel(newest_manifest.get("revision")) if newest_manifest and \
        revkey(newest_manifest.get("revision")) > revkey(cur_rev) else None
    now = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
    head = "<title>%s</title><style>%s</style>" % (E(page_title(d)), CSS + ds.CSS + ds.FILTER_CSS + pe.CSS + vt.CSS)
    der = data.get("derived") or {}
    sheet_rows = der.get("sheets") or []
    sealed = [p for p in data["previews"] if p.get("sealed")]
    prev = sealed[-1] if sealed else None
    sheet_store = []
    out = ["<main>"]

    # ---- header
    pills = []
    if last:
        for g in ("G1", "G2", "G3", "G8"):
            st = last["gates"].get(g)
            if st:
                pills.append('<span class="pill %s">%s <b>%s</b></span>' % (
                    {"PASS": "ok", "FAIL": "bad"}.get(st, "blk"), g, E(st)))
        pills.append('<span class=pill>last check <b>%s</b> in %ds</span>' % (E(last["summary"].get("status", "?")),
                                                                              round(last["secs"])))
    if "error" in der:
        pills.append('<span class="pill blk">your recorded answers <b>status unavailable</b></span>')
    else:
        acked = sum(1 for r in sheet_rows if str(r.get("status", "")).startswith("acknowledged"))
        pills.append('<span class=pill>sheets you acknowledged%s <b>%d / %d</b></span>' % (
            ' · sealed ' + E(prev["rev"]) if prev else '', acked, len(sheet_rows)))
        pills.append('<span class=pill>your recorded answers <b>%d</b></span>'
                     % len((der.get("records") or {}).get("valid", [])))
    nq = len(data["questions"])
    out.append('<header><div class=dash-intro><div><div class=eyebrow>Design dashboard</div><h1>%s</h1>'
               '<div class=sub>Requirements → architecture → engineering → PCB → final package</div></div>'
               '<span class=ds>Updated %s</span></div></header>' % (E(d), E(now)))
    nwait = sum(1 for it in data["questions"] if waiting_on_owner(it))

    # ---- tabs: a sticky bar right under the header; the Now panel follows it on every tab;
    # Review = everything below
    bm, pm = data.get("bom"), data.get("placement")
    badges = {}
    spec_rev = data.get("spec_rev")
    cur_studies, arch_studies = placement_split(pm if isinstance(pm, dict) and "index" in pm else None, spec_rev)
    if cur_studies:                                      # the manager keeps index.json newest first
        v = str(cur_studies[0].get("verdict") or "")
        badges["placement"] = ' <span class=tst>%s</span>' % E(v or "?")   # status text: badges = owner actions only
    else:                                                #never "history" in this tab's label
        badges["placement"] = ' <span class=tst title="no placement for the current circuit %s yet; %d archived stud%s">'             'not started</span>' % (E(spec_rev or "?"), len(arch_studies), "y" if len(arch_studies) == 1 else "ies")
    # ---- what the manager / agents are doing right nowa collapsible one-line bar under the tab
    # bar, on every tab, closed by default; all tasks untouched inside
    now_html = now_section(data.get("now"), d)
    # ---- the owner's decisionsthe top section of the Validation tab, tab badge = items still
    # waiting on him; #decisions jumps there
    mq = ds.manifest_questions(data["manifests"], {it.get("id") for it in data["questions"]})
    nwait = sum(1 for it in list(data["questions"]) + mq if waiting_on_owner(it) and not ds.is_history(it))
    decide_html = ds.questions(data["questions"], mq, waiting=nwait, formal=ds.formal_record_ids(data["dir"]))
    answers = {str(it.get("id")): it for it in data["questions"] if isinstance(it, dict)}
    badge = ' <span class="tb r" title="%d decision%s waiting on you">%d</span>' % (
        nwait, "" if nwait == 1 else "s", nwait) if nwait else ""
    # ---- validation (brief): one card per question, status from evidence only, stale rule
    vm = vt.load(data["dir"])
    #: no failed / stale count here (DASHBOARD.md)
    badges["validation"] = badge
    shown = [k for k, _ in TABS]
    out.append(tab_bar(d, badges, shown))
    out.append(now_html)
    hid = lambda k: "" if k == shown[0] else " hidden"
    out.append('<div class=tp role=tabpanel id=panel-architecture data-tab=architecture aria-labelledby=tab-architecture>%s</div>'
               % ds.architecture(data.get("architecture")))
    out.append('<div class=tp role=tabpanel id=panel-schematics data-tab=schematics aria-labelledby=tab-schematics hidden>%s</div>'
               % schematics_section(data, prev, sheet_rows, der, sheet_store))
    out.append('<div class=tp role=tabpanel id=panel-validation data-tab=validation aria-labelledby=tab-validation%s>'
               '%s%s<div id=decisions class=vdecide>%s</div>%s</div>' % (hid("validation"), ds.filter_bar(nwait, d),
                                                                       ds.replies_bar(), decide_html,
                                                                     vt.section(vm, answers)))
    out.append('<div class=tp role=tabpanel id=panel-review data-tab=review aria-labelledby=tab-review%s>'
               % hid("review"))

    review_notice = ('These checks were recorded for %s. They do not validate the newer %s drawings. '
                     'See <a href="#schematics">Schematics</a> for their current readiness.' %
                     (E(cur_rev), E(data["schematic_progress"].get("revision") or "draft"))) \
        if data.get("schematic_progress") and data["schematic_progress"].get("revision") != cur_rev else \
        ('Recorded engineering checks are shown below. See <a href="#schematics">Schematics</a> for '
         'current drawing sources and readiness.')
    if prev:
        review_notice += (' Sheet acknowledgements belong to the sealed %s preview; they are not carried '
                          'over to new drawings.' % E(prev["rev"]))
    out.append('<section><h2>%s &middot; schematic %s</h2><p class=schematic-readiness><b>Recorded review evidence</b>'
               '<br>%s</p><div class=pills>%s</div><p class=sub>The drawings are in <a href="#schematics">Schematics</a>'
               ' (with the circuit lines, <a href="#lines">Circuit lines</a>) and the evidence per engineering question is in '
               '<a href="#validation">Your decisions &amp; validation</a>; this tab keeps the review findings, limits, '
               'safety register and your recorded answers.</p></section>' %
               (E(d), E(cur_rev), review_notice, "".join(pills)))
    # ---- how the work flows (first in the Review tab)
    out.append(workflow_section(data.get("workflow")))

    # ---- progress
    out.append('<section id=progress><h2>Review progress</h2><div class=two><div>%s<div class=legend>'
               '<span><i style="background:var(--bad)"></i>safety-critical major</span><span><i style="background:'
               'var(--warn)"></i>major</span><span><i style="background:var(--blk)"></i>minor</span></div>'
               '<p class=sub>Independent agent review findings per schematic revision. %s</p></div>'
               '<div class=scroll>%s<p class=sub>Gate status per '
               'revision (latest check of each).</p></div></div></section>'
               % (bar_findings(data["findings"]), E(findings_counts_line(data["findings"])),
                  gate_matrix(data["runs"], revs)))

    # ---- limits
    if last and last.get("g8"):
        out.append('<section id=limits><h2>Electrical limits (power budget, %s)</h2><div class=scroll>%s</div>'
                   '<p class=sub>Each bar is how far a worst-case value sits from its limit. Red = over the limit, '
                   'grey = cannot be checked until you rule on it, amber = under 5 %% margin. From the newest check '
                   '<code>%s</code>.</p></section>' % (E(cur_rev), bar_limits(last["g8"]), E(last["name"])))

    # ---- safety
    mat, blockers = safety_matrix(data["safety"])
    bl = "".join("<li><b>%s</b> %s</li>" % (E(b.get("id", "")), E((b.get("concern") or b.get("title") or "")[:140]))
                 for b in blockers[:8])
    out.append('<section id=safety><h2>Safety register</h2><div class=scroll>%s</div>%s</section>' % (
        mat, ('<ul class=blockers>%s</ul>' % bl) if bl else ""))

    revision_timeline = changes_timeline(data)

    out.append('<p><a href="#sheets">Open schematic sheets</a> · '
               '<a href="#schematic-history">Earlier sealed circuit and sheet acknowledgements</a></p>'
               if prev else '<p><a href="#schematics">Open schematic sheets</a></p>')

    # ---- board + cost
    board_html = ('<section id=board><h2>Board and cost (earlier estimate)</h2><div class=two><div><p>%s</p></div><div>%s<p class=sub>'
               'Prototype estimate incl. express shipping, excl. US import duty (<code>%s</code>).</p></div></div>'
               '</section>' % (
                   "PCB layout started: see the placement preview." if data["layout_started"] else
                   "PCB layout <b>not started</b>. Placement begins after you approve the schematic sheets and the "
                   "CAD change requests (battery bay, screws).",
                   cost_chart(data["cost"]), E(data["cost_file"] or "")))
    out.append("</div>")                                  # end of the Review tab

    #current placement first (or "No placement yet for rX.Y"), archived studies collapsed, and the
    # BOM per revision (the former BOM tab) as a toggled section of this tab
    out.append('<div class=tp role=tabpanel id=panel-placement data-tab=placement aria-labelledby=tab-placement hidden>'
               '%s%s%s</div>' % (bom_revisions_section(data.get("bom_revs") or [], d, spec_rev, bm, board_html),
                                 ds.routing(data.get("pcb_progress")), placement_section(pm, d, spec_rev)))
    out.append('<div class=tp role=tabpanel id=panel-revisions data-tab=revisions aria-labelledby=tab-revisions hidden>%s%s</div>'
               % (ds.revisions(data.get("ledger"), data.get("intent_revs") or []), revision_timeline))
    out.append("</main>")
    if sheet_store:
        out.append('<script type="application/json" id=sheet-data>%s</script>' %
                   json.dumps(sheet_store, ensure_ascii=False).replace("</", "<\\/"))
    if any('id=sheet-data' in x or "data-zoom=" in x for x in out):   # the one zoom viewer (vanilla JS, no URL)
        out.append(VIEWER_HTML)
        out.append("<script>%s</script>" % VIEWER_JS)
    if any("data-read=" in x for x in out):              # the per-viewer read ticks (localStorage, try/catch)
        out.append("<script>%s</script>" % LINES_JS)
    if any("id=bom-table" in x for x in out):            # sort + filter of the parts table
        out.append("<script>%s</script>" % BOM_JS)
    if any("data-bomrev" in x for x in out):            # BOM per revision: one panel open at a time, #bom opens it
        out.append("<script>%s</script>" % BOMREV_JS)
    if any("details class=\"pcard parch\"" in x for x in out):   # archived study images load when opened
        out.append("<script>%s</script>" % PLACE_JS)
    if any("data-reply-id=" in x for x in out):          # owner replies: localStorage (try/catch) + Copy all
        out.append("<script>%s</script>" % ds.REPLIES_JS)
    if any("id=parts-explained" in x for x in out):      # plain-language part cards (search, beginner toggle)
        out.append("<script>%s</script>" % pe.JS)
    out.append("<script>%s</script>" % ds.JS)
    out.append("<script>%s</script>" % ds.FILTER_JS)     # the decisions & validation filter bar (try/catch storage)
    out.append("<script>%s</script>" % SCHEMATICS_JS)
    if now_html:
        out.append("<script>%s</script>" % NOW_JS)       # the Now bar: open / closed remembered (try/catch)
    out.append("<script>%s</script>" % TABS_JS)          # tabs: keyboard, #hash, remembered tab (try/catch)
    return head, "\n".join(out)


def natref(r):
    m = re.match(r"([A-Z]+)(\d+)", r)
    return (m.group(1), int(m.group(2))) if m else (r, 0)


# ------------------------------------------------------------------------------------------------- simple layout
# (r8.0): the dashboard rebuilt from scratch with a simple tab set, chosen per design by
# <D>/08_review_gate/dashboard.json {"layout": "simple",...}; no file or "layout": "full" = the page above, unchanged.
# The tabs render hand-written markdown from content_dir (+ the revisions ledger); no badges, filters, validation cards
# or BOM here. See DASHBOARD.md "Simple layout".
SIMPLE_TABS = (("architecture", "Architecture"), ("connections", "Connections"), ("considerations", "Considerations"),
               ("review", "Review"), ("schematic", "Schematic"), ("pcb", "PCB design"),
               ("pcb_routing", "PCB routing"), ("revisions", "Revisions"))
DOC_TABS = ("architecture", "connections", "considerations")   # rendered from <content_dir>/<key>.md
STEP_TABS = ("schematic", "pcb", "pcb_routing")
DASHBOARD_CONFIG = "dashboard.json"
STATE_FIELDS = ("target", "implemented", "readiness", "evidence_date", "note")
# Revision identity in the simple header (r8 Phase A): three SEPARATE facts. target_revision must equal
# 00_intent/active.json when the design declares one; built_revision is only a cross-check - the header shows what the
# build artifacts themselves say (pcbsys.active_intent.built_revision), so a built r7.3 can never be labelled r8.
IDENTITY_FIELDS = ("target_revision", "built_revision", "order_readiness")
IMAGE_TYPES = {".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".webp": "image/webp"}


def design_path(d, value, field):
    """Resolve a local config path without allowing absolute paths, parent traversal or escaping symlinks."""
    if not isinstance(value, str):
        raise ValueError('"%s" must be a design-relative path' % field)
    rel = value.replace("\\", "/").rstrip("/")
    if not rel or pathlib.PurePosixPath(rel).is_absolute() or ".." in rel.split("/") or ":" in rel:
        raise ValueError('"%s" must be inside the design, not %r' % (field, value))
    root = pathlib.Path(d).resolve()
    p = (root / rel).resolve()
    if not p.is_relative_to(root):
        raise ValueError('"%s" resolves outside the design' % field)
    return p, rel


def dashboard_config(d):
    """<D>/08_review_gate/dashboard.json -> None (no file: the full layout) or the checked config. A broken file fails
    loudly (P0: no silent fallback to the other layout)."""
    p = pathlib.Path(d) / REVIEW_DIR / DASHBOARD_CONFIG
    if not p.is_file():
        return None
    try:
        cfg = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise ValueError("%s: unreadable (%s)" % (p, exc)) from exc
    if not isinstance(cfg, dict):
        raise ValueError("%s: must be a JSON object" % p)
    layout = cfg.get("layout", "full")
    if layout not in ("full", "simple"):
        raise ValueError('%s: "layout" must be "full" or "simple", not %r' % (p, layout))
    cfg["layout"] = layout
    if layout == "full":
        return cfg
    known = dict(SIMPLE_TABS)
    tabs = cfg.setdefault("tabs", [k for k, _ in SIMPLE_TABS])
    if not isinstance(tabs, list) or not tabs or any(t not in known for t in tabs) or len(set(tabs)) != len(tabs):
        raise ValueError('%s: "tabs" must be a non-empty list of distinct keys from %s' % (p, ", ".join(known)))
    _, cdir = design_path(d, cfg.setdefault("content_dir", "00_intent"), "content_dir")
    cfg["content_dir"] = cdir
    for k in ("revision", "now"):
        if k in cfg and not isinstance(cfg[k], (str, dict)):
            raise ValueError('%s: "%s" must be text' % (p, k))
    for k in IDENTITY_FIELDS + ("title",):
        if k in cfg and (not isinstance(cfg[k], str) or not cfg[k].strip()):
            raise ValueError('%s: "%s" must be non-empty text' % (p, k))
    if "state" in cfg:
        state = cfg["state"]
        if not isinstance(state, dict) or any(k not in STATE_FIELDS or not isinstance(v, str)
                                              for k, v in state.items()):
            raise ValueError('"state" must contain text fields from %s' % ", ".join(STATE_FIELDS))
    if "diagram" in cfg:
        diagram, cfg["diagram"] = design_path(d, cfg["diagram"], "diagram")
        if diagram.suffix.lower() not in IMAGE_TYPES:
            raise ValueError('"diagram" must be an SVG, PNG, JPEG or WebP image')
    assets = cfg.get("step_assets", {})
    if not isinstance(assets, dict) or any(k not in STEP_TABS for k in assets):
        raise ValueError('"step_assets" must map step tab keys to lists of assets')
    for key, items in assets.items():
        if not isinstance(items, list):
            raise ValueError('"step_assets.%s" must be a list' % key)
        for item in items:
            if (not isinstance(item, dict) or not isinstance(item.get("label"), str) or not item["label"].strip()
                    or any(k not in ("label", "path", "note") for k in item)
                    or ("note" in item and not isinstance(item["note"], str))):
                raise ValueError('Each step asset needs label and path text, with an optional note')
            _, item["path"] = design_path(d, item.get("path"), "step_assets.%s.path" % key)
    return cfg


def simple_load(design, cfg):
    """Only what the simple tabs read: the content folder and the revisions ledger inputs (no BOM, no gate runs)."""
    d = pcb_root() / design
    rep = d / "reports"
    data = {"design": design, "dir": d, "cfg": cfg, "content": d / cfg["content_dir"],
            "ledger": jload(rep / "dashboard_revisions.json"), "intent_revs": intent_revisions(d),
            "manifests": sorted((jload(p, {}) | {"_file": p.name} for p in (d / "00_intent").glob("change_manifest_r*.json")),
                                key=lambda m: revkey(m.get("revision") or m["_file"])),
            "notes": (jload(rep / "revision_notes.json", {}) or {}).get("revisions", {}),
            "previews": load_previews(rep), "identity": revision_identity(d, cfg), "sheet_store": []}
    if "schematic" in cfg["tabs"]:
        #  (r8.0 Phase C): the Schematic tab carries the existing source-bound viewer (zoom / pan, part
        # selection, pin rationale, copy part name, circuit lines, parts explained) under the step markdown
        data["schematic_progress"] = jload(rep / "schematic_progress.json")
        data["annotations"] = jload(d / REVIEW_DIR / "annotations.json")
        data["lines"] = lines_model(design)
    return data


def revision_identity(d, cfg):
    """{target, built, built_source, order_readiness} for the simple header, or None when dashboard.json declares none
    of IDENTITY_FIELDS. Fails loudly (ValueError) when dashboard.json contradicts 00_intent/active.json (target) or
    the build artifacts' own binding (built): the page never shows a label the evidence does not carry."""
    if not any(k in cfg for k in IDENTITY_FIELDS):
        return None
    from pcbsys import active_intent                     # validation_tab put pcb/system on sys.path
    rv = active_intent.revision_state(d)
    if rv["error"]:
        raise ValueError("00_intent/active.json: %s" % rv["error"])
    target = cfg.get("target_revision")
    if rv["target"] and target and target != rv["target"]:
        raise ValueError('dashboard.json target_revision %r contradicts %s (target %s)' % (
            target, rv["target_source"], rv["target"]))
    claimed = cfg.get("built_revision")
    if claimed and claimed != rv["built"]:
        raise ValueError('dashboard.json built_revision %r is not what the build artifacts say (%s: %s); the built '
                         'label comes from the artifacts, never from the target' % (claimed, rv["built_source"],
                                                                                     rv["built"] or "none"))
    return {"target": target or rv["target"], "built": rv["built"], "built_source": rv["built_source"],
            "order_readiness": cfg.get("order_readiness")}


def identity_line(ident):
    """`Target r8.0 · Built r7.3 · Order readiness none · ` for the header sub line ("" without identity)."""
    if not ident:
        return ""
    parts = [("Target", ident.get("target")), ("Built", ident.get("built")),
             ("Order readiness", ident.get("order_readiness"))]
    return "".join('<span class=revid title="%s">%s <b>%s</b></span> · ' % (
        E(ident["built_source"] if k == "Built" else k, quote=True), k, E(v or "unknown")) for k, v in parts)


def md_file(data, rel):
    """(text or None, the design-relative path shown when it is missing)."""
    shown = "%s/%s" % (data["cfg"]["content_dir"], rel)
    p, _ = design_path(data["dir"], shown, "content file")
    try:
        return p.read_text(encoding="utf-8"), shown
    except FileNotFoundError:
        return None, shown


def missing(shown):
    return '<p class=muted>Not written yet: <code>%s</code></p>' % E(shown)


def simple_doc_tab(data, key):
    text, shown = md_file(data, key + ".md")
    diagram = simple_diagram(data) if key == "architecture" else ""
    return '<section class="arch md" id=md-%s>%s%s</section>' % (key, diagram,
                            ds.markdown_html(text) if text is not None else missing(shown))


def simple_image(path, label):
    """Passive image context, never inline SVG markup, scripts, objects or frames."""
    if path.suffix.lower() not in IMAGE_TYPES or path.stat().st_size > 12 * 1024 * 1024:
        return ""
    src = "data:%s;base64,%s" % (IMAGE_TYPES[path.suffix.lower()], base64.b64encode(path.read_bytes()).decode("ascii"))
    return '<img class=simple-image src="%s" alt="%s" loading=lazy>' % (src, E(label, quote=True))


def simple_diagram(data):
    rel = data["cfg"].get("diagram")
    if not rel:
        return ""
    path, rel = design_path(data["dir"], rel, "diagram")
    image = simple_image(path, "Conceptual system architecture") if path.is_file() else missing(rel)
    return ('<figure class=concept-diagram>%s<figcaption>Conceptual architecture — not a schematic or a verified '
            'electrical design.</figcaption></figure>' % (image or '<p class=muted>Diagram exceeds the preview size limit.</p>'))


def simple_review_tab(data):
    """Answer first, optional collapsed full plan, then a collapsed prompt with exact-text copying after `---`."""
    out = []
    answer, _ = md_file(data, "review_answer.md")
    if answer is not None:
        out.append('<section class="arch md" id=review-answer><h2>Reviewer&#39;s answer</h2>%s</section>'
                   % ds.markdown_html(answer))
    plan, _ = md_file(data, "implementation_plan.md")
    if plan is not None:
        out.append('<section class="arch md prompt"><details id=implementation-plan>'
                   '<summary>Full implementation and order plan</summary>%s</details></section>'
                   % ds.markdown_html(plan))
    product = product_dashboard(data["design"])
    if product and not product.get("show_prompt", True):
        return "".join(out)
    if product and product.get("prompt"):
        # The product handoff is a complete, canonical prompt. Its own separators/whitespace are content,
        # unlike the PCB-local legacy file which combines a presentation introduction and a prompt.
        prompt_text = product["prompt"].read_text(encoding="utf-8")
        intro = ["The coordinated PCB and CAD implementation prompt is maintained with the product design."]
    else:
        text, shown = md_file(data, "review_prompt.md")
        if text is None:
            out.append('<section class="arch md" id=review-prompt>%s</section>' % missing(shown))
            return "".join(out)
        lines = text.replace("\r\n", "\n").split("\n")
        k = next((i for i, ln in enumerate(lines) if ln.strip() == "---"), None)
        intro, prompt = (lines[:k], lines[k + 1:]) if k is not None else ([], lines)
        prompt_text = "\n".join(prompt).strip("\n") + "\n"
    # HTML drops one initial LF immediately after <textarea>; retain a prompt's intentional leading blank line.
    prompt_html = ("\n" if prompt_text.startswith("\n") else "") + E(prompt_text)
    out.append('<section class="arch md prompt" id=review-prompt>%s<details><summary>Developer prompt</summary>'
           '<div class=copybar><button type=button data-copy-src=review-prompt-src>Copy developer prompt</button>'
           '<span class=cst aria-live=polite></span></div><textarea id=review-prompt-src hidden readonly '
           'aria-hidden=true>%s</textarea>%s</details></section>'
           % (ds.markdown_html("\n".join(intro)), prompt_html, ds.markdown_html(prompt_text)))
    return "".join(out)


def step_status(text):
    """(status, rest): the first non-empty line of a step file (without a leading `#` / `Status:`) and the lines after."""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    k = next((i for i, ln in enumerate(lines) if ln.strip()), None)
    if k is None:
        return "", ""
    first = re.sub(r"^\s*#*\s*(?:\*\*)?(?:Status:\s*)?(?:\*\*)?\s*", "", lines[k], flags=re.I).strip()
    return first, "\n".join(lines[k + 1:])


def simple_step_tab(data, key, label):
    text, shown = md_file(data, "steps/%s.md" % key)
    if text is None:
        st, body = "not written yet", missing(shown)
    else:
        st, rest = step_status(text)
        body = ds.markdown_html(rest)
    viewer = simple_schematic_viewer(data) if key == "schematic" else ""
    return ('<section class="arch md" id=step-%s><h2>%s</h2><p class=stepstat>Status: %s</p>%s%s</section>%s'
            % (key, E(label), ds.md_inline(st) or "not stated", body, simple_assets(data, key), viewer))


def simple_schematic_viewer(data):
    """The full layout's current-schematic viewer, reused as is: generated views bound to their sources
    (schematic_progress.json), part cards, pin layers, circuit lines. No sealed history in the simple layout."""
    if not data.get("schematic_progress") and not data.get("lines"):
        return ""
    return '<div class=simple-schematics>%s</div>' % schematics_section(data, None, [], {}, data["sheet_store"])


def simple_assets(data, key):
    out = []
    for item in data["cfg"].get("step_assets", {}).get(key, []):
        path, rel = design_path(data["dir"], item["path"], "step asset")
        label = E(item["label"])
        if path.is_file():
            href = urllib.parse.quote(os.path.relpath(path, data["dir"] / REVIEW_DIR).replace("\\", "/"), safe="/")
            link = '<a href="%s">%s</a>' % (href, label)
            preview = simple_image(path, item["label"])
        else:
            link, preview = label, missing(rel)
        out.append('<figure class=step-asset><figcaption><b>%s</b>%s</figcaption>%s</figure>' % (
            link, '<p>%s</p>' % E(item["note"]) if item.get("note") else "", preview))
    if not out:
        return ""
    return ('<div class=step-assets><h3>Engineering files</h3><p class=muted>Linked references and previews; '
            'their labels describe the revision. These links do not establish release readiness.</p>%s</div>' % "".join(out))


def simple_state(state):
    if not state:
        return ""
    labels = {"target": "Current target", "implemented": "Implemented baseline", "readiness": "Readiness",
              "evidence_date": "Evidence date"}
    rows = "".join('<div><dt>%s</dt><dd>%s</dd></div>' % (label, E(state[k]))
                   for k, label in labels.items() if state.get(k))
    note = '<p>%s</p>' % E(state["note"]) if state.get("note") else ""
    return ('<section class=design-state aria-label="Design state"><dl>%s</dl>%s'
            '<p class=muted>Editorial status supplied with this dashboard; not a test result or release certification.</p>'
            '</section>' % (rows, note))


def simple_now(now, design):
    if isinstance(now, dict):
        return now_section(now, design)
    if not now:
        return ""
    return ('<details id=now class=nowbar data-design="%s"><summary><span class=nowk>Now working on</span>'
            '<span class=nowh>%s</span></summary><div class=nowbody><p class=nh>%s</p></div></details>'
            % (E(design), E(now), E(now)))


def simple_page(data):
    cfg, d = data["cfg"], data["design"]
    rev = str(cfg.get("revision") or "")
    labels = dict(SIMPLE_TABS)
    tabs = [(k, labels[k]) for k in cfg["tabs"]]
    now = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
    # optional display name (dashboard.json "title", e.g. a product name); the design id stays the folder name
    shown = str(cfg.get("title") or "").strip()
    head = "<title>%s</title><style>%s</style>" % (E((shown or page_title(d)) + (" " + rev if rev else "")),
                                                   CSS + ds.CSS + ds.MD_CSS + (pe.CSS if "schematic" in cfg["tabs"] else ""))
    ident = identity_line(data.get("identity"))
    out = ["<main>", '<header><div class=dash-intro><div><div class=eyebrow>Design dashboard</div><h1>%s</h1>'
           '<div class=sub>%sArchitecture → review → schematic → PCB design → routing</div></div>'
           '<span class=ds>Updated %s</span></div></header>' % (
               E(shown or d), ident or (("Revision <b>%s</b> · " % E(rev)) if rev else ""), E(now))]
    out.append(simple_state(cfg.get("state")))
    out.append(tab_bar(d, {}, [k for k, _ in tabs], tabs, layout="simple"))
    now_html = simple_now(cfg.get("now"), d)
    out.append(now_html)
    for i, (k, label) in enumerate(tabs):
        if k in DOC_TABS:
            inner = simple_doc_tab(data, k)
        elif k == "review":
            inner = simple_review_tab(data)
        elif k in STEP_TABS:
            inner = simple_step_tab(data, k, label)
        else:                                              # revisions: exactly the full layout's tab
            inner = ds.revisions(data.get("ledger"), data.get("intent_revs") or []) + changes_timeline(data)
        out.append('<div class=tp role=tabpanel id=panel-%s data-tab=%s aria-labelledby=tab-%s%s>%s</div>'
                   % (k, k, k, "" if i == 0 else " hidden", inner))
    out.append("</main>")
    sheet_store = data.get("sheet_store") or []
    if sheet_store:
        out.append('<script type="application/json" id=sheet-data>%s</script>' %
                   json.dumps(sheet_store, ensure_ascii=False).replace("</", "<\\/"))
    joined = "".join(out)
    if "id=sheet-data" in joined or "data-zoom=" in joined:     # the one zoom viewer (vanilla JS, no URL)
        out.append(VIEWER_HTML)
        out.append("<script>%s</script>" % VIEWER_JS)
    if "data-read=" in joined:                                   # circuit-line read ticks (localStorage, try/catch)
        out.append("<script>%s</script>" % LINES_JS)
    if "id=parts-explained" in joined:                           # plain-language part cards
        out.append("<script>%s</script>" % pe.JS)
    if "id=sheets" in joined:                                    # schematic group / sheet selectors
        out.append("<script>%s</script>" % SCHEMATICS_JS)
    if "data-copy-src=" in joined:
        out.append("<script>%s</script>" % ds.COPY_JS)
    if now_html:
        out.append("<script>%s</script>" % NOW_JS)
    out.append("<script>%s</script>" % TABS_JS)          # tabs: keyboard, #hash, remembered tab (try/catch)
    body = "\n".join(out)
    # Old links remain valid in full mode; simple mode has renamed tabs and also accepts old bookmarked hashes.
    for old, new in (("placement", "pcb"), ("schematics", "schematic")):
        body = body.replace('href="#%s"' % old, 'href="#%s"' % new)
    return head, body


def product_dashboard(design):
    """Optional source-repository hub binding; product metadata never supplies engineering evidence."""
    root = pcb_root().parent.resolve()
    registry = root / "designs" / "registry.json"
    if not registry.is_file():
        return None
    record = json.loads(registry.read_text(encoding="utf-8"))
    if not isinstance(record, dict) or not isinstance(record.get("products"), list):
        raise ValueError("%s: expected a products list" % registry)
    matches = []
    for product in record["products"]:
        if not isinstance(product, dict):
            raise ValueError("%s: each product must be an object" % registry)
        board = product.get("pcb")
        if board is not None and not isinstance(board, dict):
            raise ValueError("%s: pcb must be an object or null" % registry)
        if board and board.get("design_id") == design:
            matches.append(product)
    if len(matches) > 1:
        raise ValueError("%s: multiple products claim PCB %s" % (registry, design))
    if not matches:
        return None
    product = matches[0]
    paths = {}
    for key, value in (("output", product["pcb"].get("dashboard")),
                       ("overview", product.get("dashboard"))):
        path, _ = design_path(root, value, "product %s dashboard" % key)
        if path.suffix.lower() not in (".html", ".htm"):
            raise ValueError("product %s dashboard must be an HTML file" % key)
        paths[key] = path
    hub, _ = design_path(root, record.get("dashboard", "dashboard.html"), "design hub dashboard")
    if hub.suffix.lower() not in (".html", ".htm"):
        raise ValueError("design hub dashboard must be an HTML file")
    paths["hub"] = hub
    paths["show_prompt"] = product.get("show_implementation_prompt", True)
    if "implementation_prompt" in product:
        prompt, _ = design_path(root, product["implementation_prompt"], "product implementation_prompt")
        if prompt.suffix.lower() not in (".txt", ".md"):
            raise ValueError("product implementation_prompt must be a TXT or Markdown file")
        paths["prompt"] = prompt
    return paths


def local_href(path, directory):
    """A portable URL from one generated page to an existing local file, including cross-drive --out."""
    path, directory = pathlib.Path(path).resolve(), pathlib.Path(directory).resolve()
    if path.drive.lower() != directory.drive.lower():
        return path.as_uri()
    return urllib.parse.quote(os.path.relpath(path, directory).replace("\\", "/"), safe="/")


class _RelocatedLinks(HTMLParser):
    """Find real URL attributes while preserving scripts, copyable prompts and every other byte."""
    _attrs = re.compile(r'''(?P<name>[^\s"'<>/=]+)(?:\s*=\s*(?:"(?P<double>[^"]*)"|'(?P<single>[^']*)'|(?P<bare>[^\s"'=<>`]+)))?''')

    def __init__(self, source, old_dir, new_dir):
        super().__init__(convert_charrefs=False)
        self.source, self.old_dir, self.new_dir = source, old_dir, new_dir
        self.offsets, self.changes, self.raw = [0], [], None
        for line in source.splitlines(keepends=True):
            self.offsets.append(self.offsets[-1] + len(line))

    def handle_starttag(self, tag, attrs):
        if self.raw:
            return
        text = self.get_starttag_text()
        begin = re.match(r"<\s*[^\s/>]+", text).end()
        edits = []
        for match in self._attrs.finditer(text, begin):
            if match.group("name").lower() not in ("href", "src"):
                continue
            value = next((match.group(k) for k in ("double", "single", "bare")
                          if match.group(k) is not None), None)
            if value is None:
                continue
            url = html.unescape(value)
            parts = urllib.parse.urlsplit(url)
            if not parts.path or parts.scheme or parts.netloc or url.startswith(("/", "\\", "#")):
                continue
            target = (self.old_dir / urllib.parse.unquote(parts.path)).resolve()
            replacement = urllib.parse.urlunsplit(("", "", local_href(target, self.new_dir),
                                                   parts.query, parts.fragment))
            edits.append((match.start(), match.end(), '%s="%s"' % (match.group("name"), E(replacement, quote=True))))
        for start, end, replacement in reversed(edits):
            text = text[:start] + replacement + text[end:]
        if edits:
            line, col = self.getpos()
            start = self.offsets[line - 1] + col
            self.changes.append((start, start + len(self.get_starttag_text()), text))
        if tag.lower() in ("script", "style", "textarea", "title"):
            self.raw = tag.lower()

    def handle_endtag(self, tag):
        if self.raw == tag.lower():
            self.raw = None

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)


def rebase_local_links(source, old_dir, new_dir):
    """Rebase file references only; fragment links retain their original tab/viewer behavior."""
    old_dir, new_dir = pathlib.Path(old_dir).resolve(), pathlib.Path(new_dir).resolve()
    if old_dir == new_dir:
        return source
    parser = _RelocatedLinks(source, old_dir, new_dir)
    parser.feed(source)
    parser.close()
    for start, end, replacement in reversed(parser.changes):
        source = source[:start] + replacement + source[end:]
    return source


def dashboard_redirect(path, target):
    """Old bookmarks keep their exact tab/part fragment; only the canonical page holds content."""
    href = local_href(target, path.parent)
    script_url = json.dumps(href).replace("<", "\\u003c")
    text = ('<!doctype html><html lang="en"><meta charset="utf-8"><title>Dashboard moved</title>'
            '<p>The dashboard is now <a href="%s">here</a>.</p>'
            '<script>location.replace(%s+location.search+location.hash);</script></html>\n'
            % (E(href, quote=True), script_url))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--design", required=True)
    ap.add_argument("--out")
    ap.add_argument("--fragment")
    a = ap.parse_args(argv)
    review_dir = pcb_root() / a.design / REVIEW_DIR
    product = product_dashboard(a.design)
    out = pathlib.Path(a.out) if a.out else product["output"] if product else review_dir / "dashboard.html"
    out = out.resolve()
    cfg = dashboard_config(pcb_root() / a.design)
    if cfg and cfg["layout"] == "simple":
        head, body = simple_page(simple_load(a.design, cfg))
    else:
        head, body = page(load(a.design))
    # All presentation assets stay inline: file:// viewing needs neither hosting nor a font service.
    # The stylesheet already supplies system sans/monospace fallbacks.
    full = ('<!doctype html><html lang=en><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,'
            'initial-scale=1,viewport-fit=cover">%s</head><body>%s</body></html>\n' % (head, body))
    full = rebase_local_links(full, review_dir, out.parent)
    if product:
        links = '<nav aria-label="Product navigation"><a href="%s#pcb">Design overview</a> · <a href="%s">← Main dashboard</a></nav>' % (
            E(local_href(product["overview"], out.parent), quote=True),
            E(local_href(product["hub"], out.parent), quote=True))
        full = full.replace("<main>", "<main>" + links, 1)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(full, encoding="utf-8")
    os.replace(tmp, out)
    # Retain old bookmarks without retaining a stale second report. Only migrate an existing legacy page.
    if not a.out and out != (review_dir / "dashboard.html").resolve():
        for name in ("dashboard.html", "REVIEW.html"):
            dashboard_redirect(review_dir / name, out)
    elif not a.out and (review_dir / "REVIEW.html").is_file():
        dashboard_redirect(review_dir / "REVIEW.html", out)
    if a.fragment:
        fragment = pathlib.Path(a.fragment)
        fragment.write_text(rebase_local_links(head + "\n" + body + "\n", review_dir,
                                              fragment.resolve().parent), encoding="utf-8")
    print("REVIEW_OK %s (%d KB)" % (out, out.stat().st_size // 1024))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
