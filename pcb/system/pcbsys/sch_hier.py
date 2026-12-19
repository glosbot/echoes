"""pcbsys.sch_hier -- readable, HIERARCHICAL KiCad 9 schematic from a SKiDL part list.

Runs in the circuit venv (setup/INTERFACE.md): it reuses the geometry helpers of
`pcbsys/boardkit/sch_wired.py` (pin geometry, rotation, grid snap, s-expression reader), which imports
kicad-sch-api at module level. Importing this module elsewhere is fine; `build` imports sch_wired lazily.

Input
  parts: [Part]  -- ref, lib_id, value, footprint, fields, pin number -> net (None = no-connect),
            dnp / in_bom; normally made from a SKiDL `source_manifest.json` (`parts_from_manifest`).
  sheets: [SheetPlan] -- one sheet per circuit block, refs in signal-flow order, optional notes
            and an optional layout table {"REF" | "REF.<unit>": (x, y, rot)} in sheet millimetres.
  power: {net: "power:<symbol>"} -- rails drawn as power symbols (one symbol per pin).
Output (out_dir)
  <project>.kicad_sch (root), <sheet files>, <project>.kicad_pro, sym-lib-table, fp-lib-table and
  lib/<local_lib>.kicad_sym (design-local symbols, see below).

Drawing rules (deterministic, fail loud):
  * Root: one sheet symbol per block at the given position (else plan-order rows). An inter-sheet
    net with two sheet endpoints is WIRED (its local label sits on the wire); a net with >= 3 sheet
    endpoints, or one that reaches a `root_label_sheets` block (test pads), is joined by LABELS
    ONLY (short stub + local label at every sheet pin). KiCad names every inter-sheet net "/NET".
    A `root_hub` block (the MCU) takes the row of each wired partner pin, so those wires run
    straight. Sheet-pin shapes follow the signal direction (`port_roles` + pin electrical types,
    complementary output <-> input). Under each block: the rails it sources / uses; an optional
    power tree (`power_tree`, validated against the netlist) draws rail flow part by part.
  * Sub-sheets: anchors (ICs, connectors, transistors, switches; every unit of a multi-unit part)
    at the layout table position, else on an automatic left -> right row in plan order. 2-pin parts
    (R, C, L, NTC) and test pads are placed next to the anchor pin they serve (greedy candidate
    search, collision-checked against bodies, fields, labels and power symbols).
  * Rails / GND: a power symbol at every pin (never wired across the sheet). PWR_FLAG only on a
    declared supply net that has a power-input pin and no power-output pin (KiCad's ERC rule); on a
    signal net the flag hangs on a short stub off the routed net (never a routed loop), on a rail it
    sits next to its own power symbol (layout key "#FLG:<net>" places it).
  * Every other net is wired: orthogonal wires from an A* grid router (1.27 mm grid) that never
    touches a foreign pin, wire, label or body; T-connections are split and get a junction.
    Crossings are expensive, and a run may not continue another net's run (or a label / power
    text) on the same row or column closer than 5.08 mm. A pin the router cannot reach gets a
    second label of the same net (reported, never silent). `SheetPlan.split` draws chosen pins of a
    net as a separate piece with its own label. The report lists, per sheet, the crossings,
    collinear near-misses and rotated labels that remain (`drawing` in sch_report.json).
  * Names: a net used on several sheets gets a hierarchical label on each sheet; a net local to
    one sheet gets one global label. KiCad then names every net exactly like the SKiDL source
    ("NET" or "/NET"), which is what pcbsys.connectivity compares pin by pin. KiCad flags a
    single-use global label as `global_label_dangling`; the generated.kicad_pro sets that one rule
    to "ignore" (reason in the project file) because the pin-for-pin netlist proof replaces it.
  * Design-local symbol library `<local_lib>`: (a) symbols for parts that have no KiCad library
    symbol (SKiDL templates, given with pin names/types), (b) copies of library symbols whose pin
    electrical types the design corrects (`pin_types`, each with a reason). Nothing is typed
    silently: every change is listed in the symbol description and in the build report.
    A placeholder is a rectangle; with `graphic_from: "<lib>:<symbol>"` (e.g. "Switch:SW_Push") the
    stock symbol's drawing is copied inside it and the stock pins map by number onto the template
    pins, whose connection points, sides, numbers, names and types stay the placeholder's (the sheet
    routes as before; names are hidden, the drawing replaces them); a missing stock library / symbol
    or a drawing that cannot fit is a SchError.
  * Reference, value and SUPPLIER_PN are visible; DNP parts carry KiCad's DNP flag; board-only parts
    (test pads) are excluded from the BOM; every sheet has a title block (design, rev, date, sheet).
    Typed copies drop pin-1 marker circles (they read as inversion bubbles) and any symbol texts
    listed in `strip_texts`; placeholder pins never stack (each pin number stays legible).
"""

import collections
import dataclasses
import heapq
import json
import math
import os
import pathlib
import re
import shutil
import uuid

SYSTEM_DIR = pathlib.Path(__file__).resolve().parents[1]           # pcb/system (the engine)
SYS_REL = "pcb/" + SYSTEM_DIR.name                           # as util.SYS_REL (no package import needed)
GRID = 1.27
FONT = 1.27
NOTE_FONT = 1.5        # sheet notes / power tree text (fields keep KiCad's 1.27 mm)
ZONE = 3               # grid cells beyond a run end / text end that another net's collinear run must keep clear
ZONE_PEN = 25.0        # router cost per step inside such a zone
CROSS_PEN = 30.0       # router cost of a wire crossing (a detour of ~30 grid steps is preferred)
VERT_LABEL_PEN = 30.0  # a vertical (rotated) label only when no horizontal one fits
CHAR_W = 0.95          # KiCad stroke font: advance per character in units of the text size (measured, 9.0.8)
KTYPES = {"input", "output", "bidirectional", "tri_state", "passive", "free", "unspecified", "power_in",
          "power_out", "open_collector", "open_emitter", "no_connect"}
PAPERS = {"A4": (297.0, 210.0), "A3": (420.0, 297.0), "A2": (594.0, 420.0)}
TITLE_H = 40.64        # bottom strip kept free for KiCad's title block
NS = uuid.UUID("5b0b64a2-8c1e-4f7e-9a53-2f1d1c9e0a11")


class SchError(RuntimeError):
    pass


_SW = None


def _sw():
    """pcbsys/boardkit/sch_wired.py (read-only reuse): snap, _sexp, _xr, lib_pin_geo, _blocks. Imported lazily
    (it needs kicad-sch-api, which only the circuit venv has) and as a package submodule, never via sys.path."""
    global _SW
    if _SW is None:
        from .boardkit import sch_wired
        _SW = sch_wired
    return _SW


def snap(v, g=GRID):
    return round(round(v / g) * g, 4)


def _uid(*key):
    return str(uuid.uuid5(NS, "/".join(str(k) for k in key)))


def _q(s):
    return '"%s"' % str(s).replace("\\", "\\\\").replace('"', '\\"')


def _f(v):
    v = round(float(v), 4)
    return ("%d" % v) if v == int(v) else ("%.4f" % v).rstrip("0").rstrip(".")


# =========================================================================================== data

@dataclasses.dataclass
class Part:
    ref: str
    lib_id: str
    value: str
    footprint: str
    pins: dict                                       # pin number -> net name, or None (no-connect)
    fields: dict = dataclasses.field(default_factory=dict)
    visible: tuple = ("SUPPLIER_PN",)
    dnp: bool = False
    in_bom: bool = True


@dataclasses.dataclass
class SheetPlan:
    name: str
    file: str                                        # relative to the project dir, forward slashes
    refs: list
    notes: list = dataclasses.field(default_factory=list)
    layout: dict = dataclasses.field(default_factory=dict)
    paper: str = "auto"
    split: dict = dataclasses.field(default_factory=dict)   # {net: [["KEY:pin",...],...]}: drawn apart, own label
    texts: list = dataclasses.field(default_factory=list)   # [(x, y, text)]: sheet-local headings (baseline left)


def parts_from_manifest(manifest, visible=("SUPPLIER_PN",)):
    """SKiDL source manifest ({ref: {symbol, value, footprint, supplier_pn, mpn, manufacturer, dnp, board_only,
    pins, nc_pins}}) -> {ref: Part}. Board-only parts (test pads) are excluded from the BOM."""
    out = {}
    for ref, m in manifest.items():
        pins = {str(k): v for k, v in m.get("pins", {}).items()}
        for n in m.get("nc_pins", []):
            if str(n) in pins:
                raise SchError("%s pin %s is both connected and NC in the manifest" % (ref, n))
            pins[str(n)] = None
        fields = collections.OrderedDict()
        for k, src in (("SUPPLIER_PN", "supplier_pn"), ("MPN", "mpn"), ("Manufacturer", "manufacturer")):
            if m.get(src):
                fields[k] = m[src]
        out[ref] = Part(ref=ref, lib_id=m["symbol"], value=str(m["value"]), footprint=m["footprint"], pins=pins,
                        fields=fields, visible=tuple(visible), dnp=bool(m.get("dnp")) and not m.get("board_only"),
                        in_bom=not m.get("board_only"))
    return out


# =========================================================================================== s-expr text

def _scan_close(text, i):
    """index just past the list that opens at text[i] == '('."""
    depth = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == '"':
            i += 1
            while text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise SchError("unbalanced s-expression")


def _children(text, i0=0):
    """(start, end) of every direct child list of the list opening at text[i0]."""
    i0 = text.index("(", i0)
    out, i, n = [], i0 + 1, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            i += 1
            while text[i] != '"':
                i += 2 if text[i] == "\\" else 1
            i += 1
        elif c == "(":
            j = _scan_close(text, i)
            out.append((i, j))
            i = j
        elif c == ")":
            return out
        else:
            i += 1
    return out


_TOK = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()]+')


def _normalize(raw):
    """KiCad 6 library text (easyeda2kicad) -> tokens KiCad 9 writes: no `(id n)`, `hide` -> `(hide yes)`."""
    raw = re.sub(r'\s*\(id\s+\d+\)', "", raw)
    out, last, prev = [], 0, None
    for m in _TOK.finditer(raw):
        t = m.group(0)
        if t == "hide" and prev != "(":
            nxt = raw[m.end():m.end() + 5].lstrip()
            if not (nxt.startswith("yes") or nxt.startswith("no")):
                out.append(raw[last:m.start()])
                out.append("(hide yes)")
                last = m.end()
        prev = t
    out.append(raw[last:])
    return "".join(out)


def _indent(raw, tabs):
    return "\n".join(("\t" * tabs + ln.strip()) if ln.strip() else ln for ln in raw.splitlines())


# =========================================================================================== symbols

@dataclasses.dataclass
class LibPin:
    unit: int
    num: str
    name: str
    ktype: str
    x: float
    y: float
    angle: float
    length: float
    hidden: bool

    def rec(self):
        return (self.unit, self.num, self.x, self.y, self.angle, self.length)


@dataclasses.dataclass
class SymModel:
    lib_id: str
    raw: str
    pins: list
    units: list
    bbox: dict
    power: bool
    props: dict


def _parse_model(lib_id, raw):
    sw = _sw()
    tree = sw._sexp(raw)
    if not tree or tree[0] != "symbol":
        raise SchError("not a symbol: %s" % lib_id)
    base = lib_id.split(":", 1)[1]
    pins, pts, props = [], {}, {}
    power = any(n == "power" or (isinstance(n, list) and n and n[0] == "power") for n in tree)

    def walk(node, unit, acc):
        for n in node:
            if not isinstance(n, list) or not n:
                continue
            if n[0] == "pin":
                at = [m for m in n if isinstance(m, list) and m[0] == "at"][0]
                ln = [m for m in n if isinstance(m, list) and m[0] == "length"]
                num = [m for m in n if isinstance(m, list) and m[0] == "number"][0][1]
                nm = [m for m in n if isinstance(m, list) and m[0] == "name"][0][1]
                hid = "hide" in n or any(isinstance(m, list) and m and m[0] == "hide" and
                                         (len(m) == 1 or m[1] == "yes") for m in n)
                if n[1] not in KTYPES:
                    raise SchError("%s pin %s: unknown electrical type %r" % (lib_id, num, n[1]))
                pins.append(LibPin(unit, str(num), nm, n[1], float(at[1]), float(at[2]),
                                   float(at[3]) if len(at) > 3 else 0.0, float(ln[0][1]) if ln else 0.0, hid))
                continue
            if n[0] in ("property", "text", "text_box"):
                continue
            if n[0] in ("start", "end", "center", "mid", "xy") and len(n) >= 3:
                try:
                    acc.append((float(n[1]), float(n[2])))
                except ValueError:
                    pass
            if n[0] == "circle":
                c = [m for m in n if isinstance(m, list) and m[0] == "center"][0]
                r = float([m for m in n if isinstance(m, list) and m[0] == "radius"][0][1])
                acc += [(float(c[1]) - r, float(c[2]) - r), (float(c[1]) + r, float(c[2]) + r)]
            walk(n, unit, acc)

    for n in tree:
        if isinstance(n, list) and n and n[0] == "property":
            at = [m for m in n if isinstance(m, list) and m[0] == "at"]
            props[n[1]] = (n[2], (float(at[0][1]), float(at[0][2])) if at else (0.0, 0.0))
    for sub in [n for n in tree if isinstance(n, list) and n and n[0] == "symbol"]:
        nm = sub[1]
        if not nm.startswith(base + "_"):
            raise SchError("%s: unit %r does not carry the symbol name prefix" % (lib_id, nm))
        unit, style = (int(v) for v in nm[len(base) + 1:].split("_")[:2])
        if style == 2:
            continue
        acc = pts.setdefault(unit, [])
        walk(sub[2:], unit, acc)
    units = sorted({u for u in pts if u > 0} | {p.unit for p in pins if p.unit > 0}) or [1]
    bbox = {}
    for u in units:
        acc = pts.get(u, []) + pts.get(0, [])
        if acc:
            bbox[u] = (min(p[0] for p in acc), min(p[1] for p in acc), max(p[0] for p in acc), max(p[1] for p in acc))
    return SymModel(lib_id, raw, pins, units, bbox, power, props)


class SymbolLib:
    """Library access: flattened symbol text (what the schematic embeds) + a geometric model.

    lib_paths: {nickname:.kicad_sym}. Design-local symbols (placeholders, typed copies) are held in
    `self.local` and written to lib/<local_nick>.kicad_sym by the builder."""

    def __init__(self, lib_paths, local_nick):
        self.paths = {k: pathlib.Path(v) for k, v in (lib_paths or {}).items()}
        self.local_nick = local_nick
        self._files = {}
        self._where = {}                           # nickname -> the.kicad_sym file actually read
        self._models = {}
        self.local = collections.OrderedDict()     # lib_id -> {"raw", "source", "changes", "reason"}

    def _symbols(self, nick):
        if nick not in self._files:
            p = self.paths.get(nick)
            if p is None and os.environ.get("KICAD9_SYMBOL_DIR"):          # KiCad stock library
                p = pathlib.Path(os.environ["KICAD9_SYMBOL_DIR"]) / (nick + ".kicad_sym")
            if p is None or not p.is_file():
                raise SchError("symbol library %r is not configured (lib_paths: %s; KICAD9_SYMBOL_DIR: %s)"
                               % (nick, sorted(self.paths), os.environ.get("KICAD9_SYMBOL_DIR") or "unset"))
            self._where[nick] = p
            text = p.read_text(encoding="utf-8")
            syms = {}
            for a, b in _children(text, 0):
                m = re.match(r'\(symbol\s+"((?:[^"\\]|\\.)*)"', text[a:b])
                if m:
                    syms[m.group(1)] = text[a:b]
            self._files[nick] = syms
        return self._files[nick]

    def library_raw(self, lib_id):
        """Flattened (extends resolved), normalised symbol text named `lib_id`."""
        nick, name = lib_id.split(":", 1)
        syms = self._symbols(nick)
        if name not in syms:
            raise SchError("symbol %s not found in library %s (%s)" % (name, nick, self._where[nick]))
        blk = _normalize(syms[name])
        blk = re.sub(r'^\(symbol\s+"(?:[^"\\]|\\.)*"', "(symbol %s" % _q(lib_id), blk, count=1)
        ext = re.search(r'\(extends\s+"((?:[^"\\]|\\.)*)"\)', blk)
        if not ext:
            return blk
        pname = ext.group(1)
        parent = self.library_raw(nick + ":" + pname)
        props = [blk[a:b] for a, b in _children(blk) if blk.startswith("(property", a)]
        kids, done = [], False
        for a, b in _children(parent):
            c = parent[a:b]
            if c.startswith("(property"):
                if not done:
                    kids += props
                    done = True
                continue
            if c.startswith("(symbol"):
                c = re.sub(r'^\(symbol\s+"%s_' % re.escape(pname), '(symbol "%s_' % name, c, count=1)
            kids.append(c)
        return "(symbol %s\n%s\n)" % (_q(lib_id), "\n".join(kids))

    def add_placeholder(self, name, pins, ref_prefix="U", sides=None, description="", reason="", graphic_from=None):
        """A rectangle symbol for a part with no library symbol. pins: [(num, name, ktype)].

        graphic_from ("<lib>:<symbol>", e.g. "Switch:SW_Push"): draw the stock symbol's graphics inside the rectangle
        (see placeholder_raw). The stock symbol is resolved like any library symbol (lib_paths, else the pinned
        KICAD9_SYMBOL_DIR); a missing library or symbol is a SchError, never a plain rectangle."""
        lib_id = "%s:%s" % (self.local_nick, name)
        graphic = None
        if graphic_from is not None:
            if not (isinstance(graphic_from, str) and re.fullmatch(r"[^:\s]+:[^:\s]+", graphic_from)):
                raise SchError("placeholder %s: graphic_from %r is not '<library>:<symbol>'" % (lib_id, graphic_from))
            try:
                graphic = (graphic_from, self.library_raw(graphic_from))
            except SchError as exc:
                raise SchError("placeholder %s: graphic_from %s cannot be resolved: %s" % (lib_id, graphic_from, exc))
        raw, gchanges = placeholder_raw(lib_id, pins, ref_prefix, sides, description, graphic=graphic,
                                        with_changes=True)
        self.local[lib_id] = {"raw": raw, "source": None,
                              "changes": ["generated from %d template pins" % len(pins)] + gchanges,
                              "reason": reason, "graphic_from": graphic_from}
        self._models.pop(lib_id, None)
        return lib_id

    def add_typed_copy(self, src_lib_id, types, reason, strip_texts=()):
        """Copy of a library symbol with pin electrical types changed: types {pin number: ktype}. Pin-1 marker
        circles (radius <= 0.5 mm: they read as inversion bubbles on the pin name) and the symbol texts named in
        strip_texts are removed; every change is listed in the description and the report."""
        name = src_lib_id.split(":", 1)[1]
        lib_id = "%s:%s" % (self.local_nick, name)
        raw = self.library_raw(src_lib_id)
        raw = re.sub(r'^\(symbol\s+"(?:[^"\\]|\\.)*"', "(symbol %s" % _q(lib_id), raw, count=1)
        raw, changes = _retype(raw, types, src_lib_id)
        raw, cosmetic = _strip_graphics(raw, strip_texts, src_lib_id)
        changes = changes + cosmetic
        desc = "Design-local copy of %s; changes: %s. Reason: %s" % (
            src_lib_id, ", ".join(changes) or "none", reason)
        raw = _set_prop(raw, "Description", desc)
        self.local[lib_id] = {"raw": raw, "source": src_lib_id, "changes": changes, "reason": reason}
        self._models.pop(lib_id, None)
        return lib_id

    def raw(self, lib_id):
        if lib_id in self.local:
            return self.local[lib_id]["raw"]
        return self.library_raw(lib_id)

    def model(self, lib_id):
        if lib_id not in self._models:
            self._models[lib_id] = _parse_model(lib_id, self.raw(lib_id))
        return self._models[lib_id]


def _set_prop(raw, key, value):
    for a, b in _children(raw):
        blk = raw[a:b]
        m = re.match(r'\(property\s+"%s"\s+"(?:[^"\\]|\\.)*"' % re.escape(key), blk)
        if m:
            return raw[:a] + "(property %s %s" % (_q(key), _q(value)) + blk[m.end():] + raw[b:]
    kids = _children(raw)
    at = kids[0][0] if kids else raw.index("(", 1)
    ins = '(property %s %s (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))\n' % (_q(key), _q(value))
    return raw[:at] + ins + raw[at:]


def _strip_graphics(raw, strip_texts, lib_id):
    """Remove pin-1 marker circles (radius <= 0.5 mm) and the (text "...") items named in strip_texts."""
    cuts, changes = [], []
    for m in re.finditer(r"\(circle\b", raw):
        end = _scan_close(raw, m.start())
        r = re.search(r"\(radius\s+([-0-9.]+)\)", raw[m.start():end])
        if r and float(r.group(1)) <= 0.5:
            cuts.append((m.start(), end))
    if cuts:
        changes.append("%d pin-1 marker circle(s) removed" % len(cuts))
    for t in strip_texts:
        hits = [(m.start(), _scan_close(raw, m.start())) for m in re.finditer(r"\(text\s+" + re.escape(_q(t)), raw)]
        if not hits:
            raise SchError("%s: symbol text %r to strip not found" % (lib_id, t))
        cuts += hits
        changes.append("text %r removed" % t)
    for a, b in sorted(cuts, reverse=True):
        raw = raw[:a] + raw[b:]
    return raw, changes


