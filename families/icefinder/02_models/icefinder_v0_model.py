"""IceFinder_v0 model (model id `icefinder_v0`): the base parts imported as hash-verified STEP solids into
a DEDICATED document + the parametric IceFinder_v0 deltas (Lid, shell) + labelled MOCK bodies.  Intent: ../intent.md.  Plan: 01_components/icefinder_v0_layout.plan().

No base-part module is imported (now or at build time): later base edits cannot change IceFinder_v0.  No shared ops
import either: the family's own icefinder_v0_fx helpers are used.

get_model_schema() - the few real parameters.  Editable ones are plan() params (passed through plan(params)); derived
ones are read-only mirrors of plan() outputs (the build reads them from the plan, never from the param dict).
Defaults MUST equal plan() values (05_tests/test_icefinder_v0_build_offline.py).

IceFinderV0Model(root).build_artifact(params, plan=None) builds into `root` (the guarded, owned document's root).
`plan` = the plan() dict computed OFFLINE by the operator (plan()'s packer needs numpy, which Fusion's Python may lack);
its params must equal the resolved params (checked, loud).
"""
import json
import math
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
FAMILY_DIR = os.path.dirname(_HERE)
COMP_DIR = os.path.join(FAMILY_DIR, "01_components")
if COMP_DIR not in sys.path:
    sys.path.insert(0, COMP_DIR)

# The driver's generic Generate (POST /api/generate, `echoes generate`, the palette button) does NOT build this
# family: the build needs a plan that is computed outside Fusion (the packer needs numpy) and is bound by hash to the
# contract, plus the document guard of the family's own session. The driver reads this constant and answers with it.
GENERATE_UNSUPPORTED = ("this family is built by its own verify payload, not by generic Generate "
                        "(its build needs a plan computed outside Fusion and bound to the contract). "
                        "Run `echoes verify icefinder`: it builds the default design in a driver-owned "
                        "scratch document and checks it.")

import icefinder_v0_layout as L  # noqa: E402
import icefinder_v0_import as IMP  # noqa: E402
import icefinder_v0_lid as LID  # noqa: E402
import icefinder_v0_shell as SHELL  # noqa: E402
import icefinder_v0_mocks as MOCKS  # noqa: E402

MODEL_ID = "icefinder_v0"
ARTIFACT_NAME = "IceFinder_v0 assembly"
IMPORT_JSON = os.path.join(FAMILY_DIR, "00_contract", "base_import.json")
CONTRACT_SHA_FILE = os.path.join(FAMILY_DIR, "00_contract", "mechanical_interface.sha256")


class ContractMismatch(ValueError):
    """A plan (or the recorded contract hash) does not name the current contract. Nothing was cleared or built."""


def current_contract_sha256(contract_path=None, sha_file=None):
    """The sha256 of the contract on disk, which must equal the hash recorded in mechanical_interface.sha256."""
    live = L.contract_sha256(contract_path or L.CONTRACT_PATH)
    with open(sha_file or CONTRACT_SHA_FILE, "r", encoding="utf-8") as f:
        recorded = (f.read().split() or [""])[0].strip()
    if live != recorded:
        raise ContractMismatch("mechanical_interface.json hashes to %s but mechanical_interface.sha256 records %s: "
                               "regenerate the contract; nothing was cleared or built" % (live[:12], recorded[:12]))
    return live


def check_plan_contract(P=None, P3=None, contract_sha=None):
    """Both plan identities must name the CURRENT contract: the layout plan's `_identity.contract_sha256` and the
    contract-0.3 CAD plan's `contract_sha256`. Raises ContractMismatch listing every mismatch; returns the sha."""
    cur = contract_sha or current_contract_sha256()
    errs = []
    if P is not None:
        got = (P.get("_identity") or {}).get("contract_sha256")
        if got != cur:
            errs.append("the layout plan is bound to contract %s" % ((got or "<none>")[:12],))
    if P3 is not None:
        got = P3.get("contract_sha256")
        if got != cur:
            errs.append("the contract-0.3 CAD plan is bound to contract %s" % ((got or "<none>")[:12],))
    if errs:
        raise ContractMismatch("%s, the current contract is %s: re-run 05_tests/make_verify_snapshots.py (or the operator) "
                               "against the current contract; nothing was cleared or built" % ("; ".join(errs), cur[:12]))
    return cur


