"""Shared test setup for pcb/system/runner (pcbsys venv pytest, run with -I: sys.path is set here).

Generic part: the runner folder and the engine folder (system, for `pcbsys`) go on sys.path.
pcbrun part: the `pcbrun_sb` fixture builds a throwaway repo (ECHOES_REPO_ROOT) holding a copy of the FixtureBoard
design, and points every external command at fixture stand-ins (no KiCad, no network, no real design touched)."""
import json
import pathlib
import shutil
import sys

import pytest

RUNNER = pathlib.Path(__file__).resolve().parents[1]           # pcb/system/runner
SYSTEM = RUNNER.parent                                          # pcb/system
for _p in (str(SYSTEM), str(RUNNER)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
sys.dont_write_bytecode = True

PCBRUN_FIX = pathlib.Path(__file__).resolve().parent / "fixtures" / "pcbrun"


class PcbrunSandbox:
    def __init__(self, repo, mod, capsys):
        self.repo = repo
        self.pcb = repo / "pcb"
        self.design = self.pcb / "FixtureBoard"
        self.mod = mod
        self.capsys = capsys
        self.gates = {}

    def set_gates(self, gates):
        self.gates = gates
        (self.repo / "fake_pcbsys.json").write_text(json.dumps({"gates": gates}, indent=1), encoding="utf-8")

    def gate_record(self, gate, status="PASS"):
        """A pre-existing gate record folder (for a `gate show` that says PASS current)."""
        d = self.design / "reports" / "gates" / ("20250101_000000_%s" % gate)
        d.mkdir(parents=True, exist_ok=True)
        (d / "record.json").write_text(json.dumps({"gate": gate, "status": status, "exit_code": 0}), encoding="utf-8")
        (d / "inputs.json").write_text(json.dumps({"missing_inputs": [], "missing_checker": []}), encoding="utf-8")
        return "pcb/FixtureBoard/reports/gates/%s/record.json" % d.name

    def calls(self):
        p = self.repo / "fake_pcbsys_calls.log"
        return p.read_text(encoding="utf-8").splitlines() if p.is_file() else []

    def run(self, *argv):
        """(exit code, summary dict | None, stdout) of an in-process pcbrun main."""
        self.capsys.readouterr()
        code = self.mod.main(list(argv))
        out = self.capsys.readouterr().out
        line = [x for x in out.splitlines() if x.startswith("PCBRUN:")]
        info = json.loads(line[-1][len("PCBRUN:"):]) if line else {}
        summ = None
        if info.get("run_dir"):
            summ = json.loads((pathlib.Path(info["run_dir"]) / "summary.json").read_text(encoding="utf-8"))
        return code, summ, out

    @staticmethod
    def stage(summ, name):
        p = pathlib.Path(summ["run_dir"]) / "stages" / ("%s.json" % name)
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


@pytest.fixture
def pcbrun_sb(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    shutil.copytree(PCBRUN_FIX / "FixtureBoard", repo / "pcb" / "FixtureBoard")
    monkeypatch.setenv("ECHOES_REPO_ROOT", str(repo))
    monkeypatch.setenv("PCBRUN_CIRCUIT_PY", sys.executable)
    monkeypatch.setenv("PCBRUN_PCBSYS_PY", sys.executable)
    monkeypatch.setenv("PCBRUN_PCBSYS_BOOT", str(PCBRUN_FIX / "fake_boot.py"))
    monkeypatch.setenv("PCBRUN_KICAD_CLI", str(PCBRUN_FIX / "fake_kicad_cli.py"))
    monkeypatch.setenv("PCBRUN_SKIP_HOOKS_ENV", "1")
    for k in ("FAKE_CIRCUIT_MODE", "FAKE_SCH_MODE"):
        monkeypatch.delenv(k, raising=False)
    import pcbrun
    monkeypatch.setattr(pcbrun, "list_processes", lambda: [])
    sb = PcbrunSandbox(repo, pcbrun, capsys)
    g3 = sb.gate_record("G3")
    sb.set_gates({
        "G1": {"show": {"status": "STALE", "reason": "inputs changed", "gate_input_id": "old",
                        "current_gate_input_id": "new"}, "run_status": "PASS"},
        "G3": {"show": {"status": "PASS", "reason": "ok", "record": g3, "gate_input_id": "g3id",
                        "current_gate_input_id": "g3id"}},
        "G8": {"show": {"status": "NOT_RUN", "reason": "no record"}, "run_status": "PASS",
               "check": str(PCBRUN_FIX / "g8" / "g8_budget_check.json")},
    })
    return sb
