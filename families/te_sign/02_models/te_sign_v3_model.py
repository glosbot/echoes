"""
TE Sign Model (Assembler)

The TE iceberg sign as a full LED-fixture design. The palette shows exactly THREE
config cards (scrubbed 2026-07-03):

  1. "Generate — Parts & Layers"  the BIGGEST card. The single place to choose WHAT
     to generate and WITH WHICH params. Holds the global GT size, then every
     part/layer as its own sub-section: a `layer_enable` toggle (enable/disable)
     followed by that layer's generation params, ordered back-to-front (Sign Map →
     Back Panel + rear splice braces → Ribs → Outer Wall → Panels Base → Front
     Panels → Top Design → Latch Guides).
  2. "Live Pose Control"          VIEW-ONLY layer repositioning (presets + per-layer
     Z sliders). Reorders nothing, rebuilds nothing.
  3. "Build Book"                 one-press builder/CNC PDF generation controls.

Stack order + enable keys (DECIDED; v3 panels_base 2026-07-02):

  Sign Map (GT reference)  enable_sign            centerline map + GT annotations (z=0)
  Back Panel               enable_back_panel      3/4" plywood silhouette (+ rear braces)
  Internal Ribs            enable_ribs            2x2 subset on the back panel (default OFF)
  Outer Wall               enable_outer_wall      n x 3/4" layered birch, z 19.05->114.3 (n=5)
  Panels Base (Holder)     enable_panels_base     CNC holder recessed FLUSH in the wall groove
  Front Panels (polycarb)  enable_front_panel     11 cut polycarb panels in the holder rebates
  Top Design Layer         enable_top_design      3/4" opaque cut GLUED on the flush top
  Latch Guides             enable_latch_guides    side-latch position markers

PART A refactor (2026-07-02): each enabled physical layer builds into its OWN
sub-occurrence of the TE_Sign artifact component (component named by layer id).
That is what lets the Live Pose Control card reposition layers independently
WITHOUT rebuilding geometry. The Sign Map sketches stay in the artifact root
(they carry no solids).

PART B — Live Pose Control (2026-07-02): the pose card repositions the layer
occurrences for viewing only. Presets (Assembled/Exploded/Fanned/Isolate) +
per-layer manual Z sliders (inches). `pose_only=true` applies a pose to the
EXISTING build with NO clear and NO rebuild (fast); a normal Generate rebuilds
and then applies the current pose. See te_sign_v3_poses.py + the palette "Apply
Pose" button.

CARD STRUCTURE NOTE (schema is the contract): the per-layer enable toggles live
INSIDE the Generation card's `params` list as `layer_enable` entries (the palette
renders them as a section header + inline toggle). `LAYER_CARDS` below is the
single source of truth for the layer order, enable key, default, and section
title — get_model_schema() AND build_artifact's enable_defaults both read it, so
they can never drift.

(The former "03 Second Outline" layer was REMOVED — the polycarb sits directly
on the walls.) Physical layers derive their footprint from the outer silhouette
(te_sign_v3_outline_data), z-spans from te_sign_v3_stack, GT size from Global Config.

GT assets: 00_gt/. Design intent: intent.md
"""
import adsk.core, adsk.fusion, traceback, importlib
import os, subprocess, shutil, datetime

import base_model

# Component modules (dependency order: data/stack/common first, then layers).
import te_sign_v3
import te_sign_v3_stack
import te_sign_v3_outline_data
import te_sign_v3_outline
import te_sign_v3_layers_common
# Leaf geometry modules — imported by the layer modules below. They MUST be in the
# reload list too, else edits to them silently do NOT take effect in Fusion (importlib
# only reloads what's listed). Their omission is what masked the shapely bug on
# 2026-07-06: a stale cached `walls`/`fasteners` kept building the old wall. (audit fix)
import te_sign_v3_seams
import te_sign_v3_strokes
import te_sign_v3_trace_graph
import te_sign_v3_walls
import te_sign_v3_dowels
import te_sign_v3_fasteners
import te_sign_v3_back_panel
import te_sign_v3_outer_wall
import te_sign_v3_ribs
import te_sign_v3_panels
import te_sign_v3_panels_base
import te_sign_v3_top_design
import te_sign_v3_front_panel
import te_sign_v3_latch_guides
import te_sign_v3_poses
import te_sign_v3_build_book

for _m in (te_sign_v3, te_sign_v3_stack, te_sign_v3_outline_data, te_sign_v3_outline,
           te_sign_v3_layers_common, te_sign_v3_seams, te_sign_v3_strokes,
           te_sign_v3_trace_graph, te_sign_v3_walls, te_sign_v3_dowels,
           te_sign_v3_fasteners, te_sign_v3_back_panel, te_sign_v3_outer_wall,
           te_sign_v3_ribs, te_sign_v3_panels, te_sign_v3_panels_base, te_sign_v3_top_design,
           te_sign_v3_front_panel, te_sign_v3_latch_guides, te_sign_v3_poses,
           te_sign_v3_build_book):
    importlib.reload(_m)


# ---------------------------------------------------------------------------
# Single source of truth for the per-layer sub-sections of the Generation card.
# Each entry: (layer_id, section title, enable key, enable default, help text,
#              component class). The Generation card is assembled from this list
# (a `layer_enable` header + inline toggle, then the component's own params), and
# build_artifact's enable_defaults is derived from the SAME list — so the palette
# toggle, the schema, and the build enable-map can never drift.
#
# Order is BACK-TO-FRONT (viewer reads the stack bottom-up): the sign map (z=0)
# first, then the physical layers up to the top design + latch guides.
# ---------------------------------------------------------------------------
LAYER_CARDS = [
    ("sign", "Sign Map — GT centerline reference (z=0, no solids)",
     "enable_sign", True,
     "The 73-segment centerline map + GT dimension annotations. Not a printed part.",
     te_sign_v3.TeSignV3),
    ("back_panel", "Back Panel — 3/4\" plywood silhouette (+ rear splice braces)",
     "enable_back_panel", True,
     "CNC-cut plywood back panel; optional 2-piece split with rear splice braces (5x10 fit).",
     te_sign_v3_back_panel.TeSignV3BackPanel),
    ("ribs", "Internal Ribs — 2x2 lumber on the back panel (optional)",
     "enable_ribs", False,
     "2x2 stiffening ribs from the designer JSON selection. Default OFF (the holder replaces their role).",
     te_sign_v3_ribs.TeSignV3Ribs),
    ("outer_wall", "Outer Wall — 2x6 boards on edge (+ inner-top groove)",
     "enable_outer_wall", True,
     "2x6 perimeter wall on edge; cuts the inner-top groove the panels_base seats flush into.",
     te_sign_v3_outer_wall.TeSignV3OuterWall),
    ("panels_base", "Panels Base — CNC holder recessed flush in the wall groove",
     "enable_panels_base", True,
     "3/4\" ply holder (came strips + border ring) that seats the polycarb panels flush at the n-dependent flush plane (114.3 at n=5).",
     te_sign_v3_panels_base.TeSignV3PanelsBase),
    ("front_panel", "Front Panels — cut polycarb in the holder rebates",
     "enable_front_panel", True,
     "11 cut B48 polycarb panels seated top-flush in the holder rebates (v2 solid-sheet fallback if none).",
     te_sign_v3_front_panel.TeSignV3FrontPanel),
    ("top_design", "Top Design — opaque full-trace face glued on the flush top",
     "enable_top_design", True,
     "3/4\"+ opaque plywood cut of the full 73-segment artwork, covering the holder + panel seams.",
     te_sign_v3_top_design.TeSignV3TopDesign),
    ("latch_guides", "Latch Guides — side draw-latch position markers",
     "enable_latch_guides", True,
     "Marker-only positions where the side draw latches clamp the sandwich to the walls.",
     te_sign_v3_latch_guides.TeSignV3LatchGuides),
]


# ---------------------------------------------------------------------------
# Layers whose geometry depends on the wall_layer_count (n) stack. `n` is a
# GLOBAL param declared ONLY in outer_wall's schema (so the palette renders one
# row, not six). It must be INJECTED into every layer below, else the per-layer
# schema filter (compute_layer_params) drops it and the layer silently builds at
# the default n=5 — the gap #1/#3 misassembly bug this constant + the injection
# in compute_layer_params fix. A module-level constant (not a comment) so the
# routing test reads code.
STACK_DEPENDENT_LAYERS = frozenset({
    "back_panel", "panels_base", "top_design",
    "front_panel", "latch_guides", "outer_wall",
})

