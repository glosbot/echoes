"""Review records: `python -m pcbsys review record <RG> --design D --decision approved|changes --by owner
--artifact <preview folder>` (SYSTEM_DESIGN 7, CONVENTIONS 4).

The operator runs it only after the reviewer's explicit answer; pcbsys cannot verify who decided, so the record
says who supplied it and keeps the reviewer's words (`--quote`). The decision is bound to exactly what was
reviewed:
  1. the preview folder (must lie under <design>/reports/previews/), which must carry a SEAL written when it was
     created (`pcbsys preview seal`, pcbsys.preview): the folder is compared with the sealed record file by file
     (a folder whose content AND hashes.json were both rewritten is refused), and with its hashes.json; a missing,
     altered or unlisted file refuses the record. The seal record itself is a bound input. The preview folder is
     only read, never written.
  2. the sources the preview declares (evidence/inputs_identity.json `files[]`, REQUIRED: a preview without it,
     with an empty list or without a parseable `generated` time is refused), bound with the DECLARED hashes:
     anything edited after the preview makes the review STALE at birth, named in the record.
  3. the prerequisite gates (RG-schematic: G2, G3, G8...): their current status/record at decision time, and
     the input files of their current manifests (live hashes) - an input change later makes the review STALE,
     and so does a gate input that APPEARS later (a new file matching a glob or an optional input, e.g.
     04_checks/g8_waivers.json or another 00_intent/*.md: `new_gate_inputs`, checked on every evaluation;
     round-3 stale-on-write).
     A gate input the preview did NOT declare is compared BY CONTENT with the seal's snapshot of every gate input
     (preview.gate_input_snapshot, taken when the preview was sealed); one that differs, was absent then, or a
     seal without a snapshot is bound at content the reviewer never saw: the record lists it
     (`gate_inputs_modified_after_preview`, also in the manifest, reasons in `late_reasons`) and evaluates STALE
     at birth, permanently (round-2 RV2; round 3: file mtimes are not used, `shutil.copy2` kept an old mtime).
Tooling (pcb/system/**, pcb/.tools/**) is recorded as context only, never as a staleness key;
RG-schematic also keeps 01_limits/ as context (a CAD re-export does not reopen the schematic review, SYSTEM_DESIGN 6
matrix).
Round 4 (manager's rule): a review binds the DESIGN artifacts the reviewer saw and the gates' DESIGN inputs - never
checker implementation. The gates' `checker` / `package` / `external_inputs` sections are not bound (a pcbsys or KiCad
change makes the GATES stale and they are re-run; the review of an unchanged design stands), and the record keeps a
snapshot of every design file (`design_files`, preview.design_files) so a file a LATER pcbsys starts reading is not
"new" when its content is what existed at the decision (new_gate_inputs), nor "late" when it equals the seal's
design-file snapshot (late_gate_inputs). The seal's `mode` is recorded and printed: `create` has no window between
rendering and sealing; `seal_after_creation` and pre-round-4 seals bind undeclared gate inputs as of sealing.
Mapping: approved -> PASS, approved + findings -> PASS_WITH_NOTES (an open `must` finding evaluates FAIL),
changes -> FAIL. Record: reports/<stamp>_review_<RG>.json (write-once), indexed in run_state.json reviews.
A review is not a gate: approving RG-schematic does not satisfy G2/G3/G8, which S4 needs as well; the output says
which of them are not PASS. `--dry-run` writes nothing and exits as the write would (4 when it would be STALE).
"""

import json
import os
import pathlib
import socket

from . import __version__
from . import gates, preview
from . import run_state as rs
from .util import (SYS_REL, check_relpath, dumps_json, load_json, now_iso, pcb_root, repo_root, sha256_bytes,
                   sha256_canonical, sha256_file, stamp, to_rel, write_once)

