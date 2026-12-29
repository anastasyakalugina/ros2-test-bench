# ROS 2 test bench with monitoring

A small test bench for a ROS 2 sensor node. A pytest suite checks the node's topic, and every run sends its results to Prometheus, so a Grafana dashboard shows how healthy the tests and the node are.

I built it to practise the observability side of QA automation for robotics: test results and system metrics in one place, the same way you would watch a test environment of a real robot.

![Grafana dashboard after a green run: 18 tests passed, 0 failed, 10 Hz measured rate](docs/dashboard.jpg)

## What is inside

| Part | What it does |
| --- | --- |
| `fake_sensor` (ROS 2, rclpy, Colcon) | Publishes `sensor_msgs/Range` on `/range` at `rate_hz`. `drop_rate` skips a share of messages to simulate a degraded sensor. Exposes live metrics on port 8000. |
| pytest suite | Starts the node and a probe in one executor, records 3 s of messages and checks them. |
| Pushgateway + Prometheus | The test run pushes its results; Prometheus also scrapes the live node. |
| Grafana | Dashboard "ROS 2 test bench": passed and failed tests, measured rate, p95 latency, test durations, live publish rate. |
| Docker Compose | Runs everything locally. |
| Kubernetes (kind) | The same sensor, Pushgateway, Prometheus and a test Job on a local cluster. |
| GitHub Actions | Builds the image and runs the suite on every push, keeps the JUnit report; tests the MCP server in a separate job. |
| MCP server | Lets Claude read results and metrics, run the suite and triage failures (see below). |

## What the tests check

- the node publishes on `/range`;
- the rate is 10 Hz within 10 %;
- p95 latency from header stamp to receipt is under 20 ms;
- every value is inside `min_range` and `max_range`;
- the frame id is right;
- **the rate check fails for a sensor that drops half of its messages.** A check that passes for a broken sensor is useless, so the suite tests its own check.

Unit tests in `test_checks.py` cover the check functions at their edges.

## Run it

You need Docker. On a Mac, Docker Desktop is enough: the ROS 2 image has an arm64 build.

```bash
make up      # sensor, Pushgateway, Prometheus, Grafana
make test    # one pytest run
```

Then open:

- Grafana: http://localhost:3000, dashboard "ROS 2 test bench"
- Prometheus: http://localhost:9090
- live node metrics: http://localhost:8000/metrics

Run `make test` a few times to see the results update. To see a failure on the dashboard, change `EXPECTED_RATE_HZ` in `test_sensor_topic.py` to 20, rebuild with `make up`, and run `make test` again.

### On Kubernetes

You need [kind](https://kind.sigs.k8s.io/) and kubectl.

```bash
make kind        # cluster, image, all manifests
make kind-test   # rerun the test Job and print its log
kubectl -n ros2-test-bench port-forward svc/prometheus 9090:9090
```

Query `ros2_test_passed` in Prometheus to see the results of the Job.

## Ask Claude about the bench (MCP server)

`mcp_server/` is an MCP server that gives Claude the same data the dashboard shows. In Claude Code, ask "how did the last run go?" or "why did the rate test fail?" and Claude reads Prometheus and the JUnit report instead of guessing.

| Primitive | Name | Who decides to use it | What it does |
| --- | --- | --- | --- |
| tool | `get_last_run_summary` | Claude | passed and failed tests, durations, measured values, how old the run is |
| tool | `get_live_sensor_rate` | Claude | live publish and drop rate of the node (window 10 to 600 s) |
| tool | `query_prometheus` | Claude | any read-only PromQL query |
| tool | `run_test_suite` | Claude, only with `BENCH_ALLOW_RUN=1` | runs the suite in Docker, sends a progress update after every test so the call does not time out |
| resource | `bench://metrics/catalog` | the app | every metric and what it means |
| resource | `bench://junit/latest` | the app | the last local JUnit report as a summary |
| resource template | `bench://tests/{test_name}` | the app | one test's last result |
| prompt | `triage_last_run` | you | find out why the last run failed, or confirm it is really green |
| prompt | `pr_test_report` | you | a short test report for a pull request |

Expected failures come back to Claude as `ToolError` messages that say what to do next, for example "Prometheus is not reachable... Start the stack with `make up`".

### Use it in Claude Code

```bash
make up            # the bench, so there is something to read
make test
make mcp-install   # .venv with the MCP SDK, needs Python 3.11+
claude             # .mcp.json registers the server at project scope
```

Claude Code asks once to approve the project's MCP server. Then try `/mcp__ros2-test-bench__triage_last_run`.

The repository also ships Claude Code settings in `.claude/`:

- **skill** `triage-test-run`: the triage procedure. `SKILL.md` stays short; limits and the usual causes of each failure live in `reference.md`, which Claude reads only when it needs them;
- **PreToolUse hook** `block_push_to_main.py`: stops Claude from pushing to `main` or `master`. A rule in CLAUDE.md is a request; the hook runs on every Bash call. It only reads the command text, so a push hidden in a script gets past it: for a hard guarantee, turn on branch protection on GitHub as well.

### Test it

```bash
make mcp-test      # tools, resources, prompts, progress, HTTP auth, the hook
make mcp-inspect   # MCP Inspector in the browser (needs Node.js)
```

The tests talk to the server in-process through the MCP client, with a fake Prometheus, so they need neither Docker nor ROS. CI runs them in a separate job.

### Remote mode

```bash
BENCH_API_KEY=... BENCH_HOST=0.0.0.0 BENCH_ALLOWED_HOSTS=bench.example.com make mcp-http
```

Streamable HTTP on `/mcp`, port 8001 by default (`BENCH_PORT`). Every request needs `Authorization: Bearer <key>`; a request without it gets 401. `BENCH_ALLOWED_HOSTS` lists the server's own host names, which protects against DNS rebinding. One shared key fits here because everyone sees the same data; use OAuth if users need their own accounts.

## Metrics

| Metric | Source | Meaning |
| --- | --- | --- |
| `ros2_test_passed{test}` | test run | 1 if the test passed in the last run |
| `ros2_test_duration_seconds{test}` | test run | duration of each test |
| `ros2_test_measurement{test,metric}` | test run | measured values: `rate_hz`, `latency_p95_ms`, `degraded_rate_hz` |
| `ros2_test_last_run_timestamp_seconds` | test run | when the last run finished |
| `sensor_messages_published_total` | node | messages published |
| `sensor_messages_dropped_total` | node | messages skipped on purpose |
| `sensor_configured_rate_hz` | node | configured rate |
