"""Fallback test runner for the TE Sign v3 T1-T3 core (used only if pytest is
absent). Prefer `python -m pytest 05_tests/ -q`. This runner applies the same
adsk-stub + sys.path wiring conftest.py does, then imports each test module and
runs every top-level `test_*` function, handling `pytest.raises` + `parametrize`
the minimal way these tests use them.
"""
import importlib
import os
import sys
import traceback

# Reuse conftest's stub + path wiring by importing it (it runs at import time).
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import conftest  # noqa: F401,E402


def _run():
    # Provide a tiny pytest shim if pytest is missing (raises / parametrize / approx).
    try:
        import pytest  # noqa: F401
        have_pytest = True
    except ImportError:
        have_pytest = False

    if have_pytest:
        import pytest
        raise SystemExit(pytest.main(["-q", os.path.dirname(__file__)]))

    # --- minimal shim path (pytest truly absent) ---------------------------
    import contextlib
    import types

    shim = types.ModuleType("pytest")

    @contextlib.contextmanager
    def _raises(exc):
        raised = {}
        try:
            yield raised
            raise AssertionError(f"DID NOT RAISE {exc}")
        except exc as e:
            raised["value"] = e

    def _param(argnames, argvalues):
        def deco(fn):
            fn._params = (argnames, argvalues)
            return fn
        return deco

    shim.raises = _raises
    shim.mark = types.SimpleNamespace(parametrize=_param)
    sys.modules["pytest"] = shim

    modules = ["test_stack", "test_walls", "test_dowels", "test_fasteners"]
    passed = failed = 0
    for mname in modules:
        m = importlib.import_module(mname)
        for name in dir(m):
            if not name.startswith("test_"):
                continue
            fn = getattr(m, name)
            params = getattr(fn, "_params", None)
            calls = []
            if params:
                argnames, argvalues = params
                names = [s.strip() for s in argnames.split(",")]
                for val in argvalues:
                    if len(names) == 1:
                        calls.append((val,))
                    else:
                        calls.append(tuple(val))
            else:
                calls.append(())
            for args in calls:
                try:
                    fn(*args)
                    passed += 1
                except Exception:
                    failed += 1
                    print(f"FAIL {mname}.{name}{args}")
                    traceback.print_exc()
    print(f"\n{passed} passed, {failed} failed")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    _run()
