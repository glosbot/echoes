"""lines.py - the circuit LINE catalogue: validator, netlist reader and the page model (pcbrun verify stage 75_lines).

Owner requirementevery circuit line determined and explained, "such that we have alllll
compoenents in one line at least". A LINE is a functional path, not a KiCad net: it may pass through series parts
(ESP32 pin -> resistor -> button -> GND is ONE line; the 3.7 V battery feed into a chip is ONE line). Parts hanging on a
line (decoupling caps, pull-ups, TVS, test pads) are TAPS of that line.

The catalogue is <D>/08_review_gate/lines.json, schema `echoes.pcb.lines/1` (the shared contract; this file checks it,
it never changes it):

    {"schema": "echoes.pcb.lines/1", "design": D, "revision": "r6.6",
     "netlist": {"path": "<the netlist the lines were written against>", "sha256": "<hex>"},
     "groups": [{"id": "usb", "title": "USB-C port"},...],          # review order; ids from GROUPS below
     "lines": [{"id": "P01", "group": "usb", "title": "<= 8 words", "kind": "power|ground|signal|analog|rf|control|config",
                "path": ["J3.A4", "VBUS", "D1.1",...], "taps": [{"ref": "C1", "net": "VBUS", "role": "<= 10 words"}],
                "what": "<= 20 words", "why": "<= 30 words", "numbers": "optional, <= 15 words",
                "fitted": "always | variant:<variant name> | not fitted"}]}

Path grammar: tokens are REF.PIN (netlist pin NUMBER) or NET names. A NET sits between two REF.PIN tokens or at the
start / end of the path. Every REF.PIN next to a NET must have that pin on that net (a "hop"). Two consecutive REF.PIN
tokens of the SAME part = passing through that part in series. Two NETs are never adjacent. A path of one NET is allowed
only for kind ground; every path names at least one net. Taps: the ref has a pin on the tap net and the tap net is on
the line's path. Coverage: every component of the netlist (fitted, DNP and test points alike) is on >= 1 path or tap,
and every net is on >= 1 path. Binding: `netlist.sha256` must be the given netlist's CONTENT sha256 (`netlist_sha256`:
the file bytes without the `(date "...")` timestamp line that SKiDL and kicad-cli write on every export, so a rebuild
that changes nothing electrical keeps the binding; a file without that line hashes as its plain bytes), else STALE
(coverage is still reported against the given netlist, so the delta is listed). "approved" / "approval" are never a
status here.

usage (pcbsys or circuit venv python; relative paths are taken against the design folder):
    <py> -I -B -X utf8 lines.py --design <D> [--netlist <path>] [--lines <path>] [--pin-names <net>] [--json]
One stdout line `LINES_PASS {counts}` / `LINES_FAIL {counts}`, exit 0 / 1 (2 = usage). `--json` first prints the full
result (uncovered_parts, uncovered_nets, bad_hops, bad_taps, stale, per-line findings). Defaults: the netlist is
<D>/02_circuit/build/<NAME>.net (NAME from circuit.py), the lines <D>/08_review_gate/lines.json; pin NAMES (display
only, never a check) come from the netlist's libparts / pinfunction, else from --pin-names (default
<D>/02_circuit/build/sch/sch.net, the KiCad export, which carries them); the result names the source it used.
"""

import argparse
import ast
import hashlib
import json
import os
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
SCHEMA = "echoes.pcb.lines/1"
RESULT_SCHEMA = "echoes.pcb.lines_check/1"
REVIEW_DIR = "08_review_gate"
LINES_FILE = "lines.json"
LINES_REL = REVIEW_DIR + "/" + LINES_FILE
# the fixed group list (ids + review order of the line-catalogue brief,); a lines.json declares the groups
# it uses, in its own review order, with ids from this list
GROUPS = (("usb", "USB-C port"), ("battery", "Battery pack & charging"), ("switch", "Power switch & limiter"),
          ("rails", "3.3 V supply & reset"), ("led", "LED strip plug: power + data"),
          ("sense", "Measurements to the controller"), ("mcu", "Controller: boot, programming, buttons, straps"),
          ("nav", "Navigation block: GNSS, IMU, compass"), ("test", "Test points"), ("ground", "Ground"))
