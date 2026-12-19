# Skill: reporting

A change is done when its verification result has been reported. The report is what
lets a person trust the work without redoing it.

## The five things every report states

1. **What was asked**, in one line.
2. **What changed**: files, parameters, geometry rules.
3. **What was verified**, with the evidence: the exact `VERIFY:` line, the command that
   produced it, test counts.
4. **What was not verified**, and why.
5. **What is open**: risks, assumptions, decisions waiting for the owner.

Template: [`../04_templates/work_report.md`](../04_templates/work_report.md).

## Evidence rules

| Rule | Example |
|---|---|
| Quote, do not paraphrase | `VERIFY:{"pass": true, "errors": []}` rather than "verification passed" |
| Name the command | `echoes verify hello_box` |
| Say which source it ran on | After the last edit, or before it |
| Give counts | "N offline tests passed" with the real N, not "tests pass" |
| Separate levels | Built / checks pass / rendered / reviewed / made / tested ([verification ladder](03_verification_design.md)) |
| Isolated is not full | "Isolated layer check passed; full verify passed afterwards" or "full verify not run" |
| Numbers with units | "base 60.00 × 40.00 × 30.00 mm" |
| Estimates are labelled | "kerf 0.15 mm `[EST]`, not measured" |

## Words that need evidence behind them

| Word | Only if |
|---|---|
| "verified" | A check ran after the last change and passed; say which |
| "fits" | A clearance or interference check ran; otherwise "designed to fit, with x mm clearance per side" |
| "printable" / "cuttable" | A DFM review exists; state what was measured and what was reasoned |
| "tested" | A physical test happened. A CAD check is a check |
| "no change to X" | X was compared with a baseline |
| "done" | Everything above, and the intent is in sync |

## Never

- Imply a check passed that did not run.
- Report the result of a run from before your last edit as current.
- Hide a failed attempt that changes what should be tried next.
- Leave out a tolerance you widened or a check you removed.
- Round a failure into a success ("mostly passes").

## Failed attempts

Record one when it changes a future decision:

| Field | Content |
|---|---|
| Tried | The approach, in one line |
| Result | How it failed |
| Evidence | The error, the number, the probe that showed it |
| Lesson | What to do instead |

If the lesson is general (a trap someone else will hit), propose adding it to the
family README or to the traps list in [`AGENTS.md`](../../AGENTS.md).

## Where a report goes

- **Always**: in your reply to the person, or in the pull request description. The
  contributing guide asks for the `VERIFY:` line there when Fusion output changed.
- **Design facts** (final numbers, status, new ground truth, deviations): into the
  family's `intent.md`. A report is a record of work; the intent is the record of the
  design.
- **A file**, if the person wants one: under the family's `out/` folder, which is
  gitignored. This repository defines no tracked location for work reports; do not
  invent one in the source tree.

## Length and form

- Lead with the result and the evidence. Method after.
- Short: a person should get the state in under a minute.
- Tables for parameters and measurements; one sentence per reason.
- Absolute clarity over completeness of narrative: no account of every step you took.

## A minimal good report

```
Change: lid clearance 0.2 -> 0.3 mm per side (hello_box), owner request.
Files: families/hello_box/intent.md, 01_components/hello_box.py, 02_models/hello_box_model.py
Offline: python -m unittest discover -s tests/driver -t .  -> all passed
Live:    echoes verify hello_box -> VERIFY:{"pass": true, "errors": []}   (run after the last edit)
Not verified: no physical print; clearance value is [D], not measured.
Open: none.
```

## Asking the owner

When you stop for a decision, give: the question in one line, the options, what each
costs (remake, material, time, look), and your recommendation. Then wait.
