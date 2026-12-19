# Contributing

Start with the [README](README.md) quick start and [families/hello_box](families/hello_box/README.md).

| You changed | Do this |
|---|---|
| Docs only | Nothing. Open the pull request. |
| Code | `python tools/check.py` (about 20 seconds, no dependencies) and any test near your change. |
| Geometry | Also `echoes verify <family>` in Fusion if you have it. Paste the `VERIFY:` line. |

- Keep a design's `intent.md`, its component defaults and `get_model_schema()` in step.
- Say what you could not test. That is fine; hiding it is not.
- Keep generated output (`out/`, renders, exports), machine paths and personal data out of commits.
- Contributions are accepted under the same licence as the files they change ([LICENSING.md](LICENSING.md)).

CI runs one small job on pushes to `main` and on pull requests. The slower example-family tests are a manual run.
[AGENTS.md](AGENTS.md) has the full rules; they apply to people and agents alike.
