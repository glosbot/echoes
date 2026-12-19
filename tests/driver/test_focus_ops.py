"""Offline fake-world tests for focus_ops (no Fusion, no HTTP).

Run:  py -3 -m unittest discover -s tests/driver -t .

The pure half (declaration parsing, request planning, the desired view, the framing) is plain data. The Fusion half
is driven through a small fake world: components / occurrences / bodies with axis-aligned boxes, a
TemporaryBRepManager that intersects and moves boxes, named views, appearances, a perspective viewport camera and
attributes that - like Fusion - do NOT take an empty value. It
proves the CONTRACT (which bodies get which opacity, which components are visible, lazy marker creation, Off on any
document, the stored state read back, nothing deleted) - what only Fusion can answer (that a proxy reads back the
opacity, that baseFeatures hold one body) was verified live on r25.

`FakeWorld` / `install_fake_adsk` are shared by the server tests - one fake, not several.
"""
import json
import math
import os
import sys
import types
import unittest

_OPS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "driver", "ops")
sys.path.insert(0, os.path.abspath(_OPS))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import focus_ops as FO                                          # noqa: E402  (imports with NO adsk present)
from test_document_ops import FakeAttribute, FakeAttributes      # noqa: E402  (one attribute fake)


# --------------------------------------------------------------------------------------------- fake attributes
class FusionLikeAttribute(FakeAttribute):
    """Fusion does not take an empty attribute value: the write is silently dropped."""

    @property
    def value(self):
        return self._value

    @value.setter
    def value(self, v):
        if v == "" and getattr(self, "_value", None) is not None:
            return
        self._value = v


class FusionLikeAttributes(FakeAttributes):
    def add(self, group, name, value):
        if value == "":
            return None                                     # refused, no exception (what Fusion seems to do)
        existing = self.itemByName(group, name)
        if existing is not None:
            existing.value = value
            return existing
        a = FusionLikeAttribute(group, name, value)
        self._items.append(a)
        return a


# --------------------------------------------------------------------------------------------- fake geometry
class Coll(object):
    def __init__(self, items=None):
        self.items = list(items or [])

    @property
    def count(self):
        return len(self.items)

    def item(self, i):
        return self.items[i]


class P(object):
    def __init__(self, x, y, z):
        self.x, self.y, self.z = x, y, z


class BBox(object):
    def __init__(self, box_mm):
        (x0, y0, z0), (x1, y1, z1) = box_mm
        self.minPoint = P(x0 / 10.0, y0 / 10.0, z0 / 10.0)
        self.maxPoint = P(x1 / 10.0, y1 / 10.0, z1 / 10.0)


def _isect(a, b):
    lo = tuple(max(a[0][i], b[0][i]) for i in range(3))
    hi = tuple(min(a[1][i], b[1][i]) for i in range(3))
    return None if any(hi[i] <= lo[i] for i in range(3)) else (lo, hi)


class Tmp(object):
    """A TemporaryBRepManager body: an axis-aligned box in mm (None = empty)."""

    def __init__(self, box):
        self.box = box

    @property
    def faces(self):
        return Coll([0] * (6 if self.box else 0))

    @property
    def lumps(self):
        return Coll([0] * (1 if self.box else 0))


class Body(object):
    def __init__(self, name, box_mm):
        self.name = name
        self.box = box_mm
        self.opacity = 1.0
        self.isLightBulbOn = True
        self.nativeObject = None
        self.isSolid = True
        self.appearance = None

    @property
    def volume(self):
        (x0, y0, z0), (x1, y1, z1) = self.box
        return (x1 - x0) * (y1 - y0) * (z1 - z0) / 1000.0           # cm3

    @property
    def faces(self):
        return Coll([0] * 6)

    @property
    def lumps(self):
        return Coll([0])

    @property
    def boundingBox(self):
        return BBox(self.box)


class Bodies(Coll):
    def add(self, tmp, base_feature=None):
        b = Body("Body%d" % (len(self.items) + 1), tmp.box)
        self.items.append(b)
        if base_feature is not None:
            base_feature.bodies.items.append(b)
        return b


class BaseFeature(object):
    def __init__(self):
        self.name = "Base"
        self.bodies = Coll()
        self.editing = False

    def startEdit(self):
        self.editing = True

    def finishEdit(self):
        self.editing = False


class BaseFeatures(object):
    def __init__(self):
        self.made = []

    def add(self):
        bf = BaseFeature()
        self.made.append(bf)
        return bf


class Comp(object):
    def __init__(self, name, design, bodies=()):
        self.name = name
        self.parentDesign = design
        self.bRepBodies = Bodies(bodies)
        self.features = types.SimpleNamespace(baseFeatures=BaseFeatures())
        self.attributes = FusionLikeAttributes()


class Occ(object):
    def __init__(self, owner, component, children=()):
        self._owner = owner
        self.component = component
        self.isLightBulbOn = True
        self.childOccurrences = Coll(children)

    @property
    def bRepBodies(self):
        return self.component.bRepBodies

    def deleteMe(self):
        self._owner.items.remove(self)


