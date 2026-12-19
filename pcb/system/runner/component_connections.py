"""Source-checked pin overlays for one component on one native KiCad sheet.

The source manifest owns connectivity; sheet coordinates only locate existing
pins and wire runs. This is an overlay extractor, not a replacement for ERC or
the project's full native/source connectivity comparison. Buses and inherited
unresolved library symbols are rejected rather than guessed. No KiCad runtime
or third-party parser is needed.
"""
import hashlib
import json
import math
import pathlib
import re


class ConnectionDataError(ValueError):
    """Missing, stale, ambiguous or unsupported connection evidence."""


PAPER_MM = {
    "A5": (210, 148), "A4": (297, 210), "A3": (420, 297), "A2": (594, 420),
    "A1": (841, 594), "A0": (1189, 841), "A": (279.4, 215.9), "B": (431.8, 279.4),
    "C": (558.8, 431.8), "D": (863.6, 558.8), "E": (1117.6, 863.6),
    "USLetter": (279.4, 215.9), "USLegal": (355.6, 215.9), "USLedger": (431.8, 279.4),
}
TOKEN = re.compile(r'\s*(\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+)')
EPSILON = 0.000001  # mm; accepts serialized numeric rounding, never nearest-neighbor snapping


def _parse(text):
    stack, top, offset = [], [], 0
    current = top
    while offset < len(text):
        match = TOKEN.match(text, offset)
        if not match:
            if not text[offset:].strip():
                break
            raise ConnectionDataError("Invalid native schematic token at offset %s" % offset)
        token, offset = match.group(1), match.end()
        if token == "(":
            child = []
            current.append(child)
            stack.append(current)
            current = child
        elif token == ")":
            if not stack:
                raise ConnectionDataError("Unbalanced native schematic parentheses")
            current = stack.pop()
        else:
            try:
                current.append(json.loads(token) if token.startswith('"') else token)
            except ValueError as exc:
                raise ConnectionDataError("Invalid quoted native schematic string") from exc
    if stack or len(top) != 1 or not isinstance(top[0], list) or not top[0] or top[0][0] != "kicad_sch":
        raise ConnectionDataError("Expected one complete native kicad_sch expression")
    return top[0]


def _children(node, kind):
    return [n for n in node if isinstance(n, list) and n and n[0] == kind]


def _child(node, kind, required=False):
    items = _children(node, kind)
    if len(items) > 1 or (required and not items):
        raise ConnectionDataError("Expected exactly one %s in native record" % kind)
    return items[0] if items else None


def _number(value):
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ConnectionDataError("Invalid native coordinate %r" % value) from exc
    if not math.isfinite(result):
        raise ConnectionDataError("Non-finite native coordinate")
    return result


def _xy(node):
    if len(node) < 3:
        raise ConnectionDataError("Incomplete native coordinate")
    return tuple(round(_number(v), 6) for v in node[1:3])


def _paper(root):
    node = _child(root, "paper", True)
    dims = tuple(map(_number, node[2:4])) if node[1] == "User" else PAPER_MM.get(node[1])
    if not dims or len(dims) != 2 or min(dims) <= 0:
        raise ConnectionDataError("Unsupported native paper size")
    return tuple(reversed(dims)) if "portrait" in node else dims


def _properties(node):
    return {p[1]: p[2] for p in _children(node, "property")}


def _placed_pins(root):
    libraries = {n[1]: n for n in _children(_child(root, "lib_symbols", True), "symbol")}
    placed, refs = [], set()
    for symbol in _children(root, "symbol"):
        props = _properties(symbol)
        ref, lib_id = props.get("Reference"), _child(symbol, "lib_id", True)[1]
        if not ref or lib_id not in libraries:
            raise ConnectionDataError("Missing reference or embedded library symbol: %s" % lib_id)
        library = libraries[lib_id]
        if _child(library, "extends"):
            raise ConnectionDataError("Unresolved inherited library symbol: %s" % lib_id)
        unit_node = _child(symbol, "unit")
        style_node = _child(symbol, "body_style") or _child(symbol, "convert")
        unit, style = int(unit_node[1]) if unit_node else 1, int(style_node[1]) if style_node else 1
        at = _child(symbol, "at", True)
        x, y = _xy(at)
        angle = _number(at[3]) if len(at) > 3 else 0
        if angle % 90:
            raise ConnectionDataError("Unsupported non-cardinal symbol rotation")
        mirror = _child(symbol, "mirror")
        mirror = mirror[1] if mirror else None
        if mirror not in (None, "x", "y"):
            raise ConnectionDataError("Unsupported symbol mirror")
        mx, my = (-1 if mirror == "y" else 1), (-1 if mirror == "x" else 1)
        c, s = round(math.cos(math.radians(angle))), round(math.sin(math.radians(angle)))
        found = 0
        for body in _children(library, "symbol"):
            suffix = re.search(r"_(\d+)_(\d+)$", body[1])
            if not suffix:
                raise ConnectionDataError("Unknown embedded symbol unit: %s" % body[1])
            u, convert = map(int, suffix.groups())
            if u not in (0, unit) or convert not in (0, style):
                continue
            for pin in _children(body, "pin"):
                px, py = _xy(_child(pin, "at", True))
                # KiCad parses (at) rotation, then applies mirror in sheet axes.
                point = (round(x + mx * (px * c - py * s), 6),
                         round(y + my * (-px * s - py * c), 6))
                placed.append({"ref": ref, "pin": _child(pin, "number", True)[1],
                               "name": _child(pin, "name", True)[1], "at": point,
                               "etype": pin[1] if len(pin) > 1 and isinstance(pin[1], str) else None,
                               "unit": unit, "symbol": lib_id, "value": props.get("Value", "")})
                found += 1
        if not found:
            raise ConnectionDataError("No embedded pins for %s unit %s" % (ref, unit))
        if not ref.startswith("#"):
            refs.add(ref)
    return placed, refs


