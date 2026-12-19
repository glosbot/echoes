"""Preview seals: `python -m pcbsys preview create --design D --name <stamp>_<review> -- <render command>` (renders
AND seals in one step, round 4), `python -m pcbsys preview seal <folder> --design D --after-creation` (a folder
rendered elsewhere) and `python -m pcbsys preview verify <folder> --design D` (CONVENTIONS 4, SYSTEM_DESIGN 7).

Round 4 (atk_rv: a gate input edited between rendering the preview and sealing it was snapshotted at its NEW
content, so the review bound it as "seen"): `preview create` takes the gate-input snapshot (and a snapshot of every
design file) BEFORE it runs the render command into a fresh temp folder, re-takes both under the design lock after
rendering and refuses when anything moved; only then is the folder published to reports/previews/<name> and sealed
with the pre-render snapshot. There is no window between what the preview was rendered from and what the seal
binds. The seal records `mode: "create"` and the render command / exit code / output hashes. The old two-step path
(render, then `preview seal`) keeps that window, so `preview seal` writes a NEW seal only with `--after-creation`
and records `mode: "seal_after_creation"`; `review record` prints that mode. Seals written before round 4 (no
`mode`, e.g. previews/20250923_rg_schematic_r6_3) stay valid unchanged.

A preview folder's own hashes.json can be rewritten together with the content it lists, so it proves nothing
about what the reviewer saw. The preview is therefore SEALED once, at creation, in a gate-style record outside
the folder:
  reports/seals/<stamp>_seal_<folder>.json   write-once; `files` = sha256 + bytes of EVERY file in the folder
                                             (hashes.json included), `seal_id` = sha256 of {preview, files}
  run_state.json `previews[<folder rel>]`    the index: record path + the record's own sha256 + seal_id
Sealing verifies the folder against its hashes.json (every listed file present and equal, nothing unlisted),
never writes inside the folder, and refuses a folder that already has a seal unless the folder is byte-identical
to it (then it is a no-op): a changed preview is a new preview folder, never a re-seal. `review record` requires
the seal and compares the folder with the SEAL, file by file (pcbsys.review); the seal record is bound into the
review, so a later change to it makes the review STALE, and an index/record mismatch refuses the review.
Round-2 RV1 (the seal could be bypassed by dropping its index entry and moving the record into a subfolder):
  - every seal record that names the folder counts: any file under reports/seals/ (recursively, any file name)
    and, round 3 (the record was moved to reports/), any *.json ANYWHERE in the design folder whose kind is
    preview_seal; a record without an index entry, or a second record, refuses sealing and reviewing;
  - a seal is written only when the preview is fresh: hashes.json `generated` (ISO with offset) is required, no
    file in the folder may be newer than it (+ SLACK_S), and it may be at most SEAL_MAX_AGE_S old. The same
    consistency is re-checked on the record at review time (sealed_at vs hashes_json.generated vs
    latest_file_mtime), so an old preview edited and re-hashed cannot be sealed as new.
  - RESIDUAL (stated, not closable by a local tool): a seal record DELETED, or moved out of the design folder,
    together with its run_state entry leaves no trace pcbsys can find; the folder then reads as never sealed and
    a fresh-looking re-hashed folder can be sealed again. What the reviewer saw is anchored only by the seal_id /
    sealed_at shown with the preview (the review record prints both) and by git history of reports/seals/.
Round-3 RV2 (undeclared gate inputs were judged by file mtime; `shutil.copy2` of older content kept the old mtime):
  the seal also SNAPSHOTS the content of every gate input of every gate spec at seal time (`gate_inputs`:
  {path: sha256}); `review record` compares undeclared gate inputs with that snapshot BY CONTENT (no mtimes). A
  declared source (evidence/inputs_identity.json) that already differs from its declared hash refuses the seal.
Native copies: `preview create --native <project dir>` makes pcbsys itself copy the working KiCad project
into {out}/native/ as a SELF-CONTAINED project (pcbsys.native: used non-stock symbols / footprints / 3D models bundled
under native/lib/, lib tables with ${KIPRJMOD}/lib/... URIs only, static self-containment check + headless ERC of a
scratch copy with zero library issues), inside the same before/after snapshot window as the render; the bundled
sources are appended to evidence/inputs_identity.json and listed in evidence/native_bundle.json. Opening a sealed
native copy in the KiCad GUI rewrites it (.kicad_pro,.kicad_prl, *-backups/) and breaks the seal, so the owner opens a
disposable copy: `preview checkout <preview> --design D` copies native/ to pcb/<D>/review_copies/<preview>/
(gitignored, never a design file). KiCad per-user files are never design files (design_files skips them).
RESIDUAL (stated, not closable without file-system journaling): the before/after snapshots compare CONTENT, so a gate
input or design file edited and then restored byte-for-byte while the render runs yields equal snapshots and the
preview may show content neither snapshot holds. Anchors: the render's own inputs_identity hashes (taken when it read
the sources) and the review itself.
"""

