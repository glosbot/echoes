"""render_bundle.py - the schematic preview render command that `pcbrun preview` hands to `pcbsys preview create`.

usage (circuit venv; pcbsys runs it with {out} = a fresh empty folder named after the preview):
  <circuit python> -B render_bundle.py --design <D> --kind diagnostic|owner_decision|release --verify-run <run dir>
                   [--manifest <change manifest json>] [--base <base preview folder>] [--derived-dir <dir>] {out}
  --kind sets the sealed `purpose` (evidence/bundle.json + index banner): diagnostic, owner_decision, or
  stage_approval for release.

Contract (runner spec, "render_bundle.py"):
  - refuses (exit 1) unless every design file the verify run hashed (stages/NN_*.json inputs + outputs; the line
    catalogue 08_review_gate/lines.json included) still has the recorded sha256, no file a stage recorded as absent
    (facts.absent_inputs) has appeared, and the verify run's 10_circuit_default and 40_schematic stages are PASS: the
    preview shows the verified bytes, never a later edit. The same check runs again at the end, together with a
    re-hash of every declared source, so nothing may move while rendering;
  - generates once, only into {out}: schematic.pdf (byte copy of 02_circuit/build/sch/<NAME>.pdf whose sha256 equals
    the verify record), sheets/NN_<stem>.png (PyMuPDF, 150 dpi, page order = root + sch_report sheets), tables/
    NN_<stem>_refs.csv + NN_<stem>_nets.csv (sheet symbols joined with build/source_manifest.json), CONTEXT.md,
    index.md, evidence/{inputs_identity.json, bundle.json, verify_summary.json, sch_report.json,
    g8_budget_check.json (when the verify run has one)};
  - copies the design's approval pack `07_approval/` (whatever exists; CONVENTIONS 4a.1; content from gate
    evidence, never a status) into approval/ for every kind, declares those files as sources, and lists them in
    index.md (hand-kept ones missing). The pack is not an approval;
  - writes evidence/sheet_identity.json (approvals.sheet_identity: the sealed carry-forward identity of every sheet,
    CONVENTIONS 4a.3; required for an answerable purpose, skipped with a note for a diagnostic render that has none);
  - derives the per-sheet status AT RENDER TIME from the owner records (approvals.render_derived: acknowledged /
    changed (direct | dependency) / new / removed; what changed against the base preview): shown in index.md only,
    labelled "derived status at render time, not approvable content", together with the derived review-index
    sections (changes, affected sheets, open owner issues, questions; answerable purposes only), and written to
    --derived-dir/sheet_status.json (pcbrun: <preview run>/derived/) - the one file written outside {out}, never into
    the design tree or bundle.json. Sheets are named by title + file stem, never by a bare number;
  - never writes native/ or hashes.json (pcbsys does), no network, deterministic ordering and content: two renders
    of the same inputs differ only in evidence/inputs_identity.json `generated`/`mtime` and evidence/bundle.json
    `rendered_at`.
bundle_id = sha256 of canonical JSON {"inputs": {path: sha256}, "outputs": {path: sha256}}; `outputs` are the
content files (everything written before CONTEXT.md / index.md, which carry the id; bundle.json lists their
sha256 under `documents`).
Exit codes: 0 rendered (last stdout line `RENDER_OK <json>`), 1 refused / failed (`RENDER_REFUSED:...` on stderr),
2 usage.
"""

import argparse
import csv
import io
import json
import os
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent            # pcb/system/runner
SYS_DIR = HERE.parent                                     # pcb/system
if str(SYS_DIR) not in sys.path:
    sys.path.insert(0, str(SYS_DIR))

from pcbsys import __version__ as PCBSYS_VERSION           # noqa: E402
from pcbsys import sch_tree, util                          # noqa: E402

DIAG_BANNER = "DIAGNOSTIC PREVIEW - NOT FOR APPROVAL (schematic readable; open issues listed below)"
DPI = 150
CONTEXT_MAX_LINES = 150
# design paths a verify record may name that legitimately move afterwards (pcbsys state, sealed previews, checkouts).
# 08_review_gate/ is NOT skipped: its lines.json is a 75_lines input, so a line catalogue edited (or created) after the
# verify run refuses every kind of render -> re-verify (`pcbrun verify --resume` reruns 75 onward), CONVENTIONS 4a.10.
# The evidence/verify_summary.json line verdict therefore always describes the lines.json on disk. dashboard.html and
# annotations.json are in no verify record (99_review_page is ignored), so editing them never refuses.
RECHECK_SKIP = ("run_state.json", "run_state.lock/", "review_copies/", "reports/previews/", "reports/seals/")
STAGE_OK = ("PASS",)
NOT_AN_ISSUE = ("PASS", "SKIPPED_CURRENT", "RESUMED")
CLOSED_DECISIONS = ("resolved", "deferred", "closed")
ECHOES_FAB_3D_REL = util.SYS_REL + "/libs/fab/echoes_fab.3dshapes"
APPROVAL_DIR = "07_approval"                              # CONVENTIONS 4a.4 approval pack (copied to approval/)
PACK_GENERATED = ("limits.md", "limits.json", "safety.md")   # pcbrun stage 90 (safety.md from safety.json); no status
PACK_HAND_KEPT = ("safety.json", "rationale.md")
# --kind -> sealed purpose (evidence/bundle.json `purpose` + the index banner)
KIND_PURPOSE = {"diagnostic": "diagnostic", "owner_decision": "owner_decision", "release": "stage_approval"}
OWNER_BANNER = "OWNER DECISION REQUEST - answers only the listed questions; technical gate statuses unchanged"
DERIVED_LABEL = "derived status at render time, not approvable content"
NO_IDENTITY = "unknown: no sheet identity"
REVIEW_PAGE_STAGE = "99_review_page"                     # pcbrun's dashboard.html step: not a verify stage
# withdrawn revision-1 record names (CONVENTIONS 4a.4): owner records live only in reports/decisions/ (approvals.py);
# a file of the old name is misplaced, so every sheet reads `unknown`, never guessed
SHEET_RECORD_GLOB = "reports/*_sheet_approvals_*.json"
GATE_ERR = re.compile(r"^gate (\S+) status ")            # pcbrun 60_gates error line restating a gate
ISSUE_GROUPS = (("gate", "Gates (status and reason unchanged)"), ("G8 row", "G8 rows (not PASS)"),
                ("decision", "Open owner decisions"), ("stage", "Other stages"), ("blocker", "Other blockers"))


class RenderRefused(RuntimeError):
    pass


# ------------------------------------------------------------------------------------------------ small helpers
def sha(p):
    return util.sha256_file(p)


def dump_json(obj):
    return (json.dumps(obj, indent=1, ensure_ascii=False, sort_keys=False) + "\n").encode("utf-8")


def load_json(p, what):
    try:
        return util.load_json(p)
    except (OSError, ValueError) as exc:
        raise RenderRefused("%s unreadable (%s): %s" % (what, p, exc))


