"""
TE Sign v3 — OFFLINE pytest scaffold (T1-T3 core).

Fusion is DOWN for this task, so these tests are PURE-PYTHON: they import the
v3 component modules with a minimal `adsk` STUB (same pattern as
04_cnc/te_sign_v3_cnc_export.py:52-65) so any module that does `import adsk.*`
at module scope loads outside Fusion. No Fusion API is ever CALLED — only the
pure geometry / stack-math / config-validation functions are exercised.

The stub + sys.path wiring runs at COLLECTION time (module import here) so every
test module can `import te_sign_v3_stack` etc. directly.
"""
import os
import sys
import types


class _StubModule(types.ModuleType):
    """A module whose every attribute resolves to a harmless placeholder, so
    `import adsk.core` + `adsk.fusion.Component` type hints load offline. The
    tests never CALL any of it."""
    def __getattr__(self, name):
        return object


def _ensure_adsk_stub():
    for m in ("adsk", "adsk.core", "adsk.fusion"):
        sys.modules.setdefault(m, _StubModule(m))
    sys.modules["adsk"].core = sys.modules["adsk.core"]
    sys.modules["adsk"].fusion = sys.modules["adsk.fusion"]


_HERE = os.path.dirname(os.path.abspath(__file__))
_COMPONENTS_DIR = os.path.normpath(os.path.join(_HERE, "..", "01_components"))
# driver/ops is where design_ops / sketch_ops live (imported by the Fusion-side
# components). Path: families/te_sign/05_tests -> up 3 -> <repo>/driver/ops.
_OPS_DIR = os.path.normpath(os.path.join(
    _HERE, "..", "..", "..", "driver", "ops"))

for d in (_COMPONENTS_DIR, _OPS_DIR):
    if d not in sys.path:
        sys.path.insert(0, d)

_ensure_adsk_stub()