import datetime
import os
import pathlib
import re
import shutil
import socket
import subprocess
import tempfile
import time

from . import __version__
from . import run_state as rs
from .util import (check_relpath, dumps_json, load_json, now_iso, pcb_root, repo_root, sha256_bytes,
                   sha256_canonical, sha256_file, stamp, to_rel, write_once)

SEALS = "reports/seals"
SEAL_MAX_AGE_S = 2 * 3600      # seal when the preview is created: at most this long after hashes.json `generated`
SLACK_S = 2.0                  # whole-second ISO stamps vs float file mtimes
RENDER_TIMEOUT_S = 1800
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,120}$")
MODE_CREATE, MODE_AFTER = "create", "seal_after_creation"
DESIGN_TREE_SKIP = ("reports", "run_state.json", "run_state.lock", "review_copies")
NATIVE_EVIDENCE = ("evidence/native_bundle.json", "evidence/native_erc.json")


class SealError(RuntimeError):
    pass


def preview_folder(design, artifact):
    """The resolved preview folder (must lie strictly inside <design>/reports/previews/)."""
    folder = pathlib.Path(artifact).resolve()
    previews = (pcb_root() / design / "reports" / "previews").resolve()
    try:
        folder.relative_to(previews)
    except ValueError:
        raise SealError("artifact %s is not inside %s" % (folder, previews))
    if folder == previews or not folder.is_dir():
        raise SealError("artifact %s is not a preview folder" % folder)
    return folder


def folder_files(folder):
    """{relpath: {"sha256", "bytes"}} for every file in the folder (hashes.json included)."""
    folder = pathlib.Path(folder)
    return {p.relative_to(folder).as_posix(): {"sha256": sha256_file(p), "bytes": p.stat().st_size}
            for p in sorted(folder.rglob("*"), key=lambda q: q.relative_to(folder).as_posix()) if p.is_file()}


def verify_hashes(design, artifact):
    """The folder verified against its own hashes.json. Returns (folder, hashes doc, rows [{path, sha256}])."""
    return _verify_folder(preview_folder(design, artifact))


