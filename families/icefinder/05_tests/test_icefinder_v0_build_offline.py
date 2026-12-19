"""IceFinder_v0 PHASE 2a offline tests (no Fusion, no HTTP).

  1 schema defaults == plan() values (editable + derived), build params == the frozen base extras
  2 every Lid / shell delta op has probes (cut -> a void probe, join -> a material probe) + neighbour probes
  3 probe expectations agree with the analytic tool shapes (pure membership)
  4 removal tools do not intersect the kept base features (Lid disc, lip, base bosses 28/109/179/332, hook columns, tail block,
    rib, switch cradle, USB tongue lower block / kept upper block; shell bolt guide, USB opening, Lid screws); join tools
    stay out of the drawer's swept volume
  5 base STEP hashes == the base manifest; base_import.json up to date; the transforms reproduce the assembly Z ranges and
    the frame landmarks (re-computed here from the STEP vertices)
  6 mock specs are consistent (MOCK_ names, rectangles, rods), the KiCad landmark probes are mirror-sensitive
  7 every operator job body is generated and py_compiles (dry runs into a temporary session dir)
  8 the session refuses a wrong document token / a foreign document (simulated adsk), refuses forbidden
    endpoints and un-guarded mutating payloads

Run:  python -B -X utf8 test_icefinder_v0_build_offline.py
"""
import json
import math
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
FAM = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(FAM, "01_components"))
sys.path.insert(0, os.path.join(FAM, "02_models"))

import icefinder_v0_layout as L  # noqa: E402
import icefinder_v0_geom as G  # noqa: E402
import icefinder_v0_import as IMP  # noqa: E402
import icefinder_v0_lid as LID  # noqa: E402
import icefinder_v0_shell as SHELL  # noqa: E402
import icefinder_v0_checks as C  # noqa: E402
import icefinder_v0_mocks as MK  # noqa: E402
import icefinder_v0_shapes as SH  # noqa: E402
import icefinder_v0_model as M  # noqa: E402
import derive_base_poses as DER  # noqa: E402

_CACHE = {}


def ctx():
    if not _CACHE:
        full = M.resolve({})
        P = L.plan(M.plan_params(full), raise_on_fail=True, verdicts=False)
        P = json.loads(json.dumps(P, default=float))          # exactly what the job sees (the operator's JSON)
        doc, X = M.load_extras()
        B = M.build_params(full, X)
        _CACHE.update(P=P, X=X, B=B, R=L.REF_RAW, doc=doc, full=full)
    return _CACHE


def close(a, b, tol=1e-6):
    return abs(float(a) - float(b)) <= tol


# 1 ---------------------------------------------------------------------------------------------------------
def test_schema_defaults_equal_plan():
    c = ctx()
    P, X = c["P"], c["X"]
    sch = M.get_model_schema()
    assert sch["model_id"] == "icefinder_v0"
    n = 0
    for comp in sch["components"]:
        for p in comp["params"]:
            if "plan_key" in p:
                got = M.get_path(P, p["plan_key"])
                assert close(got, p["default"], 1e-6), (p["key"], got, p["default"])
                n += 1
            if "plan_param" in p:
                pk = p["plan_param"]
                dv = L.DEFAULTS[pk.split(".")[0]]
                if "." in pk:
                    dv = dv[int(pk.split(".")[1])]
                assert close(dv, p["default"]), (p["key"], dv)
            if "x_key" in p:
                g, k = p["x_key"].split(".")
                assert close(X[g][k], p["default"]), (p["key"], X[g][k])
                n += 1
    assert n >= 20, n
    assert M.plan_params(M.resolve({})) == {}, "defaults must produce no plan override"
    try:
        M.resolve({"mode_slot_w": 4.2})
        raise AssertionError("a derived param was accepted")
    except ValueError:
        pass
    # the plan the job will see matches the params (and a mismatching one is refused)
    M.check_plan_matches(P, c["full"])
    bad = json.loads(json.dumps(P))
    bad["params"]["mode_boss_face_R"] = 39.9
    try:
        M.check_plan_matches(bad, c["full"])
        raise AssertionError("a stale plan was accepted")
    except ValueError:
        pass


# 2 / 3 -------------------------------------------------------------------------------------------------------
def _ops():
    c = ctx()
    return (LID.lid_ops(c["P"], c["X"], c["B"], c["R"]), SHELL.shell_ops(c["P"], c["X"], c["B"], c["R"]))


