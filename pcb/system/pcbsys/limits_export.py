"""CAD -> PCB limits exporter (CONVENTIONS 7, SYSTEM_DESIGN 4).

The exporter is a framework: the CAD family named in `<design>/01_limits/pcb_side_inputs.json` (`cad_family`, its last
path component) selects an ADAPTER registered in `ADAPTERS`. An adapter turns the CAD side's published numbers (a
layout module's parameters, or a published contract read with limits_contract.load_contract) into the
`cad_constraints`, `frames`, `transforms` and `describes` sections of a limits document. The exporter then merges the
PCB-side authored sections from `pcb_side_inputs.json`, computes the identity, validates, and writes
`01_limits/<limits_id>.json` (immutable; identical re-export reuses the bytes and the first `exported_at`) and
`current.json` (atomic byte copy). The invocation is logged separately in `<design>/reports/<stamp>_limits_export.json`,
with a diff against the previous current.json.

One adapter ships with this release: `adapters/icefinder.py` (family `families/icefinder`, a published mechanical
contract with two boards; designs IceFinderPCB and IceFinderLightPCB). `pcb/docs/cad-pcb-round-trip.md` describes the
round trip and how to add an adapter for your own family. A limits document can also be written by hand and checked
with `pcbsys limits-validate`; `templates/limits.example.DemoBoard.json` is a complete one.

Adapter signature: `adapter(design=, psi=, overrides=, root=, family_rel=)` returns
`(cad_constraints, frames, transforms, describes, run_id, dep_paths, extra)` where `dep_paths` are repo-relative
files the limits depend on (hashed into `identity.modules`).
"""

import json
import math
import pathlib
import re
import subprocess
import sys
import time

from . import __version__
from . import identity as ident_mod
from . import limits_diff
from . import limits_validate
from .util import (SYS_REL, atomic_write_bytes, dumps_json, load_json, now_iso, repo_root,
                   sha256_bytes, sha256_file, stamp, to_rel, write_once)

EXPORTER_VERSION = "limits_export 0.3.0 (pcbsys %s)" % __version__     


class ExportError(RuntimeError):
    pass


def r4(v):
    v = round(float(v) + 0.0, 4)
    return 0.0 if v == 0 else v


def xy4(p):
    return [r4(p[0]), r4(p[1])]


# --------------------------------------------------------------------------- geometry

def chord_step_deg(radius, chord_tol):
    """Largest arc step whose sagitta <= chord_tol."""
    return math.degrees(2.0 * math.acos(1.0 - chord_tol / radius))


def arc_points(cx, cy, r, a0, a1, chord_tol, ccw=True):
    """Points from angle a0 to a1 (deg), both included, sagitta <= chord_tol."""
    span = (a1 - a0) % 360.0 if ccw else (a0 - a1) % 360.0
    n = max(1, int(math.ceil(span / chord_step_deg(r, chord_tol))))
    out = []
    for i in range(n + 1):
        a = math.radians(a0 + (span * i / n if ccw else -span * i / n))
        out.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return out


def _dedupe(pts):
    out = []
    for p in pts:
        q = xy4(p)
        if not out or q != out[-1]:
            out.append(q)
    if len(out) > 1 and out[0] == out[-1]:
        out.pop()
    return out


def disc_with_notches(R, notches, chord_tol):
    """CCW outline of a disc R (origin) minus notch discs (cx, cy, r) that cut its rim."""
    events = []
    for cx, cy, r in notches:
        d = math.hypot(cx, cy)
        if not (d - r < R < d + r):
            raise ExportError("notch at (%.3f, %.3f) r %.3f does not cut the rim R %.3f" % (cx, cy, r, R))
        # intersection angles on the big circle
        cosg = (R * R + d * d - r * r) / (2 * R * d)
        g = math.degrees(math.acos(max(-1.0, min(1.0, cosg))))
        th = math.degrees(math.atan2(cy, cx))
        events.append(((th - g) % 360.0, (th + g) % 360.0, (cx, cy, r)))
    events.sort()
    pts = []
    for i, (a_in, a_out, (cx, cy, r)) in enumerate(events):
        # notch arc: from rim point at a_in to rim point at a_out, going CLOCKWISE around the
        # notch centre (inward bite)
        p_in = (R * math.cos(math.radians(a_in)), R * math.sin(math.radians(a_in)))
        p_out = (R * math.cos(math.radians(a_out)), R * math.sin(math.radians(a_out)))
        b_in = math.degrees(math.atan2(p_in[1] - cy, p_in[0] - cx))
        b_out = math.degrees(math.atan2(p_out[1] - cy, p_out[0] - cx))
        pts += arc_points(cx, cy, r, b_in, b_out, chord_tol, ccw=False)
        nxt_in = events[(i + 1) % len(events)][0]
        rim = arc_points(0.0, 0.0, R, a_out, nxt_in, chord_tol, ccw=True)
        pts += rim[1:-1]
    return _dedupe(pts)


