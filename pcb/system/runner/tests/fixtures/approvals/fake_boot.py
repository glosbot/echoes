"""approvals fixture: a pcbsys boot.py stand-in that runs the REAL pcbsys (its own boot.py, in this process) for every
command, except the overrides in <ECHOES_REPO_ROOT>/fake_pcbsys_approvals.json:

  {"<argv prefix, space-joined>": {"stdout": "...", "stderr": "...", "exit": n}}     (longest prefix wins)

e.g. "review show RG-prefab" (the real one can never be PASS: G11 is not implemented) or "review record RG-schematic"
(to force a refusal). Every call is appended to <ECHOES_REPO_ROOT>/fake_pcbsys_approvals_calls.log. The real pcbsys
works on ECHOES_REPO_ROOT (the sandbox repo), never on a real design."""
import importlib.util
import json
import os
import pathlib
import sys

REPO = pathlib.Path(os.environ["ECHOES_REPO_ROOT"])
REAL_BOOT = pathlib.Path(__file__).resolve().parents[4] / "pcbsys" / "boot.py"


def main(argv):
    with open(REPO / "fake_pcbsys_approvals_calls.log", "a", encoding="utf-8") as f:
        f.write(json.dumps(argv) + "\n")
    cfg_p = REPO / "fake_pcbsys_approvals.json"
    cfg = json.loads(cfg_p.read_text(encoding="utf-8")) if cfg_p.is_file() else {}
    for n in range(len(argv), 0, -1):
        o = cfg.get(" ".join(argv[:n]))
        if o is not None:
            sys.stdout.write(o.get("stdout", ""))
            sys.stderr.write(o.get("stderr", ""))
            return int(o.get("exit", 0))
    spec = importlib.util.spec_from_file_location("pcbsys_real_boot", REAL_BOOT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.main(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