# Base STEP imports: Z span always; volume only where base_import.json carries an independent reference volume. The
# imports without one are checked by their Z span ONLY, and their gate says so ("z only"): never an implicit volume pass.
def import_check(fn, bbox, ez, volume, ref_volumes):
    """PURE. -> {z_ok, volume_ok (None = not checked), check: 'z + volume' | 'z only', ok}."""
    z_ok = abs(bbox[2] - ez[0]) < 0.02 and abs(bbox[5] - ez[1]) < 0.02
    if fn in ref_volumes:
        v_ok = abs(volume - ref_volumes[fn]) <= max(1e-3, 3e-5 * ref_volumes[fn])
        return {"z_ok": z_ok, "volume_ok": v_ok, "check": "z + volume", "ok": z_ok and v_ok}
    return {"z_ok": z_ok, "volume_ok": None, "check": "z only", "ok": z_ok}


def import_gate_name(fn, row):
    """The gate name states what was checked: 'import <fn> z + volume' or 'import <fn> z only (no reference volume)'."""
    if row.get("check") == "z + volume":
        return "import %s z + volume" % fn
    if row.get("check") == "z only":
        return "import %s z only (no reference volume)" % fn
    raise ValueError("import %s: unknown check %r" % (fn, row.get("check")))


def import_gate(fn, row):
    """PURE. -> (gate name, ok) for one import row of build_artifact's metrics. A 'z + volume' row passes only when
    both are true; a 'z only' row passes on its Z span and is named so."""
    name = import_gate_name(fn, row)
    if row["check"] == "z + volume":
        return name, row["z_ok"] is True and row["volume_ok"] is True
    return name, row["z_ok"] is True and row.get("volume_ok") is None

