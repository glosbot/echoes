# Add a board

Status: not validated. Offline tests only; see pcb/README.md.

A board is a folder `pcb/<DesignId>/` beside `pcb/system/` (the engine finds designs by that location). This release
ships no design, only the two demo builds, so start from `CapabilityDemoPCB/` (a complete small flow) and from the
layout below. Paths are normative in `system/CONVENTIONS.md` 1.

## Folder layout

```text
pcb/<DesignId>/
  00_intent/            design_intent.md, cad_link.md, parts_research.md  (what and why; hand-written)
  01_limits/            <limits_id>.json + current.json (generated), pcb_side_inputs.json (hand-written)
  02_circuit/           SKiDL source (explicit supplier part numbers), generated schematic project, build/
  03_layout/            place.py, <DesignId>.kicad_pcb, .kicad_pro, .kicad_dru, critical_nets.json, route/
  04_checks/            parts_policy.json, electrical budget inputs, design-specific rule code
  05_tests/             design-specific tests
  06_exports/<RUN_ID>/  release package + manifest.json
  07_approval/          limits.*, safety.*, rationale.md (the approval pack)
  08_review_gate/       lines.json, annotations.json, dashboard.html (generated)
  reports/              gates/, seals/, previews/, decisions/ (all written by tools)
  flow.json             optional: the design's `pcbsys flow` file
  gates.json            optional: extra fingerprinted inputs for a built-in gate
  run_state.json        generated
```

## Steps

1. Write `00_intent/` first. Open decision items are markers the gates read (an open item blocks G1). Capture every
   requirement and dimension the owner gives, dated, in the intent: the intent is the single source of truth.
2. Put CAD numbers in a limits file (`01_limits/`), by an adapter (`cad-pcb-round-trip.md` shows the shipped one) or by
   hand, and run `pcbsys limits-validate --design <D>`. Name your own fab profile (`your-own-fab-and-supplier.md`).
3. Write the circuit in `02_circuit/` with explicit supplier part numbers (SKiDL selects nothing; G2 verifies every line
   against the fab's assembly eligibility rules).
4. Run `pcbsys flow --design <D>` into an empty output directory for fast iteration; run gates when the flow is clean.
5. Present each checkpoint as a sealed preview; wait for the owner's records.
6. Never edit `reports/`, `run_state.json` or `01_limits/<limits_id>.json` by hand.

Do not put another design's name, a person's name or a private path into a file you intend to publish; the repository's
leak scan will flag it.
