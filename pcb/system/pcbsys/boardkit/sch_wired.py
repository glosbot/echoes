"""Readable, WIRED KiCad 9 schematic from a SKiDL circuit (kicad-sch-api 0.5.6 as the writer).

Rules (deterministic, no autoplacer):
  * every symbol sits at the position/rotation given by the circuit's schematic layout table
    (signal flow left -> right is the layout author's job; this module never moves a symbol);
  * nets listed in `power_symbols` get a power symbol per pin (2.54 mm stub, symbol pointing
    away from the pin) -- these are the ONLY name-carrying objects on the sheet;
  * every other net is drawn with real wires: pins sorted left->right and chained, each link an
    orthogonal route (straight, or L, or Z through a mid column/row) picked to avoid symbol
    bodies, foreign pins and other nets' wires; if no clean route exists it raises (fail loud);
  * PWR_FLAG symbols (ERC driver declarations) are drawn for `pwr_flags` nets;
  * unconnected pins get a no-connect flag; title block carries title/date/rev/source.
Pin geometry is computed here (kicad-sch-api 0.5.x rotates 90/270 deg symbols wrongly).
"""
import math
import os
import re

import kicad_sch_api as ksa
from kicad_sch_api.core.types import Point

GRID = 1.27
STUB = 2.54


def snap(v, g=GRID):
    return round(round(v / g) * g, 4)


_LIB_CACHE = {}


def _sexp(text):
    toks = re.findall(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()]+', text)
    stack, cur = [], []
    for t in toks:
        if t == "(":
            stack.append(cur)
            cur = []
        elif t == ")":
            done, cur = cur, stack.pop()
            cur.append(done)
        else:
            cur.append(t[1:-1] if t.startswith('"') else t)
    return cur[0]


def lib_symbol(lib_id):
    """Parse a KiCad library symbol (extends resolved): per-unit pins and body boxes (Y up).
    Returns {"pins": [(unit, number, x, y, angle, length)], "units": [1..n], "bbox": {unit: box}}.
    Unit 0 = graphics/pins common to all units; body style 2 (De Morgan) is ignored."""
    if lib_id in _LIB_CACHE:
        return _LIB_CACHE[lib_id]
    lib, name = lib_id.split(":")
    path = os.path.join(os.environ["KICAD9_SYMBOL_DIR"], lib + ".kicad_sym")
    tree = _sexp(open(path, encoding="utf-8").read())
    syms = {n[1]: n for n in tree if isinstance(n, list) and n and n[0] == "symbol"}
    sym = syms[name]
    ext = [n for n in sym if isinstance(n, list) and n and n[0] == "extends"]
    if ext:
        sym = syms[ext[0][1]]
    base = sym[1]
    pins, pts = [], {}

    def walk(node, unit, acc):
        for n in node:
            if not isinstance(n, list) or not n:
                continue
            if n[0] == "pin":
                at = [m for m in n if isinstance(m, list) and m[0] == "at"][0]
                ln = [m for m in n if isinstance(m, list) and m[0] == "length"]
                num = [m for m in n if isinstance(m, list) and m[0] == "number"][0][1]
                pins.append((unit, num, float(at[1]), float(at[2]),
                             float(at[3]) if len(at) > 3 else 0.0, float(ln[0][1]) if ln else 0.0))
                continue
            if n[0] in ("property", "text"):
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

    for sub in [n for n in sym if isinstance(n, list) and n and n[0] == "symbol"]:
        parts = sub[1][len(base) + 1:].split("_")
        unit, style = int(parts[0]), int(parts[1])
        if style == 2:
            continue
        acc = pts.setdefault(unit, [])
        walk(sub[2:], unit, acc)
    units = sorted({u for u in pts if u > 0} | {p[0] for p in pins if p[0] > 0}) or [1]
    bbox = {}
    for u in units:
        acc = pts.get(u, []) + pts.get(0, [])
        if acc:
            bbox[u] = (min(p[0] for p in acc), min(p[1] for p in acc),
                       max(p[0] for p in acc), max(p[1] for p in acc))
    res = {"pins": pins, "units": units, "bbox": bbox}
    _LIB_CACHE[lib_id] = res
    return res


