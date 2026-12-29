---
name: triage-test-run
description: Triage a run of the ROS 2 test bench - whether it is green, stale or failing, and why. Use when asked how the last run went, why tests failed, or whether the bench can be trusted.
---

# Triage a test bench run

Uses the `ros2-test-bench` MCP server from `.mcp.json`.

1. Call `get_last_run_summary`. If `stale` is true, say so first and offer a fresh run: `run_test_suite` if it is allowed, otherwise ask the user to run `make test`.
2. For each failed test, read `bench://tests/<name>` and compare its measurements with the limits in [reference.md](reference.md).
3. Call `get_live_sensor_rate` to tell a broken run from a broken node.
4. Check the self-test before trusting a green run: `degraded_rate_hz` must be clearly below 9 Hz. If it is not, the suite can no longer catch a broken sensor, and that outranks every other finding.
5. Answer in this order: verdict, failed tests with measured value and limit, likely cause, next step. Do not claim more than the data shows.

For what each test means and the usual causes of each failure, read [reference.md](reference.md).
