"""Layout gate checkers: G4 placement, G5 routed DRC, G9 routed connectivity (SYSTEM_DESIGN 6.1, 9.2, 10;
CONVENTIONS 3a). Called by checks.py (`pcbsys check G4|G5|G9`); each returns (code, reason, extra).

The board of a design is `03_layout/<D>.kicad_pcb`: the placed board at S4, the same file routed in place at S5
(SES import; CONVENTIONS 1: the routed board is the one hand-touched file). Nothing here writes into the design
folder: the board is probed read-only by KiCad's python (kicad_scripts/board_probe.py), its zones are refilled in
memory and a REFILLED copy is saved to a temp dir, and the guarded DRC (rules_check.guarded_drc: parse-checked rule
file, byte-identical `<board>.kicad_dru`, canary sentinel) runs on that copy with the design's own `.kicad_pro`.
A stored fill that differs from the refill is a FAIL (SYSTEM_DESIGN 6.1: pours are refilled before G4/G5 run). The
project's DRC severities are policed (drc_policy.py: nothing below KiCad's default, no exclusions).

Evidence (write-once gate dir): kicad_tools.json, drc_policy.json, probe_request.json, probe.json, drc.json,
canary_drc.json, guarded_drc.json, findings.json (+ G9: sch.net, board_manifest.json, connectivity.json,
critical_nets_check.json, probe_placed.json). Verdict: any FAIL finding -> FAIL; else any blocker -> BLOCKED; else
PASS. The reason names what was NOT checked (never a silent pass).
"""

import json
import math
import pathlib
import shutil
import tempfile

from . import connectivity, drc_policy, hooks, intent_check, limits_contract, limits_validate, rules_check, sch_tree
from .util import SYS_REL, load_json, pcb_root, repo_root, to_rel

PASS, FAIL, BLOCKED = 0, 1, 3
PROBE = pathlib.Path(__file__).resolve().parent / "kicad_scripts" / "board_probe.py"
G4_DRC_TYPES = ("courtyards_overlap", "malformed_courtyard", "silk_over_copper", "silk_overlap")
AREA_EPS = 1e-6                    # mm^2
OUTLINE_EXTRA_MM = 0.01            # outline tolerance = limits tessellation_chord_mm + this (KiCad arc/rounding)
SAMPLE_MM = 0.25                   # boundary sampling step of the outline comparison
POS_EPS = 1e-3                     # mm / deg for stackup, origin and pose comparisons
CRITICAL_SCHEMA = "echoes.pcb.critical_nets/1"
CRITICAL_KINDS = {"locked_route"}
CRITICAL_GROUP_KEYS = {"id", "kind", "nets", "net_class", "track_width_mm", "no_vias", "max_skew_mm",
                       "max_length_mm", "reason"}
K_DONE = ("rejected", "withdrawn")
NOT_CHECKED_G4 = ["anchors (part datum vs CAD constraint: needs verified manufacturer datums; G10 checks the 3D fit)",
                  "height_envelopes (component heights: G10)", "holes drill presence (keep-out circles are checked)"]
NOT_CHECKED_G9 = ["switching-loop geometry, antenna clearance and impedance (no G9 check in pcbsys 0.1.0; a "
                  "critical_nets.json group of such a kind is BLOCKED)"]


class Findings(object):
    def __init__(self):
        self.fails, self.blockers, self.notes = [], [], []

    def fail(self, code, detail):
        self.fails.append({"code": code, "detail": detail})

    def block(self, code, detail):
        self.blockers.append({"code": code, "detail": detail})

    def note(self, text):
        self.notes.append(text)

    def to_dict(self, **extra):
        return dict({"fails": self.fails, "blockers": self.blockers, "notes": self.notes}, **extra)

    def verdict(self, ok_reason):
        if self.fails:
            return FAIL, "%d finding(s): %s" % (len(self.fails), "; ".join("%s: %s" % (f["code"], f["detail"])
                                                                          for f in self.fails[:4])[:900])
        if self.blockers:
            return BLOCKED, "checks clean but %d blocker(s): %s" % (
                len(self.blockers), "; ".join("%s: %s" % (b["code"], b["detail"]) for b in self.blockers[:4])[:900])
        return PASS, ok_reason


def paths(design):
    d = pcb_root() / design
    lay = d / "03_layout"
    return {"design": d, "board": lay / ("%s.kicad_pcb" % design), "dru": lay / ("%s.kicad_dru" % design),
            "pro": lay / ("%s.kicad_pro" % design), "placement": lay / "placement.json",
            "critical": lay / "critical_nets.json", "placed": lay / "route" / ("%s.placed.kicad_pcb" % design),
            "limits": d / "01_limits" / "current.json",
            "netlist": d / sch_tree.design_rel(sch_tree.SKIDL_NET, design),
            "source": d / sch_tree.SOURCE_MANIFEST, "intent": d / "00_intent"}