def _verify_folder(folder):
    hp = folder / "hashes.json"
    if not hp.is_file():
        raise SealError("%s has no hashes.json" % folder)
    try:
        doc = load_json(hp)
    except ValueError as exc:
        raise SealError("hashes.json is not JSON: %s" % exc)
    if doc.get("algorithm", "sha256") != "sha256" or not isinstance(doc.get("files"), dict) or not doc["files"]:
        raise SealError("hashes.json must hold a non-empty sha256 `files` map")
    probs, rows = [], []
    for rel, ent in sorted(doc["files"].items()):
        err = check_relpath(rel)
        if err or rel == "hashes.json":
            probs.append("listed path %r: %s" % (rel, err or "hashes.json lists itself"))
            continue
        p = folder / rel
        if not p.is_file():
            probs.append("missing %s" % rel)
            continue
        sha = sha256_file(p)
        if sha != (ent or {}).get("sha256"):
            probs.append("altered %s" % rel)
        elif ent.get("bytes") is not None and p.stat().st_size != ent["bytes"]:
            probs.append("size differs %s" % rel)
        rows.append({"path": to_rel(p), "sha256": ent.get("sha256")})
    listed = set(doc["files"]) | {"hashes.json"}
    extra = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*")
                   if p.is_file() and p.relative_to(folder).as_posix() not in listed)
    if extra:
        probs.append("unlisted files (added after hashing?): %s" % extra[:10])
    if probs:
        raise SealError("preview %s does not match its hashes.json: %s" % (to_rel(folder), probs[:10]))
    rows.append({"path": to_rel(hp), "sha256": sha256_file(hp)})
    return folder, doc, rows


SEAL_KIND = b'"preview_seal"'


def _seal_records(design, folder_rel):
    """Every seal record for the folder: any file under reports/seals/ (recursive, any name; a file there that is
    not a JSON object refuses, never skipped) and any *.json elsewhere in the design folder whose kind is
    preview_seal (round 3: a record moved to reports/ is still found; one that carries the kind but does not parse
    refuses)."""
    base = pcb_root() / design
    seals = base / SEALS
    want = os.path.normcase(folder_rel)
    out = []
    for p in sorted(q for q in seals.rglob("*") if q.is_file()) if seals.is_dir() else []:
        try:
            doc = load_json(p)
        except ValueError:
            raise SealError("seal record %s is not JSON" % to_rel(p))
        if not isinstance(doc, dict):
            raise SealError("seal record %s is not a JSON object" % to_rel(p))
        if isinstance(doc.get("preview"), str) and os.path.normcase(doc["preview"]) == want:
            out.append(p)
    for p in sorted(base.rglob("*.json")) if base.is_dir() else []:
        try:
            if not p.is_file() or seals in p.parents:
                continue
            data = p.read_bytes()
        except OSError as exc:
            raise SealError("cannot read %s while looking for seal records: %s" % (to_rel(p), exc))
        if SEAL_KIND not in data:
            continue
        try:
            doc = load_json(p)
        except ValueError:
            raise SealError("%s mentions preview_seal but is not JSON (a damaged or hidden seal record?)" % to_rel(p))
        if isinstance(doc, dict) and doc.get("kind") == "preview_seal" and isinstance(doc.get("preview"), str) \
                and os.path.normcase(doc["preview"]) == want:
            out.append(p)
    return out


def _epoch(iso, what):
    try:
        d = datetime.datetime.fromisoformat(str(iso))
        if d.tzinfo is None:
            raise ValueError("no UTC offset")
        return d.timestamp()
    except ValueError as exc:
        raise SealError("%s %r is not an ISO time with offset (%s)" % (what, iso, exc))


def fresh_problems(generated, latest_mtime, sealed):
    """A seal belongs to the preview's creation: nothing newer than hashes.json `generated`, sealed within
    SEAL_MAX_AGE_S of it (and not before it)."""
    probs = []
    if latest_mtime > generated + SLACK_S:
        probs.append("a file was modified %.0f s after hashes.json was generated (edited after hashing?)"
                     % (latest_mtime - generated))
    if sealed < generated - SLACK_S:
        probs.append("sealed before hashes.json was generated")
    if sealed - generated > SEAL_MAX_AGE_S:
        probs.append("sealed %.1f h after hashes.json was generated (a preview is sealed when it is created, within "
                     "%.0f h)" % ((sealed - generated) / 3600.0, SEAL_MAX_AGE_S / 3600.0))
    return probs