class RootOccs(Coll):
    def __init__(self, design):
        Coll.__init__(self)
        self.design = design

    def addNewComponent(self, matrix):
        occ = Occ(self, Comp("Component%d" % (len(self.items) + 1), self.design))
        self.items.append(occ)
        return occ


class NamedView(object):
    def __init__(self, owner, name, camera):
        self._owner, self.name, self.camera = owner, name, camera

    def deleteMe(self):
        self._owner.items.remove(self)


class NamedViews(Coll):
    def add(self, camera, name):
        v = NamedView(self, name, camera)
        self.items.append(v)
        return v


class ColorProperty(object):
    def __init__(self):
        self.value = None
        self.name = "Color"


class Appearance(object):
    def __init__(self, name):
        self.name = name
        self.appearanceProperties = Coll([ColorProperty()])


class Appearances(Coll):
    def addByCopy(self, base, name):
        a = Appearance(name)
        self.items.append(a)
        return a


FOV = math.radians(30.0)


class Camera(object):
    KEYS = ("eye", "target", "upVector", "viewExtents", "isFitView", "isSmoothTransition", "cameraType",
            "perspectiveAngle")

    def __init__(self, src=None):
        for k in self.KEYS:
            setattr(self, k, getattr(src, k, None))
        if src is None:
            self.eye, self.cameraType, self.perspectiveAngle = P(1.0, 2.0, 3.0), 1, FOV


class Viewport(object):
    def __init__(self):
        self._camera = Camera()
        self.assigned = []
        self.refreshed = 0

    @property
    def camera(self):
        return Camera(self._camera)                                 # Fusion hands out a copy

    @camera.setter
    def camera(self, c):
        self._camera = Camera(c)
        self.assigned.append(Camera(c))

    def refresh(self):
        self.refreshed += 1


class Design(object):
    def __init__(self, doc_name="test_doc", parametric=True):
        self.designType = 1 if parametric else 0
        self.namedViews = NamedViews()
        self.appearances = Appearances()
        self.parentDocument = types.SimpleNamespace(name=doc_name, isSaved=False, dataFile=None)
        self.rootComponent = Comp("root", self)
        self.rootComponent.occurrences = RootOccs(self)

    @property
    def allComponents(self):
        seen = [self.rootComponent]

        def walk(occ):
            if occ.component not in seen:
                seen.append(occ.component)
            for c in occ.childOccurrences.items:
                walk(c)
        for o in self.rootComponent.occurrences.items:
            walk(o)
        return Coll(seen)


class App(object):
    def __init__(self, design):
        self.activeProduct = design
        self.activeViewport = Viewport()
        self.materialLibraries = Coll([types.SimpleNamespace(appearances=Coll([Appearance("Generic opaque")]))])
        self.logged = []

    def log(self, msg):
        self.logged.append(msg)


# --------------------------------------------------------------------------------------------- fake adsk
_CURRENT = {"app": None}


def install_fake_adsk(test, app, extra_core=None):
    core = types.ModuleType("adsk.core")
    fusion = types.ModuleType("adsk.fusion")
    _CURRENT["app"] = app
    core.Application = types.SimpleNamespace(get=lambda: _CURRENT["app"])
    core.Point3D = types.SimpleNamespace(create=lambda x, y, z: P(x, y, z))
    core.Vector3D = types.SimpleNamespace(create=lambda x, y, z: P(x, y, z))
    core.Matrix3D = types.SimpleNamespace(create=lambda: types.SimpleNamespace(translation=None))
    core.Color = types.SimpleNamespace(create=lambda r, g, b, a: (r, g, b, a))
    core.ColorProperty = ColorProperty
    core.CameraTypes = types.SimpleNamespace(OrthographicCameraType=0, PerspectiveCameraType=1,
                                             PerspectiveWithOrthoFacesCameraType=2)
    for k, v in (extra_core or {}).items():
        setattr(core, k, v)

    def obb(center, length_dir, width_dir, length, width, height):
        # the AABB of the oriented box (exact for frame 0 / 90 / 180 / 270), back in mm
        hx = 0.5 * (abs(length_dir.x) * length + abs(width_dir.x) * width)
        hy = 0.5 * (abs(length_dir.y) * length + abs(width_dir.y) * width)
        hz = 0.5 * height
        c = (center.x * 10.0, center.y * 10.0, center.z * 10.0)
        return ((c[0] - hx * 10, c[1] - hy * 10, c[2] - hz * 10), (c[0] + hx * 10, c[1] + hy * 10, c[2] + hz * 10))

    core.OrientedBoundingBox3D = types.SimpleNamespace(create=obb)

    class TBM(object):
        def copy(self, body):
            return Tmp(body.box)

        def createBox(self, box):
            return Tmp(box)

        def booleanOperation(self, target, tool, op):
            assert op == "intersection", op
            target.box = _isect(target.box, tool.box) if target.box and tool.box else None
            return True

        def transform(self, tmp, m):
            t = m.translation
            d = (t.x * 10.0, t.y * 10.0, t.z * 10.0)
            tmp.box = (tuple(tmp.box[0][i] + d[i] for i in range(3)), tuple(tmp.box[1][i] + d[i] for i in range(3)))
            return True

    fusion.TemporaryBRepManager = types.SimpleNamespace(get=lambda: TBM())
    fusion.BooleanTypes = types.SimpleNamespace(IntersectionBooleanType="intersection")
    fusion.DesignTypes = types.SimpleNamespace(DirectDesignType=0, ParametricDesignType=1)
    fusion.Design = types.SimpleNamespace(cast=lambda o: o if isinstance(o, Design) else None)
    pkg = types.ModuleType("adsk")
    pkg.core, pkg.fusion = core, fusion
    names = ("adsk", "adsk.core", "adsk.fusion")
    saved = dict((n, sys.modules.get(n)) for n in names)

    def restore():
        for n in names:
            if saved[n] is None:
                sys.modules.pop(n, None)
            else:
                sys.modules[n] = saved[n]

    test.addCleanup(restore)
    sys.modules.update({"adsk": pkg, "adsk.core": core, "adsk.fusion": fusion})
    return pkg


