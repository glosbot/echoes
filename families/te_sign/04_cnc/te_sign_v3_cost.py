"""
TE Sign v3 — WOOD-COST model (PURE, adsk-free).

Design decision: there is **NO fixed dollar budget** — the optimization
target is the **SHEET COUNT** (how few whole sheets of each wood material the nest
consumes). This module turns the CNC nesting result (sheets per material) into that
sheet count plus an *informational* dollar estimate, and separately flags any
polycarb panel that is too big to transport (polycarb itself is not priced here).

A dollar budget is OPT-IN: `WOOD_BUDGET_USD` defaults to `None` (no verdict). Pass an
explicit `budget_usd=` to `cost_report` to re-enable the LOUD over/under verdict.
(An earlier fixed $200 target was retired.)

Pure Python: NO adsk, NO shapely, NO ezdxf. It consumes the exporter's `parts`
(for the polycarb transport check) and `nesting_sheets` (sheet counts per material)
and returns a report dict + prints a machine-readable `COST:{...}` line.

P0 discipline:
  * No silent fallback — an unknown/unpriced wood material RAISES.
  * The budget verdict is LOUD: on breach `cost_report(..., raise_on_breach=True)`
    RAISES; otherwise the report carries `over_budget: True` + a prominent flag and
    the printed `COST:` line says `verdict":"OVER_BUDGET"`.

!!! SHEET PRICES BELOW ARE ESTIMATES !!!  They are placeholders pending real
yard quotes. They are clearly marked and centralised here so ONE edit updates the
whole cost model + build book. Do not treat them as quotes.
"""
import json


# --------------------------------------------------------------------------- #
#  Budget (design choice)
# --------------------------------------------------------------------------- #
# No fixed dollar budget: the optimization target is SHEET COUNT.
# `None` => cost_report emits sheet counts + an informational $ estimate but NO
# over/under verdict. Pass an explicit budget_usd= to cost_report to re-enable one.
WOOD_BUDGET_USD = None
WOOD_BUDGET_BASIS = "total_fixture"


# --------------------------------------------------------------------------- #
#  Sheet prices — !!! ESTIMATES !!!  (need real supplier quotes)
# --------------------------------------------------------------------------- #
# Keyed by the exporter's Part.material string. USD PER FULL SHEET (a nesting run
# consumes whole sheets; the shop buys whole sheets). "polycarb" is $0 — it is
# treated as free stock, so it never touches the wood budget.
#
#   All wood stock is now ONE sheet size — 4x8 ft (1219.2 x 2438.4 mm), as of
#   2026-07-17. The plywood + birch-ply estimates were rescaled off the old 5x10
#   placeholders by area (4x8 / 5x10 = 0.64): plywood $120*0.64 ≈ $77 -> $80,
#   birch_ply $175*0.64 ≈ $112 -> $115. baltic_birch was already a 4x8 estimate.
#
#   "baltic_birch" : 3/4" Baltic-birch plywood, 4x8 ft (1219.2 x 2438.4 mm) — the
#                    layered wall boards.
#   "plywood"      : generic 3/4" shop plywood, 4x8 ft (1219.2 x 2438.4 mm) — back
#                    panel, panels_base holder.
#   "birch_ply"    : 3/4" BIRCH-VENEER plywood, 4x8 ft (1219.2 x 2438.4 mm) — the
#                    top design (the visible show face; 2026-07-17).
#   "polycarb"     : 1/4" polycarbonate, free stock — $0 to the wood budget.
#
# ESTIMATE VALUES (2026-07, placeholders):
SHEET_COSTS_USD = {
    "baltic_birch": 95.0,    # ESTIMATE — 3/4" Baltic-birch 4x8 sheet
    "plywood":      80.0,    # ESTIMATE — 3/4" plywood 4x8 sheet (was $120 5x10)
    "birch_ply":   115.0,    # ESTIMATE — 3/4" birch-veneer plywood 4x8 sheet (top design; was $175 5x10)
    "polycarb":      0.0,    # free stock — never a wood cost
}
# A machine + human reminder that the numbers above are not real quotes.
SHEET_COSTS_ARE_ESTIMATES = True

# The wood materials that count against WOOD_BUDGET_USD (polycarb excluded).
WOOD_MATERIALS = ("baltic_birch", "plywood", "birch_ply")

# Polycarb transport-size cap: a single polycarb panel bbox must fit through the
# door / on the truck. Default = a 4x8 sheet cut in HALF (1219 x 1219 mm) — the
# largest flat piece that can be moved. A panel bigger than this in BOTH axes gets a
# transport WARNING (it is not a cost — polycarb is free — but it must be flagged
# so the shop scores/splits it before delivery).
POLYCARB_MAX_TRANSPORT_MM = (1219.2, 1219.2)