GROUP_IDS = tuple(g for g, _ in GROUPS)
KINDS = ("power", "ground", "signal", "analog", "rf", "control", "config")
WORD_LIMITS = {"title": 8, "what": 20, "why": 30, "numbers": 15, "role": 10}
LINE_KEYS = {"id", "group", "title", "kind", "path", "taps", "what", "why", "numbers", "fitted"}
LINE_REQUIRED = ("id", "group", "title", "kind", "path", "what", "why", "fitted")
TOP_KEYS = {"schema", "design", "revision", "netlist", "groups", "lines"}
TAP_KEYS = {"ref", "net", "role"}
ID_RE = re.compile(r"^[A-Z][0-9]{2,3}$")
FITTED_RE = re.compile(r"^(always|not fitted|variant:\S+)$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
STATUS_KEY = re.compile(r"approv|^(status|state|decision|acknowledged|ack|sign_off|signed_off)$", re.I)
STATUS_TEXT = re.compile(r"\bapproved\b|^\W*approv(al|ed)?\b", re.I)
REFLIKE = re.compile(r"^[A-Z]+[0-9]+[A-Za-z]?$")
_TOK = re.compile(r'\s+|\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+|.', re.S)


# ------------------------------------------------------------------------------------------------ netlist
def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# the export timestamp line of a KiCad netlist: `(date "09/23/2026 09:25 PM")` (SKiDL) / `(date "...")`
# (kicad-cli); an empty `(date)` is not a timestamp and stays
DATE_LINE = re.compile(rb'(?m)^[ \t]*\(date "[^"\r\n]*"\)[ \t]*\r?\n')


def netlist_sha256(p):
    """The binding hash of a netlist: sha256 of its bytes with the `(date "...")` timestamp line removed (every export
    rewrites that line; the electrical content is what the catalogue is bound to). Without such a line it equals
    sha256_file(p)."""
    return hashlib.sha256(DATE_LINE.sub(b"", pathlib.Path(p).read_bytes(), count=1)).hexdigest()


def sexp(text):
    """The s-expression tree of a KiCad file (iterative; strings unquoted, escapes resolved). Fails loudly on
    unbalanced parentheses and on an unterminated string (never a partial parse)."""
    stack = [[]]
    for m in _TOK.finditer(text):
        t = m.group(0)
        if t[0].isspace():
            continue
        if t == '"':
            raise ValueError("unterminated string at offset %d" % m.start())
        if t == "(":
            stack.append([])
        elif t == ")":
            if len(stack) == 1:
                raise ValueError("unbalanced ')' at offset %d" % m.start())
            node = stack.pop()
            stack[-1].append(node)
        elif t[0] == '"':
            stack[-1].append(re.sub(r"\\(.)", r"\1", t[1:-1]))
        else:
            stack[-1].append(t)
    if len(stack) != 1:
        raise ValueError("unbalanced '(' (%d open)" % (len(stack) - 1))
    return stack[0]


def _kids(node, key):
    return [n for n in node[1:] if isinstance(n, list) and n and n[0] == key]


def _val(node, key):
    k = _kids(node, key)
    return k[0][1] if k and len(k[0]) > 1 and isinstance(k[0][1], str) else None


def _off(v):
    return (v or "").strip().lower() in ("", "no", "false", "0", "~")


def natkey(s):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", str(s))]


def pin_label(name):
    """KiCad pin name for display: `~{CE}` (overbar = active low) -> `/CE`; None for no name."""
    if not name or name == "~":
        return None
    return re.sub(r"~\{([^}]*)\}", r"/\1", name)


def parse_netlist(path):
    """A KiCad netlist (.net, the SKiDL export or `kicad-cli sch export netlist`): {path, sha256, components {ref:
    {value, footprint, lib, part, dnp, test_point, pins {pin: net}, all_pins}}, nets {name: [[ref, pin],...]},
    pin_names {"REF.PIN": name}, problems}. DNP = a `DNP` field with a value (SKiDL) or a `dnp` property (KiCad 9);
    a test point = ref TP<n> or a TestPoint symbol."""
    path = pathlib.Path(path)
    tree = sexp(path.read_text(encoding="utf-8"))
    root = next((n for n in tree if isinstance(n, list) and n and n[0] == "export"), None)
    if root is None:
        raise ValueError("%s: no (export ...) root: not a KiCad netlist" % path)
    comps, probs, libpins, names = {}, [], {}, {}
    for sec in _kids(root, "libparts"):
        for lp in _kids(sec, "libpart"):
            pins = {}
            for ps in _kids(lp, "pins"):
                for p in _kids(ps, "pin"):
                    num = _val(p, "num")
                    if num is not None:
                        pins[num] = _val(p, "name")
            libpins[(_val(lp, "lib"), _val(lp, "part"))] = pins
    for sec in _kids(root, "components"):
        for c in _kids(sec, "comp"):
            ref = _val(c, "ref")
            if not ref:
                probs.append("a component without a ref")
                continue
            if ref in comps:
                probs.append("component %s listed twice" % ref)
            fields = {}
            for fs in _kids(c, "fields"):
                for fd in _kids(fs, "field"):
                    fields[_val(fd, "name") or ""] = fd[2] if len(fd) > 2 and isinstance(fd[2], str) else ""
            props = {(_val(p, "name") or "").lower(): _val(p, "value") for p in _kids(c, "property")}
            src = (_kids(c, "libsource") or [[None]])[0]
            lib, part = (_val(src, "lib"), _val(src, "part")) if src[0] else (None, None)
            dnp = any(k.strip().lower() == "dnp" and not _off(v) for k, v in fields.items()) or \
                ("dnp" in props and (props["dnp"] is None or not _off(props["dnp"])))
            comps[ref] = {"ref": ref, "value": _val(c, "value") or "", "footprint": _val(c, "footprint") or "",
                          "lib": lib, "part": part, "dnp": bool(dnp),
                          "test_point": bool(re.match(r"^TP\d", ref)) or "testpoint" in (part or "").lower(),
                          "pins": {}, "all_pins": sorted(libpins.get((lib, part), {}), key=natkey)}
    nets = {}
    for sec in _kids(root, "nets"):
        for n in _kids(sec, "net"):
            name = _val(n, "name")
            if name is None:
                probs.append("a net without a name")
                continue
            if name in nets:
                probs.append("net %s listed twice" % name)
            nodes = nets.setdefault(name, [])
            for nd in _kids(n, "node"):
                ref, pin = _val(nd, "ref"), _val(nd, "pin")
                if ref is None or pin is None:
                    probs.append("net %s: a node without ref / pin" % name)
                    continue
                nodes.append([ref, pin])
                c = comps.get(ref)
                if c is None:
                    probs.append("net %s: node %s.%s names no component" % (name, ref, pin))
                    continue
                if pin in c["pins"] and c["pins"][pin] != name:
                    probs.append("%s.%s is on two nets (%s, %s)" % (ref, pin, c["pins"][pin], name))
                c["pins"][pin] = name
                fn = pin_label(_val(nd, "pinfunction"))
                if fn and fn != pin:
                    names["%s.%s" % (ref, pin)] = fn
    for ref, c in comps.items():
        for pin, nm in libpins.get((c["lib"], c["part"]), {}).items():
            lab = pin_label(nm)
            if lab and lab != pin:
                names.setdefault("%s.%s" % (ref, pin), lab)
    return {"path": str(path), "sha256": netlist_sha256(path), "file_sha256": sha256_file(path), "components": comps,
            "nets": nets, "pin_names": names, "has_pin_names": bool(libpins) or bool(names), "problems": probs}


# ------------------------------------------------------------------------------------------------ design defaults
def pcb_root():
    """pcb; ECHOES_REPO_ROOT (the tests' sandbox repo, as pcbsys.util.repo_root) overrides it."""
    env = os.environ.get("ECHOES_REPO_ROOT")
    return pathlib.Path(env).resolve() / "pcb" if env else HERE.parent.parent


def design_name(ddir, design):
    """circuit.py `NAME = "<literal>"` (ast, never imported), else the design id (as pcbrun's Design)."""
    cp = pathlib.Path(ddir) / "02_circuit" / "src" / "circuit.py"
    if cp.is_file():
        try:
            for node in ast.parse(cp.read_text(encoding="utf-8")).body:
                if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "NAME" for t in node.targets):
                    v = ast.literal_eval(node.value)
                    if isinstance(v, str) and v:
                        return v
        except (SyntaxError, ValueError):
            pass
    return design


