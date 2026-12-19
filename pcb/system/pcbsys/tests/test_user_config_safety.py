"""-ConfigureUserKiCad writes outside the repository: every file gets a backup or a record, and undo only removes
what the installer provably created (system/setup/install_record.py, kicad_quiet.py). Temp dirs only."""
import importlib.util
import json
import os
import pathlib
import re
import subprocess

import pytest

SETUP = pathlib.Path(__file__).resolve().parents[2] / "setup"
PCB = SETUP.parents[1]


def _load(name):
    spec = importlib.util.spec_from_file_location("echoes_setup_" + name, SETUP / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


quiet_mod = _load("kicad_quiet")
# The one install_record module object kicad_quiet itself imported and raises from: a second load under another
# name would give a second LinkError class that pytest.raises would not match.
rec_mod = quiet_mod.install_record
assert pathlib.Path(rec_mod.__file__).resolve() == (SETUP / "install_record.py").resolve()


@pytest.fixture(autouse=True)
def _temp_root_has_no_link(request):
    """install_record rejects a link or junction ANYWHERE on a path, drive root included. If this machine's temp
    root sits behind one, every write here would be refused by design: skip rather than weaken the rule."""
    if "tmp_path" not in request.fixturenames:
        return
    tmp = request.getfixturevalue("tmp_path")
    linked = [p for p in rec_mod.path_chain(str(tmp)) if rec_mod.is_link(p)]
    if linked:
        pytest.skip("the pytest temp root lies under a link / junction (%s); install_record refuses such paths"
                    % linked[0])


def _undo(record, apply=True):
    rec = rec_mod.load(str(record))
    lines, rest = rec_mod.undo(rec, apply=apply)
    if apply:
        rec_mod.save(str(record), rest)
    return lines, rest


def _matching_prefs():
    return {"kicad_common.json": {"do_not_show_again": {"data_collection_prompt": True, "update_check_prompt": True},
                                  "mine": 1},
            "kicad.json": {"system": {"check_for_kicad_updates": False, "first_run_shown": True},
                           "pcm": {"check_for_updates": False}, "mine": 2}}


def test_quiet_prefs_already_matching_are_recorded_untouched_and_undo_keeps_them(tmp_path):
    cfg, record = tmp_path / "cfg", tmp_path / "rec.json"
    cfg.mkdir()
    for n, d in _matching_prefs().items():
        (cfg / n).write_text(json.dumps(d), encoding="utf-8")
    before = {n: (cfg / n).read_bytes() for n in _matching_prefs()}
    assert quiet_mod.quiet(str(cfg), str(record)) == []
    ents = rec_mod.load(str(record))["entries"]
    assert {e["action"] for e in ents.values() if e["kind"] == "file"} == {"untouched"}
    _undo(record)
    assert {n: (cfg / n).read_bytes() for n in before} == before     # the user's files survive undo
    assert cfg.is_dir()


def test_quiet_changed_file_is_backed_up_and_undo_restores_it(tmp_path):
    cfg, record = tmp_path / "cfg", tmp_path / "rec.json"
    cfg.mkdir()
    orig = json.dumps({"system": {"check_for_kicad_updates": True}, "mine": 3}).encode()
    (cfg / "kicad.json").write_bytes(orig)
    changed = quiet_mod.quiet(str(cfg), str(record), stamp="S0")
    assert "kicad.json:system.check_for_kicad_updates" in changed
    assert (cfg / "kicad.json.bak_S0").read_bytes() == orig
    assert json.loads((cfg / "kicad.json").read_text())["mine"] == 3
    ents = {os.path.basename(e["path"]): e for e in rec_mod.load(str(record))["entries"].values()}
    assert ents["kicad.json"]["action"] == "replaced"
    assert ents["kicad_common.json"]["action"] == "created"          # was missing
    _undo(record)
    assert (cfg / "kicad.json").read_bytes() == orig
    assert not (cfg / "kicad.json.bak_S0").exists()
    assert not (cfg / "kicad_common.json").exists()                  # only the file the tool created is gone
    assert cfg.is_dir()                                              # a folder that existed is never removed


def test_rerun_keeps_the_first_record_so_undo_stays_exact(tmp_path):
    cfg, record = tmp_path / "new" / "cfg", tmp_path / "rec.json"
    quiet_mod.quiet(str(cfg), str(record))
    assert quiet_mod.quiet(str(cfg), str(record)) == []              # second run: values match, nothing written
    ents = rec_mod.load(str(record))["entries"]
    assert {e["action"] for e in ents.values()} == {"created"}       # still recorded as created, not "untouched"
    _undo(record)
    assert not (tmp_path / "new").exists()                           # created folders removed once empty


def test_undo_keeps_a_file_changed_since_install_and_dry_run_changes_nothing(tmp_path):
    cfg, record = tmp_path / "cfg", tmp_path / "rec.json"
    quiet_mod.quiet(str(cfg), str(record))
    (cfg / "kicad.json").write_text('{"edited": "by the user"}', encoding="utf-8")
    lines, _ = _undo(record, apply=False)
    assert (cfg / "kicad_common.json").exists()                     # dry run
    lines, rest = _undo(record)
    assert any(ln.startswith("KEEP (changed since install)") for ln in lines)
    assert (cfg / "kicad.json").read_text() == '{"edited": "by the user"}'
    assert not (cfg / "kicad_common.json").exists()
    assert cfg.is_dir() and len(rest["entries"]) == 2                # the kept file and its (non-empty) folder


def test_plugin_copy_never_overwrites_silently(tmp_path):
    src, dst, record = tmp_path / "src", tmp_path / "plugins" / "fabrication_toolkit", tmp_path / "rec.json"
    (src / "sub").mkdir(parents=True)
    (src / "a.py").write_bytes(b"new a")
    (src / "same.py").write_bytes(b"same")
    (src / "sub" / "c.py").write_bytes(b"new c")
    dst.mkdir(parents=True)
    (dst / "a.py").write_bytes(b"user a")
    (dst / "same.py").write_bytes(b"same")
    (dst / "user_only.txt").write_bytes(b"keep me")
    rec = rec_mod.load(str(record))
    res = dict((os.path.basename(p), a) for p, a in rec_mod.copy_tree(str(src), str(dst), rec, stamp="S"))
    rec_mod.save(str(record), rec)
    assert res == {"a.py": "replaced", "same.py": "unchanged", "c.py": "created"}
    assert (dst / "a.py.bak_S").read_bytes() == b"user a" and (dst / "a.py").read_bytes() == b"new a"
    _undo(record)
    assert (dst / "a.py").read_bytes() == b"user a"
    assert (dst / "same.py").read_bytes() == b"same"                 # identical before: recorded untouched, kept
    assert (dst / "user_only.txt").read_bytes() == b"keep me"
    assert not (dst / "sub").exists()                                # created by the copy, empty after undo
    assert not (dst / "a.py.bak_S").exists()


def test_backup_never_overwrites_an_existing_backup(tmp_path):
    f, record = tmp_path / "x.json", tmp_path / "rec.json"
    f.write_bytes(b"v1")
    (tmp_path / "x.json.bak_S").write_bytes(b"older backup")
    rec = rec_mod.load(str(record))
    rec_mod.write_file(str(f), b"v2", rec, stamp="S")
    assert (tmp_path / "x.json.bak_S").read_bytes() == b"older backup"
    assert (tmp_path / "x.json.bak_S_1").read_bytes() == b"v1"


is_link_path = rec_mod.is_link


def _symlink_or_skip(target, link, is_dir=False):
    try:
        os.symlink(str(target), str(link), target_is_directory=is_dir)
    except (OSError, NotImplementedError) as ex:
        pytest.skip("symlink creation refused by the OS (%s)" % ex)


def _dir_link_or_skip(target, link):
    """A directory symlink, else a Windows junction, else skip."""
    try:
        os.symlink(str(target), str(link), target_is_directory=True)
        return
    except (OSError, NotImplementedError) as sym_ex:
        if os.name != "nt":
            pytest.skip("directory symlink refused by the OS (%s)" % sym_ex)
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True)
        if r.returncode != 0 or not link.exists():
            pytest.skip("neither a directory symlink (%s) nor a junction (%s) could be made" % (sym_ex, r.stderr))


