"""G0/D8 STEP board-top Z calibration (closes the G10 Z-interpretation gap).

For each thickness in the fabrication profile set it builds a 4-layer 20x20 mm test board with
KiCad's python (one footprint flipped to the bottom), exports STEP with the pinned kicad-cli
(`--no-components --include-tracks --include-pads`), reads it with OpenCASCADE (cadquery-ocp in
the isolated STEP venv) and classifies the solids:
  dielectric body   z 0.. t - 0.09   (KiCad models the substrate without outer copper)
  top pads          top face = measured_step_z_of_board_top_mm
  bottom pads       bottom face = measured_step_z_of_board_bottom_mm
The calibrated interpretation (limits.schema transforms.step): the board-top datum is the top
outer-copper (pad) face, which is what components seat on; z_cad = z_step + (board.z_top -
measured_step_z_of_board_top_mm). The report records the model's copper-to-copper thickness and
its residual against the nominal finished thickness, which G10 must carry as tolerance.
A result that does not fit the model for every thickness FAILS; nothing is assumed.
"""

import json
import os
import pathlib
import subprocess
import tempfile

from . import hooks
from .util import SYS_REL, dumps_json, load_json, now_iso, repo_root, sha256_file, stamp, to_rel, write_once

SCRIPTS = pathlib.Path(__file__).resolve().parent
EXPORT_FLAGS = ["--force", "--no-components", "--include-tracks", "--include-pads", "--user-origin=0x0mm"]
TOL = 1e-3


def step_python():
    cfg = hooks.tool_config()
    p = cfg.get("step_python") or str(repo_root() / "pcb/.tools/venvs/step/Scripts/python.exe")
    if not os.path.isfile(p):
        raise hooks.ToolMissing("STEP reader venv python not found at %s" % p)
    return p


def read_step(step_file, out_json):
    r = subprocess.run([step_python(), str(SCRIPTS / "step_scripts" / "step_z.py"), str(step_file), str(out_json)],
                       capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise RuntimeError("step_z.py failed: %s" % r.stderr[-500:])
    return load_json(out_json)


def measure(thickness, work, layers=4):
    work = pathlib.Path(work)
    work.mkdir(parents=True, exist_ok=True)
    pcb = work / ("cal_%s.kicad_pcb" % thickness)
    env = dict(os.environ, PCBSYS_BOARD_THICKNESS_MM=str(thickness), PCBSYS_BOARD_LAYERS=str(layers),
               PCBSYS_FLIP="R2")
    r = hooks.run_kicad([hooks.tool("kicad_python"), str(SCRIPTS / "kicad_scripts" / "cal_board.py"), str(pcb)],
                        timeout=300, env=env)
    if r.returncode != 0 or not pcb.is_file():
        raise RuntimeError("cal_board failed: %s" % r.stderr[-500:])
    step = work / ("cal_%s.step" % thickness)
    argv = [hooks.tool("kicad_cli"), "pcb", "export", "step"] + EXPORT_FLAGS + ["-o", str(step), str(pcb)]
    r = hooks.run_kicad(argv, timeout=300)
    if r.returncode != 0:
        raise RuntimeError("STEP export failed: %s" % r.stderr[-500:])
    d = read_step(step, work / ("cal_%s.json" % thickness))
    body = max(d["solids"], key=lambda s: s["volume_mm3"])
    others = [s for s in d["solids"] if s is not body]
    body_z = (body["bbox"][2], body["bbox"][5])
    top = [s for s in others if s["bbox"][2] >= body_z[1] - TOL]
    bot = [s for s in others if s["bbox"][5] <= body_z[0] + TOL]
    res = {"thickness_mm": thickness, "layers": layers, "step_sha256": sha256_file(step),
           "argv": argv, "body_z": body_z, "top_pad_solids": len(top), "bottom_pad_solids": len(bot)}
    problems = []
    if not top or not bot:
        problems.append("need pads on both sides (top %d, bottom %d)" % (len(top), len(bot)))
    else:
        res["measured_step_z_of_board_top_mm"] = round(max(s["bbox"][5] for s in top), 6)
        res["measured_step_z_of_board_bottom_mm"] = round(min(s["bbox"][2] for s in bot), 6)
        res["model_copper_to_copper_mm"] = round(res["measured_step_z_of_board_top_mm"]
                                                 - res["measured_step_z_of_board_bottom_mm"], 6)
        res["residual_vs_nominal_mm"] = round(res["model_copper_to_copper_mm"] - thickness, 6)
        if abs(body_z[0]) > TOL:
            problems.append("dielectric bottom at %s, expected 0" % body_z[0])
        if abs(res["measured_step_z_of_board_top_mm"] - (thickness - 0.05)) > TOL:
            problems.append("top pad face %s != t - 0.05" % res["measured_step_z_of_board_top_mm"])
        if abs(res["residual_vs_nominal_mm"]) > 0.05:
            problems.append("model thickness residual %s > 0.05" % res["residual_vs_nominal_mm"])
    res["problems"] = problems
    return res


def calibrate(thicknesses, write=True):
    from . import __version__
    with tempfile.TemporaryDirectory(prefix="pcbsys_stepcal_") as work:
        rows = [measure(t, work) for t in thicknesses]
    lock = repo_root() / SYS_REL / "toolchain.lock.json"
    rep = {"kind": "step_z_calibration", "pcbsys": __version__, "created_at": now_iso(),
           "kicad_cli": hooks.kicad_version()["stdout"].strip(), "step_python": step_python(),
           "step_reader": "cadquery-ocp==7.8.1.1.post1 (OpenCASCADE 7.8.1), pcbsys/step_scripts/step_z.py",
           "step_reader_sha256": sha256_file(SCRIPTS / "step_scripts" / "step_z.py"),
           "board_script_sha256": sha256_file(SCRIPTS / "kicad_scripts" / "cal_board.py"),
           "toolchain_lock_sha256": sha256_file(lock) if lock.is_file() else None,
           "export_flags": EXPORT_FLAGS,
           "interpretation": ("board top datum = top outer-copper/pad face at STEP z = t - 0.05; dielectric "
                              "body z 0..t-0.09; bottom pad face z = -0.04; model copper-to-copper = t - 0.01"),
           "results": rows, "pass": all(not r["problems"] for r in rows)}
    if write:
        out = repo_root() / SYS_REL / "calibration" / ("%s_step_z.json" % stamp())
        write_once(out, dumps_json(rep))
        rep["report_path"] = to_rel(out)
        rep["report_sha256"] = sha256_file(out)
    return rep