def _xr(rot, x, y):
    """symbol-space vector (Y up) -> schematic vector (Y down), rotated CCW on screen by rot."""
    y = -y
    t = math.radians(rot or 0)
    c, s = round(math.cos(t)), round(math.sin(t))
    return x * c + y * s, -x * s + y * c


def body_box(pos, rot, lib_id, unit=1):
    """Body bbox of one unit in schematic coordinates (Y down)."""
    bb = lib_symbol(lib_id)["bbox"].get(unit)
    if bb is None:
        return None
    pts = [_xr(rot, x, y) for x in (bb[0], bb[2]) for y in (bb[1], bb[3])]
    return (round(pos[0] + min(p[0] for p in pts), 3), round(pos[1] + min(p[1] for p in pts), 3),
            round(pos[0] + max(p[0] for p in pts), 3), round(pos[1] + max(p[1] for p in pts), 3))


def lib_pin_geo(pos, rot, pin):
    """(connection point, outward unit vector, inner end) for a lib pin record at pos/rot."""
    _, _, x, y, ang, length = pin
    px, py = _xr(rot, x, y)
    a = math.radians(ang)
    dx, dy = _xr(rot, round(math.cos(a)), round(math.sin(a)))  # toward the body
    p = (round(pos[0] + px, 4), round(pos[1] + py, 4))
    return p, (-dx, -dy), (round(p[0] + dx * length, 4), round(p[1] + dy * length, 4))


def pin_unit(lib_id, num):
    for pin in lib_symbol(lib_id)["pins"]:
        if pin[1] == str(num):
            return pin
    return None