def test_preexisting_temp_named_files_survive_byte_identical(tmp_path):
    dst, record = tmp_path / "x.json", tmp_path / "rec.json"
    dst.write_bytes(b"v1")
    decoys = {tmp_path / "x.json.echoes_tmp": b"user file A", tmp_path / "rec.json.tmp": b"user file B"}
    for p, b in decoys.items():
        p.write_bytes(b)
    rec = rec_mod.load(str(record))
    assert rec_mod.write_file(str(dst), b"v2", rec, stamp="S") == "replaced"
    rec_mod.save(str(record), rec)
    assert dst.read_bytes() == b"v2" and rec_mod.load(str(record))["entries"]
    assert {p: p.read_bytes() for p in decoys} == decoys
    leftovers = sorted(p.name for p in tmp_path.iterdir())
    assert leftovers == ["rec.json", "rec.json.tmp", "x.json", "x.json.bak_S", "x.json.echoes_tmp"]


def test_symlinked_destination_file_is_rejected_and_target_untouched(tmp_path):
    outside, cfg, record = tmp_path / "outside.json", tmp_path / "cfg", tmp_path / "rec.json"
    cfg.mkdir()
    outside.write_bytes(b"not yours")
    _symlink_or_skip(outside, cfg / "kicad.json")
    with pytest.raises(rec_mod.LinkError):
        rec_mod.write_file(str(cfg / "kicad.json"), b"new", rec_mod.load(str(record)), stamp="S", base=str(cfg))
    with pytest.raises(rec_mod.LinkError):                       # kicad_quiet uses the same check, reads nothing
        quiet_mod.quiet(str(cfg), str(record), stamp="S")
    assert outside.read_bytes() == b"not yours"
    assert os.path.islink(cfg / "kicad.json")
    assert not list(cfg.glob("kicad.json.bak_*"))
    assert json.loads((cfg / "kicad_common.json").read_text())   # the unlinked file was still handled
    src = tmp_path / "src"
    src.mkdir()
    (src / "kicad.json").write_bytes(b"plugin")
    assert rec_mod.main(["copy-tree", str(src), str(cfg), "--record", str(record)]) == 1
    assert outside.read_bytes() == b"not yours" and os.path.islink(cfg / "kicad.json")


