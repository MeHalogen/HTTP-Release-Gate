"""Bridge GitHub Actions inputs to the CLI without evaluating them as shell code."""
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    cli = Path(__file__).resolve().parents[1] / "release_check.py"
    command = [sys.executable, "-E", "-s", str(cli), "--format=json"]
    for arg, key in (("port", "PORT"), ("work", "WORK"), ("ready", "READY"),
                     ("samples", "SAMPLES"), ("min-pct", "MIN")):
        command.append(f"--{arg}={os.environ['CHECK_' + key]}")
    for option, name in (("baseline-port", "CHECK_BASELINE"), ("max-drop-pp", "CHECK_DROP"),
                         ("max-p95-ms", "CHECK_P95")):
        if os.environ.get(name):
            command.append(f"--{option}={os.environ[name]}")
    if os.environ.get("CHECK_KEY"):
        command.append("--require-key=" + os.environ["CHECK_KEY"])
    result = subprocess.run(command, stdout=subprocess.PIPE, text=True)
    if result.returncode not in (0, 1) or not result.stdout:
        return 2
    report = json.loads(result.stdout)
    print(result.stdout, end="")
    decision = report["decision"]
    pct = report["success_pct"]
    success = "Skipped" if pct is None else f"{pct:g}%"
    passed = report["outcomes"].get("ok", 0)
    p95 = report["p95_ms"]
    error_pct = report["error_pct"]
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print(f"decision={decision}", file=output)
        print(f"success-pct={pct if pct is not None else ''}", file=output)
        print(f"p95-ms={p95 if p95 is not None else ''}", file=output)
        print(f"error-pct={error_pct if error_pct is not None else ''}", file=output)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        print(f"### Release Check · {decision.upper()}\n", file=summary)
        print(report["explanation"] + "\n", file=summary)
        measured = "Skipped" if p95 is None else f"{p95:.2f} ms"
        limit = f"{report['max_p95_ms']} ms" if report["max_p95_ms"] else "Off"
        errors = "Skipped" if error_pct is None else f"{error_pct:g}%"
        print("| Readiness | Successful | Success | Required | Errors | p95 | Limit |", file=summary)
        print("| --- | ---: | ---: | ---: | ---: | ---: | ---: |", file=summary)
        print(f"| {report['ready']} | {passed}/{report['samples']} | {success} | "
              f"{report['minimum_pct']}% | {errors} | {measured} | {limit} |", file=summary)
        if "baseline" in report:
            ref = report["baseline"]
            rate = "skipped" if ref["success_pct"] is None else f"{ref['success_pct']:g}%"
            print(f"\nBaseline {ref['decision']} ({rate}). "
                  f"Allowed drop {report['max_drop_pp']} percentage points.", file=summary)
        failures = [f"{count} × `{key}`" for key, count in report["outcomes"].items() if key != "ok"]
        if failures:
            print("\n" + ", ".join(failures), file=summary)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