# --------------------------------------------------------------------------- #
#  Sheet accounting
# --------------------------------------------------------------------------- #
def sheet_price_usd(material):
    """USD per full sheet for a material. RAISES on an unpriced material (P0: no
    silent fallback — an unknown wood material must not vanish from the budget)."""
    if material not in SHEET_COSTS_USD:
        raise ValueError(
            f"cost: material {material!r} has no sheet price in SHEET_COSTS_USD "
            f"(known: {sorted(SHEET_COSTS_USD)}). Add its ESTIMATE price.")
    return float(SHEET_COSTS_USD[material])


def _count_sheets(nesting_sheets):
    """Turn the exporter's `nesting_sheets` -> {material: sheet_count}.

    `nesting_sheets` is {material: [ ...one entry per sheet... ]} (each entry is a
    per-sheet placement list, or a per-group dict of them). Wall boards nest per
    cut-GROUP, so a material's value may be a dict {group: [sheets...]} — we sum
    the sheet count across groups. Anything list-like counts as len(); a dict of
    lists sums the inner lengths."""
    out = {}
    for material, sheets in (nesting_sheets or {}).items():
        if isinstance(sheets, dict):
            # per-group: {group_id: [placement_per_sheet, ...]}
            n = 0
            for _grp, grp_sheets in sheets.items():
                n += len(grp_sheets)
            out[material] = n
        else:
            out[material] = len(sheets)
    return out


# --------------------------------------------------------------------------- #
#  Polycarb transport-size check (a WARNING, not a cost)
# --------------------------------------------------------------------------- #
def _bbox_wh_mm(part):
    """(w, h) mm bbox of a part's cut polygon — uses the exporter Part.bbox_wh if
    present, else the shapely poly bounds."""
    if hasattr(part, "bbox_wh"):
        return part.bbox_wh
    x0, y0, x1, y1 = part.cut_poly.bounds
    return (x1 - x0, y1 - y0)


def polycarb_transport_warnings(parts, max_mm=POLYCARB_MAX_TRANSPORT_MM):
    """Return a list of {part_id, bbox_w_mm, bbox_h_mm} for every POLYCARB part
    that does NOT fit the transport cap in EITHER orientation. A panel that fits
    rotated 90 deg is fine (it can be laid the other way on the truck). Polycarb is
    $0, so this is a transport WARNING only, never a budget number."""
    mw, mh = float(max_mm[0]), float(max_mm[1])
    warns = []
    for p in parts:
        if getattr(p, "material", None) != "polycarb":
            continue
        w, h = _bbox_wh_mm(p)
        fits = ((w <= mw + 1e-6 and h <= mh + 1e-6) or
                (w <= mh + 1e-6 and h <= mw + 1e-6))
        if not fits:
            warns.append({"part_id": p.part_id,
                          "bbox_w_mm": round(float(w), 1),
                          "bbox_h_mm": round(float(h), 1)})
    return warns


