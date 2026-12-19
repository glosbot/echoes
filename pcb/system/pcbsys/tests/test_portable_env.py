"""Portable tool resolution (relocated repo), headless KiCad env on every KiCad call, and the
shared echoes_fab library through the seeded lib tables + ${ECHOES_FAB_3D}."""

import json
import os
import pathlib
import shutil
import subprocess
import tempfile

import pytest

from pcbsys import checks, flow, hooks, rules_check, step_cal

from conftest import DEMO, REPO, SYS_REL, SYSTEM, require_toolchain

LIB = SYSTEM / "libs/fab"
GUI_CFG = pathlib.Path(os.environ.get("APPDATA", "")) / "kicad" / "9.0"


@pytest.fixture(autouse=True)
def real_repo(monkeypatch):
    monkeypatch.setenv("ECHOES_REPO_ROOT", str(REPO))


# ================================================================== relocation

def _junction(link, target):
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def _copy_rel(rel, new_root):
    src, dst = REPO / rel, new_root / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    (shutil.copytree if src.is_dir() else shutil.copyfile)(src, dst)


JUNCTIONS = ("jre", "freerouting", "uv", "venvs", "uv-python", "uv-python-bin")


def _remove_junctions(tools):
    for sub in JUNCTIONS:
        j = tools / sub
        if os.path.lexists(j):
            os.rmdir(j)                              # removes the junction only, never its target


