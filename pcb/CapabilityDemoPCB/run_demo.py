"""S0 capability demo runner (direct tool commands; no pcbsys dependency).

usage (circuit venv python, see system/setup/INTERFACE.md):
.tools\\venvs\\circuit\\Scripts\\python.exe pcb\\CapabilityDemoPCB\\run_demo.py

The shared board-build adapters (board_tool, check_connectivity, fab_export, sch_writer) live in the engine,
pcb/system/pcbsys/boardkit (KIT); the demo-only sources (circuit, place, step_bbox, demo.kicad_dru) in src/.
Creates results/<YYYYMMDD_HHMMSS>/ with work/ (all artifacts), evidence.json (every
command, version, exit code, expected exit, duration, output sha256) and prints a summary.
Each step has an expected exit code; a step PASSes only when the exit code matches AND its
checker passes. Negative fixtures are expected to FAIL their check (exit != 0).
"""
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def _pcb(start):
    """pcb/ found by walking up from this file (never by counting '..'); fails loudly."""
    p = start
    while os.path.basename(p) != "pcb":
        parent = os.path.dirname(p)
        if parent == p:
            raise SystemExit("pcb/ not found above %s" % start)
        p = parent
    return p


PCB = _pcb(HERE)
SRC = os.path.join(HERE, "src")
KIT = os.path.join(PCB, "system", "pcbsys", "boardkit")     # shared adapters (engine-owned)
if not os.path.isdir(KIT):
    raise SystemExit("boardkit missing: %s" % KIT)
KICAD = os.path.join(os.environ["LOCALAPPDATA"], "Programs", "KiCad", "9.0")
KCLI = os.path.join(KICAD, "bin", "kicad-cli.exe")
KPY = os.path.join(KICAD, "bin", "python.exe")
CPY = os.path.join(PCB, ".tools", "venvs", "circuit", "Scripts", "python.exe")
JAVA = os.path.join(PCB, ".tools", "jre", "jdk-25.0.4.1+1-jre", "bin", "java.exe")
FR = os.path.join(PCB, ".tools", "freerouting", "freerouting-2.4.1.jar")
SHARE = os.path.join(KICAD, "share", "kicad")

stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
RES = os.path.join(HERE, "results", stamp)
W = os.path.join(RES, "work")
os.makedirs(W)
ENV = dict(os.environ, KICAD9_SYMBOL_DIR=os.path.join(SHARE, "symbols"),
           KICAD9_FOOTPRINT_DIR=os.path.join(SHARE, "footprints"),
           KICAD9_3DMODEL_DIR=os.path.join(SHARE, "3dmodels"), PYTHONIOENCODING="utf-8",
           # headless runs never touch the user's GUI config (%APPDATA%\kicad\9.0)
           KICAD_CONFIG_HOME=os.path.join(PCB, ".tools", "kicad_config"),
           ECHOES_FAB_3D=os.path.join(PCB, "system", "libs", "fab", "echoes_fab.3dshapes"))
steps = []


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def rel(p):
    return os.path.relpath(p, RES).replace("\\", "/")


def run(step, cmd, outputs=(), expect=0, timeout=600, cwd=W):
    t0 = time.time()
    try:
        cp = subprocess.run(cmd, cwd=cwd, env=ENV, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=timeout)
        code, so, se = cp.returncode, cp.stdout, cp.stderr
    except subprocess.TimeoutExpired as e:
        code, so, se = "TIMEOUT", str(e.stdout)[-2000:], str(e.stderr)[-2000:]
    outs = {}
    for o in outputs:
        p = os.path.join(W, o)
        if os.path.isdir(p):
            for dp, _, fs in os.walk(p):
                for fn in sorted(fs):
                    outs[rel(os.path.join(dp, fn))] = sha(os.path.join(dp, fn))
        else:
            outs[rel(p)] = sha(p) if os.path.exists(p) else None
    ok = code == expect and all(v is not None for v in outs.values())
    rec = {"step": step, "cmd": cmd, "exit": code, "expected_exit": expect, "status":
           "PASS" if ok else "FAIL", "seconds": round(time.time() - t0, 2),
           "stdout_tail": so[-1500:], "stderr_tail": se[-1500:], "outputs": outs}
    steps.append(rec)
    print(f"[{rec['status']}] {step} exit={code} ({rec['seconds']}s)")
    return rec


