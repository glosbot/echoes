# Troubleshooting

Fix causes; never loosen a check to get past one. For state run `pcbsys status`; this page is not a status report.

| Symptom | Cause | Fix |
| --- | --- | --- |
| Freerouting fails: class file version 69 not recognised | Freerouting 2.4.x is Java 25 bytecode; the system Java 21 cannot load it | use the pinned portable JRE from the installer |
| Freerouting telemetry on | its persisted default in `%APPDATA%\freerouting\freerouting.json` is `allow_telemetry: true` | always pass `--profile.allow_telemetry=false --usage_and_diagnostic_data.disable_analytics=true` (pcbsys does) |
| `kicad-cli sch erc` crashes (exit 139 / `0xC0000005`) | the config home has no `sym-lib-table`: an unseeded `KICAD_CONFIG_HOME` | run `install_tools.ps1 -VerifyOnly`, which seeds the headless config |
| The installer reports that `C:\c` was created during the run | a Git-Bash `/c/...` or relative value reached uv or Python | pass absolute Windows paths only and re-run. The installer never deletes anything there and does not ask you to: a `C:\c` folder that existed before the run is left untouched. Inspect what the run created before you decide what to do with it |
| `<key>: not an absolute Windows path` or `path under C:\c is forbidden` | an unsafe tool path in the config or environment | fix the path; `pcbsys tools` shows what resolved |
| The owner's KiCad GUI config changed after a headless run | a direct `kicad-cli` / `pcbnew` call without `KICAD_CONFIG_HOME` | always set the preamble variables |
| Stray `*.erc`, `*.log`, `*_sklib.py` next to source | SKiDL writes into the working directory | run circuit scripts with the working directory outside the repo |
| SKiDL warns `KICAD10_SYMBOL_DIR ... missing` | SKiDL probes every KiCad version's variable | harmless when the `KICAD9_*` variables are set |
| `gate run` / `gate show` exits 1 and nothing crashed | both exit 0 only for PASS | read `"status"` in the printed JSON |
| `STALE recorded ... current ...  inputs changed: [...]` | a declared input, checker or prerequisite changed | re-run the gate; never edit the old record |
| `NOT_RUN INTEGRITY: record differs from the indexed hash` | a write-once gate file was edited or deleted | treat as no evidence; re-run the gate and report the tamper |
| DRC exits 0 with no violations on a board that should fail | `kicad-cli` 9.0.8 silently ignores a malformed `.kicad_dru` | use pcbsys DRC, which parses the rule file and checks the rules were loaded |
| G0 FAILs on seeded lib tables or `ECHOES_FAB_3D` after a repo move | `.tools\kicad_config` and `.tools\paths.json` hold old absolute paths | `install_tools.ps1 -VerifyOnly` |
| `PREVIEW ... REFUSED: artifact <cwd>\... is not inside ...` | a relative folder argument resolved against the working directory | pass the absolute path |
| `preview create` misreads the render command | a PowerShell function wrapper dropped the bare `--` | use the array splat, not a function |
| A working `.kicad_pro` changed and `*-backups\` appeared | the KiCad GUI opened a working project | restore it; open only `preview checkout` copies |
| `lock held by live pid <pid>` | another writer is active | wait; re-entry is allowed only when the pid is dead and no job is non-terminal (`SYSTEM_DESIGN.md` 6.2) |
| Suite fails with git `Filename too long` in fixtures | a `--basetemp` over about 205 characters | use the default temp dir or a shorter path |
| `rg` finds nothing under an old engine path | paths changed between revisions of the project | search from `pcb/system/` |
