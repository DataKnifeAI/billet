#!/usr/bin/env bash
# Build a billet release artifact: dist/billet-<version>.tar.gz + dist/SHA256SUMS.
#
# Usage:
#   scripts/build_release.sh [vX.Y.Z]
#
# Without an argument, uses the exact tag on HEAD (git describe --tags --exact-match).
# BILLET_DIST overrides the output directory (default: ./dist).
set -euo pipefail

ROOT="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
OUT="${BILLET_DIST:-$ROOT/dist}"
VERSION="${1:-}"

if [[ -z "$VERSION" ]]; then
  VERSION="$(git -C "$ROOT" describe --tags --exact-match 2>/dev/null || true)"
fi
if [[ -z "$VERSION" ]]; then
  echo "usage: scripts/build_release.sh vX.Y.Z (or run on a tagged commit)" >&2
  exit 2
fi
if [[ ! "$VERSION" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "ERROR: VERSION must be a SemVer tag like v1.2.3 (got: $VERSION)" >&2
  exit 2
fi

NUM="${VERSION#v}"
NAME="billet-${NUM}"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
DEST="$STAGE/$NAME"
mkdir -p "$DEST"

cp -a "$ROOT/bin" "$ROOT/lib" "$ROOT/install.sh" "$ROOT/models.json" \
      "$ROOT/README.md" "$ROOT/LICENSE" "$ROOT/docs" "$DEST/"
printf '%s\n' "$VERSION" >"$DEST/VERSION"
find "$DEST" -name '__pycache__' -type d -prune -exec rm -rf {} +

# Smoke the staged copy before packaging it: shell syntax + the model table CLI
# must load and emit at least one row.
bash -n "$DEST/bin/billet" "$DEST/install.sh"
python3 "$DEST/lib/models.py" --table "$DEST/models.json" list --json \
  | python3 -c 'import json, sys; d = json.load(sys.stdin); raise SystemExit(0 if d.get("models") else 1)'

mkdir -p "$OUT"
rm -f "$OUT/${NAME}.tar.gz" "$OUT/SHA256SUMS"
tar -czf "$OUT/${NAME}.tar.gz" -C "$STAGE" "$NAME"
(cd "$OUT" && sha256sum "${NAME}.tar.gz" >SHA256SUMS)

echo "Built: $OUT/${NAME}.tar.gz"
cat "$OUT/SHA256SUMS"
