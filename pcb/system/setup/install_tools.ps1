<#
Echoes PCB toolchain installer. Self-contained, idempotent, per-user, no admin, fails loudly.

Run from a PowerShell window (KiCad closed), anywhere:
  powershell -NoProfile -ExecutionPolicy Bypass -File "<REPO>\pcb\system\setup\install_tools.ps1"
Options:
  -ConfigureUserKiCad   OPT-IN, default OFF. Without it the installer never creates or changes a file of your own
                        GUI KiCad configuration (%APPDATA%\kicad\9.0) and installs no plugin into your Documents
                        folder. With it, and only while KiCad is closed: (a) copies KiCad's template sym-lib-table /
                        fp-lib-table into %APPDATA%\kicad\9.0 where they are missing, (b) runs kicad_quiet.py on
                        %APPDATA%\kicad\9.0 (5 keys, listed in step 2), (c) copies the Fabrication Toolkit plugin into
                        Documents\KiCad\9.0\scripting\plugins\fabrication_toolkit so the KiCad GUI shows it.
                        An existing file is never overwritten silently: if it differs it is first copied to
                        <file>.bak_<stamp>. Every file and folder is listed in pcb\.tools\user_kicad_install_record.json
                        as created, replaced (with its backup) or untouched. Undo, KiCad closed:
                          python pcb\system\setup\install_record.py undo --record pcb\.tools\user_kicad_install_record.json --apply
                        (without --apply it only lists what it would do).
  -ReplaceUserKiCad     OPT-IN, default OFF. Allow replacing an EXISTING per-user KiCad 9.0.x of another patch
                        version in %LOCALAPPDATA%\Programs\KiCad\9.0 with the pinned one. Without it such an install
                        is left alone and the installer stops.
  -VerifyOnly           install NOTHING and touch no user location: resolve the already installed tools, then run
                        only steps 5 (headless lib tables + ECHOES_FAB_3D, .tools\paths.json), 6 (verify against
                        the lock) and 7 (self-test, unless -SkipSelfTest). Skips step 0's network / disk checks,
                        step 1 (KiCad install; a KiCad other than the pin FAILs), step 2 (headless config seeding,
                        and the -ConfigureUserKiCad actions) and steps 3-4 (downloads, uv python install, uv pip sync). Use it after a
                        repo move or an engine rename: it re-seeds the repo-local config for the new paths.
  -KiCadVersion 9.0.9   install another pinned KiCad 9.0.x than the lock's tools.kicad.version
  -SkipSelfTest         skip the final self-test (G0 gate + test board build)
  -WithAtopile          also build the atopile 0.15.9 probe venv (evidence only; crashes on some CPUs)
Exit 0 only when everything installed, the final check against toolchain.lock.json passed and (unless
skipped) the self-test did not fail (it prints SELFTEST PASS or SELFTEST INCOMPLETE; see step 7). Any failure prints INSTALL_FAILED: <reason> and exits 1.

