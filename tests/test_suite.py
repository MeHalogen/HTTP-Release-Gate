"""Exercise suite validation, typed assertions, timeouts and CI evidence."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from http_release_gate.cli import main
from http_release_gate.lab import LabService, serve


class SuiteTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = Path(temp.name) / "gate.yml"
        self.xml = Path(temp.name) / "gate.xml"

    def invoke(self, *args):
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            try:
                status = main(list(args))
            except SystemExit as exc:
                status = exc.code
        return status, output.getvalue()

    def test_all_endpoints_run_and_any_failure_blocks(self):
        with serve(LabService()) as url:
            self.config.write_text(f"""port: {url.rsplit(':', 1)[1]}
timeout-ms: 1500
endpoints:
  - route: /work
    samples: 1
    require-key: status
    expect-json: '"private-fixture"'
  - route: /work
    samples: 3
    require-key: status
""")
            code, output = self.invoke("--config", str(self.config), "--junit", str(self.xml))
        self.assertEqual(code, 1, output)
        data = json.loads(output)
        self.assertEqual(data["decision"], "block")
        self.assertEqual(data["endpoints"][0]["outcomes"], {"value_mismatch": 1})
        self.assertEqual(data["endpoints"][1]["outcomes"], {"ok": 3})
        root = ET.parse(self.xml).getroot()
        self.assertEqual(root.get("tests"), "2")
        self.assertEqual(len(root.findall("testcase/failure")), 1)
        for secret in ["private-fixture", "/work"]:
            self.assertNotIn(secret, self.xml.read_text() + output)

    def test_all_invalid_policies_fail_before_traffic(self):
        base = "port: 8001\nendpoints:\n  - route: /ok\n"
        for suffix in ["  - route: //other", "    timeout-ms: 0", "    min-pct: false",
                       "    samples: 0", "    samples: 2\n    samples: 5",
                       "    expect-json: '1'", "    unknown: secret-string", "  - &ref {route: /x}",
                       "  - !!python/object:fake {}", "port: 9000", "  - route: /x\n    samples: 2.0"]:
            self.config.write_text(base + suffix)
            with self.subTest(suffix=suffix), patch("http_release_gate.cli.probe") as probe:
                code, output = self.invoke("--config", str(self.config))
                self.assertEqual(code, 2)
                self.assertNotIn("secret-string", output)
                probe.assert_not_called()

    def test_configuration_does_not_ignore_single_route_options(self):
        self.config.write_text("port: 8001\nendpoints: [{route: /work}]")
        with patch("http_release_gate.cli.probe") as probe:
            for opts in [("--min-pct", "99"), ("--auth-env", "TOKEN"), ("--method", "POST"),
                         ("--route", "/other"), ("--format", "prometheus")]:
                self.assertEqual(self.invoke("--config", str(self.config), *opts)[0], 2)
            probe.assert_not_called()

    @patch("http_release_gate.cli.HTTPConnection")
    def test_exact_type_and_timeout(self, connection):
        response = connection.return_value.getresponse.return_value
        response.status, response.length, response.read.return_value = 200, 0, b'{"flag":true}'
        for expected, status in [("true", 0), ("1", 1), ('"true"', 1), ("null", 1)]:
            result, output = self.invoke("--port", "8001", "--timeout-ms", "125",
                                         "--samples", "1", "--require-key", "flag", "--expect-json", expected)
            self.assertEqual(result, status, output)
        self.assertTrue(all(c.kwargs["timeout"] == 0.125 for c in connection.call_args_list))
        self.assertEqual(connection.call_count, 8)

    def test_unsafe_timeout_or_expectation(self):
        with patch("http_release_gate.cli.probe") as probe:
            for opts in [("--timeout-ms", "0"), ("--timeout-ms", "60001"), ("--expect-json", "null"),
                         ("--require-key", "x", "--expect-json", "NaN"),
                         ("--require-key", "x", "--expect-json", "[]")]:
                self.assertEqual(self.invoke("--port", "8001", *opts)[0], 2)
            probe.assert_not_called()

    def test_junit_preserves_previous_result(self):
        args = ["--junit", str(self.xml), "--samples", "1"]
        self.assertEqual(self.invoke("--demo", "healthy", *args)[0], 0)
        original = self.xml.read_bytes()
        self.assertEqual(ET.fromstring(original).get("failures"), "0")
        self.assertEqual(self.invoke("--demo", "login", *args)[0], 2)
        self.assertEqual(self.xml.read_bytes(), original)
