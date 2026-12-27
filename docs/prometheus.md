# View release checks in Grafana

This integration exports one Prometheus text snapshot per run. Use it on a persistent runner with [node_exporter's textfile collector](https://github.com/prometheus/node_exporter#textfile-collector) enabled and scraped by Prometheus. An ephemeral GitHub runner will disappear after the job. Use the built-in job summary there.

Inspect a snapshot. The p95 work duration is exported in seconds as `release_check_p95_seconds`. Setting a budget adds `release_check_max_p95_seconds`.

```sh
python3 -m http_release_gate --demo healthy --max-p95-ms 350 --format prometheus
```

For a real build set `TEXTFILE_DIR` to your configured collector directory. Run this from the repository root. The shell publishes a complete snapshot even on a blocked build. It preserves the gate's exit status. Use a dedicated collector target for each service.

```bash
set -eu
: "${TEXTFILE_DIR:?Set your collector directory}"
tmp=$(mktemp "$TEXTFILE_DIR/release_check.XXXXXX")
trap 'rm -f "$tmp"' EXIT
status=0
python3 -m http_release_gate --baseline-port 8000 --port 8001 \
  --ready /health --work /api/products --require-key products --max-p95-ms 350 \
  --format prometheus > "$tmp" || status=$?
if [ "$status" -le 1 ] && grep -q '^release_check_timestamp_seconds ' "$tmp"; then
  chmod 644 "$tmp"
  mv "$tmp" "$TEXTFILE_DIR/release_check.prom"
else
  exit 2
fi
exit "$status"
```

Import [grafana.json](../monitoring/grafana.json) into Grafana. Select the Prometheus data source and instance in the dashboard. Check that your Prometheus query returns one series for `release_check_passed` per instance. The baseline only appears for comparison runs. A missing workload sample is exported as NaN.

The graph shows snapshots as scraped, so it can miss checks that overwrite one another between scrapes. A last-known pass can be stale. Check the age with `time() - release_check_timestamp_seconds` and set a freshness policy suitable for your release frequency. Use CI reports for individual release history. The checker never connects to Grafana or Prometheus itself.

For single-route checks the readiness gauge is NaN because the probe was skipped. Existing metric names keep the `release_check_` prefix for compatibility.