What it does, in order:
  0. prerequisites: 64-bit Windows 10/11 (build >= 17763), Windows PowerShell >= 5.1, git on PATH,
     >= 12 GB free on the %LOCALAPPDATA% drive and >= 4 GB on the repo drive, github.com reachable,
     every destination path safe (see below); reports (does not need) winget and any other KiCad installs (9.x machine-wide, 10.x)
  1. KiCad 9.0.x per-user from the official GitHub release exe (SHA256-checked), /S /currentuser into
     %LOCALAPPDATA%\Programs\KiCad\9.0. Absent -> install; other 9.0.x -> stop, unless -ReplaceUserKiCad (then
     replace in place, KiCad must be closed); KiCad 10 or a machine-wide KiCad are separate installs and are left alone.
     (winget is not used: it has no 9.0.9 manifest; the same GitHub asset is what winget would fetch.)
  2. headless config home (.tools\kicad_config, for KICAD_CONFIG_HOME) seeded with KiCad's template library tables.
     Only with -ConfigureUserKiCad (KiCad closed): the same tables into %APPDATA%\kicad\9.0 where missing, and
     kicad_quiet.py there: kicad_common.json do_not_show_again.data_collection_prompt = true,
     do_not_show_again.update_check_prompt = true; kicad.json system.check_for_kicad_updates = false,
     system.first_run_shown = true, pcm.check_for_updates = false. Undo: install_record.py undo (see -ConfigureUserKiCad).
  3. uv 0.11.28, Temurin JRE 25.0.4.1+1, Freerouting 2.4.1, Fabrication Toolkit 5.3.1 (into .tools\fabtoolkit; into
     the KiCad GUI plugin dir only with -ConfigureUserKiCad)
  4. CPython 3.12.13 via uv (--no-registry) and venvs circuit / step / pcbsys synced with
     --require-hashes from requirements-*.lock.txt (easyeda2kicad is in circuit)
  5. headless echoes_fab lib tables + ECHOES_FAB_3D; .tools\paths.json (this machine's resolved paths)
  6. verification against toolchain.lock.json
  7. self-test (experimental): test board build (--selftest, results only; skipped without its fetched library)
     and the pcbsys G0 gate status (not PASS until demo + calibration evidence exists locally)

Writes under <REPO>\pcb\.tools and, OUTSIDE the repository:
  always (full install): %LOCALAPPDATA%\Programs\KiCad\9.0 (KiCad itself, about 7 GB, with its Start-menu entries
    and HKCU uninstall key, all written by KiCad's own installer; remove with Windows "Installed apps" -> KiCad 9.0);
  only with -ConfigureUserKiCad: %APPDATA%\kicad\9.0 (2 library tables if missing, 2 preference files, backups
    beside them) and Documents\KiCad\9.0\scripting\plugins\fabrication_toolkit, all listed in the install record
    (remove with install_record.py undo, never by deleting folders: they may hold your own files);
  later, when the pipeline runs (not the installer's choice): Freerouting writes %APPDATA%\freerouting and
    %LOCALAPPDATA%\freerouting, SKiDL writes %APPDATA%\skidl (caches and settings; safe to delete).
Path safety: every UV_* value must be an absolute Windows path inside .tools, and the repo itself must not
lie under C:\c (uv turns a Git-Bash '/c/...' value into C:\c\...); an unsafe destination = refuse. An EXISTING
C:\c folder is never touched and never has to be removed: it may be yours. The script only records whether it
existed at the start and fails if the run itself CREATED it.
Paths with spaces and apostrophes (e.g. "<user>") are supported: all paths are quoted and
lock files are passed to uv by relative name (PowerShell 5.1 split the absolute one).
#>
param([switch]$WithAtopile, [switch]$SkipSelfTest, [switch]$VerifyOnly, [switch]$ConfigureUserKiCad,
      [switch]$ReplaceUserKiCad, [string]$KiCadVersion = '')
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

function Fail($msg) { Write-Host "INSTALL_FAILED: $msg" -ForegroundColor Red; exit 1 }
function Step($msg) { Write-Host "== $msg" -ForegroundColor Cyan }
function Invoke-Checked([string]$what, [scriptblock]$cmd) {
    & $cmd
    if ($LASTEXITCODE -ne 0) { Fail "$what (exit $LASTEXITCODE)" }
}
function Get-NativeOutput([string]$exe, [string[]]$argv) {
    # PS 5.1 turns redirected native stderr into terminating errors under 'Stop'; capture both
    # streams with a local 'Continue' and return (exitcode, text).
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $out = & $exe @argv 2>&1 | ForEach-Object { "$_" }; return @($LASTEXITCODE, ($out -join "`n")) }
    finally { $ErrorActionPreference = $old }
}
function Get-Verified([string]$Url, [string]$Out, [string]$Sha) {
    if (Test-Path -LiteralPath $Out) {
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $Out).Hash.ToLower() -eq $Sha) { return }
        Remove-Item -Force -LiteralPath $Out
    }
    $part = "$Out.part"
    if (Test-Path -LiteralPath $part) { Remove-Item -Force -LiteralPath $part }
    Write-Host "   downloading $Url"
    Invoke-WebRequest -Uri $Url -OutFile $part -UseBasicParsing
    $h = (Get-FileHash -Algorithm SHA256 -LiteralPath $part).Hash.ToLower()
    if ($h -ne $Sha) { Remove-Item -Force -LiteralPath $part; Fail "SHA256 mismatch for $Url : $h != $Sha (download deleted)" }
    Move-Item -Force -LiteralPath $part -Destination $Out
}
function Get-FreeGB([string]$path) {
    $drive = (Get-Item -LiteralPath $path).PSDrive
    return [math]::Round($drive.Free / 1GB, 1)
}