def _retype(raw, types, lib_id):
    types = {str(k): v for k, v in types.items()}
    for v in types.values():
        if v not in KTYPES:
            raise SchError("%s: unknown KiCad pin type %r" % (lib_id, v))
    seen, out, last, changes = set(), [], 0, []
    for m in re.finditer(r"\(pin\s+(\w+)\s+(\w+)", raw):
        end = _scan_close(raw, m.start())
        num = re.search(r'\(number\s+"((?:[^"\\]|\\.)*)"', raw[m.start():end]).group(1)
        if num in types:
            seen.add(num)
            if m.group(1) != types[num]:
                out.append(raw[last:m.start(1)])
                out.append(types[num])
                last = m.end(1)
                changes.append("%s %s->%s" % (num, m.group(1), types[num]))
    missing = sorted(set(types) - seen)
    if missing:
        raise SchError("%s: pins %s not in the symbol" % (lib_id, missing))
    out.append(raw[last:])
    return "".join(out), sorted(set(changes), key=lambda c: (len(c.split()[0]), c))


def placeholder_raw(lib_id, pins, ref_prefix="U", sides=None, description="", graphic=None, with_changes=False):
    """Placeholder symbol text for a part with no library symbol: a rectangle with the template pins (numbers, names,
    electrical types) on the sides `sides` gives ({num: "L" | "R" | "T" | "B", or "L:<order>"}; default by name /
    type). graphic = (stock lib_id, flattened stock symbol text) or None: with it the stock drawing and a lead per
    mapped pin are drawn inside the rectangle and pin names are hidden; rectangle and pins are unchanged
    (_placeholder_graphic). with_changes: return (text, changes)."""
    name = lib_id.split(":", 1)[1]
    sides = {str(k): v for k, v in (sides or {}).items()}

    def side(num, nm, kt):
        if num in sides:                        # "L" or "L:<order>" (pins with an order come first, in that order)
            return sides[num].split(":")[0]
        up = nm.upper()
        if up in ("SH", "MP", "EP", "PAD") or (kt == "power_in" and (up.startswith("GND") or up == "VSS")):
            return "B"
        if kt == "power_in":
            return "T"
        if kt == "input":
            return "L"
        return "R"
    groups = {"L": [], "R": [], "T": [], "B": []}
    for num, nm, kt in pins:
        if kt not in KTYPES:
            raise SchError("%s pin %s: unknown type %r" % (lib_id, num, kt))
        groups[side(str(num), nm, kt)].append((str(num), nm, kt))
    for k in groups:     # one position per pin: stacked pins print their numbers on top of each other
        seen, lst = set(), []
        def okey(p):
            v = sides.get(p[0], "")
            return (int(v.split(":")[1]) if ":" in v else 1000, len(p[0]), p[0])
        for num, nm, kt in sorted(groups[k], key=okey):
            shown = nm
            if nm == num:                      # mechanical pin named like its number (MP, SH): print it once
                shown = "~"
            elif k in ("T", "B") and nm in seen:
                shown = "~"                    # a repeated top / bottom name (GND x n) is printed once
            seen.add(nm)
            lst.append([(num, shown, kt, nm)])
        groups[k] = lst
    nlr = max(len(groups["L"]), len(groups["R"]), 1)
    ntb = max(len(groups["T"]), len(groups["B"]), 1)
    lw = max([len(g[0][1]) for g in groups["L"]] or [0])
    rw = max([len(g[0][1]) for g in groups["R"]] or [0])
    w = max(10.16, (ntb + 1) * 2.54, math.ceil(((lw + rw) * CHAR_W * FONT + 5.08) / 2.54) * 2.54)
    w = math.ceil(w / 2.54) * 2.54
    # side pins start below the top pins' names and end above the bottom pins' names (no name overprints another)
    off_t = 2.54 * math.ceil((max([len(g[0][1]) for g in groups["T"] if g[0][1] != "~"] or [0]) * CHAR_W * FONT
                              + 1.5) / 2.54) if groups["T"] else 0.0
    off_b = 2.54 * math.ceil((max([len(g[0][1]) for g in groups["B"] if g[0][1] != "~"] or [0]) * CHAR_W * FONT
                              + 1.5) / 2.54) if groups["B"] else 0.0
    h = (nlr + 1) * 2.54 + off_t + off_b
    if groups["T"] or groups["B"]:          # room for the top / bottom pin names inside the body
        w, h = max(w, 15.24), max(h, 15.24)
    h = math.ceil(h / 2.54) * 2.54
    recs = []            # the rectangle layout: one record per pin (connection point, direction toward the body)
    for i, g in enumerate(groups["L"]):
        for num, nm, kt, _full in g:
            recs.append({"side": "L", "kt": kt, "x": -(w / 2 + 2.54), "y": snap(h / 2 - off_t - 2.54 * (i + 1)),
                         "ang": 0, "num": num, "nm": nm, "length": 2.54})
    for i, g in enumerate(groups["R"]):
        for num, nm, kt, _full in g:
            recs.append({"side": "R", "kt": kt, "x": w / 2 + 2.54, "y": snap(h / 2 - off_t - 2.54 * (i + 1)),
                         "ang": 180, "num": num, "nm": nm, "length": 2.54})
    for k, y, ang in (("T", h / 2 + 2.54, 270), ("B", -(h / 2 + 2.54), 90)):
        m = len(groups[k])
        for i, g in enumerate(groups[k]):
            x = snap(-(m - 1) * 1.27 + 2.54 * i)
            for num, nm, kt, _full in g:
                recs.append({"side": k, "kt": kt, "x": x, "y": y, "ang": ang, "num": num, "nm": nm, "length": 2.54})
    art, pin_names, changes = [], "(pin_names (offset 1.016))", []
    if graphic is not None:
        art, pin_names, changes = _placeholder_graphic(lib_id, graphic[0], graphic[1], recs, w, h)
        description = "%s; %s" % (description, changes[0]) if description else changes[0]
    pl = ['(pin %s line (at %s %s %s) (length %s) (name %s (effects (font (size 1.27 1.27)))) '
          '(number %s (effects (font (size 1.27 1.27)))))'
          % (r["kt"], _f(r["x"]), _f(r["y"]), _f(r["ang"]), _f(r["length"]), _q(r["nm"]), _q(r["num"])) for r in recs]
    top = h / 2 + (2.54 if groups["T"] else 0)
    bot = -h / 2 - (2.54 if groups["B"] else 0)
    body = '(rectangle (start %s %s) (end %s %s) (stroke (width 0.254) (type default)) (fill (type background)))' % (
        _f(-w / 2), _f(h / 2), _f(w / 2), _f(-h / 2))
    raw = "\n".join([
        "(symbol %s" % _q(lib_id),
        pin_names, "(exclude_from_sim no)", "(in_bom yes)", "(on_board yes)",
        '(property "Reference" %s (at 0 %s 0) (effects (font (size 1.27 1.27))))' % (_q(ref_prefix), _f(top + 1.27)),
        '(property "Value" %s (at 0 %s 0) (effects (font (size 1.27 1.27))))' % (_q(name), _f(bot - 1.27)),
        '(property "Footprint" "" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))',
        '(property "Datasheet" "" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))',
        '(property "Description" %s (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))' % _q(description),
        ('(symbol %s %s)' % (_q(name + "_0_1"), body)) if not art else
        "(symbol %s\n%s\n)" % (_q(name + "_0_1"), "\n".join([body] + art)),
        "(symbol %s\n%s\n)" % (_q(name + "_1_1"), "\n".join(pl)),
        "(embedded_fonts no)", ")"])
    return (raw, changes) if with_changes else raw


# build(placeholders={lib_id: spec}): the keys a spec may carry (an unknown key, e.g. a mistyped graphic_from, fails)
PLACEHOLDER_KEYS = frozenset({"pins", "ref_prefix", "sides", "description", "reason", "graphic_from"})
# placeholder graphic hook (graphic_from): the stock drawing is copied into the placeholder outline
GRAPHIC_KINDS = ("polyline", "circle", "arc", "bezier")      # copied (coordinates transformed)
GRAPHIC_SKIPPED = ("rectangle", "text", "text_box")          # not copied: the placeholder outline is the body
GRAPHIC_MARGIN = 0.635                                       # drawing + leads stay this far inside the outline
_ANGLE_SIDE = {0: "L", 180: "R", 90: "B", 270: "T"}           # pin angle (toward the body) -> side of the body
_NUM = r"(-?\d+(?:\.\d+)?)"
_PT_RE = re.compile(r"\((xy|start|mid|end|center)\s+%s\s+%s\)" % (_NUM, _NUM))


def _one_line(s):
    return re.sub(r"\(\s+", "(", re.sub(r"\s+\)", ")", re.sub(r"\s+", " ", s.strip())))


def _stock_items(src_id, raw):
    """Flattened stock symbol text -> (graphics [(kind, text)], pins {num: (x, y, angle, length)},
    skipped {kind: n}, pin_names block or None). Body style 2 (De Morgan) is ignored; more than one unit fails."""
    base = src_id.split(":", 1)[1]
    prims, pins, skipped, pin_names = [], {}, collections.Counter(), None
    for a, b in _children(raw):
        blk = raw[a:b]
        if blk.startswith("(pin_names"):
            pin_names = _one_line(blk)
            continue
        m = re.match(r'\(symbol\s+"((?:[^"\\]|\\.)*)"', blk)
        if not m:
            continue
        um = re.fullmatch(re.escape(base) + r"_(\d+)_(\d+)", m.group(1))
        if not um:
            raise SchError("%s: unit %r does not carry the symbol name prefix" % (src_id, m.group(1)))
        unit, style = int(um.group(1)), int(um.group(2))
        if style == 2:
            continue
        if unit > 1:
            raise SchError("%s has unit %d: a multi-unit stock symbol cannot draw a placeholder" % (src_id, unit))
        for c, d in _children(blk):
            item = blk[c:d]
            kind = re.match(r"\(\s*([A-Za-z_]+)", item).group(1)
            if kind == "pin":
                num = re.search(r'\(number\s+"((?:[^"\\]|\\.)*)"', item).group(1)
                at = re.search(r"\(at\s+%s\s+%s(?:\s+%s)?\)" % (_NUM, _NUM, _NUM), item)
                ln = re.search(r"\(length\s+%s\)" % _NUM, item)
                ang = int(round(float(at.group(3) or 0))) % 360
                if ang not in _ANGLE_SIDE:
                    raise SchError("%s pin %s: angle %s is not orthogonal" % (src_id, num, ang))
                if num in pins:
                    raise SchError("%s: pin number %s appears twice (stacked pins cannot be mapped)" % (src_id, num))
                pins[num] = (float(at.group(1)), float(at.group(2)), ang, float(ln.group(1)) if ln else 0.0)
            elif kind in GRAPHIC_KINDS:
                if kind == "arc" and "(mid" not in item:
                    raise SchError("%s: arc without a mid point (pre-KiCad-7 form) is not supported" % src_id)
                prims.append((kind, item))
            elif kind in GRAPHIC_SKIPPED:
                skipped[kind] += 1
            else:
                raise SchError("%s: unknown symbol drawing item %r" % (src_id, kind))
    return prims, pins, dict(skipped), pin_names


def _seg_hits(a, b, m=0.3):
    """two orthogonal / short segments ((x1, y1), (x2, y2)) come closer than m (touching counts)."""
    ba = (min(a[0][0], a[1][0]) - m, min(a[0][1], a[1][1]) - m, max(a[0][0], a[1][0]) + m, max(a[0][1], a[1][1]) + m)
    bb = (min(b[0][0], b[1][0]), min(b[0][1], b[1][1]), max(b[0][0], b[1][0]), max(b[0][1], b[1][1]))
    return ba[0] <= bb[2] and bb[0] <= ba[2] and ba[1] <= bb[3] and bb[1] <= ba[3]


def _placeholder_graphic(lib_id, src_id, raw, recs, w, h):
    """Draw the stock symbol `src_id` (flattened text `raw`) inside the placeholder outline w x h (centred on 0).

    The placeholder keeps its rectangle and its pins UNCHANGED (connection point, side, 2.54 mm length, number,
    name, electrical type), so the body box, the pin boxes and the sheet routing are those of the plain placeholder.
    Stock pins map to placeholder pins BY NUMBER; every stock pin must exist on the placeholder, on the same side.
    The stock drawing (polylines, circles, arcs, beziers; stock rectangles / texts are not copied) may be flipped
    (left-right / top-bottom) and is shifted in 1.27 mm steps; the chosen placement lines up the most mapped pins
    with their stock contact rows (ties: not flipped, then closest to the centred drawing) while the drawing and the
    stock pin lines stay GRAPHIC_MARGIN inside the outline and no two leads touch. Each mapped pin gets a drawn lead
    (polyline) from its end on the outline to the stock pin's inner end: straight when the rows line up, else with a
    jog at the stock pin's connection column (kept off the drawing). Pins the stock symbol lacks (MP, SH,...) keep
    no lead. Pin names are hidden (the drawing replaces them; they stay in the library and the netlist), pin numbers
    stay visible. No placement -> SchError (never a silent plain rectangle).
    Returns (drawing items, pin_names block, changes)."""
    prims, spins, skipped, _stock_names = _stock_items(src_id, raw)
    by_num = {r["num"]: r for r in recs}
    extra = sorted(set(spins) - set(by_num), key=lambda n: (len(n), n))
    if extra:
        raise SchError("placeholder %s: graphic_from %s has pins %s the placeholder does not have (pins: %s)"
                       % (lib_id, src_id, extra, sorted(by_num)))
    if not spins:
        raise SchError("placeholder %s: graphic_from %s has no pins to map" % (lib_id, src_id))
    if not prims:
        raise SchError("placeholder %s: graphic_from %s has no drawing items to copy" % (lib_id, src_id))
    hw, hh = w / 2 - GRAPHIC_MARGIN, h / 2 - GRAPHIC_MARGIN

    def inside(p):
        return abs(p[0]) <= hw + 1e-6 and abs(p[1]) <= hh + 1e-6

    def prim_pts(item, fx, fy, dx, dy):
        pts = []
        for m in _PT_RE.finditer(item):
            pts.append(((-1 if fx else 1) * float(m.group(2)) + dx, (-1 if fy else 1) * float(m.group(3)) + dy))
        if item.startswith("(circle"):
            r = float(re.search(r"\(radius\s+%s\)" % _NUM, item).group(1))
            c = pts[0]
            pts = [(c[0] - r, c[1] - r), (c[0] + r, c[1] + r)]
        return pts

    fixed = [((r["x"], r["y"]), (r["x"] + 2.54 * round(math.cos(math.radians(r["ang"]))),
                                 r["y"] + 2.54 * round(math.sin(math.radians(r["ang"])))))
             for r in recs if r["num"] not in spins]                # unmapped pins keep the rectangle pin
    cands, why = [], []
    for fx in (False, True):
        for fy in (False, True):
            sp = {}
            for num, (x, y, ang, ln) in spins.items():
                a = (180 - ang) % 360 if fx else ang
                a = (360 - a) % 360 if fy else a
                cx, cy = (-x if fx else x), (-y if fy else y)
                sp[num] = (cx, cy, cx + ln * round(math.cos(math.radians(a))),
                           cy + ln * round(math.sin(math.radians(a))), _ANGLE_SIDE[a])
            bad = ["%s (%s, placeholder %s)" % (n, sp[n][4], by_num[n]["side"]) for n in sorted(sp)
                   if sp[n][4] != by_num[n]["side"]]
            tag = {(0, 0): "as drawn", (1, 0): "flipped left-right", (0, 1): "flipped top-bottom",
                   (1, 1): "turned 180 deg"}[(fx, fy)]
            if bad:
                why.append("%s: pin sides differ %s" % (tag, ", ".join(bad)))
                continue
            g0 = [p for _k, it in prims for p in prim_pts(it, fx, fy, 0, 0)]
            gb0 = box_of(g0)
            dx0, dy0 = snap(-(gb0[0] + gb0[2]) / 2), snap(-(gb0[1] + gb0[3]) / 2)
            dys = {snap(by_num[n]["y"] - sp[n][1]) for n in sp if sp[n][4] in "LR"} | {dy0}
            dxs = {snap(by_num[n]["x"] - sp[n][0]) for n in sp if sp[n][4] in "TB"} | {dx0}
            for dx in sorted(dxs):
                for dy in sorted(dys):
                    gb = (gb0[0] + dx, gb0[1] + dy, gb0[2] + dx, gb0[3] + dy)
                    if not (inside(gb[:2]) and inside(gb[2:])):
                        why.append("%s shift (%s, %s): drawing %s exceeds the outline inset %s x %s"
                                   % (tag, _f(dx), _f(dy), tuple(_f(v) for v in gb), _f(2 * hw), _f(2 * hh)))
                        continue
                    plan, segs, problems = {}, {}, []
                    for n, (cx, cy, ix, iy, sd) in sp.items():
                        r = by_num[n]
                        c, i = (cx + dx, cy + dy), (ix + dx, iy + dy)
                        if not (inside(c) and inside(i)):
                            problems.append("stock pin %s lies outside the outline inset" % n)
                            continue
                        lr = sd in "LR"
                        e = (r["x"] + 2.54 * round(math.cos(math.radians(r["ang"]))),    # pin end on the outline
                             r["y"] + 2.54 * round(math.sin(math.radians(r["ang"]))))
                        pts = [(r["x"], r["y"]), e]
                        if (abs(r["y"] - c[1]) if lr else abs(r["x"] - c[0])) < 1e-6:
                            plan[n] = [e, i]                      # lined up: one straight lead to the contact
                            segs[n] = [(pts[0], e), (e, i)]
                            continue
                        corner = (c[0], e[1]) if lr else (e[0], c[1])
                        plan[n] = [e, corner, c, i]              # jog at the stock pin's connection column / row
                        segs[n] = [(pts[0], e), (e, corner), (corner, c), (c, i)]
                        for s in segs[n][1:3]:                   # the lead's jog stays off the stock drawing
                            if _seg_hits(s, ((gb[0], gb[1]), (gb[2], gb[3])), m=0.25):
                                problems.append("pin %s lead crosses the drawing" % n)
                    keys = sorted(segs)
                    for ai, na in enumerate(keys):
                        for nb in keys[ai + 1:]:
                            if any(_seg_hits(s, t) for s in segs[na] for t in segs[nb]):
                                problems.append("pins %s and %s touch" % (na, nb))
                        if any(_seg_hits(s, t) for s in segs[na] for t in fixed):
                            problems.append("pin %s touches an unmapped pin" % na)
                    if problems:
                        why.append("%s shift (%s, %s): %s" % (tag, _f(dx), _f(dy), "; ".join(sorted(set(problems)))))
                        continue
                    aligned = sum(1 for v in plan.values() if len(v) == 2)
                    cands.append(((-aligned, fx + 2 * fy, abs(dx - dx0) + abs(dy - dy0), dy, dx),
                                  (fx, fy, dx, dy, plan, tag, aligned)))
    if not cands:
        raise SchError("placeholder %s: the %s drawing does not fit the placeholder outline %s x %s mm with its pin "
                       "positions kept: %s" % (lib_id, src_id, _f(w), _f(h), " | ".join(why)))
    fx, fy, dx, dy, plan, tag, aligned = min(cands, key=lambda c: c[0])[1]

    def move(m):
        x, y = float(m.group(2)), float(m.group(3))
        return "(%s %s %s)" % (m.group(1), _f((-x if fx else x) + dx), _f((-y if fy else y) + dy))
    art = [_one_line(_PT_RE.sub(move, it)) for _k, it in prims]
    order = sorted(plan, key=lambda n: (len(n), n))
    for n in order:
        art.append("(polyline (pts %s) (stroke (width 0) (type default)) (fill (type none)))"
                   % " ".join("(xy %s %s)" % (_f(p[0]), _f(p[1])) for p in plan[n]))
    straight = [n for n in order if len(plan[n]) == 2]
    jogged = [n for n in order if len(plan[n]) > 2]
    detail = ["%d drawing items" % len(prims), "drawing %s, shifted (%s, %s) mm" % (tag, _f(dx), _f(dy))]
    if straight:
        detail.append("straight leads to the contacts of pins %s" % ", ".join(straight))
    if jogged:
        detail.append("jogged leads for pins %s (the stock contact row differs from the placeholder row)"
                      % ", ".join(jogged))
    detail.append("all pins at the placeholder positions")
    if skipped:
        detail.append("stock %s not copied" % ", ".join("%s x%d" % kv for kv in sorted(skipped.items())))
    detail.append("pin names hidden (kept in the library and the netlist)")
    stock_hides_numbers = bool(re.search(r"\(pin_numbers[^()]*\(hide(\s+yes)?\s*\)", raw))
    if stock_hides_numbers:
        detail.append("pin numbers shown (the stock symbol hides them)")
    return art, "(pin_names (offset 1.016) (hide yes))", ["graphic from %s (%s)" % (src_id, "; ".join(detail))]


# =========================================================================================== geometry

def _xr(rot, x, y):
    return _sw()._xr(rot, x, y)


def box_of(pts):
    return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))


def grow(b, m):
    return (b[0] - m, b[1] - m, b[2] + m, b[3] + m)


def overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def text_w(s, size=FONT):
    return len(str(s)) * size * CHAR_W + 0.3