def annular_sector(r0, r1, a0, a1, chord_tol):
    outer = arc_points(0.0, 0.0, r1, a0, a1, chord_tol, ccw=True)
    inner = arc_points(0.0, 0.0, r0, a1, a0, chord_tol, ccw=False)
    return _dedupe(outer + inner)


def rect_ccw(x0, x1, y0, y1):
    x0, x1 = min(x0, x1), max(x0, x1)
    y0, y1 = min(y0, y1), max(y0, y1)
    return [xy4((x1, y0)), xy4((x1, y1)), xy4((x0, y1)), xy4((x0, y0))]


# CAD-limits adapters, chosen ONLY by the family named in `<design>/01_limits/pcb_side_inputs.json` `cad_family`
# (its last path component). Filled by `adapters.register_all` at the end of this module; add your own family there.
ADAPTERS = {}
# A registered design may only be exported from its registered family: re-pointing it is a code change, never a
# silent edit of pcb_side_inputs.json. Unregistered designs dispatch on their pcb_side_inputs family alone.
DESIGN_FAMILIES = {}


def family_name(family_rel):
    return pathlib.PurePosixPath(str(family_rel).replace("\\", "/")).name


# --------------------------------------------------------------------------- git

# core.longpaths: Windows paths > 260 chars (a deep sandbox or repo location) are read, not skipped with a warning.
# core.safecrlf=false: silences the harmless LF/CRLF notices, so ANY remaining stderr output is a real problem.
# core.fsmonitor=false: the worktree is scanned, never answered from a file-system monitor daemon's cache.
GIT_CONFIG = ("-c", "core.longpaths=true", "-c", "core.safecrlf=false", "-c", "core.fsmonitor=false")
_PORCELAIN = re.compile(r"^[ MTADRCU?!]{2} \S.*$")
_COMMIT = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")


def _git(root, *args):
    """git with a clean-output contract: exit 0 AND empty stderr, else ExportError. git reports unreadable paths
    ('Filename too long', permission denied) as warnings with exit 0 and simply leaves them out of its output,
    which would read as a clean tree."""
    out = subprocess.run(["git", "-C", str(root)] + list(GIT_CONFIG) + list(args), capture_output=True, text=True,
                         encoding="utf-8", errors="replace")
    if out.returncode != 0:
        raise ExportError("git %s failed (exit %s): %s" % (" ".join(args), out.returncode, out.stderr.strip()))
    if out.stderr.strip():
        raise ExportError("git %s wrote to stderr (treated as an error, the output may be incomplete): %s"
                          % (" ".join(args), out.stderr.strip()[:500]))
    return out.stdout


