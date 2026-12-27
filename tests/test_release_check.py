"""Exercise CLI decisions over HTTP using only the standard library."""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import subprocess
import sys
import threading
import unittest

from http_release_gate.cli import check, probe


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        self.server.count += 1
        if self.path in ("/chunked", "/incomplete_chunked"):
            self.send_response(200)
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            for chunk in (b'{"prod', b'ucts":[]}'):
                self.wfile.write(f"{len(chunk):X}\r\n".encode("ascii"))
                self.wfile.write(chunk + b"\r\n")
            if self.path == "/chunked":
                self.wfile.write(b"0\r\n\r\n")
            else:
                self.close_connection = True
            return
        code, body = 200, b'{"products":[]}'
        if self.path == "/broken" and self.server.count in (5, 10, 15):
            code = 503
        elif self.path == "/once" and self.server.count == 2:
            code = 503
        elif self.path == "/down":
            code = 503
        elif self.path == "/login":
            body = b"<html>Log in</html>"
        elif self.path == "/error":
            body = b'{"error":"login required"}'
        elif self.path == "/redirect":
            code = 302
        elif self.path == "/exact":
            base_json = '{"products":[]}'
            body = (base_json + " " * (65536 - len(base_json))).encode("ascii")
            assert len(body) == 65536
        elif self.path == "/big":
            base_json = '{"products":[]}'
            body = (base_json + " " * (65537 - len(base_json))).encode("ascii")
            assert len(body) == 65537
        elif self.path == "/oversized":
            body = b"x" * (1024 * 1024 + 1)
        self.send_response(code)
        if code == 302:
            self.send_header("Location", "/products")
        self.send_header("Content-Length", str(len(body) + int(self.path == "/short")))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def invoke(port, *args):
    return subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1].joinpath("release_check.py")),
                           "--port", str(port), *args], capture_output=True, text=True, timeout=10)


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.server.server_port
        cls.worker = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.worker.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.worker.join()
        cls.server.server_close()

    def setUp(self):
        self.server.count = 0

    def test_healthy(self):
        self.assertEqual(invoke(self.port, "--work", "/products", "--require-key", "products").returncode, 0)

    def test_regression(self):
        result = invoke(self.port, "--work", "/broken")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["outcomes"], {"ok": 17, "http_503": 3})

    def test_boundary(self):
        self.assertEqual(check(self.port, "/ready", "/once", 20, 95, None)["decision"], "pass")

    def test_readiness_failure(self):
        result = check(self.port, "/down", "/products", 20, 95, None)
        self.assertEqual((result["samples"], result["decision"]), (0, "block"))

    def test_html(self):
        self.assertEqual(probe(self.port, "/login", "products"), "invalid_json")

    def test_wrong_json(self):
        self.assertEqual(probe(self.port, "/error", "products"), "missing_key")

    def test_size_limit(self):
        self.assertEqual(probe(self.port, "/exact", "products"), "ok")
        self.assertEqual(probe(self.port, "/big", "products"), "body_too_large")

    def test_status_only_body_limits(self):
        for route, outcome in [("/short", "truncated_body"), ("/oversized", "body_too_large")]:
            report = check(self.port, "/ready", route, 1, 100, None)
            self.assertEqual(report["decision"], "block")
            self.assertEqual(report["outcomes"], {outcome: 1})

    def test_chunked_json(self):
        report = check(self.port, "/ready", "/chunked", 2, 100, "products")
        self.assertEqual(report["decision"], "pass")
        self.assertEqual(report["outcomes"], {"ok": 2})

    def test_incomplete_chunked_json(self):
        report = check(self.port, "/ready", "/incomplete_chunked", 2, 100, "products")
        self.assertEqual(report["decision"], "block")
        self.assertEqual(report["outcomes"], {"transport_error": 2})

    def test_redirect(self):
        self.assertEqual(probe(self.port, "/redirect"), "http_302")
        self.assertEqual(self.server.count, 1)

    def test_invalid_arguments(self):
        for opts in [("--samples", "0"), ("--work", "https://example.org"),
                     ("--work", "/ready"), ("--min-pct", "101")]:
            self.assertEqual(invoke(self.port, *opts).returncode, 2)
        self.assertEqual(self.server.count, 0)


class DemoTests(unittest.TestCase):
    def run_demo(self, *args, answer=None):
        cli = Path(__file__).resolve().parents[1] / "release_check.py"
        return subprocess.run([sys.executable, str(cli), *args], input=answer,
                              text=True, capture_output=True, timeout=10)

    def test_demo_failure_blocks_ci(self):
        result = self.run_demo("--demo", "regression")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["success_pct"], 85)

    def test_interactive(self):
        result = self.run_demo("--interactive", "--format", "text", answer="1\n")
        self.assertEqual(result.returncode, 0)
        self.assertIn("PASS", result.stdout)

    def test_bad_choice(self):
        self.assertEqual(self.run_demo("--interactive", answer="x\n").returncode, 2)

    def test_refused_connection(self):
        import socket
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            result = self.run_demo("--port", str(sock.getsockname()[1]))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["ready"], "transport_error")


if __name__ == "__main__":
    unittest.main()
