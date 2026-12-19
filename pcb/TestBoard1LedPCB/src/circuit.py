"""testboard_1led -- code-first circuit source (SKiDL 2.3.0, KiCad 9 libraries).

A round 30 mm, 2-layer, all-top-side fab test board:
  USB-C power-only receptacle (2x 5.1k CC pull-downs = 5 V sink)
    -> 500 mA polyfuse -> +5V rail (10 uF bulk)
  +5V -> WS2812C-2020 (VDD 3.7-5.3 V, 100 nF at the LED)
         DIN comes from a 3-pin 1.25 mm header J3 (5V / DIN / GND) through a 330R series resistor;
         DOUT goes to the LED-out header J2 (5V / DOUT / GND) so LEDs can be chained.
  +5V -> XC6206P332MR LDO -> +3V3, used ONLY for the 3V3 test point and the button pull-up.
  SW1 tactile button pulls BTN (10k to +3V3) to GND; BTN is brought to test pad TP1.
  Test pads: TP1 BTN, TP2 DIN (header side), TP3 +3V3, TP4 GND, TP5 +5V. 2x M2 mounting holes.
Logic-level caveat: WS2812C VIH = 0.7*VDD ~ 3.5 V at 5 V, so a 3.3 V controller is marginal.

usage: <circuit venv python> circuit.py <out_dir>
Writes testboard_1led.net (SKiDL netlist), testboard_1led.kicad_sch (wired schematic),
source_manifest.json (pin->net map straight from the SKiDL objects), sch_report.json.
"""
import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# shared adapters are engine-owned (pcb/system/pcbsys/boardkit); pcb/ is found by walking up
_p = HERE
while os.path.basename(_p) != "pcb":
    if os.path.dirname(_p) == _p:
        raise SystemExit("pcb/ not found above %s" % HERE)
    _p = os.path.dirname(_p)
sys.path.insert(0, os.path.join(_p, "system", "pcbsys", "boardkit"))

from skidl import KICAD9, Net, Part, generate_netlist, set_default_tool  # noqa: E402

from sch_wired import write_wired_schematic  # noqa: E402

set_default_tool(KICAD9)
NAME = "testboard_1led"
REV = "A"

FP_R = "Resistor_SMD:R_0603_1608Metric"
FP_C06 = "Capacitor_SMD:C_0603_1608Metric"
FP_C08 = "Capacitor_SMD:C_0805_2012Metric"
FP_JST = "Connector_JST:JST_GH_SM03B-GHS-TB_1x03-1MP_P1.25mm_Horizontal"
FP_TP = "TestPoint:TestPoint_Pad_D1.5mm"

# ref: (lib, symbol, value, footprint, SUPPLIER_PN)
# The SUPPLIER_PN values are EXAMPLE VALUES, not real catalogue numbers: each names the part (value / manufacturer
# part number) so you can look it up. Replace every one with YOUR supplier's catalogue number before a parts snapshot
# or a fab BOM (pcb/docs/your-own-fab-and-supplier.md). None = not assembled.
BOM = {
    "J1": ("Connector", "USB_C_Receptacle_PowerOnly_6P", "USB-C 6P", "Echoes_FAB:USB_C_Receptacle_6P_PowerOnly", "EXAMPLE-USBC-6P"),
    "R1": ("Device", "R", "5.1k", FP_R, "EXAMPLE-R-5K1-0603"),
    "R2": ("Device", "R", "5.1k", FP_R, "EXAMPLE-R-5K1-0603"),
    "F1": ("Device", "Polyfuse", "500mA", "Fuse:Fuse_1206_3216Metric", "EXAMPLE-PTC-500MA-1206"),
    "C1": ("Device", "C", "10uF", FP_C08, "EXAMPLE-C-10UF-0805"),
    "U1": ("Regulator_Linear", "XC6206PxxxMR", "XC6206P332MR", "Package_TO_SOT_SMD:SOT-23", "EXAMPLE-XC6206P332MR"),
    "C2": ("Device", "C", "1uF", FP_C06, "EXAMPLE-C-1UF-0603"),
    "J3": ("Connector", "Conn_01x03_Pin", "DIN_IN", FP_JST, "EXAMPLE-SM03B-GHS-TB"),
    "R3": ("Device", "R", "330", FP_R, "EXAMPLE-R-330R-0603"),
    "D1": ("LED", "WS2812B-2020", "WS2812C-2020", "Echoes_FAB:LED_WS2812C-2020-V1", "EXAMPLE-WS2812C-2020-V1"),
    "C3": ("Device", "C", "100nF", FP_C06, "EXAMPLE-C-100NF-0603"),
    "J2": ("Connector", "Conn_01x03_Socket", "LED_OUT", FP_JST, "EXAMPLE-SM03B-GHS-TB"),
    "SW1": ("Switch", "SW_Push", "BTN", "Echoes_FAB:SW_XKB_TS-1187A-B-A-B", "EXAMPLE-TS-1187A-B-A-B"),
    "R4": ("Device", "R", "10k", FP_R, "EXAMPLE-R-10K-0603"),
    "TP1": ("Connector", "TestPoint", "BTN", FP_TP, None),
    "TP2": ("Connector", "TestPoint", "DIN", FP_TP, None),
    "TP3": ("Connector", "TestPoint", "3V3", FP_TP, None),
    "TP4": ("Connector", "TestPoint", "GND", FP_TP, None),
    "TP5": ("Connector", "TestPoint", "5V", FP_TP, None),
    "H1": ("Mechanical", "MountingHole", "M2", "MountingHole:MountingHole_2.2mm_M2", None),
    "H2": ("Mechanical", "MountingHole", "M2", "MountingHole:MountingHole_2.2mm_M2", None),
}
NOT_ASSEMBLED = {r for r, v in BOM.items() if v[4] is None}   # test pads + holes: no BOM/CPL line

