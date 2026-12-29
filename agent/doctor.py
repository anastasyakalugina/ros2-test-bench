"""The bench doctor: an agent on the Claude Agent SDK that investigates a test run.

It reads the bench through the project's MCP server, reads the source with
Read/Grep/Glob, writes a Markdown report to reports/ and returns a structured
verdict that a script or CI job can act on.

What keeps it in bounds:
- an allow-list of tools and permission mode dontAsk: anything not listed is refused;
- guardrails.py hooks: no shell, writes only in reports/, no finishing without a report;
- max_turns and max_budget_usd stop a run that goes in circles;
- run_test_suite is offered only with --allow-run.
"""

import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from analyst.models import model_for

from agent import guardrails

REPO_ROOT = Path(__file__).resolve().parent.parent

MAX_TURNS = 25
MAX_BUDGET_USD = 2.0

READ_TOOLS = ['Read', 'Grep', 'Glob']
BENCH_TOOLS = ['mcp__bench__get_last_run_summary', 'mcp__bench__get_live_sensor_rate',
               'mcp__bench__query_prometheus']
RUN_TOOL = 'mcp__bench__run_test_suite'

VERDICT_SCHEMA = {
    'type': 'object',
    'properties': {
        'verdict': {'type': 'string', 'enum': ['green', 'failing', 'stale', 'broken_self_check', 'no_data']},
        'failed_tests': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {'name': {'type': 'string'}, 'measured': {'type': 'string'},
                               'limit': {'type': 'string'}},
                'required': ['name', 'measured', 'limit'],
                'additionalProperties': False,
            },
        },
        'likely_cause': {'type': 'string'},
        'evidence': {'type': 'array', 'items': {'type': 'string'}},
        'next_step': {'type': 'string'},
        'report_path': {'type': 'string'},
    },
    'required': ['verdict', 'failed_tests', 'likely_cause', 'evidence', 'next_step', 'report_path'],
    'additionalProperties': False,
}

SYSTEM_PROMPT = """You are the bench doctor for a ROS 2 sensor test bench.
Investigate the last test run and explain it. Never guess a value: read it with a tool.

1. Start with mcp__bench__get_last_run_summary. If the results are stale, say so first.
2. For failed tests, compare the measured values with the limits (10 Hz +/- 10 %, p95 under 20 ms)
   and read the test and the sensor code (ros2_ws/src/fake_sensor) to find the likely cause.
3. Check mcp__bench__get_live_sensor_rate to tell a bad run from a bad node right now.
4. If degraded_rate_hz is within the rate tolerance, the self-check is broken: that comes first.
5. Write a short Markdown report to reports/<YYYY-MM-DD-HHMM>-triage.md: verdict, failed tests with
   measured value and limit, evidence with file paths, likely cause, next step.
6. Finish with the structured verdict; report_path is the file you wrote.
You cannot run shell commands or change any file outside reports/."""


def build_options(allow_run=False, deep=False, started_at=None, cwd=REPO_ROOT):
    from claude_agent_sdk import ClaudeAgentOptions, HookMatcher

    started_at = started_at if started_at is not None else time.time()
    allowed = READ_TOOLS + ['Write'] + BENCH_TOOLS + ([RUN_TOOL] if allow_run else [])
    env = {'PROMETHEUS_URL': 'http://localhost:9090'}
    if allow_run:
        env['BENCH_ALLOW_RUN'] = '1'
    return ClaudeAgentOptions(
        model=model_for('deep' if deep else 'triage'),
        system_prompt=SYSTEM_PROMPT,
        cwd=str(cwd),
        mcp_servers={'bench': {'type': 'stdio', 'command': sys.executable,
                               'args': ['-m', 'mcp_server'], 'env': env}},
        strict_mcp_config=True,
        allowed_tools=allowed,
        disallowed_tools=sorted(guardrails.SHELL_TOOLS | {'Edit', 'MultiEdit', 'NotebookEdit',
                                                           'WebFetch', 'WebSearch'}),
        permission_mode='dontAsk',
        hooks={
            'PreToolUse': [HookMatcher(matcher=None, hooks=[guardrails.pre_tool_use])],
            'Stop': [HookMatcher(matcher=None, hooks=[guardrails.stop_requires_report(started_at)])],
        },
        max_turns=MAX_TURNS,
        max_budget_usd=MAX_BUDGET_USD,
        output_format={'type': 'json_schema', 'schema': VERDICT_SCHEMA},
        setting_sources=['project'],
    )


@dataclass
class DoctorResult:
    verdict: dict | None
    text: str
    turns: int
    cost_usd: float | None
    is_error: bool
    denials: list = field(default_factory=list)


async def investigate(question, allow_run=False, deep=False, on_text=print, query_fn=None):
    """Run the agent once; stream its text to on_text and return the structured verdict."""
    from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock, query

    query_fn = query_fn or query
    (REPO_ROOT / guardrails.REPORTS_DIR).mkdir(exist_ok=True)
    options = build_options(allow_run=allow_run, deep=deep)
    texts = []
    result = None
    async for message in query_fn(prompt=question, options=options):
        if isinstance(message, AssistantMessage):
            for block in message.content:
                if isinstance(block, TextBlock):
                    texts.append(block.text)
                    on_text(block.text)
        elif isinstance(message, ResultMessage):
            result = message
    if result is None:
        return DoctorResult(None, '\n'.join(texts), 0, None, True, ['the agent ended without a result'])
    return DoctorResult(result.structured_output, '\n'.join(texts), result.num_turns,
                        result.total_cost_usd, result.is_error, list(result.permission_denials or []))
