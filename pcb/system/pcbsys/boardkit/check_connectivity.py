"""Independent connectivity proof (demo D2): compare canonical pin->net maps.

usage: python check_connectivity.py <out.json> <label>=<file> [<label>=<file>...]
  file kinds (by extension/content):
    *.json with {ref: {pins: {pin: net}}}   source_manifest (SKiDL objects) or board_manifest (pcbnew)
    *.net  KiCad s-expr netlist             (kicad-cli sch export netlist)
The first input is the reference. The proof is the net PARTITION: the set of pin groups
{ {ref.pin,...} per net } must be identical (a net drawn only with wires gets an automatic
KiCad name such as "Net-(J1-CC1)", so names cannot be the criterion). Where both sides name a
net explicitly (not "Net-(...)"), the names must agree too. Footprints must agree where both
sides state one. Unconnected pins ("unconnected-*") are dropped on every side.
Exit 0 = all equal, exit 1 = any difference (printed + written to out.json).
"""
import json
import re
import sys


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
    tree, _ = _parse(_tokens(open(path, encoding="utf-8").read()))
    root = tree[0]
    comps = {}
    for comp in _find(_find(root, "components")[0], "comp"):
        ref = _find(comp, "ref")[0][1]
        fp = _find(comp, "footprint")
        comps[ref] = {"footprint": fp[0][1] if fp else None, "pins": {}}
    for net in _find(_find(root, "nets")[0], "net"):
        name = _find(net, "name")[0][1]
        for node in _find(net, "node"):
            ref, pin = _find(node, "ref")[0][1], _find(node, "pin")[0][1]
            comps.setdefault(ref, {"footprint": None, "pins": {}})["pins"][pin] = name
    return comps


def canon(comps):
    out = {}
    for ref, c in comps.items():
        pins = {}
        for pin, net in c["pins"].items():
            if not net or net.startswith("unconnected-"):
                continue
            pins[str(pin)] = net.lstrip("/")
        out[ref] = {"footprint": c.get("footprint"), "pins": pins}
    return out


def load(path):
    if path.endswith(".json"):
        return canon(json.load(open(path, encoding="utf-8")))
    return canon(load_netlist(path))


def partition(c):
    groups = {}
    for ref, v in c.items():
        for pin, net in v["pins"].items():
            groups.setdefault(net, set()).add(f"{ref}.{pin}")
    return {frozenset(g): n for n, g in groups.items()}


def diff(a, b):
    errs = []
    for ref in sorted(set(a) | set(b)):
        if ref not in a or ref not in b:
            errs.append(f"{ref}: present only in {'reference' if ref in a else 'candidate'}")
            continue
        fa, fb = a[ref].get("footprint"), b[ref].get("footprint")
        if fa and fb and fa != fb:
            errs.append(f"{ref}: footprint {fa} != {fb}")
    pa, pb = partition(a), partition(b)
    for g in sorted(set(pa) - set(pb), key=sorted):
        errs.append(f"net {pa[g]} {{{', '.join(sorted(g))}}} has no identical group in candidate")
    for g in sorted(set(pb) - set(pa), key=sorted):
        errs.append(f"candidate net {pb[g]} {{{', '.join(sorted(g))}}} has no identical group in reference")
    names = {}
    for g in set(pa) & set(pb):
        na, nb = pa[g], pb[g]
        names[na] = nb
        if not na.startswith("Net-(") and not nb.startswith("Net-(") and na != nb:
            errs.append(f"net name {na} != {nb} for {{{', '.join(sorted(g))}}}")
    return errs, names


def main():
    out_path, specs = sys.argv[1], [s.split("=", 1) for s in sys.argv[2:]]
    if len(specs) < 2:
        raise SystemExit("need a reference and at least one candidate")
    ref_label, ref_path = specs[0]
    ref = load(ref_path)
    result = {"reference": ref_label, "comparisons": {}, "pass": True,
              "pins_compared": sum(len(c["pins"]) for c in ref.values()),
              "nets_compared": len(partition(ref))}
    for label, path in specs[1:]:
        errs, names = diff(ref, load(path))
        result["comparisons"][label] = {"path": path, "differences": errs, "equal": not errs,
                                        "net_name_map": names}
        result["pass"] &= not errs
        print(f"{ref_label} vs {label}: {'EQUAL' if not errs else f'{len(errs)} DIFFERENCES'}")
        for e in errs:
            print("   ", e)
    json.dump(result, open(out_path, "w", encoding="utf-8"), indent=1)
    sys.exit(0 if result["pass"] else 1)


if __name__ == "__main__":
    main()
