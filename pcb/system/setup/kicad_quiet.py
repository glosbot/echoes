"""Silence KiCad 9 GUI first-run / data-collection / update prompts with privacy-preserving values.

OPT-IN: this changes preferences of YOUR OWN GUI KiCad. install_tools.ps1 runs it only when you pass
-ConfigureUserKiCad (default off); the pipeline itself never needs it (headless runs use pcb/.tools/kicad_config).

usage: python kicad_quiet.py <config_dir> --record <install_record.json>     (normally %APPDATA%\\kicad\\9.0)
Run ONLY while KiCad is closed (KiCad rewrites these files on exit); install_tools.ps1 checks that.
Every file it looks at is written to the install record (install_record.py): created (did not exist), replaced (the
old file was first copied to <file>.bak_<stamp>) or untouched (already had the values; not changed, no backup needed).
Undo: python install_record.py undo --record <install_record.json> [--apply]. It deletes only files recorded as
created and restores only recorded backups; an untouched file is never deleted.
Idempotent: a file is rewritten only if a value differs.
  kicad_common.json: do_not_show_again.data_collection_prompt = true  (never asked; stays NOT opted in)
                     do_not_show_again.update_check_prompt   = true
  kicad.json:        system.check_for_kicad_updates = false, system.first_run_shown = true,
                     pcm.check_for_updates = false
A missing file is created with just these keys (KiCad fills in its defaults on first start).
A file that is (or sits behind) a symlink or junction is never read or written: it is reported, left as found,
and the run exits nonzero. Writes use install_record's unique temp files (no fixed temp names here).
Prints QUIET_OK and the list of changed keys.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import install_record  # noqa: E402

WANT = {
    "kicad_common.json": {("do_not_show_again", "data_collection_prompt"): True,
                          ("do_not_show_again", "update_check_prompt"): True},
    "kicad.json": {("system", "check_for_kicad_updates"): False,
                   ("system", "first_run_shown"): True,
                   ("pcm", "check_for_updates"): False},
}


def quiet(base, record_path, stamp=None):
    """Apply WANT under base; every file is recorded (created / replaced with backup / untouched)."""
    stamp = stamp or time.strftime("%Y%m%d_%H%M%S")
    rec = install_record.load(record_path)
    changed, rejected = [], []
    try:
        install_record.ensure_dir(base, rec)
        for name, keys in WANT.items():
            p = os.path.join(base, name)
            try:
                install_record.check_path(p, base)       # never read / write through a link or junction
            except install_record.LinkError as ex:
                rejected.append(str(ex))
                continue
            if os.path.exists(p):
                with open(p, encoding="utf-8") as f:
                    d = json.load(f)
            else:
                d = {}
            diff = [k for k, v in keys.items() if d.get(k[0], {}).get(k[1]) != v]
            if not diff:
                install_record.note_untouched(p, rec, base)
                continue
            install_record.write_file(p, json.dumps(_set(d, keys, diff), indent=2).encode("utf-8"), rec, stamp, base)
            changed += [f"{name}:{sec}.{key}" for (sec, key) in diff]
            install_record.save(record_path, rec)
    finally:
        install_record.save(record_path, rec)
    if rejected:
        raise install_record.LinkError(", ".join(rejected))
    return changed


def _set(d, keys, diff):
    for (sec, key) in diff:
        d.setdefault(sec, {})[key] = keys[(sec, key)]
    return d


def main(argv):
    if len(argv) != 3 or argv[1] != "--record":
        raise SystemExit("usage: python kicad_quiet.py <config_dir> --record <install_record.json>")
    try:
        changed = quiet(argv[0], argv[2])
    except install_record.LinkError as ex:
        print("REJECTED (link or junction, left as found): %s" % ex, file=sys.stderr)
        return 1
    print("QUIET_OK", changed or "no change")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
