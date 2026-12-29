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
make mcp-test      # tools, resources, prompts, progress, HTTP auth, the hook, and the analyst below
make mcp-inspect   # MCP Inspector in the browser (needs Node.js)
```

The tests talk to the server in-process through the MCP client, with a fake Prometheus, so they need neither Docker nor ROS. CI runs them in a separate job.

### Remote mode

```bash
BENCH_API_KEY=... BENCH_HOST=0.0.0.0 BENCH_ALLOWED_HOSTS=bench.example.com make mcp-http
```

Streamable HTTP on `/mcp`, port 8001 by default (`BENCH_PORT`). Every request needs `Authorization: Bearer <key>`; a request without it gets 401. `BENCH_ALLOWED_HOSTS` lists the server's own host names, which protects against DNS rebinding. One shared key fits here because everyone sees the same data; use OAuth if users need their own accounts.

## Ask Claude through the API (analyst)

`analyst/` uses the Claude API directly, without Claude Code. It is a small command line tool that shows the API features a production app needs.

```bash
export ANTHROPIC_API_KEY=...
python -m analyst ask "Why did the last run fail?"     # or: make ask Q="..."
python -m analyst ask "..." --deep                     # larger model
python -m analyst classify results/history/*.xml       # label old failures in a batch
python -m analyst tokens                               # size of the cached prompt
python -m analyst eval                                 # score the classifier on the golden set
```

| Feature | Where | How it is used |
| --- | --- | --- |
| Choosing a model | `analyst/models.py` | Haiku 5.5 labels failures, Sonnet 5.6 triages with tools, Opus 5.6 only with `--deep`; each can be overridden by an environment variable |
| Tool use | `analyst/triage.py` | three tools that read the bench (the same functions the MCP server exposes); the loop sends `tool_result` blocks back, tool errors with `is_error` |
| Streaming | `analyst/triage.py` | the answer is printed as it arrives |
| Prompt caching | `analyst/triage.py` | the long system prompt (limits, metric catalog, usual causes) carries `cache_control`; token usage shows cache reads and writes |
| Context limits | `analyst/triage.py` | tool results are cut at 4,000 characters, the loop stops after 6 rounds, `max_tokens` cut-offs are flagged |
| Structured outputs | `analyst/classify.py` | every label must match a JSON schema (`output_config.format`); `classify_one` uses `messages.parse` with a Pydantic model |
| Message Batches | `analyst/classify.py` | one Haiku request per failed test in old JUnit reports, at half price; results are matched by `custom_id` because they come back in any order |
| Errors and rate limits | `analyst/client.py` | the SDK retries 429, 5xx and 529 up to 4 times with backoff; what still fails becomes one sentence of advice, and a bad key is not retried |

The tests run the whole tool against a fake Claude API, so they need no key, no network and cost nothing:

```bash
make mcp-test    # MCP server, hook, analyst and agent
```

### Golden-set evaluation

`analyst/eval/golden.jsonl` holds 18 failures labelled by hand: 4 or 5 per label, with clear and borderline cases (21.4 ms against a 20 ms limit is flaky timing; 480 ms is a product bug). `python -m analyst eval` runs the classifier on all of them and prints accuracy, precision and recall per label, a confusion matrix and every miss. It exits with an error below 80 % accuracy, so a prompt or model change that makes the classifier worse fails like any other test.

## The bench doctor (agent on the Claude Agent SDK)

`agent/` is an agent that investigates a run by itself: it reads the bench through the MCP server, reads the test and sensor code, writes a Markdown report to `reports/` and returns a structured verdict.

```bash
python -m agent                     # or: make doctor
python -m agent --allow-run         # may run the suite first
```

Exit code 0 means the run is green, 2 that it needs attention, 1 that the agent failed, so a CI job can act on it.

| Guardrail | How |
| --- | --- |
| Only listed tools | `allowed_tools` (Read, Grep, Glob, Write, three bench tools) with permission mode `dontAsk`: anything else is refused, nobody is asked |
| No shell | Bash is in `disallowed_tools` and a PreToolUse hook refuses it again |
| Writes only in `reports/` | PreToolUse hook resolves the path, so `reports/../README.md` and symlinks out are refused |
| No finishing without a report | Stop hook blocks the first attempt to stop if no new report exists |
| Bounded run | `max_turns=25`, `max_budget_usd=2` |
| Running tests is opt-in | `run_test_suite` is allowed and turned on in the server only with `--allow-run` |
| Structured verdict | `output_format` with a JSON schema: verdict, failed tests with measured value and limit, evidence, likely cause, next step, report path |

The guardrails are plain functions with their own tests; the agent loop is tested with a fake `query`, so CI needs neither the CLI nor a key.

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
