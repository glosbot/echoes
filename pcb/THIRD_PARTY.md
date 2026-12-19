# Third-party components

Nothing in this folder redistributes a third-party binary, library file, datasheet or vendor file. The pcb system
downloads or calls the tools below on your machine. The Licence columns are unverified unless the table under
"Licence verification status" says otherwise; verify them against the version you install.

## Tools the engine drives (installed by `system/setup/install_tools.ps1`, never committed)

| Component | Version pinned in `system/toolchain.lock.json` | Licence | Used for |
| --- | --- | --- | --- |
| KiCad (`kicad-cli`, bundled `pcbnew` Python, stock symbol / footprint / 3D libraries) | 9.0.8 | GPL-3.0-or-later (program); libraries CC-BY-SA 4.0 with the KiCad libraries exception | ERC, DRC, netlist, exports, board reads, DSN / SES |
| Freerouting | 2.4.1 | GPL-3.0 | autorouting (run with telemetry off) |
| Eclipse Temurin JRE | 25.0.4.1+1 | GPL-2.0 with Classpath Exception | runs the Freerouting jar |
| uv | 0.11.28 | MIT or Apache-2.0 | creates the venvs and the Python 3.12 runtime |
| CPython | 3.12.13 | PSF License | tool venvs |
| Fabrication Toolkit (KiCad plugin) | 5.3.1 | GPL-3.0 | optional fab export path (the engine's export path is `kicad-cli`) |

## Python packages (hashed locks in `system/setup/requirements-*.lock.txt`)

| Package | Version | Licence | Venv |
| --- | --- | --- | --- |
| SKiDL | 2.3.0 | MIT | circuit |
| kicad-sch-api | 0.5.6 | MIT | circuit |
| PyMuPDF | 1.26.4 | AGPL-3.0 or commercial | circuit (renders review PDFs; keep it on your machine, do not bundle it) |
| easyeda2kicad | 1.0.1 | AGPL-3.0 | circuit (library import from supplier data) |
| jsonschema | 4.26.0 | MIT | pcbsys, circuit |
| pytest | 9.1.1 | MIT | pcbsys (tests) |
| cadquery-ocp (OpenCASCADE bindings) | 7.8.1.1.post1 | Apache-2.0 (bindings), LGPL-2.1 (OpenCASCADE) | step |
| Other transitive packages | see the lock files | see each package | all |

**Licence verification status.** Every licence in the two tables above is **unverified**: it is stated from memory
of each project's published terms and was not checked against the pinned version, because the toolchain is not
installed on the machine this release was prepared on. The only local evidence found was package metadata of
neighbouring installs, which confirms the licence field but not the pinned version:

| Component | Local evidence (package metadata `License` fields) | Status |
| --- | --- | --- |
| jsonschema 4.26.0 | `License-Expression: MIT` in the installed 4.26.0 metadata (same version as pinned) | confirmed from local metadata |
| pytest | `License-Expression: MIT` in an installed 9.2.0 (pinned: 9.1.1) | confirmed for 9.2.0 only; pinned version unverified |
| uv | MIT and Apache licence classifiers in an installed 0.4.27 (pinned: 0.11.28) | confirmed for 0.4.27 only; pinned version unverified |
| everything else (KiCad and its libraries, Freerouting, Temurin, CPython, Fabrication Toolkit, SKiDL, kicad-sch-api, PyMuPDF, easyeda2kicad, cadquery-ocp, transitive packages) | none on this machine | **unverified** |

Check the lock files and each package's own licence file before you redistribute a built environment. `easyeda2kicad`
is optional and tied to one supplier ecosystem (`docs/your-own-fab-and-supplier.md`).

## Content that is deliberately not included

- Footprint, symbol and 3D libraries (KiCad stock, supplier / EasyEDA conversions): the fetched library folder is created by the fetch step and is not shipped.
- Datasheets, supplier catalogue pages and part-evidence snapshots (`pcbsys parts-snapshot` writes them on your machine).
- Any fab's capabilities page snapshot and any pricing: `system/fab_rules/profiles.json` holds a placeholder URL and
  expects you to capture your own snapshot (`capabilities_source.snapshot`).
- Calibration reports (`system/calibration/`) and capability-demo results (`CapabilityDemoPCB/results/`): written by your runs.

## Fabrication-house and supplier facts

No fabrication house and no parts supplier is named or built in. `system/fab_rules/profiles.json` and `*.kicad_dru`
are EXAMPLE profiles: a conservative 4-layer set of design values to replace with your own fab's published
capabilities (keep your own dated snapshot of its page; G0 asks for one) and to verify at quote.
`system/fab_rules/parts_source.json` ships without an endpoint; the supplier part numbers in the demo boards are
example values. See `docs/your-own-fab-and-supplier.md`.
