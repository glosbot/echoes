"""pcbsys - the Echoes PCB pipeline driver (minimal: status, limits, gates, tool hooks).

Stdlib + jsonschema only. Invoke ISOLATED (the way gates run their checkers; SYSTEM_DESIGN 13a):

    & $py -I -B $PCB/system/pcbsys/boot.py status ExampleMainPCB   # PowerShell; $PCB = pcb

or, for pytest / development only, `python -m pcbsys...` from `pcb/system`:

    python -m pcbsys status ExampleMainPCB
    python -m pcbsys limits --design ExampleMainPCB
    python -m pcbsys limits-validate <file> [--operational]
    python -m pcbsys limits-diff <old.json> <new.json>
    python -m pcbsys gate run G1 --design ExampleMainPCB
    python -m pcbsys gate run G3 --design ExampleMainPCB   # pre-board: schematic == source, board NOT_RUN
    python -m pcbsys gate run G8 --design ExampleMainPCB   # electrical budget (reproduce, recompute, limits)
    python -m pcbsys preview create --design ExampleMainPCB --name <stamp>_rg_schematic -- <render cmd> {out}
    python -m pcbsys review record RG-schematic --design ExampleMainPCB --decision approved|changes \\
        --by owner --artifact <reports/previews/<stamp>> [--quote "..."] [--finding must:...] [--dry-run]
    python -m pcbsys tools            # tool hook discovery (INTERFACE.md / tools.json)
"""

__version__ = "0.1.0"
