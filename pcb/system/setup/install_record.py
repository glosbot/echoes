"""Install record for files the installer writes OUTSIDE the repository (only with -ConfigureUserKiCad).

Every such file or folder gets one entry in a JSON record (install_tools.ps1 keeps it at
<REPO>\\pcb\\.tools\\user_kicad_install_record.json). The first entry for a path is kept across re-runs, so the
record always describes the state before the FIRST install:
  created    the path did not exist; the installer made it
  replaced   the file existed with other bytes; it was first copied aside to <file>.bak_<stamp> (`backup`)
  untouched  the file existed and was left as it was (already identical / already had the wanted values)
A file is never overwritten without a backup, and a backup is never overwritten (created exclusively).
The record is saved after every file action, so it always covers everything already changed.

Write safety:
  temp files   every write goes to a NEW temp file with a unique random name in the destination's own folder
               (tempfile.mkstemp, exclusive create), then os.replace()s it into place; the temp is removed on
               failure. An existing file is never opened for truncation as a temp.
  links        before writing, backing up, restoring or deleting (and before loading or saving the record), every
               existing path component from the filesystem root down to the destination itself is checked,
               including every ancestor of the recorded base; a symlink or a junction / reparse point is REJECTED: reported,
               left exactly as found, and the CLI exits nonzero. copy-tree / copy-missing never follow a link in
               the source or the destination tree.
  `..`         a path with a raw `..` component is REJECTED before any normalisation (CLI arguments, the record
               path, every write / backup / folder path, and every path read back from a record by undo); the
               validated absolute path is computed once and used for both the existence check and the write.
               The drive / UNC share is split off first; a drive-relative path (`C:x`, `C:..\\x`) is REJECTED
               outright; on Windows `.. ` (trailing spaces) counts as `..`.

Undo uses only the record (dry run unless --apply; KiCad closed):
  created file    deleted, only if its bytes still equal what the installer wrote
  replaced file   its backup is moved back over it, only if its bytes still equal what the installer wrote
  untouched file  nothing (its path is still validated; an invalid entry is refused)
  created folder  removed only if it is empty
  link / junction refused, left in place, nonzero exit
Anything changed since the install is left in place and reported. Handled entries leave the record.

usage:
  python install_record.py copy-tree   <src_dir> <dst_dir> --record <record.json>   (backup before replace)
  python install_record.py copy-missing <src_file> <dst_file> --record <record.json> (never replaces)
  python install_record.py undo --record <record.json> [--apply]
"""
import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
import time

VERSION = 1
_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


class LinkError(Exception):
    """A destination (or a component of it) is a symlink or a junction / reparse point."""


class PathError(LinkError):
    """A path contains a raw `..` component. Refused before any normalisation: os.path.abspath() would collapse
    `link/..` lexically while the filesystem resolves it through the link, so the checked path and the written
    path could differ. A subclass of LinkError so every caller that refuses a link refuses this too."""


def reject_dotdot(path):
    """Raise PathError if `path` (as given, before any normalisation) has a `..` component or is drive-relative.
    The drive (`C:` or a UNC `\\\\server\\share`) is split off first, so `C:..\\x` is seen as `..` + `x`. A path
    with a drive but no root (`C:x`, `C:..\\x`) is refused outright: it resolves against the process's current
    folder on that drive. On Windows a component made only of dots and spaces with two or more dots (`.. `,
    `.. .`, `...`) is refused too: the system drops trailing dots and spaces, so it can resolve as `..`."""
    s = os.fspath(path)
    drive, rest = os.path.splitdrive(s)
    seps = [sep for sep in (os.sep, os.altsep) if sep]
    if drive and rest[:1] not in seps and drive[:1] not in seps:    # `C:x`; a UNC share (`\\h\s`) is never relative
        raise PathError("drive-relative path (a drive without a root folder), refused: %s" % s)
    parts = [rest]
    for sep in seps:
        parts = [q for p in parts for q in p.split(sep)]
    if os.name == "nt":
        parts = [".." if (not q.strip(" .") and q.count(".") >= 2) else q for q in parts]
    if ".." in parts:
        raise PathError("path contains a '..' component, refused: %s" % s)
    return s