# --------------------------------------------------------------------------------------------- the world
def cam(target=(0, 0, 0)):
    return {"eye": [target[0], target[1], target[2] + 50.0], "target": list(target), "up": [0.0, 1.0, 0.0],
            "extent_mm": 20.0}


def box(u, v, z):
    return {"frame_deg": 0.0, "u": list(u), "v": list(v), "z": list(z)}


AREAS = [
    {"name": "lid_corner", "index": 1, "title": "Lid corner", "bodies": [], "solid": ["Lid"],
     "regions": [{"body": "Lid", "box": box((0, 5), (0, 5), (0, 2)), "label": "corner (on the solid Lid)"},
                 {"body": "Shell", "box": box((20, 25), (0, 5), (0, 5)), "label": "shell bit"}],
     "context": ["Drawer"], "camera": cam((2, 2, 1))},
    {"name": "bolt", "index": 2, "title": "Bolt", "bodies": ["Bolt"],          # the older key for whole bodies
     "regions": [{"body": "Shell", "box": box((18, 26), (6, 12), (0, 5)), "label": "guide"}],
     "context": [], "camera": cam((21, 9, 2))},
]
OVERLAY = {"name": "study", "title": "Study (mock)", "component": "98 Study", "hide_bodies": ["PCB mock"],
           "ghost_bodies": ["Shell"]}


class FakeWorld(object):
    """A standing build: root > 'Artifact' (Lid, Shell, Drawer, Bolt, PCB mock in a child occurrence), a stray root
    occurrence 'print pose' holding a SECOND 'Lid' (outside the scope) and an overlay component '98 Study'."""

    def __init__(self, declare=True, overlay=True, scope=("Artifact",), parametric=True, areas=None):
        self.design = Design(parametric=parametric)
        self.root = self.design.rootComponent
        self.app = App(self.design)
        d = self.design
        self.bodies = {
            "Lid": Body("Lid", ((0, 0, 0), (30, 30, 2))),
            "Shell": Body("Shell", ((-5, -5, 0), (35, 35, 6))),
            "Drawer": Body("Drawer", ((5, 5, 2), (15, 15, 5))),
            "Bolt": Body("Bolt", ((20, 8, 0), (22, 10, 5))),
            "PCB mock": Body("PCB mock", ((8, 8, 3), (12, 12, 4))),
        }
        sub = Occ(None, Comp("Electronics", d, [self.bodies["PCB mock"]]))
        art = Comp("Artifact", d, [self.bodies[n] for n in ("Lid", "Shell", "Drawer", "Bolt")])
        occs = self.root.occurrences
        occs.items.append(Occ(occs, art, children=[sub]))
        self.stray = Body("Lid", ((100, 0, 0), (130, 30, 2)))
        occs.items.append(Occ(occs, Comp("print pose", d, [self.stray])))
        if overlay:
            self.study = Occ(occs, Comp("98 Study", d, [Body("STUDY_board", ((8, 8, 3), (12, 12, 4)))]))
            occs.items.append(self.study)
        if declare:
            FO.write_declaration(self.root, areas or AREAS, "", [OVERLAY] if overlay else [], list(scope))

    def focus_comps(self):
        return [o.component.name for o in self.root.occurrences.items if o.component.name.startswith("99 Focus ")]

    def focus_comp(self, prefix):
        return [o for o in self.root.occurrences.items if o.component.name.startswith(prefix)][0]

    def visible_focus(self):
        return [o.component.name for o in self.root.occurrences.items
                if o.component.name.startswith("99 Focus ") and o.isLightBulbOn]

    def opacities(self):
        return dict((n, b.opacity) for n, b in self.bodies.items())

    def stored(self, name):
        a = self.root.attributes.itemByName(FO.GROUP, name)
        return None if a is None else a.value


