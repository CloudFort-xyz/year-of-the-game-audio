#!/usr/bin/env sh
# Linux/macOS: needs git, uv and ffmpeg on the PATH. Updates this repo, then renders. See README.md.
set -e
cd "$(dirname "$0")"
git pull --ff-only --quiet origin main || echo "Couldn't update this repo; carrying on with the copy here."
exec uv run --quiet --no-project --python 3.12 render/render.py "$@"