def _write(ev, name, obj):
    (pathlib.Path(ev) / name).write_text(json.dumps(obj, indent=1, sort_keys=True, default=str), encoding="utf-8")


def pinned_tools(ev):
    """The lock's pinned kicad-cli / KiCad python (as G3). Returns problems (-> BLOCKED)."""
    try:
        tools = [hooks.pinned_tool(k) for k in ("kicad_cli", "kicad_python")]
    except (hooks.ToolMissing, hooks.UnsafePath) as exc:
        return ["the pinned KiCad install cannot be verified: %s" % exc]
    _write(ev, "kicad_tools.json", tools)
    return [p for t in tools for p in t["problems"]]


def load_limits(design):
    """(doc, validation dict, problem). Schema + rules, operational (a generated export), without the CAD-source
    freshness (V12, G1's job; the CAD modules are not G4 inputs)."""
    cur = paths(design)["limits"]
    if not cur.is_file():
        return None, None, "01_limits/current.json missing"
    res = limits_validate.validate_file(cur, operational=True, root=repo_root(), sources=False)
    if not res.valid:
        return None, res.to_dict(), "limits invalid: %s" % "; ".join(e["rule"] + " " + e["msg"] for e in res.errors[:3])
    doc = load_json(cur)
    if doc.get("design_id") != design:
        return None, res.to_dict(), "limits design_id %r != %r" % (doc.get("design_id"), design)
    return doc, res.to_dict(), None


def profile_rule_file(doc):
    """(profile id, absolute rule file) of the limits' fabrication profile, or raise KeyError / FileNotFoundError."""
    pid = doc["cad_constraints"]["board"]["fabrication_profile_id"]
    prof = {p["id"]: p for p in load_json(repo_root() / SYS_REL / "fab_rules/profiles.json")["profiles"]}
    if pid not in prof or not prof[pid].get("rule_file"):
        raise KeyError("fabrication profile %r has no rule file in profiles.json" % pid)
    rf = repo_root() / prof[pid]["rule_file"]
    if not rf.is_file():
        raise FileNotFoundError("rule file %s missing" % prof[pid]["rule_file"])
    return pid, rf


def gate_blockers(design, gid, F, doc=None, limits_res=None):
    """Declared blockers of `gid`: open intent items `blocks=<gid>`, limits validator blockers naming it (V10 transform
    calibration), open K-requests whose blocks_gates name it (SYSTEM_DESIGN 4.8 / 6.4). Each -> F.block."""
    idir = paths(design)["intent"]
    if idir.is_dir():
        it = intent_check.check(idir)
        for e in it["errors"]:                  # cannot tell whether the malformed marker names this gate
            F.block("intent_marker", e)
        for i in it["open"]:
            if gid in (i.get("blocks") or []):
                F.block("intent_open", "%s (%s) blocks=%s" % (i["id"], i["where"], gid))
    for b in (limits_res or {}).get("blockers", []):
        if gid in (b.get("blocks") or []):
            F.block("limits_" + b["rule"], b["msg"])
    if doc is not None:
        run = doc["identity"].get("cad_run_id")
        for k in doc.get("proposed_cad_changes") or []:
            if gid not in (k.get("blocks_gates") or []) or k.get("status") in K_DONE:
                continue
            if k.get("status") == "applied_in_cad" and k.get("applied_in_cad_run_id") == run:
                continue
            F.block("k_request", "%s (%s) blocks %s: %s" % (k["id"], k.get("status"), gid, k.get("summary", "")[:100]))


# ------------------------------------------------------------------------------------------------- geometry helpers

def to_kicad(pts, off):
    return [[round(x + off[0], 6), round(-y + off[1], 6)] for x, y in pts]


def circle(xy, r, n=48):
    """Circumscribed n-gon (conservative: contains the circle)."""
    rr = r / math.cos(math.pi / n)
    return [[xy[0] + rr * math.cos(2 * math.pi * i / n), xy[1] + rr * math.sin(2 * math.pi * i / n)] for i in range(n)]


def _samples(poly, step=SAMPLE_MM):
    out = []
    n = len(poly)
    for i in range(n):
        (x0, y0), (x1, y1) = poly[i], poly[(i + 1) % n]
        k = max(1, int(math.ceil(math.hypot(x1 - x0, y1 - y0) / step)))
        out += [(x0 + (x1 - x0) * j / k, y0 + (y1 - y0) * j / k) for j in range(k)]
    return out


def hausdorff(a, b):
    """Symmetric Hausdorff distance between two closed polygon boundaries (sampled at SAMPLE_MM + vertices)."""
    d1 = max(limits_validate.dist_to_boundary(p, b) for p in _samples(a))
    d2 = max(limits_validate.dist_to_boundary(p, a) for p in _samples(b))
    return max(d1, d2)


