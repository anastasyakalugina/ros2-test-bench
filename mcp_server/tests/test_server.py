"""Talks to the MCP server in-process, the same way Claude Code does over stdio."""

import json
import sys
import time

import httpx
import pytest
from mcp import Client

from mcp_server import server as bench
from mcp_server.prometheus import Prometheus

from .conftest import green_run, vector

pytestmark = pytest.mark.anyio


def text(result):
    return '\n'.join(getattr(part, 'text', '') for part in result.content)


def data(result):
    if result.structured_content is not None:
        content = result.structured_content
        return content.get('result', content) if isinstance(content, dict) and set(content) == {'result'} else content
    return json.loads(text(result))


async def test_server_offers_its_primitives():
    async with Client(bench.server) as client:
        tools = {t.name for t in (await client.list_tools()).tools}
        resources = {str(r.uri) for r in (await client.list_resources()).resources}
        templates = {t.uri_template for t in (await client.list_resource_templates()).resource_templates}
        prompts = {p.name for p in (await client.list_prompts()).prompts}
    assert tools == {'get_last_run_summary', 'get_live_sensor_rate', 'query_prometheus', 'run_test_suite'}
    assert resources == {'bench://metrics/catalog', 'bench://junit/latest'}
    assert templates == {'bench://tests/{test_name}'}
    assert prompts == {'triage_last_run', 'pr_test_report'}