def natkey(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", str(s))]


def repo_rel(p, repo):
    rel = sch_tree._rel_in(p, repo)
    if rel is None:
        raise RenderRefused("%s is outside the repo %s (cannot be declared)" % (p, repo))
    return rel


def write_bytes(out, rel, data):
    p = out / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def write_text(out, rel, text):
    return write_bytes(out, rel, text.encode("utf-8"))


# ------------------------------------------------------------------------------------------------ verify run
def load_verify_run(run_dir):
    run_dir = pathlib.Path(run_dir)
    if not run_dir.is_dir():
        raise RenderRefused("verify run dir %s does not exist" % run_dir)
    sdir = run_dir / "stages"
    if not sdir.is_dir():
        raise RenderRefused("verify run %s has no stages/ folder" % run_dir)
    stages = {}
    for p in sorted(sdir.glob("*.json"), key=lambda q: natkey(q.name)):
        if not re.match(r"^\d\d_", p.name) or p.stem == REVIEW_PAGE_STAGE:
            continue                                  # 99_review_page: dashboard.html is derived status, never content
        rec = load_json(p, "stage record")
        if not isinstance(rec, dict):
            raise RenderRefused("stage record %s is not an object" % p)
        stages[p.stem] = rec
    if not (run_dir / "summary.json").is_file():
        raise RenderRefused("verify run %s has no summary.json (unfinished run)" % run_dir)
    summary = load_json(run_dir / "summary.json", "verify summary")
    run = load_json(run_dir / "run.json", "run.json") if (run_dir / "run.json").is_file() else {}
    return {"dir": run_dir, "stages": stages, "summary": summary if isinstance(summary, dict) else {},
            "run": run if isinstance(run, dict) else {}}


def stage(vr, nn):
    hits = [k for k in vr["stages"] if k.startswith(nn + "_")]
    if len(hits) > 1:
        raise RenderRefused("verify run has %d records for stage %s: %s" % (len(hits), nn, hits))
    return vr["stages"][hits[0]] if hits else None


def stage_passed(rec):
    if not rec:
        return False
    st = rec.get("status")
    return st in STAGE_OK or (st == "RESUMED" and bool(rec.get("reused_from")))


def summary_status(vr):
    s = vr["summary"]
    return s.get("status") or s.get("overall") or s.get("overall_status") or "UNKNOWN"


def resolve_record_path(key, repo, ddir):
    """A stage record path key -> absolute path. Keys are relative (forward or back slashes) to the repo
    ('pcb/...'), the design folder or pcb; absolute keys are taken as they are."""
    k = str(key).replace("\\", "/")
    if re.match(r"^[A-Za-z]:/", k) or k.startswith("/"):
        return pathlib.Path(k)
    cands = []
    if k.startswith("pcb/"):
        cands.append(repo / k)
    cands += [ddir / k, repo / "pcb" / k, repo / k]
    for c in cands:
        if c.is_file():
            return c
    return cands[0]


def recorded_hashes(vr, repo, ddir):
    """{abs path: (sha256, stage, key)} over every stage's inputs + outputs; a later stage wins."""
    out = {}
    for name in sorted(vr["stages"], key=natkey):
        rec = vr["stages"][name]
        for part in ("inputs", "outputs"):
            rows = rec.get(part) or {}
            if not isinstance(rows, dict):
                raise RenderRefused("stage %s %s is not a {path: sha256} map" % (name, part))
            for key, h in rows.items():
                p = resolve_record_path(key, repo, ddir)
                out[os.path.normcase(str(p))] = (p, h, name, key)
    return out


def recheck(vr, repo, ddir):
    """Re-hash every design file the verify run recorded, and look again for every file a stage recorded as absent
    (`facts.absent_inputs`: 75_lines' lines.json, 90's hand-kept pack files): one that exists now appeared after the
    run. Returns (checked [rel], outside [key], problems)."""
    checked, outside, problems = [], [], []
    dres = ddir.resolve()
    for _, (p, h, name, key) in sorted(recorded_hashes(vr, repo, ddir).items()):
        try:
            drel = pathlib.Path(p).resolve().relative_to(dres).as_posix()
        except ValueError:
            outside.append(str(key).replace("\\", "/"))
            continue
        if drel.startswith(RECHECK_SKIP) or drel in RECHECK_SKIP:
            continue
        if not p.is_file():
            problems.append("%s (stage %s) is missing now" % (drel, name))
        elif sha(p) != h:
            problems.append("%s (stage %s) changed since the verify run (sha256 %s != recorded %s)"
                            % (drel, name, sha(p)[:12], str(h)[:12]))
        checked.append(drel)
    for name in sorted(vr["stages"], key=natkey):
        absent = ((vr["stages"][name].get("facts") or {}) if isinstance(vr["stages"][name], dict) else {}).get(
            "absent_inputs") or []
        for key in absent if isinstance(absent, list) else []:
            p = resolve_record_path(key, repo, ddir)
            try:
                drel = pathlib.Path(p).resolve().relative_to(dres).as_posix()
            except ValueError:
                continue
            if not (drel.startswith(RECHECK_SKIP) or drel in RECHECK_SKIP) and p.is_file():
                problems.append("%s (stage %s) appeared after the verify run (it was absent when the run hashed its "
                                "inputs)" % (drel, name))
    return sorted(set(checked)), sorted(set(outside)), problems


def pack_late_files(vr, repo, ddir):
    """Pack files (07_approval generated / hand-kept) that exist now but that the verify run's 90_approval_pack did
    not hash (they appeared after it). [] when the run has no stage 90."""
    s90 = stage(vr, "90")
    if s90 is None:
        return []
    known = set()
    for part in ("inputs", "outputs"):
        for key in (s90.get(part) or {}):
            try:
                known.add(resolve_record_path(key, repo, ddir).resolve().relative_to(ddir.resolve()).as_posix())
            except ValueError:
                continue
    now = ["%s/%s" % (APPROVAL_DIR, n) for n in PACK_GENERATED + PACK_HAND_KEPT if (ddir / APPROVAL_DIR / n).is_file()]
    return [p for p in now if p not in known]


def recorded_sha_for(vr, repo, ddir, path):
    hit = recorded_hashes(vr, repo, ddir).get(os.path.normcase(str(path)))
    return hit[1] if hit else None


# ------------------------------------------------------------------------------------------------ schematic parsing
_SYM_OPEN = re.compile(r'\(symbol\s+\(lib_id\s+"((?:[^"\\]|\\.)*)"')
_PROPV = r'\(property\s+"%s"\s+"((?:[^"\\]|\\.)*)"'
_REV = re.compile(r'\(rev\s+"((?:[^"\\]|\\.)*)"\)')


def _strip_lib_symbols(text):
    m = re.search(r"\(lib_symbols\b", text)
    if not m:
        return text
    return text[:m.start()] + text[sch_tree._block_end(text, m.start()):]


def symbols(path):
    """Symbol instances of one schematic file: [{lib_id, ref, value, footprint, dnp}] (lib_symbols cache skipped)."""
    text = _strip_lib_symbols(pathlib.Path(path).read_text(encoding="utf-8"))
    out = []
    for m in _SYM_OPEN.finditer(text):
        block = text[m.start():sch_tree._block_end(text, m.start())]
        prop = lambda n: (re.search(_PROPV % n, block) or [None, None])[1]  # noqa: E731
        dnp = re.search(r"\(dnp\s+(yes|no)\)", block)
        out.append({"lib_id": m.group(1), "ref": prop("Reference"), "value": prop("Value"),
                    "footprint": prop("Footprint"), "dnp": (dnp.group(1) == "yes") if dnp else None})
    return out


def title_rev(path):
    text = pathlib.Path(path).read_text(encoding="utf-8")
    m = re.search(r"\(title_block\b", text)
    if not m:
        return None
    r = _REV.search(text[m.start():sch_tree._block_end(text, m.start())])
    return r.group(1) if r else None


def ref_on_page(ref, words):
    """A reference is on the page as itself or as a unit (U9 -> U9A)."""
    return ref in words or any(len(w) == len(ref) + 1 and w.startswith(ref) and w[-1].isupper() for w in words)


def power_nets(syms):
    return sorted({s["value"] for s in syms if (s["lib_id"] or "").startswith("power:") and s["value"]
                   and s["value"] != "PWR_FLAG"}, key=natkey)


def page_stem(file_rel, is_root):
    if is_root:
        return "root"
    stem = pathlib.PurePosixPath(file_rel).stem
    return re.sub(r"^\d+_", "", stem) or stem


# ------------------------------------------------------------------------------------------------ PNG rendering
def render_pdf_pages(pdf_path, dpi=DPI):
    """[{png: bytes, text: str, px: [w, h]}] per PDF page (PyMuPDF; circuit venv only)."""
    import fitz  # noqa: PLC0415  (PyMuPDF lives in the circuit venv, not in the pcbsys venv the tests use)
    pages = []
    doc = fitz.open(str(pdf_path))
    try:
        for page in doc:
            pix = page.get_pixmap(matrix=fitz.Matrix(dpi / 72.0, dpi / 72.0), alpha=False)
            pages.append({"png": pix.tobytes("png"), "text": page.get_text(), "px": [pix.width, pix.height]})
    finally:
        doc.close()
    return pages


def probe_tool_versions():
    """Tool identities for bundle.json. RENDER_BUNDLE_SKIP_KICAD=1 (tests only) records the kicad-cli probe as
    skipped instead of starting kicad-cli."""
    v = {"python": sys.version.split()[0], "pcbsys": PCBSYS_VERSION}
    try:
        import fitz  # noqa: PLC0415
        v["pymupdf"] = fitz.VersionBind
    except ImportError as exc:
        v["pymupdf"] = "not importable: %s" % exc
    if os.environ.get("RENDER_BUNDLE_SKIP_KICAD") == "1":
        v["kicad_cli_commit"] = "skipped (RENDER_BUNDLE_SKIP_KICAD=1, test run)"
        return v
    try:
        from pcbsys import hooks  # noqa: PLC0415
        r = hooks.kicad_version()
        v["kicad_cli_commit"] = r["stdout"].strip() if r["exit_code"] == 0 else None
        v["kicad_cli_exit_code"] = r["exit_code"]
    except Exception as exc:                          # noqa: BLE001 - recorded, never silently passed
        v["kicad_cli_commit"] = None
        v["kicad_cli_error"] = "%s: %s" % (type(exc).__name__, exc)
    return v


def default_config_home():
    try:
        from pcbsys import hooks  # noqa: PLC0415
        return hooks.tool_config().get("kicad_config_home")
    except Exception:                                 # noqa: BLE001 - reported as project-tables-only resolution
        return None


# ------------------------------------------------------------------------------------------------ sources
def manifest_from_run(run):
    """The change manifest a verify run was given: run.json keys / argv, or (pcbrun) the newest invocation whose
    argv names one (`invocations[].argv`; a --resume adds invocations). None when the run had none."""
    for k in ("manifest", "manifest_path"):
        if isinstance(run.get(k), str) and run[k]:
            return run[k]
    opts = run.get("options") if isinstance(run.get("options"), dict) else {}
    if isinstance(opts.get("manifest"), str) and opts["manifest"]:
        return opts["manifest"]
    argv = run.get("argv") if isinstance(run.get("argv"), list) else []
    for i, a in enumerate(argv):
        if a == "--manifest" and i + 1 < len(argv):
            return argv[i + 1]
        if isinstance(a, str) and a.startswith("--manifest="):
            return a.split("=", 1)[1]
    for inv in reversed(run.get("invocations") if isinstance(run.get("invocations"), list) else []):
        m = manifest_from_run(inv) if isinstance(inv, dict) and "invocations" not in inv else None
        if m:
            return m
    return None


def resolve_user_path(p, repo, ddir):
    q = pathlib.Path(p)
    if q.is_absolute():
        return q
    for c in (ddir / p, repo / p, repo / "pcb" / p):
        if c.exists():
            return c
    return ddir / p


def fab_models(mod_files, repo):
    """3D models an echoes_fab footprint names through ${ECHOES_FAB_3D} (absolute paths)."""
    out = []
    for f in mod_files:
        for m in re.finditer(r'\(model\s+"\$\{ECHOES_FAB_3D\}/([^"]+)"', pathlib.Path(f).read_text(encoding="utf-8")):
            out.append(repo / ECHOES_FAB_3D_REL / m.group(1))
    return out


def collect_sources(design, repo, ddir, tree, libs, manifest_path, base_identity, build_info):
    """(declared [abs path], missing [str]) - every source this render reads or the spec says to declare."""
    c = ddir / sch_tree.CIRCUIT
    want, missing = [], []

    def add(p, required=False):
        p = pathlib.Path(p)
        if p.is_file():
            want.append(p)
        elif required:
            missing.append(str(p))

    for f in tree["files"]:
        add(c / f, True)
    for f in (design + ".kicad_pro", "sym-lib-table", "fp-lib-table"):
        add(c / f, True)
    for p in sorted((c / "lib").rglob("*")) if (c / "lib").is_dir() else []:
        if p.is_file():
            add(p)
    for p in sorted((c / "src").glob("*.py")) if (c / "src").is_dir() else []:
        add(p)
    add(ddir / "00_intent" / "design_intent.md")
    spec = (build_info.get("spec") or "").split(" ")[0] if isinstance(build_info.get("spec"), str) else ""
    if spec:
        add(ddir / spec, True)
    if manifest_path:
        add(manifest_path, True)
    b = c / "build"
    for p in sorted(b.glob("*_bom*.csv")):
        add(p)
    for f in ("source_manifest.json", "build_info.json", design + ".net"):
        add(b / f, f == "source_manifest.json")
    for f in (design + ".pdf", "sch_report.json"):
        add(b / "sch" / f, True)
    chk = ddir / "04_checks"
    add(chk / "electrical_budget.json")
    for p in sorted(chk.glob("electrical_budget_*.json")):     # a budget bound by g8_budget.json (e.g. the r7 one)
        add(p)
    for p in sorted(chk.glob("g8_*.json")):
        add(p)
    add(chk / "parts_policy.json")
    if isinstance(build_info.get("fab_record"), str) and build_info["fab_record"]:
        add(ddir / build_info["fab_record"], True)
    for p in approval_files(ddir):
        add(p)
    lib_abs = [repo / f for f in libs["files"]]
    for p in lib_abs:
        add(p, True)
    for p in fab_models([p for p in lib_abs if p.suffix == ".kicad_mod" and p.is_file()], repo):
        add(p, True)
    if base_identity is not None:
        add(base_identity, True)
        add(pathlib.Path(base_identity).parent / "bundle.json")     # its render hashes, when it has them
    seen, out = set(), []
    for p in want:
        k = os.path.normcase(str(p.resolve()))
        if k not in seen:
            seen.add(k)
            out.append(p)
    return sorted(out, key=lambda p: repo_rel(p, repo)), missing


def approval_files(ddir):
    """Every file of <D>/07_approval/ (sorted by relative path); [] when the folder is absent."""
    a = ddir / APPROVAL_DIR
    if not a.is_dir():
        return []
    return sorted((p for p in a.rglob("*") if p.is_file()), key=lambda p: p.relative_to(a).as_posix())


def identity_rows(paths, repo):
    import datetime  # noqa: PLC0415
    rows = []
    for p in paths:
        st = p.stat()
        rows.append({"path": repo_rel(p, repo), "sha256": sha(p), "bytes": st.st_size,
                     "mtime": datetime.datetime.fromtimestamp(st.st_mtime).astimezone().isoformat(timespec="seconds")})
    return rows


# ------------------------------------------------------------------------------------------------ gates / issues
def gate_rows(vr):
    rec = stage(vr, "60")
    if rec is None:
        return [], "stage 60_gates is not in this verify run"
    g = (rec.get("facts") or {}).get("gates")
    items = []
    if isinstance(g, dict):
        items = list(g.items())
    elif isinstance(g, list):
        items = [(v.get("gate") or v.get("id"), v) for v in g if isinstance(v, dict)]
    if not items:
        return [], "stage 60_gates facts carry no `gates` table (stage status %s)" % rec.get("status")
    rows = []
    for gid, v in items:
        v = {"status": v} if isinstance(v, str) else (v if isinstance(v, dict) else {})
        rows.append({"gate": str(gid), "status": v.get("status") or v.get("gate_status") or "UNKNOWN",
                     "stage_status": v.get("stage_status") or v.get("action"), "exit_code": v.get("exit_code"),
                     "record": v.get("record") or v.get("record_path"), "reason": v.get("reason") or "",
                     "open_items": v.get("open_items")})
    return sorted(rows, key=lambda r: natkey(r["gate"])), None


def find_raw(vr, pattern):
    raw = vr["dir"] / "raw"
    if not raw.is_dir():
        return None
    c = sorted(raw.rglob(pattern), key=lambda p: (len(p.relative_to(raw).parts), p.relative_to(raw).as_posix()))
    return c[0] if c else None


def open_issues(vr, gates, g8, manifest, intent=None):
    """Every distinct open problem of the verify run exactly once: [{"group", "id", "status", "detail", "also"}],
    grouped (ISSUE_GROUPS order): non-PASS gates (status + reason unchanged); non-PASS G8 rows (status, stated vs
    limit, recomputed, owner-decision ids from 70_g8_classify); open owner decisions (the change manifest's open
    decisions, then EVERY open intent item G1 counts - `intent` = pcbsys.intent_check.check(00_intent), with or
    without blocks= - then items a gate names that neither lists; each id once, `also` = every gate / G8 / G1 list
    naming it); other non-PASS stages, minus what restates the above (60_gates' `gate X status` lines, the rows in
    70_g8_classify's message: 70 shows only its R14-rule verdict); verify-summary blockers naming no stage or gate.
    Nothing distinct is dropped; the same problem is never listed twice."""
    decisions = {}
    if isinstance(manifest, dict):
        for d in manifest.get("decisions") or []:
            if isinstance(d, dict) and d.get("id") and str(d.get("status")).lower() not in CLOSED_DECISIONS:
                decisions.setdefault(str(d["id"]), {
                    "group": "decision", "id": str(d["id"]), "status": d.get("status"),
                    "detail": "%s (by: %s)" % (d.get("text") or "", d.get("by") or "-"), "also": []})

    def name_item(it, source):
        iid = it.get("id") if isinstance(it, dict) else it
        if not iid:
            return
        iid = str(iid)
        text = (it.get("text") or it.get("title") or "") if isinstance(it, dict) else ""
        if not text and isinstance(it, dict) and it.get("where"):
            blocks = it.get("blocks") if isinstance(it.get("blocks"), list) else []
            text = "open intent item at %s; blocks %s (not in the change manifest)" % (
                it["where"], ", ".join(str(b) for b in blocks) or "no gate")
        e = decisions.setdefault(iid, {"group": "decision", "id": iid, "status": "open",
                                       "detail": text or "open intent item (not in the change manifest)",
                                       "also": []})
        if source not in e["also"]:
            e["also"].append(source)

    for it in (intent or {}).get("open") or []:      # every open item G1 counts, blocks= or not (r6.5 P-04: D28)
        name_item(it, "G1 open item")
    gate_out = []
    for g in gates:
        if g["status"] != "PASS":
            gate_out.append({"group": "gate", "id": g["gate"], "status": g["status"], "detail": g["reason"],
                             "also": []})
        for it in g.get("open_items") or []:
            name_item(it, "%s open item" % g["gate"])
    s70 = stage(vr, "70") or {}
    owner = {r.get("id"): r.get("owner_decision") for r in (s70.get("facts") or {}).get("non_pass_rows") or []
             if isinstance(r, dict)}
    rows_out = []
    if isinstance(g8, dict):
        for r in g8.get("rows") or []:
            if isinstance(r, dict) and r.get("status") != "PASS":
                bits = []
                if r.get("stated") is not None or r.get("limit") is not None:
                    bits.append("stated %s vs limit %s" % (json.dumps(r.get("stated"), ensure_ascii=False),
                                                           r.get("limit")))
                if r.get("recomputed") is not None:
                    bits.append("recomputed %s" % json.dumps(r["recomputed"], ensure_ascii=False))
                if owner.get(r.get("id")):
                    bits.append("owner decision %s" % ", ".join(owner[r["id"]]))
                rows_out.append({"group": "G8 row", "id": r.get("id"), "status": r.get("status"),
                                 "detail": "; ".join(bits) or str(r.get("detail") or r.get("reason") or ""),
                                 "also": []})
        for it in g8.get("open_intent_items_blocking_G8") or []:
            name_item(it, "G8 open intent item")
    listed_gates = {g["id"] for g in gate_out}
    other = []
    for name in sorted(vr["stages"], key=natkey):
        rec = vr["stages"][name]
        st = rec.get("status") or "UNKNOWN"
        if st in NOT_AN_ISSUE:
            continue
        errs = [str(e) for e in rec.get("errors") or []]
        facts = rec.get("facts") or {}
        if name.startswith("60_"):
            errs = [e for e in errs if not (GATE_ERR.match(e) and GATE_ERR.match(e).group(1) in listed_gates)]
            if listed_gates and not errs:
                continue                                  # every error of 60 is a gate line listed above
        if name.startswith("70_") and st == "NEEDS_DECISION":
            detail = "R14 rule met: every non-PASS G8 row is an owner decision; G8 itself stays %s" % (
                facts.get("g8_status") or "FAIL")
        elif name.startswith("70_") and facts.get("broken"):
            detail = "R14 rule not met: %s" % "; ".join(str(b) for b in facts["broken"])
        else:
            detail = "; ".join(errs[:3]) or str(facts.get("reason") or "")
        other.append({"group": "stage", "id": name, "status": st, "detail": detail, "also": []})
    all_gates = {g["gate"] for g in gates}
    for b in vr["summary"].get("blockers") or []:
        if isinstance(b, dict) and (b.get("stage") in vr["stages"] or b.get("gate") in all_gates):
            continue                                      # restates a stage or a gate listed above
        other.append({"group": "blocker",
                      "id": str(b.get("id") or b.get("stage") or b.get("gate") or "-") if isinstance(b, dict) else "-",
                      "status": "BLOCKER", "also": [],
                      "detail": json.dumps(b, ensure_ascii=False, sort_keys=True) if isinstance(b, dict) else str(b)})
    return gate_out + rows_out + list(decisions.values()) + other


def pack_info(ddir, vr):
    """The approval pack as copied: {exists, files [rel], generated {name: bool}, hand_kept {name: bool}, stage90
    (status of the verify run's 90_approval_pack or None)}. The pack carries no status."""
    a = ddir / APPROVAL_DIR
    files = [p.relative_to(a).as_posix() for p in approval_files(ddir)]
    s90 = stage(vr, "90")
    return {"exists": a.is_dir(), "files": files,
            "generated": {n: n in files for n in PACK_GENERATED}, "hand_kept": {n: n in files for n in PACK_HAND_KEPT},
            "stage90": None if s90 is None else s90.get("status")}


_SHEET_PATH = re.compile(r"^%s/(sheets/)?[^/]+\.kicad_sch$" % re.escape(sch_tree.CIRCUIT))


def short(h):
    return h[:12] if isinstance(h, str) and h else "-"


def sheet_label(sheet, file_rel):
    """How the index names a sheet: title + file stem, e.g. `Charger (02_charger)` (never a bare page number)."""
    stem = pathlib.PurePosixPath(file_rel).stem
    return "%s (%s)" % (sheet, stem) if sheet and sheet != stem else stem


def sheet_status_rows(design, ddir, pages, inputs, outputs, base_doc, base_bundle, derived=None, no_identity=None):
    """Per-sheet rows DERIVED AT RENDER TIME (informational, never approvable content and never written into the
    design tree): sheet (title + file stem),.kicad_sch sha256, rendered PNG sha256, the status derived from the owner
    records (`derived` = approvals.render_derived["rows"]), what changed against the base preview's declared sha256
    (and its rendered PNG sha256 when its evidence/bundle.json lists pages). Without a sheet identity the status is
    `unknown: no sheet identity (<why>)`; if a withdrawn revision-1 sheet-approval file exists (SHEET_RECORD_GLOB) it
    is `unknown`, never guessed. Acknowledged sheets absent now (`removed`) and sheets only the base declares follow."""
    pre = "pcb/%s/" % design
    records = sorted(p.name for p in ddir.glob(SHEET_RECORD_GLOB) if p.is_file())
    status = None
    if records:
        status = "unknown: %d withdrawn revision-1 sheet-approval file(s) exist (%s); owner records live only in " \
                 "reports/decisions/" % (len(records), ", ".join(records[:3]))
    elif derived is None:
        status = "%s (%s)" % (NO_IDENTITY, no_identity or "not computed")

    def derived_status(path):
        if status is not None:
            return status
        r = (derived or {}).get(path)
        if r is None:
            return "unknown: not derived"
        return r["status"] if not r.get("detail") else "%s (%s)" % (r["status"], r["detail"])
    base_sch = None
    if base_doc is not None:
        base_sch = {f["path"][len(pre):]: f.get("sha256") for f in base_doc.get("files") or []
                    if isinstance(f, dict) and str(f.get("path", "")).startswith(pre)
                    and _SHEET_PATH.match(str(f["path"])[len(pre):])}
    base_png = {}
    if isinstance(base_bundle, dict):
        bouts = base_bundle.get("outputs") or {}
        base_png = {p.get("file"): bouts.get(p.get("png")) for p in base_bundle.get("pages") or []
                    if isinstance(p, dict) and bouts.get(p.get("png"))}

    def changed(path, cur, png):
        if base_sch is None:
            return "no base preview"
        if path not in base_sch:
            txt = "new since base"
        elif base_sch[path] == cur:
            txt = "unchanged since base"
        else:
            txt = "changed since base (%s -> %s)" % (short(base_sch[path]), short(cur))
        if path in base_png:
            txt += "; render %s" % ("unchanged" if base_png[path] == png else "changed (%s -> %s)"
                                    % (short(base_png[path]), short(png)))
        elif path in base_sch:
            txt += "; base render hash not recorded"
        return txt

    rows = []
    for p in pages:
        cur, png = inputs.get(pre + p["file"]), outputs.get(p["png"])
        rows.append({"n": p["n"], "sheet": p["sheet"], "label": sheet_label(p["sheet"], p["file"]), "path": p["file"],
                     "sch": cur, "png": png, "status": derived_status(p["file"]), "changed": changed(p["file"], cur, png)})
    here = {p["file"] for p in pages}
    gone = sorted(set(derived or {}) - here) if status is None else []
    for path in gone:                                 # acknowledged sheets absent from this render
        r = derived[path]
        rows.append({"n": None, "sheet": r.get("name") or path.rsplit("/", 1)[-1], "label": r.get("label") or path,
                     "path": path, "sch": None, "png": None, "status": derived_status(path),
                     "changed": ("removed since base (was %s)" % short(base_sch[path])) if path in (base_sch or {})
                     else "not in this render"})
    for path in sorted(set(base_sch or {}) - here - set(gone)):
        rows.append({"n": None, "sheet": path.rsplit("/", 1)[-1], "label": pathlib.PurePosixPath(path).stem,
                     "path": path, "sch": None, "png": None, "status": "-",
                     "changed": "removed since base (was %s)" % short(base_sch[path])})
    return rows


def pack_lines(pack):
    L = ["## Approval pack", ""]
    if not pack["exists"]:
        return L + ["No `%s/` folder in the design: nothing copied. Missing: %s." % (
            APPROVAL_DIR, ", ".join("`%s`" % n for n in PACK_GENERATED + PACK_HAND_KEPT)), ""]
    L += ["`%s/` is copied into [`approval/`](approval/) and sealed with this preview (CONVENTIONS 4a.1). It is "
          "**not an approval** and carries no approval or decision status; this preview records no approval."
          % APPROVAL_DIR, "",
          "- Generated files: %s" % ("written by stage 90_approval_pack of the verify run (status %s)" % pack["stage90"]
                                     if pack["stage90"] else "**stage 90_approval_pack is not in the verify run**: "
                                     "the copied generated files were not produced by it")]
    for n in PACK_GENERATED:
        L.append("- [`approval/%s`](approval/%s) - generated" % (n, n) if pack["generated"][n]
                 else "- `%s` - generated: **MISSING**" % n)
    for n in PACK_HAND_KEPT:
        L.append("- [`approval/%s`](approval/%s) - hand-kept" % (n, n) if pack["hand_kept"][n]
                 else "- `%s` - hand-kept: **MISSING** (the design writer keeps it; no generator creates it)" % n)
    extra = [f for f in pack["files"] if f not in PACK_GENERATED + PACK_HAND_KEPT]
    if extra:
        L.append("- other files copied: %s" % ", ".join("[`approval/%s`](approval/%s)" % (f, f) for f in extra))
    return L + [""]


def sheet_table_lines(rows, base_rel):
    L = ["## Sheet status (%s)" % DERIVED_LABEL, "",
         "Informational only: %s. It is computed while rendering, from the sheets and the records outside the design "
         "tree; it is not part of the approval pack and approves nothing. What changed: against the base preview %s."
         % (DERIVED_LABEL, "`%s` (its declared `.kicad_sch` sha256; its rendered PNG sha256 where its "
                           "evidence/bundle.json lists pages)" % base_rel if base_rel else "(none declared)"), "",
         "Sheets are named by title + file stem; the page number is the PDF page only (the root is page 1, so page and "
         "file numbers differ).", "",
         "| Sheet | Page | File | .kicad_sch sha256 | PNG sha256 | Status (derived) | What changed |",
         "| --- | --- | --- | --- | --- | --- | --- |"]
    for r in rows:
        L.append("| %s | %s | `%s` | %s | %s | %s | %s |" % (
            md_cell(r["label"]), r["n"] if r["n"] else "-", r["path"], short(r["sch"]), short(r["png"]),
            md_cell(r["status"]), md_cell(r["changed"])))
    return L + ["", "Short hashes: the first 12 hex digits (full: `evidence/inputs_identity.json`, "
                    "`evidence/bundle.json`).", ""]


def write_derived(derived_dir, design, preview, purpose, bundle_id, base_rel, rows):
    """<derived_dir>/sheet_status.json (the pcbrun preview run dir): the same render-time rows, outside {out} and
    outside the design tree."""
    p = pathlib.Path(derived_dir) / "sheet_status.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(dump_json({"label": DERIVED_LABEL, "design": design, "preview": preview, "purpose": purpose,
                             "bundle_id": bundle_id, "base_preview": base_rel,
                             "sheets": [{k: r[k] for k in ("n", "sheet", "label", "path", "sch", "png", "status",
                                                           "changed")} for r in rows]}))
    return p

