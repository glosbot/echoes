"""testboard_1led end-to-end build: SKiDL source -> wired schematic -> placed + Freerouted board
-> DRC -> fabrication package -> STEP -> renders -> review folder + KiCad project for the owner.

usage (from anywhere):  <pcb>\\.tools\\venvs\\circuit\\Scripts\\python.exe build.py [--selftest]
  --selftest   results/<stamp> only; kicad/ and review/ are left untouched (installer self-test)
Outputs:
  results/<stamp>/work/      every artifact, evidence.json (command, versions, exit, sha256)
  kicad/                     the project to open: testboard_1led.kicad_pro (+ sch, pcb, dru, lib)
  review/                    index.md + PDF/PNG for review
Exit 0 only when every step matches its expected exit code (negatives must fail).
"""
import datetime
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile

NAME = "testboard_1led"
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
SHARED = os.path.join(PCB, "system", "pcbsys", "boardkit")   # shared adapters (engine-owned boardkit)
if not os.path.isdir(SHARED):
    raise SystemExit("boardkit missing: %s" % SHARED)
KICAD = os.path.join(os.environ["LOCALAPPDATA"], "Programs", "KiCad", "9.0")
KCLI = os.path.join(KICAD, "bin", "kicad-cli.exe")
KPY = os.path.join(KICAD, "bin", "python.exe")
SHARE = os.path.join(KICAD, "share", "kicad")
CPY = os.path.join(PCB, ".tools", "venvs", "circuit", "Scripts", "python.exe")
SPY = os.path.join(PCB, ".tools", "venvs", "step", "Scripts", "python.exe")
STEP_Z = os.path.join(PCB, "system", "pcbsys", "step_scripts", "step_z.py")  # read-only use
JAVA = os.path.join(PCB, ".tools", "jre", "jdk-25.0.4.1+1-jre", "bin", "java.exe")
FR = os.path.join(PCB, ".tools", "freerouting", "freerouting-2.4.1.jar")
# repo-local copy written by system/setup/install_tools.ps1 (the KiCad GUI plugin folder is not read)
FT_PARENT = os.path.join(PCB, ".tools", "fabtoolkit", "plugins")
FT_PKG = os.path.join(FT_PARENT, "fabrication_toolkit")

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
sys.path.insert(0, SRC)
FP_LIB_TABLE = ('(fp_lib_table\n  (version 7)\n  (lib (name "Echoes_FAB")(type "KiCad")'
                '(uri "${KIPRJMOD}/lib/Echoes_FAB.pretty")(options "")'
                '(descr "project-local footprints written by lib/fetch_lib.py, see lib/provenance.json"))\n)\n')


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def rel(p):
    return os.path.relpath(p, RES).replace("\\", "/")


def run(step, cmd, outputs=(), expect=0, timeout=600, cwd=W, check=None):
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
    detail = None
    if ok and check is not None:
        ok, detail = check(so + se)
    rec = {"step": step, "cmd": cmd, "cwd": cwd, "exit": code, "expected_exit": expect,
           "status": "PASS" if ok else "FAIL", "seconds": round(time.time() - t0, 2),
           "stdout_tail": so[-1500:], "stderr_tail": se[-1500:], "outputs": outs}
    if detail is not None:
        rec["check"] = detail
    steps.append(rec)
    print(f"[{rec['status']}] {step} exit={code} ({rec['seconds']}s)", flush=True)
    return rec


