# IceFinder_v0

Parametric CAD family for a wearable pendant enclosure with a two-board PCB stack. Model id `icefinder_v0`.
Read `intent.md` first (purpose, assembly sequence, requirements, parameters, status).

Status: `echoes verify icefinder` passed in Fusion on Windows on 2026-12-15 against contract `4616af7f7e6f` (54 passing gates;
the checks are listed in `intent.md` section 8). One report-only item is open: at its lowest tolerance position the light board
overlaps the GNSS coax stand-in by 2.31 mm³; this is not a gate. R1 has a stated exception (clear diffuser), R4, R7 and R8
diverge from the requirements and R9 and R11 remain open; nothing is printed or fit-approved.

## Layout

| Path | Content |
| --- | --- |
| `00_base_parts/` | ten base STEP solids (sanitised headers) and `manifest.json` with their sha256 |
| `00_contract/` | contract generator (`make_contract.py` -> `make_contract_v03.py`), the structural schema, `inputs/` (data-only board and study inputs) |
| `01_components/` | geometry and plan modules (layout plan, Lid/shell deltas, optics, PCB mocks, checks, focus list) |
| `02_models/icefinder_v0_model.py` | assembler and `get_model_schema()` |
| `05_tests/` | offline tests, session/operator (public Echoes client), `verify_icefinder.py` |

Generated, gitignored state lives in `out/`.

How this family and its two boards exchange measurements and placement: [`pcb/docs/cad-pcb-round-trip.md`](../../pcb/docs/cad-pcb-round-trip.md).

## Offline checks

Python 3.10+ with `numpy` and `jsonschema`:

    python -B -X utf8 05_tests/derive_base_poses.py        # writes 00_contract/base_import.json from the base STEP files
    python -B -X utf8 00_contract/make_contract.py         # contract 0.4 + cad_plan_v03.json
    python -B -X utf8 05_tests/test_icefinder_v0_layout.py
    python -B -X utf8 05_tests/test_icefinder_v0_build_offline.py
    python -B -X utf8 05_tests/test_icefinder_v0_contract03.py
    python -B -X utf8 05_tests/test_icefinder_v0_focus.py
    python -B -X utf8 05_tests/test_icefinder_v0_snapshot_binding.py

## Live (Fusion)

    echoes verify icefinder

Or press **Build** in the panel (one click; it runs this same payload, several minutes). The plan snapshots in
`00_contract/snapshots/` ship with the repository; re-run `python -B -X utf8 05_tests/make_verify_snapshots.py` (host side,
needs numpy) only after changing the layout, contract or board inputs: the build refuses stale snapshots and names it.

The driver's generic Generate (`echoes generate icefinder_v0`) does not build this family; it fails with a message that
names `echoes verify icefinder`.

Or drive it step by step with `05_tests/icefinder_v0_operator.py ensure-doc|build|checks` (add `--dry-run` to only write
and compile the job payloads). There is no STEP export for contract 0.4: `export` stops with "EXPORT NOT AVAILABLE" and exit
code 2, because its manifest predates the contract. The operator uses a dedicated document named `IceFinder_v0_scratch` and never touches another
document. Its document guard accepts a document only when it carries the owner token and the driver's mark
(`echoes_driver/created_by_driver`), and stops if Fusion does not activate it; a document made by an older copy of the operator
has no mark and is refused, so run `ensure-doc` again.

## Data files

`00_contract/base_reference.json` and `00_contract/inputs/*.json` are data-only inputs (numbers and studies, no tool projects). All paths
stored in generated files are relative to this folder, so the contract hash is the same on every machine; keep LF line endings
(the hashes cover the bytes). `00_contract/snapshots/` holds the offline plan snapshots read by `verify_icefinder.py`; rerun
`05_tests/make_verify_snapshots.py` after any change to the layout, contract or board inputs. If you change a base STEP or a data input,
rerun `derive_base_poses.py`, `make_contract.py` and `make_verify_snapshots.py` in that order, then the tests.
`05_tests/fixtures/session/` holds recorded operator results used by the component-focus test when no live results exist in `out/`.
