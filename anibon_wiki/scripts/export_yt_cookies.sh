#!/usr/bin/env bash
set -euo pipefail

OUT="${1:-$HOME/youtube_cookies.txt}"
BROWSER="${2:-chrome}"
TEST_URL="${3:-https://www.youtube.com/watch?v=AsM-Lj9yDL8}"

if ! command -v yt-dlp >/dev/null 2>&1; then
  echo "ERROR: yt-dlp not found in PATH" >&2
  exit 1
fi

umask 077
echo "Exporting $BROWSER cookies via yt-dlp to $OUT (and verifying access)..."
yt-dlp \
  --cookies-from-browser "$BROWSER" \
  --cookies "$OUT" \
  --no-playlist \
  --simulate \
  --print "%(id)s (%(duration)ss)" \
  "$TEST_URL"

if [ -s "$OUT" ]; then
  chmod 600 "$OUT"
  echo "OK: saved $(wc -l < "$OUT" | tr -d ' ') lines to $OUT (mode 600)"
else
  echo "ERROR: $OUT was not created or is empty." >&2
  exit 1
fi