def text_box(x, y, s, size=FONT, just="left", vcenter=True):
    w = text_w(s, size)
    x0 = {"left": x, "right": x - w, "center": x - w / 2}[just]
    return (x0, y - size * 0.65, x0 + w, y + size * 0.65) if vcenter else (x0, y - size * 1.25, x0 + w, y + 0.2)


class Inst:
    """A placed symbol unit (part, power symbol or PWR_FLAG)."""

    def __init__(self, model, ref, unit, pos, rot, part=None, value=None, key=None, mirror=False):
        sw = _sw()
        mirror = {True: "y", False: None}.get(mirror, mirror)
        if mirror not in (None, "x", "y"):
            raise SchError("%s: mirror must be None, 'x' or 'y'" % (key or ref))
        if mirror and rot % 360:
            raise SchError("%s: mirror is supported with rotation 0 only" % (key or ref))
        self.model, self.ref, self.unit, self.rot, self.part = model, ref, unit, rot, part
        self.mirror = mirror
        self.pos = (snap(pos[0]), snap(pos[1]))
        self.value = value if value is not None else (part.value if part else "")
        self.key = key or ref
        self.fields = []          # (name, value, x, y, just, hidden, size)
        self.pins = []            # dicts: num, name, type, pt, out, inner, hidden
        for p in model.pins:
            if p.unit not in (0, unit):
                continue
            rec = p.rec()
            if self.mirror == "y":
                rec = (rec[0], rec[1], -rec[2], rec[3], (180 - rec[4]) % 360, rec[5])
            elif self.mirror == "x":
                rec = (rec[0], rec[1], rec[2], -rec[3], (360 - rec[4]) % 360, rec[5])
            pt, out, inner = sw.lib_pin_geo(self.pos, rot, rec)
            self.pins.append({"num": p.num, "name": p.name, "type": p.ktype, "pt": (snap(pt[0]), snap(pt[1])),
                              "out": (round(out[0]), round(out[1])), "inner": inner, "hidden": p.hidden})
            if abs(pt[0] - snap(pt[0])) > 1e-3 or abs(pt[1] - snap(pt[1])) > 1e-3:
                raise SchError("%s pin %s lands off the 1.27 mm grid at %s" % (self.key, p.num, pt))
        bb = model.bbox.get(unit)
        if bb is None:
            self.body = (self.pos[0] - 1, self.pos[1] - 1, self.pos[0] + 1, self.pos[1] + 1)
        else:
            xs = (-bb[2], -bb[0]) if self.mirror == "y" else (bb[0], bb[2])
            ys = (-bb[3], -bb[1]) if self.mirror == "x" else (bb[1], bb[3])
            c = [_xr(rot, x, y) for x in xs for y in ys]
            self.body = (self.pos[0] + min(p[0] for p in c), self.pos[1] + min(p[1] for p in c),
                         self.pos[0] + max(p[0] for p in c), self.pos[1] + max(p[1] for p in c))

    def corr(self, p):
        """corridor id of a pin: stacked pins (same point) share the first pin's id."""
        for q in self.pins:
            if q["pt"] == p["pt"]:
                return "corr:%s:%s" % (self.key, q["num"])

    def pin(self, num):
        for p in self.pins:
            if p["num"] == str(num):
                return p
        raise SchError("%s has no pin %s" % (self.key, num))

    def extent(self):
        pts = [(self.body[0], self.body[1]), (self.body[2], self.body[3])] + [p["pt"] for p in self.pins]
        return box_of(pts)

    def pin_boxes(self):
        out = []
        for p in self.pins:
            (x1, y1), (x2, y2) = p["pt"], p["inner"]
            out.append((min(x1, x2) - 0.3, min(y1, y2) - 0.3, max(x1, x2) + 0.3, max(y1, y2) + 0.3))
        return out


def _rot_for(nat, d):
    """KiCad rotation that turns a symbol whose natural direction is `nat` into direction `d`."""
    for r in (0, 90, 180, 270):
        v = _xr(r, nat[0], -nat[1])
        if (round(v[0]), round(v[1])) == tuple(d):
            return r
    raise SchError("no rotation maps %s to %s" % (nat, d))


# =========================================================================================== router

DIRS = ((1, 0), (0, 1), (-1, 0), (0, -1))


class Router:
    """A* on the 1.27 mm grid. Cells: blocked (bodies, text, labels, glyphs, pin lines), nodes (pins,
    wire ends, label anchors: one net each), horizontal / vertical wire passes (one net each)."""

    def __init__(self, bounds):
        self.x0, self.y0 = int(math.floor(bounds[0] / GRID)) - 8, int(math.floor(bounds[1] / GRID)) - 8
        self.x1, self.y1 = int(math.ceil(bounds[2] / GRID)) + 8, int(math.ceil(bounds[3] / GRID)) + 8
        self.blocked = set()
        self.node = {}
        self.hw = {}
        self.vw = {}
        self.segs = collections.defaultdict(list)     # net -> [(a, b)] in grid units
        self.pin_out = {}                             # cell -> outward dir (pins)
        self.resv = {}                                # cell -> net: the 2 grid steps in front of a pin
        # collinear keep-out: cells beyond the end of a horizontal (vertical) run or text, owner nets; another
        # net's horizontal (vertical) run through them would read as a continuation of that run
        self.hzone = collections.defaultdict(set)
        self.vzone = collections.defaultdict(set)

    def add_zone(self, owner, a, b, horiz):
        """keep-out of ZONE cells beyond both ends of the straight run a..b (grid cells) for other owners."""
        if horiz:
            x0, x1 = sorted((a[0], b[0]))
            for k in range(1, ZONE + 1):
                self.hzone[(x0 - k, a[1])].add(owner)
                self.hzone[(x1 + k, a[1])].add(owner)
        else:
            y0, y1 = sorted((a[1], b[1]))
            for k in range(1, ZONE + 1):
                self.vzone[(a[0], y0 - k)].add(owner)
                self.vzone[(a[0], y1 + k)].add(owner)

    def add_text_zone(self, owner, box, horiz=True):
        """keep-out beyond both ends of a text box on the grid rows (columns) it covers."""
        if horiz:
            for iy in range(int(math.ceil(box[1] / GRID - 1e-6)), int(math.floor(box[3] / GRID + 1e-6)) + 1):
                self.add_zone(owner, (int(math.floor(box[0] / GRID + 1e-6)), iy),
                              (int(math.ceil(box[2] / GRID - 1e-6)), iy), True)
        else:
            for ix in range(int(math.ceil(box[0] / GRID - 1e-6)), int(math.floor(box[2] / GRID + 1e-6)) + 1):
                self.add_zone(owner, (ix, int(math.floor(box[1] / GRID + 1e-6))),
                              (ix, int(math.ceil(box[3] / GRID - 1e-6))), False)

    def zoned(self, c, net, horiz):
        z = (self.hzone if horiz else self.vzone).get(c)
        return bool(z) and bool(z - {net, "#tmp:" + net})

    @staticmethod
    def g(p):
        return (int(round(p[0] / GRID)), int(round(p[1] / GRID)))

    def block_box(self, b):
        """block every grid point that lies inside box b (inclusive)."""
        for ix in range(int(math.ceil(b[0] / GRID - 1e-6)), int(math.floor(b[2] / GRID + 1e-6)) + 1):
            for iy in range(int(math.ceil(b[1] / GRID - 1e-6)), int(math.floor(b[3] / GRID + 1e-6)) + 1):
                self.blocked.add((ix, iy))

    def add_node(self, p, net, out=None):
        c = self.g(p)
        old = self.node.get(c)
        if old is not None and old != net:
            raise SchError("two nets on one point %s: %s / %s" % (p, old, net))
        self.node[c] = net
        if out is not None:
            self.pin_out[c] = out

    def add_seg(self, net, a, b):
        ga, gb = self.g(a), self.g(b)
        if ga == gb:
            return
        if ga[0] != gb[0] and ga[1] != gb[1]:
            raise SchError("diagonal wire %s-%s" % (a, b))
        cells = self._cells(ga, gb)
        horiz = ga[1] == gb[1]
        for c in cells:
            if self.node.get(c) not in (None, net):
                raise SchError("wire of %s runs over a %s node at %s" % (net, self.node[c], c))
            layer = self.hw if horiz else self.vw
            if layer.get(c) not in (None, net):
                raise SchError("wire of %s overlaps %s at %s" % (net, layer[c], c))
            layer[c] = net
        self.node[ga] = net
        self.node[gb] = net
        self.segs[net].append((ga, gb))
        self.add_zone(net, ga, gb, horiz)

    @staticmethod
    def _cells(a, b):
        if a[0] == b[0]:
            s = 1 if b[1] >= a[1] else -1
            return [(a[0], y) for y in range(a[1], b[1] + s, s)]
        s = 1 if b[0] >= a[0] else -1
        return [(x, a[1]) for x in range(a[0], b[0] + s, s)]

    def net_cells(self, net):
        cells = {c for c, n in self.node.items() if n == net}
        for a, b in self.segs[net]:
            cells.update(self._cells(a, b))
        return cells

    def route(self, net, start, start_out, max_exp=400000, goals=None):
        """Path from pin cell `start` (leaving along start_out) to any cell of `goals` (default: every
        cell of `net`). None if none."""
        goals = set(goals) if goals is not None else self.net_cells(net)
        goals.discard(start)
        if not goals:
            return None
        gx0, gy0 = min(c[0] for c in goals), min(c[1] for c in goals)
        gx1, gy1 = max(c[0] for c in goals), max(c[1] for c in goals)

        def h(c):
            dx = gx0 - c[0] if c[0] < gx0 else (c[0] - gx1 if c[0] > gx1 else 0)
            dy = gy0 - c[1] if c[1] < gy0 else (c[1] - gy1 if c[1] > gy1 else 0)
            return dx + dy
        d0 = DIRS.index(tuple(start_out))
        openq = [(h(start), 0.0, start, d0, False)]
        best = {(start, d0): 0.0}
        parent = {}
        n = 0
        while openq:
            f, cost, c, d, crossing = heapq.heappop(openq)
            if best.get((c, d), 1e18) < cost:
                continue
            n += 1
            if n > max_exp:
                return None
            for nd in (d, (d + 1) % 4, (d + 3) % 4):
                if nd != d and (c == start or crossing):
                    continue                             # no turn at the pin itself or on a crossing
                v = DIRS[nd]
                nc = (c[0] + v[0], c[1] + v[1])
                if not (self.x0 <= nc[0] <= self.x1 and self.y0 <= nc[1] <= self.y1):
                    continue
                step = 1.0 + (6.0 if nd != d else 0.0)
                if nd != d and abs(c[0] - start[0]) + abs(c[1] - start[1]) < 2:
                    step += 4.0                          # leave a pin with at least 2.54 mm of straight wire
                horiz = v[1] == 0
                own = nc in goals
                if own:
                    if nc in self.pin_out:              # our pin: arrive straight against its outward direction
                        o = self.pin_out[nc]
                        if (-v[0], -v[1]) != (o[0], o[1]):
                            continue
                    lay_same = self.hw if horiz else self.vw
                    if lay_same.get(nc) == net and self.node.get(nc) != net:
                        continue                         # collinear into our own wire interior
                    tot = cost + step
                    parent[(nc, nd)] = (c, d)
                    return self._path(parent, (nc, nd), start)
                if nc in self.blocked:
                    continue
                if self.node.get(nc) not in (None, net) or self.resv.get(nc, net) != net:
                    continue
                same = self.hw if horiz else self.vw
                other = self.vw if horiz else self.hw
                if same.get(nc) not in (None, net):
                    continue
                cross = other.get(nc) not in (None, net)
                if cross:
                    step += CROSS_PEN
                if self.zoned(nc, net, horiz) or (c != start and self.zoned(c, net, horiz)):
                    step += ZONE_PEN                     # would continue another net's run / text on its row
                for w in DIRS:                           # keep a grid step away from foreign things
                    q = (nc[0] + w[0], nc[1] + w[1])
                    if q in self.blocked or self.node.get(q) not in (None, net) or \
                            self.hw.get(q) not in (None, net) or self.vw.get(q) not in (None, net):
                        step += 1.5
                tot = cost + step
                if tot < best.get((nc, nd), 1e18):
                    best[(nc, nd)] = tot
                    parent[(nc, nd)] = (c, d)
                    heapq.heappush(openq, (tot + h(nc), tot, nc, nd, cross))
        return None

    @staticmethod
    def _path(parent, st, start):
        cells = [st[0]]
        while st in parent:
            st = parent[st]
            cells.append(st[0])
        cells.reverse()
        if cells[0] != start:
            raise SchError("router path does not start at the pin")
        pts = [cells[0]]
        for i in range(1, len(cells) - 1):
            a, b, c = cells[i - 1], cells[i], cells[i + 1]
            if (b[0] - a[0], b[1] - a[1]) != (c[0] - b[0], c[1] - b[1]):
                pts.append(b)
        pts.append(cells[-1])
        return pts

    def split_at(self, net, cell):
        """If `cell` is inside a segment of `net`, split that segment there. True if split."""
        for i, (a, b) in enumerate(self.segs[net]):
            if cell in (a, b):
                continue
            if cell in self._cells(a, b):
                self.segs[net][i:i + 1] = [(a, cell), (cell, b)]
                return True
        return False




# =========================================================================================== sheet builder

def _add(p, d, L):
    return (snap(p[0] + d[0] * L), snap(p[1] + d[1] * L))


def _lay_flags(lay):
    """layout tuple (x, y, rot[, "flags"]): space-separated flags: M / MY = mirror y (left <-> right),
    MX = mirror x (top <-> bottom), FL / FR / FT / FB = put the reference/value/SUPPLIER_PN text left / right / above
    / below the body (2-pin parts)."""
    return set((lay[3] if len(lay) > 3 else "").split())


def _lay_mirror(lay):
    f = _lay_flags(lay)
    return "x" if "MX" in f else ("y" if f & {"M", "MY"} else None)


def _seg_box(a, b, skip_start=False, m=0.35):
    """box around a wire segment; skip_start leaves the first 1.0 mm (the pin it starts on) out."""
    if skip_start and a != b:
        d = ((b[0] > a[0]) - (b[0] < a[0]), (b[1] > a[1]) - (b[1] < a[1]))
        a = (a[0] + d[0] * 1.0, a[1] + d[1] * 1.0)
    return grow(box_of([a, b]), m)


def _nat_dir(model):
    """power symbol: direction from its pin to its glyph (screen, y down)."""
    bb = model.bbox.get(1) or model.bbox.get(0)
    cy = (bb[1] + bb[3]) / 2
    return (0, 1) if cy < 0 else (0, -1)


def _is_ground(net):
    return str(net).upper() in ("GND", "GNDA", "GNDD", "VSS", "0V", "AGND", "PGND")


def _mirror_just(just, rot, mirror=False):
    """KiCad mirrors the horizontal justification of fields on symbols rotated 90 or 180 degrees
    (checked on 9.0.8 renders) and on mirrored ones; store the mirrored value so the text lands where
    it was placed."""
    if ((rot % 360 in (90, 180)) != (mirror == "y")) and just in ("left", "right"):
        return "right" if just == "left" else "left"
    return just


class Ob:
    __slots__ = ("box", "kind", "owner")

    def __init__(self, box, kind, owner):
        self.box, self.kind, self.owner = box, kind, owner


