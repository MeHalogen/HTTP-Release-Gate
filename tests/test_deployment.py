"""Exercise the wrapper against a fake kubectl and a real loopback server."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from http_release_gate.lab import LabService, serve


@unittest.skipUnless(os.name == "posix", "fake kubectl uses a POSIX shell")
class DeploymentTest(unittest.TestCase):
    def invoke(self, port, fail=""):
        with tempfile.TemporaryDirectory() as directory:
            fake = Path(directory) / "kubectl"
            fake.write_text("""#!/bin/sh
set -eu
test "$1" = --context=sandbox
test "$2" = --namespace=demo
case "$3" in
  rollout)
    test "$4" = status
    test "$5" = deployment/shop
    test "$FAIL" != rollout ;;
  port-forward)
    test "$4" = --address=127.0.0.1
    test "$5" = deployment/shop
    test "$6" = :8080
    test "$FAIL" != forward
    echo "Forwarding from 127.0.0.1:$PORT -> 8080"
    exec sleep 30 ;;
  *) exit 1 ;;
esac
""")
            fake.chmod(0o700)
            wrapper = Path(__file__).resolve().parents[1] / "examples/check_deployment.py"
            return subprocess.run([sys.executable, str(wrapper), "--context", "sandbox",
                                   "--namespace", "demo", "--deployment", "shop",
                                   "--container-port", "8080", "--require-key", "status",
                                   "--max-p95-ms", "1500"],
                                  text=True, capture_output=True, timeout=10,
                                  env={**os.environ, "PATH": directory + os.pathsep + os.environ["PATH"],
                                       "FAIL": fail, "PORT": str(port)})

    def test_decisions(self):
        service = LabService()
        with serve(service) as base:
            port = base.rsplit(":", 1)[1]
            for scenario, code in [("healthy", 0), ("regression", 1)]:
                service.activate(scenario)
                result = self.invoke(port)
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertEqual(json.loads(result.stdout)["samples"], 20)
                self.assertEqual(json.loads(result.stdout)["max_p95_ms"], 1500)

    def test_stop_on_rollout_or_forward_failure(self):
        for step in ["rollout", "forward"]:
            result = self.invoke(0, fail=step)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(result.stdout)