def test_linked_directory_component_is_rejected(tmp_path):
    real, dst, record = tmp_path / "real", tmp_path / "plugins", tmp_path / "rec.json"
    (real).mkdir()
    (real / "c.py").write_bytes(b"theirs")
    dst.mkdir()
    _dir_link_or_skip(real, dst / "sub")
    src = tmp_path / "src"
    (src / "sub").mkdir(parents=True)
    (src / "sub" / "c.py").write_bytes(b"new c")
    (src / "a.py").write_bytes(b"new a")
    rec = rec_mod.load(str(record))
    res = rec_mod.copy_tree(str(src), str(dst), rec, stamp="S")
    assert ("rejected" in dict((os.path.basename(p), a) for p, a in res).values())
    assert (real / "c.py").read_bytes() == b"theirs" and sorted(os.listdir(real)) == ["c.py"]
    assert (dst / "a.py").read_bytes() == b"new a"                  # the rest of the copy still ran
    assert rec_mod.main(["copy-tree", str(src), str(dst), "--record", str(record)]) == 1
    assert sorted(os.listdir(real)) == ["c.py"]


def test_source_tree_links_are_never_followed(tmp_path):
    secret, src, dst = tmp_path / "secret", tmp_path / "src", tmp_path / "dst"
    secret.mkdir()
    (secret / "key.txt").write_bytes(b"private")
    src.mkdir()
    (src / "ok.py").write_bytes(b"ok")
    _dir_link_or_skip(secret, src / "leak")
    res = rec_mod.copy_tree(str(src), str(dst), rec_mod.load(str(tmp_path / "rec.json")), stamp="S")
    assert (str(src / "leak"), "rejected") in res
    assert not (dst / "leak").exists() and (dst / "ok.py").read_bytes() == b"ok"