# Layers that share the SINGLE global seam line (jagged/vertical/horizontal).
_SEAM_MODE_LAYERS = frozenset({
    "back_panel", "panels_base", "top_design", "outer_wall",
})

# TWO-TIER fastening (chunk 3): the layers that CONSUME the fastener config and
# build coaxial holes/inserts. Every one MUST resolve the IDENTICAL Tier-2 cfg
# (base ring inset, count, screw length) so the coaxial base holes across the
# back panel + seat wall layers + panels_base border can never drift under a UI
# override. The keys below are injected into each so they never fall back to the
# fastener defaults independently. (back_panel + outer_wall cut the base-screw
# clearance holes; panels_base carries the blind Tier-2 insert pockets.)
_FASTENER_CONSUMING_LAYERS = frozenset({
    "back_panel", "outer_wall", "panels_base",
})
# Tier-2 fastener keys shared across the consumers (single source: the frozen
# FASTENER_DEFAULTS). base_screw_length_mm is injected separately (it tracks n).
_TIER2_SHARED_KEYS = (
    "base_fastener_count_per_half", "base_axis_inset_mm",
    "base_web_under_rebate_min_mm", "pb_rebate_width_mm",
    "base_screw_counterbore_mm",
)


def compute_layer_params(layer_id, cls, p, n, pb_defaults=None,
                         reconciled_groove_width_mm=None):
    """PURE (no Fusion) computation of the VALUE-only layer_params for one layer.

    Returns the dict passed to `cls.build(...)` for `layer_id`, built by:
      1. filtering the flat params `p` by the layer class's own schema keys, then
      2. injecting the GLOBAL / cross-layer params that are NOT in that layer's
         own schema (so the filter would otherwise drop them): the resolved wall
         `n`, the global `seam_mode`, the reconciled wall groove width, and the
         shared panels_base widths + polycarb values. (No dowel-spacing value —
         the retired knob is gone; dowels are the ≤3-per-piece lip-centerline rule.)

    Body- and z-dependent injections (holder_bodies, wall_bodies, top-design z0,
    latch z_top1) are NOT computed here — they need Fusion-built bodies and are
    added by the build loop. This function is the testable seam of the routing:
    it decides which params reach which layer WITHOUT a live build.
    """
    if pb_defaults is None:
        pb_defaults = te_sign_v3_panels_base.TeSignV3PanelsBase.get_defaults()

    layer_params = {k: v for k, v in p.items() if k in cls.get_param_keys()}

    # GLOBAL seam mode: not in any layer's own schema — inject into the split
    # layers so they all cut the SAME single seam line.
    if layer_id in _SEAM_MODE_LAYERS:
        layer_params["seam_mode"] = str(p.get("seam_mode", "custom"))

    # GLOBAL wall layer count (n): declared ONLY in outer_wall's schema. Inject
    # the RESOLVED, validated n into every stack-dependent layer so none of them
    # silently fall back to the default. (outer_wall already has n via its own
    # schema, but injecting the resolved value keeps them all identical.)
    if layer_id in STACK_DEPENDENT_LAYERS:
        layer_params["wall_layer_count"] = n

    # TWO-TIER fastening: inject the shared Tier-2 keys into EVERY fastener-
    # consuming layer so they all resolve the IDENTICAL base cfg (coaxial base
    # holes can never drift under a UI override). base_screw_length_mm TRACKS n
    # (recommended(2, n) = base_screw_stack_mm(n)+6.35; n=5 -> 101.6/4") UNLESS the
    # user explicitly overrode it in p.
    if layer_id in _FASTENER_CONSUMING_LAYERS:
        _fdefs = te_sign_v3_fasteners.get_defaults()
        for _tk in _TIER2_SHARED_KEYS:
            layer_params[_tk] = (p[_tk] if _tk in p else _fdefs[_tk])
        layer_params["base_screw_length_mm"] = (
            float(p["base_screw_length_mm"]) if "base_screw_length_mm" in p
            else te_sign_v3_stack.recommended_screw_length_mm(2, n))

    # Wall groove width driven from the panels_base border+clearance (they mate).
    if layer_id == "outer_wall" and reconciled_groove_width_mm is not None:
        layer_params["wall_groove_width_mm"] = reconciled_groove_width_mm

    # (Dowel placement is now the <=3-per-cut-piece rule in te_sign_v3_dowels; the
    # retired dowel_spacing_mm knob and its outer_wall injection are gone.)

    # front_panel: pass the LIVE panels_base widths (single source of truth) so
    # the panel seat/air-gap validates against the SAME strip/ledge/rebate the
    # holder built, plus the polycarb thickness (front_panel reads it via
    # kwargs.get and its schema does not declare it).
    if layer_id == "front_panel":
        layer_params["pb_strip_width_in"] = float(
            p.get("pb_strip_width_in", pb_defaults["pb_strip_width_in"]))
        layer_params["pb_rebate_width_in"] = float(
            p.get("pb_rebate_width_in", pb_defaults["pb_rebate_width_in"]))
        layer_params["pb_poly_thickness_mm"] = float(
            p.get("pb_poly_thickness_mm", pb_defaults["pb_poly_thickness_mm"]))

    # top_design: pass the panels_base strip + border widths so the opaque top
    # footprint covers the holder came strips + border ring + wall groove.
    if layer_id == "top_design":
        layer_params["pb_strip_width_in"] = float(
            p.get("pb_strip_width_in", pb_defaults["pb_strip_width_in"]))
        layer_params["pb_border_width_mm"] = float(
            p.get("pb_border_width_mm", pb_defaults["pb_border_width_mm"]))

    return layer_params


def _generation_card_params():
    """Params for the big 'Generate — Parts & Layers' card: the global GT size,
    then every layer as its own `layer_enable` sub-section + that layer's params.
    Pulls each layer's params from its component get_schema() (single source of
    truth for the param content) — this card only supplies the grouping."""
    params = [
        {"label": "Ground Truth Size — drives every layer (feet + inches). DEFAULT = 95% of the measured sign (6'9.75\" x 8'8\") so both seam halves fit a 4x8 sheet when nested at an angle. Measured GT = 6'9.75\" x 8'8\"; set those to build full-size.", "type": "header"},
        {"label": "Width (feet)", "key": "width_feet", "type": "int", "default": 6, "min": 0, "max": 30, "step": 1},
        {"label": "Width (inches)", "key": "width_inches", "type": "float", "default": 5.6625, "min": 0.0, "max": 11.75, "step": 0.25},
        {"label": "Height (feet)", "key": "height_feet", "type": "int", "default": 8, "min": 0, "max": 30, "step": 1},
        {"label": "Height (inches)", "key": "height_inches", "type": "float", "default": 2.8, "min": 0.0, "max": 11.75, "step": 0.25},
        # GLOBAL seam mode: ONE 3-way choice reshaping the WHOLE
        # fixture. All three split layers (back panel, panels_base holder, top
        # design) split along the SAME single seam line from this mode. Lives in the
        # GLOBAL section (near GT size) because it affects the whole fixture.
        {"label": "Seam mode — ONE global seam for the whole fixture (custom = manually-chosen designer seam; jagged = auto welded node-path; vertical/horizontal = straight center)",
         "key": "seam_mode", "type": "select",
         "options": ["custom", "jagged", "vertical", "horizontal"], "default": "custom"},
    ]
    for (_lid, title, enable_key, enable_default, help_text, cls) in LAYER_CARDS:
        # `layer_enable`: renders as a section header with an inline enable toggle
        # (the palette). The enable key is a first-class param so /api/generate and
        # the tests pick it up from the flat params list just like any bool.
        params.append({
            "label": title, "type": "layer_enable",
            "key": enable_key, "default": enable_default, "tip": help_text,
        })
        params.extend(cls.get_schema())
    return params


def _pose_card_params():
    """Params for the 'Live Pose Control' card (VIEW-ONLY repositioning)."""
    labels = {
        "back_panel": "Back panel dZ (in)",
        "ribs": "Ribs dZ (in)",
        "outer_wall": "Outer wall dZ (in)",
        "panels_base": "Panels base dZ (in)",
        "front_panel": "Front panel dZ (in)",
        "top_design": "Top design dZ (in)",
        "latch_guides": "Latch guides dZ (in)",
    }
    dz = [
        {"label": labels[lid], "key": te_sign_v3_poses.POSE_DZ_KEYS[lid], "type": "float",
         "default": 0.0, "min": -24.0, "max": 24.0, "step": 0.5}
        for lid in te_sign_v3_poses.LAYER_IDS
    ]
    return [
        {"label": "Live Pose Control — repositions layers for viewing only; does NOT change geometry or cut lists", "type": "header"},
        {"label": "Apply pose only (no rebuild)", "key": "pose_only", "type": "bool", "default": False},
        {"label": "Pose preset", "key": "pose_preset", "type": "select",
         "options": te_sign_v3_poses.PRESETS, "default": "Assembled"},
        {"label": "Pose gap (in) — Exploded/Fanned/Isolate", "key": "pose_gap_in", "type": "float",
         "default": 8.0, "min": 0.0, "max": 24.0, "step": 1.0},
        {"label": "Isolate layer (for Isolate preset)", "key": "isolate_layer", "type": "select",
         "options": list(te_sign_v3_poses.LAYER_IDS), "default": "top_design"},
        {"label": "Manual per-layer Z nudge (adds to preset)", "type": "header"},
        *dz,
    ]


