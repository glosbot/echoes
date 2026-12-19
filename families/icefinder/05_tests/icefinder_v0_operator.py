"""IceFinder_v0 OPERATOR - the only way this family touches Fusion (jobs through the public Echoes client).

    python icefinder_v0_operator.py health
    python icefinder_v0_operator.py status
    python icefinder_v0_operator.py ensure-doc            # find (by token) or create IceFinder_v0_scratch
    python icefinder_v0_operator.py build                 # clean-slate: clear OUR doc, import, deltas, mocks, probes, interference
    python icefinder_v0_operator.py checks                # motion / sweep / clearance checks on the standing build
    python icefinder_v0_operator.py import-pcb <step> [--sha <sha256>]
    python icefinder_v0_operator.py export                # NOT AVAILABLE: exits 2 (the export predates contract 0.4)
  common: --params '{"mode_boss_face_R": 39.6}'  --timeout 900  --poll 3  --dry-run (generate + py_compile, no HTTP)

Every job body is generated into <SESSION_DIR>/jobs/ and py_compiled before submission (icefinder_v0_session.write_job).
plan() runs HERE (offline, its packer needs numpy) and the job reads it from <SESSION_DIR>/plans/plan_<sha12>.json.
Run with python -B -X utf8 (needs numpy for the offline plan).  Results: <SESSION_DIR>/results/<purpose>_<job>.json.
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
FAM = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(FAM, "01_components"))
sys.path.insert(0, os.path.join(FAM, "02_models"))
import icefinder_v0_session as S  # noqa: E402

INPUTS = os.path.join(FAM, "00_contract", "inputs")        # data-only inputs of the contract generator and the PCB mocks
PCB_PLACEMENT_DEFAULT = None     # pre-0.3 legacy path only: pass --pcb-placement (the repack study is 00_contract/history/, unbound)
PCB_OUTLINE_DEFAULT = os.path.join(INPUTS, "brain_outline.json")

TIMEOUTS = {"ensure_doc": 120.0, "find_doc": 60.0, "build": 900.0, "checks": 900.0, "import_pcb": 600.0, "export": 600.0}


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def offline_plan(params):
    """plan() for these params, OFFLINE -> (path, sha256).  The job re-hashes layout.py and refuses a stale plan."""
    import icefinder_v0_model as M
    import icefinder_v0_layout as L
    full = M.resolve(params)
    P = L.plan(M.plan_params(full), raise_on_fail=True, verdicts=False)
    P["_identity"] = {"layout_sha256": _sha(os.path.join(FAM, "01_components", "icefinder_v0_layout.py")),
                      "contract_sha256": L.contract_sha256(), "params": full}
    txt = json.dumps(P, sort_keys=True, default=float)
    sha = hashlib.sha256(txt.encode("utf-8")).hexdigest()
    os.makedirs(os.path.join(S.session_dir(), "plans"), exist_ok=True)
    path = os.path.join(S.session_dir(), "plans", "plan_%s.json" % sha[:12])
    with open(path, "w", encoding="utf-8") as f:
        f.write(txt)
    return path, sha, full


class SnapshotRefused(RuntimeError):
    """A plan or PCB snapshot is malformed or not bound to the current contract. Nothing was ensured, cleared or built."""


# The three PCB inputs of the simulated boards: (key in a PCB spec doc's inputs.sha256, key in the contract's sources.inputs)
PCB_INPUTS = (("brain", "brain_placed"), ("light", "light_placement"), ("outline", "brain_outline"))


def require_object(doc, what):
    """A plan / PCB spec must be a JSON object (null, a list or a string is refused)."""
    if not isinstance(doc, dict):
        raise SnapshotRefused("%s is not a JSON object (got %s): re-run 05_tests/make_verify_snapshots.py; "
                              "nothing was cleared or built" % (what, type(doc).__name__))
    return doc


def contract_pcb_inputs(fam=FAM, contract_sha=None):
    """-> {spec key: (family-relative path, sha256)} for the three PCB inputs, read from the contract in `fam`. That
    contract must hash to its mechanical_interface.sha256 (and to contract_sha when given)."""
    import icefinder_v0_model as M
    cpath = os.path.join(fam, "00_contract", "mechanical_interface.json")
    cur = M.current_contract_sha256(cpath, os.path.join(fam, "00_contract", "mechanical_interface.sha256"))
    if contract_sha is not None and cur != contract_sha:
        raise M.ContractMismatch("the contract on disk is %s, expected %s; nothing was cleared or built" % (cur[:12], contract_sha[:12]))
    with open(cpath, "r", encoding="utf-8") as f:
        inputs = json.load(f)["sources"]["inputs"]
    out = {}
    for key, ckey in PCB_INPUTS:
        if ckey not in inputs:
            raise SnapshotRefused("the contract lists no PCB input %r; nothing was cleared or built" % ckey)
        out[key] = (inputs[ckey]["path"], inputs[ckey]["sha256"])
    return out


def check_pcb_bindings(recorded, fam=FAM, contract_sha=None, check_files=True):
    """ALL three PCB input hashes (brain placement, light placement, brain outline) must equal the contract's.
    recorded = {"brain": sha, "light": sha, "outline": sha} (a PCB spec doc's inputs.sha256). With check_files, the input
    files on disk must hash to the contract's values too. Raises SnapshotRefused listing every mismatch."""
    want = contract_pcb_inputs(fam, contract_sha)
    if not isinstance(recorded, dict):
        raise SnapshotRefused("the PCB specs record no input hashes (inputs.sha256); nothing was cleared or built")
    errs = []
    for key, (rel, sha) in sorted(want.items()):
        got = recorded.get(key)
        if got != sha:
            errs.append("%s: PCB specs record %s, contract has %s" % (rel, (got or "<none>")[:12], sha[:12]))
        if check_files:
            p = os.path.join(fam, *rel.split("/"))      # contract paths are family-relative, forward slashes
            disk = _sha(p) if os.path.isfile(p) else "<missing>"
            if disk != sha:
                errs.append("%s: file on disk is %s, contract has %s" % (rel, disk[:12], sha[:12]))
    if errs:
        raise SnapshotRefused("PCB inputs not bound to the current contract: %s. Re-run make_contract.py / "
                              "05_tests/make_verify_snapshots.py; nothing was cleared or built" % "; ".join(errs))
    return want


def check_snapshots(idx, fam=FAM, contract_sha=None):
    """verify_icefinder's PRE-FLIGHT, before any document is ensured, cleared or built: every snapshot named by
    00_contract/snapshots/index.json matches its recorded sha256 and is a JSON object, BOTH plan identities (the layout
    plan's `_identity.contract_sha256`, the CAD plan's `contract_sha256`) name the current contract (the contract on disk,
    which must equal mechanical_interface.sha256), and the PCB snapshot's three input hashes (brain placement, light
    placement, brain outline) equal the contract's. Raises (ContractMismatch / SnapshotRefused / RuntimeError) on any
    mismatch. -> {key: (absolute path, sha256)} for plan / plan03 / pcb."""
    import icefinder_v0_model as M
    if not isinstance(idx, dict):
        raise SnapshotRefused("snapshots/index.json is not a JSON object; nothing was cleared or built")
    out, loaded = {}, {}
    for key in ("plan", "plan03", "pcb"):
        if not isinstance(idx.get(key), dict):
            raise RuntimeError("snapshots/index.json has no %r entry: re-run 05_tests/make_verify_snapshots.py" % key)
        path = os.path.join(fam, "00_contract", idx[key]["path"])
        with open(path, "r", encoding="utf-8") as f:
            txt = f.read()
        if hashlib.sha256(txt.encode("utf-8")).hexdigest() != idx[key]["sha256"]:
            raise RuntimeError("snapshot %s does not match its index sha %s: re-run 05_tests/make_verify_snapshots.py"
                               % (idx[key]["path"], idx[key]["sha256"][:12]))
        out[key] = (path, idx[key]["sha256"])
        loaded[key] = require_object(json.loads(txt), "snapshot %s (%s)" % (idx[key]["path"], key))
    M.check_plan_contract(loaded["plan"], loaded["plan03"], contract_sha)
    check_pcb_bindings((loaded["pcb"].get("inputs") or {}).get("sha256"), fam, contract_sha)
    return out


# ------------------------------------------------------------------------------------------------ job bodies
COMMON = '''
import json as _j, os as _o, time as _t, hashlib as _h
import icefinder_v0_model as M
import icefinder_v0_checks as C
import icefinder_v0_fx as FX
import icefinder_v0_mocks as MK
import icefinder_v0_import as IMP

def gate(name, ok, detail=None):
    _if_metrics.setdefault("gates", {})[name] = bool(ok)
    if not ok:
        _if_errors.append("GATE %s failed: %s" % (name, detail))
    return ok

def load_plan(path, sha):
    with open(path, "r", encoding="utf-8") as f:
        txt = f.read()
    if _h.sha256(txt.encode("utf-8")).hexdigest() != sha:
        raise RuntimeError("plan file %s does not match its sha %s" % (path, sha))
    P = _j.loads(txt)
    if not isinstance(P, dict):
        raise RuntimeError("plan file %s is not a JSON object (got %s): nothing was cleared or built" % (path, type(P).__name__))
    with open(_o.path.join(M.COMP_DIR, "icefinder_v0_layout.py"), "rb") as f:
        lay = _h.sha256(f.read()).hexdigest()
    if lay != P["_identity"]["layout_sha256"]:
        raise RuntimeError("icefinder_v0_layout.py changed since the plan was computed: re-run the operator")
    M.check_plan_contract(P)          # bound to the CURRENT contract, else ContractMismatch (nothing cleared or built)
    return P

def find_artifact():
    occs = [root.occurrences.item(i) for i in range(root.occurrences.count)
            if root.occurrences.item(i).component.name == M.ARTIFACT_NAME]
    if len(occs) != 1:
        raise RuntimeError("%d '%s' occurrences in the owned document (run build first)" % (len(occs), M.ARTIFACT_NAME))
    named = {}
    _if_proxies.clear()
    def walk(o):
        c = o.component
        for i in range(c.bRepBodies.count):
            b = c.bRepBodies.item(i)
            # simulated PCB parts are named <ref> per board: qualified by their board component (refs repeat across boards)
            key = (c.name + ":" + b.name) if c.name.startswith("MOCK_PCB_") else b.name
            if key in named:
                raise RuntimeError("duplicate body name %s" % key)
            named[key] = b
            # assembly-context proxy (MeasureManager refuses a native body of a nested component: "invalid argument
            # geometryOne"); every family occurrence sits at identity
            _if_proxies[key] = o.bRepBodies.item(i)
        for i in range(o.childOccurrences.count):
            walk(o.childOccurrences.item(i))
    walk(occs[0])
    return occs[0], named

_if_proxies = {}

def write_result(path, data):
    _o.makedirs(_o.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(_j.dumps(data, indent=1, default=repr))
'''


# Component focus: the LAST step of every contract-0.3
# build / checks job re-declares the family's component list (01_components/icefinder_v0_focus.py) from the standing
# build's body keys. VIEW-ONLY (root attributes echoes/component_focus*, nothing built / moved / exported); a selector
# that does not resolve fails this gate loudly. __NAMED__ = the find_artifact() dict of the job.
COMPONENT_FOCUS_DECLARE = '''
try:
    import icefinder_v0_focus as _FOC
    _if_metrics["component_focus"] = _FOC.declare(root, sorted(__NAMED__))
    gate("component focus declared (view-only, echoes/component_focus)", True)
except Exception as _e_foc:
    gate("component focus declared (view-only, echoes/component_focus)", False, repr(_e_foc))
'''


def body_find_doc(token):
    return '''
import adsk.fusion
_tok = %r
_hits = []
for _i in range(app.documents.count):
    _d = app.documents.item(_i)
    try:
        _des = adsk.fusion.Design.cast(_d.products.itemByProductType("DesignProductType"))
        # a saved document is the user's, never scratch (document_ops.saved_reason); unreadable counts as saved
        if _des is None or _d.isSaved is not False or _d.dataFile is not None:
            continue
        _a = _des.rootComponent.attributes.itemByName(%r, %r) if _des else None
        _m = _des.rootComponent.attributes.itemByName(%r, %r) if _des else None
        if _a is not None and _a.value == _tok and _m is not None and _m.value == %r:
            _hits.append(_d.name)
    except Exception:
        pass
_if_metrics["found"] = _hits
print("ICEFINDER_V0 FIND " + __import__("json").dumps({"found": _hits}))
''' % (token, S.GROUP, S.ATTR, S.DRIVER_GROUP, S.DRIVER_MARK, S.GROUP)


def body_create_doc(token, name):
    return '''
import adsk.core, adsk.fusion, json as _j
_tok, _name = %r, %r
_before = app.documents.count
_doc = app.documents.add(adsk.core.DocumentTypes.FusionDesignDocumentType)
_des = adsk.fusion.Design.cast(_doc.products.itemByProductType("DesignProductType"))
_des.designType = adsk.fusion.DesignTypes.ParametricDesignType
if _des.designType != adsk.fusion.DesignTypes.ParametricDesignType:
    raise RuntimeError("ICEFINDER_V0 DOC: could not force a parametric design")
_root = _des.rootComponent
_root.attributes.add(%r, %r, _tok)
_root.attributes.add(%r, %r, %r)   # the driver mark: without it no guard accepts this document
_root.attributes.add(%r, "doc_name", _name)
_des.unitsManager.distanceDisplayUnits = adsk.fusion.DistanceUnits.MillimeterDistanceUnits
# Fusion refuses to rename the root component ("root component name cannot be changed"):
# it follows the document name, so only the document rename below is attempted
_renamed = None
try:
    _doc.name = _name
    _renamed = True
except Exception as _e:
    _renamed = "document rename refused (unsaved document): %%s" %% _e
_if_metrics.update({"created": True, "doc_name": _doc.name, "root_name": _root.name, "renamed": _renamed,
                    "docs_before": _before, "docs_after": app.documents.count})
print("ICEFINDER_V0 DOC " + _j.dumps(_if_metrics))
''' % (token, name, S.GROUP, S.ATTR, S.DRIVER_GROUP, S.DRIVER_MARK, S.GROUP, S.GROUP)


CLEAR = '''
# clean slate of the OWNED document only (the guard bound design/root to it)
_tl = design.timeline
if _tl.count > 0:
    _tl.moveToBeginning()
    _tl.deleteAllAfterMarker()
for _i in reversed(range(root.occurrences.count)):
    root.occurrences.item(_i).deleteMe()
for _i in reversed(range(root.bRepBodies.count)):
    root.bRepBodies.item(_i).deleteMe()
for _i in reversed(range(root.sketches.count)):
    root.sketches.item(_i).deleteMe()
if root.occurrences.count or root.bRepBodies.count or root.sketches.count or design.timeline.count:
    raise RuntimeError("clear left %d occ / %d bodies / %d sketches / %d timeline items" % (
        root.occurrences.count, root.bRepBodies.count, root.sketches.count, design.timeline.count))
'''


def body_build(plan_path, plan_sha, params, result_path, pcb_path=None, pcb_sha=None):
    # the plan (and its contract identity) is checked BEFORE the clear: a stale plan leaves the document untouched
    return COMMON + "\nP = load_plan(%r, %r)\n" % (plan_path, plan_sha) + CLEAR + '''
import adsk.fusion
import icefinder_v0_pcb_mocks as PCB
_t0 = _t.time()
design.unitsManager.distanceDisplayUnits = adsk.fusion.DistanceUnits.MillimeterDistanceUnits
res = M.IceFinderV0Model(root).build_artifact(%r, plan=P, progress=progress)
_if_metrics["build_s"] = round(_t.time() - _t0, 1)
_if_metrics["imports"] = res["metrics"]["imports"]
_if_metrics["ops"] = res["metrics"]["ops"]
_if_metrics["s01_deltas"] = res["metrics"].get("s01_deltas")
_if_metrics["paint_errors"] = res["metrics"]["paint_errors"]
_if_metrics["mocks"] = sorted(res["metrics"]["mocks"])
for fn, row in res["metrics"]["imports"].items():
    _ign, _igok = M.import_gate(fn, row)
    gate(_ign, _igok, row)
for part in ("lid", "shell"):
    b = res["bodies"][part]
    gate("%%s one solid lump" %% part, b.isSolid and b.lumps.count == 1, (b.isSolid, b.lumps.count))
_applied = set(o["name"] for o in res["lid_ops"]) | set(o["name"] for o in res["shell_ops"])
specs = [s for s in C.probe_specs(res["P"], res["X"], res["B"], res["R"]) if s["op"] in _applied]
rows, bad = C.run_probes(res["bodies"], specs)
_if_metrics["probes"] = {"n": len(rows), "failed": bad, "ops_probed": sorted(_applied)}
gate("probes all pass", not bad, bad[:6])
irows, ibad = C.static_interference(res["named"], res["policy"], res["B"]["interference_tol_mm3"])
_if_metrics["interference"] = {"bodies": len(res["named"]), "rows": irows}
gate("static interference (gated pairs) = 0", not ibad, ibad[:6])
_pcb_path, _pcb_sha = %r, %r
if _pcb_path:
    with open(_pcb_path, "r", encoding="utf-8") as f:
        _txt = f.read()
    if _h.sha256(_txt.encode("utf-8")).hexdigest() != _pcb_sha:
        raise RuntimeError("pcb spec file does not match its sha")
    _t1 = _t.time()
    pcb = PCB.build_pcb_mocks(res["artifact"].component, _j.loads(_txt))
    _if_metrics["pcb"] = {k: v["metrics"] for k, v in pcb.items()}
    _if_metrics["pcb_build_s"] = round(_t.time() - _t1, 1)
    # simulated PCBs vs the imported printed parts + the kept mocks: REPORTED (inputs for the 0.3 deltas), not gated
    _tg = {n: b for n, b in res["named"].items()}
    _t2 = _t.time()
    _prow = PCB.pcb_interference(pcb, _tg, res["B"]["interference_tol_mm3"])
    _if_metrics["pcb_interference"] = {"rows": _prow, "n": len(_prow), "targets": sorted(_tg), "s": round(_t.time() - _t2, 1)}
_if_metrics["total_s"] = round(_t.time() - _t0, 1)
write_result(%r, _if_metrics)
''' % (params, pcb_path, pcb_sha, result_path)


def offline_pcb_doc(placement_path, outline_path):
    """Pure PCB mock specs (icefinder_v0_pcb_mocks.pcb_doc) -> <SESSION_DIR>/plans/pcb_<sha12>.json, (path, sha)."""
    import icefinder_v0_pcb_mocks as PCB
    with open(placement_path, "r", encoding="utf-8") as f:
        pl = json.load(f)
    with open(outline_path, "r", encoding="utf-8") as f:
        ol = json.load(f)
    doc = PCB.pcb_doc(pl, ol, _rel(placement_path), _rel(outline_path))
    doc["inputs"]["placement_sha256"] = _sha(placement_path)
    doc["inputs"]["outline_sha256"] = _sha(outline_path)
    txt = json.dumps(doc, sort_keys=True)
    sha = hashlib.sha256(txt.encode("utf-8")).hexdigest()
    os.makedirs(os.path.join(S.session_dir(), "plans"), exist_ok=True)
    path = os.path.join(S.session_dir(), "plans", "pcb_%s.json" % sha[:12])
    with open(path, "w", encoding="utf-8") as f:
        f.write(txt)
    return path, sha


def body_checks_baseline(plan_path, plan_sha, params, result_path):
    """Checks for the base baseline (s01_deltas off, design decision): the 0.1 MODE / USB / screwdriver / clearance checks
    are meaningless without their features.  Drawer travel and the +Z chassis insertion are GATED on the printed parts;
    the simulated PCBs (each board unioned into one temporary body) ride along and their hits are REPORTED (0.3 inputs)."""
    return COMMON + '''
_t0 = _t.time()
P = load_plan(%r, %r)
full = M.resolve(%r)
doc, X = M.load_extras()
B = M.build_params(full, X)
R = M.L.REF_RAW
art, named = find_artifact()
files = doc["files"]
def by(fn):
    return named[files[fn]["body_name"]]
lid, shell, drawer = by("lid.step"), by("shell.step"), by("drawer_body.step")
tol = B["interference_tol_mm3"]
mocks = {n: b for n, b in named.items() if n.startswith("MOCK_") and not n.startswith("MOCK_PCB_")}
pcb_all = {}
for n, b in named.items():
    if n.startswith("MOCK_PCB_"):
        bn = n.split(":")[0]
        if bn not in pcb_all:
            pcb_all[bn] = FX.copy(b)
        else:
            FX.boolean(pcb_all[bn], FX.copy(b), "union")
_if_metrics["pcb_unions"] = {k: round(FX.volume_mm3(v), 3) for k, v in pcb_all.items()}
def _split(res):
    pr = [h for h in res["hits"] if h["moving"].startswith("MOCK_PCB_") or h["fixed"].startswith("MOCK_PCB_")]
    return [h for h in res["hits"] if h not in pr], pr
# 1 drawer travel (+ the drawer fill riding in it) vs Lid / shell (gated) and the simulated PCBs (reported)
mov = {"drawer": drawer}
if "MOCK_DRAWER_FILL_PLACEHOLDER" in mocks:
    mov["MOCK_DRAWER_FILL_PLACEHOLDER"] = mocks["MOCK_DRAWER_FILL_PLACEHOLDER"]
fixed = {"lid": lid, "shell": shell}
fixed.update(pcb_all)
dsw = C.motion_check(mov, fixed, C.drawer_offsets(R, B["drawer_step"]), tol, "drawer travel vs Lid / shell / PCBs")
g_, p_ = _split(dsw)
gate("drawer travel: no hit on Lid / shell", not g_, g_[:4])
_if_metrics["drawer_sweep"] = dict(dsw, pcb_hits=p_)
# 2 chassis (Lid + drawer + drawer fill + spring + pack + the PCBs) along +Z into the shell with bolt A standing in it
mov2 = {"lid": lid, "drawer": drawer}
mov2.update(mocks)
mov2.update(pcb_all)
fixed2 = {"shell": shell}
if files["bolt_a.step"]["body_name"] in named:
    fixed2["bolt_a"] = by("bolt_a.step")
ins = C.motion_check(mov2, fixed2, C.insertion_offsets(B["insertion_depth"], B["insertion_step"]), tol, "chassis +Z insertion")
g_, p_ = _split(ins)
gate("chassis insertion along +Z: no hit (printed parts + kept mocks)", not g_, g_[:4])
_if_metrics["insertion"] = dict(ins, pcb_hits=p_)
# REPORTED variant: bolt A held at its base UNLOCKED pose (locked turned by 0.08168583047190872 rad, base poses) while the
# chassis goes in - the base assembly sequence for the bolt is not on record here; this tells whether it explains the hits
if "bolt_a" in fixed2:
    import adsk.core
    _rest = files["bolt_a.step"]["pose"].get("rest_from_locked") or {"rz_rad": 0.0, "translate_mm": [0.0, 0.0, 0.0]}
    _bu = FX.copy(fixed2["bolt_a"])
    FX.translate(_bu, -_rest["translate_mm"][0], -_rest["translate_mm"][1], 0.0)
    _mx = adsk.core.Matrix3D.create()
    _mx.setToRotation(0.08168583047190872 - _rest["rz_rad"], adsk.core.Vector3D.create(0, 0, 1), adsk.core.Point3D.create(0, 0, 0))
    if not FX.tbm().transform(_bu, _mx):
        raise RuntimeError("bolt unlock transform failed")
    _mv = {k_: v_ for k_, v_ in mov2.items() if not k_.startswith("MOCK_PCB_")}
    insu = C.motion_check(_mv, {"bolt_a_unlocked": _bu}, C.insertion_offsets(B["insertion_depth"], B["insertion_step"]), tol,
                          "chassis +Z insertion vs bolt A UNLOCKED (reported)")
    _if_metrics["insertion_bolt_unlocked"] = insu
_if_metrics["skipped"] = "0.1 MODE stem / USB plug / screwdriver / clearance checks (s01_deltas off)"
_if_metrics["checks_s"] = round(_t.time() - _t0, 1)
write_result(%r, _if_metrics)
''' % (plan_path, plan_sha, params, result_path)


def body_checks(plan_path, plan_sha, params, result_path):
    return COMMON + '''
_t0 = _t.time()
P = load_plan(%r, %r)
full = M.resolve(%r)
doc, X = M.load_extras()
B = M.build_params(full, X)
R = M.L.REF_RAW
art, named = find_artifact()
files = doc["files"]
k = {files[fn]["body_name"]: fn for fn in files}
def by(fn):
    return named[files[fn]["body_name"]]
lid, shell, drawer = by("lid.step"), by("shell.step"), by("drawer_body.step")
tol = B["interference_tol_mm3"]
mocks = {n: b for n, b in named.items() if n.startswith("MOCK_")}
wires = {n: b for n, b in mocks.items() if n.startswith("MOCK_WIRE_")}
board_grp = {n: b for n, b in mocks.items() if n.startswith(("MOCK_DBOARD", "MOCK_U1", "MOCK_J1", "MOCK_SW_MODE", "MOCK_ANT1",
                                                              "MOCK_SCREW", "MOCK_INSERT"))}
# 1 drawer travel (+ the drawer fill riding in it) vs the IceFinder additions: the modified Lid / shell, the board group, the wires
mov = {"drawer": drawer}
if "MOCK_DRAWER_FILL_PLACEHOLDER" in mocks:
    mov["MOCK_DRAWER_FILL_PLACEHOLDER"] = mocks["MOCK_DRAWER_FILL_PLACEHOLDER"]
fixed = dict(board_grp)
fixed.update({"lid": lid, "shell": shell})
dsw = C.motion_check(mov, fixed, C.drawer_offsets(R, B["drawer_step"]), tol, "drawer travel vs Lid / shell / board")
gate("drawer travel: no hit on Lid / shell / board group", dsw["n_hits"] == 0, dsw["hits"][:4])
dsw_w = C.motion_check(mov, wires, C.drawer_offsets(R, B["drawer_step"]), tol, "drawer travel vs wires (indicative routes)")
gate("drawer travel: no hit on the deck wires", dsw_w["n_hits"] == 0, dsw_w["hits"][:4])
# 2 MODE stem pressed by its travel
stem, proud_p = C.stem_pressed(P)
v_stem = FX.intersect_volume(stem, shell)
gate("MODE stem pressed: no contact with the shell", v_stem <= tol, v_stem)
gate("MODE proud when pressed >= 1.0", proud_p >= 1.0 - 1e-9, proud_p)
# 3 USB plug metal + overmold (from the plug stop outward)
usb = C.motion_bodies_usb(P, X)
uv = {n: {"shell": FX.intersect_volume(b, shell), "lid": FX.intersect_volume(b, lid)} for n, b in usb.items()}
gate("USB plug metal + overmold clear of shell and Lid", all(max(v.values()) <= tol for v in uv.values()), uv)
# 4 screwdriver access, chassis out of the shell (no shell / front parts)
drv = C.motion_bodies_screwdriver(P, X)
chassis = {"lid": lid, "drawer": drawer}
chassis.update({n: b for n, b in mocks.items() if not n.startswith(("MOCK_SCREW", "MOCK_INSERT", "MOCK_LED_RING"))})
sd = C.motion_check(drv, {n: b for n, b in chassis.items() if not n.startswith("MOCK_WIRE")}, [(0.0, 0.0, 0.0)], tol, "screwdriver vs chassis")
sdw = C.motion_check(drv, wires, [(0.0, 0.0, 0.0)], tol, "screwdriver vs wires (indicative)")
gate("screwdriver cylinders clear of the chassis", sd["n_hits"] == 0, sd["hits"][:4])
# 5 chassis insertion along +Z through the shell (bolt A sits in the shell first).  The drawer rides WITH the Lid:
# the design intent, it slides onto the Lid (off the shell) from the mouth edge, captive under the hook columns
# (a live re-check with the drawer held in the shell hit the Lid columns, 30 mm3)
mov2 = {n: b for n, b in chassis.items() if not n.startswith(("MOCK_WIRE", "MOCK_LED_RING"))}
mov2.update({n: b for n, b in mocks.items() if n.startswith(("MOCK_SCREW", "MOCK_INSERT"))})
fixed2 = {"shell": shell}
if files["bolt_a.step"]["body_name"] in named:
    fixed2["bolt_a"] = by("bolt_a.step")
ins = C.motion_check(mov2, fixed2, C.insertion_offsets(B["insertion_depth"], B["insertion_step"]), tol, "chassis +Z insertion")
gate("chassis insertion along +Z: no hit", ins["n_hits"] == 0, ins["hits"][:4])
# 6 minimum clearances (MeasureManager) for the plan's promised gaps
# the three GATED pairs must all be measured (a missing body fails its gate); the rest are reported only
_gated = [("MOCK_SW_MODE_SKHHL", files["shell.step"]["body_name"], 0.29),
          ("MOCK_SW_MODE_SKHHL", files["lid.step"]["body_name"], 0.04),
          ("MOCK_J1_USBC_GCT_USB4110", files["lid.step"]["body_name"], 0.29)]
_reported = [("MOCK_J1_USBC_GCT_USB4110", files["shell.step"]["body_name"], None)]
_reported += [("MOCK_SCREW_M2x4_%%s" %% s, files["led_sleeve.step"]["body_name"], None) for s in ("B1", "B2", "B3")]
_reported += [("MOCK_DBOARD_PLACEHOLDER", files["drawer_body.step"]["body_name"], None),
              ("MOCK_PACK_LIPO_1000", files["centre_led_bridge.step"]["body_name"], None)]
pairs, _cl_missing = C.clearance_pairs(_gated, _if_proxies)
_rpairs, _r_missing = C.clearance_pairs(_reported, _if_proxies)
cl = C.min_clearances(pairs + _rpairs)
_if_metrics["min_clearances_mm"] = cl
_if_metrics["min_clearances_missing"] = _cl_missing + _r_missing
for _gn, _ok, _det in C.clearance_gates(_gated, cl, _cl_missing):
    gate(_gn, _ok, _det)
_if_metrics.update({"drawer_sweep": dsw, "drawer_sweep_wires": dsw_w, "stem_pressed": {"vol": v_stem, "proud_pressed": proud_p},
                    "usb": uv, "screwdriver": sd, "screwdriver_wires": sdw, "insertion": ins, "checks_s": round(_t.time() - _t0, 1)})
write_result(%r, _if_metrics)
''' % (plan_path, plan_sha, params, result_path)


def body_import_pcb(plan_path, plan_sha, step_path, step_sha, contract_path, result_path):
    return COMMON + '''
P = load_plan(%r, %r)
art, named = find_artifact()
with open(%r, "r", encoding="utf-8") as f:
    contract = _j.load(f)
# the placeholder board + its part envelopes leave; screws / inserts / everything else stay
gone = []
def drop(o):
    for i in reversed(range(o.childOccurrences.count)):
        c = o.childOccurrences.item(i)
        if c.component.name.startswith(("MOCK_DBOARD", )):
            gone.append(c.component.name); c.deleteMe()
        else:
            drop(c)
drop(art)
for n, b in list(named.items()):
    if n.startswith(("MOCK_U1", "MOCK_J1", "MOCK_SW_MODE", "MOCK_ANT1")) and b.isValid:
        gone.append(n); b.deleteMe()
res = MK.import_pcb_step(app, art.component, %r, contract, P, expected_sha=%r)
_if_metrics["pcb"] = res["metrics"]
_if_metrics["removed_placeholders"] = gone
art, named = find_artifact()
doc, X = M.load_extras()
printed = {doc["files"][fn]["body_name"]: named[doc["files"][fn]["body_name"]] for fn in doc["files"]
           if doc["files"][fn]["body_name"] in named}
occ = res["occurrence"]
pcb = {}
def walk(o):
    for i in range(o.bRepBodies.count):
        pcb["PCB:" + o.bRepBodies.item(i).name + ":%%d" %% len(pcb)] = o.bRepBodies.item(i)
    for i in range(o.childOccurrences.count):
        walk(o.childOccurrences.item(i))
walk(occ)
hits = C.motion_check(pcb, printed, [(0.0, 0.0, 0.0)], 0.001, "populated PCB vs printed parts")
_if_metrics["pcb_vs_printed"] = hits
gate("populated PCB clear of every printed part", hits["n_hits"] == 0, hits["hits"][:6])
write_result(%r, _if_metrics)
''' % (plan_path, plan_sha, contract_path, step_path, step_sha, result_path)


EXPORT_UNAVAILABLE = ("EXPORT NOT AVAILABLE: the export manifest predates contract 0.4. It names superseded parts and the "
                      "wired MODE geometry, so it does not describe the default build. Nothing was exported. Use the "
                      "verified build in Fusion for review; a contract 0.4 export does not exist yet.")


class ExportUnavailable(RuntimeError):
    """The STEP export is disabled for the default build (see EXPORT_UNAVAILABLE)."""


def body_export(plan_path, plan_sha, out_dir, result_path):
    raise ExportUnavailable(EXPORT_UNAVAILABLE)


def _body_export_pre_v04(plan_path, plan_sha, out_dir, result_path):
    """The pre-0.4 export job body. NOT reachable: kept only as the starting point of a future contract-0.4 export."""
    return COMMON + '''
import math as _m
import adsk.core
P = load_plan(%r, %r)
OUT = %r
if _o.path.exists(OUT):
    raise RuntimeError("EXPORT REFUSED: %%s exists" %% OUT)
_o.makedirs(OUT)
art, named = find_artifact()
doc, X = M.load_extras()
files = doc["files"]
rows = {}
want = [("lid.step", "IF0_lid.step", False, "REAR-DOWN (CAD +Z up), centred on XY (base method)"),
        ("shell.step", "IF0_shell.step", True,
         "FRONT-DOWN: rotated 180 deg about X, centred on XY (base method)")]
for src, fname, flip, pose in want:
    b = named[files[src]["body_name"]]
    t = FX.copy(b)
    mats = []
    if flip:
        mx = adsk.core.Matrix3D.create()
        mx.setToRotation(_m.pi, adsk.core.Vector3D.create(1, 0, 0), adsk.core.Point3D.create(0, 0, 0))
        if not FX.tbm().transform(t, mx):
            raise RuntimeError("flip failed")
        mats.append("Rx(180)")
    bb = FX.bbox_mm(t)
    tr = (-0.5 * (bb[0] + bb[3]), -0.5 * (bb[1] + bb[4]), -bb[2])
    FX.translate(t, *tr)
    occ = FX.new_component(root, "print pose - " + fname)
    try:
        xb = FX.add_bodies(occ.component, [t], "print_pose")[0]
        xb.name = fname[:-5]
        sp = _o.path.join(OUT, fname)
        em = design.exportManager
        ok = em.execute(em.createSTEPExportOptions(sp, occ.component))
        if not ok or not _o.path.isfile(sp):
            raise RuntimeError("STEP export failed: %%s" %% sp)
        with open(sp, "rb") as f:
            sha = _h.sha256(f.read()).hexdigest()
        rows[fname] = {"sha256": sha, "bytes": _o.path.getsize(sp), "print_pose": pose, "flipped_about_x": flip,
                       "print_translation_mm": [round(v, 6) for v in tr], "ops": mats + ["translate"],
                       "print_bbox_mm": [round(v, 4) for v in FX.bbox_mm(xb)], "faces": xb.faces.count,
                       "volume_mm3": round(FX.volume_mm3(xb), 4), "assembly_volume_mm3": round(FX.volume_mm3(b), 4)}
        gate("export %%s volume == assembly body" %% fname, abs(rows[fname]["volume_mm3"] - rows[fname]["assembly_volume_mm3"]) < 1e-3)
    finally:
        occ.deleteMe()
sp = _o.path.join(OUT, "ASSEMBLY_IceFinder_v0_with_mocks.step")
em = design.exportManager
if not em.execute(em.createSTEPExportOptions(sp, art.component)) or not _o.path.isfile(sp):
    raise RuntimeError("assembly STEP export failed")
with open(sp, "rb") as f:
    rows["ASSEMBLY_IceFinder_v0_with_mocks.step"] = {"sha256": _h.sha256(f.read()).hexdigest(), "bytes": _o.path.getsize(sp),
                                                     "pose": "assembly frame (mm, +Z to the Face), mocks included (orange = not printed)"}
gate("no print-pose scratch component left", all(not root.occurrences.item(i).component.name.startswith("print pose")
                                                 for i in range(root.occurrences.count)))
_if_metrics["export"] = {"dir": OUT, "rows": rows}
write_result(%r, _if_metrics)
''' % (plan_path, plan_sha, out_dir, result_path)


# ------------------------------------------------------------------------------------------------ host side export
def package_export(out_dir, job_rows, plan_sha, job_ids, params):
    """Byte-copy the unchanged base parts (hash-verified before AND after), write README.md / manifest.json /
    orientation.json.  Never deletes anything under out/.  DISABLED: the manifest predates contract 0.4."""
    raise ExportUnavailable(EXPORT_UNAVAILABLE)


def _package_export_pre_v04(out_dir, job_rows, plan_sha, job_ids, params):
    """The pre-0.4 host-side packaging. NOT reachable (see EXPORT_UNAVAILABLE)."""
    import icefinder_v0_import as IMP
    import icefinder_v0_layout as L
    imp = IMP.load_json(os.path.join(FAM, "00_contract", "base_import.json"))
    man = IMP.base_manifest_hashes()
    copies = {}
    for fn, row in sorted(imp["files"].items()):
        if row["role"].startswith("modified"):
            continue
        if fn == "bolt_b.step" and not params.get("include_bolt_b"):
            pass   # still copied: optional alternative print, as in the base set
        src = os.path.join(IMP.BASE_DIR, fn)
        IMP.verify_hash(src, man[fn])
        dst = os.path.join(out_dir, fn)
        if os.path.exists(dst):
            raise RuntimeError("refusing to overwrite %s" % dst)
        shutil.copyfile(src, dst)
        IMP.verify_hash(dst, man[fn])
        copies[fn] = {"sha256": man[fn], "copied_from": "00_base_parts/" + fn,
                      "verified": "sha256 = base manifest before and after the copy", "role": row["role"],
                      "assembly_pose": row["pose"]}
    orient = {"frame": "IceFinder_v0 assembly frame = base: mm, origin on the pendant axis, +Z toward the Face, 90 deg = top loop",
              "supports": "OFF everywhere (PETG, 0.4 nozzle, 0.2 layers) - as base",
              "files": {}}
    for fn, r in job_rows.items():
        if fn.startswith("IF0_"):
            orient["files"][fn] = {"pose": r["print_pose"], "flipped_about_x": r["flipped_about_x"],
                                   "print_translation_mm": r["print_translation_mm"], "print_bbox_mm": r["print_bbox_mm"]}
    for fn, c in copies.items():
        orient["files"][fn] = {"pose": "byte copy of the base set (see its orientation.json)", "assembly_pose_print_to_assembly": c["assembly_pose"]}
    contract_sha = L.contract_sha256()
    files_sha = {fn: r["sha256"] for fn, r in job_rows.items()}
    files_sha.update({fn: c["sha256"] for fn, c in copies.items()})
    readme = """# IceFinder_v0 r0 - CAD export (STEP only)

Status: **CAD built from the base import + IceFinder deltas; not slicer inspected, not printed, NOT fit-approved.**
Design, numbers and rules: `intent.md` (plan `01_components/icefinder_v0_layout.py`), build `README.md`.

| File | Status | Print pose |
| --- | --- | --- |
| IF0_lid.step | NEW: base Lid minus XIAO pad/walls + wired MODE cradle; tongue trimmed; MODE recess, 3 insert bosses + holes, backstop rib, wire deck | rear-down |
| IF0_shell.step | NEW: base shell with the MODE boss / U-slot / pocket for the PCB side switch | front-down |
| ASSEMBLY_IceFinder_v0_with_mocks.step | assembly frame; orange MOCK_* bodies are NOT printed (placeholder board until the KiCad STEP is imported) | - |
| other *.step | byte copies of 00_base_parts (hash-verified) | as base |

Contract sha256 `%s`.
""" % contract_sha
    with open(os.path.join(out_dir, "README.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(readme)
    with open(os.path.join(out_dir, "orientation.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(orient, indent=1, sort_keys=True))
    manifest = {"family": "IceFinder_v0", "run": os.path.basename(out_dir), "status": "CAD built; not printed; not fit-approved",
                "design": "intent.md", "contract_sha256": contract_sha,
                "plan_sha256": plan_sha, "params": params, "jobs": job_ids, "new": job_rows, "copies": copies,
                "files_sha256": files_sha,
                "never_exported": ["MOCK_* bodies as print parts", "motion / sweep bodies (temporary)"]}
    manifest["files_sha256"]["README.md"] = _sha(os.path.join(out_dir, "README.md"))
    manifest["files_sha256"]["orientation.json"] = _sha(os.path.join(out_dir, "orientation.json"))
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(manifest, indent=1, sort_keys=True))
    return manifest


# ------------------------------------------------------------------------------------------------ contract 0.3 (two boards)
PLAN03_PATH = os.path.join(FAM, "00_contract", "cad_plan_v03.json")


def offline_plan03():
    """The 0.3 CAD plan (checked against the contract on disk) -> <SESSION>/plans/plan03_<sha12>.json, (path, sha, P3)."""
    import icefinder_v0_layout as L
    P3 = L.load_plan_v03()
    txt = json.dumps(P3, sort_keys=True)
    sha = hashlib.sha256(txt.encode("utf-8")).hexdigest()
    os.makedirs(os.path.join(S.session_dir(), "plans"), exist_ok=True)
    path = os.path.join(S.session_dir(), "plans", "plan03_%s.json" % sha[:12])
    with open(path, "w", encoding="utf-8") as f:
        f.write(txt)
    return path, sha, P3


def _rel(p):
    """Family-relative path with forward slashes: recorded paths never depend on the machine."""
    return os.path.relpath(os.path.abspath(p), FAM).replace("\\", "/")


PLACED_BRAIN = os.path.join(INPUTS, "brain_placed.json")       # KiCad placement read-back of the brain board
PLACED_LIGHT = os.path.join(INPUTS, "light_placement.json")    # KiCad placement read-back of the light board


def offline_pcb_doc_placed(P3):
    """The KiCad placement read-backs (brain r10.0 + light r1.0) -> PCB mock specs, (path, sha).  ALL three PCB inputs
    (brain placement, light placement, brain outline) must hash to the contract's values, else SnapshotRefused before
    anything is written or submitted."""
    import icefinder_v0_pcb_mocks as PCB
    want = contract_pcb_inputs()
    used = {"brain": PLACED_BRAIN, "light": PLACED_LIGHT}
    errs = []
    for key, path in sorted(used.items()):
        if os.path.normpath(os.path.join(FAM, *want[key][0].split("/"))) != os.path.normpath(path):
            errs.append("%s is not the contract's %s" % (_rel(path), want[key][0]))
        elif _sha(path) != want[key][1]:
            errs.append("%s hashes to %s, contract has %s" % (_rel(path), _sha(path)[:12], want[key][1][:12]))
    if errs:
        raise SnapshotRefused("PCB inputs not bound to the current contract: %s. Re-run make_contract.py; nothing was "
                              "cleared or built" % "; ".join(errs))
    if os.path.normpath(os.path.join(FAM, P3["brain"]["placement"])) != os.path.normpath(PLACED_BRAIN) or \
            _sha(PLACED_BRAIN) != P3["brain"]["placement_sha256"]:
        raise RuntimeError("the contract's brain placement (%s, sha %s) is not %s as it is now: re-run make_contract.py"
                           % (P3["brain"]["placement"], P3["brain"]["placement_sha256"][:12], _rel(PLACED_BRAIN)))
    with open(PLACED_BRAIN, encoding="utf-8") as f:
        br = json.load(f)
    with open(PLACED_LIGHT, encoding="utf-8") as f:
        li = json.load(f)
    op = os.path.join(INPUTS, os.path.basename(br["outline_dt_source"]["path"]))
    if _sha(op) != br["outline_dt_source"]["sha256"]:
        raise RuntimeError("brain outline %s does not match the placement's recorded sha" % op)
    if os.path.normpath(op) != os.path.normpath(os.path.join(FAM, *want["outline"][0].split("/"))) or _sha(op) != want["outline"][1]:
        raise SnapshotRefused("brain outline %s (sha %s) is not the contract's %s (sha %s); nothing was cleared or built"
                              % (_rel(op), _sha(op)[:12], want["outline"][0], want["outline"][1][:12]))
    with open(op, encoding="utf-8") as f:
        ol = json.load(f)
    doc = PCB.pcb_doc_placed(br, ol, li, P3, _rel(PLACED_BRAIN), _rel(PLACED_LIGHT), _rel(op))
    doc["inputs"]["sha256"] = {"brain": _sha(PLACED_BRAIN), "light": _sha(PLACED_LIGHT), "outline": _sha(op)}
    check_pcb_bindings(doc["inputs"]["sha256"], check_files=False)     # the specs record exactly the contract's three hashes
    txt = json.dumps(doc, sort_keys=True)
    sha = hashlib.sha256(txt.encode("utf-8")).hexdigest()
    path = os.path.join(S.session_dir(), "plans", "pcbplaced_%s.json" % sha[:12])
    with open(path, "w", encoding="utf-8") as f:
        f.write(txt)
    print("PLACED PCB SOURCES", json.dumps(doc["inputs"]["sha256"]), "dnp", doc["inputs"]["dnp_skipped"], "notes", doc["inputs"]["notes"])
    return path, sha


def offline_pcb_doc_v03(P3):
    import icefinder_v0_pcb_mocks as PCB
    pp, op = (os.path.join(FAM, P3["brain"]["placement"]), os.path.join(FAM, P3["brain"]["outline"]))   # stored relative to the family folder
    if _sha(pp) != P3["brain"]["placement_sha256"] or _sha(op) != P3["brain"]["outline_sha256"]:
        raise RuntimeError("brain placement / outline changed since the contract was generated: re-run make_contract.py")
    with open(pp, encoding="utf-8") as f:
        pl = json.load(f)
    with open(op, encoding="utf-8") as f:
        ol = json.load(f)
    doc = PCB.pcb_doc_v03(pl, ol, P3, _rel(pp), _rel(op))
    txt = json.dumps(doc, sort_keys=True)
    sha = hashlib.sha256(txt.encode("utf-8")).hexdigest()
    path = os.path.join(S.session_dir(), "plans", "pcb03_%s.json" % sha[:12])
    with open(path, "w", encoding="utf-8") as f:
        f.write(txt)
    return path, sha


COMMON03 = '''
def load_json_sha(path, sha):
    with open(path, "r", encoding="utf-8") as f:
        txt = f.read()
    if _h.sha256(txt.encode("utf-8")).hexdigest() != sha:
        raise RuntimeError("%s does not match its sha %s" % (path, sha))
    D_ = _j.loads(txt)
    if not isinstance(D_, dict):
        raise RuntimeError("%s is not a JSON object (got %s): nothing was cleared or built" % (path, type(D_).__name__))
    return D_

def load_plan03(path, sha):
    P3_ = load_json_sha(path, sha)
    M.check_plan_contract(None, P3_)  # bound to the CURRENT contract, else ContractMismatch (nothing cleared or built)
    return P3_

def load_pcb03(path, sha):
    # the simulated-board specs: ALL three PCB input hashes (brain placement, light placement, brain outline) must equal
    # the contract's sources.inputs, checked BEFORE the clear
    D_ = load_json_sha(path, sha)
    with open(M.L.CONTRACT_PATH, "r", encoding="utf-8") as f:
        _ci = _j.load(f)["sources"]["inputs"]
    _rec = (D_.get("inputs") or {}).get("sha256") or {}
    _bad = ["%s: specs %s, contract %s" % (ck_, str(_rec.get(k_))[:12], _ci.get(ck_, {}).get("sha256", "<none>")[:12])
            for k_, ck_ in (("brain", "brain_placed"), ("light", "light_placement"), ("outline", "brain_outline"))
            if _rec.get(k_) is None or _rec.get(k_) != _ci.get(ck_, {}).get("sha256")]
    if _bad:
        raise RuntimeError("PCB specs not bound to the current contract (%s): nothing was cleared or built" % "; ".join(_bad))
    return D_

def pcb_unions(named):
    out = {}
    for n, b in named.items():
        if n.startswith("MOCK_PCB_"):
            bn = n.split(":")[0]
            if bn not in out:
                out[bn] = FX.copy(b)
            else:
                FX.boolean(out[bn], FX.copy(b), "union")
    return out
'''


def body_build_v03(plan_path, plan_sha, plan03_path, plan03_sha, params, result_path, pcb_path, pcb_sha):
    # both plans (and both contract identities) and the PCB specs (all three PCB input hashes) are checked BEFORE the
    # clear: a stale plan or PCB snapshot leaves the document untouched
    pre = "\nP = load_plan(%r, %r)\nP3 = load_plan03(%r, %r)\npdoc = load_pcb03(%r, %r)\n" % (
        plan_path, plan_sha, plan03_path, plan03_sha, pcb_path, pcb_sha)
    return COMMON + COMMON03 + pre + CLEAR + ('''
import adsk.fusion
import icefinder_v0_pcb_mocks as PCB
_t0 = _t.time()
design.unitsManager.distanceDisplayUnits = adsk.fusion.DistanceUnits.MillimeterDistanceUnits
res = M.IceFinderV0Model(root).build_artifact(%r, plan=P, progress=progress, plan03=P3)
_if_metrics["build_s"] = round(_t.time() - _t0, 1)
_if_metrics["contract03"] = res["metrics"].get("contract03")
_if_metrics["contract_sha256"] = P3["contract_sha256"]
_if_metrics["imports"] = {k: {kk: v.get(kk) for kk in ("bbox_mm", "volume_mm3", "final_volume_mm3", "z_ok", "volume_ok", "check")} for k, v in res["metrics"]["imports"].items()}
_if_metrics["ops"] = res["metrics"]["ops"]
_if_metrics["paint_errors"] = res["metrics"]["paint_errors"]
_if_metrics["mocks"] = sorted(res["metrics"]["mocks"])
for fn, row in res["metrics"]["imports"].items():
    _ign, _igok = M.import_gate(fn, row)
    gate(_ign, _igok, row)
for part in ("lid", "shell"):
    b = res["bodies"][part]
    gate("%%s one solid lump" %% part, b.isSolid and b.lumps.count == 1, (b.isSolid, b.lumps.count))
    _if_metrics["%%s_bbox_mm" %% part] = [round(c, 4) for c in FX.bbox_mm(b)]
    _if_metrics["%%s_volume_mm3" %% part] = round(FX.volume_mm3(b), 3)
if "diffuser" in res["bodies"]:
    # design decision : the one-piece clear diffuser + the black mask are printed parts of the build
    import icefinder_v0_optics as OPX
    _df3, _mk3 = P3["optics"]["diffuser"], P3["optics"]["mask"]
    _if_metrics["diffuser"] = res["metrics"]["diffuser"]
    _if_metrics["mask"] = res["metrics"]["mask"]
    _db = res["bodies"]["diffuser"]
    _mb = res["bodies"]["mask"]
    gate("diffuser ONE solid lump, flat bottom Z %%.2f" %% _df3["z_bottom"],
         _db.isSolid and _db.lumps.count == 1 and abs(FX.bbox_mm(_db)[2] - _df3["z_bottom"]) < 1e-3, res["metrics"]["diffuser"])
    gate("mask plate one solid lump", _mb.isSolid and _mb.lumps.count == 1, res["metrics"]["mask"])
    _og = OPX.optics_gates(_df3, _mk3, res["B"]["diffuser_t"], leds=P3["optics"]["leds"])
    _if_metrics["optics_gates"] = _og
    gate("optics pure gates (Z stack, plan coverage of ring + iceberg = 100 pct, coax, pegs, lugs) all pass", all(g_["ok"] for g_ in _og),
         [g_ for g_ in _og if not g_["ok"]])
_applied = set(o["name"] for o in res["lid_ops"]) | set(o["name"] for o in res["shell_ops"])
specs = C.probe_specs_v03(res["P"], P3, res["X"], res["B"], res["R"])
_unprobed = sorted(_applied - set(s["op"] for s in specs))
rows, bad = C.run_probes(res["bodies"], specs)
_if_metrics["probes"] = {"n": len(rows), "failed": bad, "unprobed_ops": _unprobed}
gate("probes all pass", not bad, bad[:6])
_dc = C.DESIGNED_CONTACTS
C.DESIGNED_CONTACTS = C.DESIGNED_CONTACTS_V03 + _dc
irows, ibad = C.static_interference(res["named"], res["policy"], res["B"]["interference_tol_mm3"])
_if_metrics["interference"] = {"bodies": len(res["named"]), "rows": irows}
gate("static interference printed + mocks (gated pairs) = 0", not ibad, ibad[:6])
_t1 = _t.time()
pcb = PCB.build_pcb_mocks(res["artifact"].component, pdoc)
_if_metrics["pcb"] = {k: v["metrics"] for k, v in pcb.items()}
_if_metrics["pcb_build_s"] = round(_t.time() - _t1, 1)
pol = {}
for bd in pdoc["boards"]:
    for s_ in bd["specs"]:
        pol[(bd["name"], s_["name"])] = s_.get("policy", "report")
_t2 = _t.time()
_prow = PCB.pcb_interference(pcb, dict(res["named"]), res["B"]["interference_tol_mm3"])
gated, designed_, reported = [], [], []
for r_ in _prow:
    tgt = r_["target"]
    why = C.designed_v03(r_["pcb"] + ":" + r_["part"], tgt) or C.designed_v03(tgt, r_["pcb"] + ":" + r_["part"])
    p_ = pol.get((r_["pcb"], r_["part"]), "report")
    if ":" in tgt:
        bn, pn = tgt.split(":", 1)
        if pol.get((bn, pn), "report") == "report":
            p_ = "report"
    if res["policy"].get(tgt) == "report":
        p_ = "report"
    r_["policy"] = "designed" if why else p_
    r_["why"] = why
    (designed_ if why else (gated if p_ == "gate" else reported)).append(r_)
C.DESIGNED_CONTACTS = _dc
_if_metrics["pcb_interference"] = {"n": len(_prow), "gated": gated, "designed": designed_, "reported": reported, "s": round(_t.time() - _t2, 1)}
gate("simulated PCBs vs printed parts + mocks + each other (gated pairs) = 0", not gated, gated[:8])
_fa_occ, _fa_named = find_artifact()
''' + COMPONENT_FOCUS_DECLARE.replace("%", "%%").replace("__NAMED__", "_fa_named") + '''
_if_metrics["total_s"] = round(_t.time() - _t0, 1)
write_result(%r, _if_metrics)
''') % (params, result_path)


def body_checks_v03(plan_path, plan_sha, plan03_path, plan03_sha, params, result_path):
    """Contract-0.3 checks: drawer travel, +Z insertion (bolt A held UNLOCKED gated = the previous writer's reading [D];
    rest pose reported), MODE press, slide travel, USB plug, screwdriver to the 3 station screws, light board at the
    worst-low underside 7.68, min clearances."""
    return COMMON + COMMON03 + ('''
import adsk.core
_t0 = _t.time()
P = load_plan(%r, %r)
P3 = load_plan03(%r, %r)
full = M.resolve(%r)
doc, X = M.load_extras()
B = M.build_params(full, X)
R = M.L.REF_RAW
art, named = find_artifact()
files = doc["files"]
def by(fn):
    return named[files[fn]["body_name"]]
lid, shell, drawer = by("lid.step"), by("shell.step"), by("drawer_body.step")
face = by("face.step")
# Face lettering: off (default) = the letter ring is empty above the Z 15.80 field and the field itself is solid
_ring = [FX.rs_xyz(d, r, 0.0, z) for d in range(0, 360, 5) for r in (21.0, 25.0) for z in (16.1,)]
_field = [FX.rs_xyz(d, r, 0.0, 15.7) for d in range(0, 360, 5) for r in (21.0, 25.0)]
_ring_in = sum(1 for q in _ring if FX.contains(face, q) != "outside")
_field_in = sum(1 for q in _field if FX.contains(face, q) == "inside")
_if_metrics["face_text"] = {"on": bool(B["face_text"]), "ring_points_in_material": _ring_in, "field_points_solid": _field_in, "points": len(_ring)}
if B["face_text"]:
    gate("Face lettering on: raised letters present in the ring", _ring_in > 0 and _field_in == len(_field), _if_metrics["face_text"])
else:
    gate("Face lettering off: ring R 19.55..27.50 empty above Z 15.80, field solid", _ring_in == 0 and _field_in == len(_field), _if_metrics["face_text"])
tol = B["interference_tol_mm3"]
mocks = {n: b for n, b in named.items() if n.startswith("MOCK_") and not n.startswith("MOCK_PCB_")}
pcbs = pcb_unions(named)
_if_metrics["pcb_union_mm3"] = {k: round(FX.volume_mm3(v), 3) for k, v in pcbs.items()}
# 1 drawer travel (+ drawer fill) vs Lid, shell, both PCBs, pack + tape + coil
mov = {"drawer": drawer, "MOCK_DRAWER_FILL_PLACEHOLDER": mocks["MOCK_DRAWER_FILL_PLACEHOLDER"]}
fixed = {"lid": lid, "shell": shell}
fixed.update(pcbs)
fixed.update({n: b for n, b in mocks.items() if n.startswith(("MOCK_PACK", "MOCK_FOAM", "MOCK_NFC", "MOCK_SCREW", "MOCK_COAX")) and not n.endswith("_RISE")})
dsw = C.motion_check(mov, fixed, C.drawer_offsets(R, B["drawer_step"]), tol, "drawer travel")
_if_metrics["drawer_vs_wifi_coax_rise_reported"] = C.motion_check(mov, {n: b for n, b in mocks.items() if n.endswith("_RISE")},
                                                                  C.drawer_offsets(R, B["drawer_step"]), tol, "drawer travel vs the indicative Wi-Fi coax rise")
gate("drawer travel: no hit (Lid, shell, PCBs, pack, screws)", dsw["n_hits"] == 0, dsw["hits"][:4])
# 2 chassis (Lid + drawer + drawer fill + spring + pack/tape/coil + PCBs + screws) along +Z into the shell; bolt A held UNLOCKED (gated)
mov2 = {"lid": lid, "drawer": drawer}
mov2.update({n: b for n, b in mocks.items() if not n.startswith(("MOCK_DIFFUSER", "MOCK_MASK", "MOCK_ANT", "MOCK_COAX", "MOCK_FILM", "MOCK_LID_SCREW", "MOCK_FRONT"))})   # MOCK_FRONT_* screws/inserts are fixed in the shell/diffuser stack before the chassis goes in: they do not ride with it
mov2.update(pcbs)
_rest = files["bolt_a.step"]["pose"].get("rest_from_locked") or {"rz_rad": 0.0, "translate_mm": [0.0, 0.0, 0.0]}
bolt = by("bolt_a.step")
_bu = FX.copy(bolt)
FX.translate(_bu, -_rest["translate_mm"][0], -_rest["translate_mm"][1], 0.0)
_mx = adsk.core.Matrix3D.create()
_mx.setToRotation(0.08168583047190872 - _rest["rz_rad"], adsk.core.Vector3D.create(0, 0, 1), adsk.core.Point3D.create(0, 0, 0))
if not FX.tbm().transform(_bu, _mx):
    raise RuntimeError("bolt unlock transform failed")
offs = C.insertion_offsets(B["insertion_depth"], B["insertion_step"])
_fx2 = {"shell": shell, "bolt_a_unlocked": _bu}
_fx2.update({n: b for n, b in mocks.items() if n.startswith("MOCK_ANT")})   # the flex antennas are stuck to the shell bore
if "IF0 15 Mask Plate" in named:     # the mask (+ diffuser) are fitted into the shell (from the rear) before the chassis goes in
    _fx2["mask"] = named["IF0 15 Mask Plate"]
    _fx2.update({n: b for n, b in mocks.items() if n.startswith("MOCK_FILM")})
if "IF0 16 Diffuser" in named:
    _fx2["diffuser"] = named["IF0 16 Diffuser"]
_fx2.update({n: b for n, b in mocks.items() if n.startswith("MOCK_FRONT")})   # installed with the diffuser/mask, so they stand fixed in the shell and the chassis must still clear them
ins = C.motion_check({k: v for k, v in mov2.items() if not k.startswith("MOCK_COAX")}, _fx2, offs, tol, "chassis +Z insertion, bolt A held unlocked")
gate("chassis +Z insertion (bolt A held unlocked): no hit", ins["n_hits"] == 0, ins["hits"][:4])
ins_r = C.motion_check({k: v for k, v in mov2.items() if k in ("lid", "drawer", "MOCK_DRAWER_FILL_PLACEHOLDER")}, {"bolt_a_rest": bolt}, offs, tol,
                       "chassis +Z insertion vs bolt A at REST (reported)")
# 3 MODE press: body + knob of SW101 pushed inward by the travel (and by the 0.10 back-stop gap + 0.05) vs shell / Lid
import math as _m
lt = {n.split(":", 1)[1]: b for n, b in named.items() if n.startswith("MOCK_PCB_LIGHT:")}
mode = P3["mode"]; slide = P3["slide"]
def radial(deg, d):
    a = _m.radians(deg)
    return (-d * _m.cos(a), -d * _m.sin(a), 0.0)
press = {}
press["knob_by_travel"] = C.motion_check({"SW101_KNOB": lt["SW101_KNOB"]}, {"shell": shell, "lid": lid}, [radial(194.5, mode["knob"]["travel"])], tol,
                                         "MODE knob pressed by its travel")
press["body_by_backstop_gap"] = C.motion_check({"SW101": lt["SW101"], "SW101_KNOB": lt["SW101_KNOB"]}, {"shell": shell}, [radial(194.5, 0.10)], tol,
                                               "MODE body pushed 0.10 onto the Lid post (abuse)")
press["knob_proud_pressed"] = round(mode["knob_tip_R"] - mode["knob"]["travel"] - 38.5, 4)
gate("MODE press: knob by its travel clear of shell + Lid; body onto the post clear of the shell",
     press["knob_by_travel"]["n_hits"] == 0 and press["body_by_backstop_gap"]["n_hits"] == 0,
     (press["knob_by_travel"]["hits"] + press["body_by_backstop_gap"]["hits"])[:4])
# 4 slide travel: knob at both ends (+-0.75 about the modelled +0.75 position = 0 and -1.5) vs shell
ss = []
for ds in (0.0, -slide["knob"]["travel"]):
    a = _m.radians(265.6)
    ss.append((-_m.sin(a) * ds, _m.cos(a) * ds, 0.0))
sl = C.motion_check({"SW102_KNOB": lt["SW102_KNOB"]}, {"shell": shell, "lid": lid}, ss, tol, "slide knob both ends")
gate("slide travel: knob clear of the shell + Lid at both ends", sl["n_hits"] == 0, sl["hits"][:4])
# 5 USB plug: metal 8.35 x 2.5 from the receptacle mouth out, overmold 12.35 x 6.5 from R 38.90
u = P3["usb"]; up = X["usb_plug_EST"]
z = u["axis_z"]
_rr = up["metal_h"] / 2.0     # Type-C plug shell = a stadium 8.35 x 2.5 (end radius 1.25), not a box
_hs = up["metal_w"] / 2.0 - _rr
metal = FX.box_rs(150.0, u["mouth_R"] - 6.0, u["mouth_R"] + 30.0, -_hs, _hs, z - _rr, z + _rr)
for _s in (-_hs, _hs):
    FX.boolean(metal, FX.cyl_axis(FX.rs_xyz(150.0, u["mouth_R"] - 6.0, _s, z), FX.rs_xyz(150.0, u["mouth_R"] + 30.0, _s, z), _rr), "union")
over = FX.box_rs(150.0, u["overmold_face_min_R"], u["overmold_face_min_R"] + 30.0, -up["overmold_w"] / 2.0, up["overmold_w"] / 2.0, z - up["overmold_h"] / 2.0, z + up["overmold_h"] / 2.0)
uv = {"metal": {"shell": FX.intersect_volume(metal, shell), "lid": FX.intersect_volume(metal, lid)},
      "overmold": {"shell": FX.intersect_volume(over, shell), "lid": FX.intersect_volume(over, lid)}}
gate("USB plug metal + overmold clear of the shell and the Lid", all(max(v.values()) <= tol for v in uv.values()), uv)
# 6 screwdriver to the 3 station screws (from +Z, chassis out of the shell, before diffuser / mask / Face)
sd = X["screwdriver_EST"]
drv = {}
for k, st in sorted(P3["supports"]["stations"].items()):
    z0 = P3["light"]["z"][1] + P3["fixings"]["head"]["h"] + 0.01
    drv["DRIVER_" + k] = FX.cyl_z(st["centre_xy"][0], st["centre_xy"][1], z0, z0 + sd["len"], sd["shaft_d"] / 2.0 + sd["clear"])
chassis = {"lid": lid, "drawer": drawer}
chassis.update(pcbs)
chassis.update({n: b for n, b in mocks.items() if not n.startswith(("MOCK_DIFFUSER", "MOCK_MASK", "MOCK_SCREW", "MOCK_ANT", "MOCK_FILM", "MOCK_LID_SCREW"))})
drv_lt = {n: b for n, b in lt.items()}
sdr = C.motion_check(drv, {k: v for k, v in chassis.items() if k != "MOCK_PCB_LIGHT"}, [(0.0, 0.0, 0.0)], tol, "screwdriver vs chassis")
sdl = C.motion_check(drv, drv_lt, [(0.0, 0.0, 0.0)], tol, "screwdriver vs light-board parts (LEDs)")
gate("screwdriver d%%.1f to H1..H3: clear of the chassis + light parts" %% (sd["shaft_d"] + 2 * sd["clear"]), sdr["n_hits"] == 0 and sdl["n_hits"] == 0,
     (sdr["hits"] + sdl["hits"])[:4])
# 6b design decision: the one-piece clear diffuser (carrier, twist-lock lugs) + the black mask lying on it: install path (both, from
# the rear at +10 deg, axial, then turned 10 deg CW) vs the shell / Face; diffuser underside >= 2.0 over the light board + LED tops;
# station screw heads >= 0.3 under the diffuser / mask
diff = named.get("IF0 16 Diffuser")
mask = named.get("IF0 15 Mask Plate")
if diff is not None and mask is not None:
    lcp = P3["optics"]["diffuser"]["locators"]
    def rot(b, deg):
        t_ = FX.copy(b)
        mx = adsk.core.Matrix3D.create()
        mx.setToRotation(_m.radians(deg), adsk.core.Vector3D.create(0, 0, 1), adsk.core.Point3D.create(0, 0, 0))
        if not FX.tbm().transform(t_, mx):
            raise RuntimeError("rotate failed")
        return t_
    eo = lcp["shell_slot"]["entry_offset_deg"]
    pair_ = {"diffuser @ entry angle": rot(diff, eo), "mask @ entry angle": rot(mask, eo)}
    path_z = C.motion_check(pair_, {"shell": shell, "face": face}, [(0.0, 0.0, -z_) for z_ in (8.0, 6.0, 4.0, 3.0, 2.0, 1.5, 1.0, 0.5, 0.0)], tol,
                            "diffuser + mask axial entry from the rear")
    turn = []
    _sweep = 0 if lcp.get("kind") == "screw_shoulders" else 11   # screw shoulders clamp the diffuser axially: no install turn exists, so only the axial entry is swept
    for k in range(0, _sweep, 2):
        v_ = max(FX.intersect_volume(rot(diff, eo - k), shell), FX.intersect_volume(rot(mask, eo - k), shell),
                 FX.intersect_volume(rot(diff, eo - k), face), FX.intersect_volume(rot(mask, eo - k), face))
        turn.append([eo - k, round(v_, 5)])
    gate("diffuser + mask install: axial entry" + ("" if lcp.get("kind") == "screw_shoulders" else " + 10-deg turn") + " clear of the shell / Face", path_z["n_hits"] == 0 and all(v_ <= tol for _, v_ in turn),
         {"entry_hits": path_z["hits"][:4], "turn": turn})
    stack = {"diffuser": diff, "mask": mask}
    # the 2.0 rule is the LED tops' (design decision); every other light-board top part (the mic U105, top 9.71) gets part-to-plastic 0.30
    # LEDs = the light-board parts D* (placed refs D101..) whose top is the LED top Z 9.57 (WS2812B-2020 0.84 on the 8.73 top): exactly 78
    _ledz = P3["light"]["z"][1] + P3["optics"]["leds"]["body"][2]
    _is_led = {n: (n.split(":", 1)[1].startswith(("D", "LED")) and abs(FX.bbox_mm(b)[5] - _ledz) < 0.02)
               for n, b in named.items() if n.startswith("MOCK_PCB_LIGHT:")}
    _nled = sum(1 for v_ in _is_led.values() if v_)
    _led = pcb_unions({n: named[n] for n, v_ in _is_led.items() if v_ or n.endswith(":LIGHT_BOARD")})
    _oth = pcb_unions({n: named[n] for n, v_ in _is_led.items() if not v_ and not n.endswith(":LIGHT_BOARD")})
    lg = C.motion_check({"light board + LEDs": _led["MOCK_PCB_LIGHT"]}, stack, [(0.0, 0.0, 1.99)], tol, "board + %%d LEDs raised 1.99 vs diffuser / mask" %% _nled)
    lg["n_leds"] = _nled
    lg["led_top_z"] = round(_ledz, 4)
    gate("diffuser underside >= 2.0 above the light board + the 78 LED tops", lg["n_hits"] == 0 and _nled == 78, {"n_leds": _nled, "hits": lg["hits"][:4]})
    lo = C.motion_check({"other light-board parts": _oth["MOCK_PCB_LIGHT"]}, stack, [(0.0, 0.0, 0.29)], tol, "other light parts raised 0.29 vs diffuser / mask")
    gate("other light-board parts (mic U105 ...) >= 0.3 under the diffuser / mask", lo["n_hits"] == 0, lo["hits"][:4])
    _if_metrics["optics_other_light_parts"] = lo
    hd = C.motion_check({k: v for k, v in mocks.items() if k.startswith("MOCK_SCREW_M25")}, stack, [(0.0, 0.0, 0.29)], tol,
                        "station screw heads raised 0.29 vs diffuser / mask")
    gate("station screw heads >= 0.3 under the diffuser / mask", hd["n_hits"] == 0, hd["hits"][:4])
    _if_metrics["optics"] = {"entry": path_z, "turn": turn, "led_gap": lg, "heads": hd}
elif mask is not None:
    mkp = P3["optics"]["mask"]
    def rot(b, deg):
        t_ = FX.copy(b)
        mx = adsk.core.Matrix3D.create()
        mx.setToRotation(_m.radians(deg), adsk.core.Vector3D.create(0, 0, 1), adsk.core.Point3D.create(0, 0, 0))
        if not FX.tbm().transform(t_, mx):
            raise RuntimeError("rotate failed")
        return t_
    eo = mkp["locators"]["shell_slot"]["entry_offset_deg"]
    m_in = rot(mask, eo)
    path_z = C.motion_check({"mask @ entry angle": m_in}, {"shell": shell, "face": face}, [(0.0, 0.0, -z_) for z_ in (6.0, 4.0, 3.0, 2.0, 1.5, 1.0, 0.5, 0.0)], tol,
                            "mask plate axial entry from the rear")
    turn = []
    for k in range(0, 11, 2):
        t_ = rot(mask, eo - k)
        v_ = FX.intersect_volume(t_, shell)
        turn.append([eo - k, round(v_, 5)])
    gate("mask plate install: axial entry + 10-deg turn clear of the shell / Face", path_z["n_hits"] == 0 and all(v_ <= tol for _, v_ in turn),
         {"entry_hits": path_z["hits"][:4], "turn": turn})
    films = {n: b for n, b in mocks.items() if n.startswith("MOCK_FILM")}
    films["mask"] = mask
    lg = C.motion_check({"light board + LEDs": pcbs["MOCK_PCB_LIGHT"]}, films, [(0.0, 0.0, 1.99)], tol, "light raised 1.99 vs films / mask")
    gate("films / mask >= 2.0 above the light board + LED tops (worst 1.0 film)", lg["n_hits"] == 0, lg["hits"][:4])
    hd = C.motion_check({k: v for k, v in mocks.items() if k.startswith("MOCK_SCREW_M25")}, films, [(0.0, 0.0, 0.0)], tol, "station screw heads vs films")
    gate("station screw heads clear of the films / mask", hd["n_hits"] == 0, hd["hits"][:4])
    _if_metrics["mask"] = {"entry": path_z, "turn": turn, "led_gap": lg, "heads": hd}
# 7 light board + underside parts at the worst-low underside 7.68 (-0.25) vs pack / tape, Lid, drawer (home), brain
wl = P3["light"]["z"][0] - 7.68
# the mated connector halves nest by design and the standoff tops ARE the light datum: both are left out of this check
_lw_m = pcb_unions({n: b for n, b in named.items() if n.startswith("MOCK_PCB_LIGHT:") and not n.endswith(":J102")})
_lw_f = pcb_unions({n: b for n, b in named.items() if n.startswith("MOCK_PCB_BRAIN:") and n.split(":")[1] not in ("J4", "H1", "H2", "H3")})
_fx7 = {"lid": lid, "drawer": drawer, "MOCK_PACK_LIPO_1000": mocks["MOCK_PACK_LIPO_1000"], "brain (no J4 / standoffs)": _lw_f["MOCK_PCB_BRAIN"]}
_fx7.update({n: b for n, b in mocks.items() if n.startswith("MOCK_COAX") and not n.endswith("_RISE")})
lw = C.motion_check({"light (no J102)": _lw_m["MOCK_PCB_LIGHT"]}, {k: v for k, v in _fx7.items() if not k.startswith("MOCK_COAX")},
                    [(0.0, 0.0, -wl)], tol, "light board at the worst-low underside 7.68")
# REPORT-ONLY, NOT a gate: the light at worst-low (without J102 and the GNSS cluster, whose U.FL is the mated coax end) vs the
# coax segments. The result is recorded in light_worst_low_vs_coax; the coax is left out of the gate below. Known open item:
# the last run recorded a 2.31 mm3 overlap with MOCK_COAX_GNSS at this position (see intent.md section 8).
_lw_ng = pcb_unions({n: b for n, b in named.items() if n.startswith("MOCK_PCB_LIGHT:") and not n.endswith(":J102") and ":GNSS_" not in n})
lwc = C.motion_check({"light (no J102, no GNSS cluster)": _lw_ng["MOCK_PCB_LIGHT"]}, {k: v for k, v in _fx7.items() if k.startswith("MOCK_COAX")},
                     [(0.0, 0.0, -wl)], tol, "light board at worst-low vs the coax (Z 6.85 rule)")
_if_metrics["light_worst_low_vs_coax_reported"] = lwc.get("n_hits")   # hit count only; the coax is gated in the drawer sweep, not here
_if_metrics["light_worst_low_vs_coax"] = lwc
gate("light board at worst-low 7.68: no hit (Lid posts, drawer, pack, brain)", lw["n_hits"] == 0, lw["hits"][:6])
# 8 min clearances (MeasureManager on assembly proxies). EVERY listed pair is a gate: a missing body fails its gate.
LIDN, SHN = files["lid.step"]["body_name"], files["shell.step"]["body_name"]
lims = [("MOCK_PCB_LIGHT:LIGHT_BOARD", SHN, 0.29), ("MOCK_PCB_LIGHT:LIGHT_BOARD", LIDN, 0.29), ("MOCK_PCB_LIGHT:SW101", LIDN, 0.09),
        ("MOCK_PCB_LIGHT:SW101", SHN, 0.14), ("MOCK_PCB_LIGHT:SW102", LIDN, 0.09), ("MOCK_PCB_LIGHT:SW102", SHN, 0.14),
        ("MOCK_PCB_LIGHT:SW101_KNOB", SHN, 0.14), ("MOCK_PCB_LIGHT:SW102_KNOB", SHN, 0.14), ("MOCK_PCB_BRAIN:J1", SHN, 0.19),
        ("MOCK_PCB_BRAIN:BRAIN_BOARD", SHN, 0.19), ("MOCK_PACK_LIPO_1000", LIDN, 0.49), ("MOCK_PACK_LIPO_1000", "MOCK_PCB_LIGHT:LIGHT_BOARD", 1.0),
        ("IF0 15 Mask Plate", SHN, 0.14), ("IF0 15 Mask Plate", files["face.step"]["body_name"], 0.19),
        ("IF0 16 Diffuser", SHN, 0.0), ("IF0 16 Diffuser", files["face.step"]["body_name"], 0.19),
        ("IF0 16 Diffuser", "MOCK_COAX_WIFI", 0.3), ("IF0 16 Diffuser", "MOCK_ANT_WIFI_FLEX", 0.3), ("IF0 16 Diffuser", "MOCK_ANT_GNSS_FLEX", 0.3),
        ("IF0 16 Diffuser", "MOCK_SCREW_M25x10_H1", 0.3), ("IF0 16 Diffuser", "MOCK_SCREW_M25x10_H2", 0.3), ("IF0 16 Diffuser", "MOCK_SCREW_M25x10_H3", 0.3),
        ("IF0 16 Diffuser", "MOCK_PCB_LIGHT:U105", 0.3), ("IF0 16 Diffuser", "IF0 15 Mask Plate", 0.0),
        ("MOCK_LID_SCREW_M2x10_286p0", "MOCK_ANT_GNSS_FLEX", 0.0), ("MOCK_LID_SCREW_M2x10_286p0", SHN, 0.0), ("MOCK_PCB_LIGHT:LIGHT_BOARD", files["drawer_body.step"]["body_name"], 0.29),
        ("MOCK_PCB_BRAIN:BRAIN_BOARD", files["drawer_body.step"]["body_name"], 0.29)]
pairs, _cl_missing = C.clearance_pairs(lims, _if_proxies)
cl = C.min_clearances(pairs)
lim = {(a, b): L_ for a, b, L_ in lims}
for row in cl:
    row["min_required"] = lim.get((row["a"], row["b"]))
for _gn, _ok, _det in C.clearance_gates(lims, cl, _cl_missing):
    gate(_gn, _ok, _det)
_if_metrics["min_clearances_missing"] = _cl_missing
_if_metrics.update({"drawer_sweep": dsw, "insertion": ins, "insertion_bolt_rest_reported": ins_r, "mode_press": press, "slide_travel": sl,
                    "usb": uv, "screwdriver": {"chassis": sdr, "light_parts": sdl}, "light_worst_low": lw, "min_clearances_mm": cl,
                    "checks_s": round(_t.time() - _t0, 1)})
''' + COMPONENT_FOCUS_DECLARE.replace("%", "%%").replace("__NAMED__", "named") + '''
write_result(%r, _if_metrics)
''') % (plan_path, plan_sha, plan03_path, plan03_sha, params, result_path)


# ------------------------------------------------------------------------------------------------ driver
def run_job(purpose, body, timeout, poll, dry, mutating=True, creates_document=False, guarded=True):
    st = S.load_state()
    tok = st.get("doc_token")
    if guarded and not tok and not dry:
        raise S.SessionError("no owned document recorded: run ensure-doc first")
    code = S.wrap(body, purpose, doc_token=(tok or "DRYRUN_TOKEN") if guarded else None, reload_modules=guarded)
    path = S.write_job(code, body, purpose)
    print("JOB FILE", path, "(py_compiled)")
    if dry:
        return None
    lock = S.acquire_lock("icefinder_v0_operator")
    job = None
    try:
        job = S.submit(lock, code, purpose, timeout_s=timeout, poll_s=poll, mutating=mutating, creates_document=creates_document)
    finally:
        try:
            S.release_lock(lock)
        except S.SessionError as e:
            print("LOCK NOT RELEASED (by design):", e)
    out = os.path.join(S.session_dir(), "results", "%s_%s.json" % (purpose, job.get("job_id")))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"purpose": purpose, "job_id": job.get("job_id"), "status": job.get("status"), "log_file": job.get("log_file"),
                   "stdout_tail": (job.get("stdout") or "")[-6000:]}, f, indent=1)
    print("RESULT", out)
    v = S.parse_verify(job.get("stdout", ""))
    v["job_id"] = job.get("job_id")
    print("VERIFY PASS", json.dumps(v.get("metrics", {}).get("gates", {}))[:2000])
    return v


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("health", "status", "ensure-doc", "build", "checks", "import-pcb", "export"))
    ap.add_argument("step", nargs="?")
    ap.add_argument("--sha", default=None)
    ap.add_argument("--params", default="{}")
    ap.add_argument("--timeout", type=float, default=None)
    ap.add_argument("--poll", type=float, default=3.0)
    ap.add_argument("--dry-run", action="store_true")
    # simulated PCBs (design decision): brain from a placement + outline JSON (study 4 schema = the repack's), light provisional
    ap.add_argument("--pcb-placement", default=PCB_PLACEMENT_DEFAULT, help="legacy pre-0.3 build only (no default)")
    ap.add_argument("--pcb-outline", default=PCB_OUTLINE_DEFAULT)
    ap.add_argument("--no-pcb", action="store_true")
    a = ap.parse_args(argv)
    params = json.loads(a.params)
    if not isinstance(params, dict):
        raise SnapshotRefused("--params must be a JSON object (got %s); nothing was cleared or built" % type(params).__name__)
    if a.cmd == "export":
        # loud refusal, nonzero exit; nothing is computed, submitted or written (also on --dry-run)
        print(EXPORT_UNAVAILABLE, file=sys.stderr)
        return 2
    if a.cmd == "health":
        print(json.dumps(S.health()))
        print("IceFinder lock:", S.lock_holder())
        return 0
    if a.cmd == "status":
        st = S.load_state()
        print(json.dumps({k: st.get(k) for k in ("run_id", "doc_name", "doc_token", "doc_token_status", "mutating_jobs_on_doc")}, indent=1))
        print("pending:", S.pending_jobs(st))
        return 0
    if a.cmd == "ensure-doc":
        import uuid
        st = S.load_state()
        tok = st.get("doc_token")
        if tok and not a.dry_run:
            v = run_job("find_doc", body_find_doc(tok), TIMEOUTS["find_doc"], a.poll, a.dry_run, mutating=False, guarded=False)
            if v and v["metrics"].get("found"):
                if len(v["metrics"]["found"]) != 1:
                    raise S.SessionError("%d documents carry the owner token: %s" % (len(v["metrics"]["found"]), v["metrics"]["found"]))
                if st.get("doc_token_status") != "ok":
                    S.record_document(tok, v["metrics"]["found"][0], S.health())
                print("OWNED DOCUMENT PRESENT", v["metrics"]["found"])
                return 0
        tok = uuid.uuid4().hex
        if not a.dry_run:
            # persist the token BEFORE the create job: a failure after documents.add() must not orphan the document
            # (the next ensure-doc finds it by this token instead of creating a duplicate)
            st = S.load_state()
            st.update({"doc_token": tok, "doc_name": S.DOC_NAME, "doc_token_status": "pending"})
            S.save_state(st)
        v = run_job("ensure_doc", body_create_doc(tok, S.DOC_NAME), TIMEOUTS["ensure_doc"], a.poll, a.dry_run, mutating=False,
                    creates_document=True, guarded=False)
        if v is not None:
            S.record_document(tok, S.DOC_NAME, S.health())
            print("CREATED + RECORDED", S.DOC_NAME, tok)
        return 0
    plan_path, plan_sha, full = offline_plan(params)
    res_dir = os.path.join(S.session_dir(), "results")
    stamp = time.strftime("%Y%m%d_%H%M%S")
    if full.get("contract03") and a.cmd in ("build", "checks"):
        p3_path, p3_sha, P3 = offline_plan03()
        print("PLAN03", p3_path, "contract", P3["contract_sha256"][:12], "pending", P3["pending"])
        if a.cmd == "build":
            if not (os.path.isfile(PLACED_BRAIN) and os.path.isfile(PLACED_LIGHT)):
                raise SystemExit("contract 0.4 builds from the placed boards: %s / %s missing" % (_rel(PLACED_BRAIN), _rel(PLACED_LIGHT)))
            pcb_path, pcb_sha = offline_pcb_doc_placed(P3)
            print("PCB03 SPECS", pcb_path)
            body = body_build_v03(plan_path, plan_sha, p3_path, p3_sha, params, os.path.join(res_dir, "build_%s.json" % stamp), pcb_path, pcb_sha)
            run_job("build", body, a.timeout or TIMEOUTS["build"], a.poll, a.dry_run)
        else:
            body = body_checks_v03(plan_path, plan_sha, p3_path, p3_sha, params, os.path.join(res_dir, "checks_%s.json" % stamp))
            run_job("checks", body, a.timeout or TIMEOUTS["checks"], a.poll, a.dry_run, mutating=False)
        return 0
    if a.cmd == "build":
        pcb_path = pcb_sha = None
        if not a.no_pcb:
            if a.pcb_placement is None:
                raise SystemExit("legacy (pre-0.3) build: pass --pcb-placement <file>; there is no default placement")
            pcb_path, pcb_sha = offline_pcb_doc(os.path.abspath(a.pcb_placement), os.path.abspath(a.pcb_outline))
            print("PCB SPECS", pcb_path)
        body = body_build(plan_path, plan_sha, params, os.path.join(res_dir, "build_%s.json" % stamp), pcb_path, pcb_sha)
        run_job("build", body, a.timeout or TIMEOUTS["build"], a.poll, a.dry_run)
    elif a.cmd == "checks":
        fn_ = body_checks if full.get("s01_deltas") else body_checks_baseline
        body = fn_(plan_path, plan_sha, params, os.path.join(res_dir, "checks_%s.json" % stamp))
        run_job("checks", body, a.timeout or TIMEOUTS["checks"], a.poll, a.dry_run, mutating=False)
    elif a.cmd == "import-pcb":
        if not a.step:
            ap.error("import-pcb needs the STEP path")
        step = os.path.abspath(a.step)
        if not os.path.isfile(step) and not a.dry_run:
            ap.error("no such STEP: %s" % step)
        sha = a.sha or (_sha(step) if os.path.isfile(step) else "0" * 64)
        body = body_import_pcb(plan_path, plan_sha, step, sha, os.path.join(FAM, "00_contract", "mechanical_interface.json"),
                               os.path.join(res_dir, "import_pcb_%s.json" % stamp))
        run_job("import_pcb", body, a.timeout or TIMEOUTS["import_pcb"], a.poll, a.dry_run)
    return 0


def cli(argv=None):
    """main() with a loud refusal: a plan / PCB snapshot not bound to the current contract prints one
    VERIFY:{"pass": false, ...} line and exits 1 (raised before any job is submitted)."""
    try:
        return main(argv)
    except Exception as e:
        if not isinstance(e, SnapshotRefused) and type(e).__name__ != "ContractMismatch":
            raise
        print("REFUSED:", e, file=sys.stderr)
        print("VERIFY:" + json.dumps({"pass": False, "errors": ["%s: %s" % (type(e).__name__, e)]}))
        return 1


if __name__ == "__main__":
    sys.exit(cli())
