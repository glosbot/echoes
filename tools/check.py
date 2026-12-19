"""One command to check your checkout. Standard library only, no Fusion needed.

    python tools/check.py          quick: the checks that protect users (about 20 seconds)
    python tools/check.py --all    everything in tests/ (about a minute)

Quick covers: hash-bound files are intact, the driver never touches a document it does not
own, install and uninstall, the server's token / host / exec guards, and the hello_box example.
Both modes also run the inventory page tests with node when node is on PATH (else: skip line).
"""
import os
import shutil
import subprocess
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Slower classes (real sockets, timeouts, model discovery). Still run by --all and by CI.
SLOW = {"DoctorTests", "LiveCliTests", "LiveClientTests", "ExecTests", "HttpHardeningTests",
        "JobQueueTests", "DocumentsAndFocusRouteTests", "RenderTests", "SlowClientTests",
        "ReloadCliTests"}


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def main():
    run_all = "--all" in sys.argv[1:]
    t0 = time.time()
    integrity = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "tools", "check_integrity.py")],
                               capture_output=True, text=True)
    last = (integrity.stdout.strip().splitlines() or ["(no output)"])[-1]
    print(("ok    " if integrity.returncode == 0 else "FAIL  ") + "integrity   " + last)
    if integrity.returncode != 0:
        print(integrity.stdout)
    tests = list(flatten(unittest.defaultTestLoader.discover(os.path.join(ROOT, "tests"), top_level_dir=os.path.join(ROOT, "tests"))))
    broken = [t for t in tests if type(t).__name__ == "_FailedTest"]
    if not run_all:
        tests = [t for t in tests if type(t).__name__ not in SLOW]
    if not tests or broken:
        print("FAIL  tests       none collected" if not tests else "FAIL  tests       %d test file(s) failed to import" % len(broken))
        return 1
    result = unittest.TextTestRunner(verbosity=0, stream=open(os.devnull, "w")).run(unittest.TestSuite(tests))
    bad = result.failures + result.errors
    print(("ok    " if not bad else "FAIL  ") + "tests       %d run, %d failed, %d skipped%s"
          % (result.testsRun, len(bad), len(result.skipped), "" if run_all else "  (quick set; --all runs everything)"))
    for test, trace in bad:
        print("\n--- %s\n%s" % (test.id(), trace))
    node = shutil.which("node")
    inventory_ok = True
    if node is None:
        print("skip  inventory   node not found")
    else:
        inv = subprocess.run([node, "--test", os.path.join("tests", "test_inventory.cjs")],
                             cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        inventory_ok = inv.returncode == 0
        lines = [ln.lstrip("\u2139# ").strip() for ln in inv.stdout.splitlines()]
        summary = [ln for ln in lines if ln.startswith(("pass ", "fail "))]
        print(("ok    " if inventory_ok else "FAIL  ") + "inventory   node --test: " + (", ".join(summary) or "(no summary)"))
        if not inventory_ok:
            print((inv.stdout + inv.stderr).encode("ascii", "replace").decode("ascii"))
    ok = integrity.returncode == 0 and not bad and inventory_ok
    print("CHECK:{\"pass\": %s, \"seconds\": %.0f}" % ("true" if ok else "false", time.time() - t0))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