def test_undo_refuses_a_destination_that_became_a_link(tmp_path):
    cfg, record, outside = tmp_path / "cfg", tmp_path / "rec.json", tmp_path / "outside.json"
    quiet_mod.quiet(str(cfg), str(record))
    outside.write_bytes(b"elsewhere")
    os.remove(cfg / "kicad.json")
    _symlink_or_skip(outside, cfg / "kicad.json")
    lines, rest = _undo(record)
    assert any(ln.startswith("REFUSED") and "kicad.json" in ln for ln in lines)
    assert outside.read_bytes() == b"elsewhere" and os.path.islink(cfg / "kicad.json")
    assert not (cfg / "kicad_common.json").exists()                  # the unlinked entry was still undone
    assert any(e["path"].endswith("kicad.json") for e in rest["entries"].values())
    assert rec_mod.main(["undo", "--record", str(record), "--apply"]) == 1


def test_undo_refuses_a_folder_that_became_a_junction(tmp_path):
    """The installed folder is swapped for a link to a folder holding byte-identical files: undo must not delete
    through it (the files there are not the installer's)."""
    cfg, record, moved = tmp_path / "cfg", tmp_path / "rec.json", tmp_path / "moved"
    quiet_mod.quiet(str(cfg), str(record))
    os.rename(cfg, moved)
    _dir_link_or_skip(moved, cfg)
    before = {p.name: p.read_bytes() for p in moved.iterdir()}
    lines, rest = _undo(record)
    assert lines and all(ln.startswith("REFUSED") for ln in lines)
    assert {p.name: p.read_bytes() for p in moved.iterdir()} == before
    assert is_link_path(cfg) and len(rest["entries"]) == len(rec_mod.load(str(record))["entries"]) == 3
    assert rec_mod.main(["undo", "--record", str(record), "--apply"]) == 1
    assert {p.name: p.read_bytes() for p in moved.iterdir()} == before


def test_undo_refuses_a_junction_above_the_recorded_base(tmp_path):
    """The plugin folder's PARENT (above the recorded base) is swapped for a junction to another installation with
    byte-identical files: undo --apply must refuse, exit nonzero and leave those files intact."""
    if os.name != "nt":
        pytest.skip("directory junctions are a Windows feature")
    src, plugins, record = tmp_path / "src", tmp_path / "plugins", tmp_path / "rec.json"
    (src / "sub").mkdir(parents=True)
    files = {"a.py": b"plugin a", "sub/c.py": b"plugin c"}
    for rel, data in files.items():
        (src / rel).write_bytes(data)
    plugins.mkdir()
    assert rec_mod.main(["copy-tree", str(src), str(plugins / "kit"), "--record", str(record)]) == 0
    os.rename(plugins, tmp_path / "plugins_aside")
    other = tmp_path / "other_install"
    for rel, data in files.items():
        (other / "kit" / rel).parent.mkdir(parents=True, exist_ok=True)
        (other / "kit" / rel).write_bytes(data)
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(plugins), str(other)], capture_output=True, text=True)
    if r.returncode != 0 or not rec_mod.is_link(str(plugins)):
        pytest.skip("directory junction could not be created (%s)" % (r.stderr or r.stdout).strip())
    try:
        assert rec_mod.main(["undo", "--record", str(record), "--apply"]) == 1
        assert {rel: (other / "kit" / rel).read_bytes() for rel in files} == files
        assert (other / "kit" / "sub").is_dir()
        lines, _ = rec_mod.undo(rec_mod.load(str(record)), apply=False)
        assert lines and all(ln.startswith("REFUSED") for ln in lines)
    finally:
        os.rmdir(plugins)                                            # removes the junction only, never its target
    assert {rel: (other / "kit" / rel).read_bytes() for rel in files} == files


def test_check_path_rejects_every_ancestor_link(tmp_path):
    """A link above the base is rejected too, whatever base the caller passes."""
    real, linked = tmp_path / "real", tmp_path / "linked"
    (real / "base" / "deep").mkdir(parents=True)
    _dir_link_or_skip(real, linked)
    target = linked / "base" / "deep" / "f.txt"
    for base in (None, linked / "base", linked / "base" / "deep"):
        with pytest.raises(rec_mod.LinkError):
            rec_mod.check_path(str(target), str(base) if base else None)
    rec_mod.check_path(str(real / "base" / "deep" / "f.txt"), str(real / "base"))   # no link: accepted


def _dotdot(*parts):
    """A path string that keeps a raw `..` component (pathlib would keep it too, but be explicit)."""
    return os.path.join(*[str(p) for p in parts])


