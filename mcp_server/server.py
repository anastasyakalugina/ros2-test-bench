"""MCP server for the ROS 2 test bench.

Lets Claude answer questions such as "how did the last run go?" from the same
data the Grafana dashboard shows: Prometheus, the JUnit report and, if allowed,
a fresh run of the test suite.

Primitives, by who decides to use them:
- tools (Claude decides): last run summary, live sensor rate, any PromQL query,
  running the suite;
- resources (the app decides): metric catalog, latest JUnit report, one test's
  last result by name;
- prompts (the user decides): triage the last run, write a test report for a PR.
"""

import asyncio
import os
import re
import shlex
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Annotated

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from mcp_server.prometheus import Prometheus, PrometheusUnavailable

REPO_ROOT = Path(__file__).resolve().parent.parent

server = MCPServer(
    name='ros2-test-bench',
    instructions=(
        'Test results and live metrics of a ROS 2 sensor test bench. '
        'Start with get_last_run_summary; check whether the results are stale before trusting them.'),
)

prometheus = Prometheus()

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)


def _stale_after_minutes():
    return float(os.environ.get('BENCH_STALE_MINUTES', '60'))


def _results_dir():
    return Path(os.environ.get('BENCH_RESULTS_DIR', REPO_ROOT / 'results'))


async def _query(promql):
    try:
        return await prometheus.query(promql)
    except PrometheusUnavailable as error:
        raise ToolError(str(error)) from error


# ---------------------------------------------------------------- tools

@server.tool(annotations=READ_ONLY)
async def get_last_run_summary() -> dict:
    """Summary of the last pytest run pushed to Prometheus.

    Returns when the run finished and how long ago, whether it is stale, passed
    and failed counts, every test with its result and duration, and the values
    the tests measured (rate_hz, latency_p95_ms, degraded_rate_hz).
    """
    passed = await _query('ros2_test_passed')
    if not passed:
        raise ToolError('No test results in Prometheus yet. Run the suite with `make test` first.')

    durations = {labels.get('test'): value for labels, value in await _query('ros2_test_duration_seconds')}
    measurements = {labels.get('metric'): value for labels, value in await _query('ros2_test_measurement')}
    last_run = await _query('ros2_test_last_run_timestamp_seconds')

    tests = sorted(
        ({'name': labels.get('test'), 'passed': value == 1, 'duration_s': round(durations.get(labels.get('test'), 0.0), 3)}
         for labels, value in passed),
        key=lambda t: (t['passed'], t['name']))
    failed = [t['name'] for t in tests if not t['passed']]

    summary = {
        'passed': len(tests) - len(failed),
        'failed': len(failed),
        'failed_tests': failed,
        'tests': tests,
        'measurements': {k: round(v, 3) for k, v in sorted(measurements.items())},
    }
    if last_run:
        finished = last_run[0][1]
        age_min = (time.time() - finished) / 60
        summary['finished_at_unix'] = finished
        summary['age_minutes'] = round(age_min, 1)
        summary['stale'] = age_min > _stale_after_minutes()
    return summary


@server.tool(annotations=READ_ONLY)
async def get_live_sensor_rate(
    window_seconds: Annotated[int, Field(
        ge=10, le=600,
        description='Window for rate(), in seconds. Prometheus scrapes every 5 s, so keep it at 10 or more.')] = 30,
) -> dict:
    """Live publish and drop rate of the running sensor node, in messages per second.

    Call it every time you need the current rate: the node keeps running, so an
    earlier answer goes out of date.
    """
    published = await _query(f'sum(rate(sensor_messages_published_total[{window_seconds}s]))')
    dropped = await _query(f'sum(rate(sensor_messages_dropped_total[{window_seconds}s]))')
    configured = await _query('max(sensor_configured_rate_hz)')
    if not published and not configured:
        raise ToolError('The sensor node is not reporting metrics. Start it with `make up`.')
    return {
        'window_seconds': window_seconds,
        'published_per_s': round(published[0][1], 3) if published else 0.0,
        'dropped_per_s': round(dropped[0][1], 3) if dropped else 0.0,
        'configured_rate_hz': configured[0][1] if configured else None,
    }


@server.tool(annotations=READ_ONLY)
async def query_prometheus(
    promql: Annotated[str, Field(
        min_length=1, max_length=500,
        description='A PromQL instant query, for example `ros2_test_passed == 0` or '
                    '`ros2_test_measurement{metric="rate_hz"}`.')],
) -> list[dict]:
    """Run any read-only PromQL instant query and return each series' labels and value."""
    return [{'labels': labels, 'value': value} for labels, value in await _query(promql)]


_RESULT_LINE = re.compile(r'::(?P<name>[\w\[\].-]+) (?P<status>PASSED|FAILED|ERROR|SKIPPED)')
_COLLECTED = re.compile(r'collected (?P<n>\d+) items?')


