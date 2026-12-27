"""Bridge GitHub Actions inputs to the CLI without evaluating them as shell code."""
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    cli = Path(__file__).resolve().parents[1] / "release_check.py"
    command = [sys.executable, "-E", "-s", str(cli), "--format=json"]
    for option, name in (("port", "PORT"), ("config", "CONFIG"), ("junit", "JUNIT"),
                         ("timeout-ms", "TIMEOUT"), ("expect-json", "EXPECT"), ("route", "ROUTE"), ("work", "WORK"),
                         ("ready", "READY"), ("samples", "SAMPLES"), ("min-pct", "MIN"),
                         ("baseline-port", "BASELINE"), ("max-drop-pp", "DROP"),
                         ("max-p95-ms", "P95"), ("require-key", "KEY"), ("ca-file", "CA")):
        value = os.environ.get("CHECK_" + name)
        if value:
            command.append(f"--{option}={value}")
    for name, option in (("CHECK_HTTPS", "--https"), ("CHECK_AUTH", "--auth-env=HTTP_RELEASE_GATE_AUTHORIZATION")):
        flag = os.environ.get(name, "false").lower()
        if flag not in ("true", "false"):
            print(f"{name} must be true or false", file=sys.stderr)
            return 2
        if flag == "true":
            command.append(option)
    method = os.environ.get("CHECK_METHOD", "GET")
    if method not in ("GET", "POST"):
        print("method must be GET or POST", file=sys.stderr)
        return 2
    if method == "POST":
        command.extend(["--method=POST", "--json-env=HTTP_RELEASE_GATE_JSON"])
    result = subprocess.run(command, stdout=subprocess.PIPE, text=True)
    if result.returncode not in (0, 1) or not result.stdout:
        return 2
    report = json.loads(result.stdout)
    print(result.stdout, end="")
    decision = report["decision"]
    if "endpoints" in report:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            print(f"decision={decision}", file=output)
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            print(f"### HTTP Release Gate · {decision.upper()}\n", file=summary)
            print("| Endpoint | Decision | Success | p95 (ms) | Explanation |", file=summary)
            print("| --- | --- | ---: | ---: | --- |", file=summary)
            for index, row in enumerate(report["endpoints"], 1):
                print(f"| {index} | {row['decision']} | {row['success_pct']}% | "
                      f"{row['p95_ms']:.2f} | {row['explanation']} |", file=summary)
        return result.returncode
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
        print(f"### HTTP Release Gate · {decision.upper()}\n", file=summary)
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
