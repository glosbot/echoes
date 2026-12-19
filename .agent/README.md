# Agent operating manual

This folder tells an agent how to work in this repository: how to get from a person's
intent to verified geometry, how to iterate cheaply, how to make the result
manufacturable, and how to report. [`AGENTS.md`](../AGENTS.md) at the repo root is the
short guide and wins on any conflict; this folder is the detail behind it.

Everything here names only commands, routes and helpers that exist in this repository.
Where something is not implemented, the file says so.

## The mental model in six lines

1. A design is a **family**: `families/<family>/` with `intent.md`, `01_components/`,
   `02_models/<id>_model.py`, `05_tests/verify_*.py`.
2. The **intent** says what the object must do. The code implements it. They never disagree.
3. You edit Python. A driver **inside Fusion** builds it. You never touch the Fusion window.
4. Every build goes into a **driver-owned scratch document**, never a person's document.
5. You prove geometry with **probes that run inside Fusion** and end in one
   `VERIFY:{"pass": ..., "errors": [...]}` line.
6. You report the exact `VERIFY:` line and what you did not test.

## Read in this order

| When | Read |
|---|---|
| Always, first | [`00_codex.md`](00_codex.md) (the laws, one page) |
| First session on a machine | [`01_operations/01_onboard_machine.md`](01_operations/01_onboard_machine.md) |
| Before any geometry work | [`03_skills/01_modelling_conventions.md`](03_skills/01_modelling_conventions.md), [`03_skills/02_sketch_and_feature_traps.md`](03_skills/02_sketch_and_feature_traps.md) |
| Before writing a check | [`03_skills/03_verification_design.md`](03_skills/03_verification_design.md) |
| Then | The operation that matches your task (table below) |

## Operations: end-to-end workflows

| Task | File |
|---|---|
| Set up a fresh machine | [`01_operations/01_onboard_machine.md`](01_operations/01_onboard_machine.md) |
| New design family from a brief | [`01_operations/02_new_family_from_brief.md`](01_operations/02_new_family_from_brief.md) |
| Change an existing design | [`01_operations/03_change_existing_design.md`](01_operations/03_change_existing_design.md) |
| A build or verify fails or hangs | [`01_operations/04_debug_failing_build.md`](01_operations/04_debug_failing_build.md) |
| Review a design for manufacturability | [`01_operations/05_dfm_review.md`](01_operations/05_dfm_review.md) |
| Prepare files for manufacture | [`01_operations/06_manufacturing_release.md`](01_operations/06_manufacturing_release.md) |

## Actions: atomic recipes with the exact command

| Need | File |
|---|---|
| Is the driver up; what is it doing | [`02_actions/01_health_and_queue.md`](02_actions/01_health_and_queue.md) |
| Which models exist; what are the parameters | [`02_actions/02_discover_models_and_schema.md`](02_actions/02_discover_models_and_schema.md) |
| Build a model in a scratch document | [`02_actions/03_build_in_scratch.md`](02_actions/03_build_in_scratch.md) |
| Run my own Python inside Fusion | [`02_actions/04_exec_payload.md`](02_actions/04_exec_payload.md) |
| Run a family's verify payload | [`02_actions/05_run_verify.md`](02_actions/05_run_verify.md) |
| Build one component alone (fast loop) | [`02_actions/06_isolated_component_build.md`](02_actions/06_isolated_component_build.md) |
| Bounding box, material/void probe, volume | [`02_actions/07_probe_geometry.md`](02_actions/07_probe_geometry.md) |
| Interference and clearance between bodies | [`02_actions/08_interference_and_clearance.md`](02_actions/08_interference_and_clearance.md) |
| Save a picture of the model | [`02_actions/09_render.md`](02_actions/09_render.md) |
| Read what a job printed or why it failed | [`02_actions/10_read_job_logs.md`](02_actions/10_read_job_logs.md) |
| List / create / close scratch documents | [`02_actions/11_scratch_documents.md`](02_actions/11_scratch_documents.md) |
| Export STEP / STL / flat patterns | [`02_actions/12_export_geometry.md`](02_actions/12_export_geometry.md) |
| Run tests that need no Fusion | [`02_actions/13_offline_tests.md`](02_actions/13_offline_tests.md) |

