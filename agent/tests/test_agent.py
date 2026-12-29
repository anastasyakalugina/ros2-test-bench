"""The bench doctor's guardrails and wiring. No CLI, no API key: the agent loop is faked."""

import os
import time

import anyio
import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

from agent import doctor, guardrails
from agent.__main__ import main


@pytest.fixture(autouse=True)
def repo_in_tmp(monkeypatch, tmp_path):
    """investigate() creates reports/; keep it out of the real repository."""
    monkeypatch.setattr(doctor, 'REPO_ROOT', tmp_path)


# --------------------------------------------------------------- guardrails

@pytest.mark.parametrize('path, ok', [
    ('reports/2026-12-29-triage.md', True),
    ('reports/sub/notes.md', True),
    ('reports', False),
    ('reports/../README.md', False),
    ('ros2_ws/src/fake_sensor/fake_sensor/sensor_node.py', False),
    ('/etc/passwd', False),
    ('', False),
])
def test_writes_are_allowed_only_inside_reports(tmp_path, path, ok):
    assert guardrails.write_allowed(path, tmp_path) is ok


def test_a_symlink_out_of_reports_is_refused(tmp_path):
    (tmp_path / 'reports').mkdir()
    (tmp_path / 'reports' / 'escape').symlink_to(tmp_path)
    assert guardrails.write_allowed('reports/escape/README.md', tmp_path) is False


@pytest.mark.parametrize('tool, tool_input, refused', [
    ('Bash', {'command': 'ls'}, True),
    ('Write', {'file_path': 'reports/x.md'}, False),
    ('Write', {'file_path': 'Makefile'}, True),
    ('Edit', {'file_path': 'ros2_ws/src/fake_sensor/test/test_sensor_topic.py'}, True),
    ('Read', {'file_path': 'Makefile'}, False),
    ('mcp__bench__get_last_run_summary', {}, False),
])
def test_check_tool(tmp_path, tool, tool_input, refused):
    assert (guardrails.check_tool(tool, tool_input, tmp_path) is not None) is refused


def test_the_pre_tool_use_hook_denies_with_a_reason(tmp_path):
    out = anyio.run(guardrails.pre_tool_use,
                    {'tool_name': 'Write', 'tool_input': {'file_path': 'Makefile'}, 'cwd': str(tmp_path)},
                    'toolu_1', None)
    decision = out['hookSpecificOutput']
    assert decision['permissionDecision'] == 'deny'
    assert 'reports/' in decision['permissionDecisionReason']


def test_the_pre_tool_use_hook_lets_safe_calls_through(tmp_path):
    out = anyio.run(guardrails.pre_tool_use,
                    {'tool_name': 'Grep', 'tool_input': {'pattern': 'rate'}, 'cwd': str(tmp_path)}, 'toolu_2', None)
    assert out == {}


def test_the_stop_hook_blocks_until_a_report_exists(tmp_path):
    started = time.time() - 1
    stop = guardrails.stop_requires_report(started)
    blocked = anyio.run(stop, {'cwd': str(tmp_path), 'stop_hook_active': False}, None, None)
    assert blocked['decision'] == 'block'
    (tmp_path / 'reports').mkdir()
    (tmp_path / 'reports' / 'triage.md').write_text('# report')
    assert anyio.run(stop, {'cwd': str(tmp_path), 'stop_hook_active': False}, None, None) == {}


def test_the_stop_hook_does_not_loop(tmp_path):
    stop = guardrails.stop_requires_report(time.time())
    assert anyio.run(stop, {'cwd': str(tmp_path), 'stop_hook_active': True}, None, None) == {}


def test_an_old_report_does_not_count(tmp_path):
    (tmp_path / 'reports').mkdir()
    old = tmp_path / 'reports' / 'old.md'
    old.write_text('# old')
    os.utime(old, (time.time() - 3600, time.time() - 3600))
    stop = guardrails.stop_requires_report(time.time() - 5)
    assert anyio.run(stop, {'cwd': str(tmp_path), 'stop_hook_active': False}, None, None)['decision'] == 'block'