def test_every_delta_has_probes():
    c = ctx()
    lid, shell = _ops()
    specs = C.probe_specs(c["P"], c["X"], c["B"], c["R"])
    for body, ops in (("lid", lid), ("shell", shell)):
        names = [o["name"] for o in ops]
        assert len(set(names)) == len(names), names
        for o in ops:
            mine = [s for s in specs if s["body"] == body and s["op"] == o["name"]]
            assert mine, "no probe for %s / %s" % (body, o["name"])
            want = "outside" if o["op"] == "cut" else "inside"
            assert any(s["expect"] == want for s in mine), "no %s probe for %s" % (want, o["name"])
        assert all(s["op"] in names for s in specs if s["body"] == body), "probe names a missing op"
    neigh = [s for s in specs if s["why"].startswith("neighbour")]
    assert len(neigh) >= 8, len(neigh)
    assert len(specs) >= 55, len(specs)


def test_probe_expectations_vs_tools():
    """A void probe of a cut lies in that cut's tool and in no LATER join; a material probe of a join lies in that
    join's tool and in no LATER cut; neighbour 'inside' probes lie in no cut tool at all."""
    c = ctx()
    lid, shell = _ops()
    specs = C.probe_specs(c["P"], c["X"], c["B"], c["R"])
    eps = 0.02
    for body, ops in (("lid", lid), ("shell", shell)):
        idx = {o["name"]: i for i, o in enumerate(ops)}
        for s in [s for s in specs if s["body"] == body]:
            i = idx[s["op"]]
            o = ops[i]
            p = s["xyz"]
            later = ops[i + 1:]
            if s["why"].startswith("neighbour"):
                hits = [q["name"] for q in ops if q["op"] == "cut" and q["shape"].member(p, -eps)]
                assert not hits, (s, hits)
                continue
            if s["expect"] == "outside" and o["op"] == "cut":
                assert o["shape"].member(p, eps), ("void probe not inside its cut tool", s)
                assert not any(q["op"] == "join" and q["shape"].member(p, -eps) for q in later), ("refilled", s)
            elif s["expect"] == "inside" and o["op"] == "join":
                assert o["shape"].member(p, eps), ("material probe not inside its join tool", s)
                assert not any(q["op"] == "cut" and q["shape"].member(p, -eps) for q in later), ("re-cut", s)
            elif s["expect"] == "inside" and o["op"] == "cut":
                # material that the cut must leave (skin, crown, flank, ...): outside this and every later cut
                assert not o["shape"].member(p, -eps), ("material probe inside its own cut", s)
                assert not any(q["op"] == "cut" and q["shape"].member(p, -eps) for q in later), ("cut later", s)
            elif s["expect"] == "outside" and o["op"] == "join":
                assert not any(q["op"] == "join" and q["shape"].member(p, -eps) for q in ops), ("air probe inside a join", s)


# 4 -----------------------------------------------------------------------------------------------------------
def _overlap(tool, feat, step=0.1, eps=0.02):
    a, b = tool.bbox(), feat.bbox()
    lo = [max(a[i], b[i]) for i in range(3)]
    hi = [min(a[i + 3], b[i + 3]) for i in range(3)]
    if any(hi[i] <= lo[i] for i in range(3)):
        return None
    zs = [lo[2] + eps, 0.5 * (lo[2] + hi[2]), hi[2] - eps]
    nx = max(2, int((hi[0] - lo[0]) / step) + 1)
    ny = max(2, int((hi[1] - lo[1]) / step) + 1)
    for ix in range(nx):
        x = lo[0] + (hi[0] - lo[0]) * ix / (nx - 1)
        for iy in range(ny):
            y = lo[1] + (hi[1] - lo[1]) * iy / (ny - 1)
            for z in zs:
                q = (x, y, z)
                if tool.member(q, eps) and feat.member(q, eps):
                    return q
    return None


def test_removal_tools_clear_kept_features():
    c = ctx()
    lid, shell = _ops()
    kept = LID.kept_features(c["P"], c["X"], c["R"])
    for o in lid:
        if o["op"] != "cut":
            continue
        for name, feat, exempt in kept:
            if o["name"] in exempt:
                continue
            q = _overlap(o["shape"], feat)
            assert q is None, "Lid cut %r enters kept feature %r at %s" % (o["name"], name, q)
    ks = SHELL.kept_shell_features(c["P"], c["X"], c["R"])
    for o in shell:
        for name, feat, exempt in ks:
            if "cuts" in exempt and o["op"] == "cut":
                continue
            q = _overlap(o["shape"], feat)
            assert q is None, "shell op %r enters %r at %s" % (o["name"], name, q)
    # the lip cut stays inside |s| <= s_half (the lip outside it is kept)
    lc = c["P"]["mode_switch"]["lid_lip_cut"]
    op = [o for o in lid if o["name"] == "widen the Lid lip cut"][0]
    deg = c["P"]["mode_switch"]["deg"]
    x, y = G.rs2xy(deg, 33.1, lc["s_half"] + 0.05)
    assert not op["shape"].member((x, y, -3.5)), "lip cut wider than the plan"