def versions():
    def out(cmd):
        cp = subprocess.run(cmd, capture_output=True, text=True, env=ENV)
        return (cp.stdout + cp.stderr).strip()
    return {
        "kicad_cli_version": out([KCLI, "version"]),
        "kicad_cli_commit": out([KCLI, "version", "--format", "commit"]),
        "kicad_cli_sha256": sha(KCLI),
        "pcbnew_python": out([KPY, "-c", "import sys,pcbnew;print(sys.version.split()[0],pcbnew.FullVersion())"]),
        "circuit_python": out([CPY, "-c", "import sys;print(sys.version.split()[0])"]),
        "circuit_packages": out([CPY, "-c", "import importlib.metadata as m;print({p:m.version(p) for p in ['skidl','kicad-sch-api','pymupdf','jsonschema']})"]),
        "java": out([JAVA, "-version"]),
        "freerouting_jar_sha256": sha(FR),
    }


# ---------------- D1 circuit -> netlist + readable schematic ----------------
for f in ("demo.kicad_dru",):
    shutil.copy(os.path.join(SRC, f), W)
run("D1 circuit build (SKiDL source -> netlist, schematic, source manifest)",
    [CPY, os.path.join(SRC, "circuit.py"), W],
    ["demo.net", "demo.kicad_sch", "source_manifest.json"])

# ---------------- D3 schematic: ERC + PDF/SVG + KiCad-derived netlist ----------------
run("D3 kicad-cli sch erc (errors+warnings, exit on violations)",
    [KCLI, "sch", "erc", "--format", "json", "--severity-all", "--exit-code-violations",
     "-o", "erc.json", "demo.kicad_sch"], ["erc.json"])
run("D3 kicad-cli sch export pdf", [KCLI, "sch", "export", "pdf", "-o", "schematic.pdf",
                                     "demo.kicad_sch"], ["schematic.pdf"])
run("D3 kicad-cli sch export svg", [KCLI, "sch", "export", "svg", "-o", "schematic_svg",
                                     "demo.kicad_sch"], ["schematic_svg"])
run("D3 kicad-cli sch export netlist (schematic-derived)",
    [KCLI, "sch", "export", "netlist", "--format", "kicadsexpr", "-o", "sch.net", "demo.kicad_sch"],
    ["sch.net"])
run("D3 kicad-cli sch export bom",
    [KCLI, "sch", "export", "bom", "-o", "bom_kicad.csv", "--fields",
     "Reference,Value,Footprint,SUPPLIER_PN,${QUANTITY}", "--labels", "Reference,Value,Footprint,SUPPLIER_PN,Qty",
     "--group-by", "Value,Footprint,SUPPLIER_PN", "--exclude-dnp", "demo.kicad_sch"], ["bom_kicad.csv"])

# ---------------- D4 placement with pcbnew + read-back ----------------
run("D4 pcbnew place.py (netlist -> placed board)",
    [KPY, os.path.join(SRC, "place.py"), "sch.net", "demo.kicad_pcb", "placement.json",
     os.path.join(SHARE, "footprints")], ["demo.kicad_pcb", "placement.json"])
run("D4 read-back verify (pose, side, aux origin, every pad vs independent CAD-frame prediction)",
    [KPY, os.path.join(KIT, "board_tool.py"), "verify", "demo.kicad_pcb", "placement.json",
     "placement_verify.json"], ["placement_verify.json"])

