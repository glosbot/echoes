"""2-sheet SKiDL fixture for pcbsys.sch_hier (run in the circuit venv, cwd = a scratch dir).

usage: <circuit python> sch_hier_fixture.py <out_dir> [--bad-tree]
--bad-tree: build with a power-tree edge whose rail is not on the part (must fail loud; prints FIXTURE_BADTREE_OK).
Writes <out_dir>/fixture.net (SKiDL netlist), source_manifest.json (flat {ref: {..., pins}}, from the SKiDL
objects), the hierarchical KiCad project (fixture.kicad_sch + sheets/*.kicad_sch + fixture.kicad_pro) and
sch_report.json. Sheet 1 "Power in": connector, LDO, bulk caps, a pull-down and a series R into a sheet-local
node; sheet 2 "Logic": a buffer fed by the inter-sheet net SIG_IN, a series R to an output connector, an NC
pin. Rails VIN / +3V3 / GND are power symbols; PWR_FLAG only where KiCad's ERC needs one. The root uses "Logic" as
the hub (its SIG_IN pin takes the partner's row) and draws a two-edge power tree (J1 -VIN-> U1 -+3V3-> U2).
"""
import json
import os
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))            # pcb/system (the engine root)

from skidl import KICAD9, Net, Part, generate_netlist, set_default_tool  # noqa: E402

from pcbsys import sch_hier  # noqa: E402

set_default_tool(KICAD9)
FP_R = "Resistor_SMD:R_0402_1005Metric"
FP_C = "Capacitor_SMD:C_0402_1005Metric"
FP_J = "Connector_JST:JST_GH_SM03B-GHS-TB_1x03-1MP_P1.25mm_Horizontal"
BOM = {   # ref: (lib, symbol, value, footprint, SUPPLIER_PN)
    "J1": ("Connector", "Conn_01x03_Pin", "IN", FP_J, "C514175"),
    "U1": ("Regulator_Linear", "XC6206PxxxMR", "XC6206P332MR", "Package_TO_SOT_SMD:SOT-23", "C5446"),
    "C1": ("Device", "C", "1uF", FP_C, "C52923"),
    "C2": ("Device", "C", "1uF", FP_C, "C52923"),
    "R1": ("Device", "R", "100k", FP_R, "C25741"),
    "R2": ("Device", "R", "1k", FP_R, "C11702"),
    "R3": ("Device", "R", "10k", FP_R, "C25744"),
    "U2": ("74xGxx", "74LVC1G34", "SN74LV1T34DBVR", "Package_TO_SOT_SMD:SOT-23-5", "C100024"),
    "C3": ("Device", "C", "100nF", FP_C, "C1525"),
    "R4": ("Device", "R", "330", FP_R, "C25104"),
    "J2": ("Connector", "Conn_01x02_Pin", "OUT", "Connector_JST:JST_GH_SM02B-GHS-TB_1x02-1MP_P1.25mm_Horizontal",
           "C189893"),
}
P = {}
for ref, (lib, sym, val, fp, supplier_pn) in BOM.items():
    P[ref] = Part(lib, sym, ref=ref, value=val, footprint=fp, tag=ref)
    P[ref].fields["SUPPLIER_PN"] = supplier_pn
vin, v33, gnd = Net("VIN"), Net("+3V3"), Net("GND")
sig, loc, y, out = Net("SIG_IN"), Net("LOCAL_A"), Net("Y_BUF"), Net("OUT")
for n in (vin, gnd):
    n.drive = 100
vin += P["J1"][1], P["U1"]["VI"], P["C1"][1]
sig += P["J1"][2], P["R1"][1], P["R2"][1], P["U2"][2]
gnd += (P["J1"][3], P["U1"]["GND"], P["C1"][2], P["C2"][2], P["R1"][2], P["R3"][2], P["U2"]["GND"], P["C3"][2],
        P["J2"][2])
v33 += P["U1"]["VO"], P["C2"][1], P["U2"]["VCC"], P["C3"][1]
loc += P["R2"][2], P["R3"][1]
y += P["U2"][4], P["R4"][1]
out += P["R4"][2], P["J2"][1]
P["U2"][1] += NC  # noqa: F821  (SKiDL installs NC as a builtin)

SHEETS = [sch_hier.SheetPlan("Power in", "sheets/power_in.kicad_sch", ["J1", "U1", "C1", "C2", "R1", "R2", "R3"],
                             notes=["Fixture sheet 1: rails VIN, +3V3; SIG_IN leaves through a hierarchical label."]),
          sch_hier.SheetPlan("Logic", "sheets/logic.kicad_sch", ["U2", "C3", "R4", "J2"])]


TREE = {"at": (0.0, 60.0), "pitch": (50.8, 15.24), "title": "Fixture power tree",
        "nodes": {"J1": {"at": (0, 0), "refs": ["J1"], "role": "input"},
                  "U1": {"at": (1, 0), "refs": ["U1"], "role": "LDO"},
                  "U2": {"at": (2, 0), "refs": ["U2"], "role": "load"}},
        "edges": [("J1", "U1", "VIN"), ("U1", "U2", "+3V3")]}


def main():
    out_dir = pathlib.Path(sys.argv[1]).resolve()
    bad = "--bad-tree" in sys.argv
    out_dir.mkdir(parents=True, exist_ok=True)
    generate_netlist(file_=str(out_dir / "fixture.net"))
    manifest = {}
    for ref, p in P.items():
        lib, sym = BOM[ref][:2]
        manifest[ref] = {"symbol": "%s:%s" % (lib, sym), "value": str(p.value), "footprint": p.footprint,
                         "supplier_pn": p.fields["SUPPLIER_PN"], "dnp": False, "board_only": False,
                         "pins": {str(q.num): q.net.name for q in p.pins if q.is_connected()},
                         "nc_pins": sorted(str(q.num) for q in p.pins if q.nets and not q.is_connected())}
    (out_dir / "source_manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")
    tree = dict(TREE)
    if bad:
        tree["edges"] = TREE["edges"] + [("U2", "J1", "VIN")]      # U2 has no VIN pin
        try:
            sch_hier.build(out_dir / "bad", "fixture", sch_hier.parts_from_manifest(manifest), SHEETS,
                           power={"VIN": "power:VCC", "+3V3": "power:+3V3", "GND": "power:GND"},
                           supply_nets=("VIN", "+3V3", "GND"), power_tree=tree)
        except sch_hier.SchError as exc:
            print("FIXTURE_BADTREE_OK " + str(exc))
            return
        raise SystemExit("bad power tree was accepted")
    rep = sch_hier.build(
        out_dir, "fixture", sch_hier.parts_from_manifest(manifest), SHEETS,
        power={"VIN": "power:VCC", "+3V3": "power:+3V3", "GND": "power:GND"},
        supply_nets=("VIN", "+3V3", "GND"),
        title={"design": "sch_hier fixture", "date": "2026-09-22", "rev": "T1", "company": "Echoes",
               "comments": ["pcbsys/tests/fixtures/sch_hier_fixture.py"]},
        root_notes=["sch_hier fixture: two sheets, one inter-sheet net (SIG_IN)."],
        root_positions={"Power in": (0.0, 0.0), "Logic": (101.6, 20.32)}, root_hub="Logic", power_tree=tree)
    (out_dir / "sch_report.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
    print("FIXTURE_OK " + json.dumps({"sheets": [s["name"] for s in rep["sheets"]], "flags": rep["pwr_flags"]}))


if __name__ == "__main__":
    main()
