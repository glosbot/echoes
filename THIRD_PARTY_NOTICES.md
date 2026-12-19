# Third-party notices and asset provenance

The Echoes sources are licensed as listed in [LICENSING.md](LICENSING.md). This page lists
the content that is not plain code, where it came from, and what the driver talks to.

## Software the driver uses but does not ship

| Software | Role | Licence | Shipped here |
|---|---|---|---|
| Autodesk Fusion 360 and its Python API (`adsk`) | the CAD program the driver runs inside | proprietary, Autodesk | no |
| Python standard library | everything in `driver/`, `cli/`, `tests/` | PSF | no |

The driver, the command-line tool and their tests have no third-party Python dependencies.
The offline tools of `families/te_sign` import numpy, shapely, ezdxf, reportlab, pypdfium2,
Pillow, matplotlib and pytest; none of them is copied into this repository. The PCB
pipeline has its own list in [pcb/THIRD_PARTY.md](pcb/THIRD_PARTY.md).

## Design assets in the example families

| Path | What it is | Origin |
|---|---|---|
| `families/te_sign/00_gt/te_logo.svg`, `te_sign_v3_gt_measurements.svg`, and the 73 centreline segments embedded in `families/te_sign/01_components/te_sign_v3.py` | the iceberg sign artwork the TE sign family is traced from, with its measured size | artwork supplied by the project owner |
| `families/icefinder/00_base_parts/*.step` (10 files) | the base solids of the IceFinder pendant; the family imports them and applies its changes in code | CAD models made for this project |
| `families/icefinder/00_contract/inputs/*.json` | measurements, placement data and part candidates the IceFinder contract is generated from | written for this project; see the next section for the catalogue data |
| `docs/assets/*.jpg` (4 files) | renders and palette screenshots of the example families | made for this project |

### Rights

The project owner holds the rights to the assets listed below (confirmed 2026-12-18) and
they are released under the repository's licences in [LICENSING.md](LICENSING.md): the TE
sign artwork, its derived data and the IceFinder STEP parts under CERN-OHL-S-2.0, the renders
under CC-BY-SA-4.0. The assets:

- the TE sign logo SVGs (`families/te_sign/00_gt/te_logo.svg`, `te_sign_v3_gt_measurements.svg`) and the outline data
  derived from them (the centreline segments in `families/te_sign/01_components/te_sign_v3.py` and the
  `families/te_sign/00_gt/*.json` panel and rib data);
- the IceFinder STEP parts (`families/icefinder/00_base_parts/*.step`) and the artwork-derived geometry in them
  (the iceberg relief and lettering of `face.step`);
- the renders in `docs/assets/`.

## Catalogue and datasheet data

`families/icefinder/00_contract/inputs/sourcing.json` and some notes in the IceFinder
contract quote dimensions, ratings and maker part numbers read from manufacturers'
datasheets and public catalogue pages. Prices, stock figures and seller names are not
recorded. These are facts recorded for engineering reference at one moment in time; they
may be out of date, and their mention is not an endorsement by or of any manufacturer.
Product and company names are trademarks of their owners.

## Web fonts

The site pages under `docs/` use two web font families, Archivo and IBM Plex (Sans and
Mono). They are bundled in `docs/assets/fonts/` (4 WOFF2 files, Latin subset, declared in
`fonts.css`), so no page fetches a font from another host. They are third-party and keep
their own licence, the SIL Open Font License 1.1; they are not covered by the Echoes licences.

| Files | Family | Copyright holder | Licence text | Source |
|---|---|---|---|---|
| `archivo-latin-var.woff2` | Archivo (variable, width and weight) | The Archivo Project Authors | [OFL-Archivo.txt](docs/assets/fonts/OFL-Archivo.txt) | upstream [Omnibus-Type/Archivo](https://github.com/Omnibus-Type/Archivo); file from the Google Fonts distribution |
| `ibm-plex-sans-latin-var.woff2`, `ibm-plex-mono-latin-400.woff2`, `ibm-plex-mono-latin-500.woff2` | IBM Plex Sans (variable), IBM Plex Mono (400, 500) | IBM Corp., Reserved Font Name "Plex" | [OFL-IBM-Plex.txt](docs/assets/fonts/OFL-IBM-Plex.txt) | upstream [IBM/plex](https://github.com/IBM/plex); files from the Google Fonts distribution |

## Test fixtures

The files under `pcb/system/*/tests/fixtures` are synthetic stand-ins written for the tests.

## Reporting a problem

If you believe something in this repository should not be here, open an issue or use the
private reporting route in [SECURITY.md](SECURITY.md).