def test_joins_clear_drawer_sweep():
    c = ctx()
    lid, _ = _ops()
    R = c["R"]
    d = R["drawer"]
    body = d["body"]["value"]
    sweep = SH.Union([SH.BoxDT([body["d"][0] - d["overtravel_in"]["value"], body["d"][1] + d["travel_out"]["value"]], body["t"], body["z"]),
                      SH.BoxDT([d["flange"]["value"]["d"][0] - d["overtravel_in"]["value"], d["flange"]["value"]["sweep_to_d"] + 1.0],
                               body["t"], d["flange"]["value"]["z"])])
    for o in lid:
        if o["op"] == "join":
            q = _overlap(o["shape"], sweep, step=0.15)
            assert q is None, "Lid join %r enters the drawer sweep at %s" % (o["name"], q)


# 5 -----------------------------------------------------------------------------------------------------------
def test_step_hashes_and_transforms():
    man = IMP.base_manifest_hashes()
    doc = DER.main(check_only=True)            # raises if base_import.json is stale
    assert doc["all_ok"]
    for fn, row in doc["files"].items():
        path = os.path.join(IMP.BASE_DIR, fn)
        assert IMP.sha256_file(path) == man[fn] == row["sha256"], fn
        st = IMP.read_step(path)
        pts = IMP.assembly_vertices(st, row["pose"])
        lo, hi = IMP.vbox(pts)
        ez = row["evidence"]["expected_z_mm"]
        assert close(lo[2], ez[0], 1e-3) and close(hi[2], ez[1], 1e-3), (fn, lo[2], hi[2], ez)
        assert all(x["ok"] for x in row["evidence"]["landmarks"]), (fn, row["evidence"]["landmarks"])
        # a wrong flip is detected: the opposite flip breaks the Z range for every posed part
        if row["evidence"]["datum_is"]:
            wrong = dict(row["pose"], flipped_about_x=not row["pose"]["flipped_about_x"])
            lo2, hi2 = IMP.vbox(IMP.assembly_vertices(st, wrong))
            assert not (close(lo2[2], ez[0], 1e-2) and close(hi2[2], ez[1], 1e-2)), fn
    # the export manifest volumes used by the build are the base numbers
    X = ctx()["X"]
    m = IMP.load_json(IMP.BASE_MANIFEST)
    assert close(X["base_volumes_mm3"]["shell.step"], m["new"]["shell.step"]["volume_mm3"][0])
    assert close(X["base_volumes_mm3"]["drawer_body.step"], m["new"]["drawer_body.step"]["volume_mm3"][0])


# 6 -----------------------------------------------------------------------------------------------------------
def test_mock_specs():
    c = ctx()
    specs = MK.mock_specs(c["P"], c["X"], c["R"], L)
    names = [s["name"] for s in specs]
    assert len(set(names)) == len(names) and all(n.startswith("MOCK_") for n in names), names
    for need in ("MOCK_DBOARD_PLACEHOLDER", "MOCK_U1_ESP32_S3_MINI1", "MOCK_J1_USBC_GCT_USB4110", "MOCK_SW_MODE_SKHHL",
                 "MOCK_ANT1_GNSS_W3011", "MOCK_PACK_LIPO_1000", "MOCK_NFC_COIL_ANFCA2515", "MOCK_POWER_SWITCH_SS12D00",
                 "MOCK_DRAWER_FILL_PLACEHOLDER", "MOCK_SPRING_STEEL", "MOCK_WIRE_LED_FEED"):
        assert need in names, need
    assert sum(1 for n in names if n.startswith("MOCK_SCREW")) == 3 and sum(1 for n in names if n.startswith("MOCK_INSERT")) == 3
    for s in specs:
        b = s["shape"].bbox()
        assert all(b[i] < b[i + 3] for i in range(3)), (s["name"], b)
        assert s["policy"] in ("gate", "report")
        if s["name"].startswith("MOCK_WIRE"):
            assert s["policy"] == "report" and len(s["shape"].points) >= 3
    zt, zb = c["P"]["z"]["board_top"], c["P"]["z"]["board_bottom"]
    board = [s for s in specs if s["name"] == "MOCK_DBOARD_PLACEHOLDER"][0]["shape"]
    assert close(board.z[0], zb) and close(board.z[1], zt)
    sw = [s for s in specs if s["name"] == "MOCK_SW_MODE_SKHHL"][0]["shape"]
    ms = c["P"]["mode_switch"]
    tip = G.rs2xy(ms["deg"], ms["tip_R"] - 0.1, 0.0)
    assert sw.member((tip[0], tip[1], ms["axis_z"])) and not sw.member((tip[0], tip[1], ms["axis_z"] + 2.0))
    # the deck wires never sit in the drawer sweep band in front of the back plate
    d = c["R"]["drawer"]
    body = d["body"]["value"]
    sweep = SH.BoxDT([body["d"][0] - d["overtravel_in"]["value"], body["d"][1] + d["travel_out"]["value"]], body["t"], [body["z"][0], 5.9])
    for s in specs:
        if s["name"].startswith(("MOCK_WIRE_PACK", "MOCK_WIRE_SWITCH", "MOCK_WIRE_NFC")):
            assert _overlap(s["shape"], sweep, step=0.2) is None, s["name"]