def design_paths(design):
    """(design dir, default netlist, lines.json, KiCad-export netlist for pin names) of a design."""
    ddir = pcb_root() / design
    b = ddir / "02_circuit" / "build"
    return ddir, b / (design_name(ddir, design) + ".net"), ddir / LINES_REL, b / "sch" / "sch.net"


# ------------------------------------------------------------------------------------------------ validation
def words(s):
    return len(str(s).split())


def _strings(x, where=""):
    """[(where, key or None, string)] of every key and string value of a JSON value."""
    out = []
    if isinstance(x, dict):
        for k, v in x.items():
            out.append(("%s.%s" % (where, k) if where else str(k), str(k), None))
            out += _strings(v, "%s.%s" % (where, k) if where else str(k))
    elif isinstance(x, list):
        for i, v in enumerate(x):
            out += _strings(v, "%s[%d]" % (where, i))
    elif isinstance(x, str):
        out.append((where, None, x))
    return out


def status_word_problems(doc):
    """'approved' / 'approval' used as a status: a status-like field anywhere, or a value that reads as one."""
    probs = []
    for where, key, s in _strings(doc):
        if key is not None and STATUS_KEY.search(key):
            probs.append("%s: no approval / status field in lines.json (a line explains, it never records an "
                         "approval)" % where)
        elif s is not None and STATUS_TEXT.search(s):
            probs.append("%s: the word approved / approval as a status (%r)" % (where, s[:60]))
    return probs