def run_probe(board, request, ev, name="probe", refilled=None):
    """Run board_probe.py; request/result JSON land in the evidence dir. Raises RuntimeError on a failed probe."""
    ev = pathlib.Path(ev)
    req_p, out_p = ev / ("%s_request.json" % name), ev / ("%s.json" % name)
    req_p.write_text(json.dumps(request, indent=1, sort_keys=True), encoding="utf-8")
    argv = [hooks.tool("kicad_python"), str(PROBE), "probe", str(board), str(req_p), str(out_p)]
    if refilled:
        argv.append(str(refilled))
    r = hooks.run_kicad(argv, timeout=900)
    if r.returncode != 0 or not out_p.is_file():
        raise RuntimeError("board probe exit %s: %s" % (r.returncode, (r.stderr or r.stdout)[-600:]))
    return load_json(out_p)


def guarded_drc_copy(refilled, design, P, rule_file, ev):
    """Guarded DRC on the refilled scratch copy with the design's.kicad_pro and.kicad_dru beside it. Returns the
    guarded_drc dict + the parsed drc report ({} when DRC did not run)."""
    scratch = pathlib.Path(refilled).parent
    for suf in (".kicad_pro", ".kicad_prl", ".kicad_dru"):          # SaveBoard may write its own project files
        q = pathlib.Path(refilled).with_suffix(suf)
        if q.exists():
            q.unlink()
    if P["pro"].is_file():
        shutil.copyfile(P["pro"], pathlib.Path(refilled).with_suffix(".kicad_pro"))
    if P["dru"].is_file():
        shutil.copyfile(P["dru"], pathlib.Path(refilled).with_suffix(".kicad_dru"))
    g = rules_check.guarded_drc(refilled, rule_file, scratch / "work")
    g["rule_file"] = to_rel(rule_file)
    rep = {}
    for src, dst in (("work/drc.json", "drc.json"), ("work/canary/canary_drc.json", "canary_drc.json")):
        if (scratch / src).is_file():
            shutil.copyfile(scratch / src, pathlib.Path(ev) / dst)
    if (pathlib.Path(ev) / "drc.json").is_file():
        rep = load_json(pathlib.Path(ev) / "drc.json")
    _write(ev, "guarded_drc.json", g)
    return g, rep


def _placement(P, F):
    """03_layout/placement.json (optional): {"roles": {role: ref}} and/or {"parts": {ref: {side | cad.side, role}}}."""
    if not P["placement"].is_file():
        return {}, {}
    try:
        doc = load_json(P["placement"])
    except ValueError as exc:
        F.fail("placement_json", "unreadable: %s" % exc)
        return {}, {}
    if not (isinstance(doc, dict) and isinstance(doc.get("roles", {}), dict) and isinstance(doc.get("parts", {}), dict)):
        F.fail("placement_json", "must be an object whose `roles` and `parts` are objects")
        return {}, {}
    roles = dict(doc.get("roles") or {})
    sides = {}
    for ref, row in (doc.get("parts") or {}).items():
        if not isinstance(row, dict):
            F.fail("placement_json", "parts.%s is not an object" % ref)
            continue
        side = row.get("side") or (row.get("cad") or {}).get("side")
        if side is not None:
            if side not in ("top", "bottom"):
                F.fail("placement_json", "%s side %r (top | bottom)" % (ref, side))
            else:
                sides[ref] = side
        if row.get("role"):
            roles.setdefault(row["role"], ref)
    return roles, sides


def _assembly_side(doc):
    for ch in doc.get("pcb_choices") or []:
        if ch.get("key") == "assembly_side":
            return ch.get("value")
    return None


def _netlist(P, F):
    try:
        return connectivity.load_netlist(P["netlist"])
    except Exception as exc:                                 # noqa: BLE001 - an unreadable netlist is a finding
        F.fail("netlist", "cannot read %s: %s" % (P["netlist"].name, exc))
        return None


def _free_board_only(fp):
    return fp["attrs"]["board_only"] and not fp["pads"]


# ------------------------------------------------------------------------------------------------------------ G4