REVIEWS = {
    "RG-intent": {"gates": ["G1"], "reviewers": None},
    "RG-schematic": {"gates": ["G2", "G3", "G8"], "reviewers": ("owner",), "context": ["01_limits/"]},
    "RG-placement": {"gates": ["G4"], "reviewers": ("owner",)},
    "RG-layout": {"gates": ["G5", "G9", "G10"], "reviewers": ("owner",)},
    "RG-prefab": {"gates": ["G11"], "reviewers": ("owner",)},
}
DECISIONS = {"approved": "PASS", "changes": "FAIL"}
SEVERITIES = ("must", "should", "note")
TOOLING = (SYS_REL + "/", "pcb/.tools/")


class ReviewError(RuntimeError):
    pass


def _finding(i, spec):
    sev, sep, text = str(spec).partition(":")
    sev = sev.strip().lower()
    if not sep or sev not in SEVERITIES or not text.strip():
        raise ReviewError("finding %r: use '<must|should|note>:<text>'" % spec)
    return {"id": "F%d" % (i + 1), "severity": sev, "text": text.strip(), "resolved": False}


def verify_preview(design, artifact):
    """The preview folder verified against its hashes.json AND its seal. Returns (folder, hashes doc, rows,
    seal record path, seal record)."""
    try:
        folder, doc, rows = preview.verify_hashes(design, artifact)
        _, seal_rel, seal_rec = preview.check(design, folder)
    except preview.SealError as exc:
        raise ReviewError(str(exc))
    return folder, doc, rows, seal_rel, seal_rec


def _declared_sources(folder):
    """(generated epoch seconds, [{path, declared sha256}]) from evidence/inputs_identity.json. Required: without
    the declaration nothing proves which sources the preview showed (round-2 RV2), so a missing file, an empty
    `files` list or a missing / unparseable `generated` time refuses the review."""
    import datetime
    p = folder / "evidence" / "inputs_identity.json"
    if not p.is_file():
        raise ReviewError("preview %s declares no sources (evidence/inputs_identity.json missing): a review binds what "
                          "the preview was built from, so the preview must declare it" % to_rel(folder))
    try:
        doc = load_json(p)
    except ValueError as exc:
        raise ReviewError("inputs_identity.json is not JSON: %s" % exc)
    files = doc.get("files") if isinstance(doc, dict) else None
    if not isinstance(files, list) or not files:
        raise ReviewError("inputs_identity.json must list the preview's sources in a non-empty `files`")
    try:
        gen = datetime.datetime.fromisoformat(str(doc.get("generated")))
        if gen.tzinfo is None:
            raise ValueError("no UTC offset")
        t0 = gen.timestamp()
    except ValueError as exc:
        raise ReviewError("inputs_identity.json `generated` %r is not an ISO time with offset (%s): the preview time "
                          "decides which gate inputs changed after it" % (doc.get("generated"), exc))
    out = []
    for f in files:
        f = f if isinstance(f, dict) else {}
        err = check_relpath(f.get("path", ""))
        if err or not f.get("sha256"):
            raise ReviewError("inputs_identity.json entry %r: %s" % (f, err or "no sha256"))
        out.append({"path": f["path"], "sha256": f["sha256"]})
    return t0, out


def _is_context(path, design, rg):
    if path.startswith(TOOLING):
        return True
    base = "pcb/%s/" % design
    return any(path.startswith(base + c) for c in REVIEWS.get(rg, {}).get("context", []))


def late_gate_inputs(bound, seal_rec):
    """{path: reason} for every bound gate input the preview did not declare whose content at decision time is not
    PROVEN to be what existed when the preview was sealed: compared with the seal's gate_inputs snapshot by sha256
    (never file mtimes), else (round 4: a file a later pcbsys reads) with the seal's design-file snapshot. A seal
    without either snapshot proves nothing about them."""
    snap = (seal_rec or {}).get("gate_inputs")
    files = snap.get("files") if isinstance(snap, dict) else None
    tree = ((seal_rec or {}).get("design_files") or {}).get("files")
    tree = tree if isinstance(tree, dict) else {}
    out = {}
    for p, r in sorted(bound.items()):
        if not r["source"].startswith("gate"):
            continue
        if not isinstance(files, dict) and p not in tree:
            out[p] = "the preview's seal holds no gate-input snapshot: its content at preview time is unprovable"
        elif isinstance(files, dict) and p in files:
            if files[p] != r["sha256"]:
                out[p] = "content differs from the seal's snapshot (%s -> %s)" % (str(files[p])[:12], r["sha256"][:12])
        elif p in tree:
            if tree[p] != r["sha256"]:
                out[p] = "content differs from the seal's design-file snapshot (%s -> %s)" % (str(tree[p])[:12],
                                                                                            r["sha256"][:12])
        else:
            out[p] = "absent when the preview was sealed"
    return out