def classify(tok, nl):
    """('net', name) | ('pin', ref, pin) | ('unknown_net', tok) | ('unknown_ref', ref, pin) | ('bad', why)."""
    if not isinstance(tok, str) or not tok.strip():
        return ("bad", "path token %r is not a non-empty string" % (tok,))
    if tok in nl["nets"]:
        ref, _, pin = tok.rpartition(".")
        if ref in nl["components"] and pin in nl["components"][ref]["pins"]:
            return ("bad", "%s is both a net name and a part pin (ambiguous)" % tok)
        return ("net", tok)
    if "." in tok:
        ref, pin = tok.rsplit(".", 1)
        if ref in nl["components"]:
            return ("pin", ref, pin)
        if REFLIKE.match(ref) and pin:
            return ("unknown_ref", ref, pin)
    return ("unknown_net", tok)


def check_line(ln, nl, declared, res):
    """Findings of one line: (errors, notes, covered refs, covered nets). Appends to res bad_hops / bad_taps /
    unknown_refs / unknown_nets."""
    errs, notes, refs, nets = [], [], set(), set()
    lid = ln.get("id") if isinstance(ln.get("id"), str) else None
    for k in sorted(set(ln) - LINE_KEYS):
        errs.append("unknown field %r (schema %s)" % (k, SCHEMA))
    for k in LINE_REQUIRED:
        if k not in ln:
            errs.append("missing field %r" % k)
    for k in ("title", "what", "why", "numbers"):
        v = ln.get(k)
        if v is None or (k == "numbers" and v == ""):         # numbers is optional (absent or "")
            continue
        if not isinstance(v, str) or not v.strip():
            errs.append("%s must be a non-empty string" % k)
        elif words(v) > WORD_LIMITS[k]:
            errs.append("%s has %d words (limit %d)" % (k, words(v), WORD_LIMITS[k]))
    if "group" in ln and ln.get("group") not in declared:
        errs.append("unknown group %r (declared: %s)" % (ln.get("group"), ", ".join(declared) or "none"))
    kind = ln.get("kind")
    if "kind" in ln and kind not in KINDS:
        errs.append("kind %r is not one of %s" % (kind, "|".join(KINDS)))
    fit = ln.get("fitted")
    if "fitted" in ln and not (isinstance(fit, str) and FITTED_RE.match(fit)):
        errs.append("fitted %r is not 'always', 'variant:<variant name>' or 'not fitted'" % (fit,))
    path = ln.get("path")
    toks = []
    if "path" in ln and (not isinstance(path, list) or not path):
        errs.append("path must be a non-empty list")
    elif isinstance(path, list):
        comps = nl["components"]
        toks = [classify(t, nl) for t in path]
        for t in toks:
            if t[0] == "bad":
                errs.append(t[1])
            elif t[0] == "unknown_net":
                errs.append("%r is neither a net nor a REF.PIN of this netlist" % t[1])
                res["unknown_nets"].add(t[1])
            elif t[0] == "unknown_ref":
                errs.append("%s.%s: part %s is not in this netlist" % (t[1], t[2], t[1]))
                res["unknown_refs"].add(t[1])
            elif t[0] == "pin":
                c = comps[t[1]]
                if t[2] not in c["pins"]:
                    errs.append("%s.%s: %s" % (t[1], t[2], "pin %s of %s is not connected in this netlist" % (
                        t[2], t[1]) if t[2] in c["all_pins"] else "%s has no connected pin %s (pins: %s)" % (
                        t[1], t[2], " ".join(sorted(c["pins"], key=natkey)) or "none")))
                else:
                    refs.add(t[1])
            elif t[0] == "net":
                nets.add(t[1])
        netlike = [t for t in toks if t[0] in ("net", "unknown_net")]
        if not netlike:
            errs.append("the path names no net")
        if len(toks) == 1 and netlike and kind != "ground":
            errs.append("a single-net path is allowed only for kind ground")
        for a, b in zip(toks, toks[1:]):
            an, bn = a[0] in ("net", "unknown_net"), b[0] in ("net", "unknown_net")
            ap, bp = a[0] in ("pin", "unknown_ref"), b[0] in ("pin", "unknown_ref")
            if an and bn:
                errs.append("two nets adjacent (%s, %s): a part pin must sit between them" % (a[1], b[1]))
            elif ap and bp:
                if a[1] != b[1]:
                    errs.append("%s.%s then %s.%s: two parts adjacent without the net between them" % (
                        a[1], a[2], b[1], b[2]))
                elif a[2] == b[2]:
                    errs.append("%s.%s twice in a row: a part is passed through from one pin to another" % (a[1], a[2]))
            else:
                p, n = (a, b) if ap else (b, a)
                if p[0] == "pin" and n[0] == "net" and p[2] in nl["components"][p[1]]["pins"]:
                    actual = nl["components"][p[1]]["pins"][p[2]]
                    if actual != n[1]:
                        errs.append("hop %s.%s -> %s: that pin is on %s" % (p[1], p[2], n[1], actual))
                        res["bad_hops"].append({"line": lid, "pin": "%s.%s" % (p[1], p[2]), "net": n[1],
                                                "pin_is_on": actual})
    taps = ln.get("taps", [])
    path_nets = {t[1] for t in toks if t[0] == "net"}
    if not isinstance(taps, list):
        errs.append("taps must be a list")
        taps = []
    for i, tp in enumerate(taps):
        if not isinstance(tp, dict):
            errs.append("taps[%d] is not an object" % i)
            continue
        for k in sorted(set(tp) - TAP_KEYS):
            errs.append("taps[%d]: unknown field %r" % (i, k))
        ref, net, role = tp.get("ref"), tp.get("net"), tp.get("role")
        if not isinstance(role, str) or not role.strip():
            errs.append("taps[%d] (%s): role must be a non-empty string" % (i, ref))
        elif words(role) > WORD_LIMITS["role"]:
            errs.append("taps[%d] (%s): role has %d words (limit %d)" % (i, ref, words(role), WORD_LIMITS["role"]))
        why = None
        if ref not in nl["components"]:
            why = "part %r is not in this netlist" % (ref,)
            if isinstance(ref, str):
                res["unknown_refs"].add(ref)
        elif net not in nl["nets"]:
            why = "net %r is not in this netlist" % (net,)
            if isinstance(net, str):
                res["unknown_nets"].add(net)
        elif net not in path_nets:
            why = "tap net %s is not on this line's path" % net
        elif net not in nl["components"][ref]["pins"].values():
            why = "%s has no pin on %s" % (ref, net)
        if why:
            errs.append("tap %s @ %s: %s" % (ref, net, why))
            res["bad_taps"].append({"line": lid, "ref": ref, "net": net, "why": why})
        else:
            refs.add(ref)
    if fit == "always":                                 # a test pad is bare copper: never "not fitted" here
        dnp = sorted({r for r in refs if nl["components"][r]["dnp"] and not nl["components"][r]["test_point"]},
                     key=natkey)
        if dnp:
            notes.append("fitted: always, but %s %s not fitted (DNP) in this netlist" % (
                ", ".join(dnp), "is" if len(dnp) == 1 else "are"))
    elif fit == "not fitted" and refs and not any(nl["components"][r]["dnp"] for r in refs
                                                  if not nl["components"][r]["test_point"]):
        notes.append("fitted: not fitted, but every part of the line is fitted in this netlist")
    return errs, notes, refs, nets