def base_changes(base_doc, rows):
    if base_doc is None:
        return None
    old = {f["path"]: f.get("sha256") for f in base_doc.get("files") or [] if isinstance(f, dict) and f.get("path")}
    new = {r["path"]: r["sha256"] for r in rows}
    res = {"changed": sorted(p for p in new if p in old and old[p] != new[p]),
           "newly_declared": sorted(p for p in new if p not in old),
           "no_longer_declared": sorted(p for p in old if p not in new),
           "unchanged": sorted(p for p in new if p in old and old[p] == new[p])}
    return res


# ------------------------------------------------------------------------------------------------ tables
def refs_csv(syms, manifest):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["ref", "value", "supplier_pn", "mpn", "class", "dnp", "block"])
    seen = set()
    for s in sorted((s for s in syms if s["ref"] and not s["ref"].startswith("#")), key=lambda s: natkey(s["ref"])):
        if s["ref"] in seen:
            continue
        seen.add(s["ref"])
        m = manifest[s["ref"]]
        cls = {"base": "Basic", "ext": "Extended"}.get(m.get("class"), m.get("class") or "")
        w.writerow([s["ref"], m.get("value") or s["value"] or "", m.get("supplier_pn") or "", m.get("mpn") or "", cls,
                    "yes" if m.get("dnp") else "no", m.get("block") or ""])
    return buf.getvalue()


