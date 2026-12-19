"""IceFinder_v0 COMPONENT FOCUS - the family's list for the palette's "Component focus" dropdown.

Each entry is a named group of bodies that the palette can bring into focus (view-only).  Engine:
`driver/ops/focus_ops.py` (write_component_declaration, root attributes `echoes/component_focus` +
`component_focus_active`).

PURE DATA + one resolver (no adsk at import; offline-tested by 05_tests/test_icefinder_v0_focus.py against the last
build / checks results). Selectors use the family's own body keys (icefinder_v0_operator.find_artifact): printed parts
and mocks by their unique body name, simulated-PCB parts as "<board>:<ref>" (refs repeat across boards), whole boards
as "component:<board>". A selector ending in "*" is a prefix pattern (the five Lid screws carry their angle in the
name) and must match at least one body. Every name must resolve against the STANDING build, or `resolve` raises -
the operator's build / checks jobs call `declare` as their last step and gate on it (VIEW-ONLY: nothing is built,
nothing is printed or exported, the camera and opacities are untouched until a user picks an entry).

C184 is DNP on the light board r1.0 (placement dnp list), so the bulk-capacitor entry holds C181..C183 only.
"""
import importlib
import os
import sys

_OPS_DIR = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "driver", "ops"))
if os.path.isdir(_OPS_DIR) and _OPS_DIR not in sys.path:
    sys.path.append(_OPS_DIR)

BRAIN, LIGHT = "MOCK_PCB_BRAIN", "MOCK_PCB_LIGHT"


def _b(ref):
    return "%s:%s" % (BRAIN, ref)


def _l(ref):
    return "%s:%s" % (LIGHT, ref)


PRINTED, BOARDS, HARDWARE, BATTERY_NFC, ANTENNAS, CONTROLS, CHIPS = (
    "Printed parts", "Boards", "Hardware", "Battery and NFC", "Antennas and cables", "Controls and connectors",
    "Key chips")

#: (name, title, group, [selector]) in dropdown order (groups appear in this order)
COMPONENTS = [
    ("shell", "Holder shell", PRINTED, ["IF0 01 Holder Shell"]),
    ("lid", "Back Lid", PRINTED, ["IF0 03 Back Lid"]),
    ("drawer", "Drawer + bolt + spring", PRINTED, ["IF0 09 Drawer Body", "IF0 13 Drawer Bolt A", "MOCK_SPRING_STEEL"]),
    ("face", "Face", PRINTED, ["IF0 02 Face"]),
    ("mask_plate", "Mask plate", PRINTED, ["IF0 15 Mask Plate"]),
    ("diffuser", "Diffuser", PRINTED, ["IF0 16 Diffuser"]),
    ("brain_board", "Brain board (all parts)", BOARDS, ["component:" + BRAIN]),
    ("light_board", "Light board (all parts)", BOARDS, ["component:" + LIGHT]),
    ("standoffs_screws", "Brass standoffs + station screws", HARDWARE,
     [_b("H1"), _b("H2"), _b("H3"), "MOCK_SCREW_M25x10_H1", "MOCK_SCREW_M25x10_H2", "MOCK_SCREW_M25x10_H3"]),
    ("lid_screws", "Lid screws (M2 x 10)", HARDWARE, ["MOCK_LID_SCREW_M2x10_*"]),
    ("battery", "Battery + foam tape", BATTERY_NFC, ["MOCK_PACK_LIPO_1000", "MOCK_FOAM_TAPE_0p5"]),
    ("nfc_coil", "NFC coil", BATTERY_NFC, ["MOCK_NFC_COIL_146236"]),
    ("gnss_antenna", "GNSS flex antenna", ANTENNAS, ["MOCK_ANT_GNSS_FLEX"]),
    ("wifi_antenna", "Wi-Fi flex antenna", ANTENNAS, ["MOCK_ANT_WIFI_FLEX"]),
    ("coax_cables", "Coax cables (GNSS + Wi-Fi)", ANTENNAS, ["MOCK_COAX_GNSS", "MOCK_COAX_WIFI"]),
    ("board_connectors", "Board connector pair (J4 + J102)", CONTROLS, [_b("J4"), _l("J102")]),
    ("mode_switch", "MODE switch (SW101)", CONTROLS, [_l("SW101"), _l("SW101_KNOB")]),
    ("slide_switch", "Slide switch (SW102)", CONTROLS, [_l("SW102"), _l("SW102_KNOB")]),
    ("usb_c", "USB-C (J1)", CONTROLS, [_b("J1")]),
    ("microphone", "Microphone (U105)", CHIPS, [_l("U105")]),
    ("esp32", "ESP32 module (U1)", CHIPS, [_b("U1")]),
    ("charger", "Charger (U2)", CHIPS, [_b("U2")]),
    ("gnss_receiver", "GNSS receiver (U101)", CHIPS, [_l("U101")]),
    ("imu", "IMU (U102)", CHIPS, [_l("U102")]),
    ("compass", "Compass (U103)", CHIPS, [_l("U103")]),
    ("bulk_caps", "Bulk capacitors (C181-C183; C184 DNP)", CHIPS, [_l("C181"), _l("C182"), _l("C183")]),
    ("nfc_chip", "NFC chip (U8)", CHIPS, [_b("U8")]),
]


class ComponentFocusError(ValueError):
    pass


def resolve(names):
    """The declaration for a standing build whose body keys are `names` (plain names + '<board>:<ref>'; boards exist
    when any '<board>:' key exists). Prefix patterns are expanded (sorted); every selector must resolve, else
    ComponentFocusError naming each miss. -> [{name, title, group, bodies}] (the focus_ops contract). PURE."""
    names = set(names)
    boards = set(n.split(":", 1)[0] for n in names if ":" in n)
    out, miss = [], []
    for key, title, group, sels in COMPONENTS:
        bodies = []
        for s in sels:
            if s.startswith("component:"):
                ok = s[len("component:"):] in boards
                got = [s] if ok else []
            elif s.endswith("*"):
                got = sorted(n for n in names if n.startswith(s[:-1]) and ":" not in n)
            else:
                got = [s] if s in names else []
            if not got:
                miss.append("%s: %s" % (key, s))
            bodies.extend(got)
        out.append({"name": key, "title": title, "group": group, "bodies": bodies})
    if miss:
        raise ComponentFocusError("icefinder_v0_focus: %d selectors do not resolve in the standing build: %s"
                                  % (len(miss), miss))
    return out


def declare(root, names):
    """Write the family's component-focus declaration onto the owned document's root (focus_ops engine, read back;
    active = off). Called LAST by the operator's build / checks jobs with the find_artifact() keys. -> metrics."""
    import focus_ops as FO
    FO = importlib.reload(FO)                 # Fusion caches the ops modules; the family preamble only re-imports icefinder_v0_*
    comps = resolve(names)
    got = FO.write_component_declaration(root, comps)
    return {"n": len(got["components"]), "names": [c["name"] for c in got["components"]],
            "bodies": sum(len(c["bodies"]) for c in comps)}