_pl = json.load(open(os.path.join(W, "placement.json"), encoding="utf-8"))
_pl["parts"]["U1"]["cad"]["rot"] = 0.0  # wrong: U1 is placed at 180 on the bottom
_pl["parts"]["U1"]["kicad_expected"]["rot"] = 0.0
json.dump(_pl, open(os.path.join(W, "neg_placement.json"), "w", encoding="utf-8"), indent=1)
run("D4 negative: read-back against a placement record with U1 rotation wrong must FAIL",
    [KPY, os.path.join(KIT, "board_tool.py"), "verify", "demo.kicad_pcb", "neg_placement.json",
     "neg_placement_verify.json"], ["neg_placement_verify.json"], expect=1)

# ---------------- D2 connectivity proof ----------------
run("D2 board manifest (pcbnew read of placed board)",
    [KPY, os.path.join(KIT, "board_tool.py"), "manifest", "demo.kicad_pcb", "board_manifest.json"],
    ["board_manifest.json"])
run("D2 connectivity: SKiDL source == schematic netlist == SKiDL netlist == board",
    [CPY, os.path.join(KIT, "check_connectivity.py"), "connectivity.json",
     "source=source_manifest.json", "schematic=sch.net", "skidl_netlist=demo.net",
     "board=board_manifest.json"], ["connectivity.json"])
run("D2 negative fixture: board with R1.1 moved CC1->GND",
    [KPY, os.path.join(KIT, "board_tool.py"), "break_conn", "demo.kicad_pcb", "neg_conn.kicad_pcb"],
    ["neg_conn.kicad_pcb"])
run("D2 negative fixture manifest",
    [KPY, os.path.join(KIT, "board_tool.py"), "manifest", "neg_conn.kicad_pcb", "neg_conn_manifest.json"],
    ["neg_conn_manifest.json"])
run("D2 negative: connectivity check must FAIL (exit 1)",
    [CPY, os.path.join(KIT, "check_connectivity.py"), "neg_connectivity.json",
     "source=source_manifest.json", "board=neg_conn_manifest.json"], ["neg_connectivity.json"], expect=1)

# ---------------- D5 DSN -> Freerouting -> SES ----------------
run("D5 pcbnew ExportSpecctraDSN", [KPY, os.path.join(KIT, "board_tool.py"), "dsn",
                                     "demo.kicad_pcb", "demo.dsn"], ["demo.dsn"])
run("D5 Freerouting 2.4.1 headless autoroute",
    [JAVA, "-jar", FR, "-de", "demo.dsn", "-do", "demo.ses", "-mp", "20", "-mt", "1",
     "--gui.enabled=false", "--profile.allow_telemetry=false",
     "--usage_and_diagnostic_data.disable_analytics=true"], ["demo.ses"], timeout=600)
run("D5 pcbnew ImportSpecctraSES -> routed board",
    [KPY, os.path.join(KIT, "board_tool.py"), "ses", "demo.kicad_pcb", "demo.ses",
     "demo_routed.kicad_pcb"], ["demo_routed.kicad_pcb"])
run("D5 routed stats (tracks, vias, unconnected)",
    [KPY, os.path.join(KIT, "board_tool.py"), "stats", "demo_routed.kicad_pcb", "route_stats.json"],
    ["route_stats.json"])
run("D5 routed board manifest (routing must not change connectivity)",
    [KPY, os.path.join(KIT, "board_tool.py"), "manifest", "demo_routed.kicad_pcb",
     "board_routed_manifest.json"], ["board_routed_manifest.json"])
run("D5 connectivity source == routed board",
    [CPY, os.path.join(KIT, "check_connectivity.py"), "connectivity_routed.json",
     "source=source_manifest.json", "board_routed=board_routed_manifest.json"],
    ["connectivity_routed.json"])

# routed board becomes the release board (same basename as schematic/project for parity)
os.makedirs(os.path.join(W, "release"), exist_ok=True)
for fn in ("demo.kicad_sch", "demo.kicad_dru"):
    shutil.copy(os.path.join(W, fn), os.path.join(W, "release", fn))
shutil.copy(os.path.join(W, "demo_routed.kicad_pcb"), os.path.join(W, "release", "demo.kicad_pcb"))
if os.path.exists(os.path.join(W, "demo.kicad_pro")):
    shutil.copy(os.path.join(W, "demo.kicad_pro"), os.path.join(W, "release", "demo.kicad_pro"))
