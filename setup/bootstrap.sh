#!/usr/bin/env bash
# Idempotent setup: find Python >= 3.10, create (or reuse) the virtual environment .venv in
# the repository, install the CLI into it in editable mode, run the doctor.
# Safe to run repeatedly. It does not touch Fusion; run `echoes install` afterwards.
#
# Exit code: 0 only when every step worked and the doctor found nothing but the checks
# that are expected before `echoes install` has run and Fusion is started. Any other
# problem (no Python, venv or pip failure, a blocking doctor check) exits nonzero.
set -u
cd "$(dirname "$0")/.." || { echo "bootstrap FAILED: cannot enter the repository folder" >&2; exit 1; }
REPO="$(pwd)"

fail() {  # fail <message> [exit code]
  echo "bootstrap FAILED: $1" >&2
  exit "${2:-1}"
}

py_ok() { "$@" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; }

VENV="$REPO/.venv"
venv_bin() {  # prints the folder holding the venv's executables, if the venv exists
  if [ -x "$VENV/bin/python" ]; then echo "$VENV/bin"
  elif [ -x "$VENV/Scripts/python.exe" ]; then echo "$VENV/Scripts"   # Windows (Git Bash)
  fi
}

BIN="$(venv_bin)"
if [ -n "$BIN" ]; then
  py_ok "$BIN/python" || fail "$VENV exists but its Python is older than 3.10 or does not run. Delete the .venv folder and re-run."
  echo "using existing virtual environment: $VENV"
else
  PY=""
  for cand in python3.13 python3.12 python3.11 python3.10 python3 python; do
    if command -v "$cand" >/dev/null 2>&1 && py_ok "$cand"; then PY="$cand"; break; fi
  done
  [ -n "$PY" ] || fail "Python 3.10 or newer is required. Install it (https://www.python.org/downloads/ or 'brew install python') and re-run."
  echo "creating virtual environment $VENV with $("$PY" --version 2>&1) at $(command -v "$PY")"
  "$PY" -m venv "$VENV" || fail "could not create the virtual environment at $VENV (python -m venv exit code $?)." $?
  BIN="$(venv_bin)"
  [ -n "$BIN" ] || fail "python -m venv reported success but $VENV holds no python."
fi

"$BIN/python" -m pip install -e "$REPO"
code=$?
[ "$code" -eq 0 ] || fail "pip install -e . failed (exit code $code); see the pip output above. It needs network access to fetch setuptools. Without an install the CLI still runs as: \"$BIN/python\" cli/echoes.py <command>" "$code"

ECHOES="$BIN/echoes"
[ -x "$ECHOES" ] || [ -x "$ECHOES.exe" ] || fail "pip reported success but $ECHOES was not created."

# --pre-install: exit 0 when the only failed checks are the expected ones on a machine
# where `echoes install` has not run and Fusion is not started (listed in "setup_pending").
# A blocking check (listed in "blocking") gives a nonzero exit code.
doctor="$("$ECHOES" doctor --json --pre-install)"
code=$?
if [ "$code" -ne 0 ]; then
  printf '%s\n' "$doctor"
  fail "echoes doctor reported a blocking problem (see \"blocking\" and each failed check's \"fix\" in the JSON above)." "$code"
fi
echo "bootstrap ok. The CLI is $ECHOES"
echo "  (activate the environment to get 'echoes' on PATH: source \"$BIN/activate\")"
echo "Checks listed under \"setup_pending\" below are expected now. Next: \"$BIN/python\" cli/echoes.py install, then start Fusion."
printf '%s\n' "$doctor"
exit 0