def safe_abs(path):
    """The one validated absolute path: `..` refused first, then abspath. Use the result for both checks and writes."""
    return os.path.abspath(reject_dotdot(path))


def is_link(p):
    """True for a symlink or a Windows junction / reparse point (never follows it)."""
    try:
        st = os.lstat(p)
    except (FileNotFoundError, NotADirectoryError):
        return False
    if stat.S_ISLNK(st.st_mode) or (getattr(st, "st_file_attributes", 0) & _REPARSE):
        return True
    return os.path.islink(p) or bool(getattr(os.path, "isjunction", lambda _p: False)(p))


def path_chain(path):
    """Every component of the absolute `path`, from the filesystem (drive / share) root down to `path` itself."""
    chain, cur = [], os.path.abspath(path)
    while True:
        chain.append(cur)
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return chain[::-1]


def check_path(path, base=None):
    """Raise LinkError if ANY existing component of `path` is a link or junction / reparse point: the
    filesystem root, every ancestor (including every ancestor of `base`), `base`, every folder below it and
    `path` itself. `base` is accepted for callers' bookkeeping only; it never narrows the check. A `..` component in `path` or `base` raises PathError (a LinkError) before anything is
    normalised."""
    if base:
        reject_dotdot(base)
    for cur in path_chain(reject_dotdot(path)):
        if is_link(cur):
            raise LinkError(cur)


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _key(p):
    return os.path.normcase(os.path.abspath(p))