# --------------------------------------------------------------------------------------------- pure tests
class PureTests(unittest.TestCase):
    def test_imports_without_adsk(self):
        self.assertNotIn("adsk", sys.modules.get("focus_ops").__dict__)

    def decl(self, active="", overlays=(OVERLAY,), ghost=None):
        enc = FO.encode_declaration(AREAS, active, list(overlays), ["Artifact"], ghost)
        return FO.parse_declaration(enc[FO.ATTR_AREAS], enc[FO.ATTR_ACTIVE], enc[FO.ATTR_OVERLAYS],
                                    enc[FO.ATTR_SCOPE], enc[FO.ATTR_GHOST])

    def test_round_trip_never_stores_an_empty_value(self):
        enc = FO.encode_declaration(AREAS, "", [OVERLAY], ["Artifact"])
        self.assertEqual(sorted(enc), sorted([FO.ATTR_AREAS, FO.ATTR_ACTIVE, FO.ATTR_OVERLAYS, FO.ATTR_SCOPE,
                                              FO.ATTR_GHOST]))
        self.assertTrue(all(isinstance(v, str) and v for v in enc.values()), enc)
        self.assertEqual(enc[FO.ATTR_ACTIVE], "off")
        d = self.decl("bolt", ghost=0.3)
        self.assertEqual([a["name"] for a in d["areas"]], ["lid_corner", "bolt"])
        self.assertEqual((d["active"], d["ghost"]), ("bolt", 0.3))
        self.assertEqual(self.decl("")["active"], "")
        json.dumps(d)

    def test_no_attribute_is_no_areas(self):
        self.assertIsNone(FO.parse_declaration(None))

    def test_bad_declarations_fail_loudly(self):
        with self.assertRaises(FO.FocusError):
            FO.parse_declaration("{not json")
        six = [dict(AREAS[0], name="a%d" % i, index=i + 1) for i in range(6)]
        for bad in (six, [dict(AREAS[0], name="off")], [AREAS[0], dict(AREAS[1], name="lid_corner")],
                    [dict(AREAS[0], solid=["Drawer"])], [dict(AREAS[0], solid="Lid")]):
            with self.assertRaises(FO.FocusError):
                FO.validate_areas(bad)
        with self.assertRaises(FO.FocusError):
            FO.validate_overlays([dict(OVERLAY, component="99 Focus 1 - x")])
        with self.assertRaises(FO.FocusError):
            FO.encode_declaration(AREAS, "nope")
        self.assertTrue(issubclass(FO.FocusError, ValueError))

    def test_stale_active_and_bad_ghost_read_with_warnings(self):
        enc = FO.encode_declaration(AREAS)
        d = FO.parse_declaration(enc[FO.ATTR_AREAS], "gone", None, None, "9")
        self.assertEqual((d["active"], d["ghost"]), ("", FO.GHOST))
        self.assertEqual(len(d["warnings"]), 2)

    def test_ghost_range(self):
        for g in (0, 0.15, 0.6):
            self.assertEqual(FO.check_ghost(g), g)
        for g in (-0.1, 0.61, True, "0.3", None):
            with self.assertRaises(FO.FocusError):
                FO.check_ghost(g)
        self.assertEqual(FO.context_for(0.15), 0.45)
        self.assertEqual(FO.context_for(0.6), 0.6)

    def test_envelope_is_optional(self):
        env = {"x": (-1, 1), "y": (-1, 1), "z": (-1, 1)}
        self.assertTrue(FO.validate_areas(AREAS))
        with self.assertRaises(FO.FocusError):
            FO.validate_areas(AREAS, env)

    def test_plan_switch(self):
        d = self.decl()
        self.assertEqual(FO.plan_switch(d, "", {"study": True}, area="bolt"), ("bolt", {"study": True}))
        self.assertEqual(FO.plan_switch(d, "bolt", {}, area="off"), ("", {"study": False}))
        self.assertEqual(FO.plan_switch(d, "bolt", {"study": True}, ghost=0.3), ("bolt", {"study": True}))
        self.assertEqual(FO.plan_switch(d, "bolt", {"study": True}, overlay="study", on=False,
                                        present={"study": True}), ("bolt", {"study": False}))
        for kw in ({}, {"area": "nope"}, {"overlay": "nope", "on": True}, {"overlay": "study", "on": "yes"}):
            with self.assertRaises(FO.FocusError):
                FO.plan_switch(d, "", {}, **kw)
        with self.assertRaises(FO.FocusError):
            FO.plan_switch(d, "", {}, overlay="study", on=True, present={"study": False})

    def test_desired_state(self):
        d = {"areas": AREAS, "overlays": [OVERLAY]}
        names = ["Lid", "Shell", "Drawer", "Bolt", "PCB mock"]
        s = FO.desired_state(d, "bolt", {"study": True}, names)
        self.assertEqual(s["opacity"], {"Lid": 0.15, "Shell": 0.15, "Drawer": 0.15, "Bolt": 1.0, "PCB mock": 0.15})
        self.assertEqual(s["focus_visible"], "99 Focus 2 - Bolt")
        self.assertEqual((s["hide"], s["show"]), (["PCB mock"], []))
        s = FO.desired_state(d, "lid_corner", {}, names, 0.3, FO.context_for(0.3))
        self.assertEqual(s["opacity"], {"Lid": 1.0, "Shell": 0.3, "Drawer": 0.45, "Bolt": 0.3, "PCB mock": 0.3})
        self.assertEqual((s["hide"], s["show"]), ([], ["PCB mock"]))
        s = FO.desired_state(d, "", {"study": True}, names)                 # overlay ghosting only in the normal view
        self.assertEqual(s["opacity"], {"Lid": 1.0, "Shell": 0.15, "Drawer": 1.0, "Bolt": 1.0, "PCB mock": 1.0})
        self.assertIsNone(s["focus_visible"])
        s = FO.desired_state(d, "", {}, names)
        self.assertEqual(set(s["opacity"].values()), {1.0})

    def test_the_camera_frames_the_markers(self):
        v = FO.area_view(AREAS[0])                    # regions span x 0..25, y 0..5, z 0..5
        self.assertEqual(v["target"], (12.5, 2.5, 2.5))
        diag = math.sqrt(25 ** 2 + 5 ** 2 + 5 ** 2)
        self.assertAlmostEqual(v["frame_mm"], FO.FRAME_FACTOR * diag)
        self.assertEqual(v["dir"], (0.0, 0.0, 1.0))
        eye = FO.framed_eye(v, FOV)
        self.assertAlmostEqual(eye[2] - v["target"][2], 0.5 * v["frame_mm"] / math.tan(0.5 * FOV))
        self.assertEqual(FO.framed_eye(v, None)[2], v["target"][2] + 50.0)   # orthographic: the stored distance
        tiny = dict(AREAS[1], regions=[{"body": "Shell", "box": box((0, 1), (0, 1), (0, 1)), "label": "x"}])
        self.assertEqual(FO.area_view(tiny)["frame_mm"], FO.FRAME_RANGE_MM[0])

    def test_fingerprint_follows_the_definition(self):
        a = AREAS[0]
        b = dict(a, regions=[dict(a["regions"][0], box=box((0, 6), (0, 5), (0, 2))), a["regions"][1]])
        self.assertNotEqual(FO.area_fingerprint(a), FO.area_fingerprint(b))
        self.assertEqual(FO.area_fingerprint(a), FO.area_fingerprint(json.loads(json.dumps(a))))