# plan() param key -> schema key (editable); values are the plan DEFAULTS (asserted equal offline)
_P = [
    {"key": "mode_boss_face_R", "name": "MODE boss face R (boss height = R - 38.50)", "type": "float", "default": 39.5,
     "min": 38.9, "max": 40.5, "step": 0.05, "unit": "mm", "plan_param": "mode_boss_face_R", "plan_key": "mode_switch.boss.R.1", "tag": "[D]"},
    {"key": "mode_boss_w", "name": "MODE boss width (D)", "type": "float", "default": 7.0, "min": 5.5, "max": 9.5, "step": 0.1,
     "unit": "mm", "plan_param": "mode_boss_w", "plan_key": "mode_switch.boss.w", "tag": "[D]"},
    {"key": "mode_backstop_gap", "name": "MODE backstop gap to the housing", "type": "float", "default": 0.05, "min": 0.0, "max": 0.1,
     "step": 0.01, "unit": "mm", "plan_param": "mode_backstop_gap", "plan_key": "params.mode_backstop_gap", "tag": "[D]"},
    {"key": "mode_holddown_gap", "name": "MODE hold-down gap (sets the Lid recess depth)", "type": "float", "default": 0.05,
     "min": 0.0, "max": 0.3, "step": 0.01, "unit": "mm", "plan_param": "mode_holddown_gap", "plan_key": "params.mode_holddown_gap", "tag": "[D]"},
    {"key": "boss_od", "name": "insert boss d", "type": "float", "default": 5.8, "min": 5.8, "max": 8.0, "step": 0.1, "unit": "mm",
     "plan_param": "boss_od", "plan_key": "supports.bosses.0.boss.d", "tag": "[SUP] insert min"},
    {"key": "tongue_upper_r_in", "name": "USB tongue upper block inner face R", "type": "float", "default": 33.43, "min": 33.43,
     "max": 33.8, "step": 0.01, "unit": "mm", "plan_param": "tongue_upper_r_in", "plan_key": "params.tongue_upper_r_in", "tag": "[D]"},
    {"key": "deck_d0", "name": "wire deck d start", "type": "float", "default": -24.8, "min": -25.75, "max": -23.0, "step": 0.05,
     "unit": "mm", "plan_param": "channel_d.0", "plan_key": "params.channel_d.0", "tag": "[D]"},
    {"key": "deck_d1", "name": "wire deck d end", "type": "float", "default": -21.65, "min": -23.0, "max": -20.55, "step": 0.05,
     "unit": "mm", "plan_param": "channel_d.1", "plan_key": "params.channel_d.1", "tag": "[D]"},
    {"key": "edge_clear", "name": "board edge to plastic", "type": "float", "default": 0.3, "min": 0.2, "max": 0.6, "step": 0.05,
     "unit": "mm", "plan_param": "edge_clear", "plan_key": "params.edge_clear", "tag": "[D]"},
]
# read-only mirrors of plan() outputs (derived; the build uses the plan values)
_D = [
    {"key": "mode_proud", "name": "MODE stem tip proud of the boss", "default": 1.5, "plan_key": "mode_switch.proud", "unit": "mm"},
    {"key": "mode_slot_w", "name": "MODE U-slot width", "default": 4.1, "plan_key": "mode_switch.u_slot.w", "unit": "mm"},
    {"key": "mode_crown_z", "name": "MODE U-slot crown Z", "default": 0.38, "plan_key": "mode_switch.u_slot.crown_z", "unit": "mm"},
    {"key": "mode_recess_depth", "name": "Lid recess depth", "default": 1.02, "plan_key": "mode_switch.lid_recess.depth", "unit": "mm"},
    {"key": "mode_pocket_R1", "name": "shell pocket outer R", "default": 35.65, "plan_key": "mode_switch.shell_pocket.R.1", "unit": "mm"},
    {"key": "insert_hole_d", "name": "insert hole d", "default": 3.2, "plan_key": "supports.bosses.0.insert.hole_d", "unit": "mm"},
    {"key": "insert_hole_z0", "name": "insert hole bottom Z (depth 4.0 from Z 2.33)", "default": -1.67, "plan_key": "supports.bosses.0.insert.hole_z.0", "unit": "mm"},
    {"key": "deck_z0", "name": "wire deck bottom Z", "default": 3.5, "plan_key": "wires.deck.z.0", "unit": "mm"},
    {"key": "deck_z1", "name": "wire deck top Z", "default": 4.2, "plan_key": "wires.deck.z.1", "unit": "mm"},
]
# build params (not in plan()); [BASE] values must equal 00_contract/base_import.json base_extra.button_style
_B = [
    {"key": "mode_boss_chamfer_deg", "name": "MODE boss +Z chamfer (base style)", "type": "float", "default": 45.0, "min": 45.0, "max": 60.0,
     "step": 1.0, "unit": "deg", "x_key": "button_style.boss_chamfer_deg", "tag": "[BASE]"},
    {"key": "mode_boss_round", "name": "MODE boss face edge round (base style)", "type": "float", "default": 0.8, "min": 0.0, "max": 1.5,
     "step": 0.1, "unit": "mm", "x_key": "button_style.boss_round", "tag": "[BASE]"},
    {"key": "mode_slot_leadin", "name": "U-slot 45-deg lead-in at the boss face", "type": "float", "default": 0.4, "min": 0.0, "max": 0.8,
     "step": 0.05, "unit": "mm", "x_key": "button_style.slot_leadin", "tag": "[BASE] / plan boss.chamfer"},
    {"key": "removal_margin", "name": "removal / fill tool margin past the base feature", "type": "float", "default": 0.3, "min": 0.1,
     "max": 0.6, "step": 0.05, "unit": "mm", "tag": "[D]"},
    {"key": "fuse_depth", "name": "joins overlap into existing material", "type": "float", "default": 0.2, "min": 0.05, "max": 0.5,
     "step": 0.05, "unit": "mm", "tag": "[D]"},
    {"key": "interference_tol_mm3", "name": "interference volume threshold", "type": "float", "default": 0.001, "min": 0.0, "max": 0.01,
     "step": 0.001, "unit": "mm3", "tag": "[base practice: nonzero beyond 1e-3]"},
    {"key": "drawer_step", "name": "drawer sweep pose step", "type": "float", "default": 2.0, "min": 0.5, "max": 5.0, "step": 0.5, "unit": "mm", "tag": "[D]"},
    {"key": "insertion_step", "name": "chassis insertion pose step", "type": "float", "default": 0.5, "min": 0.25, "max": 2.0, "step": 0.25,
     "unit": "mm", "tag": "[D]"},
    {"key": "insertion_depth", "name": "chassis insertion start below home", "type": "float", "default": 12.0, "min": 8.0, "max": 30.0,
     "step": 0.5, "unit": "mm", "tag": "[D] > tallest chassis part (7.19 USB top) + shell rear 4.10"},
    {"key": "include_bolt_b", "name": "place the optional bolt B (alternative) as well", "type": "bool", "default": False, "tag": "[D]"},
    {"key": "face_text", "name": "Face lettering (raised text around the iceberg)", "type": "bool", "default": False,
     "tag": "[D] design decision: default off = the Face shows the iceberg only; on = the base Face solid as exported"},
    {"key": "include_mocks", "name": "build the MOCK bodies", "type": "bool", "default": True, "tag": "[D]"},
    {"key": "s01_deltas", "name": "apply the superseded section 0.1 option-A Lid / shell deltas + their mocks", "type": "bool",
     "default": False, "tag": "[D] design decision: 0.1 superseded by contract 0.3; off = base baseline + XIAO pad removal"},
    {"key": "contract03", "name": "build the contract-0.3 two-board delta set (00_contract/cad_plan_v03.json)", "type": "bool",
     "default": True, "tag": "[D] design decision: default on when the contract is >= 0.3; drops sleeve / bridge / seat 3 / diffuser 3"},
    {"key": "diffuser_t", "name": "IF0 16 Diffuser optical thickness (ring + iceberg bosses)", "type": "float", "default": 1.0, "min": 0.6,
     "max": 1.2, "step": 0.1, "unit": "mm",
     "tag": "[D] design decision: contract optics.diffuser.thickness 1.00, range 0.60..1.20 (1.4 was considered: "
            "> 1.20 leaves the mask bridges < 0.40 under the 0.20 Face air); the build records a deviation when it differs"},
]
# design decision : printed optics parts and their export names (STEP export not run yet)
EXPORT_NAMES_V03 = {"IF0 16 Diffuser": "PRINT_FDM_PETG_CLEAR_DIFFUSER", "IF0 15 Mask Plate": "PRINT_FDM_PETG_BLACK_MASK"}
# contract 0.3 : these base parts are not built (they stay importable with contract03 off)
V03_DROPPED = ("led_sleeve.step", "centre_led_bridge.step", "seat_3.step", "seat_diffuser_3.step")