def test_dotdot_in_destination_is_refused_and_nothing_written_or_backed_up(tmp_path):
    src, record = tmp_path / "src.txt", tmp_path / "rec.json"
    src.write_bytes(b"new")
    dst = _dotdot(tmp_path, "sub", "..", "x.txt")
    assert rec_mod.main(["copy-missing", str(src), dst, "--record", str(record)]) == 1
    assert rec_mod.main(["copy-tree", str(tmp_path), _dotdot(tmp_path, "sub", "..", "kit"),
                         "--record", str(record)]) == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["src.txt"]    # no file, folder, backup or record
    (tmp_path / "x.txt").write_bytes(b"user x")
    rec = rec_mod.load(str(record))
    for call in (lambda: rec_mod.write_file(dst, b"new", rec, stamp="S"),
                 lambda: rec_mod.copy_missing(str(src), dst, rec),
                 lambda: rec_mod.copy_tree(str(tmp_path), _dotdot(tmp_path, "sub", "..", "kit"), rec, stamp="S"),
                 lambda: rec_mod.save(_dotdot(tmp_path, "sub", "..", "rec2.json"), rec)):
        with pytest.raises(rec_mod.PathError):
            call()
    assert rec["entries"] == {}
    assert (tmp_path / "x.txt").read_bytes() == b"user x"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["src.txt", "x.txt"]


def test_dotdot_in_source_is_refused(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "a.txt").write_bytes(b"a")
    record, dst = tmp_path / "rec.json", tmp_path / "out"
    bad_file = _dotdot(tmp_path, "data", "..", "data", "a.txt")
    bad_dir = _dotdot(tmp_path, "data", "..", "data")
    assert rec_mod.main(["copy-missing", bad_file, str(dst / "a.txt"), "--record", str(record)]) == 1
    assert rec_mod.main(["copy-tree", bad_dir, str(dst), "--record", str(record)]) == 1
    rec = rec_mod.load(str(record))
    with pytest.raises(rec_mod.PathError):
        rec_mod.copy_missing(bad_file, str(dst / "a.txt"), rec)
    with pytest.raises(rec_mod.PathError):
        rec_mod.copy_tree(bad_dir, str(dst), rec, stamp="S")
    assert not dst.exists() and not record.exists() and rec["entries"] == {}


def test_undo_refuses_a_record_entry_with_dotdot(tmp_path):
    record, x = tmp_path / "rec.json", tmp_path / "x.txt"
    (tmp_path / "sub").mkdir()
    rec = rec_mod.load(str(record))
    assert rec_mod.write_file(str(x), b"installed", rec, stamp="S") == "created"
    (k, e), = [(k, e) for k, e in rec["entries"].items() if e["kind"] == "file"]
    e["path"] = _dotdot(tmp_path, "sub", "..", "x.txt")              # a tampered entry: same bytes, `..` path
    rec_mod.save(str(record), rec)
    lines, rest = _undo(record)
    assert any(ln.startswith("REFUSED") and ".." in ln for ln in lines)
    assert x.read_bytes() == b"installed"                            # not acted on
    assert k in rest["entries"]
    assert rec_mod.main(["undo", "--record", str(record), "--apply"]) == 1
    assert x.read_bytes() == b"installed"
    assert rec_mod.main(["undo", "--record", _dotdot(tmp_path, "sub", "..", "rec.json"), "--apply"]) == 1
    assert x.read_bytes() == b"installed"


def _drive_relative(tmp_path, tail):
    """`<drive>:<tail>` with no separator after the drive: Windows resolves it against that drive's current folder."""
    return os.path.splitdrive(str(tmp_path))[0] + tail