P = {}
for ref, (lib, sym, val, fp, supplier_pn) in BOM.items():
    P[ref] = Part(lib, sym, ref=ref, value=val, footprint=fp, tag=ref)
    if supplier_pn:
        P[ref].fields["SUPPLIER_PN"] = supplier_pn

vbus, v5, v33, gnd = Net("VBUS"), Net("+5V"), Net("+3V3"), Net("GND")
cc1, cc2, din_in, din, dout, btn = (Net("CC1"), Net("CC2"), Net("DIN_IN"), Net("DIN"),
                                    Net("DOUT"), Net("BTN"))
for n in (vbus, v5, gnd):
    n.drive = 100  # supply entry for SKiDL's own ERC

vbus += P["J1"]["VBUS"], P["F1"][1]
cc1 += P["J1"]["CC1"], P["R1"][1]
cc2 += P["J1"]["CC2"], P["R2"][1]
v5 += P["F1"][2], P["C1"][1], P["U1"]["VI"], P["J3"][1], P["D1"]["VDD"], P["C3"][1], P["J2"][1], P["TP5"][1]
v33 += P["U1"]["VO"], P["C2"][1], P["R4"][1], P["TP3"][1]
din_in += P["J3"][2], P["R3"][1], P["TP2"][1]
din += P["R3"][2], P["D1"]["DIN"]
dout += P["D1"]["DOUT"], P["J2"][2]
btn += P["SW1"][1], P["R4"][2], P["TP1"][1]
gnd += (P["J1"]["GND"], P["J1"]["SHIELD"], P["R1"][2], P["R2"][2], P["C1"][2], P["U1"]["GND"],
        P["C2"][2], P["J3"][3], P["D1"]["VSS"], P["C3"][2], P["J2"][3], P["SW1"][2], P["TP4"][1])

# ---- schematic layout (A4, mm, KiCad Y down): signal flow left -> right ----
SCH_LAYOUT = {   # ref: (x, y, rotation[, field placement: R/L/T/TL/TR/BR/TB])
    # 1. power entry: USB-C -> CC sink resistors, polyfuse -> +5V bulk
    "J1": (38.1, 86.36, 0), "R2": (66.04, 104.14, 0), "R1": (76.2, 104.14, 0),
    "F1": (93.98, 78.74, 90), "C1": (106.68, 86.36, 0), "TP5": (116.84, 91.44, 180),
    "#FLG:+5V": (99.06, 93.98), "TP4": (116.84, 104.14, 0), "#FLG:GND": (96.52, 101.6),
    # 2. LED chain: DIN header -> 330R -> WS2812C -> LED-out header
    "J3": (137.16, 88.9, 0), "TP2": (152.4, 88.9, 0), "R3": (162.56, 88.9, 90),
    "D1": (185.42, 88.9, 0, "TR"), "C3": (198.12, 71.12, 0), "J2": (228.6, 88.9, 0),
    # 3. 3V3 branch: LDO -> 3V3 test pad, button pull-up
    "U1": (137.16, 124.46, 0, "BR"), "C2": (162.56, 128.27, 0), "TP3": (172.72, 124.46, 180),
    "R4": (187.96, 127.0, 0), "TP1": (194.31, 133.35, 0), "SW1": (200.66, 140.97, 270),
    "H1": (236.22, 127.0, 0), "H2": (248.92, 127.0, 0),
}
POWER_SYMBOLS = {"GND": "power:GND", "+5V": "power:+5V", "+3V3": "power:+3V3"}


def main():
    out = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
    os.makedirs(out, exist_ok=True)
    generate_netlist(file_=os.path.join(out, NAME + ".net"))
    lib_ids = {r: f"{v[0]}:{v[1]}" for r, v in BOM.items()}
    rep = write_wired_schematic(
        os.path.join(out, NAME + ".kicad_sch"), NAME, [P[r] for r in BOM], lib_ids, SCH_LAYOUT,
        POWER_SYMBOLS,
        {"title": "Echoes testboard_1led - USB-C 5V, WS2812C-2020, button, headers",
         "date": datetime.date.today().isoformat(), "rev": REV, "company": "Echoes",
         "comments": {1: "Source: pcb/TestBoard1LedPCB/src/circuit.py (SKiDL 2.3.0)",
                      2: "Generated: sch_wired.py (kicad-sch-api 0.5.6) - do not hand-edit",
                      3: "WS2812C VIH = 0.7*VDD ~ 3.5 V at 5 V: 3.3 V DIN drive is marginal"}},
        pwr_flags=("+5V", "GND"), no_bom=NOT_ASSEMBLED)
    manifest = {}
    for ref, p in P.items():
        pins = {str(pin.num): pin.net.name for pin in p.pins
                if pin.net is not None and pin.is_connected()}
        manifest[ref] = {"value": str(p.value), "footprint": p.footprint,
                         "supplier_pn": p.fields.get("SUPPLIER_PN"), "assembled": ref not in NOT_ASSEMBLED,
                         "pins": dict(sorted(pins.items()))}
    json.dump(manifest, open(os.path.join(out, "source_manifest.json"), "w"), indent=1, sort_keys=True)
    json.dump(rep, open(os.path.join(out, "sch_report.json"), "w"), indent=1)
    print("CIRCUIT_OK", json.dumps(rep))


if __name__ == "__main__":
    main()