def _build_book_card_params():
    """Params for the 'Build Book' card (one-press builder/CNC PDF)."""
    return [
        {"label": "Build Book — rebuild + extract data + compose the builder/CNC PDF", "type": "header"},
        {"label": "Export build book PDF (the palette 📘 BOOK button forces this on)",
         "key": "build_book", "type": "bool", "default": False},
        # Item 3 (S1) book cache: when BOOK is pressed and the existing TE_Sign
        # artifact was built from the SAME params (hash match), the rebuild is
        # SKIPPED and the book goes straight to render/compose. This escape hatch
        # forces a full rebuild even on a hash hit.
        {"label": "Force rebuild before book (ignore the params-hash cache)",
         "key": "force_rebuild", "type": "bool", "default": False},
    ]


def get_model_schema():
    # EXACTLY THREE cards (scrubbed 2026-07-03). The per-layer enable toggles live
    # inside the Generation card as `layer_enable` params (not one card per layer),
    # so WHAT-to-generate lives in one place. Pose + build book stay isolated.
    return {
        "model_name": "TE Sign V3",
        "components": [
            {"id": "generate", "name": "Generate — Parts & Layers",
             "enabled_by_default": True, "params": _generation_card_params()},
            {"id": "pose", "name": "Live Pose Control",
             "enabled_by_default": True, "params": _pose_card_params()},
            {"id": "build_book", "name": "Build Book",
             "enabled_by_default": True, "params": _build_book_card_params()},
        ],
    }


def _schema_defaults():
    """Flat {key: default} across every card (for pose param resolution)."""
    out = {}
    for comp in get_model_schema()["components"]:
        for prm in comp["params"]:
            if "key" in prm and "default" in prm:
                out[prm["key"]] = prm["default"]
    return out


# Item 3 (S1) book cache: attribute group/name on the TE_Sign occurrence's
# component that stores the params-hash of the LAST successful build. When BOOK is
# pressed with matching params + a valid artifact, the rebuild is skipped.
_CACHE_ATTR_GROUP = "Echoes_TeSignV3"
_CACHE_ATTR_HASH = "build_params_hash"
# SALT: bump this stamp whenever the BUILD CODE changes in a way that alters
# geometry, so a stale cache (same params, older code) is invalidated and forces a
# rebuild. Not tied to params — tied to the generator code version.
_CACHE_CODE_VERSION = "te_sign_v3_build_v5.0_2026-07-17_threequarter_birch"

# Keys that DO NOT affect the built geometry (pose = view-only; book/cache control
# = orchestration). Everything else in the flattened params participates in the
# geometry hash. Pose keys are pulled from te_sign_v3_poses so they can't drift.
_NON_GEOMETRY_KEYS = frozenset(
    {"pose_only", "pose_preset", "pose_gap_in", "isolate_layer",
     "build_book", "force_rebuild", "clear_before_gen", "model_id",
     "_progress", "wait", "timeout"}
    | set(te_sign_v3_poses.POSE_DZ_KEYS.values())
)