try {
    # ---------- 0. prerequisites ----------
    Step 'prerequisites'
    # An existing C:\c may belong to the user: it is not ours to judge, and nobody is asked to delete it.
    # What is checked instead: the real destinations (the repo and, in step 4, every UV_* value), and
    # whether THIS run creates C:\c (a mis-resolved Git-Bash path), which is only decidable if it was absent.
    $StrayRoot = 'C:\c'
    $StrayExisted = Test-Path -LiteralPath $StrayRoot
    if ($StrayExisted) {
        Write-Host "   note: $StrayRoot already exists; it is left untouched and the 'created by this run' check is skipped" -ForegroundColor Yellow
    }
    $os = [Environment]::OSVersion.Version
    if ([Environment]::OSVersion.Platform -ne 'Win32NT' -or $os.Major -lt 10 -or $os.Build -lt 17763) {
        Fail "Windows 10 1809+ / Windows 11 required (found $($os))" }
    if (-not [Environment]::Is64BitOperatingSystem) { Fail '64-bit Windows required' }
    if ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64') { Fail "x64 required (found $env:PROCESSOR_ARCHITECTURE; ARM64 pins are not in the lock)" }
    if ($PSVersionTable.PSVersion -lt [Version]'5.1') { Fail "PowerShell 5.1+ required (found $($PSVersionTable.PSVersion))" }
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Fail 'git not found on PATH (install Git for Windows; pcbsys records commits)' }
    $Pcb   = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
    $Engine = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path   # pcb\system (derived, not typed)
    $Repo  = Split-Path $Pcb -Parent
    if (($Pcb.TrimEnd('\') + '\').StartsWith('C:\c\', [StringComparison]::OrdinalIgnoreCase)) {
        Fail "unsafe destination: the repository resolves to '$Pcb', under C:\c. That is where a mis-resolved Git-Bash '/c/...' path lands. Run the installer from the repository's real Windows path; nothing was written."
    }
    $Tools = Join-Path $Pcb '.tools'
    $Dl    = Join-Path $Tools 'downloads'
    New-Item -ItemType Directory -Force -Path $Tools, $Dl | Out-Null
    # every kicad-cli / KiCad python call below (version probes, pcbnew import, self-test) uses the repo's headless
    # config home and the engine's fab 3D dir, never the user's GUI config (%APPDATA%\kicad\9.0)
    $env:KICAD_CONFIG_HOME = Join-Path $Tools 'kicad_config'
    $env:ECHOES_FAB_3D = Join-Path $Engine 'libs\fab\echoes_fab.3dshapes'
    if (-not $VerifyOnly) {
        $freeLocal = Get-FreeGB $env:LOCALAPPDATA
        $freeRepo = Get-FreeGB $Pcb
        if ($freeLocal -lt 12) { Fail "need >= 12 GB free for KiCad on the %LOCALAPPDATA% drive (have $freeLocal GB)" }
        if ($freeRepo -lt 4) { Fail "need >= 4 GB free on the repo drive for .tools (have $freeRepo GB)" }
        try { Invoke-WebRequest -Uri 'https://github.com' -Method Head -UseBasicParsing -TimeoutSec 20 | Out-Null }
        catch { Fail "github.com not reachable ($($_.Exception.Message)); all pinned downloads come from GitHub" }
        $winget = if (Get-Command winget -ErrorAction SilentlyContinue) { 'present (not needed)' } else { 'absent (not needed)' }
        Write-Host "   Windows $($os), PowerShell $($PSVersionTable.PSVersion), git ok, winget $winget, free: $freeLocal GB local / $freeRepo GB repo"
    } else {
        Write-Host "   -VerifyOnly: no network, no downloads, no installs, no %APPDATA% writes (steps 5-7 only)"
    }
    Write-Host "   repo: $Repo"
    $lockFile = Join-Path $Engine 'toolchain.lock.json'
    $L = Get-Content -Raw -LiteralPath $lockFile | ConvertFrom-Json

    # ---------- 1. KiCad 9.0.x per-user ----------
    Step 'KiCad'
    $KiCadPins = @{
        '9.0.8' = @('https://github.com/KiCad/kicad-source-mirror/releases/download/9.0.8/kicad-9.0.8-x86_64.exe',
                    'f853f81dd6a90c769c521a35c438c5657fe39aaebe9967c8a74e743540920eb5')
        '9.0.9' = @('https://github.com/KiCad/kicad-source-mirror/releases/download/9.0.9/kicad-9.0.9-x86_64.exe',
                    '7f1d315c232e43961ab96c5df8bdbb6b7c0324bf2287b1d573e9509f4c4e6132')
    }
    $want = if ($KiCadVersion) { $KiCadVersion } else { $L.tools.kicad.version }
    if (-not $KiCadPins.ContainsKey($want)) { Fail "no pinned installer for KiCad $want" }
    $KiCad = Join-Path $env:LOCALAPPDATA 'Programs\KiCad\9.0'
    $KCli = Join-Path $KiCad 'bin\kicad-cli.exe'
    foreach ($other in @("$env:ProgramFiles\KiCad", (Join-Path $env:LOCALAPPDATA 'Programs\KiCad'))) {
        if (Test-Path -LiteralPath $other) {
            Get-ChildItem -LiteralPath $other -Directory | Where-Object { (Join-Path $other $_.Name) -ne $KiCad } |
                ForEach-Object { Write-Host "   note: other KiCad install left untouched: $(Join-Path $other $_.Name)" }
        }
    }
    $have = if (Test-Path -LiteralPath $KCli) { (Get-NativeOutput $KCli @('version'))[1].Trim() } else { '' }
    Write-Host "   per-user KiCad 9.0: $(if ($have) { $have } else { 'absent' }); pinned: $want"
    if ($VerifyOnly -and $have -ne $want) { Fail "KiCad $(if ($have) { $have } else { 'absent' }) != pinned $want (-VerifyOnly installs nothing)" }
    if ($have -and $have -ne $want -and -not $ReplaceUserKiCad) {
        Fail "a per-user KiCad $have is already installed in $KiCad and the pin is $want. It is yours, so it is left alone. Re-run with -ReplaceUserKiCad to replace it with $want (close KiCad first), or with -KiCadVersion $have if that version is pinned."
    }
    if ($have -ne $want) {
        $running = @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path -like "$KiCad\*" })
        if ($running.Count) { Fail "KiCad $have must become $want but KiCad is running ($(($running | ForEach-Object Name) -join ', ')). Close KiCad and stop pipeline runs, then re-run." }
        $exe = Join-Path $Dl "kicad-$want-x86_64.exe"
        Get-Verified $KiCadPins[$want][0] $exe $KiCadPins[$want][1]
        Write-Host "   running KiCad installer (silent, per-user; several minutes)"
        $p = Start-Process -FilePath $exe -ArgumentList '/S', '/currentuser' -Wait -PassThru
        if ($p.ExitCode -ne 0) { Fail "KiCad installer exit $($p.ExitCode)" }
        $have = (Get-NativeOutput $KCli @('version'))[1].Trim()
        if ($have -ne $want) { Fail "kicad-cli reports '$have' after install, expected $want" }
    }
    $KPy = Join-Path $KiCad 'bin\python.exe'
    $RecordPy = Join-Path $PSScriptRoot 'install_record.py'
    $UserRecord = Join-Path $Tools 'user_kicad_install_record.json'   # what -ConfigureUserKiCad wrote outside the repo

    if (-not $VerifyOnly) {
    # ---------- 2. KiCad config: headless home (always); the user's GUI config only with -ConfigureUserKiCad ----------
    Step 'KiCad configuration'
    # kicad-cli sch erc segfaults without a sym-lib-table in its config home (normally made by the GUI
    # first-run wizard); seed KiCad's own default tables where missing. Default: ONLY the repo-local headless home.
    $UserCfg = Join-Path $env:APPDATA 'kicad\9.0'
    $CliCfg = Join-Path $Tools 'kicad_config\9.0'
    New-Item -ItemType Directory -Force -Path $CliCfg | Out-Null
    foreach ($t in 'sym-lib-table', 'fp-lib-table') {
        $dst = Join-Path $CliCfg $t
        if (-not (Test-Path -LiteralPath $dst)) { Copy-Item -LiteralPath (Join-Path $KiCad "share\kicad\template\$t") -Destination $dst }
    }
    if ($ConfigureUserKiCad) {
        # any KiCad, wherever installed (a machine-wide install shares these user preferences), not only ours
        $kicadNames = 'kicad', 'eeschema', 'pcbnew', 'gerbview', 'pl_editor', 'bitmap2component', 'pcb_calculator'
        $running = @(Get-Process -ErrorAction SilentlyContinue | Where-Object { ($kicadNames -contains $_.Name.ToLowerInvariant()) -or ($_.Path -and $_.Path -like "$KiCad\*") })
        if ($running.Count) {
            Fail "KiCad is running ($(($running | ForEach-Object Name) -join ', ')); your GUI configuration ($UserCfg) was NOT changed. Close every KiCad window, then re-run with -ConfigureUserKiCad."
        } else {
            # every file and folder written outside the repository goes through install_record.py: created,
            # replaced (old file copied to <file>.bak_<stamp> first) or untouched; undo uses only that record
            Write-Host "   -ConfigureUserKiCad: changing $UserCfg (record: $UserRecord)"
            foreach ($t in 'sym-lib-table', 'fp-lib-table') {
                Invoke-Checked "lib table $t" { & $KPy $RecordPy copy-missing (Join-Path $KiCad "share\kicad\template\$t") (Join-Path $UserCfg $t) --record $UserRecord }
            }
            Invoke-Checked 'kicad_quiet' { & $KPy (Join-Path $PSScriptRoot 'kicad_quiet.py') $UserCfg --record $UserRecord }
        }
    } else {
        Write-Host "   your GUI KiCad configuration ($UserCfg) is not touched (opt in with -ConfigureUserKiCad)"
    }

    # ---------- 3. uv, JRE, Freerouting, Fabrication Toolkit ----------
    Step 'uv / Java / Freerouting / Fabrication Toolkit'
    }   # -VerifyOnly skips steps 2-4 from here on
    $Uv = Join-Path $Tools 'uv\uv.exe'
    $Java = Join-Path $Tools 'jre\jdk-25.0.4.1+1-jre\bin\java.exe'
    $Jar = Join-Path $Tools 'freerouting\freerouting-2.4.1.jar'
    $FtDst = Join-Path $Tools 'fabtoolkit\plugins\fabrication_toolkit'   # repo-local copy the pipeline uses
    $FtGui = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'KiCad\9.0\scripting\plugins\fabrication_toolkit'
    $Venvs = Join-Path $Tools 'venvs'
    if (-not $VerifyOnly) {
    $UvZip = Join-Path $Dl 'uv-0.11.28.zip'
    Get-Verified 'https://github.com/astral-sh/uv/releases/download/0.11.28/uv-x86_64-pc-windows-msvc.zip' `
        $UvZip '0a23463216d09c6a72ff80ef5dc5a795f07dc1575cb84d24596c2f124a441b7b'
    if (-not (Test-Path -LiteralPath $Uv) -or (Get-FileHash -Algorithm SHA256 -LiteralPath $Uv).Hash.ToLower() -ne $L.tools.uv.sha256) {
        Expand-Archive -Force -LiteralPath $UvZip -DestinationPath (Join-Path $Tools 'uv')
    }
    $JreZip = Join-Path $Dl 'OpenJDK25U-jre_x64_windows_hotspot_25.0.4.1_1.zip'
    Get-Verified 'https://github.com/adoptium/temurin25-binaries/releases/download/jdk-25.0.4.1%2B1/OpenJDK25U-jre_x64_windows_hotspot_25.0.4.1_1.zip' `
        $JreZip '4c95451cea98556def2c54f7782933f52a26d4a36bd85e1d59f0364464828b07'
    $Java = Join-Path $Tools 'jre\jdk-25.0.4.1+1-jre\bin\java.exe'
    if (-not (Test-Path -LiteralPath $Java)) { Expand-Archive -Force -LiteralPath $JreZip -DestinationPath (Join-Path $Tools 'jre') }
    New-Item -ItemType Directory -Force -Path (Join-Path $Tools 'freerouting') | Out-Null
    $Jar = Join-Path $Tools 'freerouting\freerouting-2.4.1.jar'
    Get-Verified 'https://github.com/freerouting/freerouting/releases/download/v2.4.1/freerouting-2.4.1.jar' `
        $Jar '251101c3eeac22d7e7dfcf6796603279e5d1000283eb82d8f093780f7afc6aa9'
    $FtZip = Join-Path $Dl 'Fabrication-Toolkit-5.3.1.zip'
    Get-Verified 'https://github.com/bennymeg/Fabrication-Toolkit/releases/download/5.3.1/Fabrication-Toolkit-5.3.1.zip' `
        $FtZip '80b05531c887cca4c7d801c6613e3fdbe17ae5ec8b802e87a6d16c3b9a0f4c45'
    $FtSrc = Join-Path $Tools 'fabtoolkit\5.3.1'
    Expand-Archive -Force -LiteralPath $FtZip -DestinationPath $FtSrc
    New-Item -ItemType Directory -Force -Path $FtDst | Out-Null
    Copy-Item -Force -Path (Join-Path $FtSrc 'plugins\*') -Destination $FtDst
    if ($ConfigureUserKiCad) {
        # never a silent overwrite: an existing different file is copied to <file>.bak_<stamp> first and recorded
        Invoke-Checked 'Fabrication Toolkit (GUI copy)' { & $KPy $RecordPy copy-tree (Join-Path $FtSrc 'plugins') $FtGui --record $UserRecord }
        Write-Host "   -ConfigureUserKiCad: Fabrication Toolkit also copied to $FtGui (record: $UserRecord)"
    }

    # ---------- 4. uv Python + hashed venvs (absolute paths only) ----------
    Step 'Python 3.12.13 + venvs (hash-locked)'
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $Tools 'uv-python'
    $env:UV_CACHE_DIR          = Join-Path $Tools 'uv-cache'
    $env:UV_PYTHON_BIN_DIR     = Join-Path $Tools 'uv-python-bin'
    $env:UV_NO_CONFIG          = '1'
    $env:UV_PYTHON_INSTALL_REGISTRY = '0'
    $toolsFull = [IO.Path]::GetFullPath($Tools).TrimEnd('\') + '\'
    foreach ($v in 'UV_PYTHON_INSTALL_DIR', 'UV_CACHE_DIR', 'UV_PYTHON_BIN_DIR') {
        $val = [Environment]::GetEnvironmentVariable($v)
        if ($val.StartsWith('/') -or -not [IO.Path]::IsPathRooted($val) -or
            -not ([IO.Path]::GetFullPath($val) + '\').StartsWith($toolsFull, [StringComparison]::OrdinalIgnoreCase) -or
            $val -like 'C:\c\*') {
            Fail "$v='$val' is not an absolute path inside $toolsFull"
        }
    }
    Invoke-Checked 'uv python install' { & $Uv python install 3.12.13 --no-registry }
    foreach ($name in 'circuit', 'step', 'pcbsys') {
        $vdir = Join-Path $Venvs $name
        $vpy = Join-Path $vdir 'Scripts\python.exe'
        if (-not (Test-Path -LiteralPath $vpy)) {
            Invoke-Checked "uv venv $name" { & $Uv venv --python 3.12.13 --managed-python $vdir }
        }
        Push-Location -LiteralPath $PSScriptRoot   # lock files by relative name (see header)
        try {
            Invoke-Checked "uv pip sync $name" { & $Uv pip sync --python $vpy --require-hashes `
                --build-constraints build-constraints.txt "requirements-$name.lock.txt" }
        } finally { Pop-Location }
    }
    if ($WithAtopile) {
        Invoke-Checked 'uv python install 3.14.6' { & $Uv python install 3.14.6 --no-registry }
        $adir = Join-Path $Venvs 'atopile'
        if (-not (Test-Path -LiteralPath (Join-Path $adir 'Scripts\python.exe'))) {
            Invoke-Checked 'uv venv atopile' { & $Uv venv --python 3.14.6 --managed-python $adir }
        }
        Invoke-Checked 'atopile install' { & $Uv pip install --python (Join-Path $adir 'Scripts\python.exe') 'atopile==0.15.9' }
    }
    } else {
        # -VerifyOnly: the same repo-local uv locations (for `uv pip check` in step 6); nothing is installed
        $env:UV_PYTHON_INSTALL_DIR = Join-Path $Tools 'uv-python'
        $env:UV_CACHE_DIR          = Join-Path $Tools 'uv-cache'
        $env:UV_PYTHON_BIN_DIR     = Join-Path $Tools 'uv-python-bin'
        $env:UV_NO_CONFIG          = '1'
        $env:UV_PYTHON_INSTALL_REGISTRY = '0'
        $env:UV_OFFLINE            = '1'
        foreach ($f in $Uv, $Java, $Jar, (Join-Path $Venvs 'pcbsys\Scripts\python.exe')) {
            if (-not (Test-Path -LiteralPath $f)) { Fail "-VerifyOnly: $f is not installed (run the installer without -VerifyOnly)" }
        }
    }

    # ---------- 5. headless fab library wiring + machine paths ----------
    Step 'headless KiCad library wiring'
    $PPy = Join-Path $Venvs 'pcbsys\Scripts\python.exe'
    Invoke-Checked 'headless kicad config' { & $PPy (Join-Path $PSScriptRoot 'headless_kicad_config.py') $Pcb $KiCad }
    $paths = [ordered]@{
        repo = $Repo; pcb = $Pcb; kicad_dir = $KiCad; kicad_cli = $KCli; pcbnew_python = $KPy
        kicad_config_home = (Join-Path $Tools 'kicad_config'); echoes_fab_3d = (Join-Path $Engine 'libs\fab\echoes_fab.3dshapes')
        java = $Java; freerouting_jar = $Jar; uv = $Uv
        circuit_python = (Join-Path $Venvs 'circuit\Scripts\python.exe'); step_python = (Join-Path $Venvs 'step\Scripts\python.exe')
        pcbsys_python = $PPy; fabrication_toolkit = $FtDst
        uv_env = [ordered]@{ UV_PYTHON_INSTALL_DIR = $env:UV_PYTHON_INSTALL_DIR; UV_CACHE_DIR = $env:UV_CACHE_DIR
                             UV_PYTHON_BIN_DIR = $env:UV_PYTHON_BIN_DIR; UV_NO_CONFIG = '1'; UV_PYTHON_INSTALL_REGISTRY = '0' }
    }
    [IO.File]::WriteAllText((Join-Path $Tools 'paths.json'), ($paths | ConvertTo-Json -Depth 4), (New-Object Text.UTF8Encoding $false))  # no BOM

    # ---------- 6. verify against the lock ----------
    Step 'verify against toolchain.lock.json'
    $errs = @()
    $commit = (Get-NativeOutput $KCli @('version', '--format', 'commit'))[1].Trim()
    $wantCommit = if ($want -eq $L.tools.kicad.version) { $L.tools.kicad.commit } else { $L.tools.kicad.next_pin.commit }
    if ($commit -ne $wantCommit) { $errs += "kicad commit $commit != lock $wantCommit" }
    $pcbnew = (Get-NativeOutput $KPy @('-c', 'import pcbnew; print(pcbnew.Version())'))[1].Trim()
    if ($pcbnew -ne $want) { $errs += "pcbnew $pcbnew != $want" }
    if ($want -ne $L.tools.kicad.version) { $errs += "lock still names KiCad $($L.tools.kicad.version): re-run the demo and update tools.kicad (expected after -KiCadVersion)" }
    $jv = (Get-NativeOutput $Java @('-version'))[1]
    if ($jv -notmatch '25\.0\.4\.1\+1') { $errs += "java is not Temurin 25.0.4.1+1: $jv" }
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $Jar).Hash.ToLower() -ne $L.tools.freerouting.sha256) { $errs += 'freerouting jar sha mismatch' }
    foreach ($name in 'circuit', 'step', 'pcbsys') {
        $vpy = Join-Path $Venvs "$name\Scripts\python.exe"
        $pv = (Get-NativeOutput $vpy @('-c', 'import sys; print(sys.version.split()[0])'))[1].Trim()
        if ($pv -ne '3.12.13') { $errs += "$name venv python $pv != 3.12.13" }
        Push-Location -LiteralPath $Tools   # SKiDL drops skidl_REPL.* into the cwd on import
        try {
            $imp = @{ circuit = 'import skidl, kicad_sch_api, pymupdf, jsonschema, easyeda2kicad'; step = 'import OCP'; pcbsys = 'import jsonschema, pytest' }[$name]
            if ((Get-NativeOutput $vpy @('-c', $imp))[0] -ne 0) { $errs += "$name venv import check failed" }
        } finally { Pop-Location }
        if ((Get-NativeOutput $Uv @('pip', 'check', '--python', $vpy))[0] -ne 0) { $errs += "$name venv uv pip check failed" }
    }
    if (-not (Test-Path -LiteralPath (Join-Path $FtDst 'cli.py'))) { $errs += 'Fabrication Toolkit plugin missing' }
    if (-not $StrayExisted -and (Test-Path -LiteralPath $StrayRoot)) {
        $errs += "$StrayRoot was created during this run (a tool received a non-Windows path). It is left in place for you to inspect; report this as a bug"
    }
    if ($errs.Count) { Fail ($errs -join '; ') }
    Write-Host "   kicad-cli $have ($commit); java 25.0.4.1+1; freerouting 2.4.1; venvs circuit/step/pcbsys on 3.12.13"

    # ---------- 7. self-test ----------
    # EXPERIMENTAL. Two parts, each of which can only run when its inputs exist on this machine:
    #   - the test board build needs the footprint library that TestBoard1LedPCB\lib\fetch_lib.py fetches from the
    #     parts supplier you configure (not shipped, never fetched by the installer): absent -> SKIPPED, not failed;
    #   - gate G0 compares toolchain.lock.json against capability-demo and calibration evidence that only a local run
    #     produces (CapabilityDemoPCB\run_demo.py, pcbsys step-cal / rules-cal ...): on a fresh checkout it cannot
    #     PASS. Its status is printed, and a non-PASS G0 does not fail the install.
    # A test board build that RUNS and fails still fails the install.
    if (-not $SkipSelfTest) {
        Step 'self-test (experimental): test board build (results only) + G0 gate status'
        $CPy = Join-Path $Venvs 'circuit\Scripts\python.exe'
        $tbLib = Join-Path $Pcb 'TestBoard1LedPCB\lib\Echoes_FAB.pretty'
        $tbRan = $false
        if (Test-Path -LiteralPath $tbLib) {
            $tb = Get-NativeOutput $CPy @((Join-Path $Pcb 'TestBoard1LedPCB\build.py'), '--selftest')
            $tbRan = $true
            $tbLine = ($tb[1] -split "`n" | Where-Object { $_ -like 'EVIDENCE*' }) -join ''
            Write-Host "   testboard: exit $($tb[0]) $tbLine"
        } else {
            Write-Host "   testboard: SKIPPED (no $tbLib; configure a parts source and run TestBoard1LedPCB\lib\fetch_lib.py, see docs\your-own-fab-and-supplier.md)" -ForegroundColor Yellow
        }
        # the driver runs isolated like the gate checkers (-I: no cwd / script dir / PYTHON* env on sys.path)
        Push-Location -LiteralPath $Tools
        try { $g0 = Get-NativeOutput $PPy @('-I', '-B', '-X', 'utf8', (Join-Path $Engine 'pcbsys\boot.py'), 'gate', 'run', 'G0', '--design', 'CapabilityDemoPCB') }
        finally { Pop-Location }
        $g0Status = if ($g0[1] -match '"status":\s*"(\w+)"') { $Matches[1] } else { 'UNKNOWN' }
        Write-Host "   G0: exit $($g0[0]) status $g0Status"
        if ($g0Status -ne 'PASS') {
            Write-Host '   G0 is not PASS: expected until the capability demo and the calibrations were run on this machine (README, Status)' -ForegroundColor Yellow
        }
        if (-not $StrayExisted -and (Test-Path -LiteralPath $StrayRoot)) {
            Fail "$StrayRoot was created during the self-test (a tool received a non-Windows path). It is left in place for you to inspect; report this as a bug"
        }
        if ($tbRan -and $tb[0] -ne 0) {
            Write-Host 'SELFTEST FAIL' -ForegroundColor Red
            Fail "self-test failed (testboard exit $($tb[0])).`n$($tb[1])"
        }
        if ($tbRan -and $g0Status -eq 'PASS') { Write-Host 'SELFTEST PASS' -ForegroundColor Green }
        else { Write-Host "SELFTEST INCOMPLETE (testboard $(if ($tbRan) { 'ran' } else { 'skipped' }), G0 $g0Status): the tools are installed; the pipeline is not proven on this machine" -ForegroundColor Yellow }
    }
    Write-Host 'INSTALL_OK'
    exit 0
} catch {
    Fail $_.Exception.Message
}
