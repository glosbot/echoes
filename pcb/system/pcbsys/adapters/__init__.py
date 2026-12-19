"""CAD-limits adapters shipped with pcbsys. One module per CAD family; each exposes `register(adapters,
design_families)`. A family may also ship a return-path cross-check (`pcbsys cad-roundtrip --family <name>`).
To add your own family, write `<family>.py` here (see `icefinder.py` and `pcb/docs/cad-pcb-round-trip.md`) and add
it to MODULES."""

from . import icefinder, icefinder_roundtrip

MODULES = (icefinder,)
ROUNDTRIP_CHECKS = {icefinder.FAMILY: icefinder_roundtrip.check}


def register_all(adapters, design_families):
    for mod in MODULES:
        mod.register(adapters, design_families)