def nets_csv(label, net_pins, net_pages):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["net", "pins_on_this_sheet", "other_sheets"])
    for net in sorted(net_pins, key=natkey):
        w.writerow([net, " ".join(sorted(net_pins[net], key=natkey)),
                    "; ".join(sorted((p for p in net_pages.get(net, ()) if p != label), key=natkey))])
    return buf.getvalue()


# ------------------------------------------------------------------------------------------------ documents
def md_cell(s):
    return str(s if s is not None else "-").replace("|", "\\|").replace("\n", " ")


def clip(s, n):
    s = str(s or "")
    return s if len(s) <= n else s[:n - 3] + "..."


def gate_table(gates, note):
    lines = ["| Gate | Status (unchanged) | Runner action | Record | Reason |", "| --- | --- | --- | --- | --- |"]
    for g in gates:
        lines.append("| %s | **%s** | %s | %s | %s |" % (g["gate"], md_cell(g["status"]), md_cell(g["stage_status"]),
                                                          md_cell(g["record"]), md_cell(clip(g["reason"], 220))))
    if not gates:
        lines = ["No gate table: %s." % note]
    return lines


def issue_lines(issues, limit=None):
    """Grouped markdown for open_issues: one line per distinct problem."""
    if not issues:
        return ["- none recorded by the verify run"]
    shown = issues if limit is None else issues[:limit]
    lines = []
    for grp, title in ISSUE_GROUPS:
        items = [i for i in shown if i["group"] == grp]
        if not items:
            continue
        lines += ([""] if lines else []) + ["**%s**" % title, ""]
        for i in items:
            lines.append("- **%s** %s%s%s" % (md_cell(i["id"]), md_cell(i["status"]),
                                             (": " + md_cell(clip(i["detail"], 300))) if i["detail"] else "",
                                             ("; named by: " + ", ".join(i["also"])) if i["also"] else ""))
    if limit is not None and len(issues) > limit:
        lines.append("- ... %d more (index.md lists all)" % (len(issues) - limit))
    return lines


