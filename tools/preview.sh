#!/usr/bin/env bash
# Capture the actual runner reports without drawing or substituting timings.
set -eu
for route in work slow; do
  google-chrome --headless --no-sandbox --disable-gpu --hide-scrollbars --window-size=920,610 \
    --screenshot="$RUNNER_TEMP/$route.png" "file://$PWD/evidence/$route.html"
done
if ! command -v convert >/dev/null; then
  sudo apt-get update -qq
  sudo apt-get install -y imagemagick >/dev/null
fi
convert -delay 300 "$RUNNER_TEMP/work.png" "$RUNNER_TEMP/slow.png" -loop 0 evidence/latency.gif
test -s evidence/latency.gif
