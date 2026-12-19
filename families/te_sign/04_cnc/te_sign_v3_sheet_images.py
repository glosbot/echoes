"""
TE Sign v3 — LABELED PER-SHEET CUT IMAGES (offline, matplotlib Agg only).

A set of images showing all sheets to cut, with labels —
the pictures to pin on the shop wall. This module renders ONE high-DPI PNG per
STOCK SHEET of the ACTUAL shipped nest (the same placed polygons the nesting
SVGs / nesting_placements.json carry — NOT an independent re-pack), so an image
and its cut files always agree.

Given the `export()` return value (`te_sign_v3_cnc_export.export`), for every stock
sheet it draws:
  * the sheet outline with its mm dimensions + mm ruler ticks,
  * every piece's REAL cut outline at its nested position / rotation (the packer's
    own transform — true-shape polygon for polycarb + Baltic birch, reconstructed
    from the greedy bbox transform for plywood / birch-ply),
  * a per-piece fill colored by layer-kind, with a legend of the kinds on the sheet,
  * EVERY piece labeled with its part_id (label rotated ALONG a thin strip so it
    stays on its board; white halo box so it reads over any fill),
  * a title line: material, thickness, sheet dims, sheet utilization %, seam, date.

Deterministic filenames, GLOBAL cut order (material order == the manifest /
material-schedule order; sheets 1..n within a material), zero-padded:
    sheet_images/cut_sheet_<NN>_<material>.png

100% offline. matplotlib Agg backend, no Fusion. Loud (raises) on a degenerate /
missing placement (P0: no silent fallback)."""
import datetime
import math
import os

import matplotlib
matplotlib.use("Agg")                                   # headless, offline
import matplotlib.pyplot as plt                          # noqa: E402
from matplotlib.patches import Polygon as MplPolygon, Rectangle  # noqa: E402
from shapely import affinity                             # noqa: E402

import te_sign_v3_cnc_export as ex                       # noqa: E402


# Distinct fill per layer_kind (single source for the CNC layout renders).
LAYER_COLORS = {
    "back":          "#8ecae6",
    "back_brace":    "#219ebc",
    "holder":        "#ffb703",
    "holder_splice": "#fb8500",
    "top":           "#a3b18a",
    "panel":         "#cdb4db",
    "wall":          "#e07a5f",
}
_FALLBACK_COLOR = "#cccccc"

# Human labels for the legend (a shop reader, not a coder).
LAYER_LABELS = {
    "back":          "back panel",
    "back_brace":    "back brace",
    "holder":        "panels-base (holder)",
    "holder_splice": "holder splice",
    "top":           "top design",
    "panel":         "polycarb panel",
    "wall":          "wall board",
}

# Render tuning. Baltic birch packs many long thin boards tight, so it wants the
# higher DPI + along-axis labels (the prior art used 190; we go 220 there, 200
# elsewhere — every label must be readable when pinned on the wall).
DEFAULT_DPI = 200
DENSE_DPI = 220
DENSE_MATERIALS = frozenset({"baltic_birch"})

# The sheet's LONG side gets this many inches on the page (physical size caps the
# figure so a 4x8 sheet stays a printable poster and label points stay legible
# regardless of sheet size).
SHEET_LONG_IN = 15.0


# --------------------------------------------------------------------------- #
#  Placement -> the REAL placed outline (matches what the packer shipped)
# --------------------------------------------------------------------------- #
def placed_outline(part, placement):
    """The part's REAL cut outline at its nested position/rotation on the sheet.

    A true-shape placement (polycarb / Baltic birch) carries the actual placed
    shapely polygon at index 5 — we use it verbatim. A greedy bbox placement
    (plywood / birch-ply) is only (part_id, x, y, w, h); we reconstruct the placed
    outline the SAME way write_placements_json / _write_sheet_svg imply: rotate the
    cut_poly by the greedy 0/90, translate its bbox-min to the origin, then to
    (x, y). Loud on a degenerate outline (P0)."""
    poly = part.cut_poly
    if poly.is_empty or poly.area <= 1.0:
        raise ValueError(
            f"sheet image: part {part.part_id!r} has empty/degenerate cut_poly "
            f"(area {poly.area:.4g} mm^2)")
    if len(placement) >= 6 and placement[5] is not None:
        return placement[5]                              # true-shape placed polygon
    _pid, x, y, w, h = placement[0], placement[1], placement[2], placement[3], placement[4]
    ang = ex._greedy_rotation_deg(part, w, h)            # 0 or 90
    rp = ex._norm_rotated(poly, ang)                     # rotate about origin, bbox->0,0
    return affinity.translate(rp, x, y)