def check_g4(design, ev):
    P = paths(design)
    ev = pathlib.Path(ev)
    F = Findings()
    if not P["board"].is_file():
        return BLOCKED, "pre_board: %s does not exist (placement not started)" % to_rel(P["board"]), {"scope": "pre_board"}
    tp = pinned_tools(ev)
    if tp:
        return BLOCKED, "KiCad tools are not the pinned install: %s" % tp, {}
    doc, lres, lprob = load_limits(design)
    if lprob:
        _write(ev, "limits_validation.json", lres or {})
        return BLOCKED, "cannot check placement against the limits: %s" % lprob, {}
    if not P["netlist"].is_file():
        return BLOCKED, "default netlist %s missing (S3 build)" % to_rel(P["netlist"]), {}
    try:
        pid, rule_file = profile_rule_file(doc)
    except (KeyError, FileNotFoundError) as exc:
        return BLOCKED, str(exc), {}
    cc = doc["cad_constraints"]
    tol = cc["tolerances"]
    off = doc["transforms"]["kicad"]["origin_offset_mm"]
    gate_blockers(design, "G4", F, doc, lres)
    pol = drc_policy.evaluate(P["pro"] if P["pro"].is_file() else None)
    _write(ev, "drc_policy.json", pol)
    for v in pol["violations"]:
        F.fail("drc_project_policy", v)
    roles, sides = _placement(P, F)
    copper_m = tol["board_outline_fab_mm"]
    comp_m = tol["assembly_placement_mm"] + tol["board_outline_fab_mm"]
    all_cu = limits_validate.LAYERS[cc["board"]["layer_count"]]
    regions = [{"id": "keepout:%s" % k["id"], "polygon": to_kicad(k["polygon"], off), "layers": k["layers"],
                "forbids": k["forbids"], "copper_margin_mm": copper_m, "component_margin_mm": comp_m}
               for k in cc["keepouts"]]
    regions += [{"id": "hole:%s" % h["id"], "polygon": to_kicad(circle(h["xy"], h["keepout_dia_mm"] / 2.0), off),
                 "layers": all_cu, "forbids": ["copper", "components_top", "components_bottom"],
                 "copper_margin_mm": copper_m, "component_margin_mm": comp_m} for h in cc["holes"]]
    allowances = []
    for a in cc["overhang_allowances"]:
        refs = [roles[r] for r in a["allowed_roles"] if r in roles]
        miss = [r for r in a["allowed_roles"] if r not in roles]
        if miss:
            F.note("overhang allowance %s: role(s) %s not bound to a ref in 03_layout/placement.json (no part may use "
                   "it)" % (a["id"], miss))
        allowances.append({"id": a["id"], "polygon": to_kicad(a["polygon"], off), "side": a["side"], "refs": refs,
                           "max_beyond_outline_mm": a["max_beyond_outline_mm"]})
    outline_k = to_kicad(cc["outline"]["polygon"], off)
    request = {"regions": regions, "outline": outline_k, "outline_inset_mm": tol["assembly_placement_mm"],
               "allowances": allowances, "critical_nets": []}
    scratch = pathlib.Path(tempfile.mkdtemp(prefix="pcbsys_g4_"))
    try:
        refilled = scratch / P["board"].name
        try:
            pr = run_probe(P["board"], request, ev, refilled=refilled)
        except (RuntimeError, hooks.ToolMissing) as exc:
            F.fail("board_probe", str(exc))
            _write(ev, "findings.json", F.to_dict())
            return FAIL, "board could not be probed: %s" % str(exc)[:400], {}
        for p in pr["problems"]:
            F.fail("probe", p)
        _g4_board(pr, doc, cc, off, P, F, roles, sides, allowances, outline_k)
        g, rep = guarded_drc_copy(refilled, design, P, rule_file, ev)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    for p in g["problems"]:
        F.fail("drc_guard", p)
    viol = rep.get("violations", []) if rep else []
    errs = [v for v in viol if v.get("severity") == "error"]
    g4t = [v for v in viol if v.get("type") in G4_DRC_TYPES]
    if not g["problems"]:
        if errs:
            F.fail("drc_errors", "%d error-severity violation(s): %s" % (len(errs), sorted({v["type"] for v in errs})))
        if g4t:
            F.fail("drc_placement", "%d courtyard / silk violation(s) (any severity): %s"
                   % (len(g4t), sorted({v["type"] for v in g4t})))
        F.note("DRC: %d unconnected item(s) allowed before routing; severities %s" % (
            len(rep.get("unconnected_items", [])), g.get("by_severity")))
    fit = limits_fit_status(lres)
    _write(ev, "findings.json", F.to_dict(not_checked=NOT_CHECKED_G4, profile=pid, limits_fit_status=fit))
    nfp = len(pr["footprints"])
    code, reason = F.verdict(
        "placement: %d footprints == default netlist, outline within %.3f mm, %d keep-out/hole region(s) clear, fill "
        "current, DRC (%s, canary fired) 0 errors, 0 courtyard/silk violations (%d unconnected allowed pre-route); "
        "NOT checked: %s" % (nfp, cc["outline"]["tessellation_chord_mm"] + OUTLINE_EXTRA_MM, len(regions), pid,
                             len(rep.get("unconnected_items", [])), "; ".join(NOT_CHECKED_G4)))
    if fit != limits_contract.FIT_NOT_DECLARED:
        reason = "[limits fit_status %s] %s" % (fit, reason)
    return code, reason, {"limits_fit_status": fit}


def limits_fit_status(lres):
    return limits_contract.limits_fit_status(lres)


