#!/usr/bin/env bash
# Run against tools/ci_service.py. The same budget governs both endpoints.
set -eu
check() {
  python3 -I -S evidence/release-check.pyz --port 18887 --work "/$1" \
    --require-key products --min-pct 100 --max-p95-ms 250 --samples 20 \
    --html "evidence/$1.html" --format json > "evidence/$1.json"
}
check work
status=0
check slow || status=$?
test "$status" = 1
python3 - <<'PY'
import json
from pathlib import Path
for route, decision in [("work", "pass"), ("slow", "block")]:
    data = json.loads(Path(f"evidence/{route}.json").read_text())
    assert data["outcomes"] == {"ok": 20}, data
    assert data["decision"] == decision, data
    assert data["latency_exceeded"] == (route == "slow")
    assert data["max_p95_ms"] == 250
    print(route, decision, data["p95_ms"], "ms")
PY