def find(design, folder, st=None):
    """(record path, record) of the folder's seal, integrity-checked against the run_state index, or (None, None)
    when the folder was never sealed. Raises SealError on any inconsistency (never a silent pass)."""
    folder_rel = to_rel(folder)
    st = st if st is not None else rs.load(design)
    ent = ((st or {}).get("previews") or {}).get(folder_rel)
    on_disk = _seal_records(design, folder_rel)
    if not ent:
        if on_disk:
            raise SealError("seal record(s) %s exist for %s but run_state.json has no index entry"
                            % ([to_rel(p) for p in on_disk], folder_rel))
        return None, None
    rp = repo_root() / ent.get("record", "")
    if not ent.get("record") or not rp.is_file():
        raise SealError("INTEGRITY: indexed seal record %s is missing" % ent.get("record"))
    data = rp.read_bytes()
    if sha256_bytes(data) != ent.get("record_sha256"):
        raise SealError("INTEGRITY: seal record %s differs from its indexed sha256" % ent["record"])
    rec = load_json(rp)
    if rec.get("preview") != folder_rel or rec.get("seal_id") != sha256_canonical(
            {"preview": rec.get("preview"), "files": rec.get("files")}) or rec.get("seal_id") != ent.get("seal_id"):
        raise SealError("INTEGRITY: seal record %s is not self-consistent" % ent["record"])
    others = [to_rel(p) for p in on_disk if to_rel(p) != ent["record"]]
    if others:
        raise SealError("more than one seal record for %s: %s and %s" % (folder_rel, ent["record"], others))
    hj = rec.get("hashes_json") or {}
    probs = fresh_problems(_epoch(hj.get("generated"), "seal hashes_json.generated"),
                           _epoch(rec.get("latest_file_mtime"), "seal latest_file_mtime"),
                           _epoch(rec.get("sealed_at"), "seal sealed_at"))
    if probs:
        raise SealError("INTEGRITY: seal record %s was not written when the preview was created: %s"
                        % (ent["record"], probs))
    return ent["record"], rec


def compare(folder, rec):
    """Differences between the folder now and its seal (empty = identical)."""
    now = folder_files(folder)
    sealed = rec.get("files") or {}
    probs = ["missing %s" % p for p in sorted(set(sealed) - set(now))]
    probs += ["added %s" % p for p in sorted(set(now) - set(sealed))]
    probs += ["altered %s" % p for p in sorted(set(now) & set(sealed)) if now[p] != sealed[p]]
    return probs


def check(design, artifact):
    """For `review record` and `preview verify`: (folder, record path, record) when the folder equals its seal.
    Raises SealError: not sealed, integrity problem, or the folder differs from the seal."""
    folder = preview_folder(design, artifact)
    rel, rec = find(design, folder)
    if rec is None:
        raise SealError("preview %s has no seal: run `python -m pcbsys preview seal <folder> --design %s` when the "
                        "preview is created (a review binds the sealed bytes, never the folder's own hashes.json)"
                        % (to_rel(folder), design))
    probs = compare(folder, rec)
    if probs:
        raise SealError("preview %s differs from its seal %s (sealed %s): %s"
                        % (to_rel(folder), rel, rec.get("sealed_at"), probs[:10]))
    return folder, rel, rec


def design_files(design):
    """{repo-relative path: sha256} of every design file: pcb/<design>/ except reports/, run_state.json,
    run_state.lock/, review_copies/, bytecode caches and KiCad GUI per-user files (.kicad_prl, *-backups/,
    fp-info-cache, *.lck, _autosave-*). Taken with every seal and review (round 4): a file that already existed
    with this content is not "new" when a later pcbsys starts reading it (a checker change never reopens a review of
    an unchanged design)."""
    from .native import per_user
    base = pcb_root() / design
    out = {}
    for p in sorted(base.rglob("*")) if base.is_dir() else []:
        rel = p.relative_to(base)
        if rel.parts[0] in DESIGN_TREE_SKIP or "__pycache__" in rel.parts or not p.is_file() or per_user(rel.parts):
            continue
        out[to_rel(p)] = sha256_file(p)
    return out