def check(netlist, lines_path, design=None, pin_names=None):
    """Validate a lines.json against a netlist (path or a parse_netlist dict). The full result (see module doc);
    status PASS only with no finding, full coverage and the sha256 binding current."""
    lines_path = pathlib.Path(lines_path)
    res = {"schema": RESULT_SCHEMA, "status": "FAIL", "design": design, "lines_file": str(lines_path),
           "missing": False, "stale": False, "stale_reason": None, "errors": [], "lines": {}, "notes": [],
           "uncovered_parts": [], "uncovered_nets": [], "bad_hops": [], "bad_taps": [], "unknown_refs": set(),
           "unknown_nets": set(), "netlist": None, "lines_netlist": None, "pin_names_source": None, "counts": {}}
    try:
        nl = netlist if isinstance(netlist, dict) else parse_netlist(netlist)
    except (OSError, ValueError) as exc:
        res["errors"].append("netlist %s unreadable: %s" % (netlist, exc))
        return _finish(res, None)
    comps, nets = nl["components"], nl["nets"]
    res["netlist"] = {"path": nl["path"], "sha256": nl["sha256"], "file_sha256": nl.get("file_sha256"),
                      "components": len(comps), "nets": len(nets),
                      "dnp": sum(1 for c in comps.values() if c["dnp"]),
                      "test_points": sum(1 for c in comps.values() if c["test_point"]), "problems": nl["problems"]}
    res["errors"] += ["netlist: %s" % p for p in nl["problems"]]
    res["pin_names_source"] = pin_source(nl, pin_names)
    doc = None
    if not lines_path.is_file():
        res["missing"] = True
        res["errors"].append("lines.json missing: %s" % lines_path)
    else:
        try:
            doc = json.loads(lines_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            res["errors"].append("lines.json is not JSON: %s" % exc)
    covered_refs, covered_nets = set(), set()
    if doc is not None and not isinstance(doc, dict):
        res["errors"].append("lines.json is not a JSON object")
        doc = None
    if doc is not None:
        e = res["errors"]
        for k in sorted(set(doc) - TOP_KEYS):
            e.append("unknown top-level field %r (schema %s)" % (k, SCHEMA))
        if doc.get("schema") != SCHEMA:
            e.append("schema %r != %r" % (doc.get("schema"), SCHEMA))
        if design and doc.get("design") != design:
            e.append("design %r != %r" % (doc.get("design"), design))
        if not isinstance(doc.get("revision"), str) or not doc.get("revision"):
            e.append("revision missing")
        nb = doc.get("netlist")
        if not isinstance(nb, dict) or not isinstance(nb.get("sha256"), str) or not HEX64.match(nb["sha256"]):
            e.append("netlist must be {path, sha256 (64 lowercase hex)}")
        else:
            res["lines_netlist"] = {"path": nb.get("path"), "sha256": nb["sha256"]}
            if nb["sha256"] != nl["sha256"]:
                res["stale"] = True
                res["stale_reason"] = ("lines.json was written for netlist %s (sha256 %s), the given netlist %s is "
                                       "sha256 %s" % (nb.get("path"), nb["sha256"][:12], nl["path"], nl["sha256"][:12]))
                e.append("STALE: " + res["stale_reason"])
        e += status_word_problems(doc)
        declared = []
        groups = doc.get("groups")
        if not isinstance(groups, list) or not groups:
            e.append("groups must be a non-empty list")
            groups = []
        for i, g in enumerate(groups):
            gid = g.get("id") if isinstance(g, dict) else None
            if not isinstance(g, dict) or set(g) - {"id", "title"}:
                e.append("groups[%d] must be {id, title}" % i)
            if gid not in GROUP_IDS:
                e.append("unknown group id %r (the fixed list: %s)" % (gid, ", ".join(GROUP_IDS)))
            elif gid in declared:
                e.append("group %r declared twice" % gid)
            else:
                declared.append(gid)
            if isinstance(g, dict) and (not isinstance(g.get("title"), str) or not g["title"].strip()):
                e.append("groups[%d] (%s) has no title" % (i, gid))
        lines = doc.get("lines")
        if not isinstance(lines, list) or not lines:
            e.append("lines must be a non-empty list")
            lines = []
        seen = set()
        for i, ln in enumerate(lines):
            if not isinstance(ln, dict):
                e.append("lines[%d] is not an object" % i)
                continue
            lid = ln.get("id")
            key = lid if isinstance(lid, str) and lid not in res["lines"] else "#%d" % i
            lerr = []
            if not (isinstance(lid, str) and ID_RE.match(lid)):
                lerr.append("id %r does not match %s" % (lid, ID_RE.pattern))
            if lid in seen:
                lerr.append("duplicate id %r" % lid)
            seen.add(lid)
            le, ln_notes, r, n = check_line(ln, nl, declared, res)
            covered_refs |= r
            covered_nets |= n
            res["lines"][key] = {"id": lid, "group": ln.get("group"), "errors": lerr + le, "notes": ln_notes}
        used = {ln.get("group") for ln in lines if isinstance(ln, dict)}
        res["notes"] += ["group %s is declared but has no line" % g for g in declared if g not in used]
    res["uncovered_parts"] = sorted(set(comps) - covered_refs, key=natkey)
    res["uncovered_nets"] = sorted(set(nets) - covered_nets, key=natkey)
    res["covered_parts"] = sorted(covered_refs, key=natkey)
    return _finish(res, nl)


def pin_source(nl, pin_names):
    """Where the pin NAMES come from (display only): the netlist itself, else the given KiCad-export netlist (its
    names are merged into nl['pin_names'] for refs of this netlist), else none."""
    if nl["pin_names"]:
        return "netlist (libparts / pinfunction)"
    if pin_names and pathlib.Path(pin_names).is_file():
        try:
            other = parse_netlist(pin_names)
        except (OSError, ValueError) as exc:
            return "none (%s unreadable: %s)" % (pin_names, exc)
        nl["pin_names"].update({k: v for k, v in other["pin_names"].items() if k.split(".")[0] in nl["components"]})
        return "%s (libparts / pinfunction)" % pin_names
    return "none (the netlist carries no pin names%s)" % ("; %s missing" % pin_names if pin_names else "")


COVERAGE_TAIL = "without an explained line"


def _finish(res, nl):
    """Counts, status and the one-sentence reason. `problems` counts every finding; `other_problems` those that are
    neither the coverage gap, the missing file nor the stale binding (a line's own errors included)."""
    res["unknown_refs"] = sorted(res["unknown_refs"], key=natkey)
    res["unknown_nets"] = sorted(res["unknown_nets"], key=natkey)
    line_errs = sum(len(v["errors"]) for v in res["lines"].values())
    np_, nn = len(res["uncovered_parts"]), len(res["uncovered_nets"])
    other = [e for e in res["errors"] if not e.startswith(("lines.json missing:", "STALE: "))]
    if nl is not None and (np_ or nn):
        res["errors"].append("%d parts / %d nets %s" % (np_, nn, COVERAGE_TAIL))
    ok = nl is not None and not res["errors"] and not line_errs and not res["missing"] and not res["stale"]
    res["status"] = "PASS" if ok else "FAIL"
    comps = len(nl["components"]) if nl else 0
    nets = len(nl["nets"]) if nl else 0
    res["counts"] = {"lines": len(res["lines"]), "parts_covered": comps - np_ if nl else 0, "parts_total": comps,
                     "nets_covered": nets - nn if nl else 0, "nets_total": nets,
                     "problems": len(res["errors"]) + line_errs, "other_problems": len(other) + line_errs,
                     "bad_hops": len(res["bad_hops"]), "bad_taps": len(res["bad_taps"]), "stale": res["stale"],
                     "missing": res["missing"]}
    res["reason"] = reason(res)
    return res


def reason(res):
    """One plain sentence: 'N parts / M nets without an explained line' + what else is wrong."""
    c = res["counts"]
    if res["netlist"] is None:
        return "the netlist could not be read: %s" % "; ".join(res["errors"])[:300]
    s = "%d parts / %d nets %s" % (c["parts_total"] - c["parts_covered"], c["nets_total"] - c["nets_covered"],
                                   COVERAGE_TAIL)
    extra = []
    if res["missing"]:
        extra.append("no lines.json (%s)" % res["lines_file"])
    if res["stale"]:
        extra.append("stale: written for another netlist")
    if c["other_problems"]:
        extra.append("%d other problem%s" % (c["other_problems"], "" if c["other_problems"] == 1 else "s"))
    return s + ("; " + "; ".join(extra) if extra else "")


def marker(res):
    """The one stdout line: LINES_PASS / LINES_FAIL {counts}."""
    return "LINES_%s %s" % (res["status"], json.dumps(res["counts"], sort_keys=True))


# ------------------------------------------------------------------------------------------------ page model
def line_hash(ln):
    return hashlib.sha256(json.dumps(ln, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


def chain(ln, nl):
    """The drawing of one line: [{t: part, ref, value, dnp, tp, known, pins: [{pin, name}]} | {t: net, name, known,
    taps: [{ref, value, pin, name, role, dnp, ok}]}] in path order; consecutive pins of one part share a box; a tap
    hangs on the first occurrence of its net (unknown / off-path taps are kept, `ok` false)."""
    comps, names = nl["components"], nl["pin_names"]
    out = []
    for t in ln.get("path") or []:
        k = classify(t, nl)
        if k[0] in ("net", "unknown_net"):
            out.append({"t": "net", "name": k[1] if k[0] != "bad" else str(t), "known": k[0] == "net", "taps": []})
        elif k[0] in ("pin", "unknown_ref"):
            c = comps.get(k[1]) or {}
            pin = {"pin": k[2], "name": names.get("%s.%s" % (k[1], k[2]))}
            if out and out[-1]["t"] == "part" and out[-1]["ref"] == k[1]:
                out[-1]["pins"].append(pin)
            else:
                out.append({"t": "part", "ref": k[1], "value": c.get("value", ""), "dnp": bool(c.get("dnp")),
                            "tp": bool(c.get("test_point")), "known": k[0] == "pin", "pins": [pin]})
        else:
            out.append({"t": "net", "name": str(t), "known": False, "taps": []})
    for tp in ln.get("taps") or []:
        if not isinstance(tp, dict):
            continue
        ref, net = tp.get("ref"), tp.get("net")
        c = comps.get(ref) or {}
        pin = next((p for p, n in sorted(c.get("pins", {}).items(), key=lambda x: natkey(x[0])) if n == net), None)
        node = next((x for x in out if x["t"] == "net" and x["name"] == net), None)
        row = {"ref": ref, "value": c.get("value", ""), "pin": pin, "name": names.get("%s.%s" % (ref, pin)) if pin
               else None, "role": tp.get("role") or "", "dnp": bool(c.get("dnp")), "tp": bool(c.get("test_point")),
               "ok": bool(node and pin and net in nl["nets"])}
        if node is not None:
            node["taps"].append(row)
        else:
            out.append({"t": "net", "name": str(net), "known": net in nl["nets"], "taps": [row], "off_path": True})
    return out


def page_model(design=None, netlist=None, lines_path=None, pin_names=None):
    """Everything the review page draws: {result, groups [{id, title, lines [...]}], part_lines {ref: [ids]},
    exists}. A design's defaults for any path not given. Never raises on a bad lines.json (the result says why)."""
    if design:
        ddir, n0, l0, p0 = design_paths(design)
        netlist, lines_path, pin_names = netlist or n0, lines_path or l0, pin_names or p0
    lines_path = pathlib.Path(lines_path)
    try:
        nl = parse_netlist(netlist)
    except (OSError, ValueError):
        nl = None
    res = check(nl if nl is not None else netlist, lines_path, design=design, pin_names=pin_names)
    model = {"result": res, "groups": [], "part_lines": {}, "exists": lines_path.is_file(), "netlist_found": nl is not None}
    if nl is None or not lines_path.is_file():
        return model
    try:
        doc = json.loads(lines_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return model
    if not isinstance(doc, dict):
        return model
    titles = dict(GROUPS)
    gdecl = [g for g in doc.get("groups") or [] if isinstance(g, dict) and isinstance(g.get("id"), str)]
    order = [g["id"] for g in gdecl]
    lines = [ln for ln in doc.get("lines") or [] if isinstance(ln, dict)]
    for ln in lines:
        if ln.get("group") not in order:
            order.append(str(ln.get("group")))
    gt = {g["id"]: g.get("title") or titles.get(g["id"], g["id"]) for g in gdecl}
    byid = {}
    for gid in order:
        rows = []
        for i, ln in enumerate(lines):
            if str(ln.get("group")) != gid:
                continue
            lid = ln.get("id") if isinstance(ln.get("id"), str) else "#%d" % i
            f = res["lines"].get(lid) or {}
            view = {"id": lid, "title": ln.get("title") or "", "kind": ln.get("kind") or "", "what": ln.get("what") or "",
                    "why": ln.get("why") or "", "numbers": ln.get("numbers") or "", "fitted": ln.get("fitted") or "",
                    "chain": chain(ln, nl), "errors": f.get("errors", []), "notes": f.get("notes", []),
                    "hash": line_hash(ln)}
            rows.append(view)
            refs = {x["ref"] for x in view["chain"] if x["t"] == "part"} | {
                tp["ref"] for x in view["chain"] if x["t"] == "net" for tp in x["taps"] if isinstance(tp["ref"], str)}
            for r in refs:
                byid.setdefault(r, [])
                if lid not in byid[r]:
                    byid[r].append(lid)
        model["groups"].append({"id": gid, "title": gt.get(gid) or titles.get(gid) or gid, "known": gid in GROUP_IDS,
                                "lines": sorted(rows, key=lambda v: natkey(v["id"]))})
    model["part_lines"] = {r: sorted(v, key=natkey) for r, v in sorted(byid.items(), key=lambda x: natkey(x[0]))}
    return model


# ------------------------------------------------------------------------------------------------ CLI
def jsonable(res):
    """The result as plain JSON values (sets -> sorted lists)."""
    return json.loads(json.dumps(res, default=sorted))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="lines.py", description="validate <D>/08_review_gate/lines.json (every part and "
                                 "every net on an explained line) against a KiCad netlist")
    ap.add_argument("--design", required=True)
    ap.add_argument("--netlist", help="default <D>/02_circuit/build/<NAME>.net (relative = against the design folder)")
    ap.add_argument("--lines", help="default <D>/08_review_gate/lines.json (relative = against the design folder)")
    ap.add_argument("--pin-names", help="KiCad-export netlist for pin names when the netlist has none (display only; "
                                        "default <D>/02_circuit/build/sch/sch.net)")
    ap.add_argument("--json", action="store_true", help="print the full result before the LINES_ line")
    a = ap.parse_args(argv)
    ddir, n0, l0, p0 = design_paths(a.design)
    needs_dir = not (a.netlist and a.lines) or not all(pathlib.Path(x).is_absolute() for x in (a.netlist, a.lines))
    if needs_dir and not ddir.is_dir():                  # defaults / relative paths need the design folder
        print("LINES_FAIL %s" % json.dumps({"error": "design folder %s does not exist" % ddir}))
        return 1

    def at(x, d0):
        if not x:
            return d0
        p = pathlib.Path(x)
        return p if p.is_absolute() else ddir / p

    res = check(at(a.netlist, n0), at(a.lines, l0), design=a.design, pin_names=at(a.pin_names, p0))
    if a.json:
        print(json.dumps(jsonable(res), indent=1, ensure_ascii=False))
    print(marker(res))
    return 0 if res["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
