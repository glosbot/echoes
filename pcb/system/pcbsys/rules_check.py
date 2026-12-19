"""DRC rule-file guard (audit M4) and per-rule calibration.

kicad-cli 9.0.8 silently ignores a malformed `.kicad_dru` (0 violations, exit 0, empty stderr),
which would turn G5 into a false PASS. Every pcbsys DRC therefore:
  1. parse-checks the rule file (balanced s-expression, `(version 1)`, every rule named and with a
     constraint, the `pcbsys canary sentinel` rule present), and
  2. runs a canary DRC on a scratch copy of the same board with a 1.0 mm track on net
     PCBSYS_CANARY; only the sentinel rule (max width 0.5 mm) can flag it, so a missing
     "rule 'pcbsys canary sentinel'" violation proves the rules were not loaded -> FAIL.
check_profile also runs one fixture per rule class, with and without the rule file, and records
which violations the rule file is responsible for.
"""

import os
import pathlib
import re
import shutil
import subprocess
import tempfile

from . import hooks
from .util import SYS_REL, dumps_json, load_json, now_iso, repo_root, sha256_file, stamp, to_rel, write_once

SCRIPTS = pathlib.Path(__file__).resolve().parent / "kicad_scripts"
SENTINEL = "pcbsys canary sentinel"
CONSTRAINTS = {"track_width", "clearance", "hole_size", "via_diameter", "annular_width", "hole_to_hole",
               "edge_clearance", "text_thickness", "text_height", "silk_clearance", "hole_clearance",
               "courtyard_clearance", "diff_pair_gap", "diff_pair_uncoupled", "length", "skew", "via_count",
               "disallow", "zone_connection", "thermal_relief_gap", "thermal_spoke_width", "min_resolved_spokes",
               "physical_clearance", "physical_hole_clearance", "track_angle", "connection_width",
               "assertion", "bridged_mask", "solder_mask_expansion", "solder_paste_abs_margin",
               "solder_paste_rel_margin", "creepage"}
CASES = {"track_width": "track_width", "clearance": "clearance", "via_drill": "drill_out_of_range",
         "via_diameter": "via_diameter", "annular": "annular_width", "hole_to_hole": "hole_to_hole",
         "edge": "copper_edge_clearance", "canary": "track_width"}


class RulesError(RuntimeError):
    pass


def _tokens(text):
    text = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    return re.findall(r'\(|\)|"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|[^\s()]+', text)


def parse_dru(path):
    """Return the list of rule names; raise RulesError on any structural problem."""
    toks = _tokens(pathlib.Path(path).read_text(encoding="utf-8"))
    stack, top = [], []
    cur = top
    for t in toks:
        if t == "(":
            stack.append(cur)
            cur = []
        elif t == ")":
            if not stack:
                raise RulesError("unbalanced ')' in %s" % path)
            done, cur = cur, stack.pop()
            cur.append(done)
        else:
            cur.append(t)
    if stack:
        raise RulesError("unbalanced '(' in %s (%d open)" % (path, len(stack)))
    if not top or top[0] != ["version", "1"]:
        raise RulesError("%s must start with (version 1)" % path)
    names = []
    for node in top[1:]:
        if not isinstance(node, list) or not node or node[0] != "rule" or len(node) < 3:
            raise RulesError("unexpected top-level form %r" % (node[:2] if isinstance(node, list) else node))
        name = node[1].strip('"')
        cons = [c for c in node[2:] if isinstance(c, list) and c and c[0] == "constraint"]
        if not cons:
            raise RulesError("rule %r has no constraint" % name)
        for c in cons:
            if len(c) < 2 or c[1] not in CONSTRAINTS:
                raise RulesError("rule %r: unknown constraint %r" % (name, c[1] if len(c) > 1 else None))
        names.append(name)
    if len(set(names)) != len(names):
        raise RulesError("duplicate rule names")
    if SENTINEL not in names:
        raise RulesError("%s lacks the %r rule" % (path, SENTINEL))
    return names


SENTINEL_RULE = ("\n# pcbsys rules-loaded sentinel (appended by pcbsys to a flow-local rule file)\n"
                 "(rule \"pcbsys canary sentinel\"\n\t(condition \"A.NetName == 'PCBSYS_CANARY'\")\n"
                 "\t(constraint track_width (max 0.5mm)))\n")


def with_sentinel(rule_file, dest):
    """Profile files carry the sentinel; a design-local file without it gets a copy with it appended."""
    text = pathlib.Path(rule_file).read_text(encoding="utf-8")
    dest = pathlib.Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text if SENTINEL in text else text.rstrip("\n") + "\n" + SENTINEL_RULE, encoding="utf-8")
    return dest


def _drc(board, out_json, parity=False):
    argv = [hooks.tool("kicad_cli"), "pcb", "drc", "--format", "json", "--severity-all", "-o", str(out_json)]
    if parity:
        argv.append("--schematic-parity")
    r = hooks.run_kicad(argv + [str(board)], timeout=600)
    rep = load_json(out_json) if pathlib.Path(out_json).is_file() else {}
    return r.returncode, rep


