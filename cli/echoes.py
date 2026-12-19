"""echoes - command line for the Echoes Driver.

    python cli/echoes.py <command> [options]      (no installation needed)
    echoes <command> [options]                    (after `pip install -e .` in a checkout)

The CLI runs from a checkout only: it loads the driver from the sibling ``driver/`` folder
and `echoes install` copies the add-in from there. A plain (non-editable) `pip install`
has no such folder and stops with a clear message.

Commands: doctor, install, uninstall, reload, health, models, schema, generate, exec, result,
verify, render. Every command prints human text by default and exactly one JSON object
with --json; the exit code is nonzero on failure. Nothing here opens a dialog.
Standard library only.
"""

import argparse
import json
import uuid
import os
import platform
import re
import subprocess
import sys

_HERE = os.path.dirname(os.path.realpath(__file__))
REPO_ROOT = os.environ.get("ECHOES_REPO_ROOT") or os.path.abspath(os.path.join(_HERE, ".."))
_REQUIRED = [os.path.join(REPO_ROOT, "driver", "client", "echoes_client.py"),
             os.path.join(REPO_ROOT, "driver", "server", "echoes_driver_server.py"),
             os.path.join(REPO_ROOT, "driver", "addin", "EchoesDriver", "EchoesDriver.py")]
_MISSING = [_p for _p in _REQUIRED if not os.path.isfile(_p)]
if _MISSING:
    raise SystemExit(
        "echoes: the Echoes Driver repository was not found at %s (missing %s).\n"
        "Only an editable install from a checkout is supported: clone the repository and run "
        "`pip install -e .` in it (or `python cli/echoes.py <command>` with no install). "
        "A plain `pip install` copies the CLI without the driver/ folder it needs. "
        "If the checkout is elsewhere, set ECHOES_REPO_ROOT to its folder."
        % (REPO_ROOT, _MISSING[0]))
for _sub in ("client", "server"):
    _p = os.path.join(REPO_ROOT, "driver", _sub)
    if _p not in sys.path:
        sys.path.insert(0, _p)

import echoes_client as ec  # noqa: E402

ADDIN_SRC = os.path.join(REPO_ROOT, "driver", "addin", ec.ADDIN_NAME)


# ============================================================================ output
class Result:
    """What a command returns: ok flag, a JSON-able payload and the human text."""

    def __init__(self, ok, data=None, text=""):
        self.ok, self.data, self.text = ok, data or {}, text


def emit(result, as_json):
    if as_json:
        out = dict(result.data)
        out["ok"] = bool(result.ok)
        print(json.dumps(out))
    elif result.text:
        print(result.text)
    return 0 if result.ok else 1


# ============================================================================ helpers
def is_link(path):
    """True for a symlink or (Windows) directory junction."""
    if os.path.islink(path):
        return True
    try:
        attrs = getattr(os.lstat(path), "st_file_attributes", 0)
    except OSError:
        return False
    return bool(attrs & 0x400)          # FILE_ATTRIBUTE_REPARSE_POINT


