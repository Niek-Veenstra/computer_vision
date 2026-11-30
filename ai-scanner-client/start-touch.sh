#!/usr/bin/env bash
set -euo pipefail

# Desktop launchers do not start in the project directory.
project_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$project_dir"
mkdir -p .state
exec >> .state/touch.log 2>&1
printf '\n--- AI Scanner Touch · %s ---\n' "$(date -Is)"
exec "$project_dir/scanner" touch --dev "$@"
