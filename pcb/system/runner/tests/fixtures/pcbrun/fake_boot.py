"""pcbrun fixture: a stand-in for pcbsys boot.py (status / gate show / gate run / parts-snapshot / preview).

Behaviour from <ECHOES_REPO_ROOT>/fake_pcbsys.json:
  {"gates": {"G1": {"show": {...gate show json...}, "run_status": "PASS", "run_exit": 0,
                    "check": "<abs path of a g8_budget_check.json>", "inputs": "<abs path of an inputs.json>"}}}
State (gate records written by `gate run`) in fake_pcbsys_state.json; every call is appended to fake_pcbsys_calls.log.
Never touches anything outside ECHOES_REPO_ROOT."""
import json
import os
import pathlib
import shutil
import sys

REPO = pathlib.Path(os.environ["ECHOES_REPO_ROOT"])
CFG = REPO / "fake_pcbsys.json"
STATE = REPO / "fake_pcbsys_state.json"
LOG = REPO / "fake_pcbsys_calls.log"


def load(p, default):
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else default


def main(argv):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(" ".join(argv) + "\n")
    cfg, state = load(CFG, {"gates": {}}), load(STATE, {})
    if argv[0] == "status":
        print("design %s  pcbsys fake\nstages:\n  S3 fixture" % argv[1])
        return 0
    if argv[0] == "parts-snapshot":
        print("fixture parts snapshot")
        return 0
    if argv[0] == "gate":
        action, gate = argv[1], argv[2]
        design = argv[argv.index("--design") + 1]
        g = cfg["gates"].get(gate, {"show": {"status": "NOT_RUN", "reason": "no record"}})
        if action == "show":
            e = dict(state.get(gate) or g["show"], id=gate)
            print(json.dumps(e, indent=1))
            return 0 if e["status"] == "PASS" else 1
        n = len(list((REPO / "pcb" / design / "reports" / "gates").glob("*"))) \
            if (REPO / "pcb" / design / "reports" / "gates").is_dir() else 0
        gdir = REPO / "pcb" / design / "reports" / "gates" / ("20260101_%06d_%s" % (n, gate))
        gdir.mkdir(parents=True)
        status = g.get("run_status", "PASS")
        ec = g.get("run_exit", 0 if status == "PASS" else 1)
        rec = {"kind": "gate_record", "gate": gate, "design": design, "status": status,
               "reason": g.get("run_reason"), "exit_code": ec, "gate_input_id": "gid_" + gate}
        (gdir / "record.json").write_text(json.dumps(rec, indent=1), encoding="utf-8")
        if g.get("inputs"):
            shutil.copyfile(g["inputs"], gdir / "inputs.json")
        else:
            (gdir / "inputs.json").write_text(json.dumps({"gate": gate, "missing_inputs": [],
                                                          "missing_checker": []}), encoding="utf-8")
        if gate == "G8":
            shutil.copyfile(g["check"], gdir / "g8_budget_check.json")
        rel = "pcb/%s/reports/gates/%s/record.json" % (design, gdir.name)
        state[gate] = {"id": gate, "status": status, "reason": g.get("run_reason"), "record": rel,
                       "gate_input_id": "gid_" + gate, "current_gate_input_id": "gid_" + gate}
        STATE.write_text(json.dumps(state, indent=1), encoding="utf-8")
        print(json.dumps({"gate": gate, "status": status, "reason": g.get("run_reason"), "exit_code": ec,
                          "gate_input_id": "gid_" + gate}, indent=1))
        return 0 if status == "PASS" else 1
    print("fake boot: unsupported %s" % argv, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