def test_pcb_landmarks_mirror_sensitive():
    c = ctx()
    pr = MK.pcb_landmark_probes(MK.plan_landmarks(c["P"]), c["P"])      # landmarks derived from the plan
    board = SH.PolyPrism(c["P"]["board"]["outline"], [c["P"]["z"]["board_bottom"], c["P"]["z"]["board_top"]])
    holes = [SH.CylZ(s["xy"], c["P"]["params"]["npth_d"] / 2.0, [-10, 10]) for s in c["P"]["supports"]["bosses"]]
    real = SH.Diff(board, holes)

    def mx(p):
        return (-p[0], p[1], p[2])

    def my(p):
        return (p[0], -p[1], p[2])
    for key in ("L3_b3", "L4_notch"):
        assert real.member(pr[key]["inside_board"]) and not real.member(pr[key]["outside_board"]), key
    # under a mirror of the board the same probes must fail (the check cannot pass on a mirrored import)
    for f in (mx, my):
        mirrored_ok = all(real.member(f(pr[k]["inside_board"])) and not real.member(f(pr[k]["outside_board"])) for k in ("L3_b3", "L4_notch"))
        assert not mirrored_ok, f.__name__
    sw = [s for s in MK.mock_specs(c["P"], c["X"], c["R"], L) if s["name"] == "MOCK_SW_MODE_SKHHL"][0]["shape"]
    assert sw.member(pr["L2_mode"]["inside_any"]) and not any(sw.member(q) for q in pr["L2_mode"]["outside_all"])


# 7 -----------------------------------------------------------------------------------------------------------
def test_job_bodies_compile():
    import icefinder_v0_session as S
    import icefinder_v0_operator as OP
    with tempfile.TemporaryDirectory() as td:
        os.environ["ICEFINDER_V0_SESSION_DIR"] = td
        try:
            for argv in (["ensure-doc", "--dry-run"], ["build", "--dry-run"], ["checks", "--dry-run"],
                         ["import-pcb", os.path.join(td, "board.step"), "--dry-run"]):
                assert OP.main(argv) == 0, argv
            assert OP.main(["export", "--dry-run"]) == 2          # disabled: refused loudly, no job written
            jobs = sorted(os.listdir(os.path.join(td, "jobs")))
            payloads = [j for j in jobs if j.endswith(".payload.py")]
            assert len(payloads) == 4, jobs
            assert not any("export" in j for j in jobs), jobs
            for j in jobs:
                with open(os.path.join(td, "jobs", j), encoding="utf-8") as f:
                    txt = f.read()
                compile(txt, j, "exec")
                if j.endswith(".payload.py"):
                    assert txt.count('print("VERIFY:"') == 1, j
                    S.check_payload_text(txt)
                    if not j.split("_", 3)[-1].startswith(("ensure_doc", "find_doc")):
                        assert S.GUARD_REFUSAL_MARK in txt and "ICEFINDER_V0 RELOAD" in txt, j
            for fn in os.listdir(os.path.join(td, "plans")):
                if not fn.startswith("plan_"):      # pcb_<sha>.json = the simulated-PCB specs 
                    continue
                with open(os.path.join(td, "plans", fn), encoding="utf-8") as f:
                    P = json.load(f)
                assert P["ok"] and P["_identity"]["contract_sha256"] == L.contract_sha256()
        finally:
            os.environ.pop("ICEFINDER_V0_SESSION_DIR", None)
    # no output folder was created by the dry runs
    assert not os.path.isdir(os.path.join(FAM, "out", "export")) or all(
        os.path.isfile(os.path.join(FAM, "out", "export", d, "manifest.json")) for d in os.listdir(os.path.join(FAM, "out", "export")))


# 8 -----------------------------------------------------------------------------------------------------------
class _Attr(object):
    def __init__(self, v):
        self.value = v


class _Attrs(object):
    def __init__(self, d):
        self.d = d

    def itemByName(self, g, n):
        v = self.d.get((g, n))
        return _Attr(v) if v is not None else None


