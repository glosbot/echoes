"""Write testboard_1led/review/: index.md + the PDF/PNG an engineer looks at, all hashed."""
import hashlib
import json
import os
import shutil


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def write(here, res, work, ev):
    rv = os.path.join(here, "review")
    shutil.rmtree(rv, ignore_errors=True)
    os.makedirs(rv)
    files = ["schematic.pdf", "schematic_preview.png", "render_top.png", "render_bottom.png",
             "render_iso.png", "copper_top.png", "copper_bottom.png"]
    for f in files:
        shutil.copy(os.path.join(work, f), os.path.join(rv, f))
    shutil.copy(os.path.join(work, "fab", "testboard_1led_gerbers.zip"), rv)
    for f in ("BOM_FAB.csv", "CPL_FAB.csv"):
        shutil.copy(os.path.join(work, "fab", f), rv)
    files += ["testboard_1led_gerbers.zip", "BOM_FAB.csv", "CPL_FAB.csv"]

    J = lambda f: json.load(open(os.path.join(work, f), encoding="utf-8"))  # noqa: E731
    erc = J("erc.json")
    erc_n = sum(len(s["violations"]) for s in erc["sheets"])
    drc, drc_all, neg = J("drc.json"), J("drc_all.json"), J("drc_negative.json")
    rs, conn, connr = J("route_stats.json"), J("connectivity.json"), J("connectivity_routed.json")
    pv, mdl, fab = J("placement_verify.json"), J("models.json"), J("fab/fab_check.json")
    stepc = [s for s in ev["steps"] if s["step"].startswith("8 STEP geometry")][0].get("check", {})
    ft = [s for s in ev["steps"] if "Fabrication Toolkit" in s["step"]][0]
    k = os.path.join(here, "kicad")
    rel_res = os.path.relpath(res, here).replace("\\", "/")
    ok = ev["summary"]["fail"] == 0
    bom_lines = open(os.path.join(work, "fab", "BOM_FAB.csv"), encoding="utf-8").read().strip().splitlines()

    md = f"""# testboard_1led review ({ev['stamp']})

**Result: {ev['summary']['pass']}/{ev['summary']['pass'] + ev['summary']['fail']} build steps PASS{'' if ok else ' -- FAILURES, see evidence'}.**
Open in KiCad 9.0.x: `pcb/TestBoard1LedPCB/kicad/testboard_1led.kicad_pro`
(schematic + routed board; project-local footprint library `kicad/lib`, rules `testboard_1led.kicad_dru`).
Evidence: [`{rel_res}/evidence.json`](../{rel_res}/evidence.json) (sha256 `{_sha(os.path.join(res, 'evidence.json'))}`):
every command, tool version, exit code and output hash. Rebuild: `.tools\\venvs\\circuit\\Scripts\\python.exe
TestBoard1LedPCB\\build.py` (about 1-2 min).

## What the board is
Round 30 mm, 2-layer, 1.6 mm, all parts on top. USB-C power-only receptacle (5.1k CC pull-downs, 5 V sink)
-> 500 mA polyfuse -> +5V (10 uF). WS2812C-2020 on +5V with 100 nF; DIN from 3-pin 1.25 mm header J3
(5V / DIN / GND) through 330R; DOUT to LED-out header J2 (5V / DOUT / GND) for chaining. XC6206 LDO -> +3V3
used only for test pad TP3 and the 10k pull-up of the tactile button (BTN -> TP1). Test pads TP1-TP5,
2x M2 holes. Circuit source: `src/circuit.py` (SKiDL); placement: `src/place.py`.

**Logic-level caveat:** WS2812C VIH = 0.7 x VDD ~ 3.5 V at VDD = 5 V, so driving DIN from a 3.3 V
controller (e.g. XIAO) is marginal; it often works on the bench but is not guaranteed.
Use a 5 V-tolerant level shifter (e.g. 74AHCT1G125) or run VDD lower in the real design.

## Results
| Check | Result |
| --- | --- |
| Wired schematic, KiCad ERC (all severities) | {erc_n} violations |
| Connectivity: SKiDL objects == KiCad schematic netlist == SKiDL netlist == placed board | {'EQUAL' if conn['pass'] else 'DIFFERENT'} ({conn['nets_compared']} nets, {conn['pins_compared']} pins) |
| Connectivity negative (R1.1 moved CC1 -> GND) | detected (exit 1) |
| Placement read-back: pose, layer and every pad vs independent CAD prediction | {'PASS' if pv['pass'] else 'FAIL'} |
| 3D model present for every assembled footprint | {'PASS' if mdl['pass'] else 'FAIL'} ({sum(1 for v in mdl['footprints'].values() if v['assembled'])} parts) |
| Freerouting 2.4.1 round trip | {rs['tracks']} tracks, {rs['vias']} vias, {rs['unconnected']} unconnected, {rs['track_length_mm']} mm |
| Routed board connectivity == source | {'EQUAL' if connr['pass'] else 'DIFFERENT'} |
| DRC gate (errors + unconnected + schematic parity), `testboard_1led.kicad_dru` | {len(drc['violations'])} errors, {len(drc['unconnected_items'])} unconnected, {len(drc['schematic_parity'])} parity |
| DRC all severities (informational) | {len(drc_all['violations'])} (warnings: {', '.join(sorted({v['type'] for v in drc_all['violations']})) or 'none'}) |
| DRC negative (+5V track onto a GND pad) | exit 5: {', '.join(sorted({v['type'] for v in neg['violations']}))} |
| fab BOM / CPL: refdes sets equal, CPL X/Y == CAD | {'PASS' if fab['pass'] else 'FAIL'} ({len(fab['cpl_refs'])} placed parts) |
| Fabrication Toolkit 5.3.1 CLI (headless) | {ft['status']}: {', '.join(ft.get('check', {}).get('production_files', []))} |
| STEP (OCP reader): board bbox, all parts above board top, every part located | {'PASS' if stepc.get('pass') else 'FAIL'} (board top z {stepc.get('board_top_z')}, lowest part z {stepc.get('lowest_component_z')}) |

## Files here
| File | sha256 |
| --- | --- |
""" + "".join(f"| [{f}]({f}) | `{_sha(os.path.join(rv, f))}` |\n" for f in files) + f"""
KiCad project (`../kicad/`): """ + ", ".join(f"`{f}` `{_sha(os.path.join(k, f))[:16]}`" for f in sorted(os.listdir(k))
                                             if f.startswith("testboard_1led.")) + f"""

## BOM (fab format)
```
""" + "\n".join(bom_lines) + """
```

## Parts notes
- The SUPPLIER_PN column carries EXAMPLE VALUES (see `src/circuit.py`): no supplier catalogue was queried for this
  board, so basic / extended library types, stock and per-line fees are unknown until you enter your supplier's
  numbers and take a parts snapshot.
- `lib/Echoes_FAB` holds the project-local footprints + STEP models of the three parts KiCad's stock library lacks
  (USB-C 6P power-only receptacle, WS2812C-2020-V1, XKB TS-1187A-B-A-B), written by `lib/fetch_lib.py` (see
  `lib/provenance.json`); pad numbers mapped to KiCad's stock symbols. WS2812C pin order (1 DOUT, 2 GND, 3 DIN, 4 VDD)
  must be re-checked against the datasheet of the part you buy.
- Test pads and mounting holes are excluded from BOM and CPL (not assembled).
- CPL rotations are KiCad's. The per-part fab rotation correction table (G6) belongs to pcbsys and is not applied here.
- The USB-C mating face overhangs the round rim by 0.3 mm at the centre.

## Open items / what a human must do
- Visual review in KiCad (this folder is the agent's evidence, not a sign-off).
- Nothing is ordered; fab ordering stays manual.
- `*.png` is git-ignored outside `reports/`, `reviews/` and `06_exports/`. The PNGs here are local until
  the ignore rules cover `review/`.
"""
    open(os.path.join(rv, "index.md"), "w", encoding="utf-8").write(md)
    print("REVIEW", rv)