def note(step, ok, detail, outputs=()):
    steps.append({"step": step, "status": "PASS" if ok else "FAIL", "exit": None, "expected_exit": None,
                  "outputs": {rel(os.path.join(W, o)): sha(os.path.join(W, o)) for o in outputs
                              if os.path.exists(os.path.join(W, o))}, "check": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {step}", flush=True)


def project_dir(d):
    """make `d` a self-contained KiCad project dir for NAME (lib copy + fp-lib-table + dru)."""
    os.makedirs(d, exist_ok=True)
    shutil.copytree(os.path.join(HERE, "lib"), os.path.join(d, "lib"), dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("fetch_lib.py", "__pycache__"))
    open(os.path.join(d, "fp-lib-table"), "w").write(FP_LIB_TABLE)
    shutil.copy(os.path.join(SRC, NAME + ".kicad_dru"), os.path.join(d, NAME + ".kicad_dru"))
    pro = os.path.join(d, NAME + ".kicad_pro")
    if not os.path.exists(pro):
        shutil.copy(os.path.join(SHARE, "template", "kicad.kicad_pro"), pro)


def versions():
    def out(cmd):
        cp = subprocess.run(cmd, capture_output=True, text=True, env=ENV)
        return (cp.stdout + cp.stderr).strip()
    return {
        "kicad_cli_version": out([KCLI, "version"]),
        "kicad_cli_commit": out([KCLI, "version", "--format", "commit"]),
        "pcbnew_python": out([KPY, "-c", "import sys,pcbnew;print(sys.version.split()[0],pcbnew.FullVersion())"]),
        "circuit_packages": out([CPY, "-c", "import importlib.metadata as m;print({p:m.version(p) for p in ['skidl','kicad-sch-api','pymupdf','jsonschema','easyeda2kicad']})"]),
        "java": out([JAVA, "-version"]).splitlines()[0],
        "freerouting_jar_sha256": sha(FR),
        "fabrication_toolkit": {"version": "5.3.1", "cli_py_sha256": sha(os.path.join(FT_PKG, "cli.py")),
                                "process_py_sha256": sha(os.path.join(FT_PKG, "process.py"))},
        "step_reader": out([SPY, "-c", "import OCP;print('cadquery-ocp', getattr(OCP,'__version__','?'))"]),
    }


# ============ 1. circuit: SKiDL source -> netlist + wired schematic ============
project_dir(W)
run("1 circuit build (SKiDL -> netlist, wired schematic, source manifest)",
    [CPY, os.path.join(SRC, "circuit.py"), W],
    [NAME + ".net", NAME + ".kicad_sch", "source_manifest.json", "sch_report.json"])
run("2 ERC (all severities, exit on any violation)",
    [KCLI, "sch", "erc", "--format", "json", "--severity-all", "--exit-code-violations",
     "-o", "erc.json", NAME + ".kicad_sch"], ["erc.json"])
run("2 schematic PDF", [KCLI, "sch", "export", "pdf", "-o", "schematic.pdf", NAME + ".kicad_sch"],
    ["schematic.pdf"])
run("2 schematic SVG", [KCLI, "sch", "export", "svg", "-o", "schematic_svg", NAME + ".kicad_sch"],
    ["schematic_svg"])
run("2 schematic netlist (KiCad-derived)",
    [KCLI, "sch", "export", "netlist", "--format", "kicadsexpr", "-o", "sch.net", NAME + ".kicad_sch"],
    ["sch.net"])
run("2 schematic BOM", [KCLI, "sch", "export", "bom", "-o", "bom_kicad.csv", "--fields",
                        "Reference,Value,Footprint,SUPPLIER_PN,${QUANTITY}", "--labels",
                        "Reference,Value,Footprint,SUPPLIER_PN,Qty", "--group-by", "Value,Footprint,SUPPLIER_PN",
                        "--exclude-dnp", NAME + ".kicad_sch"], ["bom_kicad.csv"])

# ============ 3. placement ============
run("3 pcbnew placement (netlist -> placed board, all top)",
    [KPY, os.path.join(SRC, "place.py"), "sch.net", NAME + "_placed.kicad_pcb", "placement.json",
     os.path.join(SHARE, "footprints"), os.path.join(HERE, "lib")],
    [NAME + "_placed.kicad_pcb", "placement.json"])
run("3 placement read-back (pose, layer, every pad vs CAD prediction)",
    [KPY, os.path.join(SHARED, "board_tool.py"), "verify", NAME + "_placed.kicad_pcb", "placement.json",
     "placement_verify.json"], ["placement_verify.json"])
run("3 3D model presence (every assembled footprint)",
    [KPY, os.path.join(SHARED, "board_tool.py"), "models", NAME + "_placed.kicad_pcb", "models.json",
     os.path.join(SHARE, "3dmodels")], ["models.json"])

# ============ 4. connectivity proof ============
run("4 board manifest (placed)", [KPY, os.path.join(SHARED, "board_tool.py"), "manifest",
                                  NAME + "_placed.kicad_pcb", "board_manifest.json"], ["board_manifest.json"])
run("4 connectivity: SKiDL objects == schematic netlist == SKiDL netlist == placed board",
    [CPY, os.path.join(SHARED, "check_connectivity.py"), "connectivity.json",
     "source=source_manifest.json", "schematic=sch.net", "skidl_netlist=" + NAME + ".net",
     "board=board_manifest.json"], ["connectivity.json"])
run("4 negative fixture: R1.1 moved CC1 -> GND", [KPY, os.path.join(SHARED, "board_tool.py"), "break_conn",
                                                   NAME + "_placed.kicad_pcb", "neg_conn.kicad_pcb"],
    ["neg_conn.kicad_pcb"])
run("4 negative fixture manifest", [KPY, os.path.join(SHARED, "board_tool.py"), "manifest",
                                    "neg_conn.kicad_pcb", "neg_conn_manifest.json"], ["neg_conn_manifest.json"])
run("4 negative: connectivity check must FAIL (exit 1)",
    [CPY, os.path.join(SHARED, "check_connectivity.py"), "neg_connectivity.json",
     "source=source_manifest.json", "board=neg_conn_manifest.json"], ["neg_connectivity.json"], expect=1)

# ============ 5. routing round trip ============
run("5 ExportSpecctraDSN", [KPY, os.path.join(SHARED, "board_tool.py"), "dsn",
                            NAME + "_placed.kicad_pcb", NAME + ".dsn"], [NAME + ".dsn"])
run("5 Freerouting 2.4.1 headless",
    [JAVA, "-jar", FR, "-de", NAME + ".dsn", "-do", NAME + ".ses", "-mp", "30", "-mt", "1",
     "--gui.enabled=false", "--profile.allow_telemetry=false",
     "--usage_and_diagnostic_data.disable_analytics=true"], [NAME + ".ses"], timeout=900)
run("5 ImportSpecctraSES -> routed project board", [KPY, os.path.join(SHARED, "board_tool.py"), "ses",
                                                     NAME + "_placed.kicad_pcb", NAME + ".ses",
                                                     NAME + ".kicad_pcb"], [NAME + ".kicad_pcb"])
run("5 routed stats", [KPY, os.path.join(SHARED, "board_tool.py"), "stats", NAME + ".kicad_pcb",
                       "route_stats.json"], ["route_stats.json"],
    check=lambda o: (lambda d: (d["unconnected"] == 0 and d["tracks"] > 0, d))(
        json.load(open(os.path.join(W, "route_stats.json")))))
run("5 routed manifest", [KPY, os.path.join(SHARED, "board_tool.py"), "manifest", NAME + ".kicad_pcb",
                          "board_routed_manifest.json"], ["board_routed_manifest.json"])
run("5 connectivity: source == routed board",
    [CPY, os.path.join(SHARED, "check_connectivity.py"), "connectivity_routed.json",
     "source=source_manifest.json", "board_routed=board_routed_manifest.json"], ["connectivity_routed.json"])

# ============ 6. DRC ============
run("6 DRC gate: errors, unconnected, schematic parity -> exit 0",
    [KCLI, "pcb", "drc", "--format", "json", "--severity-error", "--schematic-parity",
     "--exit-code-violations", "-o", "drc.json", NAME + ".kicad_pcb"], ["drc.json"])
run("6 DRC report, all severities (informational)",
    [KCLI, "pcb", "drc", "--format", "json", "--severity-all", "--schematic-parity",
     "-o", "drc_all.json", NAME + ".kicad_pcb"], ["drc_all.json"])
run("6 DRC negative fixture: +5V track onto a GND pad",
    [KPY, os.path.join(SHARED, "board_tool.py"), "break_drc", NAME + ".kicad_pcb", "neg_drc.kicad_pcb"],
    ["neg_drc.kicad_pcb"])
shutil.copy(os.path.join(W, NAME + ".kicad_dru"), os.path.join(W, "neg_drc.kicad_dru"))
run("6 DRC negative must exit 5",
    [KCLI, "pcb", "drc", "--format", "json", "--severity-error", "--exit-code-violations",
     "-o", "drc_negative.json", "neg_drc.kicad_pcb"], ["drc_negative.json"], expect=5)

# ============ 7. fabrication ============
G = os.path.join("fab", "gerbers")
run("7 gerbers", [KCLI, "pcb", "export", "gerbers", "-o", os.path.join(W, G) + os.sep, "-l",
                  "F.Cu,B.Cu,F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts",
                  "--subtract-soldermask", "--use-drill-file-origin", NAME + ".kicad_pcb"], [G])
run("7 drill", [KCLI, "pcb", "export", "drill", "-o", os.path.join(W, G) + os.sep, "--format", "excellon",
                "--drill-origin", "plot", "--excellon-units", "mm", "--excellon-separate-th",
                "--generate-map", "--map-format", "gerberx2", NAME + ".kicad_pcb"], [G])
zpath = os.path.join(W, "fab", NAME + "_gerbers.zip")
with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
    for f in sorted(glob.glob(os.path.join(W, G, "*"))):
        z.write(f, os.path.basename(f))
with zipfile.ZipFile(zpath) as z:
    zfiles = z.namelist()
note("7 gerber zip (gerbers + drill + maps)", len(zfiles) >= 12, {"files": zfiles},
     [os.path.join("fab", NAME + "_gerbers.zip")])
run("7 position file", [KCLI, "pcb", "export", "pos", "--format", "csv", "--units", "mm", "--side", "both",
                        "--use-drill-file-origin", "--exclude-dnp", "-o", os.path.join(W, "fab", "pos.csv"),
                        NAME + ".kicad_pcb"], ["fab/pos.csv"])
run("7 fab BOM + CPL (set equality, CPL == CAD pose)",
    [CPY, os.path.join(SHARED, "fab_export.py"), "fab/pos.csv", "bom_kicad.csv", "placement.json",
     "board_routed_manifest.json", "fab"], ["fab/BOM_FAB.csv", "fab/CPL_FAB.csv", "fab/fab_check.json"])
FTD = os.path.join(W, "fab_toolkit")
project_dir(FTD)
for f in (NAME + ".kicad_pcb", NAME + ".kicad_sch", NAME + ".kicad_pro"):
    shutil.copy(os.path.join(W, f), os.path.join(FTD, f))
run("7 Fabrication Toolkit 5.3.1 CLI (headless, bennymeg)",
    [KPY, "-m", "fabrication_toolkit.cli", "-p", os.path.join(FTD, NAME + ".kicad_pcb"), "-nI"],
    ["fab_toolkit/production"], cwd=FT_PARENT,
    check=lambda o: ("Error" not in o and os.path.isdir(os.path.join(FTD, "production")),
                     {"production_files": sorted(os.listdir(os.path.join(FTD, "production")))
                      if os.path.isdir(os.path.join(FTD, "production")) else []}))

# ============ 8. STEP ============
run("8 STEP with models (drill origin)", [KCLI, "pcb", "export", "step", "--drill-origin", "--subst-models",
                                          "-f", "-o", NAME + ".step", NAME + ".kicad_pcb"], [NAME + ".step"],
    timeout=900)
run("8 STEP board only", [KCLI, "pcb", "export", "step", "--drill-origin", "--board-only", "-f",
                          "-o", "board_only.step", NAME + ".kicad_pcb"], ["board_only.step"])
for s in ("board_only", NAME):
    run(f"8 STEP read (OCP, pcbsys step_z.py read-only): {s}", [SPY, STEP_Z, s + ".step", s + "_step.json"],
        [s + "_step.json"], timeout=900)
try:
    bo = json.load(open(os.path.join(W, "board_only_step.json")))
    full = json.load(open(os.path.join(W, NAME + "_step.json")))
    import step_check
    r = step_check.check(bo, full, 15.0, 1.6, json.load(open(os.path.join(W, "placement.json"))))
    note("8 STEP geometry check (board bbox == 30 mm circle, all parts above the board top)",
         r["pass"], r, ["board_only_step.json", NAME + "_step.json"])
except Exception as e:  # recorded as FAIL, never swallowed
    note("8 STEP geometry check", False, {"error": repr(e)})

# ============ 9. renders + routing views ============
for side, extra in (("top", []), ("bottom", []), ("iso", ["--rotate", "-45,0,30", "--perspective"])):
    run(f"9 render {side}", [KCLI, "pcb", "render", "--side", "top" if side == "iso" else side,
                             "--quality", "high", "-w", "1600", "-h", "1200", "--background", "opaque",
                             *extra, "-o", f"render_{side}.png", NAME + ".kicad_pcb"],
        [f"render_{side}.png"], timeout=600)
for lay, layers in (("top", "F.Cu,F.Silkscreen,F.Mask,Edge.Cuts"), ("bottom", "B.Cu,B.Silkscreen,Edge.Cuts")):
    run(f"9 copper view {lay} (svg)", [KCLI, "pcb", "export", "svg", "-l", layers, "--mode-single",
                                        "--fit-page-to-board", "--exclude-drawing-sheet",
                                        *(["--mirror"] if lay == "bottom" else []),
                                        "-o", f"copper_{lay}.svg", NAME + ".kicad_pcb"], [f"copper_{lay}.svg"])
run("9 rasterize previews (pymupdf)", [CPY, "-c", (
    "import pymupdf\n"
    "d=pymupdf.open('schematic.pdf');d[0].get_pixmap(dpi=150).save('schematic_preview.png')\n"
    "for s in ('top','bottom'):\n"
    "    d=pymupdf.open(f'copper_{s}.svg');p=d[0];z=1200/max(p.rect.width,p.rect.height)\n"
    "    p.get_pixmap(matrix=pymupdf.Matrix(z,z)).save(f'copper_{s}.png')\n")],
    ["schematic_preview.png", "copper_top.png", "copper_bottom.png"])

# ============ 10. evidence, KiCad project, review folder ============
ev = {"stamp": stamp, "board": NAME, "versions": versions(),
      "summary": {"pass": sum(s["status"] == "PASS" for s in steps),
                  "fail": sum(s["status"] != "PASS" for s in steps)}, "steps": steps}
json.dump(ev, open(os.path.join(RES, "evidence.json"), "w", encoding="utf-8"), indent=1)
print("EVIDENCE", os.path.join(RES, "evidence.json"), ev["summary"], flush=True)
SELFTEST = "--selftest" in sys.argv[1:]
if ev["summary"]["fail"] == 0 and SELFTEST:
    print("SELFTEST: kicad/ and review/ not updated", flush=True)
elif ev["summary"]["fail"] == 0:
    K = os.path.join(HERE, "kicad")
    locks = glob.glob(os.path.join(K, "~*.lck"))
    if locks:   # the project is open in KiCad: never pull files from under the user
        K = os.path.join(RES, "kicad_candidate")
        print("NOTE kicad/ is open in KiCad (" + ", ".join(os.path.basename(x) for x in locks) +
              "); new project written to " + K + " and review/ left unchanged", flush=True)
    else:
        shutil.rmtree(K, ignore_errors=True)
    project_dir(K)
    for f in (NAME + ".kicad_pro", NAME + ".kicad_sch", NAME + ".kicad_pcb"):
        shutil.copy(os.path.join(W, f), os.path.join(K, f))
    json.dump({"from_results": stamp, "evidence_sha256": sha(os.path.join(RES, "evidence.json")),
               "files": {f: sha(os.path.join(K, f)) for f in sorted(os.listdir(K))
                         if os.path.isfile(os.path.join(K, f)) and f.startswith(NAME)}},
              open(os.path.join(K, "provenance.json"), "w"), indent=1)
    if not locks:
        import review
        review.write(HERE, RES, W, ev)
sys.exit(0 if ev["summary"]["fail"] == 0 else 1)
