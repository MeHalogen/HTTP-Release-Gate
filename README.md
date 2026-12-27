# Release Check

[![CI](https://github.com/ppsudipta/release-reliability/actions/workflows/release-reliability-tests.yml/badge.svg?branch=main)](https://github.com/ppsudipta/release-reliability/actions/workflows/release-reliability-tests.yml) · Python 3.10+ · [MIT](LICENSE) · [GitHub Marketplace](https://github.com/marketplace/actions/http-release-gate-by-sudipta) · [Action setup](#github-actions) · [GitLab, Jenkins and Kubernetes](examples/README.md)

**Block a slow or broken HTTP build before promotion.** Release Check sends real requests to an application running on your CI runner. It verifies the response, counts errors and measures p95 latency. A failing check exits with code 1 so the pipeline can stop before deployment.

[**Download release-check.pyz (CLI v0.4.0)**](https://github.com/ppsudipta/release-reliability/releases/download/v0.4.0/release-check.pyz) · [Wheel and checksums](https://github.com/ppsudipta/release-reliability/releases/tag/v0.4.0) · [Example blocked report](https://github.com/ppsudipta/release-reliability/releases/download/v0.4.0/slow.html)

## Check your API

Start the candidate on the same runner. Choose two read-only GET routes. In this example, a ready service returns 200 on `/health` and the products response must contain a top-level `products` key. Download the Python app above and run it with Python 3.10 or newer. No extra packages are required.

```sh
python3 release-check.pyz --port 8001 --ready /health --work /api/products \
  --require-key products --samples 50 --min-pct 98 --max-p95-ms 350 \
  --html build-42.html --format text
```

At least 49 of 50 requests must succeed. The 48th fastest work request must finish within 350 ms. These are example limits. Measure a known-good build under comparable conditions before choosing yours. Use a new report filename for every run.

## GitHub Actions

**HTTP Release Gate by Sudipta** is the GitHub Action for Release Check. Start the candidate on the same Linux runner with Python 3.10+ and Bash. Add the step below before deployment. This example pins the [v0.4.1 Action](https://github.com/ppsudipta/release-reliability/releases/tag/v0.4.1) to its tested commit. The check needs no secrets or external services.

```yaml
- name: Verify products before promotion
  uses: ppsudipta/release-reliability@35d01baca86c4e203d42fb1cd2f062a513b42315 # v0.4.1
  timeout-minutes: 3
  with:
    port: '8001'
    ready: /health
    work: /api/products
    require-key: products
    samples: '50'
    min-pct: '98'
    max-p95-ms: '350'
```

A blocked candidate fails the step. Keep deployment dependent on a successful check. The job summary explains the decision. Outputs are `decision`, `success-pct`, `error-pct` and `p95-ms`. Metrics are empty when readiness fails.

| Input | Default | Purpose |
| --- | --- | --- |
| `port` | Required | Candidate HTTP port on 127.0.0.1 |
| `ready`, `work` | `/ready`, `/work` | Distinct, read-only GET routes |
| `require-key` | Off | Require this top-level key in the JSON response |
| `samples` | 20 | Send 1–100 sequential work requests |
| `min-pct` | 95 | Minimum whole-number success percentage, from 1 to 100 |
| `max-p95-ms` | Off | Maximum p95 duration in whole milliseconds |
| `baseline-port` | Off | Compare a known-good build on a different local port |
| `max-drop-pp` | 0 when comparing | Maximum success-rate drop in percentage points |

## Check a Kubernetes pod

From the source checkout, use the [Kubernetes wrapper](examples/README.md#check-a-kubernetes-deployment) to wait for a rollout, open a loopback tunnel and check one pod. The wrapper reads rollout status and uses port forwarding. It makes no deployment changes.

The [Kubernetes CI job](.github/workflows/release-reliability-tests.yml) starts a disposable kind cluster. It checks a healthy JSON route, a slow JSON route and an HTML login page returning 200. The job saves all three JSON reports as the `kubernetes-gate` artifact. This exercises the pod path only. External TLS, ingress and load balancing need separate checks.

## What a failure looks like

Both runs below return 20 valid HTTP 200 responses. In the second run, the [CI fixture](tools/ci_service.py) delays the bodies of requests 6 and 17 by 400 ms. The 19th fastest response misses the 250 ms budget, so the build is blocked with **zero response errors**.

![CI reports for the fast and delayed endpoints with the same 250 ms limit](https://github.com/ppsudipta/release-reliability/releases/download/v0.4.0/latency.gif)

[Fast run JSON](https://github.com/ppsudipta/release-reliability/releases/download/v0.4.0/work.json) · [Slow run JSON](https://github.com/ppsudipta/release-reliability/releases/download/v0.4.0/slow.json) · [Verification script](tools/verify_latency.sh)

To try a failure without running a service, run `python3 release-check.pyz --demo drift --html comparison.html`. It intentionally exits 1. Open the saved report to see how request 9 changed the decision.

## How the gate works

1. Readiness must return HTTP 200. A failed readiness check skips the work requests for that build.
2. Send 1–100 sequential GET requests on 127.0.0.1. HTTP errors, redirects, connection failures, oversized bodies and truncated responses count as errors. With `--require-key`, an HTML login page or a JSON object missing the requested key also counts as an error.
3. Compare the exact success count against `--min-pct`. The default is 95% over 20 requests. A 95% result passes that threshold.
4. Measure every work attempt, including failures, from connection setup through completion of the check. Successful requests include the body read and any JSON validation. Non-200 requests end at headers. Readiness is excluded. Sort the durations and select rank `ceil(0.95 × count)`. With fewer than 20 samples this is the maximum. The optional `--max-p95-ms` uses a positive whole number. Equality passes. Display rounding never determines the result.

| Exit | Meaning | Pipeline response |
| --- | --- | --- |
| 0 | All configured checks passed | Allow the next stage |
| 1 | Readiness, response, latency or baseline check failed | Hold promotion and inspect the report |
| 2 | Invalid arguments or report write failure | Fix the job and rerun it |

Use `--format json` to capture the decision, explanation, ordered work durations in milliseconds and one-based failure positions. Output defaults to text in a terminal and JSON when piped. HTML reports work offline. They omit request URLs and response bodies.

## Compare your builds

Start a known-good build on port 8000 and a candidate on port 8001. Use the same safe, repeatable read-only routes on each. Here the products endpoint should return an object such as `{"products":[]}`.

```sh
python3 release-check.pyz --baseline-port 8000 --port 8001 \
  --ready /health --work /api/products --require-key products \
  --samples 20 --min-pct 95 --max-p95-ms 350 --max-drop-pp 0 --html compare-42.html
```

Both builds must pass the absolute check. The candidate must also stay within the allowed drop in **percentage points**. A drop from 100% to 95% fails at the default of 0 and passes at 5. Counts are compared before rounding. An unhealthy baseline blocks promotion. Both services are sampled in sequence, so changing conditions can influence the result. A small sample can catch a fault but cannot prove a statistically significant regression.

For a single service, leave out `--baseline-port` and `--max-drop-pp`. Write JSON for your pipeline with `--format json`. Reports include one-based request numbers and failure types without saving URLs, credentials or response bodies.

## Install or run from source

For a reusable command, use [pipx](https://pipx.pypa.io/). The Python download above also works without pipx or Git.

```sh
pipx install git+https://github.com/ppsudipta/release-reliability.git@v0.4.0
release-check --demo healthy
```

To run the source and tests locally, clone the repository.

```sh
git clone https://github.com/ppsudipta/release-reliability.git
cd release-reliability
python3 release_check.py --demo healthy
python3 -m unittest discover -s tests -v
```

## Prometheus and Grafana

Use `--format prometheus` for a metrics snapshot. The [setup guide](monitoring/README.md) explains how to publish it through node_exporter and import the [dashboard](monitoring/grafana.json). The metrics describe the most recent check. No monitoring service is required to use the CLI.

[GitHub workflow](.github/workflows/release-reliability-tests.yml) · [GitLab CI](examples/gitlab-ci.yml) · [Jenkins](examples/Jenkinsfile) · [Kubernetes](examples/README.md)

## Docker

```sh
docker build -t release-check:local .
docker run --rm --network container:my-test-app release-check:local --port 8001 \
  --ready /health --work /api/products --require-key products --max-p95-ms 350
```

Use the running application container’s name and internal port. The checker shares its network namespace. Starting the image without a target exits 2.

## Limits

- The checker samples between 1 and 100 sequential requests. A small synthetic sample cannot establish long-term availability, latency or capacity. Choose a threshold appropriate for your workload.
- Only local HTTP, with a two-second socket timeout per blocking operation. Use a separate job deadline in CI. No authentication, query strings or TLS. JSON validation checks key presence only.
- **Upgrading from 0.3** — Successful work responses must now fit within 1 MiB, or 64 KiB with JSON validation. Use a small, bounded route. The container no longer runs a synthetic success by default.
- The gate reports a decision. Your pipeline owns deployment, traffic shifting and rollback. Use representative traffic, monitoring and a tested recovery plan for production. The [original rollback exercise](release_lab.py) is separate from the CI command.

## Contribute

[Find a good first issue](https://github.com/ppsudipta/release-reliability/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22good%20first%20issue%22) · [Run the tests and propose a change](CONTRIBUTING.md) · [Report a reproducible problem](https://github.com/ppsudipta/release-reliability/issues/new/choose)

To record the original walkthrough, install Playwright and Chromium in a local environment, install ffmpeg and run `python3 record_walkthrough.py`. Recording is optional. The tests and CLI require none of these tools.
