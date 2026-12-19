"""Isolated pcbsys launcher: `<pcbsys python> -I -B -X utf8 <pcb>/system/pcbsys/boot.py <command>...`.

Why (SYSTEM_DESIGN 13a, checker isolation): `python -m pcbsys` with cwd / PYTHONPATH at the engine root puts that
folder first on sys.path, so a stray module beside the package (a `json.py` in `system/`, in the cwd or on
PYTHONPATH) is imported instead of the standard library and is fingerprinted by nothing. Under `-I` (implies -E -P
-s) neither the script directory, the cwd, PYTHON* variables nor the user site is on sys.path; this file then
loads the package from its OWN directory by location (never by a sys.path search) and runs `cli.main`.
Every file this imports from the package is fingerprinted by gates.package_rows (boot.py included).

Gate checkers are started this way by `gates.run_gate` (cwd = a fresh temp dir, no PYTHONPATH). `-m pcbsys` stays
available for pytest and development only.
"""

import importlib.util
import pathlib
import sys

PKG = pathlib.Path(__file__).resolve().parent


def load_package():
    """Load (or return the already loaded) pcbsys package from PKG; refuse a different package of that name."""
    have = sys.modules.get("pcbsys")
    if have is not None:
        loc = pathlib.Path(getattr(have, "__file__", "") or "").resolve().parent
        if loc != PKG:
            raise SystemExit("pcbsys boot: a different pcbsys package is already imported (%s != %s)" % (loc, PKG))
        return have
    spec = importlib.util.spec_from_file_location("pcbsys", PKG / "__init__.py",
                                                  submodule_search_locations=[str(PKG)])
    mod = importlib.util.module_from_spec(spec)
    sys.modules["pcbsys"] = mod
    spec.loader.exec_module(mod)
    return mod


def main(argv=None):
    load_package()
    from pcbsys import cli                     # resolved through the package's own __path__ (PKG only)
    return cli.main(argv)


if __name__ == "__main__":
    sys.exit(main())