class Sheet:
    def __init__(self, project):
        self.sch = ksa.create_schematic(project)  # instance "project" must equal the.kicad_pro name
        self.comps = {}
        self.segs = []      # (net, (x1,y1), (x2,y2))
        self.pins = {}      # point -> net   (every connection point placed so far)
        self.bodies = {}    # ref -> (xmin, ymin, xmax, ymax)
        self.n_pwr = 0
        self.flipped = []
        self.lib_ids = {}
        self.rots = {}
        self.poses = {}

    # ---------- objects ----------
    def add_symbol(self, lib_id, ref, value, pos, rot, footprint="", props=None, in_bom=True,
                   unit=1, key=None):
        pos = (snap(pos[0]), snap(pos[1]))
        c = self.sch.components.add(lib_id, reference=ref, value=value, position=pos,
                                    footprint=footprint, rotation=rot, unit=unit)
        for k, v in (props or {}).items():
            c.add_property(k, v, hidden=True)
        if not in_bom:
            c.in_bom = False
        key = key or ref
        self.comps[key] = c
        self.lib_ids[key] = lib_id
        self.rots[key] = rot
        self.poses[key] = (pos, rot, unit)
        bx = body_box(pos, rot, lib_id, unit)
        if bx is not None:
            self.bodies[key] = bx
        return c

    def wire(self, net, a, b):
        if a == b:
            return
        self.sch.add_wire(a, b)
        self.segs.append((net, a, b))

    # ---------- geometry checks ----------
    @staticmethod
    def _on_seg(p, a, b, eps=1e-6):
        if abs(a[0] - b[0]) < eps:
            return abs(p[0] - a[0]) < eps and min(a[1], b[1]) - eps <= p[1] <= max(a[1], b[1]) + eps
        return abs(p[1] - a[1]) < eps and min(a[0], b[0]) - eps <= p[0] <= max(a[0], b[0]) + eps

    @staticmethod
    def _seg_hits_box(a, b, bx, eps=0.01):
        x1, x2 = sorted((a[0], b[0]))
        y1, y2 = sorted((a[1], b[1]))
        return x2 > bx[0] + eps and x1 < bx[2] - eps and y2 > bx[1] + eps and y1 < bx[3] - eps

    def _cost(self, net, path, own_refs):
        cost = 0
        for a, b in zip(path, path[1:]):
            if a == b:
                continue
            for ref, bx in self.bodies.items():
                if self._seg_hits_box(a, b, bx):
                    cost += 50 if ref not in own_refs else 20
            for p, n in self.pins.items():
                if n != net and self._on_seg(p, a, b):
                    cost += 1000                         # would short a foreign pin
            for n, c, d in self.segs:
                if n == net:
                    continue
                if (self._on_seg(a, c, d) or self._on_seg(b, c, d) or
                        self._on_seg(c, a, b) or self._on_seg(d, a, b)):
                    cost += 1000                         # touch/overlap = merge nets
                elif (a[0] == b[0]) != (c[0] == d[0]):   # perpendicular crossing (no junction)
                    h, v = ((a, b), (c, d)) if a[1] == b[1] else ((c, d), (a, b))
                    if (min(h[0][0], h[1][0]) < v[0][0] < max(h[0][0], h[1][0]) and
                            min(v[0][1], v[1][1]) < h[0][1] < max(v[0][1], v[1][1])):
                        cost += 3
            cost += 0.01 * (abs(a[0] - b[0]) + abs(a[1] - b[1]))
        return cost + 0.5 * (len(path) - 2)

    def route(self, net, pa, pb, own_refs):
        (a, da), (b, db) = pa, pb
        a1 = (snap(a[0] + da[0] * STUB), snap(a[1] + da[1] * STUB))
        b1 = (snap(b[0] + db[0] * STUB), snap(b[1] + db[1] * STUB))
        cands = [[a, b]] if (a[0] == b[0] or a[1] == b[1]) else []
        for s, e in ((a, b), (a1, b1)):
            core = [s, (e[0], s[1]), e], [s, (s[0], e[1]), e]
            for k in core:
                cands.append(([a] if s != a else []) + k + ([b] if e != b else []))
            for f in (0.25, 0.5, 0.75):
                mx = snap(s[0] + (e[0] - s[0]) * f, 2.54)
                my = snap(s[1] + (e[1] - s[1]) * f, 2.54)
                for k in ([s, (mx, s[1]), (mx, e[1]), e], [s, (s[0], my), (e[0], my), e]):
                    cands.append(([a] if s != a else []) + k + ([b] if e != b else []))
        best = min(cands, key=lambda p: self._cost(net, p, own_refs))
        c = self._cost(net, best, own_refs)
        if c >= 1000:
            raise RuntimeError(f"no clean schematic route for net {net} {a}->{b} (cost {c})")
        for u, v in zip(best, best[1:]):
            self.wire(net, u, v)
        return c

    def power(self, net, lib_id, p, out):
        """Stub out of the pin; sideways pins turn a corner so the symbol stands upright
        (GND hangs down, supplies point up). Only a pin facing against the symbol's natural
        direction gets a rotated symbol."""
        out = (round(out[0]), round(out[1]))
        nat = (0, 1) if lib_id == "power:GND" else (0, -1)
        mid = (snap(p[0] + out[0] * STUB), snap(p[1] + out[1] * STUB))
        self.wire(net, p, mid)
        rot = 0
        end = mid
        if out[1] == 0:                          # sideways pin -> corner
            end = (mid[0], snap(mid[1] + nat[1] * STUB))
            self.wire(net, mid, end)
        elif out != nat:                         # facing against the symbol: rotate it
            rot = 180
            self.flipped.append(net)
        self.n_pwr += 1
        c = self.sch.components.add(lib_id, reference=f"#PWR{self.n_pwr:03d}", value=net,
                                    position=end, rotation=rot)
        self.pins[end] = net
        return c