def gate_input_snapshot(design, st=None):
    """{"gates": [ids], "files": {path: sha256}}: the content of every input of every gate spec now (built-in +
    gates.json). `review record` compares the gate inputs a preview does not declare with it by content."""
    from . import gates
    try:
        sp = gates.specs(design)
    except gates.GateSpecError as exc:
        raise SealError("gate specs unreadable, the gate inputs cannot be snapshotted: %s" % exc)
    files = {}
    for gid in sorted(sp):
        man, _ = gates.build_manifest(design, gid, sp[gid], st)
        for r in man["inputs"]:
            files[r["path"]] = r["sha256"]
    return {"taken_at": now_iso(), "gates": sorted(sp), "files": dict(sorted(files.items()))}


def declared_source_changes(folder):
    """Sources the preview declares (evidence/inputs_identity.json) whose live content already differs from the
    declared sha256: [path]. Absent / unreadable declarations are left to `review record` (it requires them)."""
    p = pathlib.Path(folder) / "evidence" / "inputs_identity.json"
    try:
        doc = load_json(p) if p.is_file() else None
    except ValueError:
        return []
    out = []
    for f in (doc.get("files") if isinstance(doc, dict) and isinstance(doc.get("files"), list) else []):
        rel = f.get("path") if isinstance(f, dict) else None
        if not isinstance(rel, str) or check_relpath(rel):
            continue
        q = repo_root() / rel
        if not q.is_file() or sha256_file(q) != f.get("sha256"):
            out.append(rel)
    return out


def _write_seal(design, folder, hdoc, st, snap, tree, mode, render=None):
    """Write the seal record for `folder` (write-once) and index it. Caller holds the design lock and has checked
    that the folder has no seal. Refuses a stale preview (fresh_problems) or one whose declared sources changed."""
    folder_rel = to_rel(folder)
    files = folder_files(folder)
    mt = max(os.stat(folder / p).st_mtime for p in files)
    probs = fresh_problems(_epoch(hdoc.get("generated"), "hashes.json `generated`"), mt, time.time())
    probs += ["declared source %s changed after the preview was generated (regenerate the preview)" % p
              for p in declared_source_changes(folder)]
    if probs:
        raise SealError("preview %s cannot be sealed: %s - seal a preview when it is created; a changed preview "
                        "is a NEW preview folder" % (folder_rel, probs))
    rec = {"kind": "preview_seal", "design": design, "preview": folder_rel, "pcbsys": __version__, "mode": mode,
           "files": files, "file_count": len(files),
           "seal_id": sha256_canonical({"preview": folder_rel, "files": files}),
           "hashes_json": {"sha256": files["hashes.json"]["sha256"], "generated": hdoc.get("generated"),
                           "verified": "every listed file equal, nothing unlisted"},
           "latest_file_mtime": datetime.datetime.fromtimestamp(mt).astimezone().replace(microsecond=0).isoformat(),
           "sealed_at": now_iso(),
           "gate_inputs": snap,
           "design_files": {"taken_at": snap.get("taken_at"), "files": tree},
           "sealed_by": {"tool": "pcbsys preview %s" % ("create" if mode == MODE_CREATE else "seal"),
                         "host": socket.gethostname(), "pid": os.getpid()}}
    if render is not None:
        rec["render"] = render
    sdir = pcb_root() / design / SEALS
    path = sdir / ("%s_seal_%s.json" % (stamp(), folder.name))
    while path.exists():
        time.sleep(1.0)
        path = sdir / ("%s_seal_%s.json" % (stamp(), folder.name))
    data = dumps_json(rec)
    write_once(path, data)
    st.setdefault("previews", {})[folder_rel] = {"record": to_rel(path), "record_sha256": sha256_bytes(data),
                                                 "seal_id": rec["seal_id"], "sealed_at": rec["sealed_at"]}
    rs.save(design, st)
    return rec, path


