#!/usr/bin/env bash
# Run the repo's unmarked tests on Windows from WSL, as the GitHub Actions
# windows-latest job does: no .env.local, so footage, lightcraft and gui tests skip.
#
#   factory/checks-windows.sh [git-ref]      default ref: HEAD of the current directory
#
# The ref's tracked files are exported to a fresh folder under the Windows TEMP
# directory, checked there with the Windows uv, and the folder is removed afterwards.
# Exit 0 only when ruff and pytest pass on Windows.
set -euo pipefail

ref="${1:-HEAD}"
command -v uv.exe >/dev/null || { echo "checks-windows: uv.exe is not on PATH" >&2; exit 2; }
command -v powershell.exe >/dev/null || { echo "checks-windows: powershell.exe is not on PATH (not WSL?)" >&2; exit 2; }

sha="$(git rev-parse --short "$ref")"
win_temp="$(powershell.exe -NoProfile -Command '[IO.Path]::GetTempPath()' | tr -d '\r')"
win_temp="${win_temp%\\}"
dir="$(wslpath "$win_temp")/lapse-checks-$sha-$$"
trap 'rm -rf "$dir"' EXIT

mkdir "$dir"
git archive "$ref" | tar -x -C "$dir"
cd "$dir"
echo "checks-windows: $ref ($sha) in $win_temp\\$(basename "$dir")"
uv.exe sync --locked
uv.exe run ruff check
uv.exe run ruff format --check
uv.exe run pytest
echo "CHECKS-WINDOWS: PASS ($sha)"