# --------------------------------------------------------------- options

def test_options_limit_the_agent():
    options = doctor.build_options()
    assert options.model == 'claude-sonnet-5-6'
    assert options.permission_mode == 'dontAsk'
    assert 'Bash' in options.disallowed_tools and 'Bash' not in options.allowed_tools
    assert doctor.RUN_TOOL not in options.allowed_tools
    assert options.max_turns == doctor.MAX_TURNS and options.max_budget_usd == doctor.MAX_BUDGET_USD
    assert options.mcp_servers['bench']['args'] == ['-m', 'mcp_server']
    assert 'BENCH_ALLOW_RUN' not in options.mcp_servers['bench']['env']
    assert options.output_format['type'] == 'json_schema'
    assert set(options.hooks) == {'PreToolUse', 'Stop'}


def test_allow_run_adds_the_run_tool_and_turns_it_on():
    options = doctor.build_options(allow_run=True)
    assert doctor.RUN_TOOL in options.allowed_tools
    assert options.mcp_servers['bench']['env']['BENCH_ALLOW_RUN'] == '1'


def test_deep_uses_the_larger_model():
    assert doctor.build_options(deep=True).model == 'claude-opus-5-6'


def test_the_verdict_schema_is_strict():
    schema = doctor.VERDICT_SCHEMA
    assert schema['additionalProperties'] is False
    assert set(schema['required']) == set(schema['properties'])


# --------------------------------------------------------------- the loop, faked

VERDICT = {'verdict': 'failing', 'failed_tests': [{'name': 'test_rate_within_tolerance',
                                                   'measured': '5.02 Hz', 'limit': '9-11 Hz'}],
           'likely_cause': 'half of the messages are dropped', 'evidence': ['sensor_node.py: drop_rate'],
           'next_step': 'check drop_rate in docker-compose.yml', 'report_path': 'reports/x-triage.md'}


def fake_query(verdict=VERDICT, is_error=False):
    async def query(prompt, options):
        assert options.permission_mode == 'dontAsk'
        yield AssistantMessage(content=[TextBlock(text='Reading the last run.')], model='claude-sonnet-5-6')
        yield ResultMessage(subtype='success', duration_ms=1000, duration_api_ms=800, is_error=is_error,
                            num_turns=7, session_id='s1', total_cost_usd=0.042, structured_output=verdict,
                            permission_denials=[{'tool_name': 'Bash'}])
    return query


def test_investigate_returns_the_structured_verdict():
    seen = []
    result = anyio.run(lambda: doctor.investigate('q', on_text=seen.append, query_fn=fake_query()))
    assert result.verdict == VERDICT
    assert result.turns == 7 and result.cost_usd == 0.042
    assert result.denials == [{'tool_name': 'Bash'}]
    assert seen == ['Reading the last run.']


def test_cli_exit_codes(monkeypatch, capsys):
    async def fake_investigate(question, allow_run, deep, on_text):
        return await doctor.investigate(question, on_text=on_text, query_fn=fake_query())
    monkeypatch.setattr('agent.__main__.investigate', fake_investigate)
    assert main([]) == 2                      # failing run needs attention
    assert '"verdict": "failing"' in capsys.readouterr().out

    async def green(question, allow_run, deep, on_text):
        return await doctor.investigate(question, on_text=on_text,
                                        query_fn=fake_query({**VERDICT, 'verdict': 'green', 'failed_tests': []}))
    monkeypatch.setattr('agent.__main__.investigate', green)
    assert main([]) == 0


def test_cli_reports_an_agent_failure(monkeypatch, capsys):
    async def broken(question, allow_run, deep, on_text):
        raise RuntimeError('Claude Code not found')
    monkeypatch.setattr('agent.__main__.investigate', broken)
    assert main([]) == 1
    assert 'Claude Code not found' in capsys.readouterr().err
