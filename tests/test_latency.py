"""Boundary tests for the release decision and timings over a real TCP connection."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from http_release_gate.cli import check, compare, prometheus, render
from http_release_gate.report import explain, html_report

ROOT = Path(__file__).resolve().parents[1]
MS = 1_000_000


def measure(durations, limit=100, errors=0):
    outcomes = ["ok"] * (1 + len(durations) - errors) + ["transport_error"] * errors
    clock = [instant for n, duration in enumerate(durations)
             for instant in (n * 1000 * MS, n * 1000 * MS + duration)]
    with patch("http_release_gate.cli.probe", side_effect=outcomes), \
            patch("http_release_gate.cli.time.perf_counter_ns", side_effect=clock):
        return check(8001, "/ready", "/work", len(durations), 95, None, limit)


class LatencyTests(unittest.TestCase):
    def test_nearest_rank_boundary_and_original_order(self):
        sample = measure([600 * MS] + [100 * MS] * 19)
        self.assertEqual(sample["decision"], "pass")
        self.assertEqual(sample["p95_ms"], 100)
        self.assertEqual(sample["durations_ms"][0], 600)
        self.assertEqual(sample["error_pct"], 0)
        self.assertIn("release_check_p95_seconds 0.1", prometheus(sample))
        self.assertIn("release_check_max_p95_seconds 0.1", prometheus(sample))

    def test_no_rounding_before_gate(self):
        sample = measure([100 * MS + 1] * 2 + [1] * 18)
        self.assertEqual(sample["decision"], "block")
        self.assertEqual(sample["success_pct"], 100)
        self.assertIn("100.000001 ms", render(sample))
        self.assertIn("p95 budget", html_report(sample))
        self.assertNotIn("below the required", explain(sample))

    def test_no_limit_only_observes(self):
        sample = measure([700 * MS], limit=None)
        self.assertEqual(sample["decision"], "pass")
        self.assertEqual(sample["p95_ms"], 700)
        self.assertNotIn("release_check_max_p95_seconds", prometheus(sample))

    def test_errors_and_latency_can_fail_together(self):
        sample = measure([1] * 18 + [200 * MS] * 2, errors=2)
        self.assertEqual(sample["error_pct"], 10)
        self.assertIn("below the required", explain(sample))
        self.assertIn("p95 budget", explain(sample))

    def test_reference_and_candidate_limits(self):
        fast = measure([1])
        slow = measure([400 * MS])
        blocked = compare(slow, fast, 100)
        self.assertEqual(blocked["decision"], "block")
        self.assertIn("Baseline failed", explain(blocked))
        self.assertIn("p95 budget", explain(blocked))
        self.assertEqual(compare(fast, slow, 100)["decision"], "block")

    def test_failed_readiness_has_no_timings(self):
        with patch("http_release_gate.cli.probe", return_value="http_503") as probe:
            report = check(1, "/ready", "/work", 20, 95, None, 100)
        probe.assert_called_once()
        self.assertEqual(report["decision"], "block")
        self.assertIsNone(report["p95_ms"])
        self.assertIsNone(report["error_pct"])
        self.assertIn("release_check_p95_seconds NaN", prometheus(report))
        self.assertIn("Skipped", html_report(report))

    def test_invalid_budget(self):
        for bad in ("0", "-1", "1.1", "nan"):
            cli = [sys.executable, str(ROOT / "release_check.py"), "--port", "8001", "--max-p95-ms", bad]
            self.assertEqual(subprocess.run(cli, capture_output=True, timeout=5).returncode, 2)

    def test_action_blocks_delayed_http_200_body_without_json_check(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                if self.path == "/work":
                    time.sleep(0.03)
                self.wfile.write(b"ok")

            def log_message(self, *args):
                pass

        with HTTPServer(("127.0.0.1", 0), Handler) as server, tempfile.TemporaryDirectory() as tmp:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                outputs = Path(tmp) / "outputs"
                summary = Path(tmp) / "summary"
                env = dict(os.environ, CHECK_PORT=str(server.server_port), CHECK_READY="/ready",
                           CHECK_WORK="/work", CHECK_KEY="", CHECK_SAMPLES="3", CHECK_MIN="100",
                           CHECK_P95="5", CHECK_BASELINE="", CHECK_DROP="",
                           GITHUB_OUTPUT=str(outputs), GITHUB_STEP_SUMMARY=str(summary))
                result = subprocess.run([sys.executable, str(ROOT / "tools/action_gate.py")],
                                        env=env, cwd=tmp, capture_output=True, text=True, timeout=10)
            finally:
                server.shutdown()
                worker.join()
            self.assertEqual(result.returncode, 1, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["outcomes"], {"ok": 3})
            self.assertGreater(data["p95_ms"], 5)
            self.assertIn("p95 budget", summary.read_text(encoding="utf-8"))
            self.assertIn("p95-ms=", outputs.read_text())
            self.assertIn("error-pct=0.0", outputs.read_text())
