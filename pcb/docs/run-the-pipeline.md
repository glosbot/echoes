# Run the pipeline

Status: not validated. Offline tests only; see pcb/README.md.

`pcbsys` wraps the tool commands exercised on the original author's machine, writes evidence and re-derives gate status on every read. For the current
command set run `pcbsys --help`; if this page and `--help` disagree, `--help` wins. Use the preamble in `../AGENTS.md`.

## Commands that only read

| Command | Shows | Starts KiCad |
| --- | --- | --- |
| `pcbsys status <D>` | run_state summary, limits id / valid / fresh, stage table, every gate and review with a reason | no |
| `pcbsys gate show <G> --design <D>` | one gate's status as JSON, recorded vs current input id; exit 0 only for PASS | no |
| `pcbsys review show <RG> --design <D>` | one review's status as JSON | no |
| `pcbsys tools` | resolved tool paths, `kicad-cli` commit, lock consistency | yes (`kicad-cli version`) |
| `pcbsys limits-validate --design <D>` | schema and rule validation of `01_limits/current.json` | no |
| `pcbsys limits-diff <old> <new>` | semantic diff of two limits files | no |
| `pcbsys preview verify <abs folder> --design <D>` | whether a preview folder equals its seal | no |

In `status` every line ends with a reason, for example `STALE recorded <12 hex> current <12 hex> inputs changed: [...]`
or `NOT_RUN no record`. The reasons say exactly what moved.

## Commands that write

| Command | Writes |
| --- | --- |
| `pcbsys limits --design <D> [--override k=v]` | `<D>/01_limits/<limits_id>.json`, `current.json`, export / diff reports (a same-content re-export reuses the bytes) |
| `pcbsys gate run <G> --design <D> [--timeout 900]` | `<D>/reports/gates/<stamp>_<G>/` and `run_state.json`; takes the writer lock |
| `pcbsys preview create --design <D> --name <stamp>_<review> [--native <dir>] -- <render cmd with {out}>` | a sealed preview folder and its seal record |
| `pcbsys preview checkout <abs preview> --design <D> [--to DIR]` | a disposable copy of `native/` for the KiCad GUI (git-ignored, never overwrites) |
| `pcbsys review record <RG> --design <D> --decision approved\|changes --by <name> --artifact <abs preview> --quote "<owner's words>"` | `<D>/reports/<stamp>_review_<RG>.json`; takes the lock |
| `pcbsys flow --design <D> [--route] [--out DIR]` | one run directory with `flow_record.json` (circuit, ERC, netlist, BOM, placement, DRC, renders; with `--route`: DSN, Freerouting, SES, routed checks) |
| `pcbsys parts-snapshot --design <D>` | `<D>/reports/parts_evidence_<stamp>.json` (public GETs to the supplier you configured in `fab_rules/parts_source.json`; exit 2 and nothing written when none is, see `your-own-fab-and-supplier.md`) |
| `pcbsys lib-import --supplier_pn PN ...` | `system/libs/fab/` (optional third-party converter easyeda2kicad, one supplier ecosystem, plus checks) |
| `pcbsys cad-roundtrip --family icefinder [--json] [--out FILE]` | nothing unless `--out`: read-only check of the placement data handed to CAD against the limits (`cad-pcb-round-trip.md`); exit 1 on a mismatch |
| `pcbsys step-cal` | `system/calibration/<stamp>_step_z.json` |

Notes:

- `gate run` and `gate show` exit 0 only for PASS and 1 for everything else: read FAIL, BLOCKED, STALE from the JSON.
  `review record`: 0 written, 4 written but STALE at birth, 1 refused. `preview create`: 0 sealed, 1 refused, nothing published.
- Path arguments resolve against the working directory: pass absolute paths.
- A preview's render command writes into `{out}` and must write `evidence/inputs_identity.json`. `--native` copies a
  KiCad project into `{out}/native/` as a self-contained project; a failed self-containment check publishes nothing.
  Any gate input that changes during the render refuses the preview.
- A flow run is evidence for iteration, not a gate record, and never writes into a design folder.

## The runner

`system/runner/pcbrun.py` is a thin resumable wrapper (README beside it): `state` (read-only), `iterate`
(presentation loop, unverified views), `verify` (the checkpoint), `preview`, `report` (regenerates the dashboard) and
the owner-record commands `decide` and `approvals` (`system/runner/APPROVALS.md`). It re-implements no check.
`NEEDS_DECISION` is a workflow label for a verified owner-decision-only case, never a gate status.

## Reference builds

`CapabilityDemoPCB/run_demo.py` and `TestBoard1LedPCB/build.py` run in the circuit venv outside `pcbsys`. A demo run
stales G0 for every design, and the test-board build replaces its generated output, so run them deliberately, from a
directory outside the repo (SKiDL writes logs into the working directory).

## Discipline

- Run `status` first in every session.
- Long runs in the background; stop a branch after the same error set repeats three times.
- Scratch output outside the repository root; keep durable evidence where the tool wrote it.
- In a revision worked by several agents, edit only files your set in `<D>/00_intent/change_manifest_<rev>.json`
  `ownership` names; an edit needed elsewhere goes back to the manager.
- Runs are short and checkpointed: one step, one validation, a short report, then a checkpoint.