def checkout_lines(design, name, pcb):
    prev = pcb / design / "reports" / "previews" / name
    copy = pcb / design / "review_copies" / name / (design + ".kicad_pro")
    return ["Open the disposable checkout copy, never the working project `02_circuit/` and never this sealed folder "
            "in place (KiCad writes into whatever project it opens):",
            "",
            "```powershell",
            '$PCB = "%s"' % pcb,
            '& "$PCB\\.tools\\venvs\\pcbsys\\Scripts\\python.exe" -I -B -X utf8 "$PCB\\system\\pcbsys\\boot.py" '
            'preview checkout "%s" --design %s' % (prev, design),
            "```",
            "",
            "then open `%s`." % copy]


def manifest_line(c):
    """Where the change manifest (decision ledger + base preview) came from, or explicitly that there is none."""
    if c["manifest_rel"]:
        return "`%s` (revision %s; from %s)" % (c["manifest_rel"], c["manifest_rev"], c["manifest_source"])
    return ("none: the verify run `%s` ran without --manifest and none was passed to the render, so this preview "
            "has no decision ledger and no base preview from a manifest" % c["verify_rel"])


def build_context(c):
    L = ["# %s - schematic preview context" % c["design"], ""]
    if c["banner"]:
        L += ["**%s**" % c["banner"], ""]
    L += ["- Design: `%s`; revision (root title block): `%s`; kind: **%s**; purpose (sealed): **%s**; preview "
          "folder: `%s`" % (c["design"], c["rev"], c["kind"], c["purpose"], c["name"]),
          "- Bundle id: `%s` (evidence/bundle.json: sha256 of canonical {inputs, outputs})" % c["bundle_id"],
          "- Verify run: `%s` - summary status **%s**" % (c["verify_rel"], c["verify_status"]),
          "- Change manifest: %s" % manifest_line(c),
          "", "## File map", "",
          "- `schematic.pdf` - kicad-cli export from the verify run (byte copy, sha256 checked against stage 40)",
          "- `sheets/NN_<stem>.png` - one PNG per PDF page, %d dpi, root first" % DPI,
          "- `tables/NN_<stem>_refs.csv` (ref, value, supplier_pn, mpn, class, dnp, block) and `tables/NN_<stem>_nets.csv` "
          "(net, pins on this sheet, other sheets) - sheet symbols joined with build/source_manifest.json",
          "- `approval/` - copy of the approval pack `%s/` (%s; not an approval; index.md lists the pack files and a "
          "sheet status derived at render time)"
          % (APPROVAL_DIR, ("%d files" % len(c["pack"]["files"])) if c["pack"]["exists"] else "absent: nothing copied"),
          "- `evidence/inputs_identity.json` - every source read, repo-relative, sha256",
          "- `evidence/bundle.json` - tools, outputs, verify run, bundle id",
          "- `evidence/verify_summary.json`, `evidence/sch_report.json`%s"
          % (", `evidence/g8_budget_check.json`" if c["has_g8"] else ""),
          "- `native/`, `hashes.json` - written by pcbsys after this render (when it bundles the project)",
          "", "## Sheets", "", "| Sheet (title + file stem) | Page | File | Purpose (sheet name + key parts) |",
          "| --- | --- | --- | --- |"]
    for p in c["pages"]:
        L.append("| %s | %d | `%s` | %s |" % (md_cell(sheet_label(p["sheet"], p["file"])), p["n"], p["file"],
                                            md_cell(clip(p["purpose"], 120))))
    L += ["", "## Power rails", "", "- " + (", ".join("%s (%d sheet%s)" % (r, n, "" if n == 1 else "s") for r, n in c["rails"]) or "none drawn")]
    L += ["", "## Decision ledger", ""]
    if c["decisions"]:
        L += ["| Id | Status | By | Text |", "| --- | --- | --- | --- |"]
        for d in c["decisions"][:20]:
            L.append("| %s | %s | %s | %s |" % (md_cell(d.get("id")), md_cell(d.get("status")), md_cell(clip(d.get("by"), 60)),
                                                md_cell(clip(d.get("text"), 160))))
        if len(c["decisions"]) > 20:
            L.append("| ... | %d more in the change manifest | | |" % (len(c["decisions"]) - 20))
    else:
        L.append("- %s" % ("the change manifest lists no decisions" if c["manifest_rel"] else
                           "no decision ledger: %s" % manifest_line(c)))
    L += ["", "## Gates", ""] + gate_table(c["gates"], c["gate_note"])
    L += ["", "## Open issues", ""] + issue_lines(c["issues"], 25)
    L += ["", "## Open the KiCad copy", ""] + checkout_lines(c["design"], c["name"], c["pcb"])
    if len(L) > CONTEXT_MAX_LINES:
        L = L[:CONTEXT_MAX_LINES - 1] + ["(truncated at %d lines: index.md has the rest)" % CONTEXT_MAX_LINES]
    return "\n".join(L) + "\n"