def _same_path(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def link_path():
    return os.path.join(ec.addins_dir(), ec.ADDIN_NAME)


def default_families_roots(config):
    roots = config.get("families_roots")
    return roots if roots else [os.path.join(REPO_ROOT, "families")]


def _safe_config():
    """-> (config, None) or ({}, error text). A malformed value is an error, never a guess."""
    try:
        return ec.validate_config(ec.load_config()), None
    except (ValueError, OSError) as exc:
        return {}, str(exc)


EXEC_ON_NOTE = ("exec is ENABLED (\"allow_exec\": true): anything that can read the token in "
                "server.json can run Python inside Fusion with your permissions. `echoes verify` "
                "and `echoes exec` need it. Turn it off with `echoes install --no-exec` "
                "(or set \"allow_exec\": false in config.json) and restart Fusion.")
EXEC_OFF_NOTE = ("exec is DISABLED (\"allow_exec\": false): `echoes verify` and `echoes exec` will "
                 "answer 403; schema-driven `echoes generate` still works. Turn it on with "
                 "`echoes install --exec` and restart Fusion.")


def _exec_disabled_result(exc):
    """A 403 from /api/exec: name the config key and the fix."""
    detail = exc.body.get("error") if isinstance(exc.body, dict) else str(exc)
    text = ("exec is disabled on the running driver: config key \"allow_exec\" in %s is not true, "
            "so this command cannot run. Enable it with `echoes install --exec`, then restart "
            "Fusion. (server said: %s)" % (ec.config_path(), detail))
    return Result(False, {"error": text, "status": 403, "config_key": "allow_exec",
                          "config": ec.config_path()}, "error: " + text)


# ============================================================================ doctor
def check(name, ok, detail, fix=""):
    return {"name": name, "ok": bool(ok), "detail": detail, "fix": "" if ok else fix}


def cmd_doctor(args):
    checks = []
    # Names of failed checks that are EXPECTED on a machine where `echoes install` has not
    # run yet or Fusion is not running. Every other failed check is a real problem.
    pending = set()
    checks.append(check("os", sys.platform.startswith("win") or sys.platform == "darwin",
                        "%s %s" % (platform.system(), platform.release()),
                        "Fusion 360 add-ins run on Windows and macOS only."))
    py = sys.version_info
    checks.append(check("python", py >= (3, 10), "Python %d.%d.%d" % py[:3],
                        "Install Python 3.10 or newer and re-run setup/bootstrap."))
    addins = ec.addins_dir()
    checks.append(check("addins_dir", os.path.isdir(addins), addins,
                        "Install and start Fusion 360 once so it creates its AddIns folder."))
    pending.add("addins_dir")
    dest = link_path()
    marker = _read_marker(dest) if os.path.isdir(dest) and not is_link(dest) else None
    if os.path.lexists(dest) and is_link(dest):
        checks.append(check("addin_install", False, "%s is a link (Fusion then lists the add-in twice)" % dest,
                            "Close Fusion, then run `echoes install` to replace it by a copy."))
        pending.add("addin_install")
    elif marker is not None and marker.get("digest") == _tree_digest(ADDIN_SRC) == _tree_digest(dest):
        checks.append(check("addin_install", True, "%s (current copy of %s)" % (dest, ADDIN_SRC)))
    elif marker is not None:
        checks.append(check("addin_install", False, "%s is out of date with %s" % (dest, ADDIN_SRC),
                            "Run `echoes install`, then restart Fusion."))
        pending.add("addin_install")
    elif os.path.lexists(dest):
        checks.append(check("addin_install", False, "%s exists but was not installed by this tool" % dest,
                            "Move that folder away, then run `echoes install`."))
    else:
        checks.append(check("addin_install", False, "no %s in the AddIns folder" % ec.ADDIN_NAME,
                            "Run `echoes install`."))
        pending.add("addin_install")
    stale = stale_registrations()
    checks.append(check("addin_single", not stale,
                        "one registration" if not stale else "Fusion also lists it at: %s" % ", ".join(p for _r, p in stale),
                        "Close Fusion, then run `echoes install`."))
    pending.add("addin_single")
    config, err = _safe_config()
    have_cfg = os.path.isfile(ec.config_path())
    if err is not None:
        checks.append(check("config", False, err,
                            "Fix that value in config.json by hand, or run `echoes install --exec` / "
                            "`echoes install --no-exec` to rewrite \"allow_exec\"."))
        checks.append(check("exec", False, "unknown: config.json is malformed, the driver refuses to start on it",
                            "Fix the config check above."))
    elif not have_cfg:
        checks.append(check("config", False, "no %s yet" % ec.config_path(), "Run `echoes install`."))
        checks.append(check("exec", False, "not configured yet (no config.json); exec stays off until "
                                           "config.json says \"allow_exec\": true",
                            "Run `echoes install` (enables exec and says so) or `echoes install --no-exec`."))
        pending.update(("config", "exec"))
    else:
        checks.append(check("config", True, ec.config_path()))
        if "allow_exec" not in config:
            checks.append(check("exec", False, "\"allow_exec\" is missing from config.json, so exec is off",
                                "Run `echoes install` (enables exec and says so) or `echoes install --no-exec`."))
        else:
            # Either state is a valid, explicit choice; the detail says which one is active.
            checks.append(check("exec", True, EXEC_ON_NOTE if config["allow_exec"] else EXEC_OFF_NOTE))
    health = None
    try:
        health = ec.health(timeout=3)
        checks.append(check("server", bool(health.get("ok")), "%s v%s, pending %s" % (
            health.get("name"), health.get("version"), health.get("pending")), ""))
    except (ec.DriverNotRunning, ec.DriverError) as exc:
        checks.append(check("server", False, str(exc),
                            "Start (or restart) Fusion 360; enable EchoesDriver in "
                            "Utilities > Add-Ins if it did not start."))
        pending.add("server")
    try:
        ep = ec.endpoint()
        checks.append(check("token", bool(ep["token"]), "token readable (%d chars)" % len(ep["token"]),
                            "Restart Fusion so the add-in rewrites server.json."))
    except ec.DriverNotRunning as exc:
        checks.append(check("token", False, str(exc), "Restart Fusion so the add-in rewrites server.json."))
        pending.add("token")
    import echoes_driver_server as srv
    shadowed = []
    models = srv.discover_models(default_families_roots(config), config.get("libraries"), shadowed)
    checks.append(check("families", bool(models), "%d model(s): %s" % (
        len(models), ", ".join(m["id"] for m in models) or "none"),
        "Add a families root containing <family>/02_models/*_model.py (`echoes install --families-root`)."))
    checks.append(check("model_ids", not shadowed,
                        "every model id is defined once" if not shadowed else "hidden duplicates: %s" % ", ".join(
                            "%s (%s)" % (m["id"], m["family"]) for m in shadowed),
                        "Two families define the same model id; the first one wins. Rename one model "
                        "file or remove that family from your design libraries."))
    failed = [c["name"] for c in checks if not c["ok"]]
    setup_pending = [n for n in failed if n in pending]
    blocking = [n for n in failed if n not in pending]
    # --pre-install (used by setup/bootstrap): succeed when the only failed checks are the
    # ones that `echoes install` and starting Fusion will resolve.
    ok = not blocking if args.pre_install else not failed
    lines = ["%s %-13s %s%s" % ("ok  " if c["ok"] else ("todo" if c["name"] in pending else "FAIL"),
                                 c["name"], c["detail"],
                                 "\n       fix: " + c["fix"] if c["fix"] else "") for c in checks]
    if setup_pending:
        lines.append("todo = expected until `echoes install` has run and Fusion is started: %s"
                     % ", ".join(setup_pending))
    return Result(ok, {"checks": checks, "setup_pending": setup_pending, "blocking": blocking},
                  "\n".join(lines))


# ============================================================================ install
INSTALL_MARKER = ".echoes-driver-install.json"
_COPY_IGNORE = ("__pycache__", INSTALL_MARKER)


def _tree_digest(root):
    """sha256 over the relative names and bytes of an add-in folder (caches and marker excluded)."""
    import hashlib
    h = hashlib.sha256()
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in _COPY_IGNORE)
        for name in sorted(f for f in files if f not in _COPY_IGNORE):
            full = os.path.join(base, name)
            h.update(os.path.relpath(full, root).replace(os.sep, "/").encode("utf-8"))
            with open(full, "rb") as fh:
                h.update(fh.read())
    return h.hexdigest()


