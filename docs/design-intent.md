# Design intent

A design intent is one Markdown file per design family, `families/<family>/intent.md`.
It records what the design must do and why, in words and numbers. The code implements
the intent; when the two disagree, that is a bug in one of them, and you fix it before
doing anything else.

## Why

An agent can generate geometry quickly. What it cannot do is guess which dimension was
measured on a real part and which was a convenient default. The intent keeps that
knowledge next to the design, so a later change does not quietly undo a measured fit.

## Structure

Start from [`templates/design_intent.md`](../templates/design_intent.md).

| Section | Holds |
|---|---|
| Purpose | One paragraph: what the object is and what it is for |
| Parts and assembly | The parts, how they stack, and the order they go together |
| Requirements | Numbered statements the design must satisfy |
| Parameters | A table that mirrors `get_model_schema()` |
| Interfaces | Anything that must fit something else: boards, fasteners, sheets, connectors |
| Fabrication | Process, material, orientation, tolerances |
| Verification | What the tests and the verify payload prove |
| Status and known gaps | What is built, what is only proposed, what has not been physically tested |

## Provenance tags

Every number that matters carries a tag saying where it came from.

| Tag | Meaning | Who may change it |
|---|---|---|
| `[GT]` | Ground truth: measured on a real object or given by the person who owns the design | Only that person, with a new measurement |
| `[D]` | Designer default: a reasonable choice, free to tune | Anyone, with a reason |
| `[EST]` | Estimate standing in for a measurement not yet taken | Replace with `[GT]` when measured |

Never promote a number to `[GT]` because a build passed. A passing build proves the
code matches the number, not that the number matches reality.

## The sync rule

A parameter exists in three places and they change together:

1. the **Parameters** table in `intent.md`,
2. `get_model_schema()` in `02_models/<id>_model.py` (key, default, range, step),
3. the default the component code parses for that key.

## Locks

A part that has been manufactured, or that mates with something already made, is
**locked**: its section in the intent says so, with the date and the reason. Changing a
locked part needs an explicit decision from the design's owner, recorded in the intent.

## Status is not approval

Keep these separate and state each one plainly: the geometry builds; the checks pass;
a person has reviewed it; it has been made; it has been tested in use. One never
implies the next.
