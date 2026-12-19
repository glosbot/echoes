"""Offline tests for the IceFinder_v0 component-focus list (01_components/icefinder_v0_focus.py).

Run:  python -B -X utf8 -m pytest test_icefinder_v0_focus.py -q      (or python -m unittest)

The names are checked against the LAST build / checks results the operator wrote
(<family>/out/session/results/, override with ICEFINDER_V0_SESSION_DIR):
  * plain body names: every string of the newest build_*.json + checks_*.json, plus the body names of the imported
    files the build lists (00_contract/base_import.json body_name - the model names each imported body that way);
  * "<board>:<ref>": the board must be a key of the build's "pcb" metrics AND the ref a spec of that board in the
    newest plans/pcbplaced_*.json whose per-board spec count equals the build's body count (the build result does not
    list every PCB part, the spec file it consumed does).
The same set is then fed to `resolve` - the exact call the build / checks jobs make in Fusion.
"""
import glob
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FAM = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(FAM, "01_components"))
sys.path.insert(0, os.path.join(os.path.abspath(os.path.join(FAM, "..", "..")), "lib", "00_ops"))

import icefinder_v0_focus as F                                 # noqa: E402
import focus_ops as FO                                         # noqa: E402

_FAMILY = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_LIVE = os.environ.get("ICEFINDER_V0_SESSION_DIR") or os.path.join(_FAMILY, "out", "session")
# live results of the last operator build/checks when present; else the recorded results shipped in fixtures/session
SESSION = _LIVE if glob.glob(os.path.join(_LIVE, "results", "build_2*.json")) else os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "fixtures", "session")
PLAN_DIRS = [os.path.join(SESSION, "plans"), os.path.join(_FAMILY, "00_contract", "snapshots")]
COMPONENT_LIST = ["shell", "lid", "drawer", "face", "mask_plate", "diffuser", "brain_board", "light_board",
              "board_connectors", "standoffs_screws", "lid_screws", "battery", "nfc_coil", "gnss_antenna",
              "wifi_antenna", "coax_cables", "mode_switch", "slide_switch", "usb_c", "microphone", "esp32", "charger",
              "gnss_receiver", "imu", "compass", "bulk_caps", "nfc_chip"]
GROUPS = ["Printed parts", "Boards", "Hardware", "Battery and NFC", "Antennas and cables", "Controls and connectors",
          "Key chips"]


def _newest(pattern):
    hits = sorted(glob.glob(os.path.join(SESSION, pattern)), key=os.path.getmtime)
    if not hits:
        raise unittest.SkipTest("no %s under %s" % (pattern, SESSION))
    return hits[-1]


def _strings(o, out):
    if isinstance(o, str):
        out.add(o)
    elif isinstance(o, dict):
        for k, v in o.items():
            out.add(k)
            _strings(v, out)
    elif isinstance(o, list):
        for v in o:
            _strings(v, out)
    return out


def last_build_names():
    """-> (names, evidence): the body keys of the last build as described in the module docstring."""
    bpath, cpath = _newest(os.path.join("results", "build_2*.json")), _newest(os.path.join("results", "checks_2*.json"))
    with open(bpath, encoding="utf-8") as f:
        build = json.load(f)
    with open(cpath, encoding="utf-8") as f:
        checks = json.load(f)
    names = set(s for s in _strings(build, set()) | _strings(checks, set()) if ":" not in s)
    with open(os.path.join(FAM, "00_contract", "base_import.json"), encoding="utf-8") as f:
        imp = json.load(f)
    names.update(imp["files"][fn]["body_name"] for fn in build["imports"])
    want = dict((b, m["bodies"]) for b, m in build["pcb"].items())
    plan = None
    for p in sorted([q for d in PLAN_DIRS for q in glob.glob(os.path.join(d, "pcbplaced_*.json"))], key=os.path.getmtime, reverse=True):
        with open(p, encoding="utf-8") as f:
            doc = json.load(f)
        if dict((bd["name"], len(bd["specs"])) for bd in doc["boards"]) == want:
            plan = (p, doc)
            break
    if plan is None:
        raise AssertionError("no plans/pcbplaced_*.json matches the build's PCB body counts %r" % want)
    for bd in plan[1]["boards"]:
        names.update("%s:%s" % (bd["name"], s["name"]) for s in bd["specs"])
    return names, {"build": bpath, "checks": cpath, "pcb_specs": plan[0]}