def _g4_board(pr, doc, cc, off, P, F, roles, sides, allowances, outline_k):
    b = cc["board"]
    if pr["copper_layers"] != b["layer_count"]:
        F.fail("stackup", "board has %d copper layers, limits %d" % (pr["copper_layers"], b["layer_count"]))
    if abs(pr["thickness_mm"] - b["thickness_mm"]) > POS_EPS:
        F.fail("stackup", "board thickness %.3f mm, limits %.3f mm" % (pr["thickness_mm"], b["thickness_mm"]))
    if max(abs(pr["aux_origin_mm"][i] - off[i]) for i in (0, 1)) > POS_EPS:
        F.fail("origin", "aux origin %s != transforms.kicad.origin_offset_mm %s" % (pr["aux_origin_mm"], off))
    if pr["zones"]["stale"]:
        F.fail("fill_stale", "zone fill not current (refill before G4, SYSTEM_DESIGN 6.1): %s" % pr["zones"]["stale"][:6])
    # footprints vs the default netlist ---------------------------------------------------------------------------
    net = _netlist(P, F)
    fps = pr["footprints"]
    by = {}
    for fp in fps:
        by.setdefault(fp["ref"], []).append(fp)
    if net is not None:
        missing = sorted(r for r in net if r not in by)
        dup = sorted(r for r, v in by.items() if len(v) > 1)
        extra = sorted(r for r, v in by.items() if r not in net and not all(_free_board_only(f) for f in v))
        free = sorted(r for r, v in by.items() if r not in net and all(_free_board_only(f) for f in v))
        if missing:
            F.fail("footprint_missing", "%d netlist part(s) not on the board: %s" % (len(missing), missing[:20]))
        if dup:
            F.fail("footprint_duplicate", "placed more than once: %s" % dup[:20])
        if extra:
            F.fail("footprint_extra", "%d board footprint(s) not in the netlist: %s" % (len(extra), extra[:20]))
        if free:
            F.note("board-only footprints without nets (allowed, not in the netlist): %s" % free)
        for ref, comp in sorted(net.items()):
            if ref not in by:
                continue
            want = comp.get("footprint")
            if not want:
                F.fail("footprint_id", "%s has no footprint in the netlist" % ref)
            for fp in by[ref]:
                if want and fp["fpid"] != want:
                    F.fail("footprint_id", "%s is %s on the board, %s in the netlist" % (ref, fp["fpid"], want))
    for fp in fps:
        if _free_board_only(fp):
            continue
        if fp["courtyard_mm2"]["own_side"] <= AREA_EPS:
            F.fail("courtyard_missing", "%s (%s) has no courtyard on its side %s: overlap and keep-outs cannot be "
                   "proven" % (fp["ref"], fp["fpid"], fp["side"]))
    # outline + cutouts ------------------------------------------------------------------------------------------
    tol_o = cc["outline"]["tessellation_chord_mm"] + OUTLINE_EXTRA_MM
    cons = pr["outline"]["contours"]
    if not pr["outline"]["ok"] or len(cons) != 1:
        F.fail("outline", "Edge.Cuts must form exactly one closed outline (pcbnew: ok=%s, %d outline(s))"
               % (pr["outline"]["ok"], len(cons)))
    else:
        d = hausdorff(cons[0]["outer"], outline_k)
        if d > tol_o:
            F.fail("outline", "board outline deviates %.4f mm from the limits outline (tolerance %.3f)" % (d, tol_o))
        holes = [h for h in cons[0]["holes"]]
        used = set()
        for c in cc["cutouts"]:
            ck = to_kicad(c["polygon"], off)
            best = min(((hausdorff(h, ck), i) for i, h in enumerate(holes) if i not in used), default=None)
            if best is None or best[0] > tol_o:
                F.fail("cutout", "limits cutout %s not cut from the board within %.3f mm%s" % (
                    c["id"], tol_o, "" if best is None else " (closest board hole %.4f mm off)" % best[0]))
            else:
                used.add(best[1])
        for i, h in enumerate(holes):
            if i not in used:
                F.fail("cutout", "board has an internal cutout the limits do not declare (near %s)" % h[0])
    # keep-out regions ------------------------------------------------------------------------------------------
    for r in pr["regions"]:
        if r["intrusions"]:
            F.fail("keepout", "%s: %d intrusion(s), e.g. %s" % (r["id"], r["intrusions"],
                                                                 ["%s %s %s" % (h["kind"], h["what"], h["layer"] or "")
                                                                  for h in r["listed"][:5]]))
    # overhang -----------------------------------------------------------------------------------------------------
    amax = {a["id"]: a["max_beyond_outline_mm"] for a in allowances}
    tol_a = cc["tolerances"]["assembly_placement_mm"]
    for o in pr["overhang"]:
        if o["unallowed_mm2"] > AREA_EPS:
            F.fail("overhang", "%s courtyard leaves the outline (or its %.2f mm assembly margin) by %.4f mm^2 outside "
                   "any overhang allowance for it" % (o["ref"], tol_a, o["unallowed_mm2"]))
        elif o["allowances"]:
            reach = max([0.0] + [limits_validate.dist_to_boundary(p, outline_k) for p in o["outside_points"]
                                 if not limits_validate.point_in_polygon(p, outline_k)]) + tol_a
            lim = max(amax[a] for a in o["allowances"])
            if reach > lim + 1e-6:
                F.fail("overhang", "%s reaches %.3f mm beyond the outline incl. %.2f assembly tolerance (allowance %s "
                       "max %.3f)" % (o["ref"], reach, tol_a, o["allowances"], lim))
    # sides ---------------------------------------------------------------------------------------------------------
    aside = _assembly_side(doc)
    for fp in fps:
        want = sides.get(fp["ref"])
        if want and fp["side"] != want:
            F.fail("side", "%s is on the %s, placement.json says %s" % (fp["ref"], fp["side"], want))
        if aside in ("top", "bottom") and fp["side"] != aside and not fp["attrs"]["exclude_from_bom"] \
                and not _free_board_only(fp):
            F.fail("side", "%s (assembled: not excluded from the BOM) is on the %s; limits pcb_choices assembly_side "
                   "= %s" % (fp["ref"], fp["side"], aside))
    unknown = sorted(set(sides) - set(by))
    if unknown:
        F.fail("placement_json", "placement.json names refs not on the board: %s" % unknown[:20])
    if not sides and aside not in ("top", "bottom"):
        F.note("no side statement (no placement.json sides, assembly_side %r): sides not checked" % aside)


