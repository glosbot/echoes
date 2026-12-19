"""Constrained 4-layer routing round trip (audit M6 + M7; SYSTEM_DESIGN 9.2).

Fixture (kicad_scripts/fixture4l.py): 4 layers, 1.2 mm, net class USB (0.20 mm) on USB_DP/USB_DN
pre-routed and LOCKED on F.Cu, GND plane In1, +3V3 plane In2, an all-layer keepout rule area,
an NPTH hole, SMD parts on top. Steps and checks (each FAILs loudly):
  C1 build + ZONE_FILLER                  zones filled, net classes resolved (USB 0.20, Default 0.25)
  C2 pre-condition                        every critical-net track locked
  C3 DSN export                           class USB lists exactly the critical nets; critical wires `(type fix)`;
                                          keepout on all 4 copper layers; planes on In1/In2
  C4 Freerouting `-inc USB` + FR_FLAGS    pinned JRE/jar
  C5 SES check                            no wire on a critical net in the session
  C6 SES import                           into a new board file
  C7 signature compare                    critical copper identical (net/layer/geometry/width/lock), footprint
                                          poses identical, no track/via in the keepout, USB widths == class,
                                          neck-downs (below class width, off-pad) only on non-critical nets and
                                          >= the 0.15 mm profile minimum (reported)
  C8 refill + stale check                 routed board fill is stale before refill, current after
                                          (flow.refill_zones, also the flow's R3b step)
  C9 DRC (4L rules, parse + canary)       0 errors, 0 unconnected
  C10 gerbers + drill                     all 4 copper layers;.gbrjob copper count == board copper count;
                                          inner layers carry plane regions
Negatives are the same pipeline with one deviation (unlocked pair, tampered copper, no refill,
malformed rule file, copper layers dropped from the Gerber job) and must FAIL at the named step.
"""

import json
import pathlib
import re
import shutil

from . import hooks, rules_check
from .flow import FR_FLAGS, Run, refill_zones
from .util import SYS_REL, dumps_json, load_json, now_iso, repo_root, sha256_file, stamp, to_rel, write_once

SCRIPTS = pathlib.Path(__file__).resolve().parent / "kicad_scripts"
CRITICAL_NETS = ("USB_DN", "USB_DP")
CRITICAL_CLASS = "USB"
CLASS_WIDTH = {"USB": 0.2, "Default": 0.25}
MIN_TRACK = 0.15
GERBER_LAYERS = "F.Cu,In1.Cu,In2.Cu,B.Cu,F.Paste,B.Paste,F.SilkS,B.SilkS,F.Mask,B.Mask,Edge.Cuts"


def _crit(sig):
    return sorted([t for t in sig["all_critical"]], key=lambda r: json.dumps(r, sort_keys=True))


