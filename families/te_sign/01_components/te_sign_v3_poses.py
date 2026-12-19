"""
TE Sign - Runtime Poses (view-only layer repositioning).

This module repositions the physical layer OCCURRENCES for viewing WITHOUT
rebuilding any geometry. It is strictly a VIEW transform: it changes where each
layer occurrence sits (its `transform2`), never its geometry, dimensions, or the
cut list. Every layer built by te_sign_v3_model is its own sub-occurrence of the
"TE_Sign_v3" artifact component (see the Part A refactor), which is what makes
independent repositioning possible.

Two pieces:

  1. Pure pose math (`pose_offsets_mm`) — no adsk import, so it is testable
     outside Fusion. Given the preset, gap, isolate target, and per-layer manual
     Z sliders, it returns a {layer_id: (dx_mm, dy_mm, dz_mm)} map.
  2. adsk apply (`apply_pose`) — resets each layer occurrence to identity, then
     sets `transform2` to the pose translation (mm -> cm at the adsk boundary).
     Resetting to identity first means repeated poses do NOT accumulate.

Presets (Z tier per layer; dz_mm = tier*gap_mm + slider_in*25.4):
  Assembled     all tiers 0 (layers in their built positions)
  Exploded      back_panel 0, ribs 1, outer_wall 2, latch_guides 2,
                front_panel 3, top_design 4  -> dz = tier*gap_mm
  Fanned        same Z tiers + a small +X stagger (tier*gap_mm*FAN_XY_FRAC) so
                layers don't hide directly behind each other
  Isolate layer the chosen layer lifted 2*gap_mm in Z, all others 0

Design intent: intent.md (Runtime Poses section).
"""

MM_PER_IN = 25.4

# The physical layer occurrences, back-to-front. Order is also the tier basis.
# v3 adds panels_base (the polycarb holder recessed in the wall groove), sitting
# just below the top design; front_panel is the v2 solid polycarb (kept, but its
# tier now shares the panels_base tier since both live at the diffusion plane).
LAYER_IDS = [
    "back_panel", "ribs", "outer_wall", "panels_base", "front_panel",
    "top_design", "latch_guides",
]

# Explode/Fan Z tiers (physical stacking order; latch_guides share the wall tier).
POSE_TIERS = {
    "back_panel": 0,
    "ribs": 1,
    "outer_wall": 2,
    "latch_guides": 2,
    "panels_base": 3,
    "front_panel": 3,
    "top_design": 4,
}

# Manual per-layer Z-offset slider keys (INCHES); added on top of the preset.
POSE_DZ_KEYS = {lid: f"pose_dz_{lid}" for lid in LAYER_IDS}

PRESETS = ["Assembled", "Exploded", "Fanned", "Isolate layer"]

FAN_XY_FRAC = 0.15   # X stagger per tier as a fraction of gap (Fanned only)
ISOLATE_LIFT_TIERS = 2.0  # chosen layer rises 2*gap in Isolate


def pose_offsets_mm(preset, gap_in, isolate_layer, manual_dz_in):
    """Compute {layer_id: (dx_mm, dy_mm, dz_mm)} for a pose.

    preset:          one of PRESETS.
    gap_in:          spacing in inches (Exploded/Fanned/Isolate).
    isolate_layer:   layer id lifted in the "Isolate layer" preset.
    manual_dz_in:    {layer_id: inches} manual Z nudge, ADDED to the preset.

    Pure math (no adsk). Raises on an unknown preset or isolate target — no
    silent fallback.
    """
    if preset not in PRESETS:
        raise ValueError(f"Unknown pose preset {preset!r}; expected one of {PRESETS}")
    gap_mm = float(gap_in) * MM_PER_IN
    manual = manual_dz_in or {}

    out = {}
    for lid in LAYER_IDS:
        tier = POSE_TIERS[lid]
        dx = dy = dz = 0.0

        if preset == "Assembled":
            dz = 0.0
        elif preset == "Exploded":
            dz = tier * gap_mm
        elif preset == "Fanned":
            dz = tier * gap_mm
            dx = tier * gap_mm * FAN_XY_FRAC
        elif preset == "Isolate layer":
            if isolate_layer not in LAYER_IDS:
                raise ValueError(
                    f"Unknown isolate_layer {isolate_layer!r}; expected one of {LAYER_IDS}")
            dz = ISOLATE_LIFT_TIERS * gap_mm if lid == isolate_layer else 0.0

        # Manual slider nudge (inches -> mm), added on top of the preset base.
        dz += float(manual.get(lid, 0.0)) * MM_PER_IN
        out[lid] = (dx, dy, dz)
    return out


def pose_params_from_dict(p, defaults):
    """Extract pose params from a params dict, using schema defaults for missing
    keys. Returns (preset, gap_in, isolate_layer, manual_dz_in)."""
    preset = p.get("pose_preset", defaults.get("pose_preset", "Assembled"))
    gap_in = float(p.get("pose_gap_in", defaults.get("pose_gap_in", 8.0)))
    isolate = p.get("isolate_layer", defaults.get("isolate_layer", "top_design"))
    manual = {}
    for lid, key in POSE_DZ_KEYS.items():
        manual[lid] = float(p.get(key, defaults.get(key, 0.0)))
    return preset, gap_in, isolate, manual


# ---------------------------------------------------------------------------
# adsk apply (imported lazily so the pure math above stays import-safe).
# ---------------------------------------------------------------------------

def apply_pose(artifact_occ, offsets_mm, log=None):
    """Set each layer occurrence's transform2 to the pose translation.

    artifact_occ: the "TE_Sign_v3" OCCURRENCE (a root-context proxy). Its
                  `childOccurrences` are the layer occurrences AS ROOT-CONTEXT
                  PROXIES — Fusion only allows `transform2` overrides on a proxy
                  from the root component, so we must move the children through
                  the parent occurrence, not via the artifact component's native
                  `.occurrences` (that raises "transform overrides can only be
                  set on Occurrence proxy from root component").
    offsets_mm:   {layer_id: (dx_mm, dy_mm, dz_mm)} from pose_offsets_mm.

    Each occurrence is RESET to identity + its translation set fresh, so repeated
    poses do not accumulate and no timeline move features pile up. Returns the
    list of (layer_id, dz_mm) actually applied. Occurrences missing for enabled
    layers are reported (a disabled layer simply has no occurrence).
    """
    import adsk.core

    def _log(m):
        if log:
            log(m)

    children = artifact_occ.childOccurrences
    occ_by_name = {}
    for i in range(children.count):
        child = children.item(i)
        occ_by_name[child.component.name] = child

    applied = []
    for layer_id, (dx_mm, dy_mm, dz_mm) in offsets_mm.items():
        occ = occ_by_name.get(layer_id)
        if occ is None:
            continue  # layer disabled this build -> no occurrence to pose
        m = adsk.core.Matrix3D.create()  # identity: resets any prior pose
        m.translation = adsk.core.Vector3D.create(
            dx_mm / 10.0, dy_mm / 10.0, dz_mm / 10.0)
        occ.transform2 = m
        applied.append((layer_id, dz_mm))
    _log(f"TE Sign poses: applied {len(applied)} layer transforms")
    return applied


def find_artifact_component(root_comp, name="TE_Sign_v3"):
    """Find the existing TE_Sign artifact component under root by occurrence name.
    Returns (artifact_component, artifact_occurrence) or (None, None)."""
    for i in range(root_comp.occurrences.count):
        occ = root_comp.occurrences.item(i)
        if occ.component.name == name:
            return occ.component, occ
    return None, None