# ------------------------------------------------------------------------------------------------------------ G5

def check_g5(design, ev):
    P = paths(design)
    ev = pathlib.Path(ev)
    F = Findings()
    if not P["board"].is_file():
        return BLOCKED, "board missing: %s" % to_rel(P["board"]), {}
    tp = pinned_tools(ev)
    if tp:
        return BLOCKED, "KiCad tools are not the pinned install: %s" % tp, {}
    doc, lres, lprob = load_limits(design)
    if lprob:
        return BLOCKED, "the fabrication profile cannot be read from the limits: %s" % lprob, {}
    try:
        pid, rule_file = profile_rule_file(doc)
    except (KeyError, FileNotFoundError) as exc:
        return BLOCKED, str(exc), {}
    gate_blockers(design, "G5", F, doc, lres)
    pol = drc_policy.evaluate(P["pro"] if P["pro"].is_file() else None)
    _write(ev, "drc_policy.json", pol)
    for v in pol["violations"]:
        F.fail("drc_project_policy", v)
    scratch = pathlib.Path(tempfile.mkdtemp(prefix="pcbsys_g5_"))
    try:
        refilled = scratch / P["board"].name
        try:
            pr = run_probe(P["board"], {"regions": [], "outline": None, "critical_nets": []}, ev, refilled=refilled)
        except (RuntimeError, hooks.ToolMissing) as exc:
            F.fail("board_probe", str(exc))
            _write(ev, "findings.json", F.to_dict())
            return FAIL, "board could not be probed: %s" % str(exc)[:400], {}
        for p in pr["problems"]:
            F.fail("probe", p)
        if pr["zones"]["stale"]:
            F.fail("fill_stale", "zone fill not current after routing (refill before G5): %s" % pr["zones"]["stale"][:6])
        g, rep = guarded_drc_copy(refilled, design, P, rule_file, ev)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    for p in g["problems"]:
        F.fail("drc_guard", p)
    if not g["problems"]:
        if g["errors"]:
            F.fail("drc_errors", "%d error-severity violation(s): %s" % (g["errors"], g["types"][:8]))
        if g["unconnected"]:
            F.fail("unconnected", "%d unconnected item(s): the board is not fully routed" % g["unconnected"])
    _write(ev, "findings.json", F.to_dict(profile=pid))
    code, reason = F.verdict("routed board DRC clean with %s (rules loaded: canary fired), 0 errors, 0 unconnected, "
                             "fill current; warnings %d" % (pid, (g.get("by_severity") or {}).get("warning", 0)))
    return code, reason, {}


# ------------------------------------------------------------------------------------------------------------ G9

def _schematic_root(design, F):
    d = pcb_root() / design
    roots = [d / sch_tree.design_rel(r, design) for r in sch_tree.ROOTS]
    present = [r for r in roots if r.is_file()]
    if len(present) > 1:
        F.fail("schematic_root", "two schematic roots, ambiguous: %s" % [to_rel(r) for r in present])
        return None
    if not present:
        return None
    sch = present[0]
    circuit = d / sch_tree.CIRCUIT
    declared = sorted(p for g in sch_tree.SHEET_GLOBS for p in circuit.parent.glob(g))
    tree = sch_tree.walk(sch, circuit, declared)
    req, opt = sch_tree.gate_patterns(design)
    unc = sch_tree.uncovered([circuit / f for f in tree["files"]], [repo_root() / p for p in req + opt])
    for p in tree["problems"]:
        F.fail("hierarchy", p)
    if unc:
        F.fail("hierarchy", "hierarchy files outside the declared inputs: %s" % [to_rel(u) for u in unc])
    return sch


