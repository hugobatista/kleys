#!/bin/sh
# Start the kleys tear host with the project's environment.
# keyrings.alt is an optional extra, so ask uv to provide it.
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
exec uv run --directory "$repo" --extra headless \
    python "$repo/tear/kleys_host.py"
