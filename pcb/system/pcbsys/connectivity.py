"""G3 connectivity: canonical pin -> net maps compared across independent representations.

Reference = the SKiDL source manifest (built from the circuit objects, not from any KiCad file).
Candidates = the SKiDL netlist, the netlist KiCad derives from the written `.kicad_sch`
(`kicad-cli sch export netlist`), and the board read by pcbnew. Same method as the S0 demo
(pcbsys/boardkit/check_connectivity.py): net names compared after stripping KiCad's leading "/",
unconnected pins dropped on every side, anonymous `Net-(...)` names kept so they differ loudly,
footprints compared when both sides carry one. Any difference fails; nothing is normalised away.
"""

import json
import pathlib
import re


def _tokens(text):
    return re.findall(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()]+', text)


def _parse(tokens, i=0):
    out = []
    while i < len(tokens):
        t = tokens[i]
        if t == "(":
            sub, i = _parse(tokens, i + 1)
            out.append(sub)
        elif t == ")":
            return out, i + 1
        else:
            out.append(t[1:-1] if t.startswith('"') else t)
            i += 1
    return out, i


def _find(node, key):
    return [n for n in node if isinstance(n, list) and n and n[0] == key]


def load_netlist(path):
    tree, _ = _parse(_tokens(pathlib.Path(path).read_text(encoding="utf-8")))
    root = tree[0]
    comps = {}
    for sec in _find(root, "components"):
        for comp in _find(sec, "comp"):
            ref = _find(comp, "ref")[0][1]
            fp = _find(comp, "footprint")
            comps[ref] = {"footprint": fp[0][1] if fp else None, "pins": {}}
    for sec in _find(root, "nets"):
        for net in _find(sec, "net"):
            name = _find(net, "name")[0][1]
            for node in _find(net, "node"):
                ref, pin = _find(node, "ref")[0][1], _find(node, "pin")[0][1]
                comps.setdefault(ref, {"footprint": None, "pins": {}})["pins"][pin] = name
    return comps


def canon(comps):
    out = {}
    for ref, c in comps.items():
        pins = {}
        for pin, net in (c.get("pins") or {}).items():
            if not net or net.startswith("unconnected-"):
                continue
            pins[str(pin)] = net if net.startswith("Net-(") else net.lstrip("/")
        out[ref] = {"footprint": c.get("footprint"), "pins": pins}
    return out


def load(path):
    path = str(path)
    if path.endswith(".json"):
        return canon(json.loads(pathlib.Path(path).read_text(encoding="utf-8")))
    return canon(load_netlist(path))


def diff(a, b):
    errs = []
    for ref in sorted(set(a) | set(b)):
        if ref not in a or ref not in b:
            errs.append("%s: present only in %s" % (ref, "reference" if ref in a else "candidate"))
            continue
        fa, fb = a[ref].get("footprint"), b[ref].get("footprint")
        if fa and fb and fa != fb:
            errs.append("%s: footprint %s != %s" % (ref, fa, fb))
        pa, pb = a[ref]["pins"], b[ref]["pins"]
        for pin in sorted(set(pa) | set(pb)):
            if pa.get(pin) != pb.get(pin):
                errs.append("%s.%s: %s != %s" % (ref, pin, pa.get(pin), pb.get(pin)))
    return errs


def compare(reference, candidates):
    """reference: (label, path); candidates: [(label, path)]. Returns the result dict."""
    rl, rp = reference
    ref = load(rp)
    res = {"reference": {"label": rl, "path": str(rp)}, "comparisons": {},
           "pins_compared": sum(len(c["pins"]) for c in ref.values()), "parts": len(ref)}
    ok = bool(ref) and res["pins_compared"] > 0
    for label, path in candidates:
        errs = diff(ref, load(path))
        res["comparisons"][label] = {"path": str(path), "differences": errs, "equal": not errs}
        ok &= not errs
    res["pass"] = ok
    return res