def new_gate_inputs(design, rec, st=None, root=None):
    """Inputs of the review's prerequisite gates that exist NOW but are not bound by the record (a file that
    appeared after the decision: a new match of a glob, an optional input, a newly cited file): the reviewer never
    saw them, so the review is STALE (round-3 stale-on-write). Context paths (tooling, RG context) are ignored."""
    root = pathlib.Path(root or repo_root())
    rg = rec.get("review")
    bound = {i.get("path") for i in rec.get("reviewed_inputs", [])}
    known = (rec.get("review_manifest") or {}).get("design_files")
    known = known if isinstance(known, dict) else {}
    ids = list(REVIEWS.get(rg, {}).get("gates", []))
    ids += [g.get("id") for g in (rec.get("review_manifest") or {}).get("gates", []) if g.get("id") not in ids]
    sp = gates.specs(design)
    out = set()
    for g in ids:
        if g not in sp:
            continue
        man, _ = gates.build_manifest(design, g, sp[g], st, root)
        out |= {r["path"] for r in man["inputs"] if r["path"] not in bound and not _is_context(r["path"], design, rg)
                and known.get(r["path"]) != r["sha256"]}        # existed unchanged at the decision: not new
    return sorted(out)


def build(design, rg, decision, by, artifact, quote=None, findings=()):
    """Everything the record will hold; no writes."""
    if rg not in REVIEWS:
        raise ReviewError("unknown review %r (known: %s)" % (rg, sorted(REVIEWS)))
    if decision not in DECISIONS:
        raise ReviewError("decision must be one of %s" % sorted(DECISIONS))
    by = (by or "").strip()
    allowed = REVIEWS[rg]["reviewers"]
    if not by or (allowed and by not in allowed):
        raise ReviewError("%s is decided by %s, not %r (an agent never records the owner's approval for him)"
                          % (rg, " / ".join(allowed or ("a named reviewer",)), by))
    if not (pcb_root() / design).is_dir():
        raise ReviewError("no design folder pcb/%s" % design)
    root = repo_root()
    folder, hdoc, preview_rows, seal_rel, seal_rec = verify_preview(design, artifact)
    t0, declared = _declared_sources(folder)
    fnd = [_finding(i, f) for i, f in enumerate(findings)]
    disposition = DECISIONS[decision]
    if decision == "approved" and fnd:
        disposition = "PASS_WITH_NOTES"

    bound, context, changed = {}, [], []
    for r in preview_rows:
        bound[r["path"]] = dict(r, source="preview")
    bound[seal_rel] = {"path": seal_rel, "sha256": sha256_file(root / seal_rel), "source": "preview seal"}
    for r in declared:
        p = root / r["path"]
        live = sha256_file(p) if p.is_file() else None
        if _is_context(r["path"], design, rg):
            context.append(dict(r, live_sha256=live, source="preview_identity"))
            continue
        bound[r["path"]] = dict(r, source="preview_identity")
        if live != r["sha256"]:
            changed.append({"path": r["path"], "declared_sha256": r["sha256"], "live_sha256": live})
    st = rs.load(design) or rs.new_state(design)
    gate_rows = []
    for g in REVIEWS[rg]["gates"]:
        e = gates.evaluate(design, g, st)
        ent = st.get("gates", {}).get(g) or {}
        gate_rows.append({k: v for k, v in {"id": g, "status": e["status"], "reason": e.get("reason"),
                                            "scope": e.get("scope"), "record": ent.get("record"),
                                            "record_sha256": ent.get("record_sha256"),
                                            "gate_input_id": e.get("gate_input_id"),
                                            "current_gate_input_id": e.get("current_gate_input_id")}.items()
                          if v is not None})
        spec = gates.specs(design).get(g)
        if spec is None:
            continue
        man, _ = gates.build_manifest(design, g, spec, st, root)
        for r in man["inputs"]:
            if r["path"] in bound or _is_context(r["path"], design, rg):
                continue
            bound[r["path"]] = {"path": r["path"], "sha256": r["sha256"], "source": "gate %s input" % g}
    late_reasons = late_gate_inputs(bound, seal_rec)
    late = sorted(late_reasons)
    reviewed = [{"path": p, "sha256": bound[p]["sha256"]} for p in sorted(bound)]
    manifest = {"review": rg, "design": design,
                "artifact": {"path": to_rel(folder), "hashes_json_sha256": sha256_file(folder / "hashes.json"),
                             "files": len(hdoc["files"]), "generated": hdoc.get("generated"),
                             "seal": {"record": seal_rel, "seal_id": seal_rec["seal_id"],
                                      "sealed_at": seal_rec.get("sealed_at"),
                                      "mode": seal_rec.get("mode") or "seal (before round 4)"}},
                "reviewed_inputs": reviewed,
                "sources": {p: bound[p]["source"] for p in sorted(bound)},
                "late_gate_inputs": late, "late_reasons": late_reasons,
                "gates": gate_rows, "context": context,
                "design_files": preview.design_files(design)}
    unresolved = sum(1 for f in fnd if f["severity"] == "must" and not f["resolved"])
    record = {"kind": "review_record", "review": rg, "design": design, "pcbsys": __version__,
              "reviewer": {"name": by, "role": "owner" if by == "owner" else "reviewer"},
              "decision": decision, "disposition": disposition, "quote": quote, "findings": fnd,
              "unresolved_count": unresolved,
              "review_manifest": manifest, "gate_input_id": sha256_canonical(manifest),
              "reviewed_inputs": reviewed, "changed_since_preview": changed,
              "gate_inputs_modified_after_preview": late,
              "run_input_id": st.get("run_input_id"),
              "recorded_by": {"tool": "pcbsys review record", "host": socket.gethostname(), "pid": os.getpid(),
                              "note": "records the decision the operator received from the reviewer; pcbsys does "
                                      "not authenticate the reviewer"}}
    return record


