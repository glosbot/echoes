"""Regenerate the project-local Echoes_FAB footprint library (network; run by hand; OPTIONAL).

usage: <circuit venv python> fetch_lib.py

Three parts of this board are not in KiCad 9.0.8's stock library with the exact land pattern and 3D model:

  USB_C_Receptacle_6P_PowerOnly   USB-C 6P power-only receptacle; shell pads "7" -> "S1"
                                  (Connector:USB_C_Receptacle_PowerOnly_6P)
  LED_WS2812C-2020-V1             pads 1 DO, 2 GND, 3 DI, 4 VDD == LED:WS2812B-2020 numbering
  SW_XKB_TS-1187A-B-A-B           pads 1,2 -> "1"; 3,4 -> "2" (KiCad SW_Push_1P1T_XKB_TS-1187A numbering, i.e. the
                                  pad pairs that are internally joined)

This script fetches them with the third-party converter easyeda2kicad 1.0.1, which downloads from the ONE supplier
ecosystem it was written for, then normalises the output to match the KiCad stock symbols. Nothing about that
supplier is built in; you provide both pieces:

  ../../system/fab_rules/parts_source.json  library_importer.id_argument: the converter's option that takes a part
                                            number, with one %s (see `easyeda2kicad --help`)
  ./import_ids.json                         {"<footprint name above>": "<that supplier's number for the part>", ...}
                                            (copy import_ids.example.json; not committed)

With another supplier, skip this script: put the three footprints (names above, pad numbers as described) and their
STEP models into lib/Echoes_FAB.pretty and lib/Echoes_FAB.3dshapes by hand.

Model references become ${KIPRJMOD}/lib/Echoes_FAB.3dshapes/<name>.step, so every KiCad project
that uses this library carries a copy of lib/ next to its.kicad_pro (the build does that).
Writes provenance.json (sha256 of every output). Fails loudly on any unexpected pad set.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
EE = os.path.join(os.path.dirname(sys.executable), "easyeda2kicad.exe")

CONFIG = os.path.normpath(os.path.join(HERE, "..", "..", "system", "fab_rules", "parts_source.json"))
IDS = os.path.join(HERE, "import_ids.json")

PARTS = {
    "USB_C_Receptacle_6P_PowerOnly": {"pad_map": {"7": "S1"},
                                      "expect": {"A5", "B5", "A9", "B9", "A12", "B12", "S1"}},
    "LED_WS2812C-2020-V1": {"pad_map": {}, "expect": {"1", "2", "3", "4"}},
    "SW_XKB_TS-1187A-B-A-B": {"pad_map": {"1": "1", "2": "1", "3": "2", "4": "2"}, "strict": True,
                              "expect": {"1", "2"}},
}


def importer_setup():
    """(id option with one %s, {footprint name: supplier number}); stops with what to do when either is missing."""
    try:
        arg = json.load(open(CONFIG, encoding="utf-8"))["library_importer"]["id_argument"]
    except (OSError, KeyError, ValueError) as exc:
        raise SystemExit(f"cannot read library_importer.id_argument from {CONFIG}: {exc}")
    if not arg or arg.count("%s") != 1:
        raise SystemExit(f"library converter not configured: set library_importer.id_argument in {CONFIG} to the "
                         "easyeda2kicad option that takes a part number, with one %s (see `easyeda2kicad --help`), "
                         "or add the three footprints by hand (see the top of this file and "
                         "pcb/docs/your-own-fab-and-supplier.md)")
    if not os.path.isfile(IDS):
        raise SystemExit(f"{IDS} missing: copy import_ids.example.json to import_ids.json and write the supplier's "
                         f"number for each of {sorted(PARTS)}")
    ids = json.load(open(IDS, encoding="utf-8"))
    bad = [n for n in PARTS if not isinstance(ids.get(n), str) or not ids[n].strip() or ids[n].startswith("<")]
    if bad:
        raise SystemExit(f"{IDS}: no supplier number for {bad}")
    return arg, ids


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def main():
    tmp = tempfile.mkdtemp(prefix="ee_")
    pretty = os.path.join(HERE, "Echoes_FAB.pretty")
    shapes = os.path.join(HERE, "Echoes_FAB.3dshapes")
    os.makedirs(pretty, exist_ok=True)
    os.makedirs(shapes, exist_ok=True)
    id_arg, ids = importer_setup()
    prov = {"tool": "easyeda2kicad 1.0.1", "source": "the converter's own component service", "parts": {}}
    for name, spec in PARTS.items():
        supplier_pn = ids[name]
        out = os.path.join(tmp, supplier_pn)
        os.makedirs(out)
        cp = subprocess.run([EE, "--full", id_arg % supplier_pn, "--output", os.path.join(out, "lib"),
                             "--overwrite"], capture_output=True, text=True, cwd=tmp)
        if cp.returncode != 0:
            raise SystemExit(f"easyeda2kicad failed for {supplier_pn}: {cp.stderr[-800:]}")
        mods = [f for f in os.listdir(os.path.join(out, "lib.pretty")) if f.endswith(".kicad_mod")]
        steps = [f for f in os.listdir(os.path.join(out, "lib.3dshapes")) if f.endswith(".step")]
        if len(mods) != 1 or len(steps) != 1:
            raise SystemExit(f"{supplier_pn}: expected 1 footprint + 1 step, got {mods} {steps}")
        txt = open(os.path.join(out, "lib.pretty", mods[0]), encoding="utf-8").read()

        def repad(m):
            num = m.group(1)
            if spec.get("strict") and num not in spec["pad_map"]:
                raise SystemExit(f"{supplier_pn}: unexpected pad {num}")
            return f"(pad \"{spec['pad_map'].get(num, num)}\" "
        txt = re.sub(r'\(pad "?([A-Za-z0-9]+)"? ', repad, txt)
        pads = set(re.findall(r'\(pad "([^"]+)" ', txt))
        if pads != spec["expect"]:
            raise SystemExit(f"{supplier_pn}: pads {sorted(pads)} != expected {sorted(spec['expect'])}")
        step_name = name + ".step"
        txt = re.sub(r'\(module [^\s]+', f'(module "{name}"', txt, count=1)
        txt = re.sub(r'\(model "[^"]+"', f'(model "${{KIPRJMOD}}/lib/Echoes_FAB.3dshapes/{step_name}"', txt)
        txt = txt.replace('(fp_text value ' + mods[0][:-10], '(fp_text value ' + name)
        dst = os.path.join(pretty, name + ".kicad_mod")
        open(dst, "w", encoding="utf-8").write(txt)
        shutil.copy(os.path.join(out, "lib.3dshapes", steps[0]), os.path.join(shapes, step_name))
        prov["parts"][name] = {"supplier_pn": supplier_pn, "footprint": os.path.basename(dst), "footprint_sha256": sha(dst),
                               "model": step_name, "model_sha256": sha(os.path.join(shapes, step_name)),
                               "easyeda_footprint": mods[0], "easyeda_model": steps[0],
                               "pad_map": spec["pad_map"], "pads": sorted(pads)}
    json.dump(prov, open(os.path.join(HERE, "provenance.json"), "w"), indent=1)
    shutil.rmtree(tmp, ignore_errors=True)
    print("LIB_OK", json.dumps(prov["parts"], indent=1))


if __name__ == "__main__":
    main()