def _critical_spec(P, F):
    """Parse 03_layout/critical_nets.json; returns the group list (None when unusable)."""
    try:
        doc = load_json(P["critical"])
    except ValueError as exc:
        F.fail("critical_nets", "unreadable: %s" % exc)
        return None
    if not isinstance(doc, dict) or doc.get("schema") != CRITICAL_SCHEMA:
        F.fail("critical_nets", "schema must be %s" % CRITICAL_SCHEMA)
        return None
    extra = sorted(set(doc) - {"schema", "design", "groups", "none_reason", "note"})
    if extra:
        F.fail("critical_nets", "unknown keys %s" % extra)
    groups = doc.get("groups")
    if not isinstance(groups, list):
        F.fail("critical_nets", "groups must be a list")
        return None
    if not groups:
        if not (isinstance(doc.get("none_reason"), str) and doc["none_reason"].strip()):
            F.fail("critical_nets", "an empty group list needs a written none_reason")
            return None
        F.note("no critical nets declared: %s" % doc["none_reason"].strip()[:200])
        return []
    ok = []
    for g in groups:
        if not isinstance(g, dict):
            F.fail("critical_nets", "group is not an object: %r" % (g,))
            continue
        bad = sorted(set(g) - CRITICAL_GROUP_KEYS)
        miss = sorted({"id", "kind", "nets", "reason"} - set(g))
        if bad or miss:
            F.fail("critical_nets", "group %s: unknown keys %s, missing %s" % (g.get("id"), bad, miss))
            continue
        if g["kind"] not in CRITICAL_KINDS:
            F.block("critical_kind", "group %s kind %r has no G9 check in pcbsys 0.1.0 (implemented: %s)"
                    % (g["id"], g["kind"], sorted(CRITICAL_KINDS)))
            continue
        need = {"net_class", "track_width_mm", "no_vias"} - set(g)
        if need or not (isinstance(g["nets"], list) and g["nets"] and all(isinstance(n, str) for n in g["nets"])):
            F.fail("critical_nets", "group %s: locked_route needs nets (non-empty), net_class, track_width_mm, no_vias "
                   "(missing %s)" % (g["id"], sorted(need)))
            continue
        if "max_skew_mm" in g and len(g["nets"]) != 2:
            F.fail("critical_nets", "group %s: max_skew_mm needs exactly two nets" % g["id"])
            continue
        ok.append(g)
    return ok


def _check_critical(groups, pr, placed, F):
    """route4l's protections on the design board: locked, class + widths, no vias, length / skew, and the critical
    copper + footprint poses identical to the pre-route placed board."""
    items = pr["critical"]["items"]
    rows = []
    classes = {k.lstrip("/"): v for k, v in pr["net_classes"].items()}
    for g in groups:
        nets = g["nets"]
        mine = [i for i in items if i["net"] in nets]
        row = {"group": g["id"], "nets": nets}
        for n in nets:
            if not any(i["net"] == n and i["class"] != "PCB_VIA" for i in mine):
                F.fail("critical_unrouted", "%s: net %s has no track on the board" % (g["id"], n))
            if n not in classes:
                F.fail("critical_net_missing", "%s: net %s is not on the board" % (g["id"], n))
            elif classes[n][0] != g["net_class"]:
                F.fail("critical_class", "%s: net %s is in class %s, declared %s" % (g["id"], n, classes[n][0],
                                                                                  g["net_class"]))
        unlocked = [i for i in mine if not i["locked"]]
        if unlocked:
            F.fail("critical_unlocked", "%s: %d critical item(s) not locked (the autorouter may have made them): %s"
                   % (g["id"], len(unlocked), [(i["net"], i["class"], i["start"]) for i in unlocked[:4]]))
        widths = sorted({i["width"] for i in mine if i["class"] != "PCB_VIA"})
        if any(abs(w - g["track_width_mm"]) > 1e-4 for w in widths):
            F.fail("critical_width", "%s: track widths %s, declared %s mm" % (g["id"], widths, g["track_width_mm"]))
        vias = [i for i in mine if i["class"] == "PCB_VIA"]
        if g["no_vias"] and vias:
            F.fail("critical_vias", "%s: %d via(s) on a no-via critical group" % (g["id"], len(vias)))
        L = {n: pr["critical"]["length_mm"].get(n, 0.0) for n in nets}
        row.update(widths=widths, vias=len(vias), length_mm=L, unlocked=len(unlocked))
        if g.get("max_length_mm") is not None:
            over = {n: v for n, v in L.items() if v > g["max_length_mm"]}
            if over:
                F.fail("critical_length", "%s: %s longer than %.3f mm" % (g["id"], over, g["max_length_mm"]))
        if g.get("max_skew_mm") is not None:
            skew = abs(L[nets[0]] - L[nets[1]])
            row["skew_mm"] = round(skew, 4)
            if skew > g["max_skew_mm"]:
                F.fail("critical_skew", "%s: skew %.4f mm > %.4f mm" % (g["id"], skew, g["max_skew_mm"]))
        if placed is not None:
            before = sorted(json.dumps(i, sort_keys=True) for i in placed["critical"]["items"] if i["net"] in nets)
            after = sorted(json.dumps(i, sort_keys=True) for i in mine)
            if not before:
                F.fail("critical_preroute", "%s: the pre-route board has no critical copper (it must be pre-routed and "
                       "locked before autorouting, SYSTEM_DESIGN 9.2)" % g["id"])
            elif before != after:
                F.fail("critical_modified", "%s: critical copper differs from the pre-route board (%d before, %d after)"
                       % (g["id"], len(before), len(after)))
            row["preroute_equal"] = before == after
        rows.append(row)
    if placed is not None and placed["poses"] != pr["poses"]:
        moved = sorted(r for r in set(placed["poses"]) | set(pr["poses"]) if placed["poses"].get(r) != pr["poses"].get(r))
        F.fail("poses_moved", "footprints moved or changed between the pre-route and the routed board: %s" % moved[:12])
    return rows