def test_drive_relative_destination_is_refused_and_nothing_written(tmp_path, monkeypatch):
    """`C:..\\x.txt` has no separator after the drive, so a plain split never sees its `..`; it resolves against the
    process's current folder on that drive. Refused outright (as is `C:x.txt`), before anything is written."""
    if os.name != "nt" or not os.path.splitdrive(str(tmp_path))[0].endswith(":"):
        pytest.skip("drive-relative paths (`C:..\\x`) exist only on Windows drive-letter paths")
    sub, src, record = tmp_path / "sub", tmp_path / "src.txt", tmp_path / "rec.json"
    sub.mkdir()
    src.write_bytes(b"new")
    monkeypatch.chdir(sub)                                              # `C:..\\x.txt` now means tmp_path/x.txt
    for dst in (_drive_relative(tmp_path, "..\\x.txt"), _drive_relative(tmp_path, "x.txt")):
        assert rec_mod.main(["copy-missing", str(src), dst, "--record", str(record)]) == 1
        assert rec_mod.main(["copy-tree", str(sub), dst, "--record", str(record)]) == 1
        assert rec_mod.main(["undo", "--record", dst]) == 1
        rec = rec_mod.load(str(record))
        for call in (lambda: rec_mod.write_file(dst, b"new", rec, stamp="S"),
                     lambda: rec_mod.copy_missing(str(src), dst, rec),
                     lambda: rec_mod.copy_missing(dst, str(tmp_path / "y.txt"), rec)):
            with pytest.raises(rec_mod.PathError):
                call()
        assert rec["entries"] == {}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["src.txt", "sub"] and not list(sub.iterdir())


def test_windows_dot_and_space_components_are_refused(tmp_path):
    if os.name != "nt":
        pytest.skip("Windows strips trailing spaces from a path component; on POSIX `.. ` is an ordinary name")
    for bad in (_dotdot(tmp_path, "sub", ".. ", "x.txt"), _dotdot(tmp_path, "sub", "..   ", "x.txt"),
                _dotdot(tmp_path, "sub", ".. .", "x.txt"), _dotdot(tmp_path, "sub", "...", "x.txt"),
                _dotdot(tmp_path, "sub", ". .", "x.txt")):
        with pytest.raises(rec_mod.PathError):
            rec_mod.reject_dotdot(bad)
    for ok in (_dotdot(tmp_path, "sub", ".", "x.txt"), _dotdot(tmp_path, "sub", "..x", "x.txt")):
        rec_mod.reject_dotdot(ok)


def test_drive_relative_string_is_harmless_on_posix(tmp_path, monkeypatch):
    """On POSIX `C:..\\x.txt` is one ordinary file name in the current folder: no drive, no `..` component."""
    if os.name == "nt":
        pytest.skip("POSIX only; Windows refuses drive-relative paths (see the Windows test)")
    monkeypatch.chdir(tmp_path)
    rec = rec_mod.load(str(tmp_path / "rec.json"))
    assert rec_mod.write_file("C:..\\x.txt", b"new", rec, stamp="S") == "created"
    assert (tmp_path / "C:..\\x.txt").read_bytes() == b"new"


def test_undo_refuses_a_drive_relative_created_entry_and_the_file_survives(tmp_path, monkeypatch):
    if os.name != "nt" or not os.path.splitdrive(str(tmp_path))[0].endswith(":"):
        pytest.skip("drive-relative paths (`C:..\\x`) exist only on Windows drive-letter paths")
    record, x, sub = tmp_path / "rec.json", tmp_path / "x.txt", tmp_path / "sub"
    sub.mkdir()
    rec = rec_mod.load(str(record))
    assert rec_mod.write_file(str(x), b"installed", rec, stamp="S") == "created"
    (k, e), = [(k, e) for k, e in rec["entries"].items() if e["kind"] == "file"]
    e["path"] = _drive_relative(tmp_path, "..\\x.txt")              # tampered: resolves to x.txt from `sub`
    rec_mod.save(str(record), rec)
    monkeypatch.chdir(sub)
    lines, rest = _undo(record)
    assert any(ln.startswith("REFUSED") and "drive-relative" in ln for ln in lines), lines
    assert x.read_bytes() == b"installed" and k in rest["entries"]
    assert rec_mod.main(["undo", "--record", str(record), "--apply"]) == 1
    assert x.read_bytes() == b"installed"


