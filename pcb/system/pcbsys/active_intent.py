"""The design's ACTIVE intent (target revision + the exact spec, change manifest and requirement files) and the BUILT
revision read from the build artifacts themselves.

`<D>/00_intent/active.json` (schema echoes.pcb.active_intent/1) names explicitly what the design is being built toward:

    {"schema": "echoes.pcb.active_intent/1", "target_revision": "r8.0",
     "spec": "00_intent/circuit_spec_r8.md", "manifest": "00_intent/change_manifest_r8_0.json",
     "requirements": ["00_intent/r8/architecture.md", "00_intent/r8/considerations.md"]}

Paths are design-relative, inside the design. The spec's first `Revision rX.Y` line and the manifest's `revision` must
both equal `target_revision`. Absent / unreadable / inconsistent -> ActiveIntentError (P0: fail loudly, never a silent
guess). A design WITHOUT active.json declares no target (load -> None); only there the runner keeps its legacy
"newest circuit_spec_r*.md by filename" rule. This replaces that rule wherever active.json exists: a newer-numbered
draft file can no longer become the current spec by its name.

Every bound file is a gate input (gates.RESOLVERS["active_intent"]), so editing a requirement file (e.g. the nested
00_intent/r8/architecture.md, which the `00_intent/*.md` glob never saw) stales the dependent gate evidence.

The BUILT revision never comes from active.json or from any dashboard text: it is the root schematic's title-block
`(rev "...")` and 02_circuit/build/build_info.json "spec" "(intent rX.Y)". Two different values -> None (inconsistent).
Stdlib only (the runner and the report import this module from either venv).
"""

import json
import pathlib
import re

SCHEMA = "echoes.pcb.active_intent/1"
FILE = "00_intent/active.json"
REV_RE = re.compile(r"^r\d+(?:\.\d+)*$")
SPEC_REV_RE = re.compile(r"^Revision (r\d+(?:\.\d+)*)\b", re.M)
TITLE_REV_RE = re.compile(r'\(rev\s+"([^"]*)"\)')
BUILD_INFO_REV_RE = re.compile(r"\bintent (r\d+(?:\.\d+)*)\b")


class ActiveIntentError(ValueError):
    """active.json exists but is not a consistent, complete declaration."""


def _rel(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ActiveIntentError("%s: %s must be a design-relative path" % (FILE, field))
    rel = value.replace("\\", "/").strip()
    parts = rel.split("/")
    if rel.startswith("/") or ":" in rel or ".." in parts or "" in parts:
        raise ActiveIntentError("%s: %s must stay inside the design, not %r" % (FILE, field, value))
    return rel


def spec_revision_of(text):
    """The first `Revision rX.Y` line of a spec, else the H1's trailing rX.Y; None when neither."""
    m = SPEC_REV_RE.search(text) or re.search(r"\A#[^\n]*?\b(r\d+(?:\.\d+)+)\s*$", text, re.M)
    return m.group(1) if m else None


def load(ddir):
    """None when the design has no 00_intent/active.json; else the checked declaration with `files` (every bound
    design-relative path, active.json first). Raises ActiveIntentError on anything inconsistent or missing."""
    d = pathlib.Path(ddir)
    p = d / FILE
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise ActiveIntentError("%s unreadable: %s" % (FILE, exc)) from exc
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        raise ActiveIntentError("%s: schema must be %s" % (FILE, SCHEMA))
    target = doc.get("target_revision")
    if not isinstance(target, str) or not REV_RE.match(target):
        raise ActiveIntentError("%s: target_revision must look like r8.0, not %r" % (FILE, target))
    spec, manifest = _rel(doc.get("spec"), "spec"), _rel(doc.get("manifest"), "manifest")
    reqs = doc.get("requirements")
    if not isinstance(reqs, list) or not reqs:
        raise ActiveIntentError("%s: requirements must be a non-empty list of files" % FILE)
    reqs = [_rel(r, "requirements[%d]" % i) for i, r in enumerate(reqs)]
    files = [FILE, spec, manifest] + [r for r in reqs if r not in (spec, manifest)]
    missing = [f for f in files if not (d / f).is_file()]
    if missing:
        raise ActiveIntentError("%s names missing files: %s" % (FILE, missing))
    srev = spec_revision_of((d / spec).read_text(encoding="utf-8"))
    if srev != target:
        raise ActiveIntentError("%s: target_revision %s but %s says Revision %s" % (FILE, target, spec, srev))
    try:
        mrev = json.loads((d / manifest).read_text(encoding="utf-8")).get("revision")
    except (OSError, UnicodeError, ValueError, AttributeError) as exc:
        raise ActiveIntentError("%s unreadable: %s" % (manifest, exc)) from exc
    if mrev != target:
        raise ActiveIntentError("%s: target_revision %s but %s has revision %r" % (FILE, target, manifest, mrev))
    return {"target_revision": target, "spec": spec, "manifest": manifest, "requirements": reqs, "files": files,
            "source": FILE}


def gate_inputs(design, root):
    """gates resolver: repo-relative paths of every file active.json binds ([] without active.json)."""
    ddir = pathlib.Path(root) / "pcb" / design
    act = load(ddir)
    return [] if act is None else ["pcb/%s/%s" % (design, f) for f in act["files"]]


def built_revision(ddir):
    """(revision | None, how it was read) from the build artifacts' own bindings, never from the target."""
    d = pathlib.Path(ddir)
    found = []
    try:
        from . import sch_tree
        sch = sch_tree.root_schematic(d.name, d.parent.parent)
        m = TITLE_REV_RE.search(sch.read_text(encoding="utf-8"))
        if m and m.group(1).strip():
            found.append((m.group(1).strip(), "%s title rev" % sch.relative_to(d).as_posix()))
    except (ImportError, OSError, UnicodeError, ValueError, RuntimeError) as exc:
        if not isinstance(exc, ImportError) and "0 schematic roots" not in str(exc):
            found.append((None, "root schematic: %s" % exc))
    bi = d / "02_circuit" / "build" / "build_info.json"
    if bi.is_file():
        try:
            spec = json.loads(bi.read_text(encoding="utf-8")).get("spec")
        except (OSError, UnicodeError, ValueError, AttributeError):
            spec = None
        m = BUILD_INFO_REV_RE.search(spec) if isinstance(spec, str) else None
        if m:
            found.append((m.group(1), "02_circuit/build/build_info.json spec"))
    revs = {r for r, _ in found}
    if not found:
        return None, "no built artifact carries a revision"
    if None in revs or len(revs) != 1:
        return None, "inconsistent: " + "; ".join("%s = %s" % (w, r) for r, w in found)
    return found[0][0], " + ".join(w for _, w in found)


def revision_state(ddir):
    """{target, target_source, built, built_source, same, error} for status lines and the dashboard header."""
    out = {"target": None, "target_source": None, "error": None}
    try:
        act = load(ddir)
        if act:
            out["target"], out["target_source"] = act["target_revision"], "%s -> %s" % (FILE, act["spec"])
    except ActiveIntentError as exc:
        out["error"] = str(exc)
    out["built"], out["built_source"] = built_revision(ddir)
    out["same"] = None if out["target"] is None else out["built"] == out["target"]
    return out
