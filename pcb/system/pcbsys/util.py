"""Hashing, canonical JSON, repo paths and crash-safe writes (CONVENTIONS 6, SYSTEM_DESIGN 5)."""

import datetime
import hashlib
import json
import os
import pathlib
import posixpath
import tempfile

PKG_DIR = pathlib.Path(__file__).resolve().parent
SYSTEM_DIR = PKG_DIR.parent                      # pcb/system (the engine)
PCB_ROOT = SYSTEM_DIR.parent                     # pcb
# Repo-relative engine prefix for gate inputs, records and every engine file path. Derived from the package's own
# location (never typed), so a future engine rename needs no code edit; there is no fallback to an older name.
SYS_REL = "pcb/" + SYSTEM_DIR.name
BOARDKIT_DIR = PKG_DIR / "boardkit"              # shared board-build adapters (run by path / imported lazily)
DEMO_REL = "pcb/CapabilityDemoPCB"        # the S0 capability demo design folder (G0 evidence)


def repo_root():
    """Repo root; ECHOES_REPO_ROOT overrides it (tests use a sandbox)."""
    env = os.environ.get("ECHOES_REPO_ROOT")
    if env:
        return pathlib.Path(env).resolve()
    return PCB_ROOT.parent


def pcb_root():
    return repo_root() / "pcb"


def design_dir(design):
    if not design or "/" in design or "\\" in design or design.startswith("."):
        raise ValueError("invalid design id %r" % design)
    return pcb_root() / design


def schema_path():
    return repo_root() / SYS_REL / "schemas/limits.schema.json"


# --------------------------------------------------------------------------- hashing

def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_json(obj):
    """CONVENTIONS 6: sort_keys, (',', ':'), ensure_ascii=False; UTF-8 when hashed."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)


def sha256_canonical(obj):
    return sha256_bytes(canonical_json(obj).encode("utf-8"))


def tree_sha256(rows):
    """rows: iterable of (relpath, sha256). Sorted '<path>\\t<sha>\\n' lines."""
    lines = "".join("%s\t%s\n" % (p, s) for p, s in sorted(rows))
    return sha256_bytes(lines.encode("utf-8"))


# --------------------------------------------------------------------------- paths

def check_relpath(rel):
    """V14: repo-relative, forward slashes, normalized, no absolute / parent traversal."""
    if not isinstance(rel, str) or not rel.strip():
        return "empty path"
    if "\\" in rel:
        return "backslash in path %r" % rel
    if rel.startswith("/") or (len(rel) > 1 and rel[1] == ":"):
        return "absolute path %r" % rel
    if posixpath.normpath(rel) != rel:
        return "non-normalized path %r" % rel
    if rel == ".." or rel.startswith("../") or "/../" in rel:
        return "parent traversal in %r" % rel
    return None


def to_rel(path, root=None):
    root = pathlib.Path(root or repo_root()).resolve()
    rel = pathlib.Path(path).resolve().relative_to(root)
    return rel.as_posix()


def from_rel(rel, root=None):
    err = check_relpath(rel)
    if err:
        raise ValueError(err)
    root = pathlib.Path(root or repo_root()).resolve()
    p = (root / rel).resolve()
    p.relative_to(root)  # raises if it escapes
    return p


# --------------------------------------------------------------------------- time

def now_iso():
    """Local time with explicit UTC offset, seconds precision (RFC 3339)."""
    return datetime.datetime.now().astimezone().replace(microsecond=0).isoformat()


def stamp():
    return datetime.datetime.now().strftime("%Y%m%d_%H%M%S")


# --------------------------------------------------------------------------- writes

def dumps_json(obj):
    """Stable on-disk JSON (LF, 2-space indent, trailing newline)."""
    return (json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


def atomic_write_bytes(path, data):
    """Temp file in the same directory + fsync + os.replace: old or new, never partial."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp_" + path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write_json(path, obj):
    atomic_write_bytes(path, dumps_json(obj))


class ImmutableConflict(RuntimeError):
    pass


def write_once(path, data):
    """Immutable records: create once; identical bytes = no-op; different bytes = hard error."""
    path = pathlib.Path(path)
    if path.exists():
        if path.read_bytes() == data:
            return False
        raise ImmutableConflict("%s exists with different content (immutable record)" % path)
    atomic_write_bytes(path, data)
    return True


def load_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)
