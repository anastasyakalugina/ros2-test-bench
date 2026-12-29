"""Ask Claude about the test bench: a tool-use loop with streaming and prompt caching.

Claude gets three tools that read the bench (the same functions the MCP server
exposes), calls them as it needs, and streams its answer to the terminal.

- Prompt caching: the long, unchanging system prompt (limits, metric catalog,
  usual causes) carries cache_control, so every later turn and every later
  question within 5 minutes reads it from the cache instead of paying for it again.
- Context: tool results are cut to a size limit, and the loop stops after a
  fixed number of rounds, so one bad tool cannot fill the context window.
"""

import asyncio
import json
from dataclasses import dataclass, field
from pathlib import Path

from mcp.server.mcpserver.exceptions import ResourceError, ToolError

from analyst.client import AnalystError
from analyst.models import model_for
from mcp_server import server as bench

REFERENCE = (Path(__file__).resolve().parents[1] / '.claude' / 'skills' / 'triage-test-run' / 'reference.md')

MAX_TOOL_ROUNDS = 6
MAX_TOOL_RESULT_CHARS = 4000
MAX_TOKENS = 16000   # thinking counts toward it, and Sonnet 5.6 always thinks

TOOLS = [
    {
        'name': 'get_last_run_summary',
        'description': 'Summary of the last pytest run: passed and failed tests, durations, measured '
                       'values (rate_hz, latency_p95_ms, degraded_rate_hz), how old the run is and whether it is stale.',
        'input_schema': {'type': 'object', 'properties': {}},
    },
    {
        'name': 'get_test_result',
        'description': 'Last result, duration and measurements of one test, by its exact name '
                       '(for example test_rate_within_tolerance).',
        'input_schema': {'type': 'object', 'properties': {'test_name': {'type': 'string'}},
                         'required': ['test_name']},
    },
    {
        'name': 'get_live_sensor_rate',
        'description': 'Live publish and drop rate of the running sensor node, in messages per second. '
                       'Call it again whenever you need the current value.',
        'input_schema': {'type': 'object',
                         'properties': {'window_seconds': {'type': 'integer', 'minimum': 10, 'maximum': 600,
                                                           'description': 'rate() window in seconds, default 30'}}},
    },
]


def system_prompt():
    reference = REFERENCE.read_text() if REFERENCE.exists() else ''
    return [{
        'type': 'text',
        'text': ('You triage runs of a ROS 2 sensor test bench. Use the tools; never guess a value. '
                 'Answer in this order: verdict, failed tests with measured value and limit, likely cause, '
                 'next step. If the results are stale, say so first.\n\n'
                 f'{reference}\n\n## Metrics\n\n{bench.METRIC_CATALOG}'),
        'cache_control': {'type': 'ephemeral'},
    }]


async def _call_tool(name, args):
    if name == 'get_last_run_summary':
        return await bench.get_last_run_summary()
    if name == 'get_test_result':
        return await bench.test_result(args['test_name'])
    if name == 'get_live_sensor_rate':
        window = int(args.get('window_seconds', 30))
        if not 10 <= window <= 600:
            raise ToolError('window_seconds must be between 10 and 600')
        return await bench.get_live_sensor_rate(window)
    raise ToolError(f'unknown tool {name}')


def run_tool(name, args):
    """Run one tool; return (text, is_error). Long results are cut to keep the context small."""
    try:
        text = json.dumps(asyncio.run(_call_tool(name, args)))
        is_error = False
    except (ToolError, ResourceError) as error:
        text, is_error = str(error), True
    if len(text) > MAX_TOOL_RESULT_CHARS:
        text = text[:MAX_TOOL_RESULT_CHARS] + ' ...[cut to keep the context small]'
    return text, is_error


@dataclass
class TriageResult:
    answer: str
    model: str
    rounds: int
    stop_reason: str
    usage: dict = field(default_factory=dict)


def triage(client, question, deep=False, on_text=print):
    """Answer a question about the bench. on_text receives streamed text as it arrives."""
    model = model_for('deep' if deep else 'triage')
    messages = [{'role': 'user', 'content': question}]
    usage = {'input_tokens': 0, 'output_tokens': 0, 'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0}
    answer = []

    for round_no in range(1, MAX_TOOL_ROUNDS + 1):
        with client.messages.stream(model=model, max_tokens=MAX_TOKENS, system=system_prompt(),
                                    tools=TOOLS, messages=messages) as stream:
            for text in stream.text_stream:
                answer.append(text)
                on_text(text)
            message = stream.get_final_message()

        for key in usage:
            usage[key] += getattr(message.usage, key, 0) or 0

        if message.stop_reason != 'tool_use':
            if message.stop_reason == 'max_tokens':
                on_text(f'\n[answer cut at max_tokens={MAX_TOKENS}]')
            return TriageResult(''.join(answer), model, round_no, message.stop_reason, usage)

        messages.append({'role': 'assistant', 'content': message.content})
        results = []
        for block in message.content:
            if block.type == 'tool_use':
                text, is_error = run_tool(block.name, block.input or {})
                results.append({'type': 'tool_result', 'tool_use_id': block.id,
                                'content': text, 'is_error': is_error})
        messages.append({'role': 'user', 'content': results})

    raise AnalystError(f'Claude was still calling tools after {MAX_TOOL_ROUNDS} rounds; stopped.')