def test_undo_refuses_an_untouched_entry_with_dotdot(tmp_path):
    record, x = tmp_path / "rec.json", tmp_path / "x.txt"
    (tmp_path / "sub").mkdir()
    x.write_bytes(b"user")
    rec = rec_mod.load(str(record))
    rec_mod.note_untouched(str(x), rec)
    (k, e), = rec["entries"].items()
    assert e["action"] == "untouched"
    e["path"] = _dotdot(tmp_path, "sub", "..", "x.txt")               # tampered, but never deleted either way
    rec_mod.save(str(record), rec)
    lines, rest = _undo(record)
    assert any(ln.startswith("REFUSED") and ".." in ln for ln in lines), lines
    assert not any(ln.startswith("untouched") for ln in lines)
    assert k in rest["entries"] and x.read_bytes() == b"user"
    assert rec_mod.main(["undo", "--record", str(record)]) == 1
    assert rec_mod.main(["undo", "--record", str(record), "--apply"]) == 1
    assert k in rec_mod.load(str(record))["entries"] and x.read_bytes() == b"user"


def test_symlink_dotdot_destination_is_refused_posix_audit_sequence(tmp_path, monkeypatch):
    """The audit sequence: `alias` -> other/child; `alias/../cfg/x.txt` resolves to other/cfg on the filesystem but
    abspath() collapses it to work/cfg. Refused before either location is checked or written."""
    if os.name == "nt":
        pytest.skip("POSIX path semantics (`link/..` resolves through the link); Windows collapses `..` lexically")
    work, other = tmp_path / "work", tmp_path / "other"
    work.mkdir()
    (other / "child").mkdir(parents=True)
    (work / "src.txt").write_bytes(b"payload")
    _symlink_or_skip(other / "child", work / "alias", is_dir=True)
    monkeypatch.chdir(work)
    assert rec_mod.main(["copy-missing", "src.txt", "alias/../cfg/x.txt", "--record", "rec.json"]) == 1
    assert not (work / "cfg").exists() and not (other / "cfg").exists()
    assert not (work / "rec.json").exists()
    assert sorted(p.name for p in work.iterdir()) == ["alias", "src.txt"]
    assert sorted(p.name for p in other.iterdir()) == ["child"] and not list((other / "child").iterdir())


def test_mid_copy_failure_leaves_earlier_replacement_recorded_and_undoable(tmp_path, monkeypatch):
    src, dst, record = tmp_path / "src", tmp_path / "dst", tmp_path / "rec.json"
    src.mkdir()
    dst.mkdir()
    (src / "a.py").write_bytes(b"new a")
    (src / "b.py").write_bytes(b"new b")
    (dst / "a.py").write_bytes(b"user a")
    (dst / "b.py").write_bytes(b"user b")
    real_write = rec_mod.atomic_write

    def failing(path, data):
        if os.path.basename(path) == "b.py":
            raise OSError("disk full (simulated)")
        return real_write(path, data)

    monkeypatch.setattr(rec_mod, "atomic_write", failing)
    with pytest.raises(OSError):
        rec_mod.main(["copy-tree", str(src), str(dst), "--record", str(record)])
    monkeypatch.undo()
    assert (dst / "a.py").read_bytes() == b"new a" and (dst / "b.py").read_bytes() == b"user b"
    assert not list(dst.glob("b.py.bak_*"))                          # the failed write left no stray backup
    ents = {os.path.basename(e["path"]): e for e in rec_mod.load(str(record))["entries"].values()}
    assert ents["a.py"]["action"] == "replaced" and "b.py" not in ents
    _undo(record)
    assert (dst / "a.py").read_bytes() == b"user a" and (dst / "b.py").read_bytes() == b"user b"
    assert not list(dst.glob("*.bak_*"))


def test_installer_and_docs_route_user_writes_through_the_record():
    """Static check (no PowerShell harness): the GUI plugin dir and %APPDATA% are written only via install_record."""
    ps = (SETUP / "install_tools.ps1").read_text(encoding="utf-8")
    assert not re.search(r"Copy-Item[^\n]*\$FtGui", ps)
    assert not re.search(r"Copy-Item[^\n]*\$UserCfg", ps)
    assert re.search(r"\$RecordPy copy-tree[^\n]*\$FtGui --record \$UserRecord", ps)
    assert re.search(r"kicad_quiet\.py'\) \$UserCfg --record \$UserRecord", ps)
    for doc in (PCB / "README.md", SETUP / "SETUP.md", SETUP / "kicad_quiet.py"):
        t = doc.read_text(encoding="utf-8")
        assert "delete the folder" not in t and "can be deleted" not in t, doc
        assert re.search(r"install_record\.py\"? undo --record", t), doc
