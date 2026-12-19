# Skill: writing and keeping a design intent

The rules are in [`docs/design-intent.md`](../../docs/design-intent.md) and the
skeleton in [`templates/design_intent.md`](../../templates/design_intent.md). This file
is how to apply them while working.

## What the intent is for

An agent can produce geometry fast. It cannot know which dimension was measured on a
real part, which was the owner's wish, and which was a convenient default. The intent
keeps that next to the design, so a later change does not quietly undo a measured fit.
A person should be able to read it months later and find the truth without the code.

## Provenance tags

| Tag | Meaning | Who may change it |
|---|---|---|
| `[GT]` | Ground truth: measured on a real object, or stated by the design's owner | Only the owner, with a new measurement or decision |
| `[D]` | Designer default: a reasoned choice | Anyone, with a reason |
| `[EST]` | Estimate standing in for a measurement not yet taken | Replace with `[GT]` when measured |

Families may add tags for other sources (`icefinder` uses `[BASE]` for values inherited
from supplied base parts and `[SUP]` for supplier data). Define any extra tag at the
top of the intent.

## From a person's words to the intent

| The person says | You write |
|---|---|
| A measurement ("the board is 51.2 by 23.4") | The number, tagged `[GT]`, with the date and how it was obtained, in the section that uses it |
| A requirement ("the lid must come off without tools") | A numbered requirement in their words; your interpretation as separate `[D]` numbers beneath it |
| A result from a made part ("too tight") | The finding in their words, dated, `[GT]`; then the parameter change, with the old value kept as superseded |
| A preference ("make it look lighter") | A requirement, plus the `[D]` choices you made to meet it, so they can be revisited |
| Something ambiguous (which side? which part?) | The assumption you made, stated explicitly, with the alternative named, ideally switchable by one parameter |
| Nothing, about a number you need | `[EST]` with your basis, listed under open items. Never a silent guess, never `[GT]` |

Rules:

- Record ground truth **immediately**, before using it.
- **Never delete or overwrite a `[GT]`.** A newer measurement supersedes it; the old
  line stays, marked superseded.
- Code constants that encode a `[GT]` cite the intent section in a comment.
- A passing build never upgrades a tag.

## The sync rule

A parameter lives in three places that change together:

1. the Parameters table in `intent.md`;
2. `get_model_schema()` in `02_models/<id>_model.py` (key, default, range, step);
3. the default the component parses.

Add one, change one, remove one: all three, same change. Guard it with an offline test
(`tests/driver/test_hello_box_and_palette.py` shows how). A family with an export
README or cut-file notes has a fourth place; keep it in step too.

## Geometry rules are formulas

Write rules so that the verify payload can compute the expected result:

> Cavity: `(width − 2·wall) × (depth − 2·wall)`, from z = `wall` through the top.

not "the box is hollow". If you cannot write the formula, you do not yet know what you
are building. `families/hello_box/intent.md` is the model.

## When intent and code disagree

1. Stop. Do not build on top of the disagreement.
2. Decide which is wrong. The default assumption: the intent is right and the code has
   a bug. The intent is wrong only if the owner's request or a newer measurement says so.
3. Fix that one. Never edit the intent to match code that drifted.
4. Say in the report that they disagreed and how it was resolved.

## Locks

A part that has been made, or mates with something made, is locked: the intent says so
with the date and reason.

- Check locks before every change.
- If the task cannot be done without changing a locked part: stop and report. Do not
  work around it with a quiet offset somewhere else.
- When the code defaults have moved past a made part, the intent records the parameter
  values that regenerate exactly the made part, and that recipe stays buildable.

## Status is five separate claims

| Claim | Evidence |
|---|---|
| Builds in CAD | A job that ended `done` |
| Checks pass | The `VERIFY:` line, and which payload |
| Reviewed by a person | Who and when, in their words |
| Made | What was made, from which parameter set |
| Tested in use | What was tested and the result |

State each plainly in "Status and known gaps". One never implies the next. "Verified"
in an intent means a check in `05_tests/` passed, never a physical test, unless it says
so.

## Keeping it readable

- One file per family. Newest decisions are easy to find (dated entries or a short
  change list at the end).
- Numbers in tables, reasons in a sentence each.
- Open items are a list with an owner for each question.
- Superseded content is marked, not silently removed, when it explains a made part.
- The intent is not a diary. Work logs belong in [reports](12_reporting.md).

## End-of-task check on the intent

- [ ] Every new number has a tag
- [ ] Parameters table equals schema equals component defaults
- [ ] Geometry rules describe what the code now does
- [ ] Verification section says what the payload and tests prove
- [ ] Status lines are current and honest
- [ ] Locks and open items are current