def build_index(c):
    L = []
    if c["banner"]:
        L += ["> **%s**" % c["banner"], ""]
    L += ["# %s - schematic preview `%s`" % (c["design"], c["name"]), ""]
    if c["purpose"] == "diagnostic":
        L += ["Diagnostic render of the verified build: for reading the schematic and the open issues. It is not a "
              "checkpoint and asks for no approval.", ""]
    elif c["purpose"] == "owner_decision":
        L += ["Owner decision request on the verified build: the questions are the open owner decisions listed under "
              "Open issues. It asks for no stage approval, and an answer changes no technical gate status.", ""]
    else:
        L += ["Release render of the verified build for the RG-schematic checkpoint. Status: **presented, not "
              "reviewed**; no review record exists for it.", ""]
    L += ["- Purpose (sealed in evidence/bundle.json): **%s**" % c["purpose"],
          "- Revision (root title block): **%s**" % c["rev"],
          "- Bundle id: `%s`" % c["bundle_id"],
          "- Verify run: `%s` - summary **%s**; stages: %s" % (c["verify_rel"], c["verify_status"], ", ".join(
              "%s %s" % (k, v) for k, v in c["stage_status"])),
          "- Every design file the verify run hashed was re-hashed before and after this render: %d files, all equal."
          % c["rechecked"],
          "- Change manifest: %s" % manifest_line(c),
          "- Base preview: %s" % ("`%s`" % c["base_rel"] if c["base_rel"] else "none"),
          "- PDF: [`schematic.pdf`](schematic.pdf) (%d pages)" % len(c["pages"]), ""]
    L += ["## Open issues", ""] + issue_lines(c["issues"]) + [""]
    L += ["Open intent items (pcbsys intent_check over `00_intent/*.md`, what G1 counts): %d%s" % (
        len(c["intent_open"]), (" - " + ", ".join(c["intent_open"])) if c["intent_open"] else ""), ""]
    L += ["## Gates", ""] + gate_table(c["gates"], c["gate_note"]) + [""]
    L += pack_lines(c["pack"])
    L += sheet_table_lines(c["sheet_rows"], c["base_rel"])
    if c.get("approval_sections"):                    # derived review-index sections (answerable purposes only)
        L += [c["approval_sections"]]
    L += ["## Sheets", ""]
    for p in c["pages"]:
        L += ["### %s" % sheet_label(p["sheet"], p["file"]), "",
              "![%s](%s)" % (p["sheet"], p["png"]), "",
              "*Page %d of %d - %s (`%s`) - tables: [refs](%s), [nets](%s)*" % (
                  p["n"], len(c["pages"]), p["sheet"], p["file"], p["refs"], p["nets"])]
        if c["diag"]:
            L += ["", "*%s*" % DIAG_BANNER]
        L.append("")
    L += ["## Changes since the base preview", ""]
    ch = c["changes"]
    if ch is None:
        L += ["No base preview declared (no `--base`; %s)." % (
            "the change manifest has no `base.preview`" if c["manifest_rel"] else
            "no change manifest: the verify run ran without --manifest"), ""]
    else:
        strip = lambda p: p.replace("pcb/%s/" % c["design"], "")  # noqa: E731
        L += ["Base: `%s` (its evidence/inputs_identity.json, declared sha256 compared with this render's). "
              "%d unchanged, %d changed, %d newly declared, %d no longer declared."
              % (c["base_rel"], len(ch["unchanged"]), len(ch["changed"]), len(ch["newly_declared"]),
                 len(ch["no_longer_declared"])), ""]
        for key, title in (("changed", "Changed"), ("newly_declared", "Newly declared"),
                           ("no_longer_declared", "No longer declared")):
            if ch[key]:
                L += ["**%s:**" % title, ""] + ["- `%s`" % strip(p) for p in ch[key]] + [""]
    L += ["## How to view", ""] + checkout_lines(c["design"], c["name"], c["pcb"]) + [""]
    L += ["Agents: read [`CONTEXT.md`](CONTEXT.md) and [`evidence/bundle.json`](evidence/bundle.json).", ""]
    return "\n".join(L)