def write_wired_schematic(path, project, parts, lib_ids, layout, power_symbols, title_block,
                          pwr_flags=(), no_bom=(), paper="A4"):
    """parts: SKiDL Parts; layout: {ref: (x, y, rot)} plus {"#FLG:<net>": (x, y)}."""
    sh = Sheet(project)
    sh.sch.set_title_block(**title_block)
    sh.sch.set_paper_size(paper)
    pin_info = {}
    multi = set()
    for p in parts:
        lid = lib_ids[p.ref]
        x, y, rot = layout[p.ref][:3]
        units = lib_symbol(lid)["units"]
        if len(units) > 1:
            multi.add(p.ref)
        where = {}
        for u in units:   # every unit is placed; unit n defaults to 25.4 mm right of unit 1
            ux, uy, urot = (layout[f"{p.ref}.{u}"][:3] if f"{p.ref}.{u}" in layout
                            else (x + 25.4 * (u - 1), y, rot))
            key = p.ref if u == units[0] else f"{p.ref}.{u}"
            sh.add_symbol(lid, p.ref, str(p.value), (ux, uy), urot, p.footprint,
                          {"SUPPLIER_PN": p.fields["SUPPLIER_PN"]} if p.fields.get("SUPPLIER_PN") else None,
                          in_bom=p.ref not in no_bom, unit=u, key=key)
            where[u] = sh.poses[key]
        for pin in p.pins:
            rec = pin_unit(lid, pin.num)
            if rec is None:
                raise RuntimeError(f"{p.ref}.{pin.num} not in symbol {lid}")
            pos, rot_u, _ = where.get(rec[0], where[units[0]])   # unit-0 pins drawn on the first unit
            g = lib_pin_geo(pos, rot_u, rec)
            net = pin.net.name if (pin.net is not None and pin.is_connected()) else None
            pin_info[(p.ref, str(pin.num))] = (g[0], g[1], net)
            if net:
                sh.pins[g[0]] = net
    # PWR_FLAGs are schematic-only pseudo parts attached to a power net
    for key, val in layout.items():
        if key.startswith("#FLG:"):
            x, y = val
            net = key[5:]
            if net not in pwr_flags:
                continue
            rot = 0 if power_symbols[net] == "power:GND" else 180
            ref = f"#FLG{len([k for k in sh.comps if k.startswith('#FLG')]) + 1:02d}"
            pos = (snap(x), snap(y))
            c = sh.sch.components.add("power:PWR_FLAG", reference=ref, value="PWR_FLAG",
                                      position=pos, rotation=rot)
            sh.comps[ref] = c
            g = lib_pin_geo(pos, rot, pin_unit("power:PWR_FLAG", "1"))
            pin_info[(ref, "1")] = (g[0], g[1], net)
            sh.pins[g[0]] = net
    # 1) power symbols
    seen = set()
    for (ref, num), (pt, out, net) in sorted(pin_info.items()):
        if net in power_symbols and (pt, net) not in seen:
            seen.add((pt, net))
            sh.power(net, power_symbols[net], pt, out)
    # 2) wired nets, most-constrained (fewest pins) first
    nets = {}
    for (ref, num), (pt, out, net) in pin_info.items():
        if net and net not in power_symbols:
            nets.setdefault(net, {})
            nets[net].setdefault(pt, (pt, out, ref))  # stacked pins share one point
    report = {}
    for net in sorted(nets, key=lambda n: (len(nets[n]), n)):
        pts = sorted(nets[net].values(), key=lambda v: (v[0][0], v[0][1]))
        cost = 0
        for u, v in zip(pts, pts[1:]):
            cost += sh.route(net, (u[0], u[1]), (v[0], v[1]), {u[2], v[2]})
        report[net] = round(cost, 2)
    # 3) no-connects
    for (ref, num), (pt, out, net) in pin_info.items():
        if net is None and not ref.startswith("#"):
            sh.sch.no_connects.add(position=pt)
    # 4) final geometric self-check: no two different nets may touch
    for i, (n1, a, b) in enumerate(sh.segs):
        for n2, c, d in sh.segs[i + 1:]:
            if n1 != n2 and (sh._on_seg(a, c, d) or sh._on_seg(b, c, d) or
                             sh._on_seg(c, a, b) or sh._on_seg(d, a, b)):
                raise RuntimeError(f"wire of {n1} touches wire of {n2}: {a}-{b} / {c}-{d}")
    sh.sch.save(path)
    modes = {}
    for r in sh.comps:
        if r.startswith("#") or r not in sh.bodies or r in multi or "." in r:
            continue
        hint = layout[r][3] if len(layout[r]) > 3 else None
        pins = lib_symbol(sh.lib_ids[r])["pins"]
        if hint:
            modes[r] = hint
        elif len({pp[1] for pp in pins}) <= 2:
            outs = [lib_pin_geo(sh.poses[r][0], sh.poses[r][1], pp)[1] for pp in pins]
            modes[r] = "R" if all(abs(o[1]) > 0.5 for o in outs) else "TB"   # vertical pins -> beside
    tidy_fields(path, sh.bodies, modes)
    return {"wired_nets": report, "power_symbols": sh.n_pwr, "wires": len(sh.segs),
            "power_symbols_flipped": sh.flipped, "multi_unit_parts": sorted(multi)}