class _SheetBuild:
    """Places and wires one sub-sheet (sheet-local coordinates, translated at emission)."""
    ROW_W = 330.0            # automatic anchor rows wrap at this width (fits A3 with margins)
    LONG = 120.0             # a wire longer than this (mm) is not drawn: both ends get the net's label instead

    def __init__(self, dz, plan, index):
        self.dz, self.plan, self.index, self.name = dz, plan, index, plan.name
        self.obs = []
        self.insts = []          # part units
        self.psyms = []          # power symbols and PWR_FLAGs (attribute.net)
        self.stubs = []          # (net, a, b) wires fixed at placement (label stubs, power stubs)
        self.nodes = []          # (pt, net, out, owner, corridor owner) signal-net connection points
        self.ncs = []
        self.labels = []         # dict(kind, net, pt, dir, shape)
        self.fallback_labels = []
        self.notes = list(plan.notes)
        self.label_of = {}

    # ------------------------------------------------------------ obstacles
    def free(self, b, ignore=()):
        for o in self.obs:
            if o.owner in ignore:
                continue
            if overlap(b, o.box):
                return False
        return True

    def occupy(self, b, kind, owner):
        self.obs.append(Ob(b, kind, owner))

    def content_box(self, kinds=None):
        bs = [o.box for o in self.obs if kinds is None or o.kind in kinds]
        if not bs:
            return (0.0, 0.0, 0.0, 0.0)
        return box_of([(b[0], b[1]) for b in bs] + [(b[2], b[3]) for b in bs])

    def net_kind(self, net):
        if net is None:
            return "nc"
        return "power" if net in self.dz.power else "signal"

    # ------------------------------------------------------------ parts
    def collect(self):
        dz = self.dz
        self.anchors, self.sats = [], []
        for ref in self.plan.refs:
            part = dz.parts[ref]
            model = dz.lib.model(dz.lib_id_of[ref])
            lib_nums = {p.num for p in model.pins}
            extra = sorted(set(part.pins) - lib_nums)
            if extra:
                raise SchError("%s: source pins %s are not in symbol %s" % (ref, extra, model.lib_id))
            need = {p.num for p in model.pins if not p.hidden and p.ktype != "no_connect"}
            missing = sorted(need - set(part.pins))
            if missing:
                raise SchError("%s: symbol pins %s are neither connected nor NC in the source" % (ref, missing))
            pts = {(p.x, p.y) for p in model.pins}
            is_sat = len(model.units) == 1 and len(pts) <= 2 and not re.match(r"(U|J|Q|SW|D)\d", ref)
            for u in model.units:
                key = ref if u == model.units[0] else "%s.%d" % (ref, u)
                rec = {"key": key, "ref": ref, "unit": u, "part": part, "model": model}
                (self.sats if is_sat else self.anchors).append(rec)

    def home_satellites(self):
        """role (decap / shunt / series / single) and home anchor pin of every 2-pin part."""
        for s in self.sats:
            nets = [s["part"].pins.get(p.num) for p in s["model"].pins]
            nets = [n for n in nets if n is not None]
            s["sig"] = [n for n in nets if self.net_kind(n) == "signal"]
            s["pw"] = [n for n in nets if self.net_kind(n) == "power"]
        apins = collections.defaultdict(list)
        for a in self.anchors:
            lay = self.plan.layout.get(a["key"])
            tmp = Inst(a["model"], a["ref"], a["unit"], (0, 0), lay[2] if lay else 0, a["part"], key=a["key"],
                       mirror=_lay_mirror(lay) if lay else self.face_left(a))
            for p in tmp.pins:
                net = a["part"].pins.get(p["num"])
                if net is not None:
                    apins[net].append((a["key"], p["num"], p["out"]))
        self.apins = apins
        for s in self.sats:
            s["role"] = ("decap" if not s["sig"] else "shunt" if len(s["sig"]) == 1 and s["pw"] else
                         "series" if len(s["sig"]) == 2 else "single")
            if s["role"] == "decap":
                sup = [n for n in s["pw"] if not _is_ground(n)] or s["pw"]
                cand = [n for n in sup if apins.get(n)]
            else:
                cand = [n for n in s["sig"] if apins.get(n)]
            s["home"] = None
            if cand:
                key, num, out = apins[cand[0]][0]
                s["home"] = (key, num, cand[0])
                s["home_side"] = out

    def face_left(self, a):
        """auto row: mirror an anchor whose signal pins all face right while every anchor it shares a
        signal net with comes earlier in the row (e.g. an output connector at the end of the chain)."""
        tmp = Inst(a["model"], a["ref"], a["unit"], (0, 0), 0, a["part"], key=a["key"])
        sig = [p for p in tmp.pins if self.net_kind(a["part"].pins.get(p["num"])) == "signal"]
        if not sig or any(p["out"] != (1, 0) for p in sig):
            return False
        idx = {b["key"]: i for i, b in enumerate(self.anchors)}
        nets = {a["part"].pins.get(p["num"]) for p in sig}
        partners = [idx[b["key"]] for b in self.anchors if b is not a and
                    nets & {n for n in b["part"].pins.values() if n is not None}]
        for s in self.sats:                      # anchors reached through a 2-pin part count too
            if nets & set(s["sig"]):
                for b in self.anchors:
                    if b is not a and set(s["sig"]) & {n for n in b["part"].pins.values() if n is not None}:
                        partners.append(idx[b["key"]])
        return bool(partners) and all(i < idx[a["key"]] for i in partners)

    def place_anchors(self):
        lay = self.plan.layout
        zones = collections.Counter()
        for s in self.sats:
            if s["home"]:
                zones[(s["home"][0], s["home_side"])] += 1
        auto = []
        for a in self.anchors:
            if a["key"] in lay:
                px, py, rot = lay[a["key"]][:3]
                mir = _lay_mirror(lay[a["key"]])
                a["inst"] = Inst(a["model"], a["ref"], a["unit"], (px, py), rot, a["part"], key=a["key"],
                                 mirror=mir)
                continue
            mir = self.face_left(a)
            tmp = Inst(a["model"], a["ref"], a["unit"], (0, 0), 0, a["part"], key=a["key"], mirror=mir)
            ext = tmp.extent()
            has_l = any(p["out"] == (-1, 0) for p in tmp.pins)
            has_r = any(p["out"] == (1, 0) for p in tmp.pins)
            left = 10.16 + (17.78 if has_l else 0) + 12.7 * math.ceil(zones[(a["key"], (-1, 0))] / 2)
            right = 10.16 + (17.78 if has_r else 0) + 12.7 * math.ceil(zones[(a["key"], (1, 0))] / 2)
            auto.append((a, mir, ext, left, right))
        # rows of at most ROW_W mm, left -> right in plan order; rows stack downwards
        x, y, row_h = 0.0, 0.0, 0.0
        for a, mir, ext, left, right in auto:
            w = left + (ext[2] - ext[0]) + right
            if x > 0 and x + w > self.ROW_W:
                y += row_h
                x, row_h = 0.0, 0.0
            x += left - ext[0]
            a["inst"] = Inst(a["model"], a["ref"], a["unit"], (snap(x, 2.54), snap(y - ext[1], 2.54)), 0, a["part"],
                             key=a["key"], mirror=mir)
            x = snap(x, 2.54) + ext[2] + right
            row_h = max(row_h, (ext[3] - ext[1]) + 55.88)
        for a in self.anchors:
            inst = a["inst"]
            self.insts.append(inst)
            self.occupy(grow(inst.body, 0.5), "body", inst.key)
            for b in inst.pin_boxes():
                self.occupy(b, "pin", inst.key)
            seen = set()
            for p in inst.pins:
                if p["hidden"] or p["pt"] in seen:
                    continue
                seen.add(p["pt"])
                e = _add(p["pt"], p["out"], 2.54)
                self.occupy(grow(box_of([p["pt"], e]), 0.5), "corr", inst.corr(p))

    def lanes_and_fields(self):
        """Soft lanes in front of every anchor signal pin (satellites that do not serve that pin pay a
        penalty for sitting in them), then the anchors' reference/value/SUPPLIER_PN text."""
        self.lanes = []
        for inst in self.insts:
            for p in inst.pins:
                net = inst.part.pins.get(p["num"])
                if p["hidden"] or net is None or self.net_kind(net) != "signal":
                    continue
                a, e = _add(p["pt"], p["out"], 1.27), _add(p["pt"], p["out"], 25.4)
                self.lanes.append((grow(box_of([a, e]), 0.9), inst.corr(p)))
        for s in self.sats:                    # reserve the layout table's 2-pin parts before any text goes down
            lay = self.plan.layout.get(s["key"])
            if lay is not None:
                ri = Inst(s["model"], s["ref"], s["unit"], lay[:2], lay[2], s["part"], key=s["key"],
                          mirror=_lay_mirror(lay))
                for b in [grow(ri.body, 1.0)] + ri.pin_boxes():
                    self.occupy(b, "resv", "resv:" + s["key"])
                for p in ri.pins:                   #... its power symbols (and, if a side is given, its text)
                    net = s["part"].pins.get(p["num"])
                    if net is not None and self.net_kind(net) == "power":
                        pl = self.power_plan(net, p["pt"], p["out"], "resv:" + s["key"], lens=(2.54,), side=False)
                        for b, k in (pl[2] if pl else []):
                            self.occupy(b, "resv", "resv:" + s["key"])
                want = [k for k in _lay_flags(lay) if k in ("FL", "FR", "FT", "FB")]
                if want:
                    lines = self.field_lines(ri)
                    hgt = sum(sz * 1.8 for _, _, sz in lines)
                    wid = max(text_w(v, sz) for _, v, sz in lines)
                    b = ri.body
                    cy, cx = (b[1] + b[3]) / 2, (b[0] + b[2]) / 2
                    fb = {"FR": (b[2] + 1.07, cy - hgt / 2, b[2] + 1.47 + wid, cy + hgt / 2),
                          "FL": (b[0] - 1.47 - wid, cy - hgt / 2, b[0] - 1.07, cy + hgt / 2),
                          "FT": (cx - wid / 2, b[1] - 1.47 - hgt, cx + wid / 2, b[1] - 1.07),
                          "FB": (cx - wid / 2, b[3] + 1.07, cx + wid / 2, b[3] + 1.47 + hgt)}[want[0]]
                    self.occupy(fb, "resv", "resv:" + s["key"])
        for inst in list(self.insts):
            self.anchor_fields(inst)

    def lane_penalty(self, boxes, own, weight=6.0):
        pen = 0.0
        for lb, owner in self.lanes:
            if owner == own:
                continue
            if any(overlap(b, lb) for b in boxes):
                pen += weight
        return pen

    def field_lines(self, inst):
        part = inst.part
        lines = [("Reference", inst.ref, FONT), ("Value", part.value, FONT)]
        for k in part.visible:
            if part.fields.get(k):
                lines.append((k, part.fields[k], 1.0))
        return lines

    def set_fields(self, inst, lines, x, y, just):
        inst.fields = []
        y += lines[0][2] * 0.7
        for name, val, size in lines:
            inst.fields.append((name, val, snap(x, 0.635), snap(y, 0.635), just, False, size))
            y += size * 1.8

    def anchor_fields(self, inst):
        lines = self.field_lines(inst)
        if "." in inst.key:
            lines = lines[:2]
        b = inst.extent()
        hgt = sum(s * 1.8 for _, _, s in lines)
        wid = max(text_w(v, s) for _, v, s in lines)
        bb = inst.body
        cands = [(b[0], b[1] - 1.9 - hgt, "left"), (b[2], b[1] - 1.9 - hgt, "right"),
                 (b[0], b[3] + 1.9, "left"), (b[2], b[3] + 1.9, "right"),
                 (bb[2] + 1.9, (bb[1] + bb[3] - hgt) / 2, "left"), (bb[0] - 1.9, (bb[1] + bb[3] - hgt) / 2, "right"),
                 (b[2] + 1.9, b[1], "left"), (b[0] - 1.9, b[1], "right")]
        for d in (5.08, 10.16, 15.24, 20.32):
            cands += [(b[0], b[1] - d - hgt, "left"), (b[0], b[3] + d, "left"), (b[2] + d, b[1], "left"),
                      (b[0] - d, b[1], "right"), (b[2] + d, b[3] - hgt, "left"), (b[0] - d, b[3] - hgt, "right")]
        lay = self.plan.layout.get(inst.key)            # layout flag FT / FB / FL / FR: that side first
        want = [k for k in sorted(_lay_flags(lay)) if k in ("FL", "FR", "FT", "FB")] if lay else []
        if want:
            pre = []
            for d in (1.9, 5.08, 10.16):
                pre += {"FT": [(b[0], b[1] - d - hgt, "left"), (b[2], b[1] - d - hgt, "right")],
                        "FB": [(b[0], b[3] + d, "left"), (b[2], b[3] + d, "right")],
                        "FL": [(b[0] - d, (bb[1] + bb[3] - hgt) / 2, "right"), (b[0] - d, b[1], "right")],
                        "FR": [(b[2] + d, (bb[1] + bb[3] - hgt) / 2, "left"), (b[2] + d, b[1], "left")]}[want[0]]
            cands = pre + cands
        exits = []                               # keep 7.62 mm in front of every own signal pin clear
        for p in inst.pins:
            net = inst.part.pins.get(p["num"])
            if not p["hidden"] and net is not None and self.net_kind(net) == "signal":
                exits.append(_seg_box(p["pt"], _add(p["pt"], p["out"], 7.62), True, 0.6))
        for x, y, just in cands:
            x0 = x if just == "left" else x - wid
            fb = (x0 - 0.3, y - 0.3, x0 + wid + 0.3, y + hgt + 0.3)
            if self.free(fb) and not any(overlap(fb, pb) for pb in inst.pin_boxes() + exits):
                self.set_fields(inst, lines, x, y, just)
                self.occupy(fb, "field", "f:" + inst.key)
                return
        raise SchError("%s: no free place for the reference/value/SUPPLIER_PN text" % inst.key)

    # ------------------------------------------------------------ power symbols
    def power_plan(self, net, pt, out, owner, lens=(2.54, 5.08, 7.62, 10.16, 12.7), side=True, ignore=(),
                   bend=True, turn=None, rise=2.54):
        """First collision-free (symbol, wire path, boxes) for a power symbol of `net` at pin `pt`. side / bend:
        allow the symbol turned along the pin / the stub bent so the symbol keeps its natural direction."""
        lib_id = self.dz.power[net]
        model = self.dz.lib.model(lib_id)
        nat = _nat_dir(model)
        o = tuple(out)
        cands = []
        if o == nat and turn is not None:           # layout override: out `rise`, then L to the given side
            a = _add(pt, o, rise)
            cands.append(([pt, a, _add(a, turn, lens[0])], _add(a, turn, lens[0]), 0))
        elif o == nat:
            for L in lens[:2]:
                cands.append(([pt, _add(pt, o, L)], _add(pt, o, L), 0))
            if len(lens) > 1:
                perp = ((1, 0), (-1, 0)) if o[0] == 0 else ((0, 1), (0, -1))
                for L in (2.54, 5.08, 7.62, 10.16):
                    for s in perp:
                        a = _add(pt, o, 2.54)
                        cands.append(([pt, a, _add(a, s, L)], _add(a, s, L), 0))
            for L in lens[2:]:
                cands.append(([pt, _add(pt, o, L)], _add(pt, o, L), 0))
        elif o == (-nat[0], -nat[1]):
            for L in lens:
                for s in ((1, 0), (-1, 0)) if bend else ():
                    a = _add(pt, o, 2.54)
                    b = _add(a, s, L)
                    cands.append(([pt, a, b, _add(b, nat, 2.54)], _add(b, nat, 2.54), 0))
                if side:
                    cands.append(([pt, _add(pt, o, L)], _add(pt, o, L), _rot_for(nat, o)))
        else:
            for L in lens:
                a = _add(pt, o, L)
                if bend:
                    cands.append(([pt, a, _add(a, nat, 2.54)], _add(a, nat, 2.54), 0))
                if side:
                    cands.append(([pt, a], a, _rot_for(nat, o)))
        ign = set(ignore) | {owner}
        for path, spt, rot in cands:
            inst = Inst(model, "#PWR", 1, spt, rot, value=net)
            vb = self._power_value(inst, net, rot, nat)
            gb = grow(inst.body, 0.3)
            wbs = [_seg_box(path[i], path[i + 1], i == 0) for i in range(len(path) - 1) if path[i] != path[i + 1]]
            if self.free(gb, ign) and self.free(vb, ign) and all(self.free(w, ign) for w in wbs):
                inst.net = net
                return (inst, path, [(gb, "pwsym"), (vb, "pwval")] + [(w, "stub") for w in wbs])
            if path is cands[0][0]:
                self.pp_why = sorted({o.owner for b in [gb, vb] + wbs for o in self.obs
                                      if o.owner not in ign and overlap(b, o.box)})
        return None

    def _power_value(self, inst, net, rot, nat):
        d = _xr(rot, nat[0], -nat[1])
        d = (round(d[0]), round(d[1]))
        g = inst.body
        if d == (0, -1):
            x, y, just = inst.pos[0], g[1] - 1.3, "center"
        elif d == (0, 1):
            x, y, just = inst.pos[0], g[3] + 1.3, "center"
        elif d == (1, 0):
            x, y, just = g[2] + 0.8, inst.pos[1], "left"
        else:
            x, y, just = g[0] - 0.8, inst.pos[1], "right"
        inst.fields = [("Reference", "#PWR", inst.pos[0], inst.pos[1], "center", True, FONT),
                       ("Value", net, snap(x, 0.635), snap(y, 0.635), just, False, FONT)]
        return grow(text_box(x, y, net, FONT, just), 0.25)

    def commit_power(self, plan, owner):
        inst, path, boxes = plan
        self.psyms.append(inst)
        for i in range(len(path) - 1):
            if path[i] != path[i + 1]:
                self.stubs.append((inst.net, path[i], path[i + 1]))
        for b, kind in boxes:
            self.occupy(b, kind, "pw:" + owner)

    def _join_power(self, inst, p, net, placed):
        """Bus a power pin into the stub of a neighbouring pin (same part, side and net, <= 7.62 mm apart):
        pin -> 2.54 out -> along the edge -> T into the neighbour's stub. True if done."""
        o = p["out"]
        near = sorted(placed.get((inst.key, net, o), []),       # nearest neighbour first: no overlapping stubs
                      key=lambda q: abs(q[0] - p["pt"][0]) + abs(q[1] - p["pt"][1]))
        for q in near:
            gap = abs(q[0] - p["pt"][0]) + abs(q[1] - p["pt"][1])
            if gap > 7.62:
                continue
            a, j = _add(p["pt"], o, 2.54), _add(q, o, 2.54)
            boxes = [_seg_box(p["pt"], a, True), _seg_box(a, j, False, 0.3)]
            ign = {inst.corr(p), "pw:corr:%s" % inst.key}
            ign |= {ob.owner for ob in self.obs if ob.owner.startswith("corr:%s:" % inst.key)
                    or ob.owner.startswith("pw:corr:%s:" % inst.key)}
            if not all(self.free(b, ign) for b in boxes):
                continue
            if not self._split_stub(net, j):
                continue
            self.stubs += [(net, p["pt"], a), (net, a, j)]
            for b in boxes:
                self.occupy(b, "stub", "pw:corr:%s:%s" % (inst.key, p["num"]))
            placed[(inst.key, net, o)].append(p["pt"])
            return True
        return False

    def _split_stub(self, net, pt):
        for i, (n, a, b) in enumerate(self.stubs):
            if n != net:
                continue
            if pt in (a, b):
                return True
            if (a[0] == b[0] == pt[0] and min(a[1], b[1]) < pt[1] < max(a[1], b[1])) or \
                    (a[1] == b[1] == pt[1] and min(a[0], b[0]) < pt[0] < max(a[0], b[0])):
                self.stubs[i:i + 1] = [(n, a, pt), (n, pt, b)]
                return True
        return False

    def anchor_pins(self):
        placed = collections.defaultdict(list)
        for inst in self.insts:
            done = set()
            for p in inst.pins:
                if p["num"] not in inst.part.pins or p["pt"] in done:
                    continue
                done.add(p["pt"])
                net = inst.part.pins[p["num"]]
                corr = inst.corr(p)
                if net is None:
                    if not p["hidden"] and p["type"] != "no_connect":
                        self.ncs.append(p["pt"])
                    continue
                if self.net_kind(net) == "power":
                    if self._join_power(inst, p, net, placed):
                        continue
                    how = self.plan.layout.get("%s:%s" % (inst.key, p["num"]))
                    if how is not None:     # (stub length, "side" | "bend"[, "L" | "R" | "U" | "D"[, rise]])
                        if how[1] not in ("side", "bend"):
                            raise SchError("layout %s:%s: power symbol mode must be side or bend" % (inst.key, p["num"]))
                        turn = {"L": (-1, 0), "R": (1, 0), "U": (0, -1), "D": (0, 1)}[how[2]] if len(how) > 2 else None
                        plan = self.power_plan(net, p["pt"], p["out"], corr, lens=(how[0],), side=how[1] == "side",
                                               bend=how[1] == "bend", turn=turn,
                                               rise=how[3] if len(how) > 3 else 2.54)
                    else:
                        plan = self.power_plan(net, p["pt"], p["out"], corr)
                    if plan is None:
                        raise SchError("%s pin %s: no free place for the %s power symbol (first spot hits %s)" % (
                        inst.key, p["num"], net, getattr(self, "pp_why", "?")))
                    self.commit_power(plan, corr)
                    placed[(inst.key, net, p["out"])].append(p["pt"])
                else:
                    self.nodes.append((p["pt"], net, p["out"], inst.key, corr))

    # ------------------------------------------------------------ satellites
    def place_satellites(self, decaps=False):
        terms = self.terms
        inst_of = {a["key"]: a["inst"] for a in self.anchors}
        order = {a["key"]: i for i, a in enumerate(self.anchors)}
        pool = [s for s in self.sats if (s["role"] == "decap") == decaps]
        homed = [s for s in pool if s["home"]]
        homed.sort(key=lambda s: (order[s["home"][0]], int(s["home"][1]) if s["home"][1].isdigit() else 999,
                                  {"shunt": 0, "single": 0, "series": 1, "decap": 2}[s["role"]]))
        rest = [s for s in pool if not s["home"]]
        fixed = [s for s in pool if s["key"] in self.plan.layout]      # layout-table parts first
        homed = fixed + [s for s in homed if s not in fixed]
        rest = [s for s in rest if s not in fixed]
        queue = homed[:]
        while queue or rest:
            if not queue:
                pick = next((s for s in rest if any(terms.get(n) for n in s["sig"])), rest[0])
                rest.remove(pick)
                queue.append(pick)
            s = queue.pop(0)
            home = None
            if s["home"]:
                ai = inst_of[s["home"][0]]
                hp = ai.pin(s["home"][1])
                home = (hp["pt"], hp["out"], s["home"][2], ai.corr(hp))
            else:
                for n in s["sig"]:
                    if terms.get(n):
                        pt, out, own = terms[n][0]
                        home = (pt, out, n, own)
                        break
            inst = self.place_one(s, home)
            for p in inst.pins:
                net = s["part"].pins.get(p["num"])
                if net is not None and self.net_kind(net) == "signal":
                    terms[net].append((p["pt"], p["out"], inst.corr(p)))

    def place_one(self, s, home):
        part, model = s["part"], s["model"]
        lay = self.plan.layout.get(s["key"])
        if lay is not None:
            inst = Inst(model, s["ref"], s["unit"], lay[:2], lay[2], part, key=s["key"], mirror=_lay_mirror(lay))
            self.obs = [o for o in self.obs if o.owner != "resv:" + s["key"]]
            plan = self.sat_plan(s, inst, ())
            if plan is None:
                raise SchError("%s: layout position %s: %s" % (s["key"], lay, self.why))
            self.commit_sat(s, inst, plan)
            return inst
        best = None
        if home is not None:
            hpt, hout, hnet, hcorr = home
            perp = (hout[1], hout[0]) if hout[0] == 0 else (0, 1)
            tnum = [p.num for p in model.pins if part.pins.get(p.num) == hnet][0]
            cands = []
            for k in range(2, 18):
                for j in range(-12, 13):
                    tp = (snap(hpt[0] + hout[0] * k * 2.54 + perp[0] * j * 2.54),
                          snap(hpt[1] + hout[1] * k * 2.54 + perp[1] * j * 2.54))
                    cands.append((k * 1.0 + abs(j) * 1.3 + (2.0 if j else 0.0), tp))
            cands.sort(key=lambda c: c[0])
            for score, tp in cands:
                if best is not None and score >= best[0]:
                    break
                for rot in (0, 180, 90, 270):
                    inst = self.sat_at_terminal(s, tnum, tp, rot)
                    pen = self.orient_penalty(s, inst, hnet, hout)
                    if best is not None and score + pen >= best[0]:
                        continue
                    plan = self.sat_plan(s, inst, (hcorr,))
                    if plan is None:
                        continue
                    boxes = [plan["body"], plan["field"][0]] + [b for q in plan["pw"] for b, _ in q[2]]
                    pen += (self.lane_penalty(boxes, None, 25.0) if s["role"] == "decap"
                            else self.lane_penalty(boxes, hcorr))
                    if best is None or score + pen < best[0]:
                        best = (score + pen, inst, plan)
        if best is None:
            b = self.content_box(("body", "field", "pwsym", "pwval", "label"))
            cands = []
            for iy in range(0, 40):
                for ix in range(0, 60):
                    cands.append((iy * 1.0 + ix * 0.5, (snap(b[0] + ix * 5.08), snap(b[3] + 7.62 + iy * 5.08))))
            cands.sort(key=lambda c: c[0])
            for score, pos in cands:
                for rot in (0, 180, 90, 270):
                    inst = Inst(model, s["ref"], s["unit"], pos, rot, part, key=s["key"])
                    if self.orient_penalty(s, inst, None, None) > 0.5:
                        continue
                    plan = self.sat_plan(s, inst, ())
                    if plan is not None:
                        best = (score, inst, plan)
                        break
                if best:
                    break
        if best is None:
            raise SchError("%s: no free place on sheet %s" % (s["key"], self.name))
        self.commit_sat(s, best[1], best[2])
        return best[1]

    def _hits(self, inst):
        """owners of the obstacles a satellite at `inst` runs into (layout-error diagnostics)."""
        boxes = [grow(inst.body, 1.0)] + inst.pin_boxes() + [grow(box_of([p["pt"]]), 0.9) for p in inst.pins]
        hits = sorted({o.owner for b in boxes for o in self.obs if overlap(b, o.box)})
        if hits:
            return hits
        lines = self.field_lines(inst)
        hgt = sum(sz * 1.8 for _, _, sz in lines)
        wid = max(text_w(v, sz) for _, v, sz in lines)
        b = inst.body
        cy = (b[1] + b[3]) / 2
        fb = [(b[2] + 1.27, cy - hgt / 2, b[2] + 1.27 + wid, cy + hgt / 2),
              (b[0] - 1.27 - wid, cy - hgt / 2, b[0] - 1.27, cy + hgt / 2)]
        return "text (right: %s, left: %s) or its power symbols" % tuple(
            sorted({o.owner for o in self.obs if overlap(f, o.box)}) for f in fb)

    def sat_at_terminal(self, s, tnum, tp, rot):
        lp = [p for p in s["model"].pins if p.num == tnum][0]
        off = _xr(rot, lp.x, lp.y)
        return Inst(s["model"], s["ref"], s["unit"], (tp[0] - off[0], tp[1] - off[1]), rot, s["part"], key=s["key"])

    def orient_penalty(self, s, inst, hnet, hout):
        pen = 0.0
        for p in inst.pins:
            net = s["part"].pins.get(p["num"])
            if net is None:
                continue
            if self.net_kind(net) == "power":
                nat = _nat_dir(self.dz.lib.model(self.dz.power[net]))
                if p["out"] == (-nat[0], -nat[1]):
                    pen += 9.0
                elif p["out"] != nat:
                    pen += 2.5
            elif net == hnet and hout is not None and p["out"] == tuple(hout):
                pen += 7.0                                     # the terminal must face back to its home pin
        if s["role"] == "series" and len(inst.pins) == 2 and hout is not None:
            if (hout[1] == 0) != (inst.pins[0]["out"][1] == 0):
                pen += 2.0                                     # series parts continue the home pin's direction
        if s["role"] in ("shunt", "decap") and len(inst.pins) == 2 and inst.pins[0]["out"][0] != 0:
            pen += 1.5
        return pen

    def _corr_of(self, key, num):
        for a in self.anchors:
            if a["key"] == key and "inst" in a:
                return a["inst"].corr(a["inst"].pin(num))
        return None

    def sat_plan(self, s, inst, ignore):
        """All boxes for a satellite at `inst` if collision-free, else None (reason in self.why)."""
        ign = set(ignore)

        def hit(b):
            return sorted({o.owner for o in self.obs if o.owner not in ign and overlap(b, o.box)})

        def no(what, b=None):
            self.why = "%s%s" % (what, (" hits %s" % hit(b)) if b is not None else "")
            return None
        body = grow(inst.body, 1.0)
        if not self.free(body, ign):
            return no("body", body)
        pbs = inst.pin_boxes()
        for b in pbs:
            if not self.free(b, ign):
                return no("pin line", b)
        for p in inst.pins:
            net = s["part"].pins.get(p["num"])
            # a pin may face the corridor of an anchor pin on its own net (the two are about to be wired)
            own = {corr for key, num, _o in self.apins.get(net, []) for corr in [self._corr_of(key, num)]}                 if net is not None and self.net_kind(net) == "signal" else set()
            tb = grow(box_of([p["pt"]]), 0.9)
            if not self.free(tb, ign | own):
                return no("pin %s end" % p["num"], tb)
            if net is not None and self.net_kind(net) == "signal":      # the wire needs a way out
                cb = _seg_box(p["pt"], _add(p["pt"], p["out"], 2.54), True, 0.5)
                if not self.free(cb, ign | own):
                    return no("pin %s exit" % p["num"], cb)
        mine = [body] + pbs
        pws = []
        for p in inst.pins:
            net = s["part"].pins.get(p["num"])
            if net is not None and self.net_kind(net) == "power":
                pl = self.power_plan(net, p["pt"], p["out"], inst.key, lens=(2.54,), side=False, ignore=ign)
                if pl is None:
                    return no("power symbol %s at pin %s (first spot hits %s)" % (net, p["num"],
                                                                              getattr(self, "pp_why", "?")))
                if any(overlap(b, m) for b, k in pl[2] if k != "stub" for m in mine):
                    return no("power symbol %s overlaps the part" % net)
                if any(overlap(b, b2) for b, _ in pl[2] for q in pws for b2, _k in q[2]):
                    return no("two power symbols overlap")
                pws.append(pl)
        lines = self.field_lines(inst)
        vertical = len(inst.pins) < 2 or inst.pins[0]["out"][0] == 0
        b = inst.body
        hgt = sum(sz * 1.8 for _, _, sz in lines)
        wid = max(text_w(v, sz) for _, v, sz in lines)
        cy, cx = (b[1] + b[3]) / 2, (b[0] + b[2]) / 2
        side = {"R": (b[2] + 1.27, cy - hgt / 2, "left"), "L": (b[0] - 1.27, cy - hgt / 2, "right"),
                "T": (cx - wid / 2, b[1] - 1.27 - hgt, "left"), "B": (cx - wid / 2, b[3] + 1.27, "left")}
        opts = [side[k] for k in (("R", "L") if vertical else ("T", "B"))]
        lay = self.plan.layout.get(inst.key)
        want = [k[1] for k in sorted(_lay_flags(lay)) if k in ("FL", "FR", "FT", "FB")] if lay else []
        if want:
            opts = [side[want[0]]]
        pwboxes = [bb for q in pws for bb, _ in q[2]]
        tried = []
        for x, y, just in opts:
            x0 = x if just == "left" else x - wid
            fb = (x0 - 0.2, y - 0.2, x0 + wid + 0.2, y + hgt + 0.2)
            if self.free(fb, ign) and not any(overlap(fb, m) for m in mine + pwboxes):
                return {"body": body, "pins": pbs, "pw": pws, "field": (fb, x, y, just, lines)}
            tried.append(hit(fb) + (["own power symbol"] if any(overlap(fb, m) for m in pwboxes) else []))
        return no("reference/value/SUPPLIER_PN text (%s)" % " | ".join(str(x) for x in tried))

    def commit_sat(self, s, inst, plan):
        self.insts.append(inst)
        self.occupy(plan["body"], "body", inst.key)
        for b in plan["pins"]:
            self.occupy(b, "pin", inst.key)
        fb, x, y, just, lines = plan["field"]
        self.set_fields(inst, lines, x, y, just)
        self.occupy(fb, "field", "f:" + inst.key)
        for pl in plan["pw"]:
            self.commit_power(pl, inst.key)
        for p in inst.pins:
            net = s["part"].pins.get(p["num"])
            corr = inst.corr(p)
            if net is None:
                self.ncs.append(p["pt"])
            elif self.net_kind(net) == "signal":
                self.nodes.append((p["pt"], net, p["out"], inst.key, corr))
                self.occupy(grow(box_of([p["pt"], _add(p["pt"], p["out"], 2.54)]), 0.5), "corr", corr)

    # ------------------------------------------------------------ labels
    def label_box(self, kind, net, pt, d):
        w = text_w(net, FONT) + (2.4 if kind in ("hier", "global") else 0.8)
        hh = 0.9                                   # KiCad label outline: ~1.8 mm tall at 1.27 mm text
        if d == (1, 0):
            return (pt[0], pt[1] - hh, pt[0] + w, pt[1] + hh)
        if d == (-1, 0):
            return (pt[0] - w, pt[1] - hh, pt[0], pt[1] + hh)
        if d == (0, -1):
            return (pt[0] - hh, pt[1] - w, pt[0] + hh, pt[1])
        return (pt[0] - hh, pt[1], pt[0] + hh, pt[1] + w)

    def members(self, net):
        return [(pt, out, own, corr) for pt, n, out, own, corr in self.nodes if n == net]

    def place_labels(self, only_simple=False):
        nets = collections.OrderedDict()
        for pt, net, out, own, corr in self.nodes:
            nets.setdefault(net, []).append((pt, out, own, corr))
        for net, mem in nets.items():
            if net in self.label_of:
                continue
            if only_simple and (len(mem) != 1 or any(net in s["sig"] for s in self.sats)):
                continue
            kind = "hier" if net in self.dz.inter else "global"
            if not self.put_label(net, kind, mem):
                raise SchError("sheet %s: no free place for the %s label %s" % (self.name, kind, net))
            self.label_of[net] = kind

    def put_label(self, net, kind, members, extra="", free_spot=True):
        if self._label_stub(net, kind, members, extra):
            return True
        return free_spot and self._label_free(net, kind, members, extra)

    def _label_free(self, net, kind, members, extra):
        """Label on a free spot near the net's pins; the router wires it (entry side = -direction)."""
        cands = []
        for pt, out, own, corr in members:
            for dx in range(-12, 13):
                for dy in range(-12, 13):
                    p = (snap(pt[0] + dx * 2.54), snap(pt[1] + dy * 2.54))
                    for d in ((1, 0), (-1, 0), (0, -1), (0, 1)):
                        cands.append((abs(dx) + abs(dy) + (0 if d[1] == 0 else VERT_LABEL_PEN), p, d))
        cands.sort(key=lambda c: c[0])
        shape = self.dz.shape_of(net, self.index) if kind == "hier" else "passive"
        for _, p, d in cands:
            lb = grow(self.label_box(kind, net, p, d), 0.3)
            entry = grow(box_of([p, _add(p, (-d[0], -d[1]), 2.54)]), 0.5)
            if not self.free(lb) or not self.free(entry):
                continue
            self.labels.append({"kind": kind, "net": net, "pt": p, "dir": d, "shape": shape, "free": True})
            self.occupy(lb, "label", "lab:%s%s" % (net, extra))
            self.occupy(entry, "corr", "lab:%s%s:entry" % (net, extra))
            return True
        return False

    def _label_stub(self, net, kind, members, extra):
        """Label straight off a pin: horizontal pins get the label in line; top / bottom pins get a
        flag-pole (short vertical stub, horizontal label) before a vertical label is considered."""
        cands = []
        for i, (pt, out, own, corr) in enumerate(members):
            out = tuple(out)
            for L in (2.54, 5.08, 7.62, 10.16, 12.7):
                if out[1] == 0:
                    cands.append((i * 0.3 + L * 0.5, pt, out, L, out, own, corr))
                else:
                    for ld, pen in (((1, 0), 1.0), ((-1, 0), 1.5), (out, VERT_LABEL_PEN)):
                        cands.append((i * 0.3 + L * 0.5 + pen, pt, out, L, ld, own, corr))
        cands.sort(key=lambda c: c[0])
        for _, pt, out, L, ld, own, corr in cands:
            lp = _add(pt, out, L)
            lb = grow(self.label_box(kind, net, lp, ld), 0.25)
            sb = _seg_box(pt, lp, True)
            ign = {corr}
            if not self.free(lb, ign) or not self.free(sb, ign):
                continue
            shape = self.dz.shape_of(net, self.index) if kind == "hier" else "passive"
            self.labels.append({"kind": kind, "net": net, "pt": lp, "dir": ld, "shape": shape})
            self.stubs.append((net, pt, lp))
            self.occupy(lb, "label", "lab:%s%s" % (net, extra))
            self.occupy(sb, "stub", "stub:%s%s" % (net, extra))
            return True
        return False

    # ------------------------------------------------------------ PWR_FLAG
    def place_flags(self):
        """Rails: PWR_FLAG + its own power symbol as a pair (layout key "#FLG:<net>" = position, else below the
        content). Signal nets: the flag hangs on a short stub off the routed net (place_signal_flags, after
        routing), never on a routed loop."""
        model = self.dz.lib.model("power:PWR_FLAG")
        self.pending_flags = []
        for net in self.dz.flags_on.get(self.index, []):
            if self.net_kind(net) == "power":
                self._flag_cluster(net, model)
            else:
                if not self.members(net):
                    raise SchError("PWR_FLAG net %s has no pin on sheet %s" % (net, self.name))
                self.pending_flags.append(net)

    def _flag_value(self, flag, d=(0, -1)):
        """value text beyond the glyph along d (direction pin -> glyph); returns its box."""
        g = flag.body
        if d == (0, -1):
            x, y, just = (g[0] + g[2]) / 2, g[1] - 1.3, "center"
        elif d == (0, 1):
            x, y, just = (g[0] + g[2]) / 2, g[3] + 1.3, "center"
        elif d == (1, 0):
            x, y, just = g[2] + 0.8, flag.pos[1], "left"
        else:
            x, y, just = g[0] - 0.8, flag.pos[1], "right"
        vb = text_box(x, y, "PWR_FLAG", FONT, just)
        flag.fields = [("Reference", "#FLG", flag.pos[0], flag.pos[1], "center", True, FONT),
                       ("Value", "PWR_FLAG", snap(x, 0.635), snap(y, 0.635), just, False, FONT)]
        return grow(vb, 0.25)

    def _flag_cluster(self, net, model):
        gap = max(5.08, math.ceil(((text_w("PWR_FLAG") + text_w(net)) / 2 + 1.27) / 2.54) * 2.54)
        hint = self.plan.layout.get("#FLG:" + net)
        if hint is not None:
            spots = [(abs(i) + abs(j), (snap(hint[0] + i * 2.54, 2.54), snap(hint[1] + j * 2.54, 2.54)))
                     for i in range(-6, 7) for j in range(-6, 7)]
            spots = [p for _, p in sorted(spots)]
        else:
            b = self.content_box(("body", "field", "pwsym", "pwval", "label", "stub"))
            spots = [(snap(b[0] + ix * 5.08, 2.54), snap(b[3] + 10.16 + iy * 5.08, 2.54))
                     for iy in range(0, 30) for ix in range(0, 40)]
        for fp in spots:
            sp = _add(fp, (1, 0), gap)
            flag = Inst(model, "#FLG", 1, fp, 0, value="PWR_FLAG", key="#FLG:" + net)
            flag.net = net
            vb = self._flag_value(flag)
            wb = grow(box_of([fp, sp]), 0.4)
            fbx = grow(flag.body, 0.4)
            if not (self.free(vb) and self.free(wb) and self.free(fbx)):
                continue
            ps = Inst(self.dz.lib.model(self.dz.power[net]), "#PWR", 1, sp, 0, value=net)
            pvb = self._power_value(ps, net, 0, _nat_dir(ps.model))
            pgb = grow(ps.body, 0.3)
            if not (self.free(pgb) and self.free(pvb)) or overlap(pvb, vb) or overlap(pgb, vb):
                continue
            ps.net = net
            self.psyms.append(flag)
            self.occupy(fbx, "pwsym", "#FLG:" + net)
            self.occupy(vb, "pwval", "#FLG:" + net)
            self.occupy(wb, "stub", "#FLG:" + net)
            self.stubs.append((net, fp, sp))
            self.commit_power((ps, [sp], [(pgb, "pwsym"), (pvb, "pwval")]), "#FLG:" + net)
            return
        raise SchError("no place for the PWR_FLAG of %s on sheet %s%s" % (
            net, self.name, " near its layout position %s" % (hint,) if hint is not None else ""))

    def _cells_of(self, box):
        return [(ix, iy) for ix in range(int(math.ceil(box[0] / GRID - 1e-6)), int(math.floor(box[2] / GRID + 1e-6)) + 1)
                for iy in range(int(math.ceil(box[1] / GRID - 1e-6)), int(math.floor(box[3] / GRID + 1e-6)) + 1)]

    def place_signal_flags(self):
        """PWR_FLAG of a signal net: on a 2.54-5.08 mm stub straight off the net's routed wires (glyph up
        preferred), so the flag never adds a routed loop or crossing."""
        R = self.R
        model = self.dz.lib.model("power:PWR_FLAG")
        nat = _nat_dir(model)
        for net in getattr(self, "pending_flags", []):
            best = None
            for c in sorted(R.net_cells(net)):
                if not (R.node.get(c) == net or R.hw.get(c) == net or R.vw.get(c) == net):
                    continue
                for d, dpen in (((0, -1), 0.0), ((0, 1), 3.0), ((1, 0), 5.0), ((-1, 0), 5.0)):
                    if c in R.pin_out and tuple(R.pin_out[c]) != d:
                        continue
                    for k in (2, 3, 4):
                        stub = [(c[0] + d[0] * i, c[1] + d[1] * i) for i in range(1, k + 1)]
                        if not all(self._free_cell(q, net) for q in stub):
                            break
                        a = stub[-1]
                        a_mm = (snap(a[0] * GRID), snap(a[1] * GRID))
                        flag = Inst(model, "#FLG", 1, a_mm, _rot_for(nat, d), value="PWR_FLAG", key="#FLG:" + net)
                        vb = self._flag_value(flag, d)
                        cells = [q for q in self._cells_of(grow(flag.body, 0.3)) + self._cells_of(vb)
                                 if q != a and q not in stub]
                        if not all(self._free_cell(q) for q in cells):
                            continue
                        score = dpen + k + (1.0 if c in R.pin_out else 0.0)
                        if best is None or score < best[0]:
                            best = (score, c, a, flag, vb, cells)
            if best is None:
                raise SchError("sheet %s: no place for the PWR_FLAG of %s next to its wires" % (self.name, net))
            _, c, a, flag, vb, cells = best
            flag.net = net
            R.split_at(net, c)
            R.add_seg(net, (c[0] * GRID, c[1] * GRID), (a[0] * GRID, a[1] * GRID))
            R.add_node((a[0] * GRID, a[1] * GRID), net)
            R.blocked.update(cells)
            self.psyms.append(flag)
            self.occupy(grow(flag.body, 0.4), "pwsym", "#FLG:" + net)
            self.occupy(vb, "pwval", "#FLG:" + net)

    # ------------------------------------------------------------ routing
    def split_groups(self, net):
        """SheetPlan.split pin groups of `net` as sets of (inst key, pin number)."""
        out = []
        for grp in self.plan.split.get(net, []):
            s = set()
            for gid in grp:
                key, _, num = gid.rpartition(":")
                if not key:
                    raise SchError("sheet %s: split pin id %r is not KEY:PIN" % (self.name, gid))
                s.add((key, num))
            out.append(s)
        return out

    def pin_num_at(self, key, pt):
        for inst in self.insts:
            if inst.key == key:
                for p in inst.pins:
                    if p["pt"] == tuple(pt):
                        return p["num"]
        return None

    def _text_zones(self):
        """keep other nets' collinear runs clear of label ends and power-symbol / PWR_FLAG texts."""
        R = self.R
        for lab in self.labels:
            if lab.get("on_wire"):
                continue
            R.add_text_zone(lab["net"], self.label_box(lab["kind"], lab["net"], lab["pt"], lab["dir"]),
                            lab["dir"][1] == 0)
        for o in self.obs:
            if o.kind == "pwval":
                R.add_text_zone("#text", o.box, (o.box[2] - o.box[0]) >= (o.box[3] - o.box[1]))

    def route_all(self):
        R = Router(grow(self.content_box(), 40))
        self.R = R
        for o in self.obs:
            if o.kind in ("body", "field", "label", "pwsym", "pwval"):
                R.block_box(o.box)
        for inst in self.insts + self.psyms:
            for b in inst.pin_boxes():
                R.block_box(grow(b, -0.25))
        conn = []
        for inst in self.insts:
            for p in inst.pins:
                if p["num"] not in inst.part.pins:
                    continue
                net = inst.part.pins[p["num"]]
                conn.append((p["pt"], net if net is not None else "#nc", p["out"]))
        for inst in self.psyms:
            for p in inst.pins:
                conn.append((p["pt"], inst.net, p["out"]))
        conn += getattr(self, "extra_conn", [])
        for pt, net, out in conn:
            R.blocked.discard(R.g(pt))
        for pt, net, out in conn:
            if net == "#nc":
                R.add_node(pt, "#nc:%s,%s" % pt)
            elif self.net_kind(net) == "signal":
                R.add_node(pt, net, out)
            else:
                R.add_node(pt, net)
        clash = set()
        for pt, net, out in conn:                 # keep 2 grid steps in front of every pin for its own net
            if net is None or self.net_kind(net) != "signal" and net != "#nc":
                continue
            c = R.g(pt)
            for i in (1, 2):
                q = (c[0] + out[0] * i, c[1] + out[1] * i)
                if q in clash:
                    continue
                if R.resv.get(q, net) != net:        # two pins face each other: nobody owns the cell
                    clash.add(q)
                    del R.resv[q]
                else:
                    R.resv[q] = net
        for lab in self.labels:
            R.blocked.discard(R.g(lab["pt"]))
            R.add_node(lab["pt"], lab["net"], (-lab["dir"][0], -lab["dir"][1]) if lab.get("free") else None)
        for net, a, b in self.stubs:
            for c in R._cells(R.g(a), R.g(b)):
                R.blocked.discard(c)
        for net, a, b in self.stubs:
            R.add_seg(net, a, b)
        self._text_zones()
        by_net = collections.OrderedDict()
        for pt, net, out, own, corr in self.nodes:
            by_net.setdefault(net, []).append((pt, out, own))
        for lab in self.labels:
            if lab.get("free"):
                by_net.setdefault(lab["net"], []).append((lab["pt"], (-lab["dir"][0], -lab["dir"][1]),
                                                          "label:" + lab["net"]))
        groups = []                              # (net, pins): SheetPlan.split pieces are routed on their own
        for net, pins in by_net.items():
            rest = list(pins)
            for grp in self.split_groups(net):
                mine = [q for q in rest if (q[2], self.pin_num_at(q[2], q[0])) in grp]
                if len(mine) != len(grp):
                    raise SchError("sheet %s: split of %s names pins that are not on the net: %s" % (
                        self.name, net, sorted(grp)))
                rest = [q for q in rest if q not in mine]
                groups.append((net, mine))
            if rest:
                groups.append((net, rest))
        self.routes = 0
        for net, pins in sorted(groups, key=lambda g: (len(g[1]), g[0])):
            seed = None
            for pt, out, own in pins:
                if any(R.g(pt) in (a, b) for a, b in R.segs[net]):
                    seed = pt
                    break
            seed = seed or pins[0][0]
            connected = {R.g(seed)}
            # pass-through parts (same net on opposite sides, e.g. an ESD array): the far-side pin starts its
            # own tree instead of a wire looping round the body; each tree gets the net's label
            by_owner = collections.defaultdict(list)
            for pt, out, own in pins:
                by_owner[own].append((pt, tuple(out)))
            for own, lst in by_owner.items():
                for i, (pa, oa) in enumerate(lst):
                    for pb, ob in lst[i + 1:]:
                        if oa == (-ob[0], -ob[1]) and oa[1] == 0:
                            connected.add(R.g(pb))
            failed = set()
            while True:
                tree = self._tree(net, connected)
                rem = [p for p in pins if R.g(p[0]) not in tree and R.g(p[0]) not in failed]
                if not rem:
                    break
                rem.sort(key=lambda p: min(abs(R.g(p[0])[0] - c[0]) + abs(R.g(p[0])[1] - c[1]) for c in tree))
                pt, out, own = rem[0]
                cells = self._route_to_tree(net, pt, out, tree)
                if cells is None:
                    failed.add(R.g(pt))                     # stays an island: named by its own label later
                    self.fallback_labels.append({"net": net, "pin": own, "at": list(pt)})
                    continue
                self.routes += 1
                connected |= cells

    def _tree(self, net, connected):
        R = self.R
        cells = set(connected)
        segs = [set(R._cells(a, b)) for a, b in R.segs[net]]
        changed = True
        while changed:
            changed = False
            for cs in segs:
                if cells & cs and not cs <= cells:
                    cells |= cs
                    changed = True
        return cells

    def _route_to_tree(self, net, pt, out, tree, max_exp=400000):
        R = self.R
        hide = "#tmp:" + net
        saved = [(lay, c) for lay in (R.node, R.hw, R.vw) for c, n in lay.items() if n == net and c not in tree]
        for lay, c in saved:
            lay[c] = hide
        start = R.g(pt)
        R.node[start] = "#start"
        try:
            path = R.route(net, start, out, max_exp=max_exp, goals=tree)
        finally:
            for lay, c in saved:
                lay[c] = net
            R.node[start] = net
        if path is None:
            return None
        if sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in zip(path, path[1:])) * GRID > self.LONG:
            return None
        R.split_at(net, path[-1])
        cells = set()
        for i in range(len(path) - 1):
            R.add_seg(net, (path[i][0] * GRID, path[i][1] * GRID), (path[i + 1][0] * GRID, path[i + 1][1] * GRID))
            cells.update(R._cells(path[i], path[i + 1]))
        return cells

    def fallback(self, net, pt, out, own):
        kind = self.label_of.get(net, "global")
        corr = ([c for p, n, o, ow, c in self.nodes if p == pt and n == net] or ["-"])[0]
        tag = "#%d" % len(self.fallback_labels)
        if not self.put_label(net, kind, [(pt, out, own, corr)], extra=tag, free_spot=False):
            raise SchError("sheet %s: net %s pin at %s can be neither routed nor labelled" % (self.name, net, pt))
        lab = self.labels[-1]
        self.R.blocked.discard(self.R.g(lab["pt"]))
        _, a, b = self.stubs[-1]
        for c in self.R._cells(self.R.g(a), self.R.g(b)):
            self.R.blocked.discard(c)
        self.R.add_node(lab["pt"], net)
        self.R.add_seg(net, a, b)
        self.fallback_labels.append({"net": net, "pin": own, "at": list(pt)})

    def finish(self):
        R = self.R
        self.wires = []
        for net, segs in R.segs.items():
            for a, b in segs:
                self.wires.append((net, (snap(a[0] * GRID), snap(a[1] * GRID)),
                                   (snap(b[0] * GRID), snap(b[1] * GRID))))
        deg = collections.Counter()
        for net, a, b in self.wires:
            deg[a] += 1
            deg[b] += 1
        for inst in self.insts + self.psyms:
            for p in inst.pins:
                if p["pt"] in deg:
                    deg[p["pt"]] += 1
        for lab in self.labels:
            if lab["pt"] in deg:
                deg[lab["pt"]] += 1
        self.junctions = sorted(p for p, n in deg.items() if n >= 3)
        # self-check: two nets never share a wire cell except by a plain crossing (no end, no bend there)
        ends = collections.defaultdict(set)
        cells = collections.defaultdict(set)
        for net, a, b in self.wires:
            ends[R.g(a)].add(net)
            ends[R.g(b)].add(net)
            for c in R._cells(R.g(a), R.g(b)):
                cells[c].add(net)
        for c, ns in cells.items():
            if len(ns) > 1 and c in ends:
                raise SchError("sheet %s: nets %s touch at %s" % (self.name, sorted(ns), c))

    def bounds(self):
        bs = [o.box for o in self.obs if o.kind != "corr"]
        for net, a, b in self.wires:
            bs.append(box_of([a, b]))
        for p in self.ncs:
            bs.append(grow(box_of([p]), 1))
        return box_of([(b[0], b[1]) for b in bs] + [(b[2], b[3]) for b in bs])

    def build(self):
        self.terms = collections.defaultdict(list)
        self.collect()
        for k, (x, y, t) in enumerate(self.plan.texts):       # headings: obstacles for everything placed later
            self.occupy(grow(text_box(x, y, t, NOTE_FONT, "left", vcenter=False), 0.5), "field", "text:%d" % k)
        self.home_satellites()
        self.place_anchors()
        self.anchor_pins()
        self.lanes_and_fields()
        self.place_labels(only_simple=True)      # one-pin nets: stub + label straight off the pin
        self.place_satellites()
        self.place_satellites(decaps=True)
        self.place_flags()
        self.route_all()
        self.place_signal_flags()                # PWR_FLAG of a signal net: short stub off its wires
        self.tree_labels()                       # every other net: label on its routed wires
        self.finish()
        return self

    # ------------------------------------------------------------ labels on routed nets
    def _free_cell(self, c, net=None):
        R = self.R
        return (c not in R.blocked and c not in R.node and c not in R.hw and c not in R.vw and
                R.resv.get(c, net) == net and R.x0 <= c[0] <= R.x1 and R.y0 <= c[1] <= R.y1)

    def _label_cells(self, kind, net, a_mm, d, m=0.45):
        """grid cells of a label box grown by m: candidates are checked with the margin (a neighbour label one
        grid step away is refused), committed labels block only their own cells (labels stack at 2.54 mm)."""
        R = self.R
        b = grow(self.label_box(kind, net, a_mm, d), m)
        cells = []
        for ix in range(int(math.ceil(b[0] / GRID - 1e-6)), int(math.floor(b[2] / GRID + 1e-6)) + 1):
            for iy in range(int(math.ceil(b[1] / GRID - 1e-6)), int(math.floor(b[3] / GRID + 1e-6)) + 1):
                cells.append((ix, iy))
        return cells

    def _commit_tree_label(self, net, kind, anchor, d, path_cells, extra=""):
        R = self.R
        a_mm = (snap(anchor[0] * GRID), snap(anchor[1] * GRID))
        for c in self._label_cells(kind, net, a_mm, d, 0.05):
            if c != anchor:
                R.blocked.add(c)
        shape = self.dz.shape_of(net, self.index) if kind == "hier" else "passive"
        self.labels.append({"kind": kind, "net": net, "pt": a_mm, "dir": d, "shape": shape})
        self.occupy(self.label_box(kind, net, a_mm, d), "label", "lab:%s%s" % (net, extra))
        R.add_text_zone(net, self.label_box(kind, net, a_mm, d), d[1] == 0)

    def _zone_hits(self, net, a, cells, ld):
        """label cells on its own row / column that continue another net's run or text (collinear < 5.08 mm)."""
        horiz = ld[1] == 0
        return sum(1 for x in list(cells) + [a] if (x[1] == a[1] if horiz else x[0] == a[0]) and
                   self.R.zoned(x, net, horiz))

    def _components(self, net):
        R = self.R
        parent = {}

        def find(c):
            while parent[c] != c:
                parent[c] = parent[parent[c]]
                c = parent[c]
            return c
        for c in R.net_cells(net):
            parent[c] = c
        for a, b in R.segs[net]:
            cs = R._cells(a, b)
            for c in cs:
                parent.setdefault(c, c)
            r0 = find(cs[0])
            for c in cs[1:]:
                parent[find(c)] = r0
        comps = collections.defaultdict(set)
        for c in parent:
            comps[find(c)].add(c)
        return sorted(comps.values(), key=lambda s: min(s))

    def tree_labels(self):
        """Every connected piece of every signal net on the sheet carries exactly one name label (a net that
        is drawn in one piece gets one label; a pin the router could not reach gets its own)."""
        nets = []
        for pt, net, out, own, corr in self.nodes:
            if net not in nets:
                nets.append(net)
        self.label_joins = 0
        todo = []
        for net in nets:
            kind = (self.label_of.get(net) or getattr(self, "label_kind", None) or
                    ("hier" if net in self.dz.inter else "global"))
            for comp in self._components(net):
                if not any(self.R.g(l["pt"]) in comp for l in self.labels if l["net"] == net):
                    todo.append((net, kind, comp))
        # pieces with the fewest spots (a lone pin: straight out only) first; a label that needs a routed stub or a
        # vertical label only after every direct horizontal one is down
        todo.sort(key=lambda t: len(t[2]))
        later = []
        for net, kind, comp in todo:
            if self._label_on_tree(net, kind, comp, horiz_only=True):
                self._count_label(net, kind)
            else:
                later.append((net, kind, comp))
        for net, kind, comp in later:
            if not (self._label_routed(net, kind, comp) or self._label_on_tree(net, kind, comp)):
                raise SchError("sheet %s: no place for the %s label of %s" % (self.name, kind, net))
            self._count_label(net, kind)

    def _count_label(self, net, kind):
        if net in self.label_of:
            self.label_joins += 1
        self.label_of[net] = kind

    def _label_on_tree(self, net, kind, comp=None, horiz_only=False):
        """A label on a short stub off the net's own wires: straight (label continues the stub) or
        flag-pole (vertical stub, horizontal label). Horizontal, short and off a wire end preferred; a vertical
        label only when no horizontal one fits here or on a routed stub (horiz_only=False pass)."""
        R = self.R
        tree = sorted(c for c in (comp or R.net_cells(net)) if R.node.get(c) == net or R.hw.get(c) == net or
                      R.vw.get(c) == net)
        ends = collections.Counter()
        for a, b in R.segs[net]:
            ends[a] += 1
            ends[b] += 1
        best = None
        for c in tree:
            if c in R.pin_out and R.node.get(c) == net:
                dirs = [tuple(R.pin_out[c])]                    # off a pin only straight out
            else:
                dirs = list(DIRS)
            for d in dirs:
                for k in (2, 3, 4, 6, 8, 10):
                    stub = [(c[0] + d[0] * i, c[1] + d[1] * i) for i in range(1, k + 1)]
                    if not all(self._free_cell(s, net) for s in stub):
                        break
                    a = stub[-1]
                    a_mm = (snap(a[0] * GRID), snap(a[1] * GRID))
                    opts = [] if (horiz_only and d[1] != 0) else [(d, 0.0 if d[1] == 0 else VERT_LABEL_PEN)]
                    if d[1] != 0:
                        opts += [((1, 0), 3.0), ((-1, 0), 3.5)]
                    for ld, pen in opts:
                        cells = [x for x in self._label_cells(kind, net, a_mm, ld) if x != a and x not in stub]
                        if not all(self._free_cell(x) for x in cells):
                            continue
                        score = pen + k + (0.0 if ends[c] == 1 and c not in R.pin_out else 1.0)
                        score += 15.0 * bool(self._zone_hits(net, a, cells, ld))
                        score += 15.0 * any(R.zoned(q, net, d[1] == 0) for q in stub)   # stub continues a run
                        if best is None or score < best[0]:
                            best = (score, c, a, ld, stub)
        if best is None:
            return False
        _, c, a, ld, stub = best
        R.split_at(net, c)
        R.add_seg(net, (c[0] * GRID, c[1] * GRID), (a[0] * GRID, a[1] * GRID))
        self._commit_tree_label(net, kind, a, ld, stub)
        return True

    def _label_routed(self, net, kind, comp=None):
        """Fallback: a label on a free spot near the net, wired to it by the router."""
        R = self.R
        tree = set(comp) if comp else R.net_cells(net)
        cx = sorted(c[0] for c in tree)[len(tree) // 2]
        cy = sorted(c[1] for c in tree)[len(tree) // 2]
        cands = []
        for dx in range(-40, 41, 2):
            for dy in range(-40, 41, 2):
                cands.append((abs(dx) + abs(dy), (cx + dx, cy + dy)))
        cands.sort()
        tries = 0
        for _, a in cands:
            for ld in ((1, 0), (-1, 0)):
                entry = (a[0] - ld[0], a[1] - ld[1])
                a_mm = (snap(a[0] * GRID), snap(a[1] * GRID))
                cells = [x for x in self._label_cells(kind, net, a_mm, ld) if x != a]
                if not (self._free_cell(a) and self._free_cell(entry) and all(self._free_cell(x) for x in cells)):
                    continue
                if self._zone_hits(net, a, cells, ld):
                    continue
                tries += 1
                if tries > 80:
                    return False
                saved = set(R.blocked)
                for x in cells:
                    R.blocked.add(x)
                R.add_node((a_mm[0], a_mm[1]), net, (-ld[0], -ld[1]))
                path = self._route_to_tree(net, a_mm, (-ld[0], -ld[1]), tree, max_exp=30000)
                if path is None:
                    R.blocked = saved
                    del R.node[a]
                    R.pin_out.pop(a, None)
                    continue
                self.routes += 1
                self._commit_tree_label(net, kind, a, ld, [])
                return True
        return False


# =========================================================================================== design

class _Design:
    def __init__(self, project, parts, sheets, power, supply_nets, lib, title, root_notes):
        self.project, self.parts, self.sheets, self.power = project, parts, sheets, dict(power)
        self.lib, self.title, self.root_notes = lib, title, list(root_notes)
        self.lib_id_of = {r: p.lib_id for r, p in parts.items()}
        seen = {}
        for i, sp in enumerate(sheets):
            for r in sp.refs:
                if r not in parts:
                    raise SchError("sheet %s lists %s, which is not in the part list" % (sp.name, r))
                if r in seen:
                    raise SchError("%s is on sheets %s and %s" % (r, sheets[seen[r]].name, sp.name))
                seen[r] = i
        lost = sorted(set(parts) - set(seen))
        if lost:
            raise SchError("parts on no sheet: %s" % lost)
        self.sheet_of = seen
        self.net_sheets = collections.defaultdict(set)
        for r, p in parts.items():
            for n in p.pins.values():
                if n is not None:
                    self.net_sheets[n].add(seen[r])
        for n in self.power:
            if n not in self.net_sheets:
                raise SchError("power net %s is not used by any part" % n)
        self.inter = {n for n, s in self.net_sheets.items() if len(s) > 1 and n not in self.power}
        self.supply_nets = set(supply_nets)
        self._types = None

    def pin_types(self, net):
        """[(sheet index, pin type)] of every part pin on `net` (after design-local typing)."""
        if self._types is None:
            self._types = collections.defaultdict(list)
            for r, p in self.parts.items():
                m = self.lib.model(self.lib_id_of[r])
                for pin in m.pins:
                    n = p.pins.get(pin.num)
                    if n is not None:
                        self._types[n].append((self.sheet_of[r], pin.ktype))
        return self._types.get(net, [])

    def plan_flags(self):
        """PWR_FLAG on declared supply nets that carry a power input (or a power symbol) and no power output."""
        self.flags_on = collections.defaultdict(list)
        self.flag_nets = []
        for net in sorted(self.supply_nets):
            if net not in self.net_sheets:
                continue
            kinds = {t for _, t in self.pin_types(net)}
            if ("power_in" in kinds or net in self.power) and "power_out" not in kinds:
                self.flags_on[min(self.net_sheets[net])].append(net)
                self.flag_nets.append(net)

    def set_ports(self, port_roles=None, passive_sheets=()):
        """port_roles {sheet name: {net: shape}}: the signal direction a sheet's port has by design (e.g. an MCU
        GPIO's firmware role; the pin itself is bidirectional). passive_sheets: sheets whose ports are always
        passive (test pads)."""
        names = [sp.name for sp in self.sheets]
        self.port_roles, self.passive_sheets = {}, set(passive_sheets)
        for nm in self.passive_sheets:
            if nm not in names:
                raise SchError("passive_sheets names an unknown sheet %r" % nm)
        for nm, roles in (port_roles or {}).items():
            if nm not in names:
                raise SchError("port_roles names an unknown sheet %r" % nm)
            i = names.index(nm)
            for net, shape in roles.items():
                if shape not in ("input", "output", "bidirectional", "passive"):
                    raise SchError("port_roles %s / %s: unknown shape %r" % (nm, net, shape))
                if net not in self.inter or i not in self.net_sheets[net]:
                    raise SchError("port_roles %s / %s: not an inter-sheet net of that sheet" % (nm, net))
            self.port_roles[i] = dict(roles)

    def _own_dir(self, net, sheet):
        """a port's direction from its own sheet: role override, else the electrical types of the pins on that
        sheet (drivers only -> output, receivers only -> input, both / bidirectional -> bidirectional; passive
        pins say nothing -> None)."""
        if self.sheets[sheet].name in getattr(self, "passive_sheets", ()):
            return "passive"
        role = getattr(self, "port_roles", {}).get(sheet, {}).get(net)
        if role:
            return role
        kinds = {t for s, t in self.pin_types(net) if s == sheet}
        drv = kinds & {"output", "power_out", "open_collector", "open_emitter", "tri_state"}
        rcv = kinds & {"input", "power_in"}
        if "bidirectional" in kinds or (drv and rcv):
            return "bidirectional"
        if drv:
            return "output"
        if rcv:
            return "input"
        return None

    def shape_of(self, net, sheet):
        """label / sheet-pin shape of `net` on `sheet`. A sheet with only passive pins on the net takes the
        complement of its partners (a partner drives it -> input; partners only receive -> output), so every
        inter-sheet pair reads output <-> input."""
        own = self._own_dir(net, sheet)
        if own is not None:
            return own
        others = [self._own_dir(net, s) for s in sorted(self.net_sheets.get(net, ())) if s != sheet]
        others = [o for o in others if o not in (None, "passive")]
        if "bidirectional" in others:
            return "bidirectional"
        if "output" in others:
            return "input"
        if others and all(o == "input" for o in others):
            return "output"
        return "passive"

    def port_report(self):
        """{net: {sheet: shape}} of every inter-sheet net + the nets whose shapes are not complementary."""
        table, issues = {}, []
        for net in sorted(self.inter):
            dirs = {self.sheets[s].name: self.shape_of(net, s) for s in sorted(self.net_sheets[net])}
            table[net] = dirs
            act = [d for d in dirs.values() if d != "passive"]
            n_out = act.count("output")
            probe = any(self.sheets[s].name in self.passive_sheets for s in self.net_sheets[net])
            undriven = act and not n_out and "bidirectional" not in act and not probe   # a test pad may drive
            if n_out > 1 or ("bidirectional" in act and n_out) or undriven:
                issues.append(net)
        return table, issues


# =========================================================================================== emit

def _effects(size=FONT, just=None, hide=False):
    j = " (justify %s)" % just if just and just != "center" else ""
    return "(effects (font (size %s %s))%s%s)" % (_f(size), _f(size), j, " (hide yes)" if hide else "")


def _prop(name, value, x, y, ang, size=FONT, just=None, hide=False, off=(0, 0)):
    return "\t\t(property %s %s (at %s %s %s) %s)" % (_q(name), _q(value), _f(x + off[0]), _f(y + off[1]), _f(ang),
                                                      _effects(size, just, hide))


def _symbol_sexp(inst, project, path, off, ref, dnp=False, in_bom=True, part=None, datasheet=""):
    ang = 90 if inst.rot % 360 in (90, 270) else 0
    L = ["\t(symbol", "\t\t(lib_id %s)" % _q(inst.model.lib_id),
         "\t\t(at %s %s %s)" % (_f(inst.pos[0] + off[0]), _f(inst.pos[1] + off[1]), _f(inst.rot)),
         "\t\t(mirror %s)" % inst.mirror if inst.mirror else None,
         "\t\t(unit %d)" % inst.unit, "\t\t(exclude_from_sim no)", "\t\t(in_bom %s)" % ("yes" if in_bom else "no"),
         "\t\t(on_board yes)", "\t\t(dnp %s)" % ("yes" if dnp else "no"), "\t\t(fields_autoplaced no)",
         "\t\t(uuid %s)" % _q(_uid(project, path, "sym", inst.key, ref))]
    fl = {f[0]: f for f in inst.fields}
    for name in ("Reference", "Value"):
        f = fl.get(name)
        val = ref if name == "Reference" else (inst.value if part is None else part.value)
        if f is None:
            L.append(_prop(name, val, inst.pos[0], inst.pos[1], ang, hide=True, off=off))
        else:
            L.append(_prop(name, val, f[2], f[3], ang, f[6], _mirror_just(f[4], inst.rot, inst.mirror), f[5],
                           off))
    L.append(_prop("Footprint", part.footprint if part else "", inst.pos[0], inst.pos[1], ang, hide=True, off=off))
    L.append(_prop("Datasheet", datasheet or "", inst.pos[0], inst.pos[1], ang, hide=True, off=off))
    L.append(_prop("Description", "", inst.pos[0], inst.pos[1], ang, hide=True, off=off))
    if part is not None:
        for k, v in part.fields.items():
            f = fl.get(k)
            if f is not None:
                L.append(_prop(k, v, f[2], f[3], ang, f[6], _mirror_just(f[4], inst.rot, inst.mirror), False,
                               off))
            else:
                L.append(_prop(k, v, inst.pos[0], inst.pos[1], ang, hide=True, off=off))
    nums = []
    for p in inst.model.pins:
        if p.unit in (0, inst.unit) and p.num not in nums:
            nums.append(p.num)
    for n in nums:
        L.append("\t\t(pin %s (uuid %s))" % (_q(n), _q(_uid(project, path, "pin", inst.key, ref, n))))
    L.append("\t\t(instances (project %s (path %s (reference %s) (unit %d))))" % (_q(project), _q(path), _q(ref),
                                                                                  inst.unit))
    L.append("\t)")
    return "\n".join(x for x in L if x is not None)


_LABEL_ANG = {(1, 0): (0, "left"), (0, -1): (90, "left"), (-1, 0): (180, "right"), (0, 1): (270, "right")}


def _title_block(dz, sheet_name):
    t = dz.title
    L = ["\t(title_block", "\t\t(title %s)" % _q("%s - %s" % (t.get("design", dz.project), sheet_name)),
         "\t\t(date %s)" % _q(t.get("date", "")), "\t\t(rev %s)" % _q(t.get("rev", "")),
         "\t\t(company %s)" % _q(t.get("company", ""))]
    comments = list(t.get("comments", []))
    comments.insert(0, "Sheet: %s" % sheet_name)
    for i, c in enumerate(comments[:9], start=1):
        L.append("\t\t(comment %d %s)" % (i, _q(c)))
    L.append("\t)")
    return "\n".join(L)


def _paper_for(w, h, want="auto"):
    for name in (["A4", "A3", "A2"] if want == "auto" else [want]):
        pw, ph = PAPERS[name]
        if w <= pw - 25.4 and h <= ph - 25.4 - TITLE_H:
            return name
    raise SchError("content %.0f x %.0f mm does not fit paper %s" % (w, h, want if want != "auto" else "A2"))


def _wrap(lines, width_chars):
    out = []
    for ln in lines:
        cur = ""
        for wd in ln.split(" "):
            if len(cur) + len(wd) + 1 > width_chars and cur:
                out.append(cur)
                cur = "    " + wd
            else:
                cur = (cur + " " + wd) if cur else wd
        out.append(cur)
    return out


def _text_sexp(project, path, key, s, x, y, size=FONT):
    return "\t(text %s (exclude_from_sim no) (at %s %s 0) (effects (font (size %s %s)) (justify left bottom)) (uuid %s))" % (
        _q(s), _f(x), _f(y), _f(size), _f(size), _q(_uid(project, path, "text", key)))


NOTE_WRAP = 150        # characters per note line at NOTE_FONT (~215 mm)
NOTE_PITCH = 3.175     # note line pitch (mm)


def _texts_of(sb):
    """(x0, x1, y, owner) of the horizontal texts a foreign collinear wire must keep clear of: labels (owner =
    their net) and power-symbol / PWR_FLAG values (owner = the rail)."""
    out = []
    for lab in sb.labels:
        if lab["dir"][1] == 0 and not lab.get("on_wire"):
            bx = sb.label_box(lab["kind"], lab["net"], lab["pt"], lab["dir"])
            out.append((bx[0], bx[2], lab["pt"][1], lab["net"]))
    for inst in sb.psyms:
        for name, val, x, y, just, hidden, size in inst.fields:
            if name == "Value" and not hidden:
                bx = text_box(x, y, val, size, just)
                out.append((bx[0], bx[2], y, getattr(inst, "net", None) or val))
    return out


def drawing_metrics(wires, labels=(), texts=(), off=(0.0, 0.0)):
    """Readability numbers of one drawn sheet (page coordinates = local + off):
    crossings = a horizontal and a vertical wire crossing inside both runs (no junction there);
    near_collinear = two different nets (or a net and a label / power text) on one row / column with a gap
    below 5.08 mm, which reads as one continued run; rotated_labels = labels drawn vertically."""
    eps = 1e-3
    H, V = [], []
    for net, a, b in wires:
        if abs(a[1] - b[1]) < eps and abs(a[0] - b[0]) > eps:
            H.append((min(a[0], b[0]), max(a[0], b[0]), a[1], net))
        elif abs(a[0] - b[0]) < eps and abs(a[1] - b[1]) > eps:
            V.append((min(a[1], b[1]), max(a[1], b[1]), a[0], net))
    cross = sorted({(round(vx + off[0], 2), round(hy + off[1], 2)) for hx0, hx1, hy, hn in H
                    for vy0, vy1, vx, vn in V if hx0 + eps < vx < hx1 - eps and vy0 + eps < hy < vy1 - eps})
    near = []
    rows = H + [(t[0], t[1], snap(t[2]), t[3]) for t in texts if abs(t[2] - snap(t[2])) < 0.7]
    for axis, segs in (("row", rows), ("column", V)):
        lines = collections.defaultdict(list)
        for s0, s1, c, owner in segs:
            lines[round(c, 3)].append((s0, s1, owner))
        for c, lst in lines.items():
            lst.sort()
            for (a0, a1, an), (b0, b1, bn) in zip(lst, lst[1:]):
                gap = b0 - a1
                if an != bn and eps < gap < 5.08 - eps:
                    at = (round(a1 + off[0], 2), round(c + off[1], 2)) if axis == "row" else \
                        (round(c + off[0], 2), round(a1 + off[1], 2))
                    near.append({"axis": axis, "at": at, "gap": round(gap, 2), "between": [an, bn]})
    rot = sorted({l["net"] for l in labels if l["dir"][1] != 0})
    return {"crossings": len(cross), "crossing_points": cross, "near_collinear": near, "rotated_labels": rot}


LEGEND = ("Conventions: hierarchical label (arrow) = port to the root sheet; flag label = sheet-local net name "
          "(identical to the SKiDL source); rails and GND are power symbols; crossed-out symbol = DNP; "
          "fields: reference / value / SUPPLIER_PN.")


def _emit_sheet(dz, sb, file_uuid, path, counters):
    project = dz.project
    b = sb.bounds()
    notes = _wrap(sb.notes + [LEGEND], NOTE_WRAP)
    nh = NOTE_PITCH * len(notes) + 5.08
    w, h = b[2] - b[0], b[3] - b[1] + nh
    paper = _paper_for(max(w, 150.0), h, sb.plan.paper)
    pw, ph = PAPERS[paper]
    ox = snap(max((pw - w) / 2, 15.24) - b[0], 2.54)
    top, bot = 15.24 + nh, ph - 12.7 - TITLE_H             # centre the circuit in the free height as well
    oy = snap(top + max(0.0, (bot - top - (b[3] - b[1])) / 2) - b[1], 2.54)
    off = (ox, oy)
    L = ["(kicad_sch", "\t(version 20250114)", '\t(generator "eeschema")', '\t(generator_version "9.0")',
         "\t(uuid %s)" % _q(file_uuid), "\t(paper %s)" % _q(paper), _title_block(dz, sb.name)]
    libs = collections.OrderedDict()
    for inst in sb.insts + sb.psyms:
        libs.setdefault(inst.model.lib_id, inst.model.raw)
    L.append("\t(lib_symbols")
    for raw in libs.values():
        L.append(_indent(raw, 2))
    L.append("\t)")
    for i, s in enumerate(notes):
        L.append(_text_sexp(project, path, "note%d" % i, s, 15.24, 15.24 + NOTE_PITCH * i, NOTE_FONT))
    for k, (x, y, t) in enumerate(sb.plan.texts):
        L.append(_text_sexp(project, path, "heading%d" % k, t, x + ox, y + oy, NOTE_FONT))
    for p in sb.junctions:
        L.append("\t(junction (at %s %s) (diameter 0) (color 0 0 0 0) (uuid %s))" % (
            _f(p[0] + ox), _f(p[1] + oy), _q(_uid(project, path, "junction", p))))
    for p in sorted(set(sb.ncs)):
        L.append("\t(no_connect (at %s %s) (uuid %s))" % (_f(p[0] + ox), _f(p[1] + oy),
                                                        _q(_uid(project, path, "nc", p))))
    for net, a, c in sorted(sb.wires):
        L.append("\t(wire (pts (xy %s %s) (xy %s %s)) (stroke (width 0) (type default)) (uuid %s))" % (
            _f(a[0] + ox), _f(a[1] + oy), _f(c[0] + ox), _f(c[1] + oy), _q(_uid(project, path, "wire", net, a, c))))
    for lab in sb.labels:
        ang, just = _LABEL_ANG[lab["dir"]]
        x, y = lab["pt"][0] + ox, lab["pt"][1] + oy
        u = _q(_uid(project, path, "label", lab["net"], lab["pt"]))
        if lab["kind"] == "hier":
            L.append("\t(hierarchical_label %s (shape %s) (at %s %s %s) %s (uuid %s))" % (
                _q(lab["net"]), lab["shape"], _f(x), _f(y), ang, _effects(FONT, just), u))
        else:
            L.append("\t(global_label %s (shape %s) (at %s %s %s) (fields_autoplaced yes) %s (uuid %s) "
                     "(property \"Intersheetrefs\" \"${INTERSHEET_REFS}\" (at %s %s 0) %s))" % (
                         _q(lab["net"]), lab["shape"], _f(x), _f(y), ang, _effects(FONT, just), u, _f(x), _f(y),
                         _effects(1.0, just, True)))
    for inst in sb.insts:
        part = inst.part
        ds = inst.model.props.get("Datasheet", ("", None))[0]
        L.append(_symbol_sexp(inst, project, path, off, inst.ref, part.dnp, part.in_bom, part, ds))
    for inst in sb.psyms:
        if inst.ref == "#FLG":
            counters["flg"] += 1
            ref = "#FLG%02d" % counters["flg"]
        else:
            counters["pwr"] += 1
            ref = "#PWR%03d" % counters["pwr"]
        L.append(_symbol_sexp(inst, project, path, off, ref))
    L.append("\t(embedded_fonts no)")
    L.append(")")
    return "\n".join(L) + "\n", paper, off


# =========================================================================================== root

ROOT_PITCH = 5.08       # sheet-pin pitch on the root: room for a net label above each wire


def _root_specs(dz, positions=None, hub=None, label_sheets=()):
    """Sheet symbols: position from `positions` {sheet name: (x, y)} or plan-order rows; each inter-sheet net
    becomes a pin on the edge that faces its partner sheets, ordered by the partners' height. Pins of the `hub`
    sheet whose net is wired to exactly one other sheet take that sheet's pin row (straight wires); the hub grows
    to cover them. Nets with >= 3 sheet endpoints or touching a `label_sheets` block are joined by labels only."""
    positions = positions or {}
    names = [sp.name for sp in dz.sheets]
    for k in positions:
        if k not in names:
            raise SchError("root_positions names an unknown sheet %r" % k)
    if hub is not None and hub not in names:
        raise SchError("root_hub names an unknown sheet %r" % hub)
    for k in label_sheets:
        if k not in names:
            raise SchError("root_label_sheets names an unknown sheet %r" % k)
    lab_idx = {i for i, n in enumerate(names) if n in set(label_sheets)}
    dz.root_label_nets = {n for n in dz.inter if len(dz.net_sheets[n]) >= 3 or dz.net_sheets[n] & lab_idx}
    specs = []
    for i, sp in enumerate(dz.sheets):
        nets = [n for n in sorted(dz.inter) if i in dz.net_sheets[n]]
        specs.append({"i": i, "sp": sp, "nets": nets})
    # provisional sizes for the automatic grid
    for s in specs:
        n = len(s["nets"])
        s["w"] = max(38.1, math.ceil((max([text_w(x) for x in s["nets"]] or [0]) * 2 + 7.62) / 2.54) * 2.54,
                     math.ceil((text_w(s["sp"].name) + 5.08) / 2.54) * 2.54)
        s["h"] = max(15.24, (n + 1) * ROOT_PITCH)
    x = y = row_h = 0.0
    for k, s in enumerate(specs):
        if s["sp"].name in positions:
            s["x"], s["y"] = positions[s["sp"].name]
            continue
        if k and k % 5 == 0:
            x, y, row_h = 0.0, y + row_h + 30.48, 0.0
        s["x"], s["y"] = snap(x + 30.48, 2.54), snap(y, 2.54)
        x = s["x"] + s["w"] + 30.48
        row_h = max(row_h, s["h"])
    by_i = {s["i"]: s for s in specs}
    for s in specs:
        cx = s["x"] + s["w"] / 2
        pins = []
        for net in s["nets"]:
            others = [by_i[o] for o in dz.net_sheets[net] if o != s["i"]]
            ox_ = sum(o["x"] + o["w"] / 2 for o in others) / len(others)
            oy_ = sum(o["y"] + o["h"] / 2 for o in others) / len(others)
            pins.append((net, "R" if ox_ > cx else "L", dz.shape_of(net, s["i"]), oy_))
        s["left"] = sorted([p for p in pins if p[1] == "L"], key=lambda p: (p[3], p[0]))
        s["right"] = sorted([p for p in pins if p[1] == "R"], key=lambda p: (p[3], p[0]))
        lw = max([text_w(p[0]) for p in s["left"]] or [0])
        rw = max([text_w(p[0]) for p in s["right"]] or [0])
        s["w"] = max(38.1, math.ceil((lw + rw + 7.62) / 2.54) * 2.54,
                     math.ceil((text_w(s["sp"].name) + 5.08) / 2.54) * 2.54)
        s["h"] = max(15.24, (max(len(s["left"]), len(s["right"])) + 1) * ROOT_PITCH)
        s["rows"] = {}
        for side in ("left", "right"):
            for k, p in enumerate(s[side]):
                s["rows"][p[0]] = snap(s["y"] + ROOT_PITCH * (k + 1))
    if hub is not None:
        hs = by_i[names.index(hub)]
        rows = {}
        for side in ("left", "right"):
            fixed, free = [], []
            for p in list(hs[side]):
                partners = [o for o in dz.net_sheets[p[0]] if o != hs["i"]]
                if p[0] not in dz.root_label_nets and len(partners) == 1:
                    fixed.append((by_i[partners[0]]["rows"][p[0]], p))
                else:
                    free.append(p)
            fixed.sort(key=lambda t: t[0])
            for (ya, pa), (yb, pb) in zip(fixed, fixed[1:]):
                if yb - ya < ROOT_PITCH - 1e-6:
                    raise SchError("root hub %s: pins %s and %s would share a row (%.2f / %.2f mm): move their "
                                   "partner sheets apart" % (hub, pa[0], pb[0], ya, yb))
            for y_, p in fixed:
                rows[p[0]] = y_
            top0 = min([hs["y"]] + [y_ - ROOT_PITCH for y_, _ in fixed])
            used = [y_ for y_, _ in fixed]
            k = 0
            for p in free:                      # label-only / multi-partner pins fill the gaps between the wired rows
                while True:
                    k += 1
                    cand = snap(top0 + ROOT_PITCH * k)
                    if all(abs(cand - u) >= ROOT_PITCH - 1e-6 for u in used):
                        break
                rows[p[0]] = cand
                used.append(cand)
            hs[side] = sorted(list(hs[side]), key=lambda p: rows[p[0]])
        top = min([hs["y"]] + [y_ - ROOT_PITCH for y_ in rows.values()])
        hs["y"] = snap(top, 2.54) if abs(top - hs["y"]) > 1e-6 else hs["y"]
        hs["h"] = max(15.24, max(rows.values()) + ROOT_PITCH - hs["y"])
        hs["rows"] = rows
    return specs


def _rails_by_sheet(dz):
    rails = collections.defaultdict(lambda: {"src": set(), "use": set()})
    for net in dz.power:
        for i in dz.net_sheets.get(net, ()):
            rails[i]["use"].add(net)
        for s, t in dz.pin_types(net):
            if t == "power_out":
                rails[s]["src"].add(net)
    for i, nets in dz.flags_on.items():
        for net in nets:
            if net in dz.power:
                rails[i]["src"].add(net)
    for r in rails.values():
        r["use"] -= r["src"]
    return rails


def _power_tree(dz, spec):
    """Validated power-tree drawing: nodes = part groups (boxes), edges = rails (arrows). Every edge's rail must
    be on a pin of both end groups and every non-ground rail must be drawn (fail loud otherwise).
    spec: {"at": (x, y), "pitch": (dx, dy), "title": str, "nodes": {id: {"at": (col, row), "refs": [...],
    "role": str}}, "edges": [(from, to, rail[, {"both": bool, "exit": fraction of the box width}])]}"""
    nodes, edges = spec["nodes"], spec["edges"]
    page = {i: i + 2 for i in range(len(dz.sheets))}
    boxes = {}
    for nid, nd in nodes.items():
        for r in nd["refs"]:
            if r not in dz.parts:
                raise SchError("power tree node %s: unknown part %s" % (nid, r))
        sh = []
        for r in nd["refs"]:
            si = dz.sheet_of[r]
            if si not in sh:
                sh.append(si)
        lines = ["%s %s" % (" + ".join(nd["refs"]), dz.parts[nd["refs"][-1]].value), nd.get("role", ""),
                 "p.%s" % ", ".join("%d %s" % (page[si], dz.sheets[si].name) for si in sh)]
        boxes[nid] = {"lines": [ln for ln in lines if ln], "at": nd["at"]}
    drawn = set()
    for e in edges:
        a, b, rail = e[:3]
        if a not in nodes or b not in nodes:
            raise SchError("power tree edge %s -> %s: unknown node" % (a, b))
        for nid in (a, b):
            if not any(dz.parts[r].pins.get(k) == rail for r in nodes[nid]["refs"] for k in dz.parts[r].pins):
                raise SchError("power tree edge %s -> %s (%s): %s has no pin on %s" % (a, b, rail, nid, rail))
        drawn.add(rail)
    missing = sorted(n for n in dz.power if not _is_ground(n) and n not in drawn)
    if missing:
        raise SchError("power tree does not draw the rails %s" % missing)
    wmax = max(text_w(ln, FONT) for bx in boxes.values() for ln in bx["lines"])
    bw = math.ceil((wmax + 2.54) / 1.27) * 1.27
    bh = 2.54 * 3 + 1.27
    x0, y0 = spec["at"]
    dx, dy = spec["pitch"]
    if dx < bw + 12.7:
        raise SchError("power tree column pitch %.1f mm < box width %.1f mm + 12.7 mm for the arrow" % (dx, bw))
    for bx in boxes.values():
        c, r = bx["at"]
        bx["box"] = (x0 + c * dx, y0 + r * dy, x0 + c * dx + bw, y0 + r * dy + bh)
    polys, texts = [], []
    texts.append((spec.get("title", "Power tree"), x0, y0 - 3.81, NOTE_FONT))
    for bx in boxes.values():
        b = bx["box"]
        polys.append([(b[0], b[1]), (b[2], b[1]), (b[2], b[3]), (b[0], b[3]), (b[0], b[1])])
        for k, ln in enumerate(bx["lines"]):
            texts.append((ln, b[0] + 1.27, b[1] + 2.54 * (k + 1), FONT))

    def head(tip, d):
        px, py = -d[1], d[0]
        return [(tip[0] - d[0] * 1.9 + px * 0.9, tip[1] - d[1] * 1.9 + py * 0.9), tip,
                (tip[0] - d[0] * 1.9 - px * 0.9, tip[1] - d[1] * 1.9 - py * 0.9)]
    for e in edges:
        a, b, rail = e[:3]
        opt = e[3] if len(e) > 3 else {}
        A, B = boxes[a]["box"], boxes[b]["box"]
        acy, bcy = (A[1] + A[3]) / 2, (B[1] + B[3]) / 2
        if abs(acy - bcy) < 1e-6 and B[0] > A[2]:                        # same row, left -> right
            pts = [(A[2], acy), (B[0], bcy)]
            lab = (A[2] + 1.27, acy - 0.8)
        elif abs(A[0] - B[0]) < 1e-6:                                     # same column: straight down / up
            fx = A[0] + bw * opt.get("exit", 0.5)
            pts = [(fx, A[3]), (fx, B[1])] if B[1] > A[3] else [(fx, A[1]), (fx, B[3])]
            lab = (fx + 1.27, (pts[0][1] + pts[1][1]) / 2 + 0.6)
        else:                                                             # down from A, then right into B
            fx = A[0] + bw * opt.get("exit", 0.5)
            if B[1] > A[3]:
                pts = [(fx, A[3]), (fx, bcy), (B[0], bcy)]
            else:
                pts = [(fx, A[1]), (fx, bcy), (B[0], bcy)]
            lab = (fx + 1.27, bcy - 0.8)
        polys.append(pts)
        d = (pts[-1][0] - pts[-2][0], pts[-1][1] - pts[-2][1])
        n = math.hypot(*d)
        polys.append(head(pts[-1], (d[0] / n, d[1] / n)))
        if opt.get("both"):
            d = (pts[0][0] - pts[1][0], pts[0][1] - pts[1][1])
            n = math.hypot(*d)
            polys.append(head(pts[0], (d[0] / n, d[1] / n)))
        texts.append((rail, lab[0], lab[1], NOTE_FONT))
    allpts = [p for pl in polys for p in pl] + [(t[1], t[2] - NOTE_FONT * 1.2) for t in texts] + \
        [(t[1] + text_w(t[0], t[3]), t[2]) for t in texts]
    return {"polys": polys, "texts": texts, "box": box_of(allpts),
            "nodes": {k: v["lines"] for k, v in boxes.items()}, "edges": [list(e[:3]) for e in edges]}


class _RootBuild(_SheetBuild):
    """The root sheet: sheet symbols are the obstacles, sheet pins the connection points; two-sheet nets are
    wired by the same router (a run longer than LONG gets a label at each end instead) and every piece of a net
    carries one local label ON its wire, so KiCad names the net "/NET"; label-only nets get a short stub and a
    local label at every sheet pin."""
    LONG = 150.0

    def __init__(self, dz, specs, rails, tree=None):
        plan = SheetPlan("root", "", [])
        super().__init__(dz, plan, -1)
        self.specs, self.rails, self.extra_conn, self.rail_texts = specs, rails, [], []
        self.label_kind = "local"
        self.terms = collections.defaultdict(list)
        self.label_joins = 0
        self.tree = tree

    def build(self):
        boxes = [("power tree", grow(self.tree["box"], 2.54))] if self.tree else []
        for s in self.specs:                    # sheet symbol + its name, file and rails texts
            nl = len(self.rail_lines(s))
            boxes.append((s["sp"].name, (s["x"] - 1.27, s["y"] - 3.81, s["x"] + s["w"] + 1.27,
                                         s["y"] + s["h"] + 3.81 + 2.2 * nl)))
        for i, (na, ba) in enumerate(boxes):
            for nb, bb in boxes[i + 1:]:
                if overlap(ba, bb):
                    raise SchError("root: %s overlaps %s (root_positions / power_tree 'at')" % (na, nb))
        if self.tree:
            self.occupy(grow(self.tree["box"], 2.54), "body", "power_tree")
        self.label_only = []
        for s in self.specs:
            x0, y0, w, h = s["x"], s["y"], s["w"], s["h"]
            self.occupy((x0 - 0.5, y0 - 0.5, x0 + w + 0.5, y0 + h + 0.5), "body", "sheet:%d" % s["i"])
            self.occupy(grow(text_box(x0, y0 - 1.6, s["sp"].name, FONT, "left"), 0.3), "field", "sn:%d" % s["i"])
            self.occupy(grow(text_box(x0, y0 + h + 1.4, s["sp"].file, 1.0, "left"), 0.3), "field", "sf:%d" % s["i"])
            rl = self.rail_lines(s)
            for j, ln in enumerate(rl):
                tx, ty = x0, y0 + h + 4.45 + 2.2 * j
                self.rail_texts.append((s["i"], j, ln, tx, ty))
                self.occupy(grow(text_box(tx, ty - 0.6, ln, 1.1, "left"), 0.3), "field", "rt:%d" % s["i"])
            s["pins_xy"] = []
            for side, pins in (("L", s["left"]), ("R", s["right"])):
                for net, _, shape, _y in pins:
                    pt = (snap(x0 if side == "L" else x0 + w), snap(s["rows"][net]))
                    out = (-1, 0) if side == "L" else (1, 0)
                    s["pins_xy"].append((net, shape, pt, side))
                    corr = "corr:sheet%d:%s" % (s["i"], net)
                    self.extra_conn.append((pt, net, out))
                    if net in self.dz.root_label_nets:
                        self._label_only(s, net, pt, out)
                        continue
                    self.nodes.append((pt, net, out, "sheet:%d" % s["i"], corr))
                    self.occupy(grow(box_of([pt, _add(pt, out, 2.54)]), 0.5), "corr", corr)
        self.route_all()
        self.tree_labels()
        self.finish()
        return self

    def rail_lines(self, s):
        """'rails out / in' text under a sheet symbol, wrapped at the symbol width."""
        r = self.rails.get(s["i"], {"src": set(), "use": set()})
        rl = []
        for head, nets in (("rails out: ", sorted(r["src"])), ("rails in: ", sorted(r["use"]))):
            cur = head
            for k, n in enumerate(nets):
                piece = n + ("," if k < len(nets) - 1 else "")
                if cur != head and text_w(cur + " " + piece, 1.1) > max(s["w"], 38.1):
                    rl.append(cur)
                    cur = "    " + piece
                else:
                    cur = cur + ("" if cur == head else " ") + piece
            if nets:
                rl.append(cur)
        return rl

    def _label_only(self, s, net, pt, out):
        """5.08 mm stub straight out of the sheet pin, local label at its end (text pointing away)."""
        e = _add(pt, out, 5.08)
        self.stubs.append((net, pt, e))
        self.labels.append({"kind": "local", "net": net, "pt": e, "dir": tuple(out), "shape": "passive",
                            "on_wire": True})
        self.occupy(_seg_box(pt, e, True), "stub", "lo:%s:%d" % (net, s["i"]))
        self.occupy(text_box(e[0], e[1] - 1.0, net, FONT, "left" if out[0] > 0 else "right"), "label",
                    "lab:%s:%d" % (net, s["i"]))
        self.label_only.append((net, s["sp"].name))

    def _label_on_tree(self, net, kind, comp=None, horiz_only=False):
        """Root: a local label sits ON a horizontal wire of the net (text above it, no stub), else a stub."""
        R = self.R
        comp = comp or R.net_cells(net)
        w = int(math.ceil((text_w(net, FONT) + 0.6) / GRID)) + 1
        best = None
        for a, b in R.segs[net]:
            if a[1] != b[1] or a not in comp:
                continue
            x0, x1 = min(a[0], b[0]), max(a[0], b[0])
            for x in range(x0 + 1, x1 - 1):
                if x + w > x1 + 6:
                    break
                cells = [(xx, a[1] - dy) for xx in range(x, x + w) for dy in (1, 2)]
                if all(self._free_cell(c) for c in cells):
                    score = abs(x - x0)
                    if best is None or score < best[0]:
                        best = (score, (x, a[1]), cells)
                    break
        if best is None:
            return super()._label_on_tree(net, kind, comp, horiz_only)
        _, anchor, cells = best
        for c in cells:
            R.blocked.add(c)
        a_mm = (snap(anchor[0] * GRID), snap(anchor[1] * GRID))
        self.labels.append({"kind": kind, "net": net, "pt": a_mm, "dir": (1, 0), "shape": "passive",
                            "on_wire": True})
        self.occupy(text_box(a_mm[0], a_mm[1] - 1.0, net, FONT, "left"), "label", "lab:" + net)
        return True


def _poly_sexp(project, path, key, pts, width=0.254):
    return "\t(polyline (pts %s) (stroke (width %s) (type default)) (uuid %s))" % (
        " ".join("(xy %s %s)" % (_f(x), _f(y)) for x, y in pts), _f(width), _q(_uid(project, path, "poly", key)))


def _emit_root(dz, root_uuid, sheet_uuids, positions=None, hub=None, label_sheets=(), power_tree=None):
    project = dz.project
    path = "/" + root_uuid
    specs = _root_specs(dz, positions, hub, label_sheets)
    tree = _power_tree(dz, power_tree) if power_tree else None
    rb = _RootBuild(dz, specs, _rails_by_sheet(dz), tree).build()
    b = rb.bounds()
    notes = _wrap(list(dz.root_notes), 235)
    nh = NOTE_PITCH * len(notes) + 7.62
    w, h = b[2] - b[0], b[3] - b[1] + nh
    drawn = [o.box for o in rb.obs if o.kind != "corr"] + [box_of([a, c]) for _, a, c in rb.wires]

    def place(paper):
        """offset on `paper` if the drawing fits the frame and stays clear of the title block, else None. The root
        may use the full height beside the title block (sub-sheets keep the whole bottom strip free)."""
        pw, ph = PAPERS[paper]
        if max(w, 150.0) > pw - 25.4 or h > ph - 25.4:
            return None
        ox_ = snap(max((pw - w) / 2, 15.24) - b[0], 2.54)
        oy_ = snap(15.24 + nh - b[1], 2.54)
        tb = (pw - 10.0 - 112.0, ph - 10.0 - 35.0, pw, ph)       # KiCad title block + frame margin
        if any(overlap((d[0] + ox_, d[1] + oy_, d[2] + ox_, d[3] + oy_), tb) for d in drawn):
            return None
        return ox_, oy_
    for paper in ("A4", "A3", "A2"):
        off = place(paper)
        if off:
            break
    else:
        raise SchError("root drawing %.0f x %.0f mm does not fit A2" % (w, h))
    pw, ph = PAPERS[paper]
    ox, oy = off
    L = ["(kicad_sch", "\t(version 20250114)", '\t(generator "eeschema")', '\t(generator_version "9.0")',
         "\t(uuid %s)" % _q(root_uuid), "\t(paper %s)" % _q(paper), _title_block(dz, "Root: block diagram"),
         "\t(lib_symbols)"]
    for i, s in enumerate(notes):
        L.append(_text_sexp(project, path, "rootnote%d" % i, s, 15.24, 15.24 + NOTE_PITCH * i, NOTE_FONT))
    for s in specs:
        i, sp = s["i"], s["sp"]
        x0, y0 = s["x"] + ox, s["y"] + oy
        L += ["\t(sheet", "\t\t(at %s %s)" % (_f(x0), _f(y0)), "\t\t(size %s %s)" % (_f(s["w"]), _f(s["h"])),
              "\t\t(exclude_from_sim no)", "\t\t(in_bom yes)", "\t\t(on_board yes)", "\t\t(dnp no)",
              "\t\t(fields_autoplaced yes)", "\t\t(stroke (width 0.1524) (type solid))",
              "\t\t(fill (color 0 0 0 0.0000))", "\t\t(uuid %s)" % _q(sheet_uuids[i]),
              _prop("Sheetname", sp.name, x0, y0 - 0.7, 0, FONT, "left bottom"),
              _prop("Sheetfile", sp.file, x0, y0 + s["h"] + 0.6, 0, 1.0, "left top")]
        for net, shape, pt, side in s["pins_xy"]:
            ang, just = (180, "left") if side == "L" else (0, "right")
            L.append("\t\t(pin %s %s (at %s %s %s) (uuid %s) %s)" % (
                _q(net), shape, _f(pt[0] + ox), _f(pt[1] + oy), ang, _q(_uid(project, path, "spin", i, net)),
                _effects(FONT, just)))
        L.append("\t\t(instances (project %s (path %s (page %s))))" % (_q(project), _q(path), _q(str(i + 2))))
        L.append("\t)")
    for i, j, ln, tx, ty in rb.rail_texts:
        L.append(_text_sexp(project, path, "rails%d_%d" % (i, j), ln, tx + ox, ty + oy, 1.1))
    if tree:
        for k, pts in enumerate(tree["polys"]):
            L.append(_poly_sexp(project, path, "tree%d" % k, [(x + ox, y + oy) for x, y in pts]))
        for k, (t, x, y, size) in enumerate(tree["texts"]):
            L.append(_text_sexp(project, path, "treetext%d" % k, t, x + ox, y + oy, size))
    for p in rb.junctions:
        L.append("\t(junction (at %s %s) (diameter 0) (color 0 0 0 0) (uuid %s))" % (
            _f(p[0] + ox), _f(p[1] + oy), _q(_uid(project, path, "junction", p))))
    for net, a, c in sorted(rb.wires):
        L.append("\t(wire (pts (xy %s %s) (xy %s %s)) (stroke (width 0) (type default)) (uuid %s))" % (
            _f(a[0] + ox), _f(a[1] + oy), _f(c[0] + ox), _f(c[1] + oy), _q(_uid(project, path, "wire", net, a, c))))
    for lab in rb.labels:
        ang, just = _LABEL_ANG[lab["dir"]]
        L.append("\t(label %s (at %s %s %s) %s (uuid %s))" % (
            _q(lab["net"]), _f(lab["pt"][0] + ox), _f(lab["pt"][1] + oy), ang, _effects(FONT, just + " bottom"),
            _q(_uid(project, path, "label", lab["net"], lab["pt"]))))
    L += ['\t(sheet_instances (path "/" (page "1")))', "\t(embedded_fonts no)", ")"]
    ports, issues = dz.port_report()
    rep = {"wires": len(rb.wires), "labels": len(rb.labels), "label_joins": rb.label_joins,
           "label_only_nets": sorted(dz.root_label_nets), "long_or_unrouted": rb.fallback_labels,
           "drawing": drawing_metrics(rb.wires, [l for l in rb.labels if not l.get("on_wire")], (), (ox, oy)),
           "port_shapes": ports, "port_shape_issues": issues,
           "power_tree": {"nodes": tree["nodes"], "edges": tree["edges"]} if tree else None}
    return "\n".join(L) + "\n", paper, specs, rep


# =========================================================================================== project files

def _kicad_pro(project, kicad_template, sheet_list, rule_changes, text_vars):
    pro = json.loads(pathlib.Path(kicad_template).read_text(encoding="utf-8")) if kicad_template else {}
    pro.setdefault("meta", {})["filename"] = project + ".kicad_pro"
    erc = pro.setdefault("erc", {})
    erc.setdefault("erc_exclusions", [])
    erc.setdefault("meta", {"version": 0})
    erc.setdefault("rule_severities", {}).update({k: v["severity"] for k, v in rule_changes.items()})
    pro["sheets"] = [[u, n] for u, n in sheet_list]
    pro["text_variables"] = dict(text_vars)
    pro["echoes_sch_hier"] = {"generated_by": SYS_REL + "/pcbsys/sch_hier.py",
                              "erc_rule_changes": rule_changes}
    return json.dumps(pro, indent=2) + "\n"


def _lib_file(lib):
    L = ["(kicad_symbol_lib", "\t(version 20241209)", '\t(generator "pcbsys_sch_hier")', '\t(generator_version "9.0")']
    for lib_id, rec in lib.local.items():
        raw = re.sub(r'^\(symbol\s+"(?:[^"\\]|\\.)*"', "(symbol %s" % _q(lib_id.split(":", 1)[1]), rec["raw"], count=1)
        L.append(_indent(raw, 1))
    L.append(")")
    return "\n".join(L) + "\n"


# =========================================================================================== build

ERC_RULE_CHANGES = {
    "global_label_dangling": {
        "severity": "ignore",
        "reason": ("sheet-local nets carry ONE global label so that every KiCad net name equals the SKiDL source "
                   "name (a local label in a sub-sheet would be named /<sheet>/NET); KiCad reports each such "
                   "single-use label. The pin-for-pin netlist proof (source manifest == KiCad schematic netlist, "
                   "pcbsys.connectivity) replaces this check: a mistyped or dangling label changes a pin's net "
                   "name and fails that proof.")}}


def build(out_dir, project, parts, sheets, power, supply_nets=(), lib_paths=None, local_lib=None,
          placeholders=None, pin_types=None, title=None, root_notes=(), kicad_template=None, fp_lib_paths=None,
          root_positions=None, root_hub=None, root_label_sheets=(), port_roles=None, passive_sheets=(),
          power_tree=None):
    """Write the hierarchical schematic project into out_dir. Returns the build report (dict).

    parts: {ref: Part}; sheets: [SheetPlan]; power: {net: power lib_id}; supply_nets: nets that may get a
    PWR_FLAG; lib_paths: {nickname:.kicad_sym}; placeholders: {lib_id: {"pins": [(num, name, ktype)],
    "ref_prefix", "sides", "description", "reason", optional "graphic_from": "<lib>:<symbol>" (stock drawing inside
    the placeholder rectangle, pins keep their connection points; see _placeholder_graphic; None = plain
    rectangle)}}, any other key is a SchError; pin_types: {lib_id: {"types": {num: ktype}, "reason"}};
    title: {design, date, rev, company, comments}; fp_lib_paths: {nickname: uri} for the project fp-lib-table;
    root_positions {sheet: (x, y)}, root_hub (sheet whose pins follow their partners' rows), root_label_sheets
    (sheets joined by labels only); port_roles {sheet: {net: shape}} and passive_sheets (port directions, see
    _Design.set_ports); power_tree (see _power_tree)."""
    _sw()
    out_dir = pathlib.Path(out_dir)
    local_lib = local_lib or (project + "_local")
    if kicad_template is None and os.environ.get("KICAD9_SYMBOL_DIR"):
        t = pathlib.Path(os.environ["KICAD9_SYMBOL_DIR"]).parent / "template" / "kicad.kicad_pro"
        kicad_template = t if t.is_file() else None
    lib = SymbolLib(lib_paths or {}, local_lib)
    repl = {}
    for lid, spec in (placeholders or {}).items():
        unknown = sorted(set(spec) - PLACEHOLDER_KEYS)
        if unknown:
            raise SchError("placeholder %s: unknown spec keys %s (known: %s)" % (lid, unknown, sorted(PLACEHOLDER_KEYS)))
        repl[lid] = lib.add_placeholder(lid.split(":", 1)[1], spec["pins"], spec.get("ref_prefix", "U"),
                                        spec.get("sides"), spec.get("description", ""), spec.get("reason", ""),
                                        graphic_from=spec.get("graphic_from"))
    for lid, spec in (pin_types or {}).items():
        if lid in repl:
            raise SchError("%s is both a placeholder and a typed copy" % lid)
        repl[lid] = lib.add_typed_copy(lid, spec["types"], spec["reason"], spec.get("strip_texts", ()))
    used = {p.lib_id for p in parts.values()}
    unused = sorted(set(repl) - used)
    if unused:
        raise SchError("placeholders / pin_types given for symbols no part uses: %s" % unused)
    dz = _Design(project, parts, sheets, power, supply_nets, lib, dict(title or {}), root_notes)
    for r, p in parts.items():
        dz.lib_id_of[r] = repl.get(p.lib_id, p.lib_id)
    dz.set_ports(port_roles, passive_sheets)
    dz.plan_flags()
    builds = [_SheetBuild(dz, sp, i).build() for i, sp in enumerate(sheets)]
    root_uuid = _uid(project, "root")
    sheet_uuids = [_uid(project, "sheet", sp.file) for sp in sheets]
    out_dir.mkdir(parents=True, exist_ok=True)
    counters = collections.Counter()
    report = {"project": project, "sheets": [], "local_symbols": {}, "erc_rule_changes": ERC_RULE_CHANGES,
              "pwr_flags": dz.flag_nets, "files": []}
    for i, (sp, sb) in enumerate(zip(sheets, builds)):
        text, paper, off = _emit_sheet(dz, sb, _uid(project, "file", sp.file),
                                       "/%s/%s" % (root_uuid, sheet_uuids[i]), counters)
        f = out_dir / sp.file
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8", newline="\n")
        report["files"].append(sp.file)
        report["sheets"].append({
            "name": sp.name, "file": sp.file, "page": i + 2, "paper": paper, "parts": len(sp.refs),
            "symbol_units": len(sb.insts), "power_symbols": sum(1 for p in sb.psyms if p.ref == "#PWR"),
            "pwr_flags": sum(1 for p in sb.psyms if p.ref == "#FLG"), "wires": len(sb.wires),
            "junctions": len(sb.junctions), "routed_connections": sb.routes,
            "hier_labels": sorted(l["net"] for l in sb.labels if l["kind"] == "hier"),
            "global_labels": sorted(l["net"] for l in sb.labels if l["kind"] == "global"),
            "unrouted_pins": sb.fallback_labels, "label_joins": sb.label_joins,
            "no_connects": len(set(sb.ncs)),
            "drawing": drawing_metrics(sb.wires, sb.labels, _texts_of(sb), off)})
    text, paper, specs, rrep = _emit_root(dz, root_uuid, sheet_uuids, root_positions, root_hub, root_label_sheets,
                                          power_tree)
    (out_dir / (project + ".kicad_sch")).write_text(text, encoding="utf-8", newline="\n")
    report["root"] = dict(rrep, file=project + ".kicad_sch", paper=paper, inter_sheet_nets=sorted(dz.inter),
                          sheet_pins=sum(len(s["left"]) + len(s["right"]) for s in specs))
    if lib.local:
        (out_dir / "lib").mkdir(exist_ok=True)
        (out_dir / "lib" / (local_lib + ".kicad_sym")).write_text(_lib_file(lib), encoding="utf-8", newline="\n")
        report["files"].append("lib/%s.kicad_sym" % local_lib)
    for lid, rec in lib.local.items():
        report["local_symbols"][lid] = {"source": rec["source"], "changes": rec["changes"], "reason": rec["reason"]}
        if rec.get("graphic_from"):
            report["local_symbols"][lid]["graphic_from"] = rec["graphic_from"]
    sym_rows = ['  (lib (name %s)(type "KiCad")(uri %s)(options "")(descr %s))' % (
        _q(local_lib), _q("${KIPRJMOD}/lib/%s.kicad_sym" % local_lib),
        _q("design-local symbols written by pcbsys/sch_hier.py"))] if lib.local else []
    (out_dir / "sym-lib-table").write_text("(sym_lib_table\n  (version 7)\n%s\n)\n" % "\n".join(sym_rows),
                                           encoding="utf-8", newline="\n")
    fp_rows = ['  (lib (name %s)(type "KiCad")(uri %s)(options "")(descr ""))' % (_q(k), _q(v))
               for k, v in (fp_lib_paths or {}).items()]
    (out_dir / "fp-lib-table").write_text("(fp_lib_table\n  (version 7)\n%s\n)\n" % "\n".join(fp_rows),
                                          encoding="utf-8", newline="\n")
    sheet_list = [(root_uuid, "Root")] + [(sheet_uuids[i], sp.name) for i, sp in enumerate(sheets)]
    tv = {"DESIGN": dz.title.get("design", project), "REV": dz.title.get("rev", "")}
    (out_dir / (project + ".kicad_pro")).write_text(
        _kicad_pro(project, kicad_template, sheet_list, ERC_RULE_CHANGES, tv), encoding="utf-8", newline="\n")
    report["files"] += [project + ".kicad_sch", project + ".kicad_pro", "sym-lib-table", "fp-lib-table"]
    return report