def _on_segment(point, segment):
    (x, y), ((ax, ay), (bx, by)) = point, segment
    return (abs((x - ax) * (by - ay) - (y - ay) * (bx - ax)) <= EPSILON * max(1, math.hypot(bx - ax, by - ay))
            and min(ax, bx) - EPSILON <= x <= max(ax, bx) + EPSILON
            and min(ay, by) - EPSILON <= y <= max(ay, by) + EPSILON)


def _wire_groups(root):
    wires = []
    for wire in _children(root, "wire"):
        coords = _children(_child(wire, "pts", True), "xy")
        if len(coords) != 2:
            raise ConnectionDataError("Only native two-endpoint wire segments are supported")
        segment = tuple(map(_xy, coords))
        if segment[0] == segment[1]:
            raise ConnectionDataError("Zero-length native wire")
        wires.append(segment)
    parents = list(range(len(wires)))

    def find(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def join(a, b):
        parents[find(a)] = find(b)

    # A T endpoint joins its containing wire. Two interior crossings need a dot.
    for i, left in enumerate(wires):
        for j in range(i):
            right = wires[j]
            if any(_on_segment(p, right) for p in left) or any(_on_segment(p, left) for p in right):
                join(i, j)
    for junction in _children(root, "junction"):
        point = _xy(_child(junction, "at", True))
        matches = [i for i, wire in enumerate(wires) if _on_segment(point, wire)]
        for i in matches[1:]:
            join(matches[0], i)
    groups = {}
    for i, wire in enumerate(wires):
        groups.setdefault(find(i), []).append(wire)

    def group_at(point):
        matches = {find(i) for i, wire in enumerate(wires) if _on_segment(point, wire)}
        if len(matches) > 1:
            raise ConnectionDataError("Pin/label lies on an ambiguous undotted crossing at %s" % (point,))
        return next(iter(matches)) if matches else ("point", point)

    return groups, group_at


def same_symbol(native, source):
    """True when the placed symbol is the source symbol: the same lib_id, or the generator's design-local copy of it
    (`<project>_local:<name>` for a typed copy or a placeholder of `<lib>:<name>`, pcbsys.sch_hier local_lib).
     (r8.0): typed copies (e.g. a grounded open-drain pin retyped passive) keep their pin inventory, which
    is still checked pin by pin below."""
    if not isinstance(native, str) or not isinstance(source, str):
        return False
    if native == source:
        return True
    nick, _, name = native.partition(":")
    return nick.endswith("_local") and bool(name) and source.partition(":")[2] == name


def _sort_ref(value):
    return [(1, int(p)) if p.isdigit() else (0, p) for p in re.split(r"(\d+)", value)]


def build_connections(source_path, manifest_path, component_record):
    """Return pin/name/net/at/segments/peers records in paper-image percentages.

    component_record requires ``ref``. Optional ``source_sha256`` and
    ``manifest_sha256`` bind bytes; ``symbol``/``value`` bind identity. A supplied
    ``pins`` list is an exact metadata contract: pad number, native pin name and
    source net must agree for every pad (NC net is null). Descriptions stay with
    the caller. Multiple units are read; repeated common pins retain separate
    rendered records distinguished by unit/at. Errors raise ConnectionDataError.
    """
    try:
        source = pathlib.Path(source_path).read_bytes()
        raw_manifest = pathlib.Path(manifest_path).read_bytes()
        manifest = json.loads(raw_manifest)
    except (OSError, ValueError) as exc:
        raise ConnectionDataError("Cannot read native schematic or source manifest: %s" % exc) from exc
    if not isinstance(component_record, dict) or not isinstance(component_record.get("ref"), str):
        raise ConnectionDataError("Component metadata requires a reference")
    ref = component_record["ref"]
    for field, data in (("source_sha256", source), ("manifest_sha256", raw_manifest)):
        if field in component_record and component_record[field] != hashlib.sha256(data).hexdigest():
            raise ConnectionDataError("Stale %s for %s" % (field, ref))
    if not isinstance(manifest, dict) or ref not in manifest:
        raise ConnectionDataError("Unknown source component %s" % ref)
    expected = manifest[ref]
    for field in ("symbol", "value"):
        if field in component_record and component_record[field] != expected.get(field):
            raise ConnectionDataError("Stale component %s for %s" % (field, ref))
    root = _parse(source.decode("utf-8-sig"))
    if _children(root, "bus") or _children(root, "bus_entry"):
        raise ConnectionDataError("Bus connectivity overlays are not supported")
    paper = _paper(root)
    placed, refs = _placed_pins(root)
    targets = [p for p in placed if p["ref"] == ref]
    expected_pins, nc_pins = expected.get("pins", {}), set(expected.get("nc_pins", []))
    if set(expected_pins) & nc_pins or {p["pin"] for p in targets} != set(expected_pins) | nc_pins:
        raise ConnectionDataError("Native/source pin inventory mismatch for %s" % ref)
    if any(not same_symbol(p["symbol"], expected.get("symbol")) or p["value"] != expected.get("value") for p in targets):
        raise ConnectionDataError("Native/source component identity mismatch for %s" % ref)
    notes = component_record.get("pins")
    if notes is not None:
        if not isinstance(notes, list) or any(not isinstance(p, dict) or "pin" not in p for p in notes):
            raise ConnectionDataError("Pin metadata must be a list with physical pad numbers")
        mapped = {p["pin"]: p for p in notes}
        if len(mapped) != len(notes) or set(mapped) != set(expected_pins) | nc_pins:
            raise ConnectionDataError("Pin metadata inventory mismatch for %s" % ref)
        for pin in targets:
            note = mapped[pin["pin"]]
            if note.get("name") != pin["name"] or (note.get("net") or None) != expected_pins.get(pin["pin"]):
                raise ConnectionDataError("Stale pin metadata for %s.%s" % (ref, pin["pin"]))
    groups, group_at = _wire_groups(root)
    nc_points = {_xy(_child(n, "at", True)) for n in _children(root, "no_connect")}
    names, occupants = {}, {}
    for kind in ("label", "global_label", "hierarchical_label"):
        for label in _children(root, kind):
            group = group_at(_xy(_child(label, "at", True)))
            names.setdefault(group, set()).add(label[1])
    for pin in placed:
        group = group_at(pin["at"])
        occupants.setdefault(group, []).append(pin)
        if pin["ref"].startswith("#"):
            if pin["symbol"].startswith("power:") and pin["value"] != "PWR_FLAG":
                names.setdefault(group, set()).add(pin["value"])
            continue
        if pin["ref"] not in manifest:
            raise ConnectionDataError("Native peer %s is absent from source manifest" % pin["ref"])
        peer = manifest[pin["ref"]]
        net = peer.get("pins", {}).get(pin["pin"])
        if net:
            names.setdefault(group, set()).add(net)
        elif pin["pin"] not in peer.get("nc_pins", []):
            raise ConnectionDataError("Native peer pin %s.%s is absent from source manifest" % (pin["ref"], pin["pin"]))

    def percent(point):
        return [round(point[0] * 100 / paper[0], 6), round(point[1] * 100 / paper[1], 6)]

    result = []
    for pin in sorted(targets, key=lambda p: (_sort_ref(p["pin"]), p["unit"], p["at"])):
        number, point = pin["pin"], pin["at"]
        net, group = expected_pins.get(number), group_at(point)
        segments, actual_names = groups.get(group, []), names.get(group, set())
        if number in nc_pins:
            # a pin typed no_connect in its symbol needs no NC flag (KiCad and pcbsys.sch_hier place none)
            flagged = point in nc_points or pin.get("etype") == "no_connect"
            if not flagged or segments or actual_names or len(occupants[group]) > 1:
                raise ConnectionDataError("Native/source no-connect mismatch for %s.%s" % (ref, number))
        elif point in nc_points or actual_names != {net}:
            raise ConnectionDataError("Native/source net mismatch for %s.%s: expected %r, got %r" % (ref, number, net, sorted(actual_names)))
        elif not segments and len(occupants[group]) == 1 and not any(
                _xy(_child(n, "at", True)) == point for kind in ("label", "global_label", "hierarchical_label") for n in _children(root, kind)):
            raise ConnectionDataError("Connected source pin %s.%s has no native connection" % (ref, number))
        peers = sorted([r for r in refs if r != ref and net and net in manifest[r].get("pins", {}).values()], key=_sort_ref)
        result.append({"pin": number, "name": pin["name"], "net": net, "at": percent(point),
                       "unit": pin["unit"], "nc": number in nc_pins,
                       "segments": [[percent(a), percent(b)] for a, b in segments], "peers": peers})
    return result
