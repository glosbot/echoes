"""Fixture: multi-unit symbol support in sch_wired.py (audit M8), LM393 dual comparator.
Uses the ROOT symbol Comparator:LM2903 (value LM393, pin-identical): the derived Comparator:LM393
(extends LM2903) is embedded by kicad-sch-api 0.5.6 in a form KiCad flags as lib_symbol_mismatch
(ERC warning x3; connectivity still equal). Known issue, see toolchain.lock.json.

usage: <circuit venv python> multiunit_lm393.py <out_dir>
Circuit: comparator A compares a 10k/10k divider (VREF) with an input header pin and drives an
open-collector output with a 10k pull-up; comparator B is wired as a follower-ish second channel;
the power unit (V+/GND) sits on its own. All three LM393 units are placed and wired.
Then (by the caller, see run_fixture.py) KiCad ERC must be clean and the KiCad netlist of the
generated schematic must equal the SKiDL source partition.
"""
import json
import os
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
sys.path.insert(0, KIT)
from skidl import KICAD9, Net, Part, generate_netlist, set_default_tool  # noqa: E402
from sch_wired import write_wired_schematic  # noqa: E402

set_default_tool(KICAD9)
FP_R = "Resistor_SMD:R_0603_1608Metric"
LIB = {"U1": ("Comparator", "LM2903", "LM393", "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm"),
       "R1": ("Device", "R", "10k", FP_R), "R2": ("Device", "R", "10k", FP_R),
       "R3": ("Device", "R", "10k", FP_R), "R4": ("Device", "R", "10k", FP_R),
       "J1": ("Connector", "Conn_01x04_Pin", "IO", "Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical")}
P = {r: Part(l, s, ref=r, value=v, footprint=f, tag=r) for r, (l, s, v, f) in LIB.items()}
v5, gnd = Net("+5V"), Net("GND")
vref, ina, inb, outa, outb = Net("VREF"), Net("IN_A"), Net("IN_B"), Net("OUT_A"), Net("OUT_B")
v5.drive = gnd.drive = 100
v5 += P["U1"][8], P["R1"][1], P["R3"][1], P["R4"][1], P["J1"][1]
gnd += P["U1"][4], P["R2"][2], P["J1"][4]
vref += P["R1"][2], P["R2"][1], P["U1"][3], P["U1"][5]   # + inputs of A and B
ina += P["J1"][2], P["U1"][2]                            # - input A
inb += P["J1"][3], P["U1"][6]                            # - input B
outa += P["U1"][1], P["R3"][2]
outb += P["U1"][7], P["R4"][2]

LAYOUT = {
    "J1": (40.64, 88.9, 0),
    "R1": (76.2, 63.5, 0), "R2": (76.2, 81.28, 0),
    "U1": (111.76, 76.2, 0), "U1.2": (111.76, 111.76, 0), "U1.3": (152.4, 88.9, 0),
    "R3": (132.08, 60.96, 0), "R4": (132.08, 99.06, 0),
    "#FLG:+5V": (165.1, 66.04), "#FLG:GND": (165.1, 116.84),
}


def main():
    out = os.path.abspath(sys.argv[1])
    os.makedirs(out, exist_ok=True)
    generate_netlist(file_=os.path.join(out, "lm393.net"))
    rep = write_wired_schematic(os.path.join(out, "lm393.kicad_sch"), "lm393", list(P.values()),
                                {r: f"{v[0]}:{v[1]}" for r, v in LIB.items()}, LAYOUT,
                                {"GND": "power:GND", "+5V": "power:+5V"},
                                {"title": "sch_wired multi-unit fixture (LM393)", "date": "", "rev": "1",
                                 "company": "Echoes"}, pwr_flags=("+5V", "GND"))
    man = {r: {"footprint": p.footprint, "pins": {str(q.num): q.net.name for q in p.pins
                                                  if q.net is not None and q.is_connected()}}
           for r, p in P.items()}
    json.dump(man, open(os.path.join(out, "source_manifest.json"), "w"), indent=1, sort_keys=True)
    print("FIXTURE_OK", json.dumps(rep))


if __name__ == "__main__":
    main()
