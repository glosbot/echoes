# Design brief intake: <object name>

Fill this from what the person said before writing any code. Leave a field as
`unknown` rather than guessing; unknowns that block geometry become questions at the
end. When complete, it becomes the first draft of `families/<family>/intent.md`
([how](../03_skills/11_design_intent.md)).

## 1. Purpose

- What is it, in one sentence:
- What is it for / who uses it:
- What does "good" look like (the one or two things that matter most):
- The person's request in their own words:

## 2. Things it must fit

One row per existing object the design touches. Measured values only in the `[GT]`
column.

| Object | Dimension | Value (mm) | Tag | Source (measured how / datasheet / stated) |
|---|---|---|---|---|
| | | | `[GT]` / `[EST]` | |

## 3. Requirements

| Id | Requirement | Value | Tag | Must / should |
|---|---|---|---|---|
| R1 | | | | |

## 4. Parts and process

| Part | Process | Material | Machine limit known? (bed, sheet, bit, kerf) | Quantity |
|---|---|---|---|---|
| | FDM / resin / CNC sheet / laser / purchased | | | |

## 5. Assembly

- How do the parts go together, in order:
- What holds them (screws, inserts, glue, snaps, friction):
- Must it come apart again? How often? With what tool?
- Anything that moves (what, how far, what stops it, what holds it):

## 6. Constraints

- Overall size limits:
- Weight, strength, heat, water, outdoor use:
- Appearance (visible faces, finish, colour):
- Budget / material on hand:
- Deadline:

## 7. What already exists

- Parts already made or bought (these become locked or ground truth):
- Earlier versions and what was wrong with them:
- Files supplied (drawings, STEP, photos) and whether they are to be used unchanged:

## 8. Parameters the person wants to be able to change

| Parameter | Likely range | Why they would change it |
|---|---|---|
| | | |

## 9. Assumptions made (each can be flipped)

| Assumption | Alternative | Effect if wrong |
|---|---|---|
| | | |

## 10. Open questions (only those that block geometry)

1.

## 11. Out of scope

-

---

Intake check:

- [ ] Every number has a tag; nothing is `[GT]` unless measured or stated by the owner
- [ ] Process and material chosen for every part
- [ ] Assembly order can be stated
- [ ] Blocking questions asked; non-blocking unknowns carried as `[EST]`
