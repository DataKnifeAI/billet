#!/usr/bin/env bash
# Bootstrap billet — clone or refresh, then run billet install.
set -euo pipefail

REPO="${BILLET_REPO:-https://github.com/DataKnifeAI/billet.git}"
DIR="${BILLET_DIR:-$HOME/.local/share/billet/src}"

if [[ -d "$DIR/.git" ]]; then
  git -C "$DIR" pull --ff-only
else
  mkdir -p "$(dirname "$DIR")"
  git clone "$REPO" "$DIR"
fi

exec "$DIR/bin/billet" update