RW = os.path.join(W, "release")

# ---------------- D6 DRC positive + negative ----------------
run("D6 DRC positive gate (routed, demo fab 2L rules, schematic parity, severity error)",
    [KCLI, "pcb", "drc", "--format", "json", "--severity-error", "--schematic-parity",
     "--exit-code-violations", "-o", os.path.join(W, "drc.json"), "demo.kicad_pcb"],
    ["drc.json"], cwd=RW)
run("D6 DRC informational report (all severities incl. warnings; exit not gated)",
    [KCLI, "pcb", "drc", "--format", "json", "--severity-all", "--schematic-parity",
     "-o", os.path.join(W, "drc_all.json"), "demo.kicad_pcb"], ["drc_all.json"], cwd=RW)
run("D6 DRC negative fixture: VBUS track onto a GND pad",
    [KPY, os.path.join(KIT, "board_tool.py"), "break_drc", "release/demo.kicad_pcb", "neg_drc.kicad_pcb"],
    ["neg_drc.kicad_pcb"])
shutil.copy(os.path.join(W, "demo.kicad_dru"), os.path.join(W, "neg_drc.kicad_dru"))
run("D6 DRC negative must exit 5",
    [KCLI, "pcb", "drc", "--format", "json", "--severity-error", "--exit-code-violations",
     "-o", "drc_negative.json", "neg_drc.kicad_pcb"], ["drc_negative.json"], expect=5)

# ---------------- D7 fabrication outputs ----------------
run("D7 gerbers", [KCLI, "pcb", "export", "gerbers", "-o", os.path.join(W, "fab", "gerbers") + os.sep,
                   "-l", "F.Cu,B.Cu,F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts",
                   "--subtract-soldermask", "--use-drill-file-origin", "demo.kicad_pcb"],
    ["fab/gerbers"], cwd=RW)
run("D7 drill (excellon, PTH/NPTH separate, drill origin)",
    [KCLI, "pcb", "export", "drill", "-o", os.path.join(W, "fab", "gerbers") + os.sep,
     "--format", "excellon", "--drill-origin", "plot", "--excellon-units", "mm",
     "--excellon-separate-th", "--generate-map", "--map-format", "gerberx2", "demo.kicad_pcb"],
    ["fab/gerbers"], cwd=RW)
run("D7 position file (csv, mm, drill-file origin, both sides)",
    [KCLI, "pcb", "export", "pos", "--format", "csv", "--units", "mm", "--side", "both",
     "--use-drill-file-origin", "--exclude-dnp", "-o", os.path.join(W, "fab", "pos.csv"),
     "demo.kicad_pcb"], ["fab/pos.csv"], cwd=RW)
run("D7 fab BOM/CPL + set-equality + CPL-vs-CAD pose check",
    [CPY, os.path.join(KIT, "fab_export.py"), "fab/pos.csv", "bom_kicad.csv", "placement.json",
     "board_routed_manifest.json", "fab"], ["fab/BOM_FAB.csv", "fab/CPL_FAB.csv", "fab/fab_check.json"])

# ---------------- D8 STEP + calibration ----------------
run("D8 STEP board-only (drill origin)",
    [KCLI, "pcb", "export", "step", "--board-only", "--drill-origin", "-f",
     "-o", os.path.join(W, "board_only.step"), "demo.kicad_pcb"], ["board_only.step"], cwd=RW)
run("D8 STEP with component models (drill origin, subst models)",
    [KCLI, "pcb", "export", "step", "--drill-origin", "--subst-models", "-f",
     "-o", os.path.join(W, "demo.step"), "demo.kicad_pcb"], ["demo.step"], cwd=RW, timeout=900)
bb = {}
for name in ("board_only.step", "demo.step"):
    r = run(f"D8 STEP bbox {name}", [CPY, os.path.join(SRC, "step_bbox.py"), name])
    try:
        bb[name] = json.loads(r["stdout_tail"].strip().splitlines()[-1])
    except Exception as e:  # noqa: BLE001 - recorded, fails the calibration below
        bb[name] = {"error": repr(e)}