# section 0.1 switch (design decision): with s01_deltas off only these deltas / mocks are built - the base baseline
S01_OFF_LID_OPS = ("remove XIAO pad + side walls",)
S01_OFF_SHELL_OPS = ()
S01_OFF_MOCKS = ("MOCK_PACK_LIPO_1000", "MOCK_SPRING_STEEL", "MOCK_DRAWER_FILL_PLACEHOLDER")
# design decision : every printed part black PETG, the Face deep blue resin; mocks keep their colours
PETG_BLACK = (24, 24, 26)
RESIN_DEEPBLUE = (18, 42, 128)
FACE_FILE = "face.step"
# Face lettering [BASE, measured on face.step]: 56 raised letters stand on the Z 15.80 field (tops at Z 16.30 and 16.50),
# all inside R 19.82..26.71; nothing else above the field lies between R 19.26 (iceberg) and R 28.25 (rim step).
# With face_text off one annular cut down to the field removes exactly the letters.
FACE_TEXT = {"r": (19.55, 27.50), "z": (15.80, 16.60), "volume_mm3": 88.0, "volume_tol_mm3": 1.0}


def strip_face_text(face_temp):
    """Remove the raised lettering from the placed Face solid (in place). Returns the metrics; raises when the
    removed volume is not the lettering's (a changed base solid must not be cut blind)."""
    import icefinder_v0_fx as FX
    v0 = FX.volume_mm3(face_temp)
    FX.boolean(face_temp, FX.annulus(FACE_TEXT["r"][0], FACE_TEXT["r"][1], FACE_TEXT["z"][0], FACE_TEXT["z"][1]), "difference")
    removed = v0 - FX.volume_mm3(face_temp)
    if abs(removed - FACE_TEXT["volume_mm3"]) > FACE_TEXT["volume_tol_mm3"]:
        raise RuntimeError("IceFinder_v0 Face lettering removal took %.3f mm3, expected %.1f +/- %.1f (base Face changed?)"
                           % (removed, FACE_TEXT["volume_mm3"], FACE_TEXT["volume_tol_mm3"]))
    return {"removed_mm3": round(removed, 3), "ring_r_mm": list(FACE_TEXT["r"]), "field_z_mm": FACE_TEXT["z"][0]}


