# Release Check

[![CI](https://github.com/ppsudipta/release-reliability/actions/workflows/release-reliability-tests.yml/badge.svg?branch=main)](https://github.com/ppsudipta/release-reliability/actions/workflows/release-reliability-tests.yml) · Python 3.10+ · [MIT](LICENSE) · [GitHub Action](#github-actions) · [Grafana](monitoring/README.md)

**A release can pass the 95% threshold and still be worse than the previous build.** Compare two local HTTP services, catch unexpected responses and save a report that shows every failed request. No test script, cloud account or runtime packages required.

[**Download release-check.pyz**](https://github.com/ppsudipta/release-reliability/releases/download/v0.3.0/release-check.pyz) · [All downloads and checksums](https://github.com/ppsudipta/release-reliability/releases/tag/v0.3.0) · [Sample HTML report](https://github.com/ppsudipta/release-reliability/releases/download/v0.3.0/comparison.html)

## Try it in a minute

Download the single Python file above. From the folder where you saved it, run the following command. On Windows, use `py` in place of `python3`.

```sh
python3 release-check.pyz --interactive
```

Choose **4** to compare two builds. Or skip the menu and generate an offline report directly.

```sh
python3 release-check.pyz --demo drift --html comparison.html
```

The example exits with code **1** on purpose. Open `comparison.html` in a browser. Request 9 failed even though both readiness endpoints returned 200. The report file must be new so an earlier result is never overwritten.

| Local demo | Successful requests | Default decision |
| --- | --- | --- |
| `--demo healthy` | 20/20 | Pass |
| `--demo regression` | 17/20 | Block three HTTP 503s |
| `--demo login` | 0/20 valid JSON responses | Block an HTML sign-in page returning 200 |
| `--demo drift` | 20/20 baseline → 19/20 candidate | Block a five-point drop |

![Offline report comparing a 100% baseline to a 95% candidate with request 9 failing](https://github.com/ppsudipta/release-reliability/releases/download/v0.3.0/preview.png)

## Compare your builds

Start a known-good build on port 8000 and a candidate on port 8001. Use the same safe, repeatable read-only routes on each. Here the products endpoint should return an object such as `{"products":[]}`.

```sh
python3 release-check.pyz --baseline-port 8000 --port 8001 \
  --ready /health --work /api/products --require-key products \
  --samples 20 --min-pct 95 --max-drop-pp 0 --html build-42.html
```

Both builds must pass the absolute check. The candidate must also stay within the allowed drop in **percentage points**. A drop from 100% to 95% fails at the default of 0 and passes at 5. Counts are compared before rounding. An unhealthy baseline blocks promotion. Both services are sampled in sequence, so changing conditions can influence the result. A small sample can catch a fault but cannot prove a statistically significant regression.

For a single service, leave out `--baseline-port` and `--max-drop-pp`. Write JSON for your pipeline with `--format json`. Reports include one-based request numbers and failure types without saving URLs, credentials or response bodies.

## Install or run from source

For a reusable command, use [pipx](https://pipx.pypa.io/). The Python download above also works without pipx or Git.

```sh
pipx install git+https://github.com/ppsudipta/release-reliability.git@v0.3.0
release-check --demo healthy
```

To run the source and tests locally, clone the repository.

```sh
git clone https://github.com/ppsudipta/release-reliability.git
cd release-reliability
python3 release_check.py --demo healthy
python3 -m unittest discover -s tests -v
```

## What counts as success?


1. The readiness route must return exactly 200. Otherwise the check stops before sampling.
2. Send 20 sequential GET requests to the work route. Require HTTP 200. Redirects fail. When a key is requested, HTML login pages and JSON objects missing that key also fail.
3. Compare the exact success count with the threshold. At 95%, 19/20 passes and 18/20 blocks. Display rounding never determines the decision.

| Exit | Meaning |
| --- | --- |
| 0 | Passed |
| 1 | Readiness or request check failed |
| 2 | Invalid arguments or report write error |

Output defaults to text in a terminal and JSON when piped. Use `--format json` or `--format text` to override it. Responses are summarized without recording bodies. Use a separate job deadline in CI.

## GitHub Actions

Use this step in your own workflow **after** starting the test service on the same Linux runner with Python 3.10+ and Bash. No checkout of this tool is needed.

```yaml
- name: Verify products before promotion
  uses: ppsudipta/release-reliability@v0.3.0
  timeout-minutes: 2
  with:
    port: '8001'
    ready: /health
    work: /api/products
    require-key: products
    samples: '20'
    min-pct: '95'
```

The step writes a job summary, exposes `decision` and `success-pct` outputs, and fails on a blocked candidate. To compare a second running service, add `baseline-port: '8000'` and `max-drop-pp: '0'` under `with`. Set a job deadline appropriate to the number of checks.

## Prometheus and Grafana

Use `--format prometheus` for a metrics snapshot. The [setup guide](monitoring/README.md) explains how to publish it through node_exporter and import the [dashboard](monitoring/grafana.json). The metrics describe the most recent check. No monitoring service is required to use the CLI.

[GitHub workflow](.github/workflows/release-reliability-tests.yml) · [GitLab CI](examples/gitlab-ci.yml) · [Jenkins](examples/Jenkinsfile) · [Kubernetes](examples/README.md)

## Docker

```sh
docker build -t release-check:local .
docker run --rm --network none release-check:local --demo healthy
```

To check another container, share its network namespace with `--network container:my-test-app` instead of `--network none` and supply the app's internal port and routes. Loopback inside an isolated container addresses that container.

## Explore the original rollback lab

```sh
python3 release_lab.py --scenario regression
python3 release_lab.py --scenario healthy
```

The lab measures a known-good baseline, tries the candidate and simulates rollback inside the same process if needed. In the regression, 20/20 baseline requests succeed, 17/20 candidate requests succeed, and 20/20 recovery requests succeed. A bad baseline aborts the experiment. [Measured JSON](https://github.com/ppsudipta/release-reliability/releases/download/v0.1.0/result.json)

**The two commands have different jobs.** The lab returns 0 when the scenario behaves as expected, including an expected rollback. The release checker returns 1 when a candidate fails the gate. Use the checker for CI. [Watch the original lab](https://github.com/ppsudipta/release-reliability/releases/download/v0.1.0/walkthrough.mp4). Neither command deploys or rolls back infrastructure.

## Limits

- The checker samples between 1 and 100 sequential requests. A small synthetic sample cannot establish long-term availability, latency or capacity. Choose a threshold appropriate for your workload.
- Only local HTTP, with a two-second socket timeout. No authentication, query strings or TLS. JSON validation checks key presence only and reads up to 64 KiB plus one byte to detect oversized bodies.
- The demo simulates faults. Real rollout decisions also need representative traffic, a safe recovery plan and checks for irreversible side effects.

## Contribute

[Run the tests and propose a change](CONTRIBUTING.md) or [report a reproducible problem](https://github.com/ppsudipta/release-reliability/issues/new/choose). If this helps your next rollout review, star the repository to find it again.

To record the original walkthrough, install Playwright and Chromium in a local environment, install ffmpeg and run `python3 record_walkthrough.py`. Recording is optional. The tests and CLI require none of these tools.