def _params_hash(p):
    """Stable hash of the GEOMETRY-affecting resolved params, salted with the code
    version stamp. Only keys that change the built solids participate (pose/book/
    orchestration keys are excluded). Used by the book cache to decide hit/miss."""
    import hashlib, json as _json
    geom = {k: v for k, v in p.items() if k not in _NON_GEOMETRY_KEYS}
    # Deterministic serialization (sorted keys, default=str for stray types).
    payload = _json.dumps(geom, sort_keys=True, default=str)
    payload = _CACHE_CODE_VERSION + "\x00" + payload
    # Fold in the GT JSON CONTENT so ANY GT edit (walls block, inserts points, the
    # seam) invalidates the book cache — the built geometry derives from this file,
    # not just the resolved params. This retires the force_rebuild-after-GT-edit
    # caveat. SOFT FALLBACK (the ONE acceptable one): if the GT file is unreadable
    # we salt with the code version only rather than crash a build over cache
    # salting — a missing/locked GT is the sign build's problem to report, not the
    # hash's.
    try:
        with open(te_sign_v3_seams._PB_JSON, "rb") as _f:
            gt_bytes = _f.read()
        payload += "\x00" + hashlib.sha256(gt_bytes).hexdigest()
    except Exception:
        pass
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class TeSignV3Model(base_model.BaseModel):
    def __init__(self, root_comp):
        super().__init__(root_comp)

    # ------------------------------------------------------------------
    # Book cache (item 3 / S1) helpers
    # ------------------------------------------------------------------
    def _read_cached_hash(self, artifact_comp):
        """Return the params-hash stored on the TE_Sign artifact component, or
        None if absent/unreadable."""
        try:
            attr = artifact_comp.attributes.itemByName(
                _CACHE_ATTR_GROUP, _CACHE_ATTR_HASH)
            return attr.value if attr else None
        except Exception:
            return None

    def _write_cached_hash(self, artifact_comp, hash_val):
        """Store the params-hash on the TE_Sign artifact component so a later BOOK
        press can detect a matching build and skip the rebuild."""
        try:
            artifact_comp.attributes.add(
                _CACHE_ATTR_GROUP, _CACHE_ATTR_HASH, str(hash_val))
            return True
        except Exception as e:
            self.app.log(f"Model: book-cache hash write skipped: {e}")
            return False

    def _write_built_meta(self, artifact_comp, built):
        """Persist the per-layer `res` metadata (the build-book needs it) as a JSON
        attribute so a book-cache HIT can reconstruct the `built` list from the
        live occurrences without rebuilding. Only the JSON-safe `res` dict + layer
        id + occurrence name are stored (bodies/occurrences are re-resolved live)."""
        import json as _json
        meta = []
        for (lid, occ, _bodies, z0, z1, res) in built:
            try:
                res_json = _json.loads(_json.dumps(res, default=str))
            except Exception:
                res_json = {}
            meta.append({"lid": lid, "occ_name": occ.component.name,
                         "z0_mm": z0, "z1_mm": z1, "res": res_json})
        try:
            artifact_comp.attributes.add(
                _CACHE_ATTR_GROUP, "built_meta", _json.dumps(meta))
            return True
        except Exception as e:
            self.app.log(f"Model: book-cache built-meta write skipped: {e}")
            return False

    def _collect_built_from_occurrences(self, artifact_occ, log):
        """Book-cache HIT: reconstruct the `built` list of
        (layer_id, layer_occ, bodies, z0_mm, z1_mm, res) tuples from the EXISTING
        child occurrences + the stored `built_meta` JSON, so _run_build_book can
        extract the same data it would from a fresh build."""
        import json as _json
        art_comp = artifact_occ.component
        # child occurrences by component name
        occ_by_name = {}
        children = artifact_occ.childOccurrences
        for i in range(children.count):
            ch = children.item(i)
            occ_by_name[ch.component.name] = ch
        # stored per-layer metadata
        meta = []
        try:
            attr = art_comp.attributes.itemByName(_CACHE_ATTR_GROUP, "built_meta")
            if attr and attr.value:
                meta = _json.loads(attr.value)
        except Exception as e:
            log(f"Model: BOOK_CACHE built-meta read failed: {e}")
        built = []
        for m in meta:
            lid = m.get("lid")
            ch = occ_by_name.get(m.get("occ_name") or lid)
            if ch is None:
                continue
            comp = ch.component
            bodies = [comp.bRepBodies.item(i) for i in range(comp.bRepBodies.count)]
            built.append((lid, ch, bodies, m.get("z0_mm"), m.get("z1_mm"),
                          m.get("res") or {}))
        return built

    # ------------------------------------------------------------------
    # Runtime pose (no-rebuild) path
    # ------------------------------------------------------------------
    def _apply_runtime_pose(self, artifact_occ, p, log):
        """Compute the current pose and apply it to the layer occurrences.
        artifact_occ is the TE_Sign OCCURRENCE (root-context proxy)."""
        defaults = _schema_defaults()
        preset, gap_in, isolate, manual = te_sign_v3_poses.pose_params_from_dict(p, defaults)
        offsets = te_sign_v3_poses.pose_offsets_mm(preset, gap_in, isolate, manual)
        applied = te_sign_v3_poses.apply_pose(artifact_occ, offsets, log=log)
        summary = ", ".join(f"{lid}:{dz:.1f}mm" for lid, dz in applied)
        log(f"Model: pose '{preset}' applied (gap {gap_in} in) -> {summary}")
        return preset, applied

    # ------------------------------------------------------------------
    # Build-book (one-press builder/CNC PDF) path
    # ------------------------------------------------------------------
    # All paths are derived from this model file's location (the family dir), so
    # the subprocess call is portable. Generated output (data JSON, renders, the
    # PDF and proofs) lands in <family>/out (gitignored).
    _MODEL_DIR = os.path.dirname(os.path.abspath(__file__))
    _FAMILY_DIR = os.path.normpath(os.path.join(_MODEL_DIR, ".."))
    _REPO_ROOT = _FAMILY_DIR            # cwd of the build-book subprocesses
    _OUT_DIR = os.path.join(_FAMILY_DIR, "out")
    _TMP_DIR = _OUT_DIR
    _RENDER_DIR = os.path.join(_OUT_DIR, "renders")
    # The composer + lint live in the family-local build-book tools dir.
    _BUILD_BOOK_DIR = os.path.join(_FAMILY_DIR, "04_build_book")
    _COMPOSER = os.path.join(_BUILD_BOOK_DIR, "te_sign_v3_compose_build_book.py")
    _LINT = os.path.join(_BUILD_BOOK_DIR, "te_sign_v3_book_lint.py")
    _PDF_OUT = os.path.join(_TMP_DIR, "te_sign_v3_build_book.pdf")
    _PROOF_DIR = os.path.join(_TMP_DIR, "te_sign_v3_build_book_proofs")

    def _export_build_book_render(self, log):
        """Set an orthographic top-down camera on the assembled fixture, fit,
        and save a pictorial PNG for the cover. Returns the PNG path or None."""
        try:
            os.makedirs(self._RENDER_DIR, exist_ok=True)
            vp = self.app.activeViewport
            cam = vp.camera
            cam.isSmoothTransition = False
            cam.cameraType = adsk.core.CameraTypes.OrthographicCameraType
            # Iso-ish pictorial (front-top-right) so the stack reads as 3D.
            cam.eye = adsk.core.Point3D.create(-120.0, -180.0, 260.0)
            cam.target = adsk.core.Point3D.create(104.0, 132.0, 9.0)
            cam.upVector = adsk.core.Vector3D.create(0, 0, 1)
            vp.camera = cam
            vp.fit()
            path = os.path.join(self._RENDER_DIR, "te_sign_v3_build_book_cover.png")
            vp.saveAsImageFile(path, 1600, 1200)
            if os.path.isfile(path):
                log(f"Model: build-book render saved -> {path}")
                return path
        except Exception as e:
            log(f"Model: build-book render skipped: {e}")
        return None

    # Fixed iso camera for the build-book renders (cover + steps + exploded).
    # Set eye/target/up EXPLICITLY — the ViewOrientations preset silently no-ops
    # . Kept constant so the progressive step renders read
    # as one growing assembly.
    def _set_book_camera(self):
        vp = self.app.activeViewport
        cam = vp.camera
        cam.isSmoothTransition = False
        cam.cameraType = adsk.core.CameraTypes.OrthographicCameraType
        cam.eye = adsk.core.Point3D.create(-140.0, -200.0, 300.0)
        cam.target = adsk.core.Point3D.create(104.0, 132.0, 9.0)
        cam.upVector = adsk.core.Vector3D.create(0, 0, 1)
        vp.camera = cam

    # Assembly step order (back-to-front). Each step k shows layers 1..k.
    _STEP_LAYERS = ["back_panel", "ribs", "outer_wall", "panels_base",
                    "front_panel", "top_design", "latch_guides"]

    # Browser structure: named split-halves get their OWN
    # sub-occurrence within their layer, so each half is independently
    # hideable/showable. Splice/brace bodies (which bridge BOTH halves) are
    # left as direct bodies of the layer occurrence — only the named pieces
    # below get split out. front_panel's 11 panels ALL get their own
    # sub-occurrence; the front_panel occurrence itself is then naturally a
    # "group" containing all 11 as independently toggleable children.
    _SUB_OCC_BODY_NAMES = {
        "back_panel": {"BP_A", "BP_B"},
        "outer_wall": {"outer_wall_A", "outer_wall_B"},
        "panels_base": {"panels_base_A", "panels_base_B"},
        "top_design": {"top_design_A", "top_design_B"},
    }

    def _export_book_renders(self, log):
        """Generate the picture-book render set from the ASSEMBLED build via
        occurrence-visibility toggling (NO rebuild — layers are separate
        occurrences). Produces: a clean cover, 6 progressive assembly-step PNGs,
        and an exploded poster. Sign Map (GT reference) sketches are hidden so the
        renders read as clean solids. Leaves the design Assembled + all visible.

        Returns dict of produced paths. Degrades loudly (logs, no modal)."""
        out = {"cover": None, "steps": {}, "exploded": None, "layers": {}}
        # Captured state for the finally-restore (populated inside the try). The
        # restore MUST run even if a render throws mid-loop, or the design is left
        # with hidden sketches / hidden layers / exploded transforms.
        occ_by_name = {}
        saved_vis = []
        ident = adsk.core.Matrix3D.create()
        try:
            os.makedirs(self._RENDER_DIR, exist_ok=True)
            art_comp, art_occ = te_sign_v3_poses.find_artifact_component(
                self.root_comp, "TE_Sign_v3")
            if art_occ is None:
                log("Model: book renders skipped (no TE_Sign occurrence)")
                return out
            vp = self.app.activeViewport

            children = art_occ.childOccurrences
            for i in range(children.count):
                ch = children.item(i)
                occ_by_name[ch.component.name] = ch
            present = [l for l in self._STEP_LAYERS if l in occ_by_name]

            # Hide all sketches (Sign Map GT mesh/text + construction sketches),
            # remembering prior visibility to restore afterwards.
            def hide_sketches(comp):
                try:
                    sks = comp.sketches
                    for i in range(sks.count):
                        sk = sks.item(i)
                        saved_vis.append((sk, sk.isVisible))
                        sk.isVisible = False
                except Exception:
                    pass

            hide_sketches(art_comp)
            for ch in occ_by_name.values():
                hide_sketches(ch.component)

            for ch in occ_by_name.values():
                ch.transform2 = ident
                ch.isLightBulbOn = True

            # Cover: full assembled stack, clean.
            self._set_book_camera()
            vp.fit()
            self._set_book_camera()
            self.app.activeViewport.refresh()
            cover = os.path.join(self._RENDER_DIR, "te_sign_v3_build_book_cover.png")
            vp.saveAsImageFile(cover, 1600, 1200)
            if os.path.isfile(cover):
                out["cover"] = cover

            # Step renders: show layers 1..k.
            for k in range(1, len(present) + 1):
                shown = set(present[:k])
                for name, ch in occ_by_name.items():
                    ch.isLightBulbOn = (name in shown)
                self._set_book_camera()
                vp.fit()
                self._set_book_camera()
                self.app.activeViewport.refresh()
                p = os.path.join(self._RENDER_DIR, f"te_sign_v3_step_{k:02d}.png")
                vp.saveAsImageFile(p, 1400, 1050)
                if os.path.isfile(p):
                    out["steps"][k] = p

            # Per-layer isolated renders (CHUNK 3): one PNG per built layer with
            # every OTHER layer hidden, so the book's per-layer walk-through page
            # shows just that layer. Occurrences are still at identity here (the
            # exploded transform runs after this). The hero is the assembled cover
            # PNG above — this loop only isolates the individual layers.
            for name in present:
                ch = occ_by_name.get(name)
                if ch is None:
                    continue
                for other_name, other_ch in occ_by_name.items():
                    other_ch.isLightBulbOn = (other_name == name)
                self._set_book_camera()
                vp.fit()
                self._set_book_camera()
                self.app.activeViewport.refresh()
                lp = os.path.join(self._RENDER_DIR, f"te_sign_v3_layer_{name}.png")
                vp.saveAsImageFile(lp, 1400, 1050)
                if os.path.isfile(lp):
                    out["layers"][name] = lp

            # Exploded poster: lift each layer by its tier in Z (shared table —
            # single source of truth in te_sign_v3_poses.POSE_TIERS).
            for ch in occ_by_name.values():
                ch.isLightBulbOn = True
            gap_mm = 220.0
            for name, ch in occ_by_name.items():
                m = adsk.core.Matrix3D.create()
                m.translation = adsk.core.Vector3D.create(
                    0.0, 0.0, te_sign_v3_poses.POSE_TIERS.get(name, 0) * gap_mm / 10.0)
                ch.transform2 = m
            self._set_book_camera()
            vp.fit()
            self.app.activeViewport.refresh()
            poster = os.path.join(self._RENDER_DIR, "te_sign_v3_step_exploded.png")
            vp.saveAsImageFile(poster, 1500, 1400)
            if os.path.isfile(poster):
                out["exploded"] = poster

            log(f"Model: book renders saved (cover={bool(out['cover'])}, "
                f"steps={len(out['steps'])}, layers={len(out['layers'])}, "
                f"exploded={bool(out['exploded'])})")
        except Exception as e:
            log(f"Model: book renders failed: {e}")
        finally:
            # ALWAYS restore: Assembled (identity), all visible, sketches back.
            for ch in occ_by_name.values():
                try:
                    ch.transform2 = ident
                    ch.isLightBulbOn = True
                except Exception:
                    pass
            for sk, vis in saved_vis:
                try:
                    sk.isVisible = vis
                except Exception:
                    pass
            try:
                self._set_book_camera()
                self.app.activeViewport.fit()
                self.app.activeViewport.refresh()
            except Exception:
                pass
        return out

    @staticmethod
    def _find_system_python():
        """Locate a SYSTEM python (has reportlab + pypdfium2) to run the composer.
        Fusion's embedded python does NOT have reportlab. Lookup order: the
        ECHOES_PYTHON environment variable, then `python3`, `python`, `py` on PATH.
        NO silent fallback: returns None (the caller prints a clear error string
        and degrades loudly, never with a dialog) if nothing qualifies."""
        candidates = []
        env_py = os.environ.get("ECHOES_PYTHON")
        if env_py:
            candidates.append(env_py)
        for name in ("python3", "python", "py"):
            found = shutil.which(name)
            if found:
                candidates.append(found)
        seen = set()
        for exe in candidates:
            if not exe or exe in seen:
                continue
            seen.add(exe)
            # adsk.__file__ can be None inside Fusion's embedded interpreter, so
            # guard the whole abspath (hasattr is not enough — the attr exists
            # but is None). No silent fallback: if we can't locate Fusion's dir
            # we simply skip the "is this Fusion's own python" filter.
            adsk_file = getattr(adsk, "__file__", None)
            fusion_dir = os.path.dirname(os.path.abspath(adsk_file)) if adsk_file else ""
            # Skip anything living under the Fusion install (its embedded python).
            if fusion_dir and os.path.dirname(exe).startswith(fusion_dir):
                continue
            try:
                r = subprocess.run(
                    [exe, "-c", "import reportlab, pypdfium2"],
                    capture_output=True, timeout=30)
                if r.returncode == 0:
                    return exe
            except Exception:
                continue
        return None

    def _lint_build_book(self, py, data_path, compose_stdout, log):
        """Run the book LINT (te_sign_v3_book_lint.py) — re-read the data JSON + the
        composer's COMPOSE:{...} line and assert every count/number agrees (kills
        hardcode drift). Prints the LINT:{...} line. Loud, non-blocking."""
        if not os.path.isfile(self._LINT):
            print("BUILD_BOOK_LINT: lint script not found: " + self._LINT)
            return
        compose_json = None
        for line in compose_stdout.splitlines():
            if line.startswith("COMPOSE:"):
                compose_json = line[len("COMPOSE:"):]
        cmd = [py, self._LINT, "--data", data_path]
        if compose_json:
            cmd += ["--compose-json", compose_json]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=60,
                               cwd=self._REPO_ROOT)
            print("BUILD_BOOK_LINT_STDOUT:\n" + (r.stdout or ""))
            if r.stderr:
                print("BUILD_BOOK_LINT_STDERR:\n" + r.stderr)
            if r.returncode != 0:
                log("Model: build-book LINT FAILED (see stdout) — the book drifted "
                    "from the data JSON.")
            else:
                log("Model: build-book lint passed.")
        except Exception as e:
            print("BUILD_BOOK_LINT: subprocess exception: " + repr(e))
            log(f"Model: build-book lint exception: {e}")

    def _compose_build_book(self, data_path, render_path, log):
        """Shell out to the SYSTEM-python composer. Degrades LOUDLY (no modal):
        on any failure, the data JSON is already written and we print the exact
        one-line command to compose manually. Returns (composed, pdf_path)."""
        py = self._find_system_python()
        cmd = None
        if py is not None:
            cmd = [py, self._COMPOSER, "--data", data_path,
                   "--out", self._PDF_OUT, "--proof-dir", self._PROOF_DIR,
                   "--render-dir", self._RENDER_DIR]
            if render_path:
                cmd += ["--render", render_path]
        manual = ("MANUAL COMPOSE: python \"" + self._COMPOSER +
                  "\" --data \"" + data_path + "\" --out \"" + self._PDF_OUT +
                  "\" --proof-dir \"" + self._PROOF_DIR + "\"" +
                  f' --render-dir "{self._RENDER_DIR}"' +
                  (f' --render "{render_path}"' if render_path else ""))
        if py is None:
            print("BUILD_BOOK_COMPOSE: no system python with reportlab + pypdfium2 "
                  "found. Set the ECHOES_PYTHON environment variable to a python "
                  "executable that has them, or put python3/python/py on PATH.")
            print(manual)
            log("Model: build-book compose skipped (no system python w/ reportlab).")
            return False, None
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=180,
                               cwd=self._REPO_ROOT)
            print("BUILD_BOOK_COMPOSE_STDOUT:\n" + (r.stdout or ""))
            if r.stderr:
                print("BUILD_BOOK_COMPOSE_STDERR:\n" + r.stderr)
            if r.returncode == 0 and os.path.isfile(self._PDF_OUT):
                log(f"Model: build book composed -> {self._PDF_OUT}")
                # LINT (single-source drift guard): re-read the data JSON + the
                # composer's COMPOSE line and assert every count/number agrees.
                # Loud on failure; does not block opening the PDF.
                self._lint_build_book(py, data_path, r.stdout or "", log)
                return True, self._PDF_OUT
            print("BUILD_BOOK_COMPOSE: composer returned nonzero / no PDF.")
            print(manual)
            log("Model: build-book compose failed (see stdout).")
            return False, None
        except Exception as e:
            print("BUILD_BOOK_COMPOSE: subprocess exception: " + repr(e))
            print(manual)
            log(f"Model: build-book compose exception: {e}")
            return False, None

    def _run_build_book(self, artifact_comp, built, width_mm, height_mm, log,
                        seam_mode="jagged",
                        n=te_sign_v3_stack.WALL_LAYER_COUNT_DEFAULT):
        """Extract the data JSON, render the cover, compose the PDF. Prints a
        BUILD_BOOK:{...} machine line. Never raises out (degrades loudly).
        `n` (wall_layer_count) is threaded into the book so its n-DEPENDENT
        z-planes match the built layered wall."""
        info = {"data_json": None, "pdf": None, "composed": False,
                "render": None, "errors": []}
        try:
            generated_iso = datetime.datetime.now().isoformat(timespec="seconds")
            data, data_path = te_sign_v3_build_book.collect(
                self.app, artifact_comp, built, width_mm, height_mm, generated_iso,
                seam_mode=seam_mode, n=n)
            info["data_json"] = data_path
            info["part_count"] = data.get("part_count")
            info["rib_count"] = data.get("rib_cut_list", {}).get("count")
            info["segments"] = data.get("segment_cut_list", {}).get("count")
            log(f"Model: build-book data written -> {data_path} "
                f"(parts {info['part_count']}, ribs {info['rib_count']}, "
                f"segments {info['segments']})")
            # Full picture-book render set (clean cover + 6 assembly-step renders +
            # exploded poster) via occurrence visibility toggling — no rebuild.
            renders = self._export_book_renders(log)
            render_path = renders.get("cover") or self._export_build_book_render(log)
            info["render"] = render_path
            info["step_renders"] = len(renders.get("steps", {}))
            info["layer_renders"] = len(renders.get("layers", {}))
            info["exploded_render"] = bool(renders.get("exploded"))
            composed, pdf_path = self._compose_build_book(data_path, render_path, log)
            info["composed"] = composed
            info["pdf"] = pdf_path
        except Exception:
            tb = traceback.format_exc()
            print("BUILD_BOOK_ERROR:\n" + tb)
            log(f"Model: build-book extraction failed: {tb}")
            info["errors"].append("build_book extraction exception")
        import json as _json
        print("BUILD_BOOK:" + _json.dumps(info))
        return info

    def build_artifact(self, params):
        def log(msg):
            self.app.log(msg)

        p = vars(params) if hasattr(params, "__dict__") else params

        # Item 2: live progress + UI/server pump. The API server injects a
        # `progress(msg, pct)` callable into exec globals (item 1b) which stores
        # structured progress on the RUNNING job (pollable via /api/result). It is
        # NOT in scope inside build_artifact, so the exec/test payload passes it in
        # via params["_progress"]; if absent we fall back to a print shim
        # (PROGRESS: ... is teed into the job stdout by the server either way).
        # `progress()` also pumps adsk.doEvents() so the HTTP server keeps
        # accepting connections between the long native layer builds. Purely
        # additive — no geometry effect.
        _prog_cb = p.get("_progress") if isinstance(p, dict) else None

        def progress(msg, pct=None):
            if callable(_prog_cb):
                try:
                    _prog_cb(msg, pct)
                except Exception:
                    pass
            else:
                try:
                    print(f"PROGRESS: {msg}" + ("" if pct is None else f" ({pct:.0f}%)"))
                except Exception:
                    pass
            try:
                adsk.doEvents()   # yield to Fusion UI + the HTTP server thread
            except Exception:
                pass

        # --- POSE-ONLY runtime path: no clear, no rebuild -----------------
        if bool(p.get("pose_only", False)):
            try:
                artifact_comp, artifact_occ = te_sign_v3_poses.find_artifact_component(
                    self.root_comp, "TE_Sign_v3")
                if artifact_comp is None:
                    raise RuntimeError(
                        "no existing TE Sign build to pose — generate first")
                preset, applied = self._apply_runtime_pose(artifact_occ, p, log)
                try:
                    self.app.activeViewport.refresh()
                except Exception:
                    pass
                log(f'VERIFY:{{"pass": true, "pose_only": true, '
                    f'"preset": "{preset}", "layers_posed": {len(applied)}, "errors": []}}')
                return True
            except:
                # Print to STDOUT so the API job result captures it; NO modal
                # modal dialog (a modal blocks Fusion's main thread and wedges the
                # API server during automated runs).
                tb = traceback.format_exc()
                print("POSE_ONLY_ERROR:\n" + tb)
                log(f"Pose-only failed: {tb}")
                log('VERIFY:{"pass": false, "pose_only": true, "errors": ["pose_only exception"]}')
                return False

        # --- BOOK CACHE (item 3 / S1): skip the rebuild on a hash hit ----------
        # When BOOK is pressed (build_book=true) and NOT force_rebuild, and a valid
        # TE_Sign artifact already exists whose stored params-hash matches the
        # requested params, SKIP the full clear+rebuild and go straight to the book
        # render/compose/lint path against the existing occurrences. Any hash
        # mismatch / missing artifact / force_rebuild falls through to a normal
        # rebuild (which re-stamps the cache at the end).
        do_build_book_req = bool(p.get("build_book", False))
        force_rebuild = bool(p.get("force_rebuild", False))
        req_hash = _params_hash(p)
        if do_build_book_req and not force_rebuild:
            try:
                cached_comp, cached_occ = te_sign_v3_poses.find_artifact_component(
                    self.root_comp, "TE_Sign_v3")
            except Exception:
                cached_comp, cached_occ = None, None
            if cached_comp is not None:
                stored = self._read_cached_hash(cached_comp)
                if stored is not None and stored == req_hash:
                    progress("BOOK_CACHE: hit — skipping rebuild", 0.0)
                    log("BOOK_CACHE: hit (params-hash match) — reusing the existing "
                        "TE_Sign build; skipping clear+rebuild.")
                    print("BOOK_CACHE: hit")
                    # The build book always reflects the ASSEMBLED fixture; force
                    # Assembled on the existing occurrences before extracting.
                    try:
                        pose_p = dict(p)
                        pose_p["pose_preset"] = "Assembled"
                        for k in te_sign_v3_poses.POSE_DZ_KEYS.values():
                            pose_p[k] = 0.0
                        self._apply_runtime_pose(cached_occ, pose_p, log)
                    except Exception as e:
                        log(f"Model: BOOK_CACHE pose reset skipped: {e}")
                    width_mm, height_mm = te_sign_v3_stack.sign_size_mm(
                        p.get("width_feet", 6), p.get("width_inches", 5.6625),
                        p.get("height_feet", 8), p.get("height_inches", 2.8))
                    # Reconstruct the `built` layer list from the existing child
                    # occurrences so _run_build_book can extract per-layer data.
                    built = self._collect_built_from_occurrences(cached_occ, log)
                    log(f'VERIFY:{{"pass": true, "book_cache": "hit", '
                        f'"layers_built": {len(built)}, "errors": []}}')
                    self._run_build_book(
                        cached_comp, built, width_mm, height_mm, log,
                        seam_mode=str(p.get("seam_mode", "custom")),
                        n=p.get("wall_layer_count",
                                te_sign_v3_stack.WALL_LAYER_COUNT_DEFAULT))
                    try:
                        self.app.activeViewport.fit()
                    except Exception:
                        pass
                    return True
                else:
                    reason = ("no stored hash" if stored is None else "hash mismatch")
                    progress(f"BOOK_CACHE: miss ({reason}) — rebuilding", 0.0)
                    log(f"BOOK_CACHE: miss ({reason}) — full rebuild then book.")
                    print("BOOK_CACHE: miss")
            else:
                progress("BOOK_CACHE: miss (no existing build) — rebuilding", 0.0)
                log("BOOK_CACHE: miss (no existing TE_Sign build) — rebuild then book.")
                print("BOOK_CACHE: miss")

        # --- NORMAL build path (full clear + rebuild) ---------------------
        errors = []
        try:
            artifact_comp, is_assembly = self.start_generation("TE_Sign_v3")

            # Shared GT size (Global Config).
            width_mm, height_mm = te_sign_v3_stack.sign_size_mm(
                p.get("width_feet", 6), p.get("width_inches", 5.6625),
                p.get("height_feet", 8), p.get("height_inches", 2.8))
            log(f"Model: TE Sign GT {width_mm:.2f} x {height_mm:.2f} mm")

            # --- Sign Map (GT reference) — sketches live in artifact root ----
            if p.get("enable_sign", True):
                sign = te_sign_v3.TeSignV3(artifact_comp)
                sign_params = {k: v for k, v in p.items() if k in te_sign_v3.TeSignV3.get_param_keys()}
                result = sign.build(width_mm=width_mm, height_mm=height_mm, **sign_params)
                trace_sk = result["trace_sketch"]
                lines = trace_sk.sketchCurves.sketchLines
                if lines.count != result["segment_count"]:
                    errors.append(f"map: {lines.count} lines != {result['segment_count']} segments")
                else:
                    xs, ys = [], []
                    for i in range(lines.count):
                        for pt in (lines.item(i).startSketchPoint.geometry,
                                   lines.item(i).endSketchPoint.geometry):
                            xs.append(pt.x * 10.0)
                            ys.append(pt.y * 10.0)
                    if abs((max(xs) - min(xs)) - width_mm) > 0.1 or abs((max(ys) - min(ys)) - height_mm) > 0.1:
                        errors.append("map: drawn extents do not match GT size")
                    if abs(min(xs)) > 0.1 or abs(min(ys)) > 0.1:
                        errors.append("map: bottom-left not at origin")
                log("Model: Sign map built.")

            # --- Physical layers: each into its OWN sub-occurrence ------------
            layer_specs = [
                ("enable_back_panel", "back_panel", te_sign_v3_back_panel.TeSignV3BackPanel),
                ("enable_ribs", "ribs", te_sign_v3_ribs.TeSignV3Ribs),
                ("enable_outer_wall", "outer_wall", te_sign_v3_outer_wall.TeSignV3OuterWall),
                ("enable_panels_base", "panels_base", te_sign_v3_panels_base.TeSignV3PanelsBase),
                ("enable_front_panel", "front_panel", te_sign_v3_front_panel.TeSignV3FrontPanel),
                ("enable_top_design", "top_design", te_sign_v3_top_design.TeSignV3TopDesign),
                ("enable_latch_guides", "latch_guides", te_sign_v3_latch_guides.TeSignV3LatchGuides),
            ]
            # Per-layer enable defaults from the single source of truth
            # (LAYER_CARDS). Covers the sign map + every physical layer, keyed by
            # enable_* — same keys the Generation card's layer_enable params use.
            enable_defaults = {enable_key: enable_default
                               for (_lid, _title, enable_key, enable_default, _tip, _cls)
                               in LAYER_CARDS}

            # --- Resolve the GLOBAL wall layer count (n) ONCE ----------------
            # n is declared only in outer_wall's schema; every stack-dependent
            # layer must build against the SAME resolved+validated n (injected in
            # compute_layer_params). Loud on non-int / out of range (P0). (O1)
            n = te_sign_v3_stack._validate_wall_layer_count(
                p.get("wall_layer_count",
                      te_sign_v3_stack.WALL_LAYER_COUNT_DEFAULT))

            # --- O2: LOUD, PRE-geometry fastener/stack cross-validation -------
            # validate_fastener_configs raises (ValueError) on any breach of the
            # 10-row matrix (e.g. a 6" screw with n=6 can't reach the insert).
            # Skip ONLY when every fastener-consuming layer is disabled (nothing
            # to fasten). Overlay is generic/loop-based so a future fastener card
            # param just works. Row 10 (wood cost) is exporter-side -> None here.
            # Resolve panels_base_enabled BEFORE the validator (row 11 needs it;
            # it is also re-read below at its original site for top_z0 selection).
            panels_base_enabled = p.get(
                "enable_panels_base", enable_defaults["enable_panels_base"])
            _fastener_layers = ("enable_back_panel", "enable_top_design",
                                "enable_panels_base")
            if any(p.get(ek, enable_defaults[ek]) for ek in _fastener_layers):
                _cfg = te_sign_v3_fasteners.get_defaults()
                for _k in list(_cfg.keys()):
                    if _k in p:
                        _cfg[_k] = p[_k]
                # TWO-TIER (chunk 3): the base (Tier-2) screw length TRACKS n. The
                # frozen core gives the off-the-shelf stock length: Tier-2 =
                # base_screw_stack_mm(n)+6.35 (n=5 -> 101.6/4", n=6 -> 120.65/4.75").
                # Inject it into the validated
                # cfg UNLESS the user explicitly overrode base_screw_length_mm in p
                # (respect the override; the overlay loop above already applied it).
                if "base_screw_length_mm" not in p:
                    _cfg["base_screw_length_mm"] = \
                        te_sign_v3_stack.recommended_screw_length_mm(2, n)
                # Row 11: does the GT carry explicit designer insert points? A
                # non-empty _load_inserts_scaled(...) means the lip-layer screw path
                # runs through the panels_base border ring -> panels_base required.
                # (Placement itself is computed inside each consumer; the model only
                # supplies the solidity gate + the explicit/auto flag here.)
                _has_inserts = bool(te_sign_v3_fasteners._load_inserts_scaled(
                    width_mm, height_mm))
                # TWO-TIER: compute BOTH tier placements pre-geometry so the LOUD
                # validator can enforce row 14 (Tier-1<->Tier-2 >= 2*insert_od). The
                # placers are PURE (no Fusion) and consume the SAME seam the split
                # layers build from. Both consumers (walls/back_panel/panels_base)
                # re-derive these deterministically from the identical cfg, so what
                # we validate here IS what gets built.
                _seam = te_sign_v3_seams.get_seam_polyline(
                    str(p.get("seam_mode", "custom")),
                    sign_wh_mm=(width_mm, height_mm))
                _t1_placement = te_sign_v3_fasteners.place_fasteners(
                    width_mm, height_mm, _seam, n, cfg=_cfg)
                _t2_placement = te_sign_v3_fasteners.place_base_fasteners(
                    width_mm, height_mm, _seam, n, cfg=_cfg,
                    tier1_placement=_t1_placement)
                # validate_tier2=True: Tier-2 geometry IS built by the consumers, so
                # rows 12/13 (base engagement + insert-in-base solidity) MUST fire.
                # This means at n=6 the default Tier-1 6" screw legitimately FAILS
                # row 1 (the correct, documented behavior — flagged, NOT silenced).
                te_sign_v3_fasteners.validate_fastener_configs(
                    _cfg, n, wood_cost_usd=None,
                    panels_base_enabled=panels_base_enabled,
                    has_explicit_inserts=_has_inserts,
                    width_mm=width_mm, height_mm=height_mm, seam=_seam,
                    placement=_t1_placement, base_placement=_t2_placement,
                    validate_tier2=True)

            # Top-design z0. v3 (panels_base enabled): the top design sits FLAT on
            # the coplanar FLUSH plane (wall top == flush_top_z_mm(n); n=5 -> 146.05)
            # over the recessed panels_base + flush polycarb. v2 fallback (no
            # panels_base): on the proud v2 polycarb if present, else on the walls.
            panels_base_enabled = p.get("enable_panels_base", enable_defaults["enable_panels_base"])
            front_enabled = p.get("enable_front_panel", enable_defaults["enable_front_panel"])
            front_thk = float(p.get("front_panel_thickness_mm", te_sign_v3_stack.FRONT_PANEL_THICKNESS_MM))
            if panels_base_enabled:
                top_z0 = te_sign_v3_stack.top_design_v3_z0_mm(n)         # flush plane for n layers
            else:
                top_z0 = te_sign_v3_stack.top_design_z0_mm(front_thk if front_enabled else None)
            # v3.1: top design thickness is tunable (1"..1.5"); resolve+validate it
            # here so top_z1 (drives the latch-guide span) tracks the live param.
            top_thk = te_sign_v3_stack.top_design_thickness_mm(
                p.get("top_design_thickness_mm"))
            top_z1 = top_z0 + top_thk

            # BUG #2 FIX — reconcile the wall groove width with the panels_base
            # border. The groove the wall cuts MUST equal (border width + fit
            # clearance) so the border seats into it and the outer lip conceals it.
            # When panels_base is enabled we DRIVE the wall's groove width from the
            # panels_base params (overriding wall_groove_width_mm) so they can never
            # drift apart.
            pb_defaults = te_sign_v3_panels_base.TeSignV3PanelsBase.get_defaults()
            reconciled_groove_width_mm = None
            if panels_base_enabled:
                pb_border = float(p.get("pb_border_width_mm", pb_defaults["pb_border_width_mm"]))
                pb_fit = float(p.get("pb_fit_clearance_mm", pb_defaults["pb_fit_clearance_mm"]))
                reconciled_groove_width_mm = pb_border + pb_fit

            identity = adsk.core.Matrix3D.create()
            built = []
            # Total enabled physical layers, for the progress percentage.
            enabled_layers = [lid for (ek, lid, _c) in layer_specs
                              if p.get(ek, enable_defaults[ek])]
            n_layers = len(enabled_layers)
            done_layers = 0
            for enable_key, layer_id, cls in layer_specs:
                if not p.get(enable_key, enable_defaults[enable_key]):
                    continue
                progress(f"layer {done_layers + 1}/{n_layers}: {layer_id}",
                         (100.0 * done_layers / n_layers) if n_layers else None)
                # Each layer gets its own sub-occurrence of the artifact so the
                # runtime pose system can reposition it independently.
                layer_occ = artifact_comp.occurrences.addNewComponent(identity)
                layer_occ.component.name = layer_id
                comp = cls(layer_occ.component)
                # VALUE-only layer_params (schema filter + all global/cross-layer
                # injections: n, seam_mode, groove width, shared panels_base widths
                # + polycarb) computed by a PURE, testable
                # function. Body/z-dependent injections (holder/wall copies, top
                # z0, latch z_top1) are added below.
                layer_params = compute_layer_params(
                    layer_id, cls, p, n, pb_defaults=pb_defaults,
                    reconciled_groove_width_mm=reconciled_groove_width_mm)
                # BUG B (robust cut-to-fit): the polycarb panels are CUT to fit the
                # panels_base pocket. Copy the already-built panels_base body INTO
                # the front_panel component so it is an in-context cut tool. Both
                # layer sub-occurrences are identity-transformed children of the
                # artifact at build time, so component-space coords align — the copy
                # lands in world position. front_panel consumes + deletes the copy.
                holder_body_copies = None
                wall_body_copies = None
                if layer_id == "front_panel" and panels_base_enabled:
                    pb_built = next((b for (lid, _o, b, *_r) in built
                                     if lid == "panels_base"), None)
                    if pb_built:
                        # W3: the holder is SPLIT into
                        # panels_base_A + _B (uniform A/B names across all seam
                        # modes) — copy BOTH halves as in-context cut tools so each
                        # panel is cut-to-fit against A, B, AND the wall. The
                        # underside splices sit below the panel z-span, so they are
                        # NOT cut tools. copyToComponent wants an OCCURRENCE
                        # (pass layer_occ).
                        holder_halves = [
                            b for b in pb_built
                            if b.name in ("panels_base_A", "panels_base_B",
                                          "panels_base")]
                        if not holder_halves:            # unsplit fallback
                            holder_halves = [pb_built[0]]
                        holder_body_copies = [b.copyToComponent(layer_occ)
                                              for b in holder_halves]
                # B1: also copy the OUTER WALL body into the
                # front_panel component as a cut tool so each panel is subtracted by
                # the wall (panels↔wall = 0). Independent of panels_base being on.
                # Phase 2: the wall is SPLIT into outer_wall_A +
                # outer_wall_B — copy EVERY wall body so each panel is cut by BOTH
                # independent walls (panels↔wall = 0 for both). Back-compat: the
                # single-body wall case copies its one body.
                if layer_id == "front_panel":
                    wall_built = next((b for (lid, _o, b, *_r) in built
                                       if lid == "outer_wall"), None)
                    if wall_built:
                        wall_body_copies = [wb.copyToComponent(layer_occ)
                                            for wb in wall_built]
                # (groove width, front_panel pb_strip/rebate/poly, top_design
                # pb_strip/border are injected by compute_layer_params above.)
                if layer_id == "top_design":
                    # Body/z-dependent: the flush-plane z0 comes from a live n +
                    # panels_base presence, so it stays in the build loop.
                    layer_params["z0_mm"] = top_z0
                if layer_id == "latch_guides":
                    layer_params["z_top1_mm"] = top_z1
                if layer_id == "front_panel":
                    layer_params["holder_bodies"] = holder_body_copies
                    layer_params["wall_bodies"] = wall_body_copies
                res = comp.build(width_mm=width_mm, height_mm=height_mm, **layer_params)
                bodies = res.get("bodies") or ([res["body"]] if res.get("body") else [])
                if not bodies or any(b is None or not b.isSolid for b in bodies):
                    errors.append(f"{layer_id}: missing or non-solid body")
                    continue
                # Verify the layer's collective z-span against stack math (cm -> mm).
                # Bodies live in the sub-occurrence's component; at build time its
                # transform is identity, so component-space z == world z.
                z0_mm = min(b.boundingBox.minPoint.z for b in bodies) * 10.0
                z1_mm = max(b.boundingBox.maxPoint.z for b in bodies) * 10.0
                exp0, exp1 = res["z0_mm"], res["z1_mm"]
                if abs(z0_mm - exp0) > 0.5 or abs(z1_mm - exp1) > 0.5:
                    errors.append(
                        f"{layer_id}: z-span {z0_mm:.2f}..{z1_mm:.2f} != expected {exp0:.2f}..{exp1:.2f} mm")

                # Browser structure: move named split-halves (and, for
                # front_panel, all 11 panels) into their OWN sub-occurrence so
                # they're independently hideable/showable. Done AFTER the
                # z-span check above (which needs the ORIGINAL flat bodies),
                # and BEFORE storing to `built` (later layers — front_panel's
                # holder-copy step — read bodies out of `built` and need the
                # FRESH post-move references; moveToComponent invalidates the
                # pre-move ones, same staleness class as a BaseFeature body
                # after finishEdit).
                sub_names = self._SUB_OCC_BODY_NAMES.get(layer_id)
                if layer_id == "front_panel":
                    sub_names = {b.name for b in bodies if b.name.startswith("panel_P")}
                if layer_id == "outer_wall":
                    # The native layered wall emits per-layer-per-half (or, once the
                    # designer cut-groups land, per-group) bodies whose names vary
                    # with n and grouping — the old static {outer_wall_A/B} no longer
                    # exists. Split whatever wall bodies were actually built into
                    # their own sub-occurrences so each stays independently hideable.
                    sub_names = {b.name for b in bodies if b.name.startswith("wall_")}
                if sub_names:
                    fresh = te_sign_v3_layers_common.split_bodies_into_sub_occurrences(
                        layer_occ, sub_names)
                    bodies = [fresh.get(b.name, b) for b in bodies]

                built.append((layer_id, layer_occ, bodies, z0_mm, z1_mm, res))
                extra = ""
                if layer_id == "top_design":
                    extra = f" ({res['strip_count']} strips, clipped={res['clipped']})"
                elif layer_id == "ribs":
                    extra = f" (ribs: {', '.join(res['rib_ids'])})"
                elif layer_id == "latch_guides":
                    extra = f" ({res['count']} positions)"
                log(f"Model: {layer_id} occ built, z {z0_mm:.2f}..{z1_mm:.2f} mm{extra}")
                done_layers += 1
                # Item 2: pump after each layer completes so a poll between the
                # heavy layers (top_design combine-JOIN, front_panel cuts) sees
                # fresh progress and the server stays reachable.
                progress(f"layer {done_layers}/{n_layers} done: {layer_id}",
                         (100.0 * done_layers / n_layers) if n_layers else None)

            # --- CROSS-LAYER FLUSH ASSERTION (O1 / gap #1) --------------------
            # The coplanar flush plane is flush_top_z_mm(n): the wall top, the
            # panels_base top, and the front polycarb top MUST all land on it.
            # An isolated per-layer z-check can't catch a MIS-THREADED n (a layer
            # silently built at the default n while the wall used the real n), so
            # assert it at the MODEL level against the SAME resolved n. Uses the
            # measured world-z top each layer already recorded in `built`
            # (index 4). ~0.01 mm tolerance.
            flush_z = te_sign_v3_stack.flush_top_z_mm(n)
            _FLUSH_LAYERS = ("outer_wall", "panels_base", "front_panel")
            for (lid, _occ, _bodies, _z0, z1_meas, _res) in built:
                if lid in _FLUSH_LAYERS and abs(z1_meas - flush_z) > 0.01:
                    errors.append(
                        f"{lid}: top z {z1_meas:.3f} mm != flush plane "
                        f"{flush_z:.3f} mm for n={n} (cross-layer flush breach)")

            # --- Apply the current runtime pose at the end of the build -------
            # (Assembled by default -> identity transforms.) Poses are applied to
            # the layer occurrences via the TE_Sign occurrence's root-context
            # child proxies (see te_sign_v3_poses.apply_pose). For the build book we
            # FORCE Assembled so the render + measurements reflect the assembled
            # fixture, not a pose the user happened to leave selected.
            do_build_book = bool(p.get("build_book", False))
            pose_summary = "none"
            if built:
                pose_p = dict(p)
                if do_build_book:
                    pose_p["pose_preset"] = "Assembled"
                    for k in te_sign_v3_poses.POSE_DZ_KEYS.values():
                        pose_p[k] = 0.0
                preset, applied = self._apply_runtime_pose(self.artifact_occ, pose_p, log)
                pose_summary = preset

            ok = not errors
            log(f'VERIFY:{{"pass": {str(ok).lower()}, "layers_built": {len(built)}, '
                f'"pose": "{pose_summary}", "errors": {errors}}}')

            # --- Book cache stamp (item 3 / S1): on a SUCCESSFUL build, store the
            # params-hash + per-layer `res` metadata on the TE_Sign component so a
            # later BOOK press with the SAME params can skip the rebuild and go
            # straight to render/compose against these occurrences.
            if ok and built:
                self._write_cached_hash(artifact_comp, req_hash)
                self._write_built_meta(artifact_comp, built)
                log(f"BOOK_CACHE: stamped build hash {req_hash[:12]}… on TE_Sign.")

            # --- Build book: extract data + render + compose the PDF ----------
            if do_build_book:
                self._run_build_book(
                    artifact_comp, built, width_mm, height_mm, log,
                    seam_mode=str(p.get("seam_mode", "custom")),
                    n=p.get("wall_layer_count",
                            te_sign_v3_stack.WALL_LAYER_COUNT_DEFAULT))

            try:
                self.app.activeViewport.fit()
            except Exception as e:
                log(f"Model: viewport fit skipped: {e}")

            self.finish_generation()
            return ok

        except:
            # Print to STDOUT so the API job result carries the traceback; NO
            # modal dialog (it blocks the main thread and wedges the API).
            tb = traceback.format_exc()
            print("BUILD_ERROR:\n" + tb)
            log(f"Model Build Failed: {tb}")
            return False
