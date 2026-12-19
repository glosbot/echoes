# The review dashboard (`<D>/08_review_gate/dashboard.html`)

> **Status: not validated.** The generator's offline tests run (see the Status section of `pcb/README.md`); no
> dashboard was generated for a real design from this repository. This page is a summary written from the generator
> source (`review_report.py`, `dashboard_sections.py`); where it and the source disagree, the source wins.

One self-contained HTML page per design that a person opens from disk to catch up: what the design is, what is asked
of them, what was checked, what changed. Discussion happens outside the page. The page is derived status only: it
never records an approval, is never an input of a gate or a stage, and is never copied into a sealed preview. Owner
decisions are owner records (`APPROVALS.md`, `../../docs/owner-approval.md`).

## Generate it

```powershell
& $py -I -B -X utf8 "$PCB\system\runner\pcbrun.py" report --design <D>        # regenerate now; prints REVIEW_OK on success
```

`pcbrun verify` and `pcbrun preview` also regenerate it at the end of a run. The generator itself is
`review_report.py --design <D> [--out FILE] [--fragment FILE]`, run with the circuit venv Python (PyMuPDF renders the
schematic sheets; without it the sealed PNGs are embedded as they are). It writes through a temporary file and prints
`REVIEW_OK <path> (<n> KB)`. If `<REPO>/designs/registry.json` maps the design to a product page, the output goes
there and the old path keeps a redirect; this repository ships no such registry.

## Two layouts

The layout is chosen per design by `<D>/08_review_gate/dashboard.json`. No file, or `"layout": "full"`, gives the full
layout. A file that cannot be read or has an unknown value is an error; there is no fallback to the other layout.

### Full layout

Tabs, in order: **System architecture**, **Schematics** (with the parts explained and the circuit lines),
**Your decisions & validation**, **Review**, **PCB and Routing**, **Revisions**. A collapsible "Now working on" bar
sits under the tab bar.

It reads, and only reads, under `<D>/`:

| Input | Used for |
| --- | --- |
| `00_intent/change_manifest_r*.json`, `reports/revision_notes.json`, `reports/dashboard_revisions.json` | Revisions |
| `reports/*_review_r*_findings.json` | Review |
| the `pcbrun verify` run folders, sealed previews and their seals | gate status, schematic sheets, placement images |
| `reports/owner_questions.json`, `reports/decisions/` (through `approvals.derive_status`), `07_approval/safety.json` | Your decisions & validation |
| `reports/system_architecture.json`, `architecture_parts.json`, `battery_research.json`, `battery_cad_fit.json` | System architecture |
| `reports/schematic_progress.json`, `08_review_gate/annotations.json`, `08_review_gate/lines.json` | Schematics: part cards and circuit lines |
| `reports/pcb_progress.json`, `reports/placement/index.json` | PCB and Routing |
| `reports/workflow_log.json`, `reports/current_tasks.json` | workflow strip, "Now working on" |
| `reports/*cost_estimate*.md` | cost |

### Simple layout

`dashboard.json` with `"layout": "simple"` renders hand-written markdown instead. Keys: `tabs` (a list of distinct
keys from `architecture`, `connections`, `considerations`, `review`, `schematic`, `pcb`, `pcb_routing`, `revisions`;
default all, in that order), `content_dir` (design-relative, default `00_intent`), optional `title`, `revision`,
`now`, `state` (text fields `target`, `implemented`, `readiness`, `evidence_date`, `note`), `target_revision`,
`built_revision`, `order_readiness`, `diagram` (an SVG, PNG, JPEG or WebP inside the design) and `step_assets`
(per step tab, a list of `{label, path, note?}`). Paths must stay inside the design.

| Tab | Content under `content_dir` |
| --- | --- |
| Architecture, Connections, Considerations | `architecture.md`, `connections.md`, `considerations.md` |
| Review | `review_answer.md`, `implementation_plan.md`, `review_prompt.md` |
| Schematic, PCB design, PCB routing | `steps/schematic.md`, `steps/pcb.md`, `steps/pcb_routing.md` (the Schematic tab also carries the sheet viewer) |
| Revisions | the revisions ledger and change manifests, as in the full layout |

If `dashboard.json` names a target or built revision that contradicts `00_intent/active.json` or the build
artifacts' own binding, generation fails; the page does not show a label the evidence does not carry.

## Rules for whoever writes the inputs

- Never put a status, an approval or an owner quote into an input file; only owner records carry decisions.
- Keep discussion sketches (architecture, questions) apart from engineering evidence (gates, previews, seals).
- Placement images and cost figures are dated evidence; say when they were made.