def _read_marker(folder):
    try:
        with open(os.path.join(folder, INSTALL_MARKER), "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _remove_link(link):
    if os.path.islink(link):
        os.unlink(link)
    else:
        os.rmdir(link)                  # removes a junction, never its target's contents


def _sha256_file(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _scan_install(dest):
    """-> ({relative/path: sha256} of every regular file, None) or (None, problem).
    Never follows a link: any symlink or junction inside the folder is a problem. Only the
    marker at the top is skipped; ``__pycache__`` content is listed like any other file and
    judged against the manifest by _cache_byproduct()."""
    files = {}
    stack = [("", dest)]
    while stack:
        rel_dir, folder = stack.pop()
        with os.scandir(folder) as entries:
            for entry in entries:
                rel = entry.name if not rel_dir else rel_dir + "/" + entry.name
                if is_link(entry.path):
                    return None, "%s is a link" % rel
                if entry.is_dir(follow_symlinks=False):
                    stack.append((rel, entry.path))
                elif entry.is_file(follow_symlinks=False):
                    if not rel_dir and entry.name == INSTALL_MARKER:
                        continue
                    files[rel] = _sha256_file(entry.path)
                else:
                    return None, "%s is not a regular file" % rel
    return files, None


# Interpreter cache tags we recognise (sys.implementation.cache_tag): CPython "cpython-313",
# PyPy "pypy310". Anything else, e.g. "orig" in "EchoesDriver.orig.pyc", is not a cache tag.
_CACHE_PYC_RE = re.compile(r"^(?P<stem>.+)\.(?:cpython-\d{2,3}|pypy\d{2,3})(?:\.opt-[12])?\.pyc$")


def _cache_byproduct(rel, manifest):
    """True only when ``rel`` is provably Python's compiled cache of a manifest file:
    ``<dir>/__pycache__/<stem>.<cache-tag>[.opt-1|.opt-2].pyc`` where ``<dir>/<stem>.py`` is in
    the manifest and ``<cache-tag>`` is a recognised interpreter tag (``cpython-NN[N]`` or
    ``pypyNN[N]``). Anything else (unknown tag or stem, a cache folder elsewhere, deeper
    nesting, other content) is not a byproduct and counts as a user addition."""
    parts = rel.split("/")
    if len(parts) < 2 or parts[-2] != "__pycache__":
        return False
    match = _CACHE_PYC_RE.match(parts[-1])
    if not match:
        return False
    source = "/".join(parts[:-2] + [match.group("stem") + ".py"])
    return source in manifest


def _install_unchanged(dest):
    """-> (True, "") when ``dest`` holds exactly the files the marker's manifest lists, with
    the same sha256; else (False, reason)."""
    marker = _read_marker(dest)
    manifest = marker.get("manifest") if isinstance(marker, dict) else None
    if not isinstance(manifest, dict):
        return False, "its install marker has no file manifest (older install or damaged marker)"
    files, problem = _scan_install(dest)
    if problem:
        return False, problem
    added = sorted(p for p in set(files) - set(manifest) if not _cache_byproduct(p, manifest))
    missing = sorted(set(manifest) - set(files))
    changed = sorted(p for p in files if p in manifest and files[p] != manifest[p])
    for label, paths in (("changed", changed), ("added", added), ("missing", missing)):
        if paths:
            return False, "%s: %s" % (label, ", ".join(paths[:5]) + (" ..." if len(paths) > 5 else ""))
    return True, ""


def backups_dir():
    """Where a modified install is moved: next to the AddIns folder, outside it, so Fusion
    never loads a backup."""
    return os.path.join(os.path.dirname(ec.addins_dir()), ec.ADDIN_NAME + "-backups")


def _unique_path(root, label):
    import time
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = os.path.join(root, "%s-%s" % (label, stamp))
    n = 1
    while os.path.lexists(target):
        n += 1
        target = os.path.join(root, "%s-%s-%d" % (label, stamp, n))
    return target


def _backup_install(dest):
    """Move ``dest`` (never copy, never delete) to a timestamped folder in backups_dir()."""
    root = backups_dir()
    os.makedirs(root, exist_ok=True)
    target = _unique_path(root, ec.ADDIN_NAME)
    os.rename(dest, target)
    return target


class RemovalIncomplete(Exception):
    """A verified-unchanged install was moved out of AddIns to ``trash`` but could not be fully
    deleted there. Fusion no longer sees it; what is left stays at ``trash``."""
    def __init__(self, trash, cause):
        Exception.__init__(self, "%s: %s" % (trash, cause))
        self.trash, self.cause = trash, cause


def _clear_install(dest):
    """Remove an installed copy only when it provably matches what was installed; otherwise
    move it to a backup. -> (backup path or None, reason it was kept or "").
    Removal is two steps: one rename out of AddIns to a unique trash folder next to the
    backups (an OSError here means nothing was touched), then delete that trash folder
    (a failure here raises RemovalIncomplete naming where the remains are)."""
    unchanged, reason = _install_unchanged(dest)
    if not unchanged:
        return _backup_install(dest), reason
    import shutil
    trash = _unique_path(os.path.dirname(ec.addins_dir()), ec.ADDIN_NAME + "-removing")
    os.rename(dest, trash)
    try:
        shutil.rmtree(trash)
    except OSError as exc:
        raise RemovalIncomplete(trash, exc)
    return None, ""


def _copy_addin(dest):
    """Copy the add-in into Fusion's AddIns folder. A COPY, never a link: Fusion follows a
    link and then lists the add-in twice (once at the link, once at the real folder).
    The marker records a manifest (relative path -> sha256) of what was written, so a later
    install or uninstall can prove the folder is unchanged before removing it."""
    import shutil
    shutil.copytree(ADDIN_SRC, dest, ignore=shutil.ignore_patterns(*_COPY_IGNORE))
    files, problem = _scan_install(dest)
    if problem:
        raise OSError("unexpected content in the copied add-in: %s" % problem)
    with open(os.path.join(dest, INSTALL_MARKER), "w", encoding="utf-8") as fh:
        json.dump({"source": ADDIN_SRC, "digest": _tree_digest(ADDIN_SRC), "manifest": files}, fh, indent=2)


def _fusion_registry_files():
    """Fusion's per-user lists of scripts/add-ins it has seen (one per signed-in user)."""
    import glob
    base = os.path.dirname(os.path.dirname(ec.addins_dir()))      # .../Autodesk Fusion 360
    return sorted(glob.glob(os.path.join(base, "*", "JSLoadedScriptsinfo")))


def stale_registrations():
    """Entries Fusion remembers for this add-in at any path other than the installed copy.
    Returns [(registry_file, path)]. Read-only."""
    keep = os.path.normcase(os.path.normpath(os.path.join(link_path(), ec.ADDIN_NAME + ".py")))
    found = []
    for reg in _fusion_registry_files():
        try:
            with open(reg, "r", encoding="utf-8") as fh:
                doc = json.load(fh)
        except (OSError, ValueError):
            continue
        for item in doc.get("loadedScripts") or []:
            path = str(item.get("path") or "")
            if (item.get("name") == ec.ADDIN_NAME and not item.get("isRemoved")
                    and os.path.normcase(os.path.normpath(path)) != keep):
                found.append((reg, path))
    return found


def _fusion_running():
    try:
        if sys.platform.startswith("win"):
            out = subprocess.run(["tasklist", "/fi", "imagename eq Fusion360.exe", "/fo", "csv", "/nh"],
                                 capture_output=True, text=True).stdout
            return "fusion360.exe" in out.lower()
        return subprocess.run(["pgrep", "-f", "Fusion 360"], capture_output=True).returncode == 0
    except OSError:
        return False


def prune_registrations():
    """Drop the stale entries found by stale_registrations(). Only with Fusion closed (it
    rewrites the file on exit). Each edited file is backed up next to itself first."""
    import shutil
    pruned = []
    keep = os.path.normcase(os.path.normpath(os.path.join(link_path(), ec.ADDIN_NAME + ".py")))
    for reg in sorted({r for r, _p in stale_registrations()}):
        with open(reg, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
        kept = []
        for item in doc.get("loadedScripts") or []:
            path = str(item.get("path") or "")
            if (item.get("name") == ec.ADDIN_NAME
                    and os.path.normcase(os.path.normpath(path)) != keep):
                pruned.append(path)
            else:
                kept.append(item)
        shutil.copy2(reg, reg + ".echoes-backup")
        doc["loadedScripts"] = kept
        with open(reg, "w", encoding="utf-8") as fh:
            json.dump(doc, fh)
    return pruned


def _refresh_addin_copy(data, lines):
    """Make <AddIns>/EchoesDriver a current copy of driver/addin/EchoesDriver (install and
    reload share this). Never deletes a folder it did not install or one that was changed:
    see _clear_install. Fills ``data`` / ``lines``; -> None, or the failure Result."""
    dest = link_path()
    data["addin"] = dest
    data["addin_refreshed"] = False
    if os.path.lexists(dest):
        if is_link(dest):
            _remove_link(dest)          # an older install linked the folder: replace it by a copy
            lines.append("removed the old link: %s" % dest)
        else:
            marker = _read_marker(dest)
            if marker is None:
                return Result(False, dict(data, error="refusing to overwrite a folder this tool did not install"),
                              "\n".join(lines + ["%s exists and was not installed by `echoes install`; "
                                                 "refusing to overwrite it. Move it away and re-run." % dest]))
            unchanged, _reason = _install_unchanged(dest)
            if unchanged and marker.get("digest") == _tree_digest(ADDIN_SRC) == _tree_digest(dest):
                data["linked"] = True
                lines.append("add-in already installed and current: %s" % dest)
                dest = None
            else:
                backup = None
                try:
                    backup, reason = _clear_install(dest)
                except RemovalIncomplete as exc:
                    data["leftover"] = exc.trash
                    lines.append("the old (unchanged) add-in copy was moved to %s but could not be fully "
                                 "removed (%s); delete that folder by hand" % (exc.trash, exc.cause))
                except OSError as exc:
                    return Result(False, dict(data, error=str(exc)),
                                  "\n".join(lines + ["could not move the old add-in copy out of AddIns: %s" % exc,
                                                     "It was left in place untouched. Close Fusion and re-run."]))
                if backup:
                    data["backup"] = backup
                    lines.append("the installed copy was modified (%s); moved it to %s" % (reason, backup))
    if dest is not None:
        try:
            _copy_addin(dest)
        except OSError as exc:
            return Result(False, dict(data, error=str(exc)), "\n".join(lines + ["could not copy the add-in: %s" % exc]))
        data["linked"] = True
        data["addin_refreshed"] = True
        lines.append("add-in installed: %s (copied from %s)" % (dest, ADDIN_SRC))
    return None


def cmd_install(args):
    cfg_dir = ec.config_dir()
    os.makedirs(cfg_dir, exist_ok=True)
    try:
        config = ec.load_config()           # validated below, after --exec / --no-exec apply
    except (ValueError, OSError) as exc:
        return Result(False, {"error": str(exc)}, "config.json is unreadable: %s" % exc)
    # Exec is an explicit choice: a flag wins, else the value already in config.json is
    # kept, else (first install) it is enabled and the output says so.
    if args.no_exec:
        allow_exec = False
    elif args.exec_on:
        allow_exec = True
    else:
        allow_exec = config.get("allow_exec", True)
    roots = list(config.get("families_roots") or [])
    for r in [os.path.join(REPO_ROOT, "families")] + [os.path.abspath(r) for r in (args.families_root or [])]:
        if r not in roots:
            roots.append(r)
    config.update({"repo_root": REPO_ROOT, "families_roots": roots,
                   "port": args.port or config.get("port", ec.DEFAULT_PORT),
                   "render_dir": config.get("render_dir") or os.path.join(cfg_dir, "renders"),
                   "allow_exec": allow_exec})
    try:
        ec.validate_config(config)
    except ValueError as exc:
        return Result(False, {"error": str(exc)},
                      "%s\nNothing was written. Re-run with `--exec` or `--no-exec` to set "
                      "\"allow_exec\" explicitly." % exc)
    with open(ec.config_path(), "w", encoding="utf-8") as fh:
        json.dump(config, fh, indent=2)
    data = {"config": ec.config_path(), "linked": False, "allow_exec": allow_exec}
    lines = ["config written: %s" % ec.config_path(), EXEC_ON_NOTE if allow_exec else EXEC_OFF_NOTE]
    if args.no_link:
        return Result(True, data, "\n".join(lines))
    addins = ec.addins_dir()
    if not os.path.isdir(addins):
        if os.environ.get(ec.ENV_ADDINS_DIR):
            os.makedirs(addins)
        else:
            return Result(False, dict(data, error="AddIns folder not found: %s" % addins),
                          "\n".join(lines + ["Fusion AddIns folder not found: %s" % addins,
                                             "Start Fusion 360 once, then re-run `echoes install`."]))
    failure = _refresh_addin_copy(data, lines)
    if failure is not None:
        return failure
    stale = stale_registrations()
    if stale and _fusion_running():
        data["stale_registrations"] = [p for _r, p in stale]
        lines.append("Fusion still lists this add-in at %d other path(s): close Fusion and re-run "
                     "`echoes install` to remove them." % len(stale))
        return Result(False, data, "\n".join(lines))
    if stale:
        data["pruned"] = prune_registrations()
        lines.append("removed %d duplicate add-in entr%s from Fusion's list" % (
            len(data["pruned"]), "y" if len(data["pruned"]) == 1 else "ies"))
    lines.append("Start Fusion: EchoesDriver loads by itself (exactly one entry in Utilities > Add-Ins).")
    return Result(True, data, "\n".join(lines))


# What the driver itself writes into its config directory (CLI install, add-in, server).
# `uninstall --purge` deletes these and nothing else.
_PURGE_TOP_FILES = ("config.json", "config.json.tmp", "server.json", "server.json.tmp")
_PURGE_SUBDIR_FILES = {"logs": re.compile(r"^(?:addin\.log|job_[0-9a-f]+\.txt)$"),
                       "renders": re.compile(r"^render_\d+\.png$")}


def _purge_refusal(cfg):
    """-> reason the config dir must not be purged at all, or None."""
    if is_link(cfg):
        return "%s is a link, junction or reparse point" % cfg
    real = os.path.normcase(os.path.realpath(cfg))
    if os.path.dirname(real) == real:
        return "%s is a filesystem root" % cfg
    for label, other in (("your home directory", os.path.expanduser("~")), ("the repository root", REPO_ROOT)):
        other = os.path.normcase(os.path.realpath(other))
        if real == other or other.startswith(real.rstrip(os.sep) + os.sep):
            return "%s is (or contains) %s" % (cfg, label)
    return None


def _purge_config_dir(cfg):
    """Delete only the driver's own files in ``cfg``; never follows a link. Removes ``cfg``
    only when it is empty afterwards. -> {"purged": [...], "left": [...], "config_dir_removed": bool}"""
    purged, left = [], []

    def remove_file(path, rel):
        if is_link(path) or not os.path.isfile(path):
            left.append(rel)
        else:
            os.remove(path)
            purged.append(rel)

    for name in sorted(os.listdir(cfg)):
        path = os.path.join(cfg, name)
        if name in _PURGE_TOP_FILES:
            remove_file(path, name)
        elif name in _PURGE_SUBDIR_FILES and os.path.isdir(path) and not is_link(path):
            for sub in sorted(os.listdir(path)):
                rel = name + "/" + sub
                if _PURGE_SUBDIR_FILES[name].match(sub):
                    remove_file(os.path.join(path, sub), rel)
                else:
                    left.append(rel)
            if not os.listdir(path):
                os.rmdir(path)
                purged.append(name + "/")
        else:
            left.append(name + ("/" if os.path.isdir(path) else ""))
    removed = not os.listdir(cfg)
    if removed:
        os.rmdir(cfg)
    return {"purged": purged, "left": left, "config_dir_removed": removed}


def _with_purge(result, cfg):
    report = _purge_config_dir(cfg)
    result.data.update(report)
    if report["config_dir_removed"]:
        result.text += "\npurged and removed the config directory %s" % cfg
    else:
        result.text += ("\npurged %d driver file(s) from %s; left in place (not the driver's): %s"
                        % (len(report["purged"]), cfg, ", ".join(report["left"])))
    return result


def cmd_uninstall(args):
    cfg = ec.config_dir()
    purge = args.purge and os.path.lexists(cfg)
    if purge:
        refusal = _purge_refusal(cfg)
        if refusal:
            text = "refusing --purge: %s. Nothing was removed." % refusal
            return Result(False, {"error": text, "removed": False}, text)
        if not os.path.isdir(cfg):
            text = "refusing --purge: %s is not a directory. Nothing was removed." % cfg
            return Result(False, {"error": text, "removed": False}, text)
    result = _uninstall_addin()
    if purge and result.ok:
        result = _with_purge(result, cfg)
    return result


def _uninstall_addin():
    dest = link_path()
    if not os.path.lexists(dest):
        return Result(True, {"removed": False}, "nothing to remove: %s does not exist" % dest)
    backup, reason = None, ""
    if is_link(dest):
        _remove_link(dest)
    elif _read_marker(dest) is None:
        return Result(False, {"error": "refusing to remove a folder this tool did not install"},
                      "%s was not installed by `echoes install`; refusing to remove it." % dest)
    else:
        try:
            backup, reason = _clear_install(dest)
        except RemovalIncomplete as exc:
            return Result(False, {"error": str(exc), "removed": False, "leftover": exc.trash},
                          "%s was moved out of AddIns to %s but could not be fully removed (%s); "
                          "delete that folder by hand." % (dest, exc.trash, exc.cause))
        except OSError as exc:
            return Result(False, {"error": str(exc)},
                          "could not move %s out of AddIns: %s. It was left in place untouched; "
                          "close Fusion and re-run." % (dest, exc))
    if backup:
        return Result(True, {"removed": True, "backup": backup},
                      "%s was modified (%s); moved it to %s instead of deleting it" % (dest, reason, backup))
    return Result(True, {"removed": True}, "removed %s" % dest)


# ============================================================================ reload
RELOAD_RESTART_HINT = ("Run `echoes doctor`. If the server is gone, stop and run EchoesDriver in "
                       "Fusion's Utilities > Add-Ins, or restart Fusion.")


def _addin_log_since_reload(limit=40):
    """The add-in log from its last "reload: begin" line (at most ``limit`` lines)."""
    path = os.path.join(ec.config_dir(), "logs", "addin.log")
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return []
    starts = [i for i, line in enumerate(lines) if "reload: begin" in line]
    return lines[starts[-1]:][:limit] if starts else lines[-limit:]


def cmd_reload(args):
    """Developer tool: refresh the installed add-in copy, then restart the running add-in in
    place (server, menu entry, palette, cached driver and family modules) without restarting
    Fusion. Gated like exec. The first install, and a server that predates reload, still need
    a Fusion restart (or stop and run EchoesDriver in Utilities > Add-Ins)."""
    import time
    data, lines = {}, []
    if not os.path.isdir(link_path()):
        text = ("no installed add-in at %s: run `echoes install` and start Fusion first (the first "
                "install always needs a Fusion start)." % link_path())
        return Result(False, {"error": text}, "error: " + text)
    failure = _refresh_addin_copy(data, lines)
    if failure is not None:
        failure.text += "\nNothing was reloaded."
        return failure
    stale = stale_registrations()
    if stale:
        data["stale_registrations"] = [p for _r, p in stale]
        lines.append("note: Fusion also lists this add-in at %d other path(s); `echoes doctor` "
                     "names the fix (it needs Fusion closed)." % len(stale))
    try:
        before = ec.call("GET", "/api/reload", timeout=5)
    except ec.DriverNotRunning as exc:
        text = "the driver is not answering, so there is nothing to reload: %s. %s" % (exc, RELOAD_RESTART_HINT)
        return Result(False, dict(data, error=text), "\n".join(lines + ["error: " + text]))
    except ec.DriverError as exc:
        if exc.status != 404:
            raise
        text = ("the running driver predates `echoes reload` (no /api/reload route): stop and run "
                "EchoesDriver in Utilities > Add-Ins, or restart Fusion, once.")
        return Result(False, dict(data, error=text), "\n".join(lines + ["error: " + text]))
    old_id = before.get("start_id")
    # A job that just started (an open panel asks for a schema when it loads) makes the server
    # refuse with 409. Give the queue a few seconds to drain, reading only GET /api/queue, then
    # ask once; a refusal is reported, never retried.
    idle_by = time.monotonic() + args.idle_wait
    while time.monotonic() < idle_by:
        queue = ec.call("GET", "/api/queue", timeout=5)
        if not queue.get("queued") and not queue.get("running"):
            break
        time.sleep(0.5)
    try:
        ec.call("POST", "/api/reload", {}, timeout=15)
    except ec.DriverError as exc:
        detail = exc.body.get("error") if isinstance(exc.body, dict) else str(exc)
        text = "reload refused (HTTP %s): %s" % (exc.status, detail)
        return Result(False, dict(data, error=text, status=exc.status), "\n".join(lines + ["error: " + text]))
    # Wait for a NEW instance: GET /api/reload, sent with the token now in server.json, answers
    # a start_id other than the old one (ec.call re-reads server.json on every call). In the
    # gap server.json is missing or names a socket that is not listening yet: keep waiting.
    deadline = time.monotonic() + args.deadline
    after, refused, last_error = None, None, None
    while time.monotonic() < deadline:
        try:
            state = ec.call("GET", "/api/reload", timeout=3)
            if state.get("start_id") and state.get("start_id") != old_id:
                after = state
                if (state.get("reload_info") or {}).get("complete"):
                    break           # else: new server is up, the add-in is still reopening the panel
            mine = state.get("reload_state") or {}
            if mine.get("status") in ("refused", "failed"):
                refused = mine
                break
        except (ec.DriverNotRunning, ec.DriverError) as exc:
            last_error = str(exc)
        time.sleep(0.5)
    log_tail = _addin_log_since_reload()
    data.update(before={"start_id": old_id, "started": before.get("started"),
                        "version": before.get("version")}, log=log_tail)
    if refused is not None:
        text = ("reload %s by the add-in, the old server is still running: %s"
                % (refused["status"], refused.get("error")))
        return Result(False, dict(data, error=text), "\n".join(lines + ["error: " + text] + log_tail))
    if after is None:
        text = ("no new driver answered within %.0f s (last: %s). %s"
                % (args.deadline, last_error or "the old server is still answering", RELOAD_RESTART_HINT))
        return Result(False, dict(data, error=text), "\n".join(lines + ["error: " + text] + log_tail))
    if not (after.get("reload_info") or {}).get("complete"):
        text = ("a new server %s answers, but the add-in did not report this reload as complete "
                "within %.0f s; see the add-in log. %s" % (after.get("start_id"), args.deadline,
                                                          RELOAD_RESTART_HINT))
        return Result(False, dict(data, error=text, after=after), "\n".join(lines + ["error: " + text] + log_tail))
    info = after.get("reload_info") or {}
    data.update(after={"start_id": after.get("start_id"), "started": after.get("started"),
                       "version": after.get("version")}, reload=info)
    palette = ("open, reopened" if info.get("palette_reopened") else
               "was open, NOT reopened (see the log)" if info.get("palette_was_open") else "closed")
    lines += ["reloaded: echoes-driver v%s, server %s -> %s (reload %s this Fusion session)"
              % (after.get("version"), old_id, after.get("start_id"), info.get("count")),
              "panel: %s; cached modules dropped: %d" % (palette, len(info.get("purged") or [])),
              "add-in log:"] + ["  " + line for line in log_tail]
    ok = not (info.get("palette_was_open") and not info.get("palette_reopened"))
    return Result(ok, data, "\n".join(lines))


# ============================================================================ server commands
def _driver_error(exc):
    return Result(False, {"error": str(exc), "status": getattr(exc, "status", None),
                          "body": getattr(exc, "body", None)}, "error: %s" % exc)


def cmd_health(args):
    import time
    deadline = time.monotonic() + (args.wait or 0)
    while True:
        try:
            h = ec.health(timeout=5)
            return Result(bool(h.get("ok")), h, "ok: %s v%s, %s pending job(s)" % (
                h.get("name"), h.get("version"), h.get("pending")))
        except (ec.DriverNotRunning, ec.DriverError) as exc:
            if time.monotonic() >= deadline:
                return _driver_error(exc)
            time.sleep(min(2.0, max(0.1, deadline - time.monotonic())))


def cmd_models(args):
    res = ec.call("GET", "/api/models")
    models = res.get("models", [])
    lines = []
    for m in models:
        line = "%s  (%s)" % (m["id"], m["family"])
        if m.get("generate") is False and m.get("build") == "verify":
            line += ("  - built by `%s` (one-click Build in the panel), not by generate"
                     % m["build_command"])
        elif m.get("generate") is False:
            line += ("  - built by `%s`, not by generate (not in the panel)" % m["generate_command"]
                     if m.get("generate_command") else
                     "  - not built by generate (not in the panel): %s" % m.get("generate_hint"))
        lines.append(line)
    return Result(True, {"models": models}, "\n".join(lines) or "no models found")


def cmd_schema(args):
    res = ec.call("GET", "/api/schema/%s" % args.model_id)
    return Result(True, {"schema": res.get("schema")}, json.dumps(res.get("schema"), indent=2))


def _parse_value(text):
    try:
        return json.loads(text)
    except ValueError:
        return text


def cmd_generate(args):
    body = json.loads(args.params_json) if args.params_json else {}
    for item in args.set or []:
        if "=" not in item:
            return Result(False, {"error": "--set needs key=value"}, "--set needs key=value, got %r" % item)
        key, _, value = item.partition("=")
        body[key] = _parse_value(value)
    body["model_id"] = args.model_id
    if not args.here:
        # Building clears the root component, so by default build in a driver-owned
        # scratch document instead of whatever the user has open.
        ec.call("POST", "/api/documents",
                {"action": "ensure", "name": "echoes_%s" % args.model_id,
                 "token": uuid.uuid5(uuid.NAMESPACE_URL, "echoes-cli/" + args.model_id).hex,
                 "wait": True, "timeout": 110}, timeout=120)
    job = ec.call("POST", "/api/generate", dict(body, wait=False, timeout=args.deadline))
    job_id = job["job_id"]
    if args.no_wait:
        return Result(True, {"job_id": job_id}, "queued job %s" % job_id)
    return _finish_job(ec.wait_result(job_id, deadline_s=args.deadline))


def _finish_job(res):
    ok = res.get("status") == "done"
    text = "job %s: %s" % (res.get("id"), res.get("status"))
    if res.get("stdout"):
        text += "\n" + res["stdout"].rstrip()
    if res.get("error"):
        text += "\n" + res["error"].rstrip()
    return Result(ok, {"job": res}, text)


def cmd_exec(args):
    if args.file == "-":
        code = sys.stdin.read()
    elif args.file:
        with open(args.file, "r", encoding="utf-8") as fh:
            code = fh.read()
    elif args.code:
        code = args.code
    else:
        return Result(False, {"error": "give --code, --file or --file -"}, "give --code, --file or --file -")
    try:
        job_id = ec.submit_exec(code, timeout=args.deadline)
    except ec.DriverError as exc:
        if exc.status == 403:
            return _exec_disabled_result(exc)
        raise
    if args.no_wait:
        return Result(True, {"job_id": job_id}, "queued job %s" % job_id)
    return _finish_job(ec.wait_result(job_id, deadline_s=args.deadline))


def cmd_result(args):
    return _finish_job(ec.call("GET", "/api/result/%s" % args.job_id))


def find_verify_script(family):
    """Locate a family's verify payload: ``05_tests/verify_<family>.py``, or the single
    ``05_tests/verify_*.py`` when the file is named after the model id instead."""
    import echoes_families
    config, _err = _safe_config()
    roots = list(default_families_roots(config))
    roots += [lib["root"] for lib in config.get("libraries") or []
              if isinstance(lib, dict) and family in (lib.get("families") or [])]
    for root in roots:
        found = echoes_families.verify_payload(os.path.join(root, family))   # the one shared rule
        if found:
            return found
    return None


def cmd_verify(args):
    path = find_verify_script(args.family)
    if not path:
        return Result(False, {"error": "no verify script"}, "no 05_tests/verify_%s.py found in the families roots" % args.family)
    with open(path, "r", encoding="utf-8") as fh:
        code = fh.read()
    # Payload globals: where the family lives, plus any --define NAME=VALUE options. The panel's
    # Build sends the same header (echoes_families.payload_header).
    import echoes_families
    defines = {}
    for item in args.define or []:
        if "=" not in item:
            return Result(False, {"error": "--define needs NAME=VALUE"},
                          "--define needs NAME=VALUE, got %r" % item)
        key, _, value = item.partition("=")
        if not key.isidentifier():
            return Result(False, {"error": "bad --define name"}, "bad --define name %r" % key)
        defines[key] = _parse_value(value)
    header = echoes_families.payload_header(path, defines)
    try:
        job_id = ec.submit_exec(header + code, timeout=args.deadline)
    except ec.DriverError as exc:
        if exc.status == 403:
            return _exec_disabled_result(exc)
        raise
    res = ec.wait_result(job_id, deadline_s=args.deadline)
    try:
        verdict = ec.parse_verify(res.get("stdout") or "")
    except ValueError as exc:
        verdict = None
        res["error"] = (res.get("error") or "") + str(exc)
    ok = res.get("status") == "done" and bool(verdict and verdict.get("pass") is True)
    text = ("VERIFY:" + json.dumps(verdict)) if verdict else "no VERIFY line in the payload output"
    if not ok and res.get("error"):
        text += "\n" + res["error"].rstrip()
    return Result(ok, {"verify": verdict, "job_id": job_id, "status": res.get("status"),
                       "error": res.get("error")}, text)


def cmd_render(args):
    body = {"wait": True, "timeout": 120}
    if args.dir:
        body["render_dir"] = os.path.abspath(args.dir)
    res = ec.call("POST", "/api/export_render", body, timeout=130)
    ok = res.get("status") == "done"
    return Result(ok, {"job": res}, (res.get("result") or {}).get("path") or res.get("error") or "render failed")


# ============================================================================ main
def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="print exactly one JSON object")
    parser = argparse.ArgumentParser(prog="echoes", description="Echoes Driver command line")
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name, fn, help_text):
        p = sub.add_parser(name, parents=[common], help=help_text)
        p.set_defaults(fn=fn)
        return p

    p = add("doctor", cmd_doctor, "check this machine and the driver")
    p.add_argument("--pre-install", action="store_true",
                   help="exit 0 when the only failed checks are those `echoes install` and "
                        "starting Fusion resolve (used by setup/bootstrap)")
    p = add("install", cmd_install, "write config and copy the add-in into Fusion (a modified "
                                     "installed copy is moved to a backup, never deleted)")
    p.add_argument("--families-root", action="append", help="extra families root (repeatable)")
    p.add_argument("--port", type=int)
    group = p.add_mutually_exclusive_group()
    group.add_argument("--no-exec", action="store_true",
                       help="set allow_exec false: /api/exec, `echoes exec` and `echoes verify` are off")
    group.add_argument("--exec", dest="exec_on", action="store_true",
                       help="set allow_exec true (the default on a first install): anything "
                            "with the token can run Python inside Fusion")
    p.add_argument("--no-link", action="store_true", help="write config only")
    p = add("uninstall", cmd_uninstall, "remove the installed add-in copy if unchanged; "
                                         "a modified copy is moved to a backup")
    p.add_argument("--purge", action="store_true", help="also delete the driver's own files in its config directory "
                        "(config, server.json, logs, renders); anything else is left and listed")
    p = add("reload", cmd_reload, "developer tool: refresh the add-in copy and restart the add-in "
                                   "inside the running Fusion (needs exec)")
    p.add_argument("--deadline", type=float, default=60, help="seconds to wait for the new server")
    p.add_argument("--idle-wait", type=float, default=5,
                   help="seconds to wait for running or queued jobs to finish before asking")
    p = add("health", cmd_health, "is the driver up")
    p.add_argument("--wait", type=float, default=0, help="poll up to N seconds")
    add("models", cmd_models, "list model ids")
    p = add("schema", cmd_schema, "show a model's parameter schema")
    p.add_argument("model_id")
    p = add("generate", cmd_generate, "build a model in a driver-owned scratch document")
    p.add_argument("model_id")
    p.add_argument("--set", action="append", help="key=value (value is JSON when it parses)")
    p.add_argument("--params-json", help="JSON object of parameters")
    p.add_argument("--here", action="store_true",
                   help="build in the active document (must be driver-owned) instead of a scratch one")
    p.add_argument("--no-wait", action="store_true")
    p.add_argument("--deadline", type=float, default=900)
    p = add("exec", cmd_exec, "run Python inside Fusion")
    p.add_argument("--code")
    p.add_argument("--file", help="payload file, or - for stdin")
    p.add_argument("--no-wait", action="store_true")
    p.add_argument("--deadline", type=float, default=900)
    p = add("result", cmd_result, "show a job")
    p.add_argument("job_id")
    p = add("verify", cmd_verify, "run <family>/05_tests/verify_<family>.py")
    p.add_argument("family")
    p.add_argument("--deadline", type=float, default=900)
    p.add_argument("--define", action="append",
                   help="NAME=VALUE global for the payload (value is JSON when it parses)")
    p = add("render", cmd_render, "save the viewport as a PNG")
    p.add_argument("--dir")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        result = args.fn(args)
    except (ec.DriverNotRunning, ec.DriverError) as exc:
        result = _driver_error(exc)
    except ec.DriverTimeout as exc:
        result = Result(False, {"error": str(exc)}, "timeout: %s" % exc)
    except (OSError, ValueError) as exc:
        result = Result(False, {"error": str(exc)}, "error: %s" % exc)
    return emit(result, args.json)


if __name__ == "__main__":
    sys.exit(main())