def record(design, rg, decision, by, artifact, quote=None, findings=(), dry_run=False):
    """Write the record (write-once) and index it. Returns (record, evaluation, path or None)."""
    if dry_run:                                   # read-only: no lock, no record, no run_state write
        rec = build(design, rg, decision, by, artifact, quote, findings)
        rec["recorded_at"] = now_iso()
        return rec, predict(rec), None
    with rs.DesignLock(design, agent="pcbsys review %s" % rg):
        rec = build(design, rg, decision, by, artifact, quote, findings)
        rec["recorded_at"] = now_iso()
        rdir = pcb_root() / design / "reports"
        path = rdir / ("%s_review_%s.json" % (stamp(), rg))
        while path.exists():
            import time
            time.sleep(1.0)
            path = rdir / ("%s_review_%s.json" % (stamp(), rg))
        data = dumps_json(rec)
        write_once(path, data)
        st = rs.load(design, create=True)
        st["reviews"][rg] = {"status": None, "reviewer": rec["reviewer"]["name"], "decision": decision,
                             "record": to_rel(path), "record_sha256": sha256_bytes(data),
                             "gate_input_id": rec["gate_input_id"]}
        ev = gates.evaluate(design, rg, st)
        st["reviews"][rg]["status"] = ev["status"]
        st["reviews"][rg]["reason"] = ev.get("reason")
        rs.save(design, st)
        return rec, ev, path


def show(design, rg):
    return gates.evaluate(design, rg)