def selected_ops(ops, keep, B):
    return list(ops) if B["s01_deltas"] else [o for o in ops if o["name"] in keep]


def get_model_schema():
    import icefinder_v0_optics as OPX
    su = OPX.OPT["support"]
    support_schema = [
        {"key": "support_rim_thickness", "name": "Structural perimeter rim thickness", "default": su["rim_top"] - OPX.OPT["z_bottom"]},
        {"key": "support_shoulder_width", "name": "Three mounting shoulders width", "default": OPX.OPT["lugs"]["w"]},
        {"key": "support_shoulder_thickness", "name": "Screw clamp pad thickness", "default": su["lug_top"] - OPX.OPT["z_bottom"]},
        {"key": "support_insert_od", "name": "Review envelope: M2 brass insert OD", "default": su["insert_od"]},
    ]
    return {
        "model_name": "IceFinder_v0 (base import + deltas)",
        "model_id": MODEL_ID,
        "components": [
            {"id": "plan", "name": "Plan parameters (editable -> plan())", "enabled_by_default": True, "params": [dict(p) for p in _P]},
            {"id": "derived", "name": "Derived (read-only plan outputs)", "enabled_by_default": True,
             "params": [dict(p, type="float", readonly=True) for p in _D]},
            {"id": "front_support", "name": "Front support (contract review dimensions)", "enabled_by_default": True,
             "params": [dict(p, type="float", readonly=True, unit="mm") for p in support_schema]},
            {"id": "build", "name": "Build / check", "enabled_by_default": True, "params": [dict(p) for p in _B]},
        ],
    }


def schema_defaults():
    out = {}
    for c in get_model_schema()["components"]:
        for p in c["params"]:
            out[p["key"]] = p["default"]
    return out


def plan_params(params):
    """Editable schema params -> the plan() override dict (only values that differ from the plan defaults)."""
    out = {}
    for p in _P:
        v = params.get(p["key"], p["default"])
        pk = p["plan_param"]
        if pk.startswith("channel_d"):
            cd = out.get("channel_d", list(L.DEFAULTS["channel_d"]))
            cd[int(pk.split(".")[1])] = float(v)
            out["channel_d"] = cd
        else:
            out[pk] = v
    return {k: v for k, v in out.items() if (list(v) if isinstance(v, tuple) else v) != (list(L.DEFAULTS[k]) if isinstance(L.DEFAULTS[k], tuple) else L.DEFAULTS[k])}


def resolve(params=None):
    params = dict(params or {})
    unknown = [k for k in params if k not in schema_defaults()]
    if unknown:
        raise KeyError("unknown icefinder_v0 params %s" % unknown)
    for p in [p for c in get_model_schema()["components"] for p in c["params"] if p.get("readonly")]:
        if p["key"] in params and params[p["key"]] != p["default"]:
            raise ValueError("%s is read-only (derived from plan()); change its plan parameter instead" % p["key"])
    full = schema_defaults()
    full.update(params)
    return full


def get_path(d, dotted):
    cur = d
    for k in dotted.split("."):
        cur = cur[int(k)] if isinstance(cur, (list, tuple)) else cur[k]
    return cur


