# Owner approval model

Status: not validated. Offline tests only; see pcb/README.md.

Normative text: `system/CONVENTIONS.md` 4a (revision 2) and `system/runner/APPROVALS.md`. The "owner" is the person who
decides whether a board goes to fabrication. Agents prepare, check and present; they never approve.

## Principles

- An approval is a record bound to the owner's actual message. Silence, "looks good" or elapsed time is nothing.
- Approvable content is frozen, sealed and hashed (a sealed preview and the approval pack). Owner records live outside it,
  so writing a record never changes a hash of what was approved (no hash cycle).
- An accepted exception never changes a gate status: the row stays FAIL or BLOCKED.
- Electrical engineering choices may be delegated by the owner to the manager; each is recorded as the manager's
  decision under that delegation, never as the owner's quote and never as a waiver.

## The five record kinds

Written write-once to `<D>/reports/decisions/<stamp>_<kind>_<slug>.json`, only by `pcbrun decide <kind>`:

| Kind | Meaning |
| --- | --- |
| `sheet_ack` | the owner understood one schematic sheet at its identity (`.kicad_sch` sha256 plus a dependency fingerprint), or acknowledges it removed |
| `exception_accept` | the owner accepts one named non-PASS item (a budget row, a safety item, a finding group) with an explicit bound |
| `stage_approval` | the decision of one review gate (`RG-schematic`, `RG-placement`, `RG-layout`, `RG-prefab`); RG-prefab binds the approval pack copy |
| `fab_authorization` | one sealed package, quantity and variant may be ordered; placing the order stays a manual act |
| `withdrawal` | withdraws an earlier record (`supersedes` works on any) |

Each record carries `response_ref` (the transcript file and message id of the owner's message, plus the sha256 of its
text), the exact quote (the writer verifies it occurs unchanged in that message), an explicit scope, and the sealed
artifact (`seal_id`, `bundle_id`, preview purpose). A batch answer counts for exactly the sheets it names.

## Fictional example (not a real decision)

```json
{
  "schema_id": "echoes.pcb.owner_record",
  "schema_version": "1.0.0",
  "design_id": "ExampleBoardPCB",
  "kind": "sheet_ack",
  "record_id": "<sha256 of the record without this field>",
  "response_ref": {"transcript": "<session>.jsonl", "message_uuid": "00000000-0000-0000-0000-000000000000",
                   "message_sha256": "<sha256 of the message text>", "message_time": "2025-01-01T00:00:00Z"},
  "quote": "I have understood the power input sheet.",
  "scope": {"sheet": "02_power_input", "sch_sha256": "<sha256 of that .kicad_sch>"},
  "artifact": {"seal_id": "<seal id>", "bundle_id": "<bundle id>", "purpose": "owner_decision"}
}
```

The exact field list is the closed-world envelope described in `system/runner/APPROVALS.md`; this example is a
sketch for orientation, not a file the validator accepts. The real records are produced by `pcbrun decide` and are never
committed to a public repository: this repository ships no decision, review or seal record, and no design's
`reports/` folder.

## The approval pack and previews

`<D>/07_approval/` holds `limits.json|md` (generated from gate evidence), `safety.json|md` (the safety register, each
item with a `blocks` class: `fabrication | first_power | intended_use | none`) and `rationale.md` (hand-written
reasoning, never an owner quote or a decision status). An open `blocks: fabrication` item refuses RG-prefab and any order.

A preview's sealed `purpose` decides what it can answer: `diagnostic` (never answerable, labelled "DIAGNOSTIC - NOT FOR
APPROVAL"), `owner_decision` (its questions only), `stage_approval` (the review-gate decision).

## What an agent must never do

Write a quote or a `by: <owner>` it did not receive; record a review by hand; present a diagnostic preview for a
decision; describe an unimplemented record as existing; treat a failing gate as passed because the owner accepted it.
