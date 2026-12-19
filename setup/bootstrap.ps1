# Idempotent setup: find Python >= 3.10, create (or reuse) the virtual environment .venv in
# the repository, install the CLI into it in editable mode, run the doctor.
# Safe to run repeatedly. It does not touch Fusion; run `echoes install` afterwards.
#
# Exit code: 0 only when every step worked and the doctor found nothing but the checks
# that are expected before `echoes install` has run and Fusion is started. Any other
# problem (no Python, venv or pip failure, a blocking doctor check) exits nonzero.
$ErrorActionPreference = 'Continue'
Set-Location (Join-Path $PSScriptRoot '..')
$repo = (Get-Location).Path

function Stop-Bootstrap([string]$message, [int]$code = 1) {
    [Console]::Error.WriteLine("bootstrap FAILED: " + $message)
    exit $code
}

function Test-Python([string[]]$cmd) {
    try {
        $exe = $cmd[0]; $rest = @()
        if ($cmd.Length -gt 1) { $rest = $cmd[1..($cmd.Length - 1)] }
        & $exe @rest -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" 2>$null
        return ($LASTEXITCODE -eq 0)
    } catch { return $false }
}

$venv = Join-Path $repo '.venv'
$venvPy = Join-Path $venv 'Scripts\python.exe'

if (Test-Path $venvPy) {
    if (-not (Test-Python @($venvPy))) {
        Stop-Bootstrap "$venv exists but its Python is older than 3.10 or does not run. Delete the .venv folder and re-run."
    }
    Write-Host "using existing virtual environment: $venv"
} else {
    $py = $null
    foreach ($cand in @(@('py', '-3.13'), @('py', '-3.12'), @('py', '-3.11'), @('py', '-3.10'), @('python3'), @('python'))) {
        if (Test-Python $cand) { $py = $cand; break }
    }
    if (-not $py) {
        Stop-Bootstrap "Python 3.10 or newer is required. Install it from https://www.python.org/downloads/ (or 'winget install Python.Python.3.12') and re-run."
    }
    $exe = $py[0]; $pre = @()
    if ($py.Length -gt 1) { $pre = $py[1..($py.Length - 1)] }
    Write-Host ("creating virtual environment $venv with: " + ($py -join ' '))
    & $exe @pre -m venv $venv
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPy)) {
        Stop-Bootstrap "could not create the virtual environment at $venv (python -m venv exit code $LASTEXITCODE)."
    }
}

& $venvPy -m pip install -e $repo
if ($LASTEXITCODE -ne 0) {
    Stop-Bootstrap "pip install -e . failed (exit code $LASTEXITCODE); see the pip output above. It needs network access to fetch setuptools. Without an install the CLI still runs as: & ""$venvPy"" cli/echoes.py <command>" $LASTEXITCODE
}

$echoes = Join-Path $venv 'Scripts\echoes.exe'
if (-not (Test-Path $echoes)) {
    Stop-Bootstrap "pip reported success but $echoes was not created."
}

# --pre-install: exit 0 when the only failed checks are the expected ones on a machine
# where `echoes install` has not run and Fusion is not started (listed in "setup_pending").
# A blocking check (listed in "blocking") gives a nonzero exit code.
$doctor = & $echoes doctor --json --pre-install
$code = $LASTEXITCODE
if ($code -ne 0) {
    Write-Output $doctor
    Stop-Bootstrap "echoes doctor reported a blocking problem (see ""blocking"" and each failed check's ""fix"" in the JSON above)." $code
}
Write-Host "bootstrap ok. The CLI is $echoes"
Write-Host "  (activate the environment to get 'echoes' on PATH: .venv\Scripts\Activate.ps1)"
Write-Host "Checks listed under ""setup_pending"" below are expected now. Next: & ""$venvPy"" cli/echoes.py install, then start Fusion."
Write-Output $doctor
exit 0
