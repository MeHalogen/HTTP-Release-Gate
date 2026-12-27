"""End-to-end checks for comparison policy, portable distribution and CI output."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from http_release_gate.cli import check, compare, prometheus
from http_release_gate.lab import LabService, serve
from tools.build_zipapp import build

ROOT = Path(__file__).resolve().parents[1]


def sample(successes, size=20, minimum=95):
    responses = ["ok"] * (successes + 1) + ["http_503"] * (size - successes)
    with patch("http_release_gate.cli.probe", side_effect=responses):
        return check(1, "/ready", "/work", size, minimum, None)


class ComparisonTests(unittest.TestCase):
    def test_passes_alone_but_fails_relative_to_baseline(self):
        stable, next_build = sample(20), sample(19)
        self.assertEqual(next_build["decision"], "pass")
        report = compare(stable, next_build, 0)
        self.assertEqual(report["decision"], "block")
        self.assertEqual(report["drop_pp"], 5)
        self.assertEqual(report["reason"], "drop")
        self.assertEqual(compare(stable, next_build, 5)["decision"], "pass")

    def test_unhealthy_baseline_cannot_approve_candidate(self):
        report = compare(sample(18), sample(20), 100)
        self.assertEqual((report["decision"], report["reason"]), ("block", "baseline"))

    def test_absolute_minimum_still_applies(self):
        self.assertEqual(compare(sample(20), sample(18), 100)["decision"], "block")

    def test_fractional_drop(self):
        self.assertEqual(compare(sample(3, 3), sample(2, 3, 60), 33)["decision"], "block")
        self.assertEqual(compare(sample(3, 3), sample(2, 3, 60), 34)["decision"], "pass")

    def test_improvement(self):
        self.assertEqual(compare(sample(19), sample(20), 0)["decision"], "pass")

    def test_unready_candidate_no_success_measurement(self):
        with patch("http_release_gate.cli.probe", return_value="http_503"):
            failed = check(1, "/ready", "/work", 20, 95, None)
        report = compare(sample(20), failed, 0)
        self.assertEqual(report["decision"], "block")
        self.assertIsNone(report["drop_pp"])
        self.assertIn("release_check_success_ratio NaN", prometheus(report))

    def test_metric_ratios(self):
        lines = prometheus(compare(sample(20), sample(19), 0)).splitlines()
        for item in ["passed 0", "success_ratio 0.95", "baseline_ratio 1.0", "failures 1"]:
            self.assertIn("release_check_" + item, lines)

    def test_portable_and_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "release-check.pyz"
            build(app)
            html = Path(tmp) / "check.html"
            args = [sys.executable, "-I", "-S", str(app), "--demo", "drift", "--html", str(html)]
            run = subprocess.run(args, cwd=tmp, capture_output=True, text=True, timeout=10)
            self.assertEqual(run.returncode, 1, run.stderr)
            report = json.loads(run.stdout)
            self.assertEqual(report["failures"], [{"request": 9, "outcome": "http_503"}])
            page = html.read_text(encoding="utf-8")
            self.assertIn("#9 http_503", page)
            self.assertNotIn("<script", page)
            result = subprocess.run(args, cwd=tmp, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(html.read_text(encoding="utf-8"), page)

    def test_login(self):
        result = subprocess.run([sys.executable, str(ROOT / "release_check.py"), "--demo", "login"],
                                capture_output=True, text=True, timeout=8)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["outcomes"], {"invalid_json": 20})

    def test_action_step_with_real_services(self):
        service = LabService()
        service.activate("drift")
        with tempfile.TemporaryDirectory() as tmp, serve(LabService()) as old, serve(service) as new:
            outputs = Path(tmp) / "outputs"
            summary = Path(tmp) / "summary"
            env = dict(os.environ, CHECK_PORT=new.split(":")[-1], CHECK_BASELINE=old.split(":")[-1],
                       CHECK_KEY="status", CHECK_MIN="95", CHECK_WORK="/work", CHECK_READY="/ready",
                       CHECK_DROP="0", CHECK_SAMPLES="20", GITHUB_OUTPUT=str(outputs),
                       GITHUB_STEP_SUMMARY=str(summary))
            result = subprocess.run([sys.executable, str(ROOT / "tools/action_gate.py")],
                                    env=env, cwd=tmp, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("decision=block", outputs.read_text())
            self.assertIn("19/20", summary.read_text(encoding="utf-8"))

    def test_invalid_combinations(self):
        for args in [["--port", "8000", "--baseline-port", "8000"], ["--demo", "drift", "--max-drop-pp", "-1"],
                     ["--demo", "healthy", "--baseline-port", "8000"], ["--port", "8080", "--max-drop-pp", "1"]]:
            run = subprocess.run([sys.executable, str(ROOT / "release_check.py"), *args],
                                 capture_output=True, timeout=6)
            self.assertEqual(run.returncode, 2, args)
