# Codex: the laws

Short and non-negotiable. Each law has the reason, because the reason tells you what to
do in a case the law did not foresee. [`AGENTS.md`](../AGENTS.md) section 3 states the
same rules in brief.

| # | Law | Why | In practice |
|---|---|---|---|
| 1 | **Fail loudly. No silent fallbacks.** | A fallback hides the fact that the thing you asked for did not happen. In CAD the result still looks like a part | Raise on a missing input, an empty profile list, a feature with zero faces, an unknown parameter. Never `except: pass` around geometry |
| 2 | **The intent is the source of truth.** | Only the intent knows which number was measured and which was a guess | Read `families/<family>/intent.md` first. If code and intent disagree, stop and fix that before anything else. Never edit the intent to match code that drifted |
| 3 | **The schema is the contract.** | The palette, the HTTP API and the tests all read `get_model_schema()` | A parameter changes in three places in one change: intent table, schema, component default ([skill 11](03_skills/11_design_intent.md)) |
| 4 | **Verify through the API, inside Fusion.** | A build that ran is not a build that is right | Body count, `isSolid`, bounding boxes, material/void probes, one `VERIFY:` line ([skill 03](03_skills/03_verification_design.md)) |
| 5 | **Never drive the Fusion GUI.** | It is slow, unrepeatable, and can destroy a person's work | No clicking, no desktop control. If a human step is needed (sign in, start or restart Fusion, enable the add-in once), ask for exactly that |
| 6 | **No modal dialogs in code.** | Jobs run on Fusion's main thread. A dialog blocks that thread and the driver with it | Never call `ui.messageBox` or any dialog in a component, model or payload. Raise, or print the traceback |
| 7 | **One Fusion instance.** | A second launch opens a dialog and splits the driver state | Never start Fusion yourself. Ask the person |
| 8 | **Slow work is asynchronous; poll, never pile on.** | A `timeout` bounds the HTTP wait, not the job. Jobs cannot be cancelled. Each stuck request makes a wedged Fusion worse | Submit without waiting, poll the result. If the driver stops answering: one status check, then stop and tell the person. Recovery is restarting Fusion |
| 9 | **Never destroy unrelated work.** | A model build clears the root component of the active design | Build only in a driver-owned scratch document. The driver refuses to build into or clear any other document and has no override (a `force` key is a 400 error). Never close or save a document the driver did not create, unless the person asked for exactly that. Never revert or overwrite files you did not change |
| 10 | **Done means verified and reported.** | An unreported check did not happen as far as anyone else can tell | A change is done when its verification result is in your report, with the exact `VERIFY:` line. Say plainly what did not run |

## Corollaries that bite

- **A passing build never promotes a number to ground truth.** It proves the code matches
  the number, not that the number matches reality.
- **Locked parts stay locked.** A part that has been made, or mates with something made,
  changes only on the owner's explicit decision, recorded in the intent.
- **Status words are separate claims**: builds / checks pass / reviewed by a person /
  made / tested in use. One never implies the next.
- **Scratch stays out of the source tree.** Generated output goes in the family's `out/`
  folder (gitignored) or the OS temp folder.
- **Units are explicit.** Helpers ending in `_mm` take millimetres; everything else in
  the Fusion API is centimetres ([skill 01](03_skills/01_modelling_conventions.md)).
- **Decisions that change the look, the cost or a locked part belong to the owner.**
  Stop and ask; offer the options with their consequences.

## When laws seem to collide

| Situation | Resolution |
|---|---|
| The fastest fix is a `try/except` that keeps the build going | Law 1 wins. Find why it fails |
| The verify payload is slow, so you want to skip it | Use the isolated build to iterate ([action 06](02_actions/06_isolated_component_build.md)), then run the full verify once. Law 10 still needs the full result |
| The intent is silent on a dimension you need | Do not invent ground truth. Use an `[EST]` or `[D]` value, tag it, and list it as an open item |
| The driver is down and the task needs Fusion | Do the offline part (code, intent, offline tests), report that the live verification is owed. Do not claim it |
