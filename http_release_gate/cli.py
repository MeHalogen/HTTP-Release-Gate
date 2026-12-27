"""Check a local HTTP service before promoting a build. Python 3.10+."""
import argparse
from dataclasses import replace
from .suite import assertion, integer, load_policy, write_junit
from collections import Counter
from http.client import HTTPConnection, HTTPException, HTTPSConnection
import json
import sys
import time

from .report import explain, html_report, latency, percent
from .lab import LabService, serve
from .request import Request, path, reject_constant, request_options

MAX_BODY = 65536
MAX_WORK_BODY = 1024 * 1024


def probe(port, endpoint, required_key=None, *, read_body=False, request=Request()):
    if request.tls:
        connection = HTTPSConnection("127.0.0.1", port, timeout=request.timeout_ms / 1000, context=request.tls)
    else:
        connection = HTTPConnection("127.0.0.1", port, timeout=request.timeout_ms / 1000)
    headers = {"Connection": "close"}
    if request.authorization is not None:
        headers["Authorization"] = request.authorization
    method = "GET"
    if request.body is not None:
        method = "POST"
        headers["Content-Type"] = "application/json"
    try:
        connection.request(method, endpoint, body=request.body, headers=headers)
        response = connection.getresponse()
        if response.status != 200:
            return f"http_{response.status}"
        if required_key is not None or read_body:
            limit = MAX_BODY if required_key is not None else MAX_WORK_BODY
            body = response.read(limit + 1)
            if len(body) > limit:
                return "body_too_large"
            if response.length:
                return "truncated_body"
        if required_key is not None:
            try:
                data = json.loads(body, parse_constant=reject_constant)
            except (ValueError, RecursionError):
                return "invalid_json"
            if not isinstance(data, dict) or required_key not in data:
                return "missing_key"
            if request.expected:
                actual, expected = data[required_key], request.expected[0]
                if type(actual) is not type(expected) or actual != expected:
                    return "value_mismatch"
        return "ok"
    except (OSError, HTTPException):
        return "transport_error"
    finally:
        connection.close()