def _label_angle_deg(geom):
    """Angle (deg) of a part's long axis so a thin board's label runs ALONG it
    rather than spilling onto neighbours. Uses the minimum rotated rectangle;
    kept roughly upright."""
    try:
        mrr = geom.minimum_rotated_rectangle
        cs = list(mrr.exterior.coords)[:4]
    except Exception:
        return 0.0
    best_len, best_ang = -1.0, 0.0
    for i in range(4):
        (x0, y0), (x1, y1) = cs[i], cs[(i + 1) % 4]
        L = math.hypot(x1 - x0, y1 - y0)
        if L > best_len:
            best_len = L
            best_ang = math.degrees(math.atan2(y1 - y0, x1 - x0))
    if best_ang > 90:
        best_ang -= 180
    elif best_ang < -90:
        best_ang += 180
    return best_ang


def _draw_poly(ax, geom, facecolor, edgecolor="#222222", lw=0.7, alpha=0.9):
    """Draw a shapely Polygon/MultiPolygon (exterior filled; holes knocked out
    white) as matplotlib patches."""
    geoms = geom.geoms if geom.geom_type == "MultiPolygon" else [geom]
    for g in geoms:
        if g.is_empty:
            continue
        ax.add_patch(MplPolygon(list(g.exterior.coords), closed=True,
                                facecolor=facecolor, edgecolor=edgecolor,
                                linewidth=lw, alpha=alpha, joinstyle="round"))
        for interior in g.interiors:
            ax.add_patch(MplPolygon(list(interior.coords), closed=True,
                                    facecolor="white", edgecolor=edgecolor,
                                    linewidth=lw * 0.7, alpha=1.0))


# --------------------------------------------------------------------------- #
#  Flatten the shipped nest into the global CUT ORDER (== manifest / schedule)
# --------------------------------------------------------------------------- #
def material_cut_order(summary):
    """The material order the manifest / material-schedule use (first-seen in the
    part list, deduped). This is the GROUP-MAJOR / material cut order the global
    sheet numbering follows."""
    order = []
    for row in summary["meta"]["materials_summary"]:
        if row["material"] not in order:
            order.append(row["material"])
    return order


def _flatten_material_sheets(sheets):
    """A material's nesting_sheets entry -> a flat ordered list of per-sheet
    placement lists. A by_group dict is flattened in sorted group order (the SAME
    order write_placements_json uses), a plain list passes through."""
    if isinstance(sheets, list):
        return list(sheets)
    flat = []
    for gid in sorted(sheets):
        flat.extend(sheets[gid])
    return flat


def iter_sheets(summary):
    """Yield (global_index_1based, material, placements) for every stock sheet in
    the shipped nest, in the global cut order. `global_index` runs 1..N across all
    materials. Loud if a material in the schedule has no nesting entry (P0)."""
    nesting = summary["nesting_sheets"]
    flat = []
    for material in material_cut_order(summary):
        if material not in nesting:
            raise ValueError(
                f"sheet image: material {material!r} in the schedule has no "
                f"nesting_sheets entry (have {sorted(nesting)})")
        for placements in _flatten_material_sheets(nesting[material]):
            flat.append((material, placements))
    for k, (material, placements) in enumerate(flat, start=1):
        yield k, material, placements


def total_sheet_count(summary):
    """The number of stock sheets in the shipped nest (== the number of images
    this module writes). The completeness gate compares the produced PNG count to
    this."""
    n = 0
    for material in material_cut_order(summary):
        n += len(_flatten_material_sheets(summary["nesting_sheets"][material]))
    return n


# --------------------------------------------------------------------------- #
#  Filenames (deterministic, zero-padded global cut number)
# --------------------------------------------------------------------------- #
def sheet_image_filename(global_index, material):
    """Deterministic per-sheet PNG name: cut_sheet_<NN>_<material>.png."""
    return f"cut_sheet_{global_index:02d}_{material}.png"


# --------------------------------------------------------------------------- #
#  One sheet -> one PNG
# --------------------------------------------------------------------------- #
def _sheet_thickness_label(parts_on_sheet):
    """The distinct thickness label(s) present on a sheet, joined with '+' (a
    plywood/birch sheet is single-thickness now, but stay honest if it isn't)."""
    seen = []
    for p in parts_on_sheet:
        if p.thickness_label not in seen:
            seen.append(p.thickness_label)
    return "+".join(seen)


