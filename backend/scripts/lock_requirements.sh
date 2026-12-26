#!/usr/bin/env bash
# Regenerate the locked requirement files. Pass --upgrade to move versions.
set -euo pipefail
cd "$(dirname "$0")/.."
opts=(--universal --python-version 3.12 --generate-hashes --quiet
      --custom-compile-command "scripts/lock_requirements.sh")
uv pip compile requirements.in -o requirements.txt "${opts[@]}" "$@"
uv pip compile requirements-dev.in -o requirements-dev.txt "${opts[@]}" "$@"