def run(out, deviation=None, rule_file=None):
    """deviation: None | 'unlocked' | 'tamper' | 'no_refill' | 'bad_rules' | 'drop_layers'."""
    out = pathlib.Path(out)
    out.mkdir(parents=True, exist_ok=True)
    kpy, kcli = hooks.tool("kicad_python"), hooks.tool("kicad_cli")
    fp_dir = pathlib.Path(kcli).resolve().parent.parent / "share" / "kicad" / "footprints"
    fx = SCRIPTS / "fixture4l.py"
    prof = rules_check.profile("fab_4l_std_1oz_v1")
    rule_file = pathlib.Path(rule_file or repo_root() / prof["rule_file"])
    R = Run(out)
    rec = {"kind": "constrained_route_4l", "created_at": now_iso(), "deviation": deviation,
           "kicad_cli": hooks.kicad_version()["stdout"].strip(),
           "scripts": {p.name: sha256_file(p) for p in (fx, SCRIPTS / "board_io.py", pathlib.Path(__file__))},
           "rule_file": str(rule_file), "rule_file_sha256": sha256_file(rule_file),
           "freerouting_flags": ["-inc", CRITICAL_CLASS] + FR_FLAGS}

    def done():
        rec["steps"] = R.steps
        rec["pass"] = bool(R.steps) and all(s["pass"] for s in R.steps)
        rec["failed_steps"] = [s["id"] for s in R.steps if not s["pass"]]
        return rec

    placed, filled = out / "placed.kicad_pcb", out / "board.kicad_pcb"
    s = R.run("C1_build", [kpy, fx, "build", placed, fp_dir, "0" if deviation == "unlocked" else "1"], [placed])
    if not s["pass"]:
        return done()
    s = R.run("C1_fill", [kpy, fx, "fill", placed, filled], [filled])
    if not s["pass"]:
        return done()
    R.run("C1_signature", [kpy, fx, "signature", filled, out / "sig_before.json"], [out / "sig_before.json"])
    before = load_json(out / "sig_before.json")
    zones_ok = all(z["filled"] and z["area_mm2"] > 100 for z in before["zones"].values()) and len(before["zones"]) == 2
    classes_ok = all(before["net_classes"].get(n, [None])[0] == CRITICAL_CLASS for n in CRITICAL_NETS) and \
        before["net_classes"].get("GND", [None])[0] == "Default"
    R.note("C1_zones_and_classes", zones_ok and classes_ok and before["copper_layers"] == 4
           and abs(before["thickness_mm"] - 1.2) < 1e-6,
           {"zones": before["zones"], "net_classes": before["net_classes"]})
    crit = [t for t in before["all_critical"] if t["class"] == "PCB_TRACK"]
    R.note("C2_critical_locked", bool(crit) and all(t["locked"] for t in crit),
           {"critical_tracks": len(crit), "unlocked": [t for t in crit if not t["locked"]]})
    if not R.steps[-1]["pass"]:
        return done()

    dsn, ses, routed = out / "board.dsn", out / "board.ses", out / "routed.kicad_pcb"
    s = R.run("C3_dsn", [kpy, SCRIPTS / "board_io.py", "dsn", filled, dsn], [dsn])
    if not s["pass"]:
        return done()
    text = dsn.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"\(class %s ([^()]*)" % CRITICAL_CLASS, text)
    class_nets = sorted(m.group(1).split()) if m else []
    fix_wires = re.findall(r"\(wire \(path \S+ \d+[^)]*\)\(net (\S+)\)\(type fix\)\)", text)
    keepout_layers = sorted(set(re.findall(r'\(keepout "[^"]*" \(polygon (\S+)', text)))
    planes = sorted(re.findall(r"\(plane (\S+) \(polygon (\S+)", text))
    R.note("C3_dsn_contents", class_nets == sorted(CRITICAL_NETS) and sorted(fix_wires) == sorted(CRITICAL_NETS)
           and keepout_layers == ["B.Cu", "F.Cu", "In1.Cu", "In2.Cu"] and ("GND", "In1.Cu") in planes
           and ("+3V3", "In2.Cu") in planes,
           {"class_nets": class_nets, "fix_wires": fix_wires, "keepout_layers": keepout_layers, "planes": planes})
    s = R.run("C4_freerouting", [hooks.tool("java"), "-jar", hooks.tool("freerouting_jar"), "-de", dsn, "-do", ses,
                                 "-inc", CRITICAL_CLASS] + FR_FLAGS, [ses], timeout=900)
    if not s["pass"]:
        return done()
    ses_text = ses.read_text(encoding="utf-8", errors="replace")
    crit_wires = [n for n in CRITICAL_NETS if re.search(r"\(net %s\b" % re.escape(n), ses_text)]
    R.note("C5_ses_excludes_critical", not crit_wires, {"critical_nets_in_ses": crit_wires})
    s = R.run("C6_ses_import", [kpy, SCRIPTS / "board_io.py", "ses", filled, ses, routed], [routed])
    if not s["pass"]:
        return done()
    if deviation == "tamper":
        R.run("X_tamper", [kpy, fx, "tamper", routed, routed], [routed])
    R.run("C7_signature", [kpy, fx, "signature", routed, out / "sig_after.json"], [out / "sig_after.json"])
    after = load_json(out / "sig_after.json")
    usb_w = {n: after["track_widths"].get(n) for n in CRITICAL_NETS}
    R.note("C7_round_trip_preserved",
           _crit(before) == _crit(after) and before["footprint_poses"] == after["footprint_poses"]
           and not after["keepout_intrusions"] and all(v == [CLASS_WIDTH["USB"]] for v in usb_w.values())
           and not [n for n in after["neckdowns_off_pad"] if n["net"] in CRITICAL_NETS or n["width"] < MIN_TRACK]
           and after["unconnected"] == 0,
           {"critical_equal": _crit(before) == _crit(after), "poses_equal": before["footprint_poses"] == after["footprint_poses"],
            "keepout_intrusions": after["keepout_intrusions"], "usb_widths": usb_w,
            "neckdowns_default_class": after["neckdowns_off_pad"],
            "neckdown_note": "Freerouting 2.4.1 necks default-class tracks down (0.1874 mm) inside SOT-23 pin "
                             "fields; allowed only >= the profile minimum and never on critical nets. Nets that "
                             "need full width must be pre-routed and locked like the USB pair.", "tracks": after["tracks"], "vias": after["vias"],
            "unconnected": after["unconnected"]})

    final = out / "final" / "board.kicad_pcb"
    # shared with the flow's R3b step (flow.refill_zones): stale-before, refill, stale-after, C8_fill_current
    if not refill_zones(R, kpy, routed, final, out, "C8", companions=[routed.with_suffix(".kicad_pro")],
                        skip_refill=deviation == "no_refill"):
        return done()
    if deviation == "bad_rules":
        bad = out / "bad.kicad_dru"
        bad.write_text(rule_file.read_text(encoding="utf-8").replace('(rule "fab4l clearance"', '(rule "fab4l clearance" (', 1),
                       encoding="utf-8")
        rule_file = bad
    shutil.copyfile(rule_file, final.with_suffix(".kicad_dru"))
    g = rules_check.guarded_drc(final, rule_file, out / "drc")
    R.note("C9_drc_4l", not g["problems"] and g.get("errors") == 0 and g.get("unconnected") == 0, g)

    gdir = out / "gerbers"
    gdir.mkdir(exist_ok=True)
    layers = "F.Cu,B.Cu,F.Mask,B.Mask,F.SilkS,B.SilkS,Edge.Cuts" if deviation == "drop_layers" else GERBER_LAYERS
    R.run("C10_gerbers", [kcli, "pcb", "export", "gerbers", "--layers", layers, "-o", str(gdir) + "/", final], [gdir])
    R.run("C10_drill", [kcli, "pcb", "export", "drill", "--format", "excellon", "--excellon-separate-th",
                        "-o", str(gdir) + "/", final], [gdir])
    jobs = sorted(gdir.glob("*.gbrjob"))
    copper, inner_regions = [], {}
    if jobs:
        job = load_json(jobs[0])
        copper = [f["FileFunction"] for f in job.get("FilesAttributes", []) if f.get("FileFunction", "").startswith("Copper")]
        for f in job.get("FilesAttributes", []):
            ff = f.get("FileFunction", "")
            if ff.startswith("Copper,L2") or ff.startswith("Copper,L3"):
                inner_regions[ff] = (gdir / f["Path"]).read_text(errors="replace").count("G36*")
    R.note("C10_copper_layers", len(copper) == before["copper_layers"] and len(inner_regions) == 2
           and all(v > 0 for v in inner_regions.values()),
           {"gbrjob_copper": copper, "board_copper_layers": before["copper_layers"], "inner_plane_regions": inner_regions,
            "drill_files": sorted(p.name for p in gdir.glob("*.drl"))})
    return done()