# --------------------------------------------------------------------------------------------- Fusion-side tests
class WorldCase(unittest.TestCase):
    def world(self, **kw):
        w = FakeWorld(**kw)
        install_fake_adsk(self, w.app)
        return w


class AttributeTests(WorldCase):
    def test_fusion_refuses_an_empty_value_and_set_attr_reads_back(self):
        w = self.world()
        self.assertEqual(w.stored(FO.ATTR_ACTIVE), "off")
        with self.assertRaises(FO.FocusError):
            FO.set_attr(w.root, FO.ATTR_ACTIVE, "")

        class Deaf(FusionLikeAttributes):                       # a document that drops every write
            def add(self, group, name, value):
                return None
        w.root.attributes = Deaf()
        with self.assertRaises(RuntimeError):
            FO.set_attr(w.root, FO.ATTR_ACTIVE, "bolt")

    def test_off_after_an_area_is_stored_and_read_back(self):
        # regression: an Off answered active "" while the document kept "door"
        w = self.world()
        FO.switch(w.root, area="bolt")
        self.assertEqual(w.stored(FO.ATTR_ACTIVE), "bolt")
        res = FO.run_request(w.app, {"action": "set", "area": "off"})
        self.assertTrue(res["ok"], res.get("errors"))
        self.assertEqual(w.stored(FO.ATTR_ACTIVE), "off")
        self.assertEqual(FO.read_declaration(w.root)["active"], "")
        self.assertEqual(res["active"], "")