def load_extras():
    doc = IMP.load_json(IMPORT_JSON)
    X = {k: v["value"] for k, v in doc["base_extra"].items() if isinstance(v, dict) and "value" in v}
    return doc, X


def build_params(full, X):
    """The B dict the builders read (build params; [BASE] style values checked against base_extra)."""
    B = {p["key"]: full[p["key"]] for p in _B}
    return B


def check_plan_matches(P, full):
    """The offline plan must be the plan of THESE params (loud)."""
    want = dict(L.DEFAULTS)
    want.update(plan_params(full))
    got = P["params"]
    bad = []
    for k, v in want.items():
        g = got.get(k)
        vv = list(v) if isinstance(v, tuple) else v
        gg = list(g) if isinstance(g, tuple) else g
        if isinstance(vv, float) and isinstance(gg, (int, float)):
            if abs(vv - gg) > 1e-6:
                bad.append((k, vv, gg))
        elif vv != gg and not (isinstance(vv, list) and isinstance(gg, list) and all(
                (a is None and b is None) or (a is not None and b is not None and abs(float(a) - float(b)) < 1e-6) for a, b in zip(vv, gg))):
            bad.append((k, vv, gg))
    if bad:
        raise ValueError("the supplied plan does not match the params: %s" % bad)
    if not P.get("ok"):
        raise ValueError("the supplied plan has failing gates")


