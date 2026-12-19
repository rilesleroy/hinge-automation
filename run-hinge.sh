#!/usr/bin/env bash
# Cross-platform launcher for Linux and macOS. Windows users can keep run-hinge.ps1.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

if [[ ! -x "$ROOT/.venv/bin/python" ]]; then
  if ! command -v uv >/dev/null 2>&1; then
    echo "ERROR: uv not found. Install it with: pip install uv" >&2
    exit 1
  fi
  echo "creating python environment with uv (one time)..."
  uv sync --quiet --project "$ROOT"
fi

exec "$ROOT/.venv/bin/python" "$ROOT/tools/launcher.py" "$@"