# ------------------------------------------------------------------------------------------------ main build
def build(design, kind, verify_run, out, repo=None, manifest=None, base=None, page_renderer=None,
          tool_versions=None, config_home="auto", now=None, derived_dir=None):
    """Render the bundle into `out` (existing, empty). Returns the RENDER_OK dict; RenderRefused on any refusal.
    `derived_dir` (pcbrun: <preview run>/derived) receives sheet_status.json, the render-time sheet status."""
    if kind not in KIND_PURPOSE:
        raise RenderRefused("--kind must be one of %s, not %r" % (sorted(KIND_PURPOSE), kind))
    purpose = KIND_PURPOSE[kind]
    page_renderer = page_renderer or render_pdf_pages
    tool_versions = tool_versions or probe_tool_versions
    now = now or util.now_iso
    out = pathlib.Path(out)
    if not out.is_dir() or any(out.iterdir()):
        raise RenderRefused("{out} must be an existing empty folder: %s" % out)
    repo = pathlib.Path(repo).resolve() if repo else util.repo_root()
    pcb = repo / "pcb"
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$", design or ""):
        raise RenderRefused("invalid design id %r" % design)
    ddir = pcb / design
    if not ddir.is_dir():
        raise RenderRefused("design folder %s does not exist" % ddir)
    generated = now()

    # 1. the verify run: stages 10 + 40 PASS, every hashed design file unchanged
    vr = load_verify_run(verify_run)
    for nn in ("10", "40"):
        rec = stage(vr, nn)
        if not stage_passed(rec):
            raise RenderRefused("verify run stage %s is %s, not PASS: re-verify" % (
                nn, "missing" if rec is None else rec.get("status")))
    checked, outside, probs = recheck(vr, repo, ddir)
    if probs:
        raise RenderRefused("design changed since the verify run (re-verify): %s" % probs[:10])
    late = pack_late_files(vr, repo, ddir)
    if late:
        raise RenderRefused("appeared after the verify run's 90_approval_pack, so the pack no longer describes the "
                            "design (re-verify): %s" % late)
    c = ddir / sch_tree.CIRCUIT
    pdf = c / "build" / "sch" / (design + ".pdf")
    rep_p = c / "build" / "sch" / "sch_report.json"
    for p, what in ((pdf, "schematic PDF"), (rep_p, "sch_report.json")):
        want = recorded_sha_for(vr, repo, ddir, p)
        if want is None:
            raise RenderRefused("the verify run recorded no sha256 for the %s %s" % (what, repo_rel(p, repo)))
        if not p.is_file() or sha(p) != want:
            raise RenderRefused("%s %s differs from the verify record" % (what, repo_rel(p, repo)))

    # 2. hierarchy, report, manifest, sources
    report = load_json(rep_p, "sch_report.json")
    root = sch_tree.root_schematic(design, repo)
    declared_sheets = sorted(c.glob("sheets/*.kicad_sch"))
    tree = sch_tree.walk(root, c, declared_sheets)
    if tree["problems"]:
        raise RenderRefused("schematic hierarchy: %s" % tree["problems"][:5])
    rep_sheets = [s for s in report.get("sheets") or [] if isinstance(s, dict)]
    inst_files = sorted({i["file"] for i in tree["instances"]})
    if sorted({s.get("file") for s in rep_sheets}) != inst_files:
        raise RenderRefused("sch_report sheets %s != hierarchy sheets %s" % (
            sorted({s.get("file") for s in rep_sheets}), inst_files))
    ch_home = default_config_home() if config_home == "auto" else config_home
    libs = sch_tree.libraries(root, c, tree["files"], repo, ch_home)
    lib_note = "project + global tables (%s)" % ch_home if ch_home else "project tables only (no headless config home)"
    lib_probs = [p for p in libs["problems"] if ch_home or "is in no library table" not in p]
    if lib_probs:
        raise RenderRefused("library resolution: %s" % lib_probs[:5])
    smanifest = load_json(c / "build" / "source_manifest.json", "source_manifest.json")
    build_info = load_json(c / "build" / "build_info.json", "build_info.json") \
        if (c / "build" / "build_info.json").is_file() else {}
    mpath = manifest or manifest_from_run(vr["run"])
    msource = ("--manifest" if manifest else "the verify run's --manifest") if mpath else None
    mpath = resolve_user_path(mpath, repo, ddir) if mpath else None
    cmanifest = load_json(mpath, "change manifest") if mpath else None
    bpath = base
    if not bpath and isinstance(cmanifest, dict) and isinstance(cmanifest.get("base"), dict):
        bpath = cmanifest["base"].get("preview")
    base_id = None
    if bpath:
        bdir = resolve_user_path(bpath, repo, ddir)
        base_id = bdir / "evidence" / "inputs_identity.json"
        if not base_id.is_file():
            raise RenderRefused("base preview %s has no evidence/inputs_identity.json" % bdir)
    sources, missing = collect_sources(design, repo, ddir, tree, libs, mpath, base_id, build_info)
    if missing:
        raise RenderRefused("declared sources missing: %s" % missing[:10])
    ident = identity_rows(sources, repo)

    # 3. pages: root + sch_report order; anchor = a reference of the sheet on its page
    page_defs = [{"sheet": "Root", "file": root.name, "abs": root, "is_root": True}]
    page_defs += [{"sheet": s.get("name") or s["file"], "file": s["file"], "abs": c / s["file"], "is_root": False}
                  for s in rep_sheets]
    rendered = page_renderer(pdf)
    if len(rendered) != len(page_defs):
        raise RenderRefused("PDF has %d pages, the hierarchy %d sheets (root + %d)" % (
            len(rendered), len(page_defs), len(page_defs) - 1))
    all_syms, net_pages, net_pins_by_page = {}, {}, []
    for i, pd in enumerate(page_defs, 1):
        pd["n"] = i
        pd["label"] = "%02d_%s" % (i, page_stem(pd["file"], pd["is_root"]))
        syms = symbols(pd["abs"])
        all_syms[i] = syms
        refs = sorted({s["ref"] for s in syms if s["ref"] and not s["ref"].startswith("#")}, key=natkey)
        unknown = [r for r in refs if r not in smanifest]
        if unknown:
            raise RenderRefused("%s: references not in build/source_manifest.json: %s" % (pd["file"], unknown[:10]))
        words = set(re.findall(r"[A-Za-z0-9#_+.-]+", rendered[i - 1]["text"]))
        if refs and not any(ref_on_page(r, words) for r in refs):
            raise RenderRefused("PDF page %d shows none of %s's references %s (page order mismatch)" % (
                i, pd["file"], refs[:5]))
        pins = {}
        for r in refs:
            for pin, net in sorted((smanifest[r].get("pins") or {}).items(), key=lambda kv: natkey(kv[0])):
                if net:
                    pins.setdefault(net, []).append("%s.%s" % (r, pin))
                    net_pages.setdefault(net, set()).add(pd["label"])
        net_pins_by_page.append(pins)
        keyp = [r for r in refs if re.match(r"^(U|J)\d", r)][:4]
        pd["purpose"] = pd["sheet"] + (" - " + ", ".join("%s %s" % (r, smanifest[r].get("value") or "")
                                                         for r in keyp) if keyp else "")
        pd["refs_list"] = refs

    # 4. content outputs
    outputs = {}

    def emit(rel, data):
        write_bytes(out, rel, data)
        outputs[rel] = util.sha256_bytes(data)

    emit("schematic.pdf", pdf.read_bytes())
    pages = []
    for pd, r, pins in zip(page_defs, rendered, net_pins_by_page):
        png, refs_rel, nets_rel = ("sheets/%s.png" % pd["label"], "tables/%s_refs.csv" % pd["label"],
                                   "tables/%s_nets.csv" % pd["label"])
        emit(png, r["png"])
        emit(refs_rel, refs_csv(all_syms[pd["n"]], smanifest).encode("utf-8"))
        emit(nets_rel, nets_csv(pd["label"], pins, net_pages).encode("utf-8"))
        pages.append({"n": pd["n"], "sheet": pd["sheet"], "file": (sch_tree.CIRCUIT + "/" + pd["file"]),
                      "png": png, "refs": refs_rel, "nets": nets_rel, "purpose": pd["purpose"], "px": r.get("px")})
    for p in approval_files(ddir):                    # the approval pack, whatever exists (declared sources)
        emit("approval/" + p.relative_to(ddir / APPROVAL_DIR).as_posix(), p.read_bytes())
    emit("evidence/verify_summary.json", (vr["dir"] / "summary.json").read_bytes())
    emit("evidence/sch_report.json", rep_p.read_bytes())
    g8_src = find_raw(vr, "*g8_budget_check*.json")
    g8 = None
    if g8_src is not None:
        emit("evidence/g8_budget_check.json", g8_src.read_bytes())
        g8 = load_json(g8_src, "g8_budget_check.json")
    import approvals                                  # beside this file: owner records + sheet identity (APPROVALS.md)
    ident_doc, no_identity = None, None
    try:                                              # sealed carry-forward identity (CONVENTIONS 4a.3), a content output
        ident_bytes = approvals.sheet_identity_bytes(ddir, vr["dir"], pages, outputs)
    except approvals.IdentityError as exc:
        if purpose != "diagnostic":
            raise RenderRefused("evidence/sheet_identity.json (an answerable preview needs it): %s" % exc)
        no_identity = str(exc)
    else:
        emit("evidence/sheet_identity.json", ident_bytes)
        ident_doc = json.loads(ident_bytes)
    write_bytes(out, "evidence/inputs_identity.json", dump_json({
        "generated": generated,
        "written_by": "pcb/system/runner/render_bundle.py",
        "verify_run": str(vr["dir"]),
        "files": ident}))
    inputs = {r["path"]: r["sha256"] for r in ident}
    bundle_id = util.sha256_canonical({"inputs": inputs, "outputs": outputs})

    # 5. documents
    gates, gate_note = gate_rows(vr)
    from pcbsys import intent_check                   # what G1 counts, over the verified 00_intent/*.md (read-only)
    intent = intent_check.check(ddir / "00_intent")
    issues = open_issues(vr, gates, g8, cmanifest, intent)
    rails = {}
    for syms in all_syms.values():
        for n in power_nets(syms):
            rails[n] = rails.get(n, 0) + 1
    base_doc = load_json(base_id, "base inputs_identity.json") if base_id else None
    base_bj = base_id.parent / "bundle.json" if base_id else None
    base_bundle = load_json(base_bj, "base evidence/bundle.json") if base_bj and base_bj.is_file() else None
    pack = pack_info(ddir, vr)
    der = None
    if ident_doc is not None:                         # the status derived from the owner records (never guessed)
        if pathlib.Path(repo).resolve() != util.repo_root():
            raise RenderRefused("the owner records are read from %s, the render reads %s" % (util.repo_root(), repo))
        der = approvals.render_derived(design, vr["dir"], ident_doc, out, purpose)
    sheet_rows = sheet_status_rows(design, ddir, pages, inputs, outputs, base_doc, base_bundle,
                                   der["rows"] if der else None, no_identity)
    try:
        verify_rel = repo_rel(vr["dir"], repo)
    except RenderRefused:
        verify_rel = str(vr["dir"])
    ctx = {"design": design, "kind": kind, "purpose": purpose, "diag": purpose == "diagnostic",
           "banner": {"diagnostic": DIAG_BANNER, "owner_decision": OWNER_BANNER}.get(purpose),
           "name": out.name, "pcb": pcb,
           "rev": title_rev(root) or "unknown", "bundle_id": bundle_id, "verify_rel": verify_rel,
           "verify_status": summary_status(vr),
           "stage_status": [(k, vr["stages"][k].get("status")) for k in sorted(vr["stages"], key=natkey)],
           "rechecked": len(checked), "manifest_rel": repo_rel(mpath, repo) if mpath else None,
           "manifest_rev": (cmanifest or {}).get("revision") if isinstance(cmanifest, dict) else None,
           "decisions": [d for d in (cmanifest or {}).get("decisions") or [] if isinstance(d, dict)]
           if isinstance(cmanifest, dict) else [],
           "pages": pages, "rails": sorted(rails.items(), key=lambda kv: natkey(kv[0])),
           "gates": gates, "gate_note": gate_note, "issues": issues, "has_g8": g8 is not None,
           "changes": base_changes(base_doc, ident),
           "base_rel": repo_rel(base_id.parent.parent, repo) if base_id else None,
           "manifest_source": msource, "intent_open": [str(i.get("id")) for i in intent.get("open") or []],
           "pack": pack, "sheet_rows": sheet_rows, "approval_sections": der["sections"] if der else ""}
    context_md, index_md = build_context(ctx), build_index(ctx)
    write_text(out, "CONTEXT.md", context_md)
    write_text(out, "index.md", index_md)

    # 6. nothing moved during the render
    after = {r["path"]: r["sha256"] for r in identity_rows(sources, repo)}
    moved = sorted(p for p in inputs if after.get(p) != inputs[p])
    _, _, probs2 = recheck(vr, repo, ddir)
    if moved or probs2:
        raise RenderRefused("sources changed during the render: %s %s" % (moved[:10], probs2[:10]))
    runner = HERE / "pcbrun.py"
    write_bytes(out, "evidence/bundle.json", dump_json({
        "bundle_id": bundle_id,
        "bundle_id_rule": "sha256 of canonical JSON {inputs: {path: sha256} of evidence/inputs_identity.json, "
                          "outputs: {path: sha256} of the content files below}",
        "design": design, "kind": kind, "purpose": purpose, "preview_name": out.name, "revision": ctx["rev"],
        "rendered_at": generated,
        "tools": dict(tool_versions(), render_bundle_sha256=sha(pathlib.Path(__file__)),
                      pcbrun_sha256=sha(runner) if runner.is_file() else None),
        "verify_run": {"dir": str(vr["dir"]), "summary_status": ctx["verify_status"],
                       "stages": dict(ctx["stage_status"]), "rechecked_design_files": len(checked),
                       "recorded_outside_design_not_rechecked": outside,
                       "files": {p.relative_to(vr["dir"]).as_posix(): sha(p)
                                 for p in sorted(vr["dir"].rglob("*"), key=lambda q: q.as_posix())
                                 if p.is_file() and (p.name == "summary.json" or p.name == "run.json"
                                                     or p.parent.name == "stages"
                                                     or p == g8_src)}},
        "library_resolution": lib_note,
        "change_manifest": ctx["manifest_rel"], "change_manifest_source": msource, "base_preview": ctx["base_rel"],
        "sheet_identity": "evidence/sheet_identity.json" if ident_doc else "absent: %s" % no_identity,
        "pages": [{k: p[k] for k in ("n", "sheet", "file", "png", "px")} for p in pages],
        "approval_pack": {"copied_from": "pcb/%s/%s" % (design, APPROVAL_DIR) if pack["exists"] else None,
                          "files": ["approval/" + f for f in pack["files"]], "not_an_approval": True,
                          "missing": [n for n in PACK_GENERATED + PACK_HAND_KEPT if n not in pack["files"]],
                          "verify_stage_90": pack["stage90"]},
        "outputs": outputs,
        "documents": {"CONTEXT.md": util.sha256_bytes(context_md.encode("utf-8")),
                      "index.md": util.sha256_bytes(index_md.encode("utf-8"))},
        "open_issues": len(issues)}))
    derived = None
    if derived_dir:                                   # outside {out} and the design tree: pcbrun's preview run dir
        derived = write_derived(derived_dir, design, out.name, purpose, bundle_id, ctx["base_rel"], sheet_rows)
    return {"bundle_id": bundle_id, "pages": len(pages), "outputs": len(outputs), "inputs": len(inputs),
            "open_issues": len(issues), "kind": kind, "purpose": purpose,
            "derived_sheet_status": str(derived) if derived else None}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="render_bundle.py", description=__doc__.split("\n")[0])
    ap.add_argument("--design", required=True)
    ap.add_argument("--kind", required=True, choices=sorted(KIND_PURPOSE))
    ap.add_argument("--verify-run", required=True)
    ap.add_argument("--manifest")
    ap.add_argument("--base")
    ap.add_argument("--derived-dir", help="where sheet_status.json (render-time derived status) goes; outside {out}")
    ap.add_argument("out", nargs="?", default=os.environ.get("PCBSYS_PREVIEW_OUT"))
    a = ap.parse_args(argv)
    if not a.out:
        ap.error("no {out} folder (argument or PCBSYS_PREVIEW_OUT)")
    try:
        res = build(a.design, a.kind, a.verify_run, a.out, manifest=a.manifest, base=a.base,
                    derived_dir=a.derived_dir)
    except Exception as exc:                          # noqa: BLE001 - every failure refuses (exit 1), none passes
        print("RENDER_REFUSED: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        return 1
    print("RENDER_OK " + json.dumps(res, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
