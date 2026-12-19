"""pcbsys.boardkit -- shared board-build adapters (moved from the S0 demo's demo/src).

Owned by pcbsys and fingerprinted with the package (gates.package_rows): an edit here stales every gate.
No imports here on purpose: the modules run in three different interpreters.
  sch_writer.py          flat readable-schematic writer (circuit venv, kicad-sch-api); S0 demo circuit
  sch_wired.py           wired schematic writer + pin geometry (circuit venv, kicad-sch-api); imported lazily by
                         pcbsys.sch_hier (`from.boardkit import sch_wired`), the test board and the LM393 fixture
  check_connectivity.py  independent pin->net partition proof (any python; run by path, or imported by the
                         place.py scripts with BOARDKIT_DIR on sys.path)
  board_tool.py          board-side helpers (KiCad's bundled python, `import pcbnew`; run by path)
  fab_export.py             the fab BOM + CPL writer and checks (run by path)
Board scripts outside the engine find this folder by walking up to `pcb/` and joining
`system/pcbsys/boardkit` (never by counting `..`).
"""