class GateTests(WorldCase):
    def test_a_document_without_areas_lists_nothing_but_off_works(self):
        w = self.world(declare=False)
        st = FO.run_request(w.app, {"action": "get"})
        self.assertTrue(st["ok"], st)
        self.assertEqual((st["areas"], st["active"], st["overlays"]), ([], "", []))
        self.assertEqual(st["note"], FO.NO_AREAS_NOTE)
        self.assertIn("test_doc", st["document"])
        for body in ({"area": "bolt"}, {"overlay": "study", "on": True}):
            res = FO.run_request(w.app, dict(body, action="set"))
            self.assertFalse(res["ok"])
            self.assertIn("declares no focus areas", res["error"])
        res = FO.run_request(w.app, {"action": "set", "ghost": 0.3})
        self.assertTrue(res["ok"])
        self.assertIn("nothing to ghost", res["note"])
        self.assertEqual(w.focus_comps(), [])
        self.assertIsNone(w.root.attributes.itemByName(FO.GROUP, FO.ATTR_GHOST))   # no attribute written there
        self.assertEqual(w.app.activeViewport.assigned, [])

    def test_off_resets_any_document(self):
        w = self.world(declare=False)
        for b in list(w.bodies.values()) + [w.stray]:
            b.opacity = 0.2
        stale = Occ(w.root.occurrences, Comp("99 Focus 3 - Old", w.design))
        w.root.occurrences.items.append(stale)
        res = FO.run_request(w.app, {"action": "set", "area": "off"})
        self.assertTrue(res["ok"], res.get("errors"))
        self.assertEqual(set(w.opacities().values()), {1.0})
        self.assertEqual(w.stray.opacity, 1.0)                                     # every component
        self.assertFalse(stale.isLightBulbOn)
        self.assertIn(stale, w.root.occurrences.items)                             # hidden, never deleted
        self.assertTrue(w.study.isLightBulbOn)                                     # overlays untouched
        self.assertIsNone(w.root.attributes.itemByName(FO.GROUP, FO.ATTR_ACTIVE))
        self.assertEqual(w.app.activeViewport.assigned, [])                        # Off never moves the camera

    def test_off_survives_an_unreadable_declaration(self):
        w = self.world()
        w.root.attributes.itemByName(FO.GROUP, FO.ATTR_AREAS).value = "{broken"
        w.bodies["Lid"].opacity = 0.15
        res = FO.run_request(w.app, {"action": "set", "area": "off"})
        self.assertTrue(res["ok"], res)
        self.assertTrue([x for x in res["warnings"] if "unreadable" in x])
        self.assertEqual(w.bodies["Lid"].opacity, 1.0)
        self.assertFalse(FO.run_request(w.app, {"action": "set", "area": "bolt"})["ok"])

    def test_unknown_area_changes_nothing(self):
        w = self.world()
        res = FO.run_request(w.app, {"action": "set", "area": "nope"})
        self.assertFalse(res["ok"])
        self.assertIn("unknown focus area", res["error"])
        self.assertEqual(w.focus_comps(), [])
        self.assertEqual(set(w.opacities().values()), {1.0})

    def test_no_active_design(self):
        w = self.world()
        w.app.activeProduct = None
        self.assertFalse(FO.run_request(w.app, {"action": "get"})["ok"])

    def test_get_lists_areas_overlays_and_ghost(self):
        w = self.world()
        st = FO.run_request(w.app, {"action": "get"})
        self.assertTrue(st["ok"], st)
        self.assertEqual(st["document"], "test_doc")
        self.assertEqual([(a["name"], a["generated"]) for a in st["areas"]], [("lid_corner", False), ("bolt", False)])
        self.assertEqual(st["overlays"], [{"name": "study", "title": "Study (mock)", "present": True, "on": True}])
        self.assertEqual((st["active"], st["ghost"]), ("", FO.GHOST))
        json.dumps(st)