def canary_drc(board, rule_file, work):
    """Scratch copy of `board` + its project + `rule_file`, add the canary track, DRC.
    Returns (loaded: bool, detail)."""
    work = pathlib.Path(work)
    work.mkdir(parents=True, exist_ok=True)
    board = pathlib.Path(board)
    src = work / ("canary_src" + board.suffix)
    shutil.copyfile(board, src)
    pro = board.with_suffix(".kicad_pro")
    dst = work / "canary.kicad_pcb"
    r = hooks.run_kicad([hooks.tool("kicad_python"), str(SCRIPTS / "fixture4l.py"), "canary", str(src), str(dst)],
                        timeout=300)
    if r.returncode != 0:
        return False, "canary board failed: %s" % r.stderr[-300:]
    if pro.is_file():
        shutil.copyfile(pro, dst.with_suffix(".kicad_pro"))
    shutil.copyfile(rule_file, dst.with_suffix(".kicad_dru"))
    code, rep = _drc(dst, work / "canary_drc.json")
    hit = [v for v in rep.get("violations", []) if SENTINEL in v.get("description", "")]
    return bool(hit), {"exit_code": code, "sentinel_violations": len(hit),
                       "rule_file_sha256": sha256_file(rule_file)}


def guarded_drc(board, rule_file, work, parity=False):
    """G5/flow DRC: parse-check, byte-identical `<board>.kicad_dru`, canary, then the real DRC."""
    board = pathlib.Path(board)
    work = pathlib.Path(work)
    res = {"rule_file": str(rule_file), "rule_file_sha256": sha256_file(rule_file), "problems": []}
    try:
        res["rules"] = parse_dru(rule_file)
    except RulesError as exc:
        res["problems"].append("rule file invalid: %s" % exc)
        return res
    local = board.with_suffix(".kicad_dru")
    if not local.is_file() or local.read_bytes() != pathlib.Path(rule_file).read_bytes():
        res["problems"].append("%s is not a byte copy of %s" % (local.name, rule_file))
        return res
    loaded, detail = canary_drc(board, rule_file, work / "canary")
    res["canary"] = detail
    if not loaded:
        res["problems"].append("rules not loaded: canary sentinel violation absent")
        return res
    code, rep = _drc(board, work / "drc.json", parity=parity)
    sev = {}
    for v in rep.get("violations", []):
        sev[v.get("severity")] = sev.get(v.get("severity"), 0) + 1
    res.update(exit_code=code, by_severity=sev, errors=sev.get("error", 0),
               unconnected=len(rep.get("unconnected_items", [])), parity=len(rep.get("schematic_parity", [])),
               types=sorted({v["type"] for v in rep.get("violations", [])}))
    return res


def profile(pid):
    prof = {p["id"]: p for p in load_json(repo_root() / SYS_REL / "fab_rules/profiles.json")["profiles"]}
    return prof[pid]


def _case(case, rule_file, work):
    pcb = pathlib.Path(work) / ("%s.kicad_pcb" % case)
    r = hooks.run_kicad([hooks.tool("kicad_python"), str(SCRIPTS / "rule_cases.py"), case, str(pcb)], timeout=300)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-400:])
    out = {}
    for label, dru in (("with_rules", rule_file), ("without_rules", None)):
        d = pathlib.Path(work) / label
        d.mkdir(exist_ok=True)
        b = d / pcb.name
        shutil.copyfile(pcb, b)
        if pcb.with_suffix(".kicad_pro").is_file():
            shutil.copyfile(pcb.with_suffix(".kicad_pro"), b.with_suffix(".kicad_pro"))
        if dru:
            shutil.copyfile(dru, b.with_suffix(".kicad_dru"))
        code, rep = _drc(b, d / ("%s.json" % case))
        v = [x for x in rep.get("violations", []) if "dangling" not in x["type"]]
        out[label] = {"exit_code": code, "types": sorted({x["type"] for x in v}),
                      "descriptions": sorted({x["description"][:120] for x in v}),
                      "unconnected": len(rep.get("unconnected_items", []))}
    return out


def check_profile(pid="fab_4l_std_1oz_v1", write=True, rule_file=None):
    p = profile(pid)
    rule_file = pathlib.Path(rule_file or repo_root() / p["rule_file"])
    rep = {"kind": "profile_rule_check", "profile": pid, "created_at": now_iso(), "rule_file": to_rel(rule_file)
           if str(rule_file).startswith(str(repo_root())) else str(rule_file),
           "rule_file_sha256": sha256_file(rule_file), "kicad_cli": hooks.kicad_version()["stdout"].strip(),
           "cases": {}, "problems": []}
    try:
        rep["rules"] = parse_dru(rule_file)
    except RulesError as exc:
        rep["problems"].append(str(exc))
    with tempfile.TemporaryDirectory(prefix="pcbsys_dru_") as work:
        base = _case("base", rule_file, work)
        rep["cases"]["base"] = base
        b = base["with_rules"]
        if b["exit_code"] != 0 or b["types"] or b["unconnected"]:
            rep["problems"].append("positive base board not clean: %s" % b)
        for case, vtype in CASES.items():
            c = _case(case, rule_file, work)
            c["expected_type"] = vtype
            c["rule_attributable"] = vtype not in c["without_rules"]["types"] or any(
                "fab4l" in d or "pcbsys" in d for d in c["with_rules"]["descriptions"])
            rep["cases"][case] = c
            if vtype not in c["with_rules"]["types"]:
                rep["problems"].append("%s: expected %s with rules, got %s" % (case, vtype, c["with_rules"]["types"]))
        if not any(SENTINEL in d for d in rep["cases"]["canary"]["with_rules"]["descriptions"]):
            rep["problems"].append("canary sentinel did not fire")
    rep["pass"] = not rep["problems"]
    if write:
        out = repo_root() / SYS_REL / "calibration" / ("%s_rules_%s.json" % (stamp(), pid))
        write_once(out, dumps_json(rep))
        rep["report_path"] = to_rel(out)
    return rep