def predict(rec):
    """The status gates.evaluate would give this record right after it is written (same rules)."""
    changed = gates.review_changed_inputs(rec)
    if changed:
        return {"status": "STALE", "reason": "reviewed inputs changed: %s" % changed, "predicted": True}
    late = gates.review_late_inputs(rec)
    if late:
        return {"status": "STALE", "reason": "gate inputs modified after the preview (the reviewer never saw these "
                                             "versions): %s" % late, "predicted": True}
    new = new_gate_inputs(rec["design"], rec)
    if new:
        return {"status": "STALE", "reason": "gate inputs added since the review (never bound, the reviewer never "
                                             "saw them): %s" % new, "predicted": True}
    return {"status": gates.review_status(rec), "reason": None, "predicted": True}


def stage_needs(design, rg, rec=None):
    """(stage, [(prerequisite, current status)]) for the first stage that requires `rg`, other than `rg` itself.
    Gate statuses come from the record (decision time) and otherwise from gates.prereq_status."""
    known = {g["id"]: g["status"] for g in ((rec or {}).get("review_manifest") or {}).get("gates", [])}
    for sid, _exits, pre in gates.STAGES:
        if rg in pre:
            return sid, [(p, known.get(p) or gates.prereq_status(design, p)) for p in pre if p != rg]
    return None, []


def summary_lines(rec, ev, path):
    out = ["review %s  design %s  decision %s -> disposition %s  reviewer %s"
           % (rec["review"], rec["design"], rec["decision"], rec["disposition"], rec["reviewer"]["name"]),
           "artifact %s (%d files, hashes.json %s)" % (rec["review_manifest"]["artifact"]["path"],
                                                     rec["review_manifest"]["artifact"]["files"],
                                                     rec["review_manifest"]["artifact"]["hashes_json_sha256"][:12]),
           "bound inputs %d; review gate_input_id %s" % (len(rec["reviewed_inputs"]), rec["gate_input_id"][:12])]
    for g in rec["review_manifest"]["gates"]:
        out.append("  gate %-4s %-8s %s" % (g["id"], g["status"], (g.get("reason") or "")[:140]))
    for c in rec["changed_since_preview"]:
        out.append("  CHANGED SINCE PREVIEW %s (declared %s, live %s)"
                   % (c["path"], c["declared_sha256"][:12], (c["live_sha256"] or "missing")[:12]))
    why = rec["review_manifest"].get("late_reasons") or {}
    for p in rec["gate_inputs_modified_after_preview"]:
        out.append("  GATE INPUT MODIFIED AFTER THE PREVIEW (not declared by it; STALE at birth): %s (%s)"
                   % (p, why.get(p, "differs from the seal's snapshot")))
    seal = rec["review_manifest"]["artifact"].get("seal") or {}
    if seal.get("mode") != preview.MODE_CREATE:
        out.append("  NOTE: seal mode %r (sealed %s): gate inputs the preview does not declare are bound as of SEALING, "
                   "not rendering (`pcbsys preview create` closes that window)" % (seal.get("mode"), seal.get("sealed_at")))
    if not rec.get("quote"):
        out.append("  NOTE: no --quote given; the reviewer's words are not in the record")
    sid, needs = stage_needs(rec["design"], rec["review"], rec)
    if sid:
        bad = [(p, s) for p, s in needs if s != "PASS"]
        if bad:
            out.append("NOTE: recording %s does NOT satisfy the gates %s still needs: %s. %s needs %s PASS as well; "
                       "a review never replaces a gate." % (rec["review"], sid, ", ".join("%s %s" % b for b in bad),
                                                            sid, ", ".join(p for p, _ in needs)))
        else:
            out.append("%s's other prerequisites %s are PASS now." % (sid, ", ".join(p for p, _ in needs)))
    if path is None:
        out.append("DRY RUN: nothing written; the record would evaluate %s%s"
                   % (ev["status"], (": " + ev["reason"]) if ev.get("reason") else ""))
    else:
        out.append("record %s" % to_rel(path))
        out.append("status now %s: %s" % (ev["status"], ev.get("reason") or ""))
    return out
