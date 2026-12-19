"""KiCad hook tests. Integration tests run the real tools from setup/INTERFACE.md and skip
(with the reason) when a tool is not configured/present."""

import json
import pathlib
import shutil
import subprocess

import pytest

from pcbsys import hooks

from conftest import REPO, SYSTEM, require_toolchain

FIX = pathlib.Path(__file__).resolve().parent / "fixtures"


@pytest.fixture(autouse=True)
def real_repo(monkeypatch):
    monkeypatch.setenv("ECHOES_REPO_ROOT", str(REPO))


def need(key):
    """Tools pinned in toolchain.lock.json must exist: a missing pinned tool FAILS (no skip)."""
    try:
        return hooks.tool(key)
    except hooks.ToolMissing as exc:
        if hooks.load_lock() is not None:
            pytest.fail("pinned tool missing: %s" % exc)
        pytest.skip(str(exc))


def test_missing_tool_raises(monkeypatch, tmp_path):
    monkeypatch.setenv("ECHOES_REPO_ROOT", str(tmp_path))
    monkeypatch.delenv("PCBSYS_KICAD_CLI", raising=False)
    with pytest.raises(hooks.ToolMissing):
        hooks.tool("kicad_cli")


def test_source_netlist_parse_and_compare(tmp_path):
    net = tmp_path / "s.net"
    net.write_text('(export (version "E") (nets (net (code "1") (name "N1") (node (ref "R1") (pin "1")) '
                   '(node (ref "R2") (pin "1"))) (net (code "2") (name "N2") (node (ref "R1") (pin "2")) '
                   '(node (ref "R2") (pin "2")))))', encoding="utf-8")
    src = hooks.source_netlist_pads(net)
    assert src == {"N1": ["R1.1", "R2.1"], "N2": ["R1.2", "R2.2"]}
    assert hooks.compare_connectivity(src, {"A": ["R1.1", "R2.1"], "B": ["R1.2", "R2.2"]})["equal"]
    bad = hooks.compare_connectivity(src, {"A": ["R1.1", "R2.2"], "B": ["R1.2", "R2.1"]})
    assert not bad["equal"] and bad["only_in_source"]


@pytest.fixture(scope="module")
def board(tmp_path_factory):
    import os
    os.environ["ECHOES_REPO_ROOT"] = str(REPO)
    kp = need("kicad_python")
    d = tmp_path_factory.mktemp("kicad")
    pcb = d / "t.kicad_pcb"
    r = hooks.run_kicad([kp, str(FIX / "make_board.py"), str(pcb)], timeout=300)
    assert r.returncode == 0, r.stderr
    return pcb


def test_kicad_version():
    need("kicad_cli")
    r = hooks.kicad_version()
    assert r["exit_code"] == 0 and len(r["stdout"].strip()) == 40


def test_drc_reports_unrouted(board, tmp_path):
    need("kicad_cli")
    r = hooks.drc(board, tmp_path / "drc.json")
    rep = json.loads((tmp_path / "drc.json").read_text(encoding="utf-8"))
    assert r["exit_code"] == 5                          # --exit-code-violations: unrouted present
    assert len(rep["unconnected_items"]) == 2 and r["outputs"]


def test_pcb_render_png(board, tmp_path):
    need("kicad_cli")
    r = hooks.pcb_render_png(board, tmp_path / "top.png", width=320, height=240)
    assert r["exit_code"] == 0
    assert (tmp_path / "top.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_board_nets_match_source(board, tmp_path):
    need("kicad_python")
    r = hooks.board_nets(board, tmp_path / "nets.json")
    assert r["exit_code"] == 0, r["stderr"]
    src = {"N1": ["R1.1", "R2.1"], "N2": ["R1.2", "R2.2"]}
    assert hooks.compare_connectivity(src, r["nets"])["equal"]
    assert not hooks.compare_connectivity({"N1": ["R1.1", "R2.2"], "N2": ["R1.2", "R2.1"]}, r["nets"])["equal"]


def test_schematic_erc_and_exports(tmp_path):
    need("kicad_cli")
    sch = tmp_path / "e.kicad_sch"
    shutil.copyfile(FIX / "empty.kicad_sch", sch)
    assert hooks.erc(sch, tmp_path / "erc.json")["exit_code"] == 0
    assert hooks.sch_export_pdf(sch, tmp_path / "e.pdf")["exit_code"] == 0
    assert (tmp_path / "e.pdf").read_bytes()[:4] == b"%PDF"
    r = hooks.sch_export_svg(sch, tmp_path / "svg")
    assert r["exit_code"] == 0 and any(o["path"].endswith(".svg") for o in r["outputs"])


def test_lock_matches_runtime():
    need("kicad_cli")
    path_rule = set(hooks.check_tool_paths())
    assert [m for m in hooks.verify_lock() if m not in path_rule] == []


def test_lock_paths_follow_c_rule():
    assert hooks.check_tool_paths() == []


def test_lock_mismatch_detected(monkeypatch, tmp_path):
    lock = hooks.load_lock()
    if lock is None:
        pytest.skip("no toolchain.lock.json")
    require_toolchain("kicad-cli (the commit comparison reads the installed binary)")
    lock["tools"]["kicad"]["commit"] = "0" * 40
    p = tmp_path / "lock.json"
    p.write_text(json.dumps(lock), encoding="utf-8")
    monkeypatch.setattr(hooks, "lock_path", lambda: p)
    assert any("commit" in m for m in hooks.verify_lock())


def test_skidl_circuit_venv_runs(tmp_path):
    need("circuit_python")
    script = tmp_path / "c.py"
    script.write_text("import skidl, os\nprint(skidl.__version__, os.environ['KICAD9_SYMBOL_DIR'])\n",
                      encoding="utf-8")
    r = hooks.run_circuit(script)                       # default cwd: a temp dir, never the tree
    assert r["exit_code"] == 0, r["stderr"]
    with pytest.raises(hooks.UnsafePath):
        hooks.run_circuit(script, cwd=SYSTEM)             # the repo tree is refused as SKiDL cwd
    assert r["stdout"].startswith("2.3.0")


def test_g0_check_blocks_on_open_items(capsys, tmp_path):
    from pcbsys import checks
    require_toolchain("the installed tools (G0 compares them with the lock)")
    code = checks.main("G0", "ExampleBoardPCB", str(tmp_path))
    out = capsys.readouterr().out
    if hooks.check_tool_paths():
        assert code == checks.FAIL and "not an absolute Windows path" in out, out   # the owner's C:\c rule
    else:
        assert code == checks.PASS or (code == checks.BLOCKED and hooks.load_lock().get("g0_items_open")), out
    if hooks.load_lock().get("g0_items_open"):
        assert code == checks.BLOCKED and "G0 items open" in out