def _blocks(text, head):
    """yield (start, end) of every top-level-ish block beginning with `head`."""
    i = 0
    while True:
        i = text.find(head, i)
        if i < 0:
            return
        depth, j = 0, i
        while True:
            ch = text[j]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    break
            elif ch == '"':
                j = text.index('"', j + 1)
            j += 1
        yield i, j + 1
        i = j + 1


def tidy_fields(path, bodies, modes):
    """Readable field text, placed from the symbol's real body box.
    modes: R = right of body, L = left, T = above, TL/TR = beside the upper corner, BR = below right,
    TB = Reference above / Value below.
    Stored field angle is 90 for symbols rotated 90/270 (KiCad adds the symbol rotation),
    else 0, so every visible field reads horizontally."""
    text = open(path, encoding="utf-8").read()
    out, last = [], 0
    for a, b in _blocks(text, "\n\t(symbol\n\t\t(lib_id"):
        blk = text[a:b]
        ref = re.search(r'\(property "Reference" "([^"]+)"', blk)
        r = ref.group(1) if ref else None
        srot = re.search(r'\(lib_id "[^"]*"\)\s*\(at [-\d.]+ [-\d.]+ ([-\d.]+)\)', blk)
        srot = float(srot.group(1)) % 360 if srot else 0
        ang = 90 if srot in (90, 270) else 0
        blk = re.sub(r'(\(property "[^"]*" "[^"]*"\s*\(at [-\d.]+ [-\d.]+) [-\d.]+\)',
                     lambda m: f"{m.group(1)} {ang})", blk)
        if r in modes:
            x0, y0, x1, y1 = bodies[r]
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            md = modes[r]
            pos = {"R": {"Reference": (x1 + 1.27, cy - 1.27, "left"), "Value": (x1 + 1.27, cy + 1.27, "left")},
                   "L": {"Reference": (x0 - 1.27, cy - 1.27, "right"), "Value": (x0 - 1.27, cy + 1.27, "right")},
                   "T": {"Reference": (x0, y0 - 3.81, "left"), "Value": (x0, y0 - 1.27, "left")},
                   "TL": {"Reference": (x0 - 1.27, y0, "right"), "Value": (x0 - 1.27, y0 + 2.54, "right")},
                   "TR": {"Reference": (x1 + 1.27, y0, "left"), "Value": (x1 + 1.27, y0 + 2.54, "left")},
                   "BR": {"Reference": (cx + 1.27, y1 + 2.54, "left"), "Value": (cx + 1.27, y1 + 5.08, "left")},
                   "TB": {"Reference": (cx, y0 - 1.27, None), "Value": (cx, y1 + 2.54, None)}}[md]
            for fld, (x, y, just) in pos.items():
                if just and srot == 180:   # KiCad mirrors justification of 180-deg symbols
                    just = {"left": "right", "right": "left"}[just]
                m = re.search(r'\(property "%s" "[^"]*"\s*\(at [-\d.]+ [-\d.]+ [-\d.]+\)\s*\(effects\s*\(font\s*\(size [\d.]+ [\d.]+\)\s*\)(\s*\(justify[^)]*\))?' % fld, blk)
                if not m:
                    continue
                seg = m.group(0)
                seg2 = re.sub(r'\(at [-\d.]+ [-\d.]+ [-\d.]+\)', f"(at {x:.2f} {y:.2f} {ang})", seg, count=1)
                seg2 = re.sub(r'\s*\(justify[^)]*\)', "", seg2)
                if just:
                    seg2 += f"\n\t\t\t\t(justify {just})"
                blk = blk.replace(seg, seg2, 1)
        out.append(text[last:a])
        out.append(blk)
        last = b
    out.append(text[last:])
    open(path, "w", encoding="utf-8").write("".join(out))
