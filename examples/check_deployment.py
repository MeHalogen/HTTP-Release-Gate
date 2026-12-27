"""Wait for an existing rollout, then sample one pod over kubectl port-forward."""
import argparse
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time


def forward_port(process, timeout=15):
    lines = queue.Queue()

    def read_output():
        for line in process.stdout:
            lines.put(line)
        lines.put("")

    threading.Thread(target=read_output, daemon=True).start()
    end = time.monotonic() + timeout
    while True:
        try:
            line = lines.get(timeout=max(0, end - time.monotonic()))
        except queue.Empty:
            raise RuntimeError("port-forward did not become ready") from None
        if not line:
            raise RuntimeError("kubectl stopped before opening a port")
        print(line.strip(), file=sys.stderr)
        match = re.match(r"Forwarding from 127\.0\.0\.1:(\d+) ->", line)
        if match:
            return match.group(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", required=True)
    parser.add_argument("--namespace", required=True)
    parser.add_argument("--deployment", required=True)
    parser.add_argument("--container-port", type=int, required=True)
    parser.add_argument("--ready", default="/ready")
    parser.add_argument("--work", default="/work")
    parser.add_argument("--require-key")
    parser.add_argument("--max-p95-ms", type=int)
    args = parser.parse_args()
    if not 1 <= args.container_port <= 65535:
        parser.error("invalid container port")
    if args.max_p95_ms is not None and args.max_p95_ms <= 0:
        parser.error("max-p95-ms must be positive")
    base = ["kubectl", f"--context={args.context}", f"--namespace={args.namespace}"]
    target = f"deployment/{args.deployment}"
    try:
        subprocess.run([*base, "rollout", "status", target, "--timeout=90s"],
                       check=True, timeout=100, stdout=sys.stderr)
        command = [*base, "port-forward", "--address=127.0.0.1", target, f":{args.container_port}"]
        with subprocess.Popen(command, text=True, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, env={**os.environ, "LC_ALL": "C"}) as proc:
            try:
                port = forward_port(proc)
                cli = Path(__file__).resolve().parents[1] / "release_check.py"
                check = [sys.executable, str(cli), "--port", port, "--format", "json",
                         "--ready", args.ready, "--work", args.work]
                if args.require_key is not None:
                    check.extend(["--require-key", args.require_key])
                if args.max_p95_ms is not None:
                    check.extend(["--max-p95-ms", str(args.max_p95_ms)])
                return subprocess.run(check, timeout=65).returncode
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        proc.kill()
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        print(f"Deployment check stopped: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