def render_sheet(summary, out_dir, global_index, n_total, material, placements,
                 generated_date, dpi=None):
    """Render ONE stock sheet to sheet_images/cut_sheet_<NN>_<material>.png.
    Returns the written path. Loud on an unknown placed part / degenerate outline
    (P0)."""
    parts_by_id = {p.part_id: p for p in summary["parts"]}
    seam_mode = summary["seam_mode"]

    # sheet dims: every part of a material shares the same stock sheet.
    parts_on_sheet = []
    for pl in placements:
        pid = pl[0]
        part = parts_by_id.get(pid)
        if part is None:
            raise ValueError(
                f"sheet image: placed part {pid!r} (sheet {global_index}, "
                f"material {material}) is not in the part list")
        parts_on_sheet.append(part)
    if not parts_on_sheet:
        raise ValueError(
            f"sheet image: sheet {global_index} ({material}) has no placements")
    sw, sh = parts_on_sheet[0].sheet_mm
    sw, sh = float(sw), float(sh)

    if dpi is None:
        dpi = DENSE_DPI if material in DENSE_MATERIALS else DEFAULT_DPI

    # Figure size: cap the sheet's LONG side to SHEET_LONG_IN inches (sheets are
    # portrait, sh >= sw), add a header band for the title + legend.
    long_mm = max(sw, sh)
    in_per_mm = SHEET_LONG_IN / long_mm
    body_w_in = sw * in_per_mm
    body_h_in = sh * in_per_mm
    header_in = 1.9
    fig_w = max(body_w_in, 7.0)
    fig_h = body_h_in + header_in
    fig, ax = plt.subplots(figsize=(fig_w, fig_h))

    # sheet outline.
    ax.add_patch(Rectangle((0, 0), sw, sh, fill=False,
                           edgecolor="#111111", linewidth=1.6, zorder=2))

    kinds_present = []
    total_part_area = 0.0
    for part, pl in zip(parts_on_sheet, placements):
        g = placed_outline(part, pl)
        total_part_area += part.area_mm2
        if part.layer_kind not in kinds_present:
            kinds_present.append(part.layer_kind)
        fc = LAYER_COLORS.get(part.layer_kind, _FALLBACK_COLOR)
        _draw_poly(ax, g, facecolor=fc)
        rp = g.representative_point()
        ang = _label_angle_deg(g) if material in DENSE_MATERIALS else 0.0
        ax.text(rp.x, rp.y, part.part_id, ha="center", va="center",
                fontsize=6.0, color="#111111", rotation=ang,
                rotation_mode="anchor", zorder=6,
                bbox=dict(boxstyle="round,pad=0.16", fc="white",
                          ec="#888888", lw=0.4, alpha=0.85))

    util = 100.0 * total_part_area / (sw * sh) if sw * sh > 0 else 0.0
    thickness = _sheet_thickness_label(parts_on_sheet)

    ax.set_xlim(-40, sw + 40)
    ax.set_ylim(-40, sh + 40)
    ax.set_aspect("equal")
    ax.set_xlabel("mm", fontsize=7)
    ax.tick_params(labelsize=6)
    ax.set_axisbelow(True)
    ax.grid(True, which="major", color="#e6e6e6", linewidth=0.4, zorder=0)

    # legend for the kinds actually on this sheet.
    handles = [MplPolygon([(0, 0)], facecolor=LAYER_COLORS.get(k, _FALLBACK_COLOR),
                          edgecolor="#222", label=LAYER_LABELS.get(k, k))
               for k in kinds_present]
    if handles:
        ax.legend(handles=handles, loc="upper left",
                  bbox_to_anchor=(0.0, 1.0), fontsize=6.5, frameon=True,
                  framealpha=0.9, ncol=min(len(handles), 3))

    # Full title per the deliverable spec, wrapped over two lines so it never
    # clips on a narrow portrait sheet (the tokens are identical to the one-line
    # form; the thickness/dims boundary becomes the line break).
    title_l1 = (f"TE Sign v3 — CUT SHEET {global_index} of {n_total} — "
                f"{material} {thickness}")
    title_l2 = (f"{ex.sheet_dual_label((sw, sh))} — utilization {util:.1f}% — "
                f"seam {seam_mode} — {generated_date}")
    subtitle = (f"{len(parts_on_sheet)} piece(s) on this sheet — REAL cut outlines "
                f"at nested position/rotation (the shipped nest) — 1:1 mm")
    fig.suptitle(title_l1 + "\n" + title_l2, fontsize=10.5, y=0.992)
    ax.set_title(subtitle, fontsize=7.5, color="#444444")

    sheet_dir = os.path.join(out_dir, "sheet_images")
    os.makedirs(sheet_dir, exist_ok=True)
    path = os.path.join(sheet_dir, sheet_image_filename(global_index, material))
    fig.tight_layout(rect=[0, 0, 1, 0.93])
    # metadata=... strips the PNG creation date so re-runs stay reproducible.
    fig.savefig(path, dpi=dpi, metadata={"Software": "te_sign_v3_sheet_images"})
    plt.close(fig)
    return path


# --------------------------------------------------------------------------- #
#  Public: render EVERY sheet
# --------------------------------------------------------------------------- #
def write_sheet_images(summary, out_dir, generated_date=None):
    """Render one labeled PNG per stock sheet of the shipped nest into
    out_dir/sheet_images/. Returns the sorted list of written paths (global cut
    order). Loud on any degenerate sheet (P0). The runner counts these against
    total_sheet_count(summary) in its completeness gate."""
    if generated_date is None:
        generated_date = datetime.date.today().isoformat()
    n_total = total_sheet_count(summary)
    paths = []
    for k, material, placements in iter_sheets(summary):
        paths.append(render_sheet(summary, out_dir, k, n_total, material,
                                  placements, generated_date))
    if len(paths) != n_total:
        raise ValueError(
            f"sheet images: wrote {len(paths)} PNG(s) but the nest has "
            f"{n_total} sheet(s) — count mismatch")
    return paths