def git_identity(root, paths):
    """(HEAD commit, dirty) for the dependency paths. Index flags that make git status skip a file's worktree
    (skip-worktree 'S', set by `update-index --skip-worktree` and by sparse checkout; assume-unchanged = a
    lowercase tag in `ls-files -v`) would report a modified dependency as clean: any such flag on a dependency is
    an ExportError, never a clean tree (round-3 L1)."""
    probe = subprocess.run(["git", "-C", str(root)] + list(GIT_CONFIG) + ["rev-parse", "--verify", "-q", "HEAD"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    if probe.returncode != 0 and not probe.stderr.strip():
        raise ExportError("the repository at %s has no commit yet: a limits document records the commit of its CAD "
                          "sources (identity.family_git_commit). Make the first commit, then re-run the export. "
                          "(`pcbsys cad-roundtrip` needs no commit.)" % root)
    commit = _git(root, "rev-parse", "HEAD").strip()
    if not _COMMIT.match(commit):
        raise ExportError("git rev-parse HEAD returned %r, not a commit id" % commit[:80])
    flagged = [ln for ln in _git(root, "ls-files", "-v", "--", *paths).splitlines()
               if ln[:1] == "S" or ln[:1].islower()]
    if flagged:
        raise ExportError("git index flags hide worktree changes of dependencies (skip-worktree 'S' incl. sparse "
                          "checkout, assume-unchanged = lowercase tag): %s - clear them (git update-index "
                          "--no-skip-worktree / --no-assume-unchanged, or disable sparse checkout) so the dirty "
                          "state is real" % flagged[:5])
    status = _git(root, "status", "--porcelain", "--ignored=matching", "--", *paths)
    lines = [ln for ln in status.splitlines() if ln.strip()]
    bad = [ln for ln in lines if not _PORCELAIN.match(ln)]
    if bad:
        raise ExportError("git status --porcelain output not understood: %r" % bad[:3])
    return commit, bool(lines)


# --------------------------------------------------------------------------- export

def parse_overrides(pairs):
    out = {}
    for pair in pairs or []:
        if "=" not in pair:
            raise ExportError("override %r is not key=value" % pair)
        k, v = pair.split("=", 1)
        try:
            out[k] = json.loads(v)
        except ValueError:
            out[k] = v
    return out


def build_limits(design, overrides=None, root=None, exported_at=None, psi_path=None):
    """(limits document, extra): `extra` is whatever the adapter reports. `psi_path` replaces `<design>/01_limits/pcb_side_inputs.json` (tests only: the identity then hashes that
    file, so the result is never fresh against the design folder)."""
    root = pathlib.Path(root or repo_root())
    lim_dir = root / "pcb" / design / "01_limits"
    psi_path = pathlib.Path(psi_path) if psi_path else lim_dir / "pcb_side_inputs.json"
    if not psi_path.is_file():
        raise ExportError("missing %s (PCB-side authored inputs)" % psi_path)
    psi_bytes = psi_path.read_bytes()
    psi = json.loads(psi_bytes.decode("utf-8"))
    if psi.get("schema_id") != "echoes.pcb.pcb_side_inputs" or psi.get("design_id") != design:
        raise ExportError("pcb_side_inputs.json has wrong schema_id/design_id")
    ov = dict(psi.get("param_overrides") or {})
    ov.update(overrides or {})
    family_rel = psi.get("cad_family")
    if not isinstance(family_rel, str) or not family_rel.strip():
        raise ExportError("pcb_side_inputs.json cad_family missing")
    fam = family_name(family_rel)
    if design in DESIGN_FAMILIES and fam != DESIGN_FAMILIES[design]:
        raise ExportError("design %s is registered for CAD family %s, pcb_side_inputs.json names %s (%s)"
                          % (design, DESIGN_FAMILIES[design], fam, family_rel))
    if fam not in ADAPTERS:
        raise ExportError("no CAD-limits adapter for family %r (registered: %s); write the limits document by hand "
                          "and check it with `pcbsys limits-validate`, or register an adapter in "
                          "limits_export.ADAPTERS" % (fam, sorted(ADAPTERS)))

    cc, frames, transforms, describes, run_id, dep_paths, extra_out = ADAPTERS[fam](
        design=design, psi=psi, overrides=ov, root=root, family_rel=family_rel)
    before = {p: sha256_file(root / p) for p in dep_paths}
    modules = [{"path": p, "sha256": before[p]} for p in dep_paths]
    commit, dirty = git_identity(root, dep_paths)
    exporter_path = pathlib.Path(__file__).resolve()
    schema_file = root / SYS_REL / "schemas/limits.schema.json"

    doc = {
        "schema_id": "echoes.pcb.limits", "schema_version": "2.1.0", "artifact_kind": "generated",
        "design_id": design, "cad_family": family_rel,
        "identity": {
            "limits_id": "", "cad_run_id": run_id, "family_git_commit": commit,
            "family_tree_dirty": dirty, "param_overrides": ov,
            "param_overrides_sha256": "", "modules": modules, "modules_tree_sha256": "",
            "exporter": {"path": to_rel(exporter_path, root) if _under(exporter_path, root)
                         else SYS_REL + "/pcbsys/limits_export.py",
                         "sha256": sha256_file(exporter_path), "version": EXPORTER_VERSION},
            "schema_sha256": sha256_file(schema_file),
            "pcb_side_inputs_sha256": sha256_file(psi_path),
            "exported_at": exported_at or now_iso(), "source_snapshot": None,
            "input_id": "", "describes_sha256": "", "transforms_sha256": ""},
        "describes": describes, "frames": frames, "transforms": transforms,
        "cad_constraints": cc, "manufacturer_facts": psi["manufacturer_facts"],
        "pcb_choices": psi["pcb_choices"], "proposed_cad_changes": psi["proposed_cad_changes"],
    }
    doc["identity"].update(ident_mod.expected_identity(doc))
    after = {p: sha256_file(root / p) for p in dep_paths}
    if after != before or sha256_file(psi_path) != doc["identity"]["pcb_side_inputs_sha256"]:
        raise ExportError("CAD or PCB-side sources changed during the export; re-run")
    return doc, extra_out


def _under(p, root):
    try:
        pathlib.Path(p).resolve().relative_to(pathlib.Path(root).resolve())
        return True
    except ValueError:
        return False


def _semantic(doc):
    d = json.loads(json.dumps(doc))
    d["identity"].pop("exported_at", None)
    return d


def export(design, overrides=None, root=None, dry_run=False):
    """Returns a report dict. Raises ExportError on invalid output or identity conflicts."""
    root = pathlib.Path(root or repo_root())
    doc, extra = build_limits(design, overrides, root)
    lid = doc["identity"]["limits_id"]
    lim_dir = root / "pcb" / design / "01_limits"
    target = lim_dir / (lid + ".json")
    reused = False
    if target.is_file():
        old = load_json(target)
        if _semantic(old) != _semantic(doc):
            raise ExportError("%s exists with different semantic content (hard error)" % target.name)
        data, reused = target.read_bytes(), True
        doc = old
    else:
        data = dumps_json(doc)
    res = limits_validate.validate_doc(json.loads(data.decode("utf-8")), file_name=target.name,
                                       operational=True, root=root, sources=True)
    if not res.valid:
        raise ExportError("export failed validation: %s" % json.dumps(res.errors[:10]))
    cur = lim_dir / "current.json"
    prev = load_json(cur) if cur.is_file() else None
    diff = limits_diff.diff(prev, doc) if prev is not None else None
    report = {"kind": "limits_export", "design": design, "invoked_at": now_iso(),
              "exporter": EXPORTER_VERSION, "limits_id": lid, "cad_run_id": doc["identity"]["cad_run_id"],
              "file": to_rel(target, root), "sha256": sha256_bytes(data), "reused_existing": reused,
              "exported_at": doc["identity"]["exported_at"],
              "previous_limits_id": prev["identity"]["limits_id"] if prev else None,
              "diff_summary": limits_diff.summary(diff) if diff else None,
              "validation": res.to_dict(), "dry_run": dry_run,
              "family": family_name(doc["cad_family"]), "fit_status": res.fit_status}
    if isinstance(extra, dict) and "contract_source_check" in extra:
        report["contract"] = extra                 # version / status / sha256, plan, unresolved, source check
    if dry_run:
        return report
    write_once(target, data)
    atomic_write_bytes(cur, data)
    rep_dir = root / "pcb" / design / "reports"
    st = stamp()
    while (rep_dir / ("%s_limits_export.json" % st)).exists() or (rep_dir / ("%s_limits_diff.json" % st)).exists():
        time.sleep(1.0)                            # two exports in one second: never collide on an immutable report
        st = stamp()
    if diff is not None and diff["changed"]:
        dpath = rep_dir / ("%s_limits_diff.json" % st)
        write_once(dpath, dumps_json(diff))
        report["diff_file"] = to_rel(dpath, root)
    rpath = rep_dir / ("%s_limits_export.json" % st)
    write_once(rpath, dumps_json(report))
    report["report_file"] = to_rel(rpath, root)
    return report


from . import adapters as _adapters                      # noqa: E402  (after ExportError / family_name exist)

_adapters.register_all(ADAPTERS, DESIGN_FAMILIES)