def check(port, ready, work, samples, min_pct, key, max_p95_ms=None, *, request=Request()):
    # Only the work route receives credentials or a body.
    readiness = "skipped" if ready is None else probe(port, ready, request=Request(tls=request.tls, timeout_ms=request.timeout_ms))
    results = Counter()
    failures = []
    durations = []
    if readiness in ("ok", "skipped"):
        for index in range(1, samples + 1):
            started = time.perf_counter_ns()
            result = probe(port, work, key, read_body=True, request=request)
            durations.append(time.perf_counter_ns() - started)
            results[result] += 1
            if result != "ok":
                failures.append({"request": index, "outcome": result})
    total = sum(results.values())
    # Nearest rank, using every work attempt including failures. Exclude readiness.
    p95_ns = sorted(durations)[(95 * total - 1) // 100] if total else None
    slow = max_p95_ms is not None and total > 0 and p95_ns > max_p95_ms * 1_000_000
    passed = total > 0 and 100 * results["ok"] >= min_pct * total and not slow
    return {"decision": "pass" if passed else "block", "ready": readiness,
            "samples": total, "minimum_pct": min_pct,
            "error_pct": round(100 * (total - results["ok"]) / total, 2) if total else None,
            "p95_ms": p95_ns / 1_000_000 if total else None, "max_p95_ms": max_p95_ms,
            "latency_exceeded": slow,
            "durations_ms": [ns / 1_000_000 for ns in durations],
            "success_pct": round(100 * results["ok"] / total, 2) if total else None,
            "outcomes": dict(results), "failures": failures}


def compare(baseline, candidate, max_drop_pp):
    """Compare equal sample sizes with integer arithmetic, before rounding for display."""
    report = {**candidate, "baseline": baseline, "drop_pp": None, "max_drop_pp": max_drop_pp}
    if baseline["decision"] != "pass":
        report.update(decision="block", reason="baseline")
    elif candidate["samples"]:
        count = candidate["samples"]
        if baseline["samples"] != count:
            raise ValueError("baseline and candidate must have the same sample size")
        difference = baseline["outcomes"]["ok"] - candidate["outcomes"].get("ok", 0)
        report["drop_pp"] = round(100 * difference / count, 2)
        if candidate["decision"] == "pass" and 100 * difference > max_drop_pp * count:
            report.update(decision="block", reason="drop")
    return report


def render(report):
    outcomes = ", ".join(f"{n} {name}" for name, n in sorted(report["outcomes"].items()))
    pct = report["success_pct"]
    result = "skipped" if pct is None else f"{pct:g}% ({outcomes})"
    prefix = (f"Baseline    {percent(report['baseline'])} · p95 {latency(report['baseline'])}\n"
              if "baseline" in report else "")
    errors = "skipped" if pct is None else f"{report['error_pct']:g}%"
    return prefix + (f"Readiness   {report['ready']}\n"
            f"Requests    {result}\n"
            f"Error rate  {errors}\n"
            f"p95         {latency(report)}\n"
            f"Minimum     {report['minimum_pct']}%\n"
            f"Decision    {report['decision'].upper()}\n"
            f"Reason      {explain(report)}")


def prometheus(report):
    """A gauge snapshot of one run. Never emit paths, response data or user labels."""
    gauges = [
        ("passed", "One if the last release check passed.", int(report["decision"] == "pass")),
        ("ready", "One for HTTP 200, zero for failure, NaN when skipped.",
         "NaN" if report["ready"] == "skipped" else int(report["ready"] == "ok")),
        ("requests", "Work requests in the last check.", report["samples"]),
        ("failures", "Failed work requests in the last check.",
         report["samples"] - report["outcomes"].get("ok", 0)),
        ("success_ratio", "Fraction of work requests that passed.",
         report["outcomes"].get("ok", 0) / report["samples"] if report["samples"] else "NaN"),
        ("minimum_ratio", "Minimum required success fraction.", report["minimum_pct"] / 100),
        ("p95_seconds", "Nearest-rank p95 of work probe durations in seconds.",
         report["p95_ms"] / 1000 if report["samples"] else "NaN"),
        ("timestamp_seconds", "Unix time when the latest check finished.", int(time.time())),
    ]
    if report["max_p95_ms"] is not None:
        gauges.append(("max_p95_seconds", "Maximum allowed p95 in seconds.", report["max_p95_ms"] / 1000))
    if "baseline" in report:
        ref = report["baseline"]
        ratio = ref["outcomes"].get("ok", 0) / ref["samples"] if ref["samples"] else "NaN"
        gauges.append(("baseline_ratio", "Fraction of successful baseline requests.", ratio))
    lines = []
    for name, help_text, value in gauges:
        metric = "release_check_" + name
        lines.extend([f"# HELP {metric} {help_text}", f"# TYPE {metric} gauge", f"{metric} {value}"])
    return "\n".join(lines)


def run_suite(args, parser):
    allowed = {"config", "format", "junit", "https", "ca_file", "method", "interactive"}
    if (any(v is not None for k, v in vars(args).items() if k not in allowed)
            or args.method != "GET" or args.format == "prometheus"):
        parser.error("--config supports GET, HTTPS, JUnit and text or JSON output")
    try:
        args.port, endpoints = load_policy(args.config)
        base = request_options(args)
    except ValueError as exc:
        parser.error(str(exc))
    reports = []
    for endpoint in endpoints:
        request = replace(base, timeout_ms=endpoint.timeout, expected=endpoint.expected)
        report = check(args.port, None, endpoint.route, endpoint.samples, endpoint.minimum,
                       endpoint.key, endpoint.budget, request=request)
        report["explanation"] = explain(report)
        reports.append(report)
    passed = all(r["decision"] == "pass" for r in reports)
    decision = "pass" if passed else "block"
    if args.junit is not None:
        try:
            write_junit(args.junit, reports)
        except OSError:
            parser.error("cannot create JUnit report")
    if args.format == "text" or (args.format is None and sys.stdout.isatty()):
        for i, report in enumerate(reports, 1):
            print(f"Endpoint {i}\n{render(report)}")
        print("Overall", decision.upper())
    else:
        print(json.dumps({"decision": decision, "endpoints": reports}, sort_keys=True))
    return int(not passed)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--config", metavar="YAML", help="check a list of local GET endpoints")
    parser.add_argument("--timeout-ms", type=int, help="socket timeout in milliseconds (default 2000)")
    parser.add_argument("--expect-json", help="exact JSON scalar for --require-key")
    parser.add_argument("--junit", metavar="FILE", help="write a new JUnit XML report")
    mode.add_argument("--port", type=int, help="port on 127.0.0.1")
    mode.add_argument("--demo", choices=["healthy", "regression", "login", "drift"],
                      help="login returns HTML when JSON is expected")
    mode.add_argument("--interactive", action="store_true", help="choose a demo in the terminal")
    parser.add_argument("--baseline-port", type=int, help="sample a reference build on another local port")
    parser.add_argument("--max-drop-pp", type=int, help="allowed drop in percentage points (default 0)")
    parser.add_argument("--html", metavar="FILE", help="write a new standalone report, refusing to overwrite")
    parser.add_argument("--route", type=path, help="sample one route without a readiness probe")
    parser.add_argument("--ready", type=path, help="readiness GET path (default /ready)")
    parser.add_argument("--work", type=path, help="work path (default /work)")
    parser.add_argument("--https", action="store_true", help="verify HTTPS on 127.0.0.1")
    parser.add_argument("--ca-file", help="CA bundle for HTTPS, in PEM format")
    parser.add_argument("--auth-env", metavar="NAME", help="environment variable holding the Authorization header")
    parser.add_argument("--method", choices=["GET", "POST"], default="GET")
    parser.add_argument("--json-env", metavar="NAME", help="environment variable holding a repeatable JSON POST body")
    parser.add_argument("--samples", type=int, help="1 to 100 requests (default 20 GET or 1 POST)")
    parser.add_argument("--min-pct", type=int)
    parser.add_argument("--max-p95-ms", type=int, help="block if p95 work duration exceeds this many milliseconds")
    parser.add_argument("--require-key", help="require a top-level JSON key on work responses")
    parser.add_argument("--format", choices=["json", "text", "prometheus"])
    args = parser.parse_args(argv)
    if args.config is not None:
        return run_suite(args, parser)
    if args.min_pct is None:
        args.min_pct = 95
    if args.route:
        if args.work or args.ready:
            parser.error("use --route alone or specify --ready and --work")
        args.work = args.route
    else:
        args.ready = args.ready or "/ready"
        args.work = args.work or "/work"
    if args.samples is None:
        args.samples = 1 if args.method == "POST" else 20
    if args.port is not None and not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    if not 1 <= args.samples <= 100 or not 1 <= args.min_pct <= 100:
        parser.error("samples and min-pct must each be between 1 and 100")
    if args.max_p95_ms is not None and args.max_p95_ms <= 0:
        parser.error("max-p95-ms must be a positive integer")
    if args.ready == args.work or args.require_key == "":
        parser.error("choose different paths and a nonempty key if used")
    try:
        timeout = integer(args.timeout_ms if args.timeout_ms is not None else 2000, "timeout-ms", 60000)
        if args.expect_json is not None and not args.require_key:
            parser.error("--expect-json requires --require-key")
        expected = assertion(args.expect_json) if args.expect_json is not None else ()
        request = replace(request_options(args), timeout_ms=timeout, expected=expected)
    except ValueError as exc:
        parser.error(str(exc))
    if args.interactive:
        print("Choose a demo   1. Healthy   2. Three HTTP 503s   3. HTML login page   4. Compare two builds", file=sys.stderr)
        args.demo = {"1": "healthy", "2": "regression", "3": "login", "4": "drift"}.get(sys.stdin.readline().strip())
        if not args.demo:
            parser.error("enter 1, 2, 3 or 4")

    if args.baseline_port is not None and (
            args.demo or not 1 <= args.baseline_port <= 65535 or args.port == args.baseline_port):
        parser.error("choose a different baseline port (1-65535) with --port")
    if args.max_drop_pp is not None and (
            not 0 <= args.max_drop_pp <= 100 or (not args.baseline_port and args.demo != "drift")):
        parser.error("--max-drop-pp requires a comparison and must be 0-100")
    if args.demo == "login" and args.require_key is None:
        args.require_key = "products"

    def measure(port):
        return check(port, args.ready, args.work, args.samples, args.min_pct, args.require_key,
                     args.max_p95_ms, request=request)

    def simulate(scenario):
        service = LabService()
        service.activate(scenario)
        with serve(service) as base:
            return measure(int(base.rsplit(":", 1)[1]))

    if args.demo:
        baseline = simulate("healthy") if args.demo == "drift" else None
        report = simulate(args.demo)
        report["demo"] = args.demo
    else:
        baseline = measure(args.baseline_port) if args.baseline_port else None
        report = measure(args.port)
    if baseline is not None:
        report = compare(baseline, report, args.max_drop_pp or 0)
    report["explanation"] = explain(report)
    if args.junit is not None:
        try:
            write_junit(args.junit, [report])
        except OSError:
            parser.error("cannot create JUnit report")
    if args.html:
        try:
            with open(args.html, "x", encoding="utf-8") as file:
                file.write(html_report(report))
        except OSError as exc:
            parser.error(f"cannot write report: {exc}")

    fmt = args.format or ("text" if sys.stdout.isatty() else "json")
    if fmt == "prometheus":
        print(prometheus(report))
    elif fmt == "text":
        print(render(report))
    else:
        print(json.dumps(report, sort_keys=True))
    return int(report["decision"] != "pass")


if __name__ == "__main__":
    raise SystemExit(main())