@server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False))
async def run_test_suite(ctx: Context) -> dict:
    """Run the whole pytest suite in Docker and return the result.

    Takes about a minute and sends a progress update after every test, so the
    client does not time out. Only works when BENCH_ALLOW_RUN=1 is set for the
    server. Results also go to Prometheus, so get_last_run_summary shows them next.
    """
    if os.environ.get('BENCH_ALLOW_RUN') != '1':
        raise ToolError(
            'Running the suite is turned off. Ask the user to run `make test`, '
            'or to start the server with BENCH_ALLOW_RUN=1.')

    command = shlex.split(os.environ.get('BENCH_TEST_COMMAND', 'docker compose run --rm tests'))
    try:
        process = await asyncio.create_subprocess_exec(
            *command, cwd=REPO_ROOT,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    except FileNotFoundError as error:
        raise ToolError(f'Could not start `{command[0]}`. Is Docker installed and running?') from error

    total = None
    done = 0
    results = {'PASSED': 0, 'FAILED': 0, 'ERROR': 0, 'SKIPPED': 0}
    failed = []
    tail = []
    async for raw in process.stdout:
        line = raw.decode(errors='replace').rstrip()
        tail = (tail + [line])[-30:]
        if total is None and (m := _COLLECTED.search(line)):
            total = int(m.group('n'))
        if m := _RESULT_LINE.search(line):
            done += 1
            results[m.group('status')] += 1
            if m.group('status') in ('FAILED', 'ERROR'):
                failed.append(m.group('name'))
            await ctx.report_progress(done, total, f'{m.group("name")} {m.group("status")}')
    exit_code = await process.wait()

    return {
        'exit_code': exit_code,
        'passed': results['PASSED'],
        'failed': results['FAILED'] + results['ERROR'],
        'skipped': results['SKIPPED'],
        'failed_tests': failed,
        'output_tail': '\n'.join(tail),
    }


# ---------------------------------------------------------------- resources

METRIC_CATALOG = """\
| Metric | Source | Meaning |
| --- | --- | --- |
| ros2_test_passed{test} | test run | 1 if the test passed in the last run, 0 if it failed |
| ros2_test_duration_seconds{test} | test run | duration of each test |
| ros2_test_measurement{test,metric} | test run | measured values: rate_hz, latency_p95_ms, degraded_rate_hz |
| ros2_test_last_run_timestamp_seconds | test run | when the last run finished (Pushgateway never forgets, so check age) |
| sensor_messages_published_total | node | counter of published messages; use rate() |
| sensor_messages_dropped_total | node | counter of messages dropped on purpose (drop_rate) |
| sensor_configured_rate_hz | node | configured publish rate |
"""


@server.resource('bench://metrics/catalog', name='metric-catalog', mime_type='text/markdown')
def metric_catalog() -> str:
    """Every metric the bench exports, where it comes from and what it means."""
    return METRIC_CATALOG


@server.resource('bench://junit/latest', name='junit-latest', mime_type='text/plain')
def junit_latest() -> str:
    """The JUnit report of the last local run (results/junit.xml), as a readable summary."""
    path = _results_dir() / 'junit.xml'
    if not path.exists():
        raise ResourceError(f'No JUnit report at {path}. Run `make test` first.')
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == 'testsuite' else root.findall('testsuite')
    lines = []
    for suite in suites:
        lines.append(
            f"{suite.get('name', 'pytest')}: {suite.get('tests')} tests, {suite.get('failures')} failures, "
            f"{suite.get('errors')} errors, {suite.get('skipped')} skipped, {suite.get('time')} s")
        for case in suite.findall('testcase'):
            problem = case.find('failure')
            if problem is None:
                problem = case.find('error')
            if problem is not None:
                status = 'FAILED'
            elif case.find('skipped') is not None:
                status = 'SKIPPED'
            else:
                status = 'PASSED'
            line = f"  {status} {case.get('name')} ({case.get('time')} s)"
            if problem is not None and problem.get('message'):
                line += f": {problem.get('message')}"
            lines.append(line)
    return '\n'.join(lines)


@server.resource('bench://tests/{test_name}', name='test-result', mime_type='application/json')
async def test_result(test_name: str) -> dict:
    """Last result, duration and measurements of one test, by its name."""
    label = test_name.replace('\\', '\\\\').replace('"', '\\"')
    try:
        passed = await prometheus.query(f'ros2_test_passed{{test="{label}"}}')
        duration = await prometheus.query(f'ros2_test_duration_seconds{{test="{label}"}}')
        measured = await prometheus.query(f'ros2_test_measurement{{test="{label}"}}')
    except PrometheusUnavailable as error:
        raise ResourceError(str(error)) from error
    if not passed:
        raise ResourceError(f'No result for a test named {test_name!r} in the last run.')
    return {
        'test': test_name,
        'passed': passed[0][1] == 1,
        'duration_s': duration[0][1] if duration else None,
        'measurements': {labels.get('metric'): value for labels, value in measured},
    }


# ---------------------------------------------------------------- prompts

@server.prompt(title='Triage the last test run')
def triage_last_run() -> str:
    """Find out why the last run failed, or confirm that it is really green."""
    return (
        'Triage the last run of the ROS 2 test bench.\n'
        '1. Call get_last_run_summary. If it is stale, say so before anything else.\n'
        '2. For each failed test, read bench://tests/<name> and compare its measurements with the limits: '
        'rate 10 Hz +/- 10 %, p95 latency under 20 ms.\n'
        '3. Call get_live_sensor_rate to see whether the node is degraded right now.\n'
        '4. If degraded_rate_hz is inside the rate tolerance, the self-check failed: '
        'the suite can no longer catch a broken sensor. Call that out first.\n'
        'Answer with: verdict, failed tests with the measured value and the limit, likely cause, next step.')


@server.prompt(title='Test report for a pull request')
def pr_test_report(pr_title: str) -> str:
    """A short test report to paste into a pull request."""
    return (
        f'Write a short test report for the pull request "{pr_title}".\n'
        'Use get_last_run_summary and, if a local run exists, bench://junit/latest. '
        'Include: passed and failed counts, measured rate and p95 latency, how old the run is, '
        'and failed tests with their measured value. Plain Markdown, at most 10 lines, no claims '
        'the data does not show.')