# --------------------------------------------------------------------------- #
#  The cost report
# --------------------------------------------------------------------------- #
def cost_report(parts, nesting_sheets, budget_usd=WOOD_BUDGET_USD,
                sheet_costs_usd=None, polycarb_max_mm=POLYCARB_MAX_TRANSPORT_MM,
                raise_on_breach=False):
    """Wood-cost + budget verdict for the whole fixture.

    Args:
      parts:          the exporter's Part list (for the polycarb transport check).
      nesting_sheets: {material: sheets|{group: sheets}} — the nest result. Wood
                      sheet COUNTS come from here (whole sheets consumed).
      budget_usd:     the total-fixture wood budget (default $200).
      sheet_costs_usd: override the ESTIMATE per-sheet prices (default the module's).
      polycarb_max_mm: transport cap for the polycarb panels.
      raise_on_breach: if True, RAISE on a budget breach (the LOUD path the T8
                      config matrix / build book use); else the report just carries
                      `over_budget: True` + a prominent flag.

    Returns a report dict. Prints exactly one `COST:{...}` machine-readable line.
    """
    prices = dict(SHEET_COSTS_USD)
    if sheet_costs_usd:
        prices.update(sheet_costs_usd)

    counts = _count_sheets(nesting_sheets)

    lines = []          # per wood-material breakdown
    wood_total = 0.0
    polycarb_sheets = 0
    for material, n_sheets in sorted(counts.items()):
        if material not in prices:
            raise ValueError(
                f"cost: material {material!r} has no sheet price "
                f"(known: {sorted(prices)}). Add its ESTIMATE price.")
        unit = float(prices[material])
        if material == "polycarb":
            polycarb_sheets = n_sheets
            continue                    # $0 — never a wood cost
        subtotal = n_sheets * unit
        wood_total += subtotal
        lines.append({
            "material": material,
            "sheets": n_sheets,
            "unit_price_usd": round(unit, 2),
            "subtotal_usd": round(subtotal, 2),
            "price_is_estimate": SHEET_COSTS_ARE_ESTIMATES,
        })

    wood_total = round(wood_total, 2)
    # SHEET COUNT is the primary optimization metric.
    total_wood_sheets = sum(ln["sheets"] for ln in lines)

    # A dollar budget is OPT-IN. budget_usd=None => sheet-count mode, no $ verdict.
    if budget_usd is None:
        over_budget = False
        headroom = None
        verdict = "SHEETS_ONLY"
    else:
        over_budget = wood_total > float(budget_usd) + 1e-6
        headroom = round(float(budget_usd) - wood_total, 2)
        verdict = "OVER_BUDGET" if over_budget else "OK"

    transport_warnings = polycarb_transport_warnings(parts, polycarb_max_mm)

    report = {
        "total_wood_sheets": total_wood_sheets,   # primary optimization metric
        "wood_total_usd": wood_total,             # informational $ estimate
        "budget_usd": (None if budget_usd is None else float(budget_usd)),
        "budget_basis": WOOD_BUDGET_BASIS,
        "headroom_usd": headroom,
        "over_budget": over_budget,
        "verdict": verdict,
        "breakdown": lines,
        "prices_are_estimates": SHEET_COSTS_ARE_ESTIMATES,
        "polycarb_sheets": polycarb_sheets,
        "polycarb_cost_usd": 0.0,
        "polycarb_transport_warnings": transport_warnings,
        "polycarb_max_transport_mm": [float(polycarb_max_mm[0]),
                                      float(polycarb_max_mm[1])],
    }

    # One machine-readable line (P0: exactly one, deterministic key order).
    print("COST:" + json.dumps({
        "total_wood_sheets": total_wood_sheets,
        "wood_total_usd": wood_total,
        "budget_usd": (None if budget_usd is None else float(budget_usd)),
        "verdict": verdict,
        "over_budget": over_budget,
        "headroom_usd": headroom,
        "sheets": {ln["material"]: ln["sheets"] for ln in lines},
        "polycarb_cost_usd": 0.0,
        "polycarb_transport_warnings": len(transport_warnings),
        "prices_are_estimates": SHEET_COSTS_ARE_ESTIMATES,
    }, sort_keys=True))

    if over_budget:
        # A prominent human flag no matter what (only when a budget is set).
        print("!!! WOOD BUDGET BREACH !!! "
              f"wood ${wood_total:.2f} > budget ${float(budget_usd):.2f} "
              f"(basis {WOOD_BUDGET_BASIS}). Sheet prices are ESTIMATES — "
              f"confirm with your supplier before ordering.")
        if raise_on_breach:
            raise ValueError(
                f"WOOD BUDGET BREACH: wood ${wood_total:.2f} > budget "
                f"${float(budget_usd):.2f} (basis {WOOD_BUDGET_BASIS}). "
                f"Breakdown: {lines}. Prices are ESTIMATES.")

    return report


API_SUMMARY = """te_sign_v3_cost public API:
  SHEET_COSTS_USD        {material: usd_per_sheet}  (ESTIMATES — need real quotes)
  WOOD_BUDGET_USD = None (no fixed budget; optimize on SHEET COUNT)  BASIS "total_fixture"
  POLYCARB_MAX_TRANSPORT_MM = (1219.2, 1219.2)
  sheet_price_usd(material) -> usd (RAISES on an unpriced material)
  polycarb_transport_warnings(parts, max_mm=...) -> [ {part_id, bbox_w_mm, bbox_h_mm} ]
  cost_report(parts, nesting_sheets, budget_usd=None, sheet_costs_usd=None,
              polycarb_max_mm=..., raise_on_breach=False) -> report dict
      Primary metric: total_wood_sheets. budget_usd=None -> verdict "SHEETS_ONLY"
      (no $ verdict, dollars are informational); pass a budget_usd to re-enable the
      LOUD over/under verdict. polycarb $0 + transport flag. Prints one COST:{...} line.
"""