class _Root(object):
    def __init__(self, attrs):
        self.attributes = _Attrs(attrs)


class _Design(object):
    def __init__(self, attrs, dtype=1):
        self.rootComponent = _Root(attrs)
        self.designType = dtype


class _Products(object):
    def __init__(self, des):
        self.des = des

    def itemByProductType(self, t):
        return self.des


class _Doc(object):
    def __init__(self, name, des, app):
        self.name, self.products, self.app = name, _Products(des), app
        self.activated = 0
        self.activate_ok = True
        self.isSaved, self.dataFile = False, None       # Fusion's Document.isSaved / dataFile
        des.parentDocument = self

    def activate(self):
        if not self.activate_ok:
            return False                       # Fusion refused: the previous document stays active
        self.activated += 1
        self.app.activeDocument = self
        self.app.activeProduct = self.products.des
        return True


class _Docs(object):
    def __init__(self, docs):
        self.docs = docs

    @property
    def count(self):
        return len(self.docs)

    def item(self, i):
        return self.docs[i]


def _fake_adsk():
    adsk = types.ModuleType("adsk")
    core = types.ModuleType("adsk.core")
    fusion = types.ModuleType("adsk.fusion")

    class Design(object):
        @staticmethod
        def cast(x):
            return x if isinstance(x, _Design) else None
    fusion.Design = Design
    fusion.DesignTypes = types.SimpleNamespace(ParametricDesignType=1)
    adsk.core, adsk.fusion = core, fusion
    return {"adsk": adsk, "adsk.core": core, "adsk.fusion": fusion}


def _run_guard(token, docs_spec, refuse_activation=False, prepare=None):
    import icefinder_v0_session as S
    mods = _fake_adsk()
    saved = {k: sys.modules.get(k) for k in mods}
    sys.modules.update(mods)
    try:
        app = types.SimpleNamespace(activeDocument=None, activeProduct=None)
        app.documents = _Docs([_Doc(n, _Design(a, dt), app) for n, a, dt in docs_spec])
        if refuse_activation:
            user = app.documents.item(0)
            user.activate()                    # the user's document is in front ...
            for i in range(app.documents.count):
                app.documents.item(i).activate_ok = False     # ... and Fusion refuses every activation
        if prepare is not None:
            prepare(app)
        g = {"app": app}
        exec(compile(S.doc_guard_preamble(token), "<guard>", "exec"), g)
        return g, app
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


def test_session_guard_refuses_wrong_token():
    import icefinder_v0_session as S
    tok = "a" * 32
    mark = (S.DRIVER_GROUP, S.DRIVER_MARK)

    def ours(t, design_type=1):
        return ("Untitled", {(S.GROUP, S.ATTR): t, mark: S.GROUP}, design_type)
    foreign = ("Other_document", {("OTHER_GROUP", "owner"): "6f798f4580db4ff7a86e9b8700d0bbb5"}, 1)
    other = ours("b" * 32)
    # 0 the owner attribute alone is NOT ownership: a missing or a mismatched driver mark is refused
    no_mark = ("UserNoMark", {(S.GROUP, S.ATTR): tok}, 1)
    bad_mark = ("UserBadMark", {(S.GROUP, S.ATTR): tok, mark: "SOMEONE_ELSE"}, 1)
    for docs in ([no_mark], [bad_mark], [no_mark, bad_mark]):
        try:
            _g, _app = _run_guard(tok, docs)
            raise AssertionError("guard accepted a document without the matching driver mark")
        except RuntimeError as e:
            assert S.GUARD_REFUSAL_MARK in str(e)
    # 0b a refused activation leaves the user's document active -> refused, never bound
    try:
        _run_guard(tok, [foreign, ours(tok)], refuse_activation=True)
        raise AssertionError("guard continued after a refused activation")
    except RuntimeError as e:
        assert S.GUARD_REFUSAL_MARK in str(e) and "refused to activate" in str(e)
    # 1 wrong token only -> refused, nothing activated
    for docs in ([foreign], [foreign, other]):
        try:
            _run_guard(tok, docs)
            raise AssertionError("guard ran without the owned document")
        except RuntimeError as e:
            assert S.GUARD_REFUSAL_MARK in str(e)
    # 2 two documents with our token -> refused (ambiguous)
    try:
        _run_guard(tok, [ours(tok), ours(tok)])
        raise AssertionError("guard accepted two owned documents")
    except RuntimeError as e:
        assert S.GUARD_REFUSAL_MARK in str(e)
    # 3 a direct-modelling owned document -> refused
    try:
        _run_guard(tok, [ours(tok, 0)])
        raise AssertionError("guard accepted a direct design")
    except RuntimeError as e:
        assert "parametric" in str(e)
    # 3b a document the user SAVED is never scratch, even with our token and the driver mark (unreadable = saved)
    for attr, value in (("isSaved", True), ("dataFile", object()), ("isSaved", None)):
        try:
            _run_guard(tok, [ours(tok)], prepare=lambda app: setattr(app.documents.item(0), attr, value))
            raise AssertionError("guard accepted a saved document (%s=%r)" % (attr, value))
        except RuntimeError as e:
            assert S.GUARD_REFUSAL_MARK in str(e) and "saved" in str(e), e
    # 4 the right one among a foreign document + another -> binds root to OURS, a foreign document is never activated
    g, app = _run_guard(tok, [foreign, other, no_mark, ours(tok)])
    assert g["root"] is app.documents.item(3).products.des.rootComponent
    assert all(app.documents.item(i).activated == 0 for i in range(3))
    # 5 the create-document job writes the mark the guard requires, and the find job requires it too
    import icefinder_v0_operator as OP
    create = OP.body_create_doc(tok, S.DOC_NAME)
    assert "_root.attributes.add(%r, %r, %r)" % (S.DRIVER_GROUP, S.DRIVER_MARK, S.GROUP) in create, create
    find = OP.body_find_doc(tok)
    assert "itemByName(%r, %r)" % (S.DRIVER_GROUP, S.DRIVER_MARK) in find and "_m.value == %r" % S.GROUP in find, find
    assert "_d.isSaved is not False or _d.dataFile is not None" in find, find