def seal(design, artifact, after_creation=False):
    """Seal a preview folder rendered elsewhere. Returns (record, record path, created). An identical, already
    sealed folder is a no-op. Refuses (SealError) a folder that does not match its hashes.json, that already has a
    seal it no longer equals, or whose declared sources already changed, and a NEW seal without `after_creation`
    (`preview create` is the window-free path). The record snapshots every gate input's content at SEALING time."""
    folder, hdoc, _ = verify_hashes(design, artifact)
    folder_rel = to_rel(folder)
    with rs.DesignLock(design, agent="pcbsys preview seal"):
        st = rs.load(design, create=True)
        rel, old = find(design, folder, st)
        if old is not None:
            probs = compare(folder, old)
            if probs:
                raise SealError("preview %s is already sealed (%s, %s) and no longer equals the seal: %s - a changed "
                                "preview is a NEW preview folder, never a re-seal" % (folder_rel, rel, old.get("sealed_at"),
                                                                                    probs[:10]))
            return old, repo_root() / rel, False
        if not after_creation:
            raise SealError("preview %s is not sealed. Make previews with `pcbsys preview create --design %s --name "
                            "<stamp>_<review> -- <render command>` (renders and seals in one step: nothing can change "
                            "between rendering and sealing). To seal a folder rendered elsewhere pass --after-creation: "
                            "that seal binds undeclared gate inputs as of SEALING, not rendering, and says so"
                            % (folder_rel, design))
        rec, path = _write_seal(design, folder, hdoc, st, gate_input_snapshot(design, st), design_files(design),
                                MODE_AFTER)
        return rec, path, True


def _identity_problems(folder, t0):
    """A rendered preview must declare its sources (review record requires them): evidence/inputs_identity.json with
    a non-empty `files` list and a `generated` time inside the render."""
    p = folder / "evidence" / "inputs_identity.json"
    if not p.is_file():
        return ["the render wrote no evidence/inputs_identity.json (a review binds what the preview was built "
                "from, so the preview must declare it)"]
    try:
        doc = load_json(p)
    except ValueError as exc:
        return ["inputs_identity.json is not JSON: %s" % exc]
    probs = []
    if not (isinstance(doc, dict) and isinstance(doc.get("files"), list) and doc["files"]):
        probs.append("inputs_identity.json must list the preview's sources in a non-empty `files`")
    try:
        g = _epoch(doc.get("generated") if isinstance(doc, dict) else None, "inputs_identity.json `generated`")
        if not t0 - SLACK_S <= g <= time.time() + SLACK_S:
            probs.append("inputs_identity.json `generated` %s is not inside this render" % doc.get("generated"))
    except SealError as exc:
        probs.append(str(exc))
    return probs


def _moved(before, after):
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))