## Skills: know-how

| Topic | File |
|---|---|
| Family layout, units, naming, build order | [`03_skills/01_modelling_conventions.md`](03_skills/01_modelling_conventions.md) |
| Sketch planes, profiles, cuts that miss | [`03_skills/02_sketch_and_feature_traps.md`](03_skills/02_sketch_and_feature_traps.md) |
| What a probe proves; feature and neighbours | [`03_skills/03_verification_design.md`](03_skills/03_verification_design.md) |
| Iterating cheaply; what to re-check when | [`03_skills/04_iteration_and_budget.md`](03_skills/04_iteration_and_budget.md) |
| Fit, tolerance, clearance | [`03_skills/05_fit_tolerance_clearance.md`](03_skills/05_fit_tolerance_clearance.md) |
| DFM: FDM and resin printing | [`03_skills/06_dfm_printing.md`](03_skills/06_dfm_printing.md) |
| DFM: CNC router, sheet goods | [`03_skills/07_dfm_cnc_sheet.md`](03_skills/07_dfm_cnc_sheet.md) |
| DFM: laser cutting | [`03_skills/08_dfm_laser.md`](03_skills/08_dfm_laser.md) |
| Fasteners, inserts, dowels | [`03_skills/09_fasteners_and_inserts.md`](03_skills/09_fasteners_and_inserts.md) |
| Assemblies, mechanisms, assembly sequence | [`03_skills/10_assemblies_and_mechanisms.md`](03_skills/10_assemblies_and_mechanisms.md) |
| Writing and keeping a design intent | [`03_skills/11_design_intent.md`](03_skills/11_design_intent.md) |
| Reporting | [`03_skills/12_reporting.md`](03_skills/12_reporting.md) |

## Templates

| For | File |
|---|---|
| Taking a brief from a person | [`04_templates/design_brief_intake.md`](04_templates/design_brief_intake.md) |
| A DFM review | [`04_templates/dfm_review.md`](04_templates/dfm_review.md) |
| A work report | [`04_templates/work_report.md`](04_templates/work_report.md) |
| The README of a manufacturing release | [`04_templates/release_readme.md`](04_templates/release_readme.md) |
| A design intent | [`../templates/design_intent.md`](../templates/design_intent.md) (repo root) |

## The three reference families

| Family | Model id | Use it as the reference for |
|---|---|---|
| `families/hello_box` | `hello_box` | The whole loop in about 100 lines: intent, component, schema, verify payload. Builds in seconds |
| `families/te_sign` | `te_sign_v3` | A large layered CNC sheet-goods design: many bodies, isolated-layer verify, offline CNC export, cost, build book. Full build about eight minutes |
| `families/icefinder` | `icefinder_v0` | A multi-part enclosure built from imported base STEP parts plus deltas, with a hashed interface contract, mock hardware, motion and interference checks. Its drawer exists to test mechanism design and the agents' understanding of multi-stage assembly |

## Decision: which tool for which question

| Question | Use |
|---|---|
| Does the default model still build and pass? | `echoes verify <family>` |
| Does one parameter combination build? | `echoes generate <model_id> --set k=v` |
| Is this one feature where I think it is? | An `echoes exec --file` payload with probes ([07](02_actions/07_probe_geometry.md)) |
| Is pure math or data right (stack heights, nesting, schema sync)? | An offline test, no Fusion ([13](02_actions/13_offline_tests.md)) |
| Does it look right? | A render, after the probes pass ([09](02_actions/09_render.md)) |
| Why is nothing happening? | `echoes health`, then the queue ([01](02_actions/01_health_and_queue.md)). Never a retry loop |