def test_session_locks_and_endpoints():
    import icefinder_v0_session as S
    with tempfile.TemporaryDirectory() as td:
        os.environ["ICEFINDER_V0_SESSION_DIR"] = td
        try:
            hf = lambda: {"ok": True, "name": "echoes-driver", "pending": 0}  # noqa: E731
            saved_fp = S.server_fingerprint
            S.server_fingerprint = lambda: "fp-1"
            tok = S.acquire_lock("t", health_fn=hf)
            try:
                S.acquire_lock("t2", health_fn=hf)
                raise AssertionError("lock stolen from a live pid")
            except S.LockHeld:
                pass
            for ep in ("/api/generate", "/api/clear", "/api/export_render", "/api/measure", "/api/documents"):
                try:
                    S._post(ep, {})
                    raise AssertionError("forbidden endpoint %s allowed" % ep)
                except S.SessionError:
                    pass
            try:
                S.check_payload_text("ui.messageBox('x')")
                raise AssertionError("messageBox allowed")
            except S.SessionError:
                pass
            S.record_document("c" * 32, S.DOC_NAME, hf())
            try:
                S.submit(tok, "print(1)", "x", health_fn=hf)
                raise AssertionError("un-guarded mutating payload accepted")
            except S.DocumentGuardError:
                pass
            # restart detection: a new server fingerprint marks the document lost
            assert S.check_restart(hf(), raise_on_restart=False) is False
            S.server_fingerprint = lambda: "fp-2"
            assert S.check_restart(hf(), raise_on_restart=False, fingerprint="fp-2") is True
            assert S.load_state()["doc_token_status"] == "lost"
            S.release_lock(tok)
            assert S.lock_holder() is None
        finally:
            S.server_fingerprint = saved_fp
            os.environ.pop("ICEFINDER_V0_SESSION_DIR", None)


