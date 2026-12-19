"""Run the multi-unit schematic fixture with evidence: generate -> ERC -> netlist diff -> preview.

usage: <circuit venv python> run_fixture.py      -> results/<stamp>/evidence.json (next to this file:
       pcb/system/pcbsys/tests/fixtures/multiunit_lm393/)
"""
import datetime
import hashlib
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# pcb/ is found by walking up (never by counting '..'); the shared adapters are pcbsys/boardkit
_p = HERE
while os.path.basename(_p) != "pcb":
    if os.path.dirname(_p) == _p:
        raise SystemExit("pcb/ not found above %s" % HERE)
    _p = os.path.dirname(_p)
PCB = _p
KIT = os.path.join(PCB, "system", "pcbsys", "boardkit")
KICAD = os.path.join(os.environ["LOCALAPPDATA"], "Programs", "KiCad", "9.0")
KCLI = os.path.join(KICAD, "bin", "kicad-cli.exe")
CPY = os.path.join(PCB, ".tools", "venvs", "circuit", "Scripts", "python.exe")
ENV = dict(os.environ, KICAD9_SYMBOL_DIR=os.path.join(KICAD, "share", "kicad", "symbols"),
           KICAD9_FOOTPRINT_DIR=os.path.join(KICAD, "share", "kicad", "footprints"),
           KICAD_CONFIG_HOME=os.path.join(PCB, ".tools", "kicad_config"), PYTHONIOENCODING="utf-8",
           ECHOES_FAB_3D=os.path.join(PCB, "system", "libs", "fab", "echoes_fab.3dshapes"))
stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
W = os.path.join(HERE, "results", stamp)
os.makedirs(W)
steps = []


def run(name, cmd, outs=(), expect=0):
    cp = subprocess.run(cmd, cwd=W, env=ENV, capture_output=True, text=True, encoding="utf-8", errors="replace")
    o = {f: (hashlib.sha256(open(os.path.join(W, f), "rb").read()).hexdigest()
             if os.path.exists(os.path.join(W, f)) else None) for f in outs}
    ok = cp.returncode == expect and all(o.values())
    steps.append({"step": name, "cmd": cmd, "exit": cp.returncode, "expected_exit": expect,
                  "status": "PASS" if ok else "FAIL", "outputs": o, "stdout_tail": cp.stdout[-800:],
                  "stderr_tail": cp.stderr[-800:]})
    print(f"[{'PASS' if ok else 'FAIL'}] {name} exit={cp.returncode}", flush=True)


run("fixture generate (LM393, 3 units)", [CPY, os.path.join(HERE, "multiunit_lm393.py"), W],
    ["lm393.kicad_sch", "lm393.net", "source_manifest.json"])
run("ERC all severities, exit on violations", [KCLI, "sch", "erc", "--format", "json", "--severity-all",
                                               "--exit-code-violations", "-o", "erc.json", "lm393.kicad_sch"], ["erc.json"])
run("schematic netlist", [KCLI, "sch", "export", "netlist", "--format", "kicadsexpr", "-o", "sch.net",
                          "lm393.kicad_sch"], ["sch.net"])
run("connectivity source == schematic == skidl netlist",
    [CPY, os.path.join(KIT, "check_connectivity.py"), "connectivity.json",
     "source=source_manifest.json", "schematic=sch.net", "skidl=lm393.net"], ["connectivity.json"])
run("PDF + preview", [KCLI, "sch", "export", "pdf", "-o", "lm393.pdf", "lm393.kicad_sch"], ["lm393.pdf"])
run("preview PNG", [CPY, "-c", "import pymupdf;d=pymupdf.open('lm393.pdf');d[0].get_pixmap(dpi=110).save('lm393.png')"],
    ["lm393.png"])
ev = {"stamp": stamp, "summary": {"pass": sum(s["status"] == "PASS" for s in steps),
                                  "fail": sum(s["status"] != "PASS" for s in steps)}, "steps": steps}
json.dump(ev, open(os.path.join(W, "evidence.json"), "w"), indent=1)
print("EVIDENCE", os.path.join(W, "evidence.json"), ev["summary"])
sys.exit(0 if ev["summary"]["fail"] == 0 else 1)