def atomic_write(dst, data):
    """Write bytes via a unique, exclusively created temp file in dst's folder, then os.replace it into place."""
    d = os.path.dirname(os.path.abspath(dst))
    fd, tmp = tempfile.mkstemp(dir=d, prefix="." + os.path.basename(dst) + ".", suffix=".echoes_tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, dst)
    except BaseException:
        try:
            os.remove(tmp)
        except FileNotFoundError:
            pass
        raise


def load(record_path):
    record_path = safe_abs(record_path)
    check_path(record_path)
    if not os.path.exists(record_path):
        return {"version": VERSION, "entries": {}}
    with open(record_path, encoding="utf-8") as f:
        rec = json.load(f)
    if rec.get("version") != VERSION or not isinstance(rec.get("entries"), dict):
        raise SystemExit("install record %s: unknown format" % record_path)
    return rec


def save(record_path, rec):
    record_path = safe_abs(record_path)
    os.makedirs(os.path.dirname(record_path), exist_ok=True)
    check_path(record_path)
    atomic_write(record_path, json.dumps(rec, indent=1, sort_keys=True).encode("utf-8"))


def _put(rec, path, entry):
    """First entry for a path wins (it describes the pre-install state)."""
    rec["entries"].setdefault(_key(path), dict(entry, path=os.path.abspath(path)))
    return rec["entries"][_key(path)]


def ensure_dir(path, rec, base=None):
    """mkdir -p; every folder this call creates is recorded as created. Refuses links below base."""
    path = safe_abs(path)
    check_path(path, base)
    missing = []
    while not os.path.isdir(path):
        missing.append(path)
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    for d in reversed(missing):
        os.mkdir(d)
        e = {"kind": "dir", "action": "created"}
        if base:
            e["base"] = os.path.abspath(base)
        _put(rec, d, e)


def _make_backup(dst, stamp):
    """Copy dst to a NEW <dst>.bak_<stamp>[_n] (exclusive create: an existing backup is never touched)."""
    n = 0
    while True:
        b = "%s.bak_%s" % (dst, stamp) if n == 0 else "%s.bak_%s_%d" % (dst, stamp, n)
        try:
            fd = os.open(b, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        except FileExistsError:
            n += 1
            continue
        try:
            with os.fdopen(fd, "wb") as out, open(dst, "rb") as inp:
                shutil.copyfileobj(inp, out)
            shutil.copystat(dst, b)
        except BaseException:
            os.remove(b)
            raise
        return b


def write_file(dst, data, rec, stamp=None, base=None):
    """Write bytes to dst with a recorded backup / creation. Returns created | replaced | unchanged.
    Raises LinkError (nothing changed) if dst or a component of it below base is a link or junction."""
    stamp = stamp or time.strftime("%Y%m%d_%H%M%S")
    dst = safe_abs(dst)                      # validated once; the same string is checked, tested and written
    base = safe_abs(base) if base else os.path.dirname(dst)
    check_path(dst, base)
    ensure_dir(os.path.dirname(dst), rec, base)
    new_sha = hashlib.sha256(data).hexdigest()
    if os.path.exists(dst):
        if sha256_file(dst) == new_sha:
            _put(rec, dst, {"kind": "file", "action": "untouched", "base": base})
            return "unchanged"
        backup = _make_backup(dst, stamp)
        try:
            atomic_write(dst, data)
        except BaseException:
            os.remove(backup)                    # the original is still in place; drop the unused copy
            raise
        e = _put(rec, dst, {"kind": "file", "action": "replaced", "backup": backup, "base": base})
        if e["action"] == "untouched":           # pre-existing file, first change now: its backup is the original
            e.update(action="replaced", backup=backup)
        elif e.get("backup") != backup:          # original already backed up earlier; keep this one listed too
            e.setdefault("later_backups", []).append(backup)
        action = "replaced"
    else:
        atomic_write(dst, data)
        e = _put(rec, dst, {"kind": "file", "action": "created", "base": base})
        if e["action"] == "untouched":           # recorded as the user's, then deleted by them: ours from now on
            e["action"] = "created"
        action = "created"
    e["installed_sha256"] = new_sha
    return action


def note_untouched(path, rec, base=None):
    path = safe_abs(path)
    check_path(path, base)
    if os.path.exists(path):
        e = {"kind": "file", "action": "untouched"}
        if base:
            e["base"] = safe_abs(base)
        _put(rec, path, e)


def copy_missing(src, dst, rec):
    """Both paths are validated (`..` refused) and made absolute ONCE; the existence check and the write use the
    same absolute `dst`."""
    src, dst = safe_abs(src), safe_abs(dst)
    check_path(src)
    check_path(dst)
    if os.path.exists(dst):
        note_untouched(dst, rec)
        return "unchanged"
    with open(src, "rb") as f:
        return write_file(dst, f.read(), rec)


def copy_tree(src, dst, rec, stamp=None, persist=None):
    """Copy src into dst (backup before replace). Links in either tree are never followed: each one is returned as
    (path, "rejected") and left as found. `persist()` is called after every action so the record stays complete."""
    stamp = stamp or time.strftime("%Y%m%d_%H%M%S")
    persist = persist or (lambda: None)
    out = []
    src, dst = safe_abs(src), safe_abs(dst)
    check_path(src)
    try:
        ensure_dir(dst, rec, os.path.dirname(dst))
    finally:
        persist()
    for root, dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        tdir = dst if rel == "." else os.path.join(dst, rel)
        for d in sorted(dirs):
            if is_link(os.path.join(root, d)):
                out.append((os.path.join(root, d), "rejected"))
                dirs.remove(d)
        dirs.sort()
        for n in sorted(files):
            s, t = os.path.join(root, n), os.path.join(tdir, n)
            if is_link(s):
                out.append((s, "rejected"))
                continue
            try:
                with open(s, "rb") as f:
                    out.append((t, write_file(t, f.read(), rec, stamp, base=dst)))
            except LinkError as ex:
                out.append((str(ex), "rejected"))
            finally:
                persist()
    return out


def undo(rec, apply=False):
    """Returns (lines, remaining record). Files first, then folders deepest first.
    A path that is (or sits below its base behind) a link or junction is refused: line starts with REFUSED."""
    lines, keep = [], {}
    ents = sorted(rec["entries"].items(), key=lambda kv: (kv[1]["kind"] == "dir", -len(kv[1]["path"])))
    for k, e in ents:
        p, act = e["path"], e["action"]
        try:                                     # every entry is validated, untouched ones included
            for q in [p, e.get("base"), e.get("backup")] + list(e.get("later_backups", [])):
                if q:
                    reject_dotdot(q)             # `..` or drive-relative: refused, never acted on
            check_path(p, e.get("base"))
            if e.get("backup"):
                check_path(e["backup"], e.get("base"))
        except PathError as ex:
            lines.append("REFUSED (%s; left as found): %s" % (ex, p))
            keep[k] = e
            continue
        except LinkError as ex:
            lines.append("REFUSED (link or junction, left as found: %s): %s" % (ex, p))
            keep[k] = e
            continue
        if act == "untouched":
            lines.append("untouched, nothing to do: %s" % p)
            continue
        if e["kind"] == "dir" and act != "created":
            continue
        if e["kind"] == "dir":
            if not os.path.isdir(p):
                lines.append("gone already: %s" % p)
            elif os.listdir(p):
                lines.append("KEEP (not empty): %s" % p)
                keep[k] = e
            else:
                lines.append("remove empty folder: %s" % p)
                if apply:
                    os.rmdir(p)
            continue
        cur = sha256_file(p) if os.path.exists(p) else None
        if cur is not None and cur != e.get("installed_sha256"):
            lines.append("KEEP (changed since install): %s" % p)
            keep[k] = e
            continue
        if act == "created":
            lines.append(("delete (created by the installer): %s" % p) if cur else ("gone already: %s" % p))
            if apply and cur:
                os.remove(p)
        elif act == "replaced":
            b = e.get("backup")
            if not b or not os.path.exists(b):
                lines.append("KEEP (backup missing: %s): %s" % (b, p))
                keep[k] = e
                continue
            lines.append("restore %s -> %s" % (b, p))
            if apply:
                os.replace(b, p)
        for lb in e.get("later_backups", []):
            if os.path.exists(lb):
                lines.append("left in place (a later copy of your file): %s" % lb)
    return lines, {"version": VERSION, "entries": keep if apply else rec["entries"]}


def main(argv):
    """Returns the process exit code: 0 ok, 1 when any path was rejected / refused as a link or junction."""
    if "--record" not in argv:
        raise SystemExit("--record <file> is required")
    i = argv.index("--record")
    record_path = argv[i + 1]
    args = argv[:i] + argv[i + 2:]
    apply = "--apply" in args
    args = [a for a in args if a != "--apply"]
    try:                                         # every CLI path, before the record is read or anything is written
        for p in [record_path] + (args[1:] if args[:1] in (["copy-tree"], ["copy-missing"]) else []):
            reject_dotdot(p)
    except PathError as ex:
        print("REJECTED (%s; nothing written)" % ex, file=sys.stderr)
        return 1
    try:
        rec = load(record_path)
    except LinkError as ex:
        print("REJECTED (link or junction, left as found): %s" % ex, file=sys.stderr)
        return 1
    cmd = args[0] if args else ""
    if cmd == "copy-tree" and len(args) == 3:
        try:
            res = copy_tree(args[1], args[2], rec, persist=lambda: save(record_path, rec))
        except LinkError as ex:
            print("REJECTED (link or junction, left as found): %s" % ex, file=sys.stderr)
            return 1
        finally:
            save(record_path, rec)
        bad = [p for p, a in res if a == "rejected"]
        print("COPY_OK" if not bad else "COPY_PARTIAL",
              ", ".join("%s %s" % (a, os.path.basename(p)) for p, a in res))
        for p in bad:
            print("REJECTED (link or junction, left as found): %s" % p, file=sys.stderr)
        return 1 if bad else 0
    if cmd == "copy-missing" and len(args) == 3:
        try:
            print("COPY_OK", copy_missing(args[1], args[2], rec), args[2])
        except LinkError as ex:
            print("REJECTED (link or junction, left as found): %s" % ex, file=sys.stderr)
            return 1
        finally:
            save(record_path, rec)
        return 0
    if cmd == "undo" and len(args) == 1:
        lines, rest = undo(rec, apply)
        print("\n".join(lines) or "nothing recorded")
        if apply:
            save(record_path, rest)
            print("UNDO_OK, %d entr%s kept in the record" % (len(rest["entries"]),
                                                              "y" if len(rest["entries"]) == 1 else "ies"))
        else:
            print("dry run: nothing changed (add --apply, KiCad closed)")
        return 1 if any(ln.startswith("REFUSED") for ln in lines) else 0
    raise SystemExit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