async def test_read_only_tools_say_so():
    async with Client(bench.server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    for name in ('get_last_run_summary', 'get_live_sensor_rate', 'query_prometheus'):
        assert tools[name].annotations.read_only_hint is True
    assert tools['run_test_suite'].annotations.read_only_hint is False


async def test_summary_of_a_green_run(fake_prometheus):
    fake_prometheus.answers = green_run()
    async with Client(bench.server) as client:
        result = await client.call_tool('get_last_run_summary', {})
    assert not result.is_error, text(result)
    summary = data(result)
    assert summary['passed'] == 4 and summary['failed'] == 0
    assert summary['measurements']['rate_hz'] == 9.98
    assert summary['stale'] is False


async def test_summary_lists_failed_tests_first(fake_prometheus):
    fake_prometheus.answers = green_run(failed=['test_rate_within_tolerance'])
    async with Client(bench.server) as client:
        summary = data(await client.call_tool('get_last_run_summary', {}))
    assert summary['failed_tests'] == ['test_rate_within_tolerance']
    assert summary['tests'][0]['name'] == 'test_rate_within_tolerance'


async def test_old_results_are_marked_stale(fake_prometheus):
    fake_prometheus.answers = green_run(finished=time.time() - 3 * 3600)
    async with Client(bench.server) as client:
        summary = data(await client.call_tool('get_last_run_summary', {}))
    assert summary['stale'] is True
    assert summary['age_minutes'] > 170


async def test_no_results_yet_tells_claude_what_to_do(fake_prometheus):
    async with Client(bench.server) as client:
        result = await client.call_tool('get_last_run_summary', {})
    assert result.is_error
    assert 'make test' in text(result)


async def test_prometheus_down_is_a_readable_error(monkeypatch):
    def refuse(request):
        raise httpx.ConnectError('connection refused')
    monkeypatch.setattr(bench, 'prometheus', Prometheus('http://down.test', transport=httpx.MockTransport(refuse)))
    async with Client(bench.server) as client:
        result = await client.call_tool('get_last_run_summary', {})
    assert result.is_error
    assert 'not reachable' in text(result) and 'make up' in text(result)


async def test_live_rate_uses_the_requested_window(fake_prometheus):
    fake_prometheus.answers = {
        'sum(rate(sensor_messages_published_total[60s]))': vector(({}, 10.02)),
        'sum(rate(sensor_messages_dropped_total[60s]))': vector(({}, 0)),
        'max(sensor_configured_rate_hz)': vector(({}, 10)),
    }
    async with Client(bench.server) as client:
        rate = data(await client.call_tool('get_live_sensor_rate', {'window_seconds': 60}))
    assert rate['published_per_s'] == 10.02
    assert rate['configured_rate_hz'] == 10


@pytest.mark.parametrize('window', [5, 601])
async def test_live_rate_rejects_windows_out_of_range(fake_prometheus, window):
    async with Client(bench.server) as client:
        result = await client.call_tool('get_live_sensor_rate', {'window_seconds': window})
    assert result.is_error
    assert fake_prometheus.queries == []


async def test_query_prometheus_passes_the_query_through(fake_prometheus):
    fake_prometheus.answers = {'ros2_test_passed == 0': vector(({'test': 'test_frame_id'}, 0))}
    async with Client(bench.server) as client:
        rows = data(await client.call_tool('query_prometheus', {'promql': 'ros2_test_passed == 0'}))
    assert rows == [{'labels': {'test': 'test_frame_id'}, 'value': 0.0}]


async def test_bad_promql_comes_back_as_an_error(monkeypatch):
    def reject(request):
        return httpx.Response(400, json={'status': 'error', 'error': 'parse error at char 5'})
    monkeypatch.setattr(bench, 'prometheus', Prometheus('http://p.test', transport=httpx.MockTransport(reject)))
    async with Client(bench.server) as client:
        result = await client.call_tool('query_prometheus', {'promql': 'rate(('})
    assert result.is_error and 'parse error' in text(result)


async def test_metric_catalog_resource():
    async with Client(bench.server) as client:
        result = await client.read_resource('bench://metrics/catalog')
    assert 'ros2_test_passed' in result.contents[0].text


async def test_one_test_by_name(fake_prometheus):
    fake_prometheus.answers = {
        'ros2_test_passed{test="test_latency_p95"}': vector(({'test': 'test_latency_p95'}, 1)),
        'ros2_test_duration_seconds{test="test_latency_p95"}': vector(({'test': 'test_latency_p95'}, 3.4)),
        'ros2_test_measurement{test="test_latency_p95"}': vector(({'metric': 'latency_p95_ms'}, 1.2)),
    }
    async with Client(bench.server) as client:
        result = await client.read_resource('bench://tests/test_latency_p95')
    body = json.loads(result.contents[0].text)
    assert body == {'test': 'test_latency_p95', 'passed': True, 'duration_s': 3.4,
                    'measurements': {'latency_p95_ms': 1.2}}


JUNIT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" errors="0" failures="1" skipped="0" tests="2" time="12.3">
<testcase classname="test.test_sensor_topic" name="test_frame_id" time="3.4"/>
<testcase classname="test.test_sensor_topic" name="test_rate_within_tolerance" time="3.5">
<failure message="AssertionError: rate 5.02 Hz, expected 10.0 Hz +/- 10%">trace</failure></testcase>
</testsuite></testsuites>"""


async def test_junit_resource_summarises_the_report(tmp_path, monkeypatch):
    (tmp_path / 'junit.xml').write_text(JUNIT)
    monkeypatch.setenv('BENCH_RESULTS_DIR', str(tmp_path))
    async with Client(bench.server) as client:
        report = (await client.read_resource('bench://junit/latest')).contents[0].text
    assert '2 tests, 1 failures' in report
    assert 'PASSED test_frame_id' in report
    assert 'FAILED test_rate_within_tolerance (3.5 s): AssertionError: rate 5.02 Hz' in report


async def test_run_is_off_unless_allowed(monkeypatch):
    monkeypatch.delenv('BENCH_ALLOW_RUN', raising=False)
    async with Client(bench.server) as client:
        result = await client.call_tool('run_test_suite', {})
    assert result.is_error and 'BENCH_ALLOW_RUN=1' in text(result)


FAKE_PYTEST = r"""
import time
print('collected 3 items')
for name, status in [('test_a', 'PASSED'), ('test_b', 'FAILED'), ('test_c', 'PASSED')]:
    print(f'test/test_x.py::{name} {status}', flush=True)
    time.sleep(0.05)
raise SystemExit(1)
"""


async def test_run_reports_progress_after_every_test(tmp_path, monkeypatch):
    script = tmp_path / 'fake_pytest.py'
    script.write_text(FAKE_PYTEST)
    monkeypatch.setenv('BENCH_ALLOW_RUN', '1')
    monkeypatch.setenv('BENCH_TEST_COMMAND', f'{sys.executable} {script}')
    progress = []

    async def on_progress(done, total, message):
        progress.append((done, total, message))

    async with Client(bench.server) as client:
        result = await client.call_tool('run_test_suite', {}, progress_callback=on_progress)
    outcome = data(result)
    assert outcome['exit_code'] == 1
    assert outcome['passed'] == 2 and outcome['failed'] == 1
    assert outcome['failed_tests'] == ['test_b']
    assert [(d, t) for d, t, _ in progress] == [(1, 3), (2, 3), (3, 3)]
    assert progress[1][2] == 'test_b FAILED'


async def test_triage_prompt_comes_back_as_a_user_message():
    async with Client(bench.server) as client:
        prompt = await client.get_prompt('triage_last_run')
    assert prompt.messages[0].role == 'user'
    assert 'get_last_run_summary' in prompt.messages[0].content.text


async def test_pr_report_prompt_uses_the_title():
    async with Client(bench.server) as client:
        prompt = await client.get_prompt('pr_test_report', {'pr_title': 'Faster sensor timer'})
    assert 'Faster sensor timer' in prompt.messages[0].content.text