def capability(write=True):
    """Positive run + every negative; the calibration report closes the constrained-routing G0 item."""
    import tempfile
    rep = {"kind": "constrained_route_4l_capability", "created_at": now_iso(), "runs": {}}
    with tempfile.TemporaryDirectory(prefix="pcbsys_route4l_") as work:
        expect_fail = {"unlocked": "C2_critical_locked", "tamper": "C7_round_trip_preserved",
                       "no_refill": "C8_fill_current", "bad_rules": "C9_drc_4l", "drop_layers": "C10_copper_layers"}
        pos = run(pathlib.Path(work) / "positive")
        rep["runs"]["positive"] = {"pass": pos["pass"], "failed_steps": pos["failed_steps"],
                                   "checks": {s["id"]: s.get("detail") for s in pos["steps"] if s.get("detail") is not None}}
        problems = [] if pos["pass"] else ["positive run failed at %s" % pos["failed_steps"]]
        for dev, step in expect_fail.items():
            r = run(pathlib.Path(work) / dev, deviation=dev)
            ok = (not r["pass"]) and step in r["failed_steps"]
            rep["runs"][dev] = {"pass": r["pass"], "failed_steps": r["failed_steps"], "expected_failure": step,
                                "negative_ok": ok}
            if not ok:
                problems.append("negative %s did not fail at %s (failed: %s)" % (dev, step, r["failed_steps"]))
    rep["problems"] = problems
    rep["pass"] = not problems
    if write:
        out = repo_root() / SYS_REL / "calibration" / ("%s_constrained_route_4l.json" % stamp())
        write_once(out, dumps_json(rep))
        rep["report_path"] = to_rel(out)
    return rep
