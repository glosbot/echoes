"""Demo D7: the fab-format BOM + CPL from kicad-cli outputs, with set-equality and pose checks.

usage: python fab_export.py <pos.csv> <bom.csv> <placement.json> <board_manifest.json> <out_dir>
  pos.csv   kicad-cli pcb export pos --format csv --units mm --use-drill-file-origin --side both
  bom.csv   kicad-cli sch export bom --fields Reference,Value,Footprint,SUPPLIER_PN,${QUANTITY}
            --group-by Value,Footprint,SUPPLIER_PN
Writes <out_dir>/BOM_FAB.csv (Comment,Designator,Footprint,SUPPLIER_PN Part #),
       <out_dir>/CPL_FAB.csv (Designator,Mid X,Mid Y,Layer,Rotation), fab_check.json.
Rotation is KiCad's; per-part fab rotation corrections are G6's evidence table (not applied).
Checks: refdes sets BOM == CPL == assembled board footprints; every BOM line has an SUPPLIER_PN number;
CPL (Mid X, Mid Y) equals the intended CAD pose (CONVENTIONS 8) within 0.01 mm.
"""
import csv
import json
import os
import sys

pos_p, bom_p, place_p, board_p, out = sys.argv[1:6]
place = json.load(open(place_p, encoding="utf-8"))["parts"]
_board = json.load(open(board_p, encoding="utf-8"))
# assembled set = footprints not excluded from BOM (test pads / holes are not placed by FAB)
board_refs = {r for r, v in _board.items() if not v.get("exclude_from_bom", False)}
errs = []

bom_rows, bom_refs = [], set()
with open(bom_p, encoding="utf-8-sig", newline="") as f:
    for r in csv.DictReader(f):
        refs = [x.strip() for x in r["Reference"].split(",") if x.strip()]
        refs = [x for x in refs if not x.startswith("#")]
        if not refs:
            continue
        bom_refs |= set(refs)
        if not r.get("SUPPLIER_PN"):
            errs.append(f"BOM line {refs} has no SUPPLIER_PN number")
        bom_rows.append([r["Value"], ",".join(refs), r["Footprint"].split(":")[-1], r.get("SUPPLIER_PN", "")])

cpl_rows, cpl_refs, pose = [], set(), {}
with open(pos_p, encoding="utf-8-sig", newline="") as f:
    for r in csv.DictReader(f):
        ref = r["Ref"]
        cpl_refs.add(ref)
        x, y, rot = float(r["PosX"]), float(r["PosY"]), float(r["Rot"])
        layer = {"top": "Top", "bottom": "Bottom"}[r["Side"].strip().lower()]
        cpl_rows.append([ref, f"{x:.4f}mm", f"{y:.4f}mm", layer, f"{rot:g}"])
        c = place[ref]["cad"]
        pose[ref] = {"cpl": [x, y, layer, rot], "cad": [c["x"], c["y"], c["side"], c["rot"]]}
        if abs(x - c["x"]) > 0.01 or abs(y - c["y"]) > 0.01:
            errs.append(f"CPL {ref} at ({x},{y}) != CAD ({c['x']},{c['y']})")
        if layer.lower() != c["side"]:
            errs.append(f"CPL {ref} layer {layer} != CAD side {c['side']}")

for name, s in (("BOM", bom_refs), ("CPL", cpl_refs)):
    if s != board_refs:
        errs.append(f"{name} refs {sorted(s)} != board refs {sorted(board_refs)}")

os.makedirs(out, exist_ok=True)
with open(os.path.join(out, "BOM_FAB.csv"), "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["Comment", "Designator", "Footprint", "SUPPLIER_PN Part #"])
    w.writerows(bom_rows)
with open(os.path.join(out, "CPL_FAB.csv"), "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
    w.writerows(sorted(cpl_rows))
res = {"pass": not errs, "errors": errs, "bom_refs": sorted(bom_refs), "cpl_refs": sorted(cpl_refs),
       "board_refs": sorted(board_refs), "poses": pose,
       "rotation_note": "KiCad rotation copied; fab per-part correction table is a G6 item"}
json.dump(res, open(os.path.join(out, "fab_check.json"), "w", encoding="utf-8"), indent=1)
print("FAB", "PASS" if not errs else "FAIL", errs)
sys.exit(0 if not errs else 1)
