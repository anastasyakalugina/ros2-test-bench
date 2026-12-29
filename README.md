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
| GitHub Actions | Builds the image and runs the suite on every push, keeps the JUnit report. |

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