place = json.load(open(os.path.join(W, "placement.json"), encoding="utf-8"))
bw, bh = place["board_cad_mm"]
calib_err = []
b0 = bb.get("board_only.step", {})
if "min" in b0:
    exp_min, exp_max = [-bw / 2, -bh / 2], [bw / 2, bh / 2]
    for i, ax in enumerate("xy"):
        if abs(b0["min"][i] - exp_min[i]) > 0.01 or abs(b0["max"][i] - exp_max[i]) > 0.01:
            calib_err.append(f"board-only {ax} range {b0['min'][i]}..{b0['max'][i]} != {exp_min[i]}..{exp_max[i]}")
else:
    calib_err.append("board-only STEP bbox missing")
calib = {"pass": not calib_err, "errors": calib_err, "bbox": bb,
         "measured_step_z_of_board_top_mm": b0.get("max", [None] * 3)[2],
         "measured_step_z_of_board_bottom_mm": b0.get("min", [None] * 3)[2],
         "export_options": "--drill-origin (aux origin = CAD origin at KiCad 100,100); board-only",
         "board_thickness_setting": "KiCad default stackup 1.6 mm (demo)",
         "z_interpretation": "UNRESOLVED: coarse CARTESIAN_POINT reader only; distinct z levels are "
                             "listed in z_levels. XY frame is proven; board-top Z needs a qualified "
                             "(OCC) reader before G10 may use it.",
         "z_levels": sorted({round(z, 3) for z in (b0.get("min", [0, 0, 0])[2], 0.0, b0.get("max", [0, 0, 0])[2])})}
json.dump(calib, open(os.path.join(W, "step_calibration.json"), "w"), indent=1)
steps.append({"step": "D8 STEP calibration (XY frame == CAD; Z recorded, interpretation unresolved)",
              "status": "PASS" if calib["pass"] else "FAIL", "exit": None, "expected_exit": None,
              "outputs": {rel(os.path.join(W, "step_calibration.json")): sha(os.path.join(W, "step_calibration.json"))},
              "detail": calib})
print(f"[{steps[-1]['status']}] D8 calibration {calib}")

# ---------------- renders ----------------
for side in ("top", "bottom"):
    run(f"render {side}", [KCLI, "pcb", "render", "--side", side, "--quality", "high", "-w", "1600",
                           "-h", "1200", "--background", "opaque", "-o",
                           os.path.join(W, f"render_{side}.png"), "demo.kicad_pcb"],
        [f"render_{side}.png"], cwd=RW, timeout=600)

# ---------------- atopile blocker evidence (expected crash, recorded not gated) ----------------
ATO = os.path.join(PCB, ".tools", "venvs", "atopile", "Scripts")
if os.path.exists(os.path.join(ATO, "python.exe")):
    run("atopile 0.15.9 version (metadata only, no native import)",
        [os.path.join(ATO, "python.exe"), "-c", "import importlib.metadata as m;print(m.version('atopile'))"])
    run("atopile BLOCKER probe: `ato --version` exits 0xC000001D STATUS_ILLEGAL_INSTRUCTION (expected)",
        [os.path.join(ATO, "ato.exe"), "--version"], expect=3221225501)

# ---------------- evidence ----------------
ev = {"stamp": stamp, "host": os.environ.get("COMPUTERNAME"), "versions": versions(),
      "paths": {"kicad_cli": KCLI, "pcbnew_python": KPY, "circuit_python": CPY, "java": JAVA,
                "freerouting_jar": FR},
      "summary": {"pass": sum(s["status"] == "PASS" for s in steps),
                  "fail": sum(s["status"] != "PASS" for s in steps)},
      "steps": steps}
json.dump(ev, open(os.path.join(RES, "evidence.json"), "w", encoding="utf-8"), indent=1)
print("EVIDENCE", os.path.join(RES, "evidence.json"), ev["summary"])
sys.exit(0 if ev["summary"]["fail"] == 0 else 1)
