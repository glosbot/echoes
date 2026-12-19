import json
import pathlib
import shutil
import sys

import pytest

SYSTEM = pathlib.Path(__file__).resolve().parents[2]          # pcb/system (the engine)
REPO = SYSTEM.parents[1]
SYS_REL = "pcb/" + SYSTEM.name                         # == pcbsys.util.SYS_REL
# The S0 capability demo is a design folder beside the engine; the engine tests read its flow,
# sources and dated evidence and fail loudly if it is missing (only its gitignored results/*/work/ may be absent).
DEMO = REPO / "pcb" / "CapabilityDemoPCB"
if str(SYSTEM) not in sys.path:
    sys.path.insert(0, str(SYSTEM))
sys.dont_write_bytecode = True

# ---------------------------------------------------------------------------------------------- toolchain or not
# Many tests drive the pinned toolchain (KiCad, the circuit / step venvs, Java + Freerouting) that
# system/setup/install_tools.ps1 puts on the machine. Two situations, told apart by the file the installer writes
# last-but-one, pcb/.tools/paths.json:
#   - toolchain NOT installed (a plain checkout, CI with only jsonschema + pytest): a test that stops on a missing
#     tool is SKIPPED with the reason, so the remaining results are about the code;
#   - toolchain installed, or ECHOES_PCB_REQUIRE_TOOLCHAIN=1: a missing pinned tool is a FAILURE, as before
#     (an installed machine must never skip its tool tests silently).
# Only failures whose cause is a missing tool are converted (hooks.ToolMissing anywhere in the exception chain);
# every other failure stays a failure. Tests that fail on a missing tool in another way call require_toolchain().
PATHS_JSON = REPO / "pcb" / ".tools" / "paths.json"
INSTALL_HINT = "toolchain not installed (no pcb/.tools/paths.json; run pcb/system/setup/install_tools.ps1)"


def toolchain_required():
    import os
    return PATHS_JSON.is_file() or os.environ.get("ECHOES_PCB_REQUIRE_TOOLCHAIN") == "1"


def require_toolchain(what="the pinned toolchain"):
    """Skip (never fail) when the toolchain was never installed here; a no-op on an installed machine."""
    if not toolchain_required():
        pytest.skip("needs %s: %s" % (what, INSTALL_HINT))


def _missing_tool(exc):
    from pcbsys import hooks
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, hooks.ToolMissing):
            return str(exc)
        exc = exc.__cause__ or exc.__context__
    return None


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    if rep.failed and call.excinfo is not None and not toolchain_required():
        why = _missing_tool(call.excinfo.value)
        if why:
            rep.outcome = "skipped"
            rep.longrepr = (str(item.fspath), item.location[1] or 0, "Skipped: %s: %s" % (INSTALL_HINT, why))


TEMPLATES = {}          # session cache of prepared, committed sandbox repositories (key -> folder); see repo_template


@pytest.fixture(scope="session", autouse=True)
def _template_dir(tmp_path_factory):
    TEMPLATES.clear()
    TEMPLATES["_dir"] = tmp_path_factory.mktemp("templates")
    yield
    TEMPLATES.clear()


def repo_template(key, build):
    """Build an expensive sandbox repository ONCE per session (`build(folder)`: copy files, git init + commit) and
    return its folder. Tests never touch it: each takes its own copy (shutil.copytree), which costs a fraction of
    rebuilding and committing it."""
    if key not in TEMPLATES:
        d = TEMPLATES["_dir"] / key
        build(d)
        TEMPLATES[key] = d
    return TEMPLATES[key]


def populate_sandbox(root):
    for rel in (SYS_REL + "/schemas/limits.schema.json",
                SYS_REL + "/fab_rules/profiles.json",
                SYS_REL + "/fab_rules/parts_source.json",
                SYS_REL + "/templates/limits.example.DemoBoard.json"):
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / rel, dst)
    (root / "pcb/TestBoard").mkdir(parents=True)


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """A throwaway repo root: schema + profiles + templates copied, ECHOES_REPO_ROOT set."""
    root = tmp_path / "repo"
    populate_sandbox(root)
    monkeypatch.setenv("ECHOES_REPO_ROOT", str(root))
    return root


@pytest.fixture
def demo_doc():
    return json.loads((SYSTEM / "templates/limits.example.DemoBoard.json").read_text(encoding="utf-8"))


@pytest.fixture
def sandbox_tools(sandbox):
    """Sandbox that can run the real tools: `.tools` is a junction to the real one (removed first on
    teardown, so no cleanup can recurse into it) and the lock is copied for portable_paths."""
    import os
    import subprocess
    link = sandbox / "pcb/.tools"
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(REPO / "pcb/.tools")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    try:
        shutil.copyfile(REPO / SYS_REL / "toolchain.lock.json",
                        sandbox / SYS_REL / "toolchain.lock.json")
        yield sandbox
    finally:
        if os.path.lexists(link):
            os.rmdir(link)


@pytest.fixture
def sandbox_checkers(sandbox):
    """pcbsys sources copied into the sandbox, so the built-in gate specs find (and fingerprint) their checker
    files; the checker process itself still runs the real package (boot.py of the real system/pcbsys)."""
    shutil.copytree(SYSTEM / "pcbsys", sandbox / SYS_REL / "pcbsys",
                    ignore=shutil.ignore_patterns("__pycache__", "tests"))
    return sandbox


@pytest.fixture(scope="session")
def demo_flow_routed(tmp_path_factory):
    """One routed run of the S0 demo flow (CapabilityDemoPCB/flow.json --route) for the whole session: G3 and the
    layout gates (G4 / G5 / G9) copy its placed and routed boards into their sandboxes (never mutate this run)."""
    from pcbsys import flow
    out = tmp_path_factory.mktemp("flow") / "run"
    rec = flow.run_flow(DEMO / "flow.json", out=out, route=True)
    return out, rec


# Design folders the suite reads as fixtures; a flow run directory under any OTHER design's reports/flow/ belongs to
# a real `pcbsys flow --design <D>` (the manager's, possibly running in parallel with the suite) and is not ours.
SUITE_DESIGNS = frozenset({"CapabilityDemoPCB", "TestBoard1LedPCB"})


def _stray_skidl_files(root=None, suite_designs=SUITE_DESIGNS):
    """SKiDL/KiCad transient files anywhere in pcb except ignored tool/run/build dirs and the
    reports/flow/** run directories of designs the suite does not own."""
    root = pathlib.Path(root) if root is not None else REPO / "pcb"
    skip = {".tools", "flow_runs", "build", "results", "__pycache__"}
    out = set()
    for pat in ("*.erc", "*.log", "*_sklib.py"):
        for f in root.rglob(pat):
            parts = f.relative_to(root).parts
            if skip.intersection(parts):
                continue
            if len(parts) > 3 and parts[1:3] == ("reports", "flow") and parts[0] not in suite_designs:
                continue
            out.add(str(f))
    return out


@pytest.fixture(scope="session", autouse=True)
def no_stray_skidl_files():
    before = _stray_skidl_files()
    yield
    new = sorted(_stray_skidl_files() - before)
    assert not new, "tests left SKiDL/KiCad transient files in the tree: %s" % new
