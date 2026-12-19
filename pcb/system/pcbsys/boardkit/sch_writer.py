"""Deterministic readable-schematic writer: SKiDL circuit -> KiCad 9.kicad_sch (kicad-sch-api).

Why: SKiDL's own generate_schematic autoplacer produced an overlapping, hard-to-read sheet
(demo; a second run raised a routing exception). This writer places
each symbol at an explicit position from the circuit source and attaches a net label to every
connected pin, so the sheet is legible and KiCad itself derives connectivity from label names
(checked by `kicad-cli sch erc` and by the independent source-vs-schematic netlist diff).
Unconnected pins get a no-connect flag. `pwr_flags` places power:PWR_FLAG on supply-entry
nets (ERC driver declaration, not a part: excluded from BOM/board by KiCad).
"""
import math

import kicad_sch_api as ksa

GRID = 2.54
STUB = 5.08


def _snap(v):
    return round(round(v / GRID) * GRID, 4)


def pin_position(comp, num):
    """Absolute schematic position of pin `num`, computed here (NOT via kicad-sch-api).

    kicad-sch-api 0.5.x `get_component_pin_position` rotates 90/270-degree symbols the wrong
    way (it turns (1,0) into (0,+1), i.e. clockwise on a Y-down sheet; KiCad rotates CCW as
    displayed). Found  by the source-vs-schematic netlist diff: a 270-degree LED had
    A/K labels swapped. KiCad: symbol space is Y-up; negate Y, then rotate CCW-on-screen.
    """
    for pin in comp.pins:
        if str(pin.number) == str(num):
            x, y = pin.position.x, -pin.position.y
            t = math.radians(comp.rotation or 0)
            c, s = round(math.cos(t)), round(math.sin(t))
            xr, yr = x * c + y * s, -x * s + y * c
            return ksa.core.types.Point(round(comp.position.x + xr, 4),
                                        round(comp.position.y + yr, 4))
    return None


def _stub_label(sch, pos, centre, net):
    """Wire stub pointing away from the symbol centre, net label at its end, text outward."""
    dx, dy = pos.x - centre[0], pos.y - centre[1]
    if abs(dx) >= abs(dy):
        d, rot = ((1, 0), 0) if dx >= 0 else ((-1, 0), 180)
    else:  # schematic Y grows downward
        d, rot = ((0, 1), 270) if dy >= 0 else ((0, -1), 90)
    end = (round(pos.x + d[0] * STUB, 4), round(pos.y + d[1] * STUB, 4))
    sch.add_wire((pos.x, pos.y), end)
    sch.add_label(net, position=end, rotation=rot)


def write_schematic(path, parts, lib_ids, positions, title, pwr_flags=(), flag_positions=None):
    """parts: SKiDL Part objects; lib_ids: {ref: "Lib:Symbol"}; positions: {ref: (x_mm, y_mm, rot_deg)}."""
    sch = ksa.create_schematic(title)
    sch.set_title_block(title=title, company="Echoes", rev="S0")
    comps = {}
    for p in parts:
        x, y, rot = positions[p.ref]
        comps[p.ref] = sch.components.add(lib_ids[p.ref], reference=p.ref, value=str(p.value),
                                          position=(_snap(x), _snap(y)), footprint=p.footprint,
                                          rotation=rot)
        if p.fields.get("SUPPLIER_PN"):
            comps[p.ref].add_property("SUPPLIER_PN", p.fields["SUPPLIER_PN"], hidden=True)
    done = set()
    for p in parts:
        cx, cy, _ = positions[p.ref]
        for pin in p.pins:
            num = str(pin.num)
            pos = pin_position(comps[p.ref], num)
            if pos is None:
                raise RuntimeError(f"pin {p.ref}.{num} not found in symbol {lib_ids[p.ref]}")
            key = (round(pos.x, 3), round(pos.y, 3))
            if key in done:  # stacked pins (e.g. USB-C A12/B12) share one stub
                continue
            done.add(key)
            if pin.net is None or not pin.is_connected():
                sch.no_connects.add(position=(pos.x, pos.y))
                continue
            _stub_label(sch, pos, (_snap(cx), _snap(cy)), pin.net.name)
    flag_positions = flag_positions or {}
    for i, net in enumerate(pwr_flags):
        ref = f"#FLG{i + 1:02d}"
        x, y = flag_positions.get(net, (30 + 20 * i, 150))
        sch.components.add("power:PWR_FLAG", reference=ref, value="PWR_FLAG",
                           position=(_snap(x), _snap(y)))
        pos = pin_position(sch.components.get(ref), "1")
        _stub_label(sch, pos, (_snap(x), _snap(y) - 5.0), net)
    sch.save(path)
    return path