def _add_native(design, out, native_rel):
    """pcbsys's own native copy (pcbsys.native) of the working project into out/native + evidence; appends the
    bundled sources to evidence/inputs_identity.json (a source the render declared with another sha256 refuses)."""
    from . import native as nat
    import json as _json
    if (out / "hashes.json").exists():
        raise SealError("with --native pcbsys writes hashes.json after bundling; the render must not write one")
    for rel in NATIVE_EVIDENCE:
        if (out / rel).exists():
            raise SealError("the render wrote %s, which --native reserves for pcbsys" % rel)
    try:
        bundle = nat.bundle(design, native_rel, out / "native")
        stat = nat.problems(out / "native", bundle["stock"])
        if stat:
            raise nat.NativeError("native copy is not self-contained: %s" % stat[:10])
        (out / "evidence").mkdir(exist_ok=True)
        ercs = nat.erc(out / "native", out / NATIVE_EVIDENCE[1])
    except (nat.NativeError, OSError, ValueError) as exc:
        raise SealError("--native %s refused, nothing published: %s" % (native_rel, exc))
    except Exception as exc:                      # noqa: BLE001 - ToolMissing / TreeError etc.: refuse, never pass
        raise SealError("--native %s refused, nothing published: %s: %s" % (native_rel, type(exc).__name__, exc))
    if ercs["library_issues"]:
        raise SealError("--native %s refused: headless ERC of the native copy shows library issues: %s"
                        % (native_rel, ercs["library_issues"][:5]))
    bundle.update(erc=ercs, static_check="self-contained (pcbsys.native.problems: 0)", bundled_at=now_iso())
    (out / NATIVE_EVIDENCE[0]).write_bytes(dumps_json(bundle))
    ip = out / "evidence" / "inputs_identity.json"
    if ip.is_file():
        try:
            doc = load_json(ip)
        except ValueError:
            return bundle                          # _identity_problems refuses it
        if isinstance(doc, dict) and isinstance(doc.get("files"), list):
            have = {f.get("path"): f.get("sha256") for f in doc["files"] if isinstance(f, dict)}
            for f in bundle["files"]:
                src = f["source"]
                if not src or check_relpath(src) or not f["source_sha256"] or not (repo_root() / src).is_file():
                    continue
                if src in have:
                    if have[src] != f["source_sha256"]:
                        raise SealError("--native: %s was declared by the render with another sha256 than the bundled "
                                        "copy (changed during the render); nothing published" % src)
                    continue
                have[src] = f["source_sha256"]
                doc["files"].append({"path": src, "sha256": f["source_sha256"],
                                     "declared_by": "pcbsys preview create --native (native/%s)" % f["path"]})
            ip.write_bytes((_json.dumps(doc, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
    return bundle


def create(design, name, command, timeout=RENDER_TIMEOUT_S, native=None):
    """Render a preview and seal it with no window (round 4). Returns (record, record path, folder).
      1. snapshot every gate input and every design file (before);
      2. run `command` (argv; `{out}` is replaced by, and env PCBSYS_PREVIEW_OUT holds, a fresh empty temp folder
         named <name>; cwd = its parent) - it writes the preview there, incl. evidence/inputs_identity.json;
         with `native` (a design-relative KiCad project folder, e.g. 02_circuit) pcbsys then bundles that project
         into <out>/native as a self-contained copy (_add_native, pcbsys.native);
      3. the render must exit 0, declare its sources (generated during the render, none changed since) and match its
         hashes.json if it wrote one (else pcbsys writes it);
      4. under the design lock: re-snapshot; anything moved since (1) refuses (nothing published); then copy the
         folder to reports/previews/<name> (must not exist, no seal may name it) and write the seal with the (1)
         snapshot, mode "create".
    Refusals raise SealError and publish nothing."""
    if not NAME.match(name or "") or name in (".", ".."):
        raise SealError("preview name %r: use <stamp>_<review> (letters, digits, _ . -)" % name)
    if not command:
        raise SealError("no render command (pcbsys preview create --design D --name N -- <command> ...)")
    dest = pcb_root() / design / "reports" / "previews" / name
    if dest.exists():
        raise SealError("%s already exists: a new preview is a new folder name" % to_rel(dest))
    snap0 = gate_input_snapshot(design, rs.load(design))
    tree0 = design_files(design)
    t0, started = time.time(), now_iso()
    tmp = tempfile.mkdtemp(prefix="pcbsys_preview_")
    try:
        out = pathlib.Path(tmp) / name
        out.mkdir()
        argv = [str(c).replace("{out}", str(out)) for c in command]
        env = dict(os.environ, PCBSYS_PREVIEW_OUT=str(out), PCBSYS_PREVIEW_DESIGN=design)
        try:
            proc = subprocess.run(argv, cwd=tmp, env=env, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise SealError("render command exceeded %d s; nothing published" % timeout)
        except OSError as exc:
            raise SealError("render command could not start: %s" % exc)
        render = {"command": [str(c) for c in command], "exit_code": proc.returncode, "started_at": started,
                  "finished_at": now_iso(), "stdout_sha256": sha256_bytes(proc.stdout),
                  "stderr_sha256": sha256_bytes(proc.stderr),
                  "stdout_tail": proc.stdout.decode("utf-8", "replace")[-2000:],
                  "stderr_tail": proc.stderr.decode("utf-8", "replace")[-2000:]}
        if proc.returncode != 0:
            raise SealError("render command exit %s; nothing published: %s" % (proc.returncode,
                                                                              render["stderr_tail"][-400:]))
        if not any(p.is_file() for p in out.rglob("*")):
            raise SealError("the render wrote nothing into {out}; nothing published")
        if native:
            b = _add_native(design, out, native)
            render["native"] = {"project": b["project"], "files": len(b["files"]),
                                "bundle_sha256": sha256_file(out / NATIVE_EVIDENCE[0]),
                                "erc_library_issues": len(b["erc"]["library_issues"])}
        probs = _identity_problems(out, t0)
        probs += ["declared source %s differs from its declared sha256" % p for p in declared_source_changes(out)]
        if probs:
            raise SealError("rendered preview refused, nothing published: %s" % probs)
        if (out / "hashes.json").exists():
            _verify_folder(out)
        else:
            (out / "hashes.json").write_bytes(dumps_json({"algorithm": "sha256", "generated": now_iso(),
                                                          "written_by": "pcbsys preview create",
                                                          "files": folder_files(out)}))
        staged = folder_files(out)
        with rs.DesignLock(design, agent="pcbsys preview create"):
            st = rs.load(design, create=True)
            moved = ["gate input %s" % p for p in _moved(snap0["files"], gate_input_snapshot(design, st)["files"])]
            moved += ["design file %s" % p for p in _moved(tree0, design_files(design))]
            if moved:
                raise SealError("changed while the preview was rendered (the preview may show either version); "
                                "nothing published, render again: %s" % moved[:10])
            if dest.exists():
                raise SealError("%s appeared while rendering; nothing published" % to_rel(dest))
            if _seal_records(design, to_rel(dest)) or (st.get("previews") or {}).get(to_rel(dest)):
                raise SealError("a seal record already names %s; use a new name" % to_rel(dest))
            shutil.copytree(str(out), str(dest))
            try:
                if folder_files(dest) != staged:
                    raise SealError("the published copy differs from the rendered folder")
                rec, path = _write_seal(design, dest, load_json(dest / "hashes.json"), st, snap0, tree0,
                                        MODE_CREATE, render)
            except BaseException:
                shutil.rmtree(str(dest), ignore_errors=True)      # our own copy, never sealed: take it back
                raise
        return rec, path, dest
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def checkout(design, artifact, to=None):
    """Disposable copy of a sealed preview's native/ project for the KiCad GUI (opening the sealed copy rewrites it
    and breaks the seal). The preview must equal its seal. Default target pcb/<design>/review_copies/<preview>
    (gitignored, never a design file); an existing target is refused (never overwritten). Returns (dest, kicad_pro)."""
    from . import hooks
    folder, _, _ = check(design, artifact)
    nat = folder / "native"
    if not nat.is_dir():
        raise SealError("preview %s has no native/ copy" % to_rel(folder))
    dest = pathlib.Path(to).resolve() if to else (pcb_root() / design / "review_copies" / folder.name).resolve()
    err = hooks.check_path(dest, must_be_in_repo=False)
    if err:
        raise SealError("checkout target: %s" % err)
    reports = (pcb_root() / design / "reports").resolve()
    if dest == reports or reports in dest.parents:
        raise SealError("checkout target %s is inside reports/ (sealed history is never written)" % dest)
    if dest.exists():
        raise SealError("%s already exists: delete it (a disposable copy) or pass --to <new folder>" % dest)
    shutil.copytree(str(nat), str(dest))
    pros = sorted(dest.glob("*.kicad_pro"))
    return dest, (pros[0] if pros else None)