# 9 -----------------------------------------------------------------------------------------------------------
def _stale_family_copy(td, tamper):
    """A copy of the family code + contract in td whose snapshot is tampered by tamper(key, doc) -> doc."""
    import shutil
    fam = os.path.join(td, "icefinder")
    for sub in ("00_contract", "01_components", "02_models", "05_tests"):
        shutil.copytree(os.path.join(FAM, sub), os.path.join(fam, sub),
                        ignore=shutil.ignore_patterns("__pycache__", "fixtures"))
    snap = os.path.join(fam, "00_contract")
    with open(os.path.join(snap, "snapshots", "index.json"), encoding="utf-8") as f:
        idx = json.load(f)
    for key in ("plan", "plan03"):
        path = os.path.join(snap, idx[key]["path"])
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        txt = json.dumps(tamper(key, doc), sort_keys=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(txt)
        import hashlib
        idx[key]["sha256"] = hashlib.sha256(txt.encode("utf-8")).hexdigest()   # a CONSISTENT but stale snapshot
    with open(os.path.join(snap, "snapshots", "index.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(idx, indent=1, sort_keys=True))
    return fam, idx


def test_stale_contract_refused_before_anything_is_touched():
    import icefinder_v0_operator as OP
    stale = "0" * 64
    with open(os.path.join(FAM, "00_contract", "snapshots", "index.json"), encoding="utf-8") as f:
        idx = json.load(f)
    # the shipped snapshots name the current contract
    cur = M.current_contract_sha256()
    assert OP.check_snapshots(idx)["plan"][1] == idx["plan"]["sha256"]
    # a deliberately mismatched digest: both plans are refused
    try:
        OP.check_snapshots(idx, contract_sha=stale)
        raise AssertionError("a plan bound to another contract was accepted")
    except M.ContractMismatch as e:
        assert "layout plan" in str(e) and "CAD plan" in str(e) and "nothing was cleared or built" in str(e), e
    # each identity on its own
    for key in ("plan", "plan03"):
        def tamper(k, doc, key=key):
            if k == key:
                if k == "plan":
                    doc["_identity"]["contract_sha256"] = stale
                else:
                    doc["contract_sha256"] = stale
            return doc
        with tempfile.TemporaryDirectory() as td:
            fam, idx2 = _stale_family_copy(td, tamper)
            try:
                OP.check_snapshots(idx2, fam=fam)
                raise AssertionError("stale %s accepted" % key)
            except M.ContractMismatch as e:
                assert stale[:12] in str(e) and cur[:12] in str(e), e
    # the model refuses a supplied stale plan before creating anything
    try:
        M.check_plan_contract(None, {"contract_sha256": stale})
        raise AssertionError("model accepted a stale CAD plan")
    except M.ContractMismatch:
        pass
    # a contract that does not match its recorded .sha256 is refused too
    with tempfile.TemporaryDirectory() as td:
        shaf = os.path.join(td, "x.sha256")
        with open(shaf, "w", encoding="utf-8") as f:
            f.write(stale + "  mechanical_interface.json\n")
        try:
            M.current_contract_sha256(sha_file=shaf)
            raise AssertionError("contract / recorded sha mismatch accepted")
        except M.ContractMismatch:
            pass
    # the build job loads + checks both plans BEFORE its clear; the verify payload checks before ensure_scratch
    body = OP.body_build_v03("p.json", "a" * 64, "p3.json", "b" * 64, {}, "r.json", "pcb.json", "c" * 64)
    assert body.index("P3 = load_plan03(") < body.index("_tl.deleteAllAfterMarker()"), "plans not checked before the clear"
    assert body.index("P = load_plan(") < body.index("_tl.deleteAllAfterMarker()")
    assert "M.check_plan_contract(P)" in body and "M.check_plan_contract(None, P3_)" in body
    legacy = OP.body_build("p.json", "a" * 64, {}, "r.json")
    assert legacy.index("P = load_plan(") < legacy.index("_tl.deleteAllAfterMarker()")


def test_verify_payload_refuses_stale_snapshot_before_ensure_scratch():
    """Run verify_icefinder.py (as Fusion would) on a family copy with a stale plan: VERIFY pass false, the driver's
    ensure_scratch is never called, nothing is built."""
    import io
    import contextlib
    calls = []

    class Driver(object):
        def ensure_scratch(self, *a, **k):
            calls.append((a, k))
            raise AssertionError("ensure_scratch reached with a stale plan")

    def tamper(k, doc):
        if k == "plan03":
            doc["contract_sha256"] = "1" * 64
        return doc
    saved_mods = dict((k, v) for k, v in sys.modules.items() if k.startswith("icefinder_v0_"))
    saved_path = list(sys.path)
    with tempfile.TemporaryDirectory() as td:
        fam, _idx = _stale_family_copy(td, tamper)
        g = {"__name__": "__echoes_payload__", "ECHOES_FAMILY_DIR": fam, "driver": Driver(), "app": None, "adsk": None,
             "progress": lambda m: None}
        out = io.StringIO()
        try:
            with open(os.path.join(HERE, "verify_icefinder.py"), encoding="utf-8") as f:
                code = f.read()
            with contextlib.redirect_stdout(out):
                exec(compile(code, "verify_icefinder.py", "exec"), g)
        finally:
            for k in [k for k in sys.modules if k.startswith("icefinder_v0_")]:
                sys.modules.pop(k, None)
            sys.modules.update(saved_mods)
            sys.path[:] = saved_path
    lines = [ln for ln in out.getvalue().splitlines() if ln.startswith("VERIFY:")]
    assert len(lines) == 1, out.getvalue()
    v = json.loads(lines[0][len("VERIFY:"):])
    assert v["pass"] is False and "ContractMismatch" in v["errors"][0] and "1111111111" in v["errors"][0], v
    assert calls == [], calls


def test_import_volume_check_is_explicit():
    X = M.load_extras()[1]
    vols = X["base_volumes_mm3"]
    assert sorted(vols) == ["drawer_body.step", "lid.step", "shell.step"], sorted(vols)
    bb = [0, 0, 1.0, 0, 0, 2.0]
    # no reference volume: Z only, volume not checked (None, never an implicit True), and the gate says so
    row = M.import_check("face.step", bb, [1.0, 2.0], 123.0, vols)
    assert row == {"z_ok": True, "volume_ok": None, "check": "z only", "ok": True}, row
    assert M.import_gate("face.step", row) == ("import face.step z only (no reference volume)", True)
    # with a reference: both must hold
    good = M.import_check("lid.step", bb, [1.0, 2.0], vols["lid.step"], vols)
    bad = M.import_check("lid.step", bb, [1.0, 2.0], vols["lid.step"] * 1.01, vols)
    assert good["ok"] and not bad["ok"] and bad["volume_ok"] is False
    assert M.import_gate("lid.step", good) == ("import lid.step z + volume", True)
    assert M.import_gate("lid.step", bad)[1] is False
    assert M.import_gate("lid.step", dict(good, volume_ok=None))[1] is False     # a 'z + volume' row never passes unchecked
    try:
        M.import_gate("lid.step", {"z_ok": True, "volume_ok": True})
        raise AssertionError("an import row without its check kind was accepted")
    except ValueError:
        pass
    import icefinder_v0_operator as OP
    body = OP.body_build_v03("p.json", "a" * 64, "p3.json", "b" * 64, {}, "r.json", "pcb.json", "c" * 64)
    assert "M.import_gate(fn, row)" in body and 'gate("import %s z + volume" % fn' not in body


def test_every_clearance_pair_is_gated():
    lims = [("MOCK_SCREW_M25x10_H1", "IF0 16 Diffuser", 0.3), ("A", "B", 0.1), ("MOCK_SCREW_M25x10_H1", "IF0 01 Holder Shell", 0.0)]
    bodies = {"A": object(), "B": object(), "IF0 16 Diffuser": object(), "IF0 01 Holder Shell": object()}
    pairs, missing = C.clearance_pairs(lims, bodies)        # the screw was removed
    assert [p[0] + "/" + p[2] for p in pairs] == ["A/B"]
    assert [m["missing"] for m in missing] == [["MOCK_SCREW_M25x10_H1"], ["MOCK_SCREW_M25x10_H1"]]
    gates = C.clearance_gates(lims, [{"a": "A", "b": "B", "mm": 0.5}], missing)
    assert len(gates) == len(lims)
    assert [g[1] for g in gates] == [False, True, False], gates
    assert "MOCK_SCREW_M25x10_H1" in gates[0][2] and "not measured" in gates[0][2]
    # a pair with no measurement and no missing entry also fails
    assert C.clearance_gates([("A", "B", 0.1)], [], [])[0][1] is False
    import icefinder_v0_operator as OP
    for body in (OP.body_checks_v03("p.json", "a" * 64, "p3.json", "b" * 64, {}, "r.json"),
                 OP.body_checks("p.json", "a" * 64, {}, "r.json")):
        assert "def pair(" not in body and "C.clearance_gates(" in body


def test_export_is_disabled_loudly():
    import icefinder_v0_operator as OP
    for fn, args in ((OP.body_export, ("p", "s", "o", "r")), (OP.package_export, ("o", {}, "s", {}, {}))):
        try:
            fn(*args)
            raise AssertionError("%s did not refuse" % fn.__name__)
        except OP.ExportUnavailable as e:
            assert "predates contract 0.4" in str(e)
    with open(os.path.join(HERE, "icefinder_v0_operator.py"), encoding="utf-8") as f:
        assert "Buy:" not in f.read()


TESTS = [test_schema_defaults_equal_plan, test_every_delta_has_probes, test_probe_expectations_vs_tools,
         test_removal_tools_clear_kept_features, test_joins_clear_drawer_sweep, test_step_hashes_and_transforms,
         test_mock_specs, test_pcb_landmarks_mirror_sensitive, test_job_bodies_compile, test_session_guard_refuses_wrong_token,
         test_session_locks_and_endpoints, test_stale_contract_refused_before_anything_is_touched,
         test_verify_payload_refuses_stale_snapshot_before_ensure_scratch, test_import_volume_check_is_explicit,
         test_every_clearance_pair_is_gated, test_export_is_disabled_loudly]

if __name__ == "__main__":
    import time
    fails = 0
    for t in TESTS:
        t0 = time.time()
        try:
            t()
            print("PASS %-45s %.1fs" % (t.__name__, time.time() - t0))
        except Exception as e:
            fails += 1
            import traceback
            print("FAIL %-45s %r" % (t.__name__, e))
            traceback.print_exc()
    print("%d/%d PASSED" % (len(TESTS) - fails, len(TESTS)))
    sys.exit(1 if fails else 0)
