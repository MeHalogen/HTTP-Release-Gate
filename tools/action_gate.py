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
    for option, name in (("baseline-port", "CHECK_BASELINE"), ("max-drop-pp", "CHECK_DROP")):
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
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print(f"decision={decision}", file=output)
        print(f"success-pct={pct if pct is not None else ''}", file=output)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        print(f"### Release Check · {decision.upper()}\n", file=summary)
        print("| Readiness | Successful | Success | Required |", file=summary)
        print("| --- | ---: | ---: | ---: |", file=summary)
        print(f"| {report['ready']} | {passed}/{report['samples']} | {success} | "
              f"{report['minimum_pct']}% |", file=summary)
        if "baseline" in report:
            ref = report["baseline"]
            print(f"\nBaseline: {ref['decision']} ({ref['success_pct']}%). "
                  f"Allowed drop: {report['max_drop_pp']} percentage points.", file=summary)
        failures = [f"{count} × `{key}`" for key, count in report["outcomes"].items() if key != "ok"]
        if failures:
            print("\n" + ", ".join(failures), file=summary)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