class _Attr(object):
    def __init__(self, group_name, name, value):
        self.groupName, self.name, self.value = group_name, name, value


class FakeAttributes(object):
    """The subset of Fusion's Attributes collection the focus engine uses: add (replacing an existing key), itemByName, count/item."""

    def __init__(self):
        self._items = []

    @property
    def count(self):
        return len(self._items)

    def item(self, i):
        return self._items[i]

    def itemByName(self, group, name):
        for a in self._items:
            if a.groupName == group and a.name == name:
                return a
        return None

    def add(self, group, name, value):
        a = self.itemByName(group, name)
        if a is not None:
            a.value = value
            return a
        a = _Attr(group, name, value)
        self._items.append(a)
        return a


class IceFinderComponentFocus(unittest.TestCase):
    def test_the_component_list_in_order_and_groups(self):
        # every item of the component list exactly once (dropdown order = grouped by GROUPS)
        self.assertEqual(sorted(c[0] for c in F.COMPONENTS), sorted(COMPONENT_LIST))
        self.assertEqual(len(F.COMPONENTS), len(COMPONENT_LIST))
        seen = []
        for c in F.COMPONENTS:
            if c[2] not in seen:
                seen.append(c[2])
        self.assertEqual(seen, GROUPS)

    def test_every_name_exists_in_the_last_build(self):
        names, ev = last_build_names()
        decl = F.resolve(names)                                    # raises naming every miss
        self.assertTrue(FO.validate_components(decl))
        by = dict((c["name"], c) for c in decl)
        for c in decl:
            for s in c["bodies"]:
                if s.startswith("component:"):
                    self.assertTrue([n for n in names if n.startswith(s[len("component:"):] + ":")], (s, ev))
                else:
                    self.assertIn(s, names, ev)
        self.assertEqual(len(by["lid_screws"]["bodies"]), 5, by["lid_screws"])
        self.assertEqual(by["board_connectors"]["bodies"], ["MOCK_PCB_BRAIN:J4", "MOCK_PCB_LIGHT:J102"])
        self.assertEqual(by["brain_board"]["bodies"], ["component:MOCK_PCB_BRAIN"])
        print("\n[icefinder focus] %d components, %d selectors, against %s" % (
            len(decl), sum(len(c["bodies"]) for c in decl), json.dumps(ev)))

    def test_a_missing_name_fails_loudly(self):
        names, _ev = last_build_names()
        with self.assertRaises(F.ComponentFocusError) as cm:
            F.resolve(set(names) - {"MOCK_PCB_LIGHT:U101", "MOCK_COAX_WIFI"})
        self.assertIn("gnss_receiver: MOCK_PCB_LIGHT:U101", str(cm.exception))
        self.assertIn("coax_cables: MOCK_COAX_WIFI", str(cm.exception))
        with self.assertRaises(F.ComponentFocusError):
            F.resolve(set(n for n in names if not n.startswith("MOCK_LID_SCREW_")))

    def test_declare_writes_through_the_engine(self):
        names, _ev = last_build_names()
        root = type("Root", (), {})()
        root.attributes = FakeAttributes()
        met = F.declare(root, sorted(names))
        self.assertEqual(met["names"], [c[0] for c in F.COMPONENTS])
        got = FO.read_components(root)
        self.assertEqual((len(got["components"]), got["active"]), (len(COMPONENT_LIST), ""))
        self.assertEqual(root.attributes.itemByName("echoes", "component_focus_active").value, "off")


if __name__ == "__main__":
    unittest.main()