@pytest.fixture
def relocated(monkeypatch):
    """A second checkout at another path (with a space and apostrophe), tools shared by junction,
    the headless KiCad config re-seeded for the new location as the installer would. Created
    outside pytest's basetemp and torn down junctions-first, so no cleanup can reach the real tools."""
    require_toolchain("the installed pcb/.tools tree (it is shared into the second checkout by junction)")
    base = pathlib.Path(tempfile.mkdtemp(prefix="pcbsys_reloc_")).resolve()
    root = base / "Other Place's" / "Echoes2"
    tools = root / "pcb/.tools"
    try:
        tools.mkdir(parents=True)
        for sub in JUNCTIONS:
            _junction(tools / sub, REPO / "pcb/.tools" / sub)
        shutil.copytree(REPO / "pcb/.tools/kicad_config", tools / "kicad_config")
        lock = json.loads((REPO / SYS_REL / "toolchain.lock.json").read_text(encoding="utf-8"))
        for rel in [SYS_REL + "/toolchain.lock.json", SYS_REL + "/calibration",
                    SYS_REL + "/fab_rules", SYS_REL + "/schemas", SYS_REL + "/libs",
                    SYS_REL + "/setup", "pcb/" + lock["demo_validated_by"]["evidence"]]:
            _copy_rel(rel, root)
        for c in lock.get("g0_items_closed", []):
            rel = "pcb/" + c["evidence"]["path"]
            if not (root / rel).exists():
                _copy_rel(rel, root)
        old, new = str(REPO).replace("\\", "/"), str(root).replace("\\", "/")
        for t in ("fp-lib-table", "sym-lib-table"):
            p = tools / "kicad_config/9.0" / t
            p.write_text(p.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
        kc = tools / "kicad_config/9.0/kicad_common.json"
        d = json.loads(kc.read_text(encoding="utf-8"))
        d["environment"]["vars"]["ECHOES_FAB_3D"] = str(root / SYS_REL / "libs/fab/echoes_fab.3dshapes")
        kc.write_text(json.dumps(d, indent=2), encoding="utf-8")
        monkeypatch.setenv("ECHOES_REPO_ROOT", str(root))
        yield root
    finally:
        _remove_junctions(tools)
        shutil.rmtree(base, ignore_errors=True)


def test_relocated_repo_resolves_portable_paths_and_passes_lock(relocated):
    cfg = hooks.tool_config()
    assert cfg["_source"] == "toolchain.lock.json portable_paths"          # no paths.json in the new tree
    for k in ("java", "freerouting_jar", "circuit_python", "step_python", "kicad_config_home"):
        assert hooks._same_path(os.path.commonpath([cfg[k], str(relocated)]), relocated), (k, cfg[k])
    assert hooks.verify_lock() == []


def test_relocated_repo_g0_passes(relocated, tmp_path):
    assert checks.main("G0", "ExampleBoardPCB", str(tmp_path / "ev")) == checks.PASS


def test_stale_paths_json_from_another_repo_is_ignored(relocated):
    shutil.copyfile(REPO / "pcb/.tools/paths.json", relocated / "pcb/.tools/paths.json")
    cfg = hooks.tool_config()
    assert cfg["_source"] == "toolchain.lock.json portable_paths"
    assert any("paths.json ignored" in n for n in cfg["_notes"])
    assert hooks.verify_lock() == []


def test_unseeded_lib_table_for_new_location_fails(relocated):
    p = relocated / "pcb/.tools/kicad_config/9.0/fp-lib-table"
    new = str(relocated).replace("\\", "/")
    p.write_text(p.read_text(encoding="utf-8").replace(new, str(REPO).replace("\\", "/")), encoding="utf-8")
    assert any("fp-lib-table echoes_fab uri" in m for m in hooks.verify_lock())


# ================================================================== KICAD_CONFIG_HOME on every KiCad call

def test_every_kicad_call_uses_headless_config(monkeypatch, tmp_path):
    seen = []
    real_run, real_popen = subprocess.run, subprocess.Popen

    def rec(argv, env):
        if argv and hooks.is_kicad(str(argv[0])):
            seen.append((str(argv[0]), (env or {}).get("KICAD_CONFIG_HOME"), (env or {}).get("ECHOES_FAB_3D")))

    def run(argv, *a, **kw):
        rec(argv, kw.get("env"))
        return real_run(argv, *a, **kw)

    class Popen(real_popen):
        def __init__(self, argv, *a, **kw):
            rec(argv, kw.get("env"))
            super().__init__(argv, *a, **kw)

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(subprocess, "Popen", Popen)
    gui = {p.name: p.stat().st_mtime_ns for p in GUI_CFG.glob("*.json")} if GUI_CFG.is_dir() else {}

    hooks.kicad_version()
    step_cal.measure(1.2, tmp_path / "s")
    pcb = tmp_path / "r" / "b.kicad_pcb"
    pcb.parent.mkdir()
    hooks.run_kicad([hooks.tool("kicad_python"), str(SYSTEM / "pcbsys/kicad_scripts/rule_cases.py"), "base", str(pcb)])
    shutil.copyfile(SYSTEM / "fab_rules/fab_4l_std_1oz_v1.kicad_dru", pcb.with_suffix(".kicad_dru"))
    rules_check.guarded_drc(pcb, SYSTEM / "fab_rules/fab_4l_std_1oz_v1.kicad_dru", tmp_path / "g")
    rec_flow = flow.run_flow(DEMO / "flow.json", out=tmp_path / "flow")
    assert rec_flow["pass"]

    home = hooks.tool_config()["kicad_config_home"]
    fab = hooks.tool_config()["echoes_fab_3d"]
    assert len(seen) >= 10
    bad = [s for s in seen if not (s[1] and hooks._same_path(s[1], home) and s[2] and hooks._same_path(s[2], fab))]
    assert not bad, bad
    after = {p.name: p.stat().st_mtime_ns for p in GUI_CFG.glob("*.json")} if GUI_CFG.is_dir() else {}
    assert after == gui, "owner's GUI KiCad config was touched"


def test_kicad_env_refuses_unseeded_home(monkeypatch, tmp_path):
    (tmp_path / "pcb/.tools").mkdir(parents=True)
    monkeypatch.setenv("ECHOES_REPO_ROOT", str(tmp_path))
    with pytest.raises((hooks.ToolMissing, hooks.UnsafePath)):
        hooks.kicad_env()


# ================================================================== echoes_fab through the seeded tables

@pytest.mark.skipif(not (LIB / "echoes_fab.pretty").is_dir(), reason="library not imported")
def test_echoes_fab_lib_table_and_3d_variable(tmp_path):
    pcb = tmp_path / "j.kicad_pcb"
    r = hooks.run_kicad([hooks.tool("kicad_python"), str(SYSTEM / "pcbsys/kicad_scripts/fab_board.py"),
                         str(LIB / "echoes_fab.pretty"), "SOT-563_L1.6-W1.2-P0.50-LS1.6-BR", str(pcb)])
    assert r.returncode == 0, r.stderr
    r = hooks.run_kicad([hooks.tool("kicad_cli"), "pcb", "drc", "--format", "json", "--severity-all",
                         "-o", str(tmp_path / "d.json"), str(pcb)])
    lib_issues = [v for v in json.loads((tmp_path / "d.json").read_text())["violations"] if v["type"].startswith("lib_")]
    assert not lib_issues, lib_issues                               # echoes_fab resolved via the seeded fp-lib-table
    r = hooks.run_kicad([hooks.tool("kicad_cli"), "pcb", "export", "step", "--force", "-o", str(tmp_path / "j.step"), str(pcb)])
    assert "Adding component U1" in r.stdout + r.stderr
    d = step_cal.read_step(tmp_path / "j.step", tmp_path / "j.json")
    assert d["bbox_all"][5] > 1.5                                  # the part model sits on the 1.2 mm board


@pytest.mark.skipif(not (LIB / "echoes_fab.pretty").is_dir(), reason="library not imported")
def test_without_seeded_table_the_library_is_missing(tmp_path):
    pcb = tmp_path / "j.kicad_pcb"
    hooks.run_kicad([hooks.tool("kicad_python"), str(SYSTEM / "pcbsys/kicad_scripts/fab_board.py"),
                     str(LIB / "echoes_fab.pretty"), "SOT-563_L1.6-W1.2-P0.50-LS1.6-BR", str(pcb)])
    alt = tmp_path / "cfg"
    shutil.copytree(hooks.tool_config()["kicad_config_home"], alt)
    for t in ("fp-lib-table", "sym-lib-table"):
        p = alt / "9.0" / t
        p.write_text("\n".join(l for l in p.read_text(encoding="utf-8").splitlines() if "echoes_fab" not in l),
                     encoding="utf-8")
    env = dict(hooks.kicad_env(), KICAD_CONFIG_HOME=str(alt), ECHOES_FAB_3D=str(tmp_path / "nowhere"))
    subprocess.run([hooks.tool("kicad_cli"), "pcb", "drc", "--format", "json", "--severity-all",
                    "-o", str(tmp_path / "d.json"), str(pcb)], env=env, capture_output=True)
    assert any(v["type"] == "lib_footprint_issues" for v in json.loads((tmp_path / "d.json").read_text())["violations"])
    r = subprocess.run([hooks.tool("kicad_cli"), "pcb", "export", "step", "--force", "-o", str(tmp_path / "k.step"),
                        str(pcb)], env=env, capture_output=True, text=True)
    assert "Could not add 3D model for U1" in r.stdout + r.stderr


# ================================================================== deep locations (long --basetemp, deep repo)

def _deep(tmp_path, n=8):
    d = tmp_path.joinpath(*["deep_directory_level_%02d_xxxxxxxxxxxx" % i for i in range(n)])
    d.mkdir(parents=True)
    return d


def test_long_program_path_is_launched_through_a_short_form(tmp_path):
    """A tool beyond MAX_PATH (a sandbox.tools junction under a long basetemp) failed with WinError 206."""
    import sys
    exe = _deep(tmp_path) / "python_copy_with_a_long_name.exe"
    if not (pathlib.Path(sys.prefix) / "pyvenv.cfg").is_file():
        pytest.skip("needs a virtual environment's launcher (run from pcb/.tools/venvs/pcbsys or any venv)")
    shutil.copyfile(sys.executable, exe)                              # the venv launcher + its pyvenv.cfg
    shutil.copyfile(pathlib.Path(sys.prefix) / "pyvenv.cfg", exe.parent / "pyvenv.cfg")
    assert len(str(exe)) >= hooks.MAX_EXE_PATH
    got = hooks._launchable("pcbsys_python", str(exe))
    assert len(got) < hooks.MAX_EXE_PATH and os.path.samefile(got, exe)
    r = subprocess.run([got, "-c", "print('ok')"], capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip() == "ok"


def test_long_working_directory_gets_a_short_form(tmp_path):
    """The G8 generator runs with cwd = the evidence dir; beyond 247 characters CreateProcess refused it
    (WinError 267)."""
    import sys
    d = _deep(tmp_path)
    assert len(str(d)) >= hooks.MAX_CWD_PATH
    cwd = hooks.launch_cwd(d)
    assert len(cwd) < hooks.MAX_CWD_PATH and os.path.samefile(cwd, d)
    r = subprocess.run([sys.executable, "-c", "import os; open('here.txt', 'w').write(os.getcwd())"], cwd=cwd)
    assert r.returncode == 0 and (d / "here.txt").is_file()
    assert hooks.launch_cwd(tmp_path) == str(tmp_path)                    # short paths pass through unchanged
