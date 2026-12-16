#!/usr/bin/env bash
# Local foreground launcher. Stop the previous tunnel before running.
set -euo pipefail
cd -- "$(dirname -- "$0")"
command -v tunnel-client >/dev/null || { echo 'Missing tunnel-client' >&2; exit 1; }
rm -f -- .head-enabled
if sha=$(git rev-parse --verify --quiet refs/ava/staged); then
    git diff --no-ext-diff --no-textconv HEAD "$sha" --
    printf 'Type apply to install %s, or Enter to keep current: ' "$sha"
    read -r answer
    if [[ "$answer" == apply ]]; then
        .venv/bin/python updater.py apply "$sha"
    fi
fi
exec tunnel-client run --profile ava-tar