class SwitchTests(WorldCase):
    def test_lazy_markers_solid_host_nudge_and_framed_camera(self):
        w = self.world()
        res = FO.run_request(w.app, {"action": "set", "area": "lid_corner"})
        self.assertTrue(res["ok"], res.get("errors"))
        self.assertEqual(res["active"], "lid_corner")
        self.assertEqual(w.focus_comps(), ["99 Focus 1 - Lid corner"])          # bolt is data only
        self.assertEqual([(a["name"], a["generated"]) for a in res["areas"]], [("lid_corner", True), ("bolt", False)])
        comp = w.focus_comp("99 Focus 1").component
        markers = dict((b.name, b) for b in comp.bRepBodies.items)
        self.assertEqual(sorted(markers), ["FOCUS_lid_corner_1", "FOCUS_lid_corner_2"])
        for b in markers.values():
            self.assertEqual(b.appearance.name, FO.FOCUS_APPEARANCE)
            self.assertEqual(b.opacity, 1.0)
        # the Lid is SOLID: its marker moved NUDGE_MM toward the camera (+Z here); the Shell's marker did not
        self.assertAlmostEqual(markers["FOCUS_lid_corner_1"].box[0][2], FO.NUDGE_MM)
        self.assertEqual(markers["FOCUS_lid_corner_2"].box[0][2], 0)
        self.assertEqual(w.opacities(), {"Lid": 1.0, "Shell": 0.15, "Drawer": 0.45, "Bolt": 0.15, "PCB mock": 0.15})
        self.assertEqual(w.stray.opacity, 1.0)                                    # outside the scope: untouched
        self.assertEqual(w.stored(FO.ATTR_ACTIVE), "lid_corner")
        self.assertEqual(comp.attributes.itemByName(FO.GROUP, FO.AREA_HASH_ATTR).value,
                         FO.area_fingerprint(AREAS[0]))
        self.assertEqual([v.name for v in w.design.namedViews.items], ["99 Focus 1 - Lid corner"])
        # the viewport moved, framed on the markers (30 deg perspective)
        self.assertEqual(len(w.app.activeViewport.assigned), 1)
        c = w.app.activeViewport.assigned[0]
        v = FO.area_view(AREAS[0])
        self.assertAlmostEqual(c.eye.z * 10.0 - v["target"][2], 0.5 * v["frame_mm"] / math.tan(0.5 * FOV), places=6)
        self.assertAlmostEqual(c.target.x * 10.0, v["target"][0])
        self.assertTrue(w.study.isLightBulbOn)                                    # the overlay keeps its state
        self.assertFalse(w.bodies["PCB mock"].isLightBulbOn)
        self.assertEqual(res["errors"], [])

    def test_switching_back_reuses_and_off_restores(self):
        w = self.world()
        FO.switch(w.root, area="lid_corner")
        rep = FO.switch(w.root, area="bolt")
        self.assertTrue(rep["ok"], rep["errors"])
        self.assertEqual(w.visible_focus(), ["99 Focus 2 - Bolt"])
        self.assertEqual(w.opacities()["Bolt"], 1.0)
        rep = FO.switch(w.root, area="lid_corner")
        self.assertTrue(rep["ok"], rep["errors"])
        self.assertTrue(rep["built"][0]["reused"])
        self.assertEqual(len(w.app.activeViewport.assigned), 3)                    # every area switch moves it
        rep = FO.switch(w.root, area="off")
        self.assertTrue(rep["ok"], rep["errors"])
        self.assertEqual(len(w.app.activeViewport.assigned), 3)                    # Off does not
        self.assertEqual(w.visible_focus(), [])
        self.assertEqual(w.opacities()["Lid"], 1.0)
        self.assertEqual(w.opacities()["Shell"], 0.15)                            # the study overlay is still on
        self.assertEqual(w.stored(FO.ATTR_ACTIVE), "off")
        self.assertEqual(len(w.focus_comps()), 2)                                 # kept, hidden

    def test_ghost_slider(self):
        w = self.world()
        res = FO.run_request(w.app, {"action": "set", "area": "bolt", "ghost": 0.3})
        self.assertTrue(res["ok"], res.get("errors"))
        self.assertEqual((res["ghost"], w.stored(FO.ATTR_GHOST)), (0.3, "0.3000"))
        self.assertEqual(w.opacities()["Lid"], 0.3)
        n = len(w.app.activeViewport.assigned)
        comp = w.focus_comp("99 Focus 2")
        res = FO.run_request(w.app, {"action": "set", "ghost": 0.6})            # re-ghost: no rebuild, no camera
        self.assertTrue(res["ok"], res.get("errors"))
        self.assertTrue(res["built"][0]["reused"])
        self.assertIs(w.focus_comp("99 Focus 2"), comp)
        self.assertEqual(len(w.app.activeViewport.assigned), n)
        self.assertEqual((w.opacities()["Lid"], res["ghost"], res["active"]), (0.6, 0.6, "bolt"))
        res = FO.run_request(w.app, {"action": "set", "area": "lid_corner"})     # the stored ghost is kept
        self.assertEqual((w.opacities()["Bolt"], w.opacities()["Drawer"]), (0.6, 0.6))   # context = max(0.45, g)
        FO.switch(w.root, area="off")
        res = FO.run_request(w.app, {"action": "set", "ghost": 0.2})            # Off: stored for the next area only
        self.assertTrue(res["ok"])
        self.assertEqual(w.stored(FO.ATTR_GHOST), "0.2000")
        # the view did not change: the normal view, the study overlay's front stack at the ghost of that view (0.6)
        self.assertEqual(w.opacities(), {"Lid": 1.0, "Shell": 0.6, "Drawer": 1.0, "Bolt": 1.0, "PCB mock": 1.0})
        self.assertFalse(FO.run_request(w.app, {"action": "set", "ghost": 0.9})["ok"])

    def test_overlay_off_and_on_without_moving_the_camera(self):
        w = self.world()
        rep = FO.switch(w.root, overlay="study", on=False)
        self.assertTrue(rep["ok"], rep["errors"])
        self.assertFalse(w.study.isLightBulbOn)
        self.assertTrue(w.bodies["PCB mock"].isLightBulbOn)
        self.assertEqual(set(w.opacities().values()), {1.0})
        self.assertEqual(len(w.study.component.bRepBodies.items), 1)               # hidden, never deleted
        rep = FO.switch(w.root, overlay="study", on=True)
        self.assertTrue(rep["ok"], rep["errors"])
        self.assertTrue(w.study.isLightBulbOn)
        self.assertFalse(w.bodies["PCB mock"].isLightBulbOn)
        self.assertEqual(w.opacities()["Shell"], 0.15)
        FO.switch(w.root, area="bolt")
        n = len(w.app.activeViewport.assigned)
        FO.switch(w.root, overlay="study", on=False)
        self.assertEqual(len(w.app.activeViewport.assigned), n)
        self.assertEqual(w.visible_focus(), ["99 Focus 2 - Bolt"])
        self.assertEqual(w.stored(FO.ATTR_ACTIVE), "bolt")                         # an overlay never switches focus

    def test_an_absent_overlay_cannot_be_switched_on(self):
        w = self.world()
        w.study.deleteMe()
        st = FO.state(w.root)
        self.assertEqual(st["overlays"][0]["present"], False)
        with self.assertRaises(FO.FocusError):
            FO.switch(w.root, overlay="study", on=True)

    def test_real_bodies_are_never_changed(self):
        w = self.world()
        before = FO.body_rows(FO.real_bodies(w.root, FO.read_declaration(w.root)))
        for a in ("lid_corner", "bolt", "off", "bolt"):
            self.assertTrue(FO.switch(w.root, area=a)["ok"])
        self.assertEqual(FO.body_rows(FO.real_bodies(w.root, FO.read_declaration(w.root))), before)
        self.assertEqual(len(w.root.occurrences.items), 3 + 2)

    def test_force_stale_markers_and_a_changed_definition_rebuild(self):
        w = self.world()
        FO.switch(w.root, area="lid_corner")
        old = w.focus_comp("99 Focus 1")
        rep = FO.switch(w.root, area="lid_corner", force=["lid_corner"])
        self.assertFalse(rep["built"][0]["reused"])
        self.assertNotIn(old, w.root.occurrences.items)
        new = w.focus_comp("99 Focus 1")
        new.component.bRepBodies.items.pop()                                   # a stale marker set -> rebuilt
        self.assertFalse(FO.switch(w.root, area="lid_corner")["built"][0]["reused"])
        # the same names, a new definition (bigger box) -> the fingerprint differs -> rebuilt
        bigger = [dict(AREAS[0], regions=[dict(AREAS[0]["regions"][0], box=box((0, 8), (0, 8), (0, 2))),
                                          AREAS[0]["regions"][1]]), AREAS[1]]
        FO.write_declaration(w.root, bigger, "lid_corner", [OVERLAY], ["Artifact"])
        rep = FO.switch(w.root, area="lid_corner")
        self.assertFalse(rep["built"][0]["reused"])
        self.assertEqual(len(w.focus_comps()), 1)

    def test_markers_too_small_to_read_fail_the_check(self):
        w = self.world(declare=False)
        tiny = [dict(AREAS[1], regions=[{"body": "Shell", "box": box((20, 22), (8, 10), (0, 2)), "label": "x"}])]
        FO.write_declaration(w.root, tiny, "", [OVERLAY], ["Artifact"])
        rep = FO.switch(w.root, area="bolt")
        self.assertFalse(rep["ok"])
        self.assertTrue([e for e in rep["errors"] if "too small to read" in e], rep["errors"])

    def test_a_box_that_misses_its_body_fails_loudly(self):
        w = self.world(declare=False)
        bad = [dict(AREAS[0], regions=[{"body": "Lid", "box": box((50, 60), (0, 5), (0, 2)), "label": "miss"}])]
        FO.write_declaration(w.root, bad, "", [OVERLAY], ["Artifact"])
        with self.assertRaises(RuntimeError):
            FO.switch(w.root, area="lid_corner")
        self.assertEqual(w.focus_comps(), [])                                   # nothing half-built
        self.assertEqual(set(w.opacities().values()), {1.0})

    def test_the_scope_must_stand(self):
        w = self.world(scope=("Missing_Artifact",))
        with self.assertRaises(FO.FocusError):
            FO.switch(w.root, area="bolt")

    def test_without_a_scope_a_duplicate_referenced_name_is_refused(self):
        w = self.world(scope=())                       # the stray 'print pose' Lid now collides with the real Lid
        with self.assertRaises(FO.FocusError):
            FO.switch(w.root, area="lid_corner")
        self.assertTrue(FO.switch(w.root, area="bolt")["ok"])                     # bolt does not need 'Lid'

    def test_direct_design_adds_bodies_without_base_features(self):
        w = self.world(parametric=False)
        self.assertTrue(FO.switch(w.root, area="bolt")["ok"])
        comp = w.focus_comp("99 Focus 2").component
        self.assertEqual(comp.features.baseFeatures.made, [])
        self.assertEqual([b.name for b in comp.bRepBodies.items], ["FOCUS_bolt_1"])

    def test_detect_active(self):
        w = self.world()
        self.assertEqual(FO.detect_active(w.root, FO.read_declaration(w.root)), "")
        FO.switch(w.root, area="bolt")
        self.assertEqual(FO.detect_active(w.root, FO.read_declaration(w.root)), "bolt")

    def test_the_view_check_catches_a_tampered_view(self):
        w = self.world()
        FO.switch(w.root, area="bolt")
        w.bodies["Lid"].opacity = 1.0
        errs, _met = FO.verify_view(w.root, FO.read_declaration(w.root), "bolt", {"study": True}, None, 0.15, 0.45)
        self.assertTrue([e for e in errs if "opacity" in e])


if __name__ == "__main__":
    unittest.main()
