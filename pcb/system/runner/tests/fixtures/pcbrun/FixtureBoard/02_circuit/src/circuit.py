"""pcbrun fixture: a stand-in for a design's circuit.py (no SKiDL). Same CLI shape and CIRCUIT_OK line.
FAKE_CIRCUIT_MODE: ok | exit1 | nomarker | errors | sleep | wrongcount."""
import csv
import json
import os
import sys
import time

NAME = "FixtureBoard"
PACK_TABLE = {"P_A": ("10k", "C1"), "P_B": ("22k", "C3")}
PACK_DEFAULT = "P_A"
OPTIONS = {"nav_block": "populate", "protector": False}
_VALID = {"nav_block": {"populate", "dnp"}, "protector": {True, False}}
SPEC_LINE_COUNTS = {None: (4, 2, 2), "nav_dnp": (3, 1, 2)}

HERE = os.path.dirname(os.path.abspath(__file__))
CIRC = os.path.dirname(HERE)
# pin -> net of every part (the 75_lines fixture: 08_review_gate/lines.json is bound to the default netlist's sha256)
PINS = {"R1": {"1": "V3", "2": "SIG"}, "R2": {"1": "SIG", "2": "GND"}, "U1": {"1": "V3", "2": "SIG", "3": "GND"},
        "U2": {"1": "VIN", "2": "V3", "3": "GND"}, "TP1": {"1": "VIN"}}


def netlist_text(meta):
    """A SKiDL-shaped KiCad netlist (fields incl. the DNP convention: empty on a fitted part), deterministic bytes."""
    out = ['(export', '  (version "D")', '  (design', '    (source "circuit.py")', '    (tool "fixture"))',
           '  (components']
    for ref, val, supplier_pn, _, asm in meta:
        out += ['    (comp', '      (ref "%s")' % ref, '      (value "%s")' % val, '      (fields',
                '        (field', '          (name "SUPPLIER_PN") "%s")' % supplier_pn, '        (field',
                '          (name "DNP")%s))' % ("" if asm else ' "DNP"'), '      (libsource',
                '        (lib "Device")', '        (part "%s")))' % ("TestPoint" if ref.startswith("TP") else ref[0])]
    out.append('  )')
    out.append('  (nets')
    nets = {}
    for ref, pins in PINS.items():
        for pin, net in pins.items():
            nets.setdefault(net, []).append((ref, pin))
    for code, name in enumerate(sorted(nets), 1):
        nodes = " ".join('(node (ref "%s") (pin "%s") (pintype "PASSIVE"))' % n for n in sorted(nets[name]))
        out.append('    (net (code %d) (name "%s") (class "Default") %s)' % (code, name, nodes))
    out.append('  ))')
    return "\n".join(out) + "\n"


def main():
    mode = os.environ.get("FAKE_CIRCUIT_MODE", "ok")
    ov = dict(a.split("=", 1) for a in sys.argv[1:] if "=" in a)
    pack = ov.pop("pack", PACK_DEFAULT)
    opts = dict(OPTIONS)
    for k, v in ov.items():
        opts[k] = {"true": True, "false": False}.get(v.lower(), v)
    tok = {"nav_block": lambda v: "nav_%s" % v, "protector": lambda v: "protector" if v else "no_protector"}
    parts = (["pack_%s" % pack] if pack != PACK_DEFAULT else []) + \
            [tok[k](opts[k]) for k in OPTIONS if opts[k] != OPTIONS[k]]
    variant = "__".join(parts) or None
    build = os.path.join(CIRC, "build", "variants", variant) if variant else os.path.join(CIRC, "build")
    if mode == "sleep":
        time.sleep(60)
    if mode == "exit1":
        print("fixture failure", file=sys.stderr)
        sys.exit(1)
    os.makedirs(build, exist_ok=True)
    nav = opts["nav_block"] == "populate"
    r1 = PACK_TABLE[pack]
    meta = [("R1", r1[0], r1[1], "base", True), ("R2", "1k", "C2", "base", nav),
            ("U1", "MCU", "C100", "ext", True), ("U2", "LDO", "C101", "ext", True),
            ("TP1", "TP", "", "base", False)]
    with open(os.path.join(build, NAME + "_bom_full.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Ref", "Value", "Symbol", "Footprint", "SUPPLIER_PN", "MPN", "Manufacturer", "Class", "Block",
                    "Assembled", "DNP", "BoardOnly", "Note"])
        for ref, val, supplier_pn, cls, asm in meta:
            w.writerow([ref, val, "Device:R", "fp", supplier_pn, "mpn", "mfr", cls, "blk", asm, not asm, False, ""])
    with open(os.path.join(build, NAME + "_bom.csv"), "w", encoding="utf-8") as f:
        f.write("Comment,Designator\n")
    with open(os.path.join(build, "source_manifest.json"), "w", encoding="utf-8") as f:
        json.dump({ref: {"value": val, "supplier_pn": supplier_pn, "footprint": "fp", "mpn": "mpn"}
                   for ref, val, supplier_pn, _, _ in meta}, f, indent=1)
    with open(os.path.join(build, NAME + ".net"), "w", encoding="utf-8", newline="\n") as f:
        f.write(netlist_text(meta))
    with open(os.path.join(build, "build_info.json"), "w", encoding="utf-8") as f:
        json.dump({"variant": variant or "default"}, f)
    if not variant:
        with open(os.path.join(CIRC, "netlist_summary.md"), "w", encoding="utf-8") as f:
            f.write("# fixture netlist summary\n")
    lines = {supplier_pn: cls for _, _, supplier_pn, cls, asm in meta if asm and supplier_pn}
    basic = sum(c == "base" for c in lines.values())
    extra = 1 if mode == "wrongcount" else 0
    res = {"variant": variant or "default", "build": os.path.relpath(build, CIRC).replace("\\", "/"),
           "supplier_pn_lines": len(lines) + extra, "basic_supplier_pn": basic, "extended_supplier_pn": len(lines) - basic + extra,
           "errors": []}
    if mode == "nomarker":
        print("done (no marker)")
        return
    if mode == "errors":
        res["errors"] = ["fixture error in the CIRCUIT_OK json"]
    print("CIRCUIT_OK " + json.dumps(res))


if __name__ == "__main__":
    main()