def check_g9(design, ev):
    P = paths(design)
    ev = pathlib.Path(ev)
    F = Findings()
    if not P["board"].is_file():
        return BLOCKED, "routed board missing: %s" % to_rel(P["board"]), {}
    missing = [to_rel(p) for p in (P["source"], P["netlist"]) if not p.is_file()]
    if missing:
        return BLOCKED, "G9 inputs missing: %s" % missing, {}
    tp = pinned_tools(ev)
    if tp:
        return BLOCKED, "KiCad tools are not the pinned install: %s" % tp, {}
    sch = _schematic_root(design, F)
    if sch is None and not F.fails:
        return BLOCKED, "no schematic root (02_circuit/<D>.kicad_sch or 02_circuit/build/<D>.kicad_sch)", {}
    gate_blockers(design, "G9", F)
    groups = None
    if not P["critical"].is_file():
        F.block("critical_nets_missing", "%s absent: declare the critical nets (SYSTEM_DESIGN 9.2) or an empty list "
                "with a none_reason" % to_rel(P["critical"]))
    else:
        groups = _critical_spec(P, F)
    res = None
    if sch is not None:
        try:
            r = hooks.sch_export_netlist(sch, ev / "sch.net")
            if r["exit_code"] != 0:
                F.fail("schematic_netlist", "kicad-cli sch export netlist exit %s: %s" % (r["exit_code"],
                                                                                         r["stderr"][-300:]))
            bm = hooks.board_manifest(P["board"], ev / "board_manifest.json")
            if bm["exit_code"] != 0:
                F.fail("board_manifest", bm["stderr"][-300:])
        except hooks.ToolMissing as exc:
            return BLOCKED, str(exc), {}
        if not F.fails:
            res = connectivity.compare(("source", P["source"]), [("skidl_netlist", P["netlist"]),
                                                                  ("schematic", ev / "sch.net"),
                                                                  ("routed_board", ev / "board_manifest.json")])
            _write(ev, "connectivity.json", res)
            for label, c in res["comparisons"].items():
                if not c["equal"]:
                    F.fail("connectivity", "source vs %s: %d difference(s), first %s" % (label, len(c["differences"]),
                                                                                         c["differences"][:6]))
            if not res["pass"] and all(c["equal"] for c in res["comparisons"].values()):
                F.fail("connectivity", "empty source manifest (no pins compared)")
    crit_nets = sorted({n for g in groups or [] for n in g["nets"]})
    try:
        pr = run_probe(P["board"], {"regions": [], "outline": None, "critical_nets": crit_nets}, ev)
    except (RuntimeError, hooks.ToolMissing) as exc:
        F.fail("board_probe", str(exc))
        pr = None
    placed = None
    if pr is not None:
        for p in pr["problems"]:
            F.fail("probe", p)
        if pr["unconnected"]:
            F.fail("unconnected", "%d unconnected item(s) on the routed board (pcbnew connectivity)" % pr["unconnected"])
        if groups:
            if not P["placed"].is_file():
                F.block("preroute_missing", "%s absent: the untouched-critical-copper proof needs the placed board the "
                        "routing started from" % to_rel(P["placed"]))
            else:
                try:
                    placed = run_probe(P["placed"], {"regions": [], "outline": None, "critical_nets": crit_nets}, ev,
                                       name="probe_placed")
                except (RuntimeError, hooks.ToolMissing) as exc:
                    F.fail("board_probe", "pre-route board: %s" % exc)
            rows = _check_critical(groups, pr, placed, F)
            _write(ev, "critical_nets_check.json", rows)
    _write(ev, "findings.json", F.to_dict(not_checked=NOT_CHECKED_G9))
    code, reason = F.verdict(
        "routed board == SKiDL source == SKiDL netlist == schematic over %s pins / %s parts, 0 unconnected; critical "
        "groups %s (locked, class width, vias, length/skew, untouched since pre-route); NOT checked: %s"
        % ((res or {}).get("pins_compared"), (res or {}).get("parts"), [g["id"] for g in groups or []] or "none declared",
           "; ".join(NOT_CHECKED_G9)))
    return code, reason, {}