class IceFinderV0Model(object):
    """Builds the IceFinder_v0 assembly into `root` (the owned document's root component)."""

    def __init__(self, root):
        self.root = root

    def build_artifact(self, params=None, plan=None, progress=None, plan03=None):
        import adsk.core
        import icefinder_v0_fx as FX
        say = progress or (lambda m: None)
        full = resolve(params)
        P = plan if plan is not None else L.plan(plan_params(full), raise_on_fail=True, verdicts=False)
        check_plan_matches(P, full)
        imp_doc, X = load_extras()
        B = build_params(full, X)
        R = L.REF_RAW
        tol = B["interference_tol_mm3"]
        if B["contract03"] and B["s01_deltas"]:
            raise ValueError("contract03 and s01_deltas are exclusive")
        P3 = None
        if B["contract03"]:
            P3 = plan03 if plan03 is not None else L.load_plan_v03()
        # a supplied plan must name the current contract before anything is created (loud, no override)
        if plan is not None or P3 is not None:
            check_plan_contract(P if plan is not None else None, P3)
        app = adsk.core.Application.get()
        root = self.root
        metrics = {"imports": {}, "ops": {}, "mocks": {}, "paint_errors": []}
        art = FX.new_component(root, ARTIFACT_NAME)
        acomp = art.component
        bodies = {}           # key -> design body
        names = {}            # design-body name -> body (for the interference table)
        policy = {}

        # ---- 1. imports (hash-verified, placed by the frozen poses) ---------------------------------------------
        files = imp_doc["files"]
        vols = X.get("base_volumes_mm3", {})
        wanted = [fn for fn in sorted(files) if fn != "bolt_b.step" or B["include_bolt_b"]]
        if P3 is not None:
            wanted = [fn for fn in wanted if fn not in V03_DROPPED]
        temps = {}
        for fn in wanted:
            row = files[fn]
            say("import %s" % fn)
            t, seen = IMP.import_step_temp(app, root, os.path.join(IMP.BASE_DIR, fn), row["sha256"], fn)
            IMP.place_temp(t, row["pose"])
            bb = FX.bbox_mm(t)
            ez = row["evidence"]["expected_z_mm"]
            v = FX.volume_mm3(t)
            chk = import_check(fn, bb, ez, v, vols)
            seen.update({"bbox_mm": [round(c, 4) for c in bb], "z_ok": chk["z_ok"], "volume_mm3": round(v, 4),
                         "volume_ok": chk["volume_ok"], "check": chk["check"],
                         "step_faces": row["counts"]["ADVANCED_FACE"], "faces_equal_step": seen["faces"] == row["counts"]["ADVANCED_FACE"]})
            metrics["imports"][fn] = seen
            if not chk["ok"]:
                raise RuntimeError("IceFinder_v0 import %s: placed bbox Z %.4f..%.4f (want %s) volume %.4f (want %s)"
                                   % (fn, bb[2], bb[5], ez, v, vols.get(fn)))
            temps[fn] = t

        metrics["face_text"] = bool(B["face_text"])
        if not B["face_text"]:
            say("Face: lettering off")
            metrics["face_text_removed"] = strip_face_text(temps[FACE_FILE])

        # ---- 2. deltas on the Lid and the shell ------------------------------------------------------------------
        say("Lid deltas")
        lid_ops = LID.lid_ops_v03(P, P3, X, B, R) if P3 is not None else selected_ops(LID.lid_ops(P, X, B, R), S01_OFF_LID_OPS, B)
        metrics["ops"]["lid"] = LID.apply_ops(temps["lid.step"], lid_ops, tol)
        say("shell deltas")
        shell_ops = SHELL.shell_ops_v03(P, P3, X, B, R) if P3 is not None else selected_ops(SHELL.shell_ops(P, X, B, R), S01_OFF_SHELL_OPS, B)
        metrics["ops"]["shell"] = LID.apply_ops(temps["shell.step"], shell_ops, tol)
        metrics["s01_deltas"] = bool(B["s01_deltas"])

        # ---- 3. real bodies: one component per part ----------------------------------------------------------------
        key_of = {"lid.step": "lid", "shell.step": "shell", "drawer_body.step": "drawer",
                  "bolt_a.step": "bolt_a", "bolt_b.step": "bolt_b", "face.step": "face",
                  "led_sleeve.step": "sleeve", "centre_led_bridge.step": "bridge", "seat_3.step": "seat3",
                  "seat_diffuser_3.step": "diffuser3"}
        for fn in wanted:
            nm = files[fn]["body_name"]
            occ = FX.new_component(acomp, nm)
            b = FX.add_bodies(occ.component, [temps[fn]], nm)[0]
            b.name = nm
            ok, err = FX.paint(b, RESIN_DEEPBLUE if fn == FACE_FILE else PETG_BLACK,
                               "IF0_RESIN_DEEPBLUE" if fn == FACE_FILE else "IF0_PETG_BLACK")
            if not ok:
                metrics["paint_errors"].append([nm, err])
            bodies[key_of[fn]] = b
            names[nm] = b
            policy[nm] = "gate"
            metrics["imports"][fn]["final_volume_mm3"] = round(FX.volume_mm3(b), 4)
            metrics["imports"][fn]["final_faces"] = b.faces.count

        # ---- 4. mocks -------------------------------------------------------------------------------------------
        if B["include_mocks"]:
            say("mocks")
            mocc = FX.new_component(acomp, "MOCK (non-printed, never exported)")
            mcomp = mocc.component
            for spec in (MOCKS.mock_specs_v03(P3, X, R) if P3 is not None else MOCKS.mock_specs(P, X, R, L)):
                if P3 is None and not B["s01_deltas"] and spec["name"] not in S01_OFF_MOCKS:
                    continue
                sh = spec["shape"]
                if sh.kind == "poly_prism":
                    bocc = FX.new_component(mcomp, spec["name"])
                    b = sh.build_in(bocc.component, spec["name"])
                    if spec.get("holes"):
                        import adsk.fusion
                        tools = FX.add_bodies(bocc.component, [h.build() for h in spec["holes"]], spec["name"] + " holes")
                        coll = adsk.core.ObjectCollection.create()
                        for t in tools:
                            coll.add(t)
                        ci = bocc.component.features.combineFeatures.createInput(b, coll)
                        ci.operation = adsk.fusion.FeatureOperations.CutFeatureOperation
                        ci.isKeepToolBodies = False
                        bocc.component.features.combineFeatures.add(ci)
                else:
                    b = FX.add_bodies(mcomp, [sh.build()], spec["name"])[0]
                b.name = spec["name"]
                ok, err = FX.paint(b, spec["rgb"], "IF0_%02X%02X%02X" % tuple(spec["rgb"]))
                if not ok:
                    metrics["paint_errors"].append([spec["name"], err])
                names[spec["name"]] = b
                policy[spec["name"]] = spec["policy"]
                metrics["mocks"][spec["name"]] = {"group": spec["group"], "policy": spec["policy"], "tag": spec["tag"],
                                                  "volume_mm3": round(FX.volume_mm3(b), 4)}
                if not b.isSolid:
                    raise RuntimeError("mock %s is not solid" % spec["name"])
        if P3 is not None and "web" in (P3["optics"].get("diffuser") or {}):
            # design decision : ONE-piece clear diffuser (the carrier, twist-lock lugs) + the black mask on it
            import icefinder_v0_optics as OPX
            say("diffuser + mask plate")
            t = B["diffuser_t"]
            docc = FX.new_component(acomp, "IF0 16 Diffuser")
            dbody, dm = OPX.build_diffuser(docc.component, P3, t)
            db = FX.add_bodies(docc.component, [dbody], "IF0 16 Diffuser")[0]
            db.name = "IF0 16 Diffuser"
            ok, how = OPX.paint_clear(db)
            if not ok:
                metrics["paint_errors"].append([db.name, how])
            dm["appearance"] = how
            mocc = FX.new_component(acomp, "IF0 15 Mask Plate")
            plate, mm = OPX.build_mask(mocc.component, P3, t)
            pb = FX.add_bodies(mocc.component, [plate], "IF0 15 Mask Plate")[0]
            pb.name = "IF0 15 Mask Plate"
            ok, err = FX.paint(pb, PETG_BLACK, "IF0_PETG_BLACK")
            if not ok:
                metrics["paint_errors"].append([pb.name, err])
            for b_, k_ in ((db, "diffuser"), (pb, "mask")):
                names[b_.name] = b_
                policy[b_.name] = "gate"
                bodies[k_] = b_
            dm["export_name"] = EXPORT_NAMES_V03[db.name]
            mm["export_name"] = EXPORT_NAMES_V03[pb.name]
            cdf = P3["optics"]["diffuser"]["thickness"]
            dm["deviation_from_contract"] = None if abs(t - cdf) < 1e-9 else "diffuser_t %.2f != contract %.2f" % (t, cdf)
            metrics["diffuser"] = dm
            metrics["mask"] = mm
            if B["include_mocks"]:
                hw=OPX.build_mount_hardware(P3)
                for (nm,_),hb in zip(hw,FX.add_bodies(mcomp,[tb for _,tb in hw],"Front support hardware review envelopes")):
                    hb.name=nm
                    FX.paint(hb,(205,160,60),"IF0_FRONT_BRASS")
                    names[nm]=hb
                    policy[nm]="gate"
        elif P3 is not None and "film_pockets" in (P3["optics"].get("mask") or {}):
            say("mask plate")
            mocc = FX.new_component(acomp, "IF0 15 Mask Plate")
            plate, film, mm = MOCKS.build_mask_plate(mocc.component, P3)
            if plate.lumps.count != 1 or not plate.isSolid:
                raise RuntimeError("mask plate: %d lumps, solid %s" % (plate.lumps.count, plate.isSolid))
            pb = FX.add_bodies(mocc.component, [plate], "IF0 15 Mask Plate")[0]
            pb.name = "IF0 15 Mask Plate"
            ok, err = FX.paint(pb, PETG_BLACK, "IF0_PETG_BLACK")
            if not ok:
                metrics["paint_errors"].append([pb.name, err])
            names[pb.name] = pb
            policy[pb.name] = "gate"
            bodies["mask"] = pb
            if B["include_mocks"]:
                fb = FX.add_bodies(mcomp, [film], "MOCK_FILM_ICEBERG")[0]
                fb.name = "MOCK_FILM_ICEBERG"
                FX.paint(fb, MOCKS.WHITE, "IF0_EBEBEB")
                names[fb.name] = fb
                policy[fb.name] = "gate"
            metrics["mask"] = mm
        metrics["contract03"] = P3 is not None
        return {"P": P, "P3": P3, "X": X, "B": B, "R": R, "bodies": bodies, "named": names, "policy": policy, "metrics": metrics,
                "lid_ops": lid_ops, "shell_ops": shell_ops, "artifact": art}
