"""G8 electrical budget: extension point (no checker ships in this release).

G8 proves that a design's electrical budget holds (worst-case sums, limits cited from the design intent, circuit
binding). Such a checker is specific to a circuit: its rows are the requirements of that design. The gate machinery
(declared inputs, records, staleness, reviews) is complete; this module is where a design family plugs its checker in:

    resolve_budget(design, root)    -> (rows, missing)   extra input files to fingerprint: [{"path", "sha256"}], [globs]
    resolve_generator(design, root) -> (rows, missing)
    check(design, evidence_dir)     -> (exit_code, reason, report)   exit codes: PASS 0, FAIL 1, BLOCKED 3

`report` carries `rows` ([{"id", "status", "detail"}]), optional `summary`, `waiver_notes`,
`open_intent_items_blocking_G8`. Until a checker is installed G8 evaluates BLOCKED, never PASS (CONVENTIONS 3a).
"""

BLOCKED = 3


def resolve_budget(design, root):
    return [], []


def resolve_generator(design, root):
    return [], []


def check(design, evidence_dir):
    reason = "no G8 electrical-budget checker is installed (pcbsys/budget.py is an extension point)"
    return BLOCKED, reason, {"design": design, "rows": [], "summary": {"rows": 0}, "waiver_notes": [],
                             "open_intent_items_blocking_G8": []}
