"""The analyst against a fake Claude API: no key, no network, no cost."""

import json
import re
from collections import Counter

import anthropic
import pytest

from analyst import classify, triage
from analyst.__main__ import main
from analyst.client import AnalystError, explain
from analyst.models import model_for
from mcp_server.server import ToolError

from .fake_api import FakeAPI, batch, error, message, ok_json, ok_stream, stream_body

MESSAGES = ('POST', '/v1/messages')
SUMMARY = {'passed': 3, 'failed': 1, 'failed_tests': ['test_rate_within_tolerance'],
           'measurements': {'rate_hz': 5.02}, 'stale': False}


@pytest.fixture(autouse=True)
def fast_retries(monkeypatch):
    """The SDK waits between retries; tests should not."""
    monkeypatch.setattr('anthropic._base_client.BaseClient._calculate_retry_timeout',
                        lambda self, *a, **k: 0, raising=False)


@pytest.fixture
def bench_tools(monkeypatch):
    calls = []

    async def summary():
        calls.append('summary')
        return SUMMARY

    async def one_test(name):
        calls.append(f'test:{name}')
        if name == 'nope':
            raise ToolError("No result for a test named 'nope' in the last run.")
        return {'test': name, 'passed': False, 'measurements': {'rate_hz': 5.02}}

    async def live(window):
        calls.append(f'live:{window}')
        return {'published_per_s': 10.0}

    monkeypatch.setattr(triage.bench, 'get_last_run_summary', summary)
    monkeypatch.setattr(triage.bench, 'test_result', one_test)
    monkeypatch.setattr(triage.bench, 'get_live_sensor_rate', live)
    return calls


# --------------------------------------------------------------- models

def test_each_job_has_its_model():
    assert model_for('classify') == 'claude-haiku-5-5'
    assert model_for('triage') == 'claude-sonnet-5-6'
    assert model_for('deep') == 'claude-opus-5-6'


def test_models_can_be_overridden(monkeypatch):
    monkeypatch.setenv('ANALYST_MODEL_TRIAGE', 'claude-opus-5-6')
    assert model_for('triage') == 'claude-opus-5-6'


# --------------------------------------------------------------- triage: tool use, streaming, caching

def test_triage_calls_a_tool_then_streams_the_answer(bench_tools):
    api = FakeAPI({MESSAGES: [
        ok_stream(stream_body([('text', 'Checking. '),
                               ('tool_use', 'toolu_1', 'get_last_run_summary', {})], 'tool_use')),
        ok_stream(stream_body([('text', 'Verdict: rate test failed at 5.02 Hz.')], 'end_turn',
                              usage={'input_tokens': 40, 'output_tokens': 1,
                                     'cache_read_input_tokens': 900, 'cache_creation_input_tokens': 0})),
    ]})
    streamed = []
    result = triage.triage(api.client(), 'Why did the run fail?', on_text=streamed.append)

    assert bench_tools == ['summary']
    assert ''.join(streamed) == 'Checking. Verdict: rate test failed at 5.02 Hz.'
    assert result.rounds == 2 and result.stop_reason == 'end_turn'
    assert result.usage['cache_read_input_tokens'] == 900

    first, second = api.bodies(*MESSAGES)
    assert first['model'] == 'claude-sonnet-5-6' and first['stream'] is True
    assert first['system'][0]['cache_control'] == {'type': 'ephemeral'}
    assert {t['name'] for t in first['tools']} == {'get_last_run_summary', 'get_test_result', 'get_live_sensor_rate'}
    tool_result = second['messages'][-1]['content'][0]
    assert tool_result['type'] == 'tool_result' and tool_result['tool_use_id'] == 'toolu_1'
    assert json.loads(tool_result['content']) == SUMMARY
    assert tool_result['is_error'] is False


def test_the_cached_system_prompt_is_the_same_every_turn(bench_tools):
    api = FakeAPI({MESSAGES: [
        ok_stream(stream_body([('tool_use', 'toolu_1', 'get_live_sensor_rate', {'window_seconds': 60})], 'tool_use')),
        ok_stream(stream_body([('text', 'Fine.')], 'end_turn')),
    ]})
    triage.triage(api.client(), 'Is the node healthy?', on_text=lambda t: None)
    first, second = api.bodies(*MESSAGES)
    assert first['system'] == second['system']
    assert first['tools'] == second['tools']
    assert bench_tools == ['live:60']


def test_a_tool_error_goes_back_to_claude_as_an_error_result(bench_tools):
    api = FakeAPI({MESSAGES: [
        ok_stream(stream_body([('tool_use', 'toolu_9', 'get_test_result', {'test_name': 'nope'})], 'tool_use')),
        ok_stream(stream_body([('text', 'No such test.')], 'end_turn')),
    ]})
    triage.triage(api.client(), 'How did test nope do?', on_text=lambda t: None)
    tool_result = api.bodies(*MESSAGES)[1]['messages'][-1]['content'][0]
    assert tool_result['is_error'] is True
    assert 'No result for a test' in tool_result['content']


def test_deep_uses_the_larger_model(bench_tools):
    api = FakeAPI({MESSAGES: [ok_stream(stream_body([('text', 'ok')], 'end_turn', model='claude-opus-5-6'))]})
    result = triage.triage(api.client(), 'q', deep=True, on_text=lambda t: None)
    assert api.bodies(*MESSAGES)[0]['model'] == 'claude-opus-5-6'
    assert result.model == 'claude-opus-5-6'


def test_an_answer_cut_at_max_tokens_is_flagged(bench_tools):
    api = FakeAPI({MESSAGES: [ok_stream(stream_body([('text', 'Verdict: the')], 'max_tokens'))]})
    streamed = []
    result = triage.triage(api.client(), 'q', on_text=streamed.append)
    assert result.stop_reason == 'max_tokens'
    assert 'cut at max_tokens' in streamed[-1]


def test_the_loop_stops_after_too_many_tool_rounds(bench_tools):
    loop = ok_stream(stream_body([('tool_use', 'toolu_x', 'get_last_run_summary', {})], 'tool_use'))
    api = FakeAPI({MESSAGES: [loop]})
    with pytest.raises(AnalystError, match='rounds'):
        triage.triage(api.client(), 'q', on_text=lambda t: None)
    assert len(api.bodies(*MESSAGES)) == triage.MAX_TOOL_ROUNDS


def test_long_tool_results_are_cut(monkeypatch):
    async def huge():
        return {'blob': 'x' * 10000}
    monkeypatch.setattr(triage.bench, 'get_last_run_summary', huge)
    text, is_error = triage.run_tool('get_last_run_summary', {})
    assert not is_error and len(text) < triage.MAX_TOOL_RESULT_CHARS + 50
    assert text.endswith('[cut to keep the context small]')


# --------------------------------------------------------------- errors and rate limits

def test_a_rate_limit_is_retried_and_then_succeeds(bench_tools):
    api = FakeAPI({MESSAGES: [
        error(429, 'rate_limit_error', 'slow down', {'retry-after': '0'}),
        error(529, 'overloaded_error', 'busy'),
        ok_stream(stream_body([('text', 'ok')], 'end_turn')),
    ]})
    result = triage.triage(api.client(), 'q', on_text=lambda t: None)
    assert result.answer == 'ok'
    assert len(api.bodies(*MESSAGES)) == 3


def test_a_lasting_rate_limit_becomes_advice(bench_tools):
    api = FakeAPI({MESSAGES: [error(429, 'rate_limit_error', 'slow down', {'retry-after': '20'})]})
    with pytest.raises(anthropic.RateLimitError) as caught:
        triage.triage(api.client(), 'q', on_text=lambda t: None)
    assert 'Try again in 20 s' in explain(caught.value)
    assert len(api.bodies(*MESSAGES)) == 1 + 4   # first try + MAX_RETRIES


def test_a_bad_key_is_not_retried(bench_tools):
    api = FakeAPI({MESSAGES: [error(401, 'authentication_error', 'invalid x-api-key')]})
    with pytest.raises(anthropic.AuthenticationError) as caught:
        triage.triage(api.client(), 'q', on_text=lambda t: None)
    assert 'ANTHROPIC_API_KEY' in explain(caught.value)
    assert len(api.bodies(*MESSAGES)) == 1


def test_the_cli_prints_advice_instead_of_a_traceback(monkeypatch, capsys, bench_tools):
    api = FakeAPI({MESSAGES: [error(401, 'authentication_error', 'invalid x-api-key')]})
    monkeypatch.setattr('analyst.__main__.build_client', api.client)
    assert main(['ask', 'q']) == 1
    assert 'API key was rejected' in capsys.readouterr().err


# --------------------------------------------------------------- batches

REPORT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" tests="3" failures="2" errors="0" skipped="0" time="12">
<testcase name="test_frame_id" time="3"/>
<testcase name="test_latency_p95" time="3"><failure message="AssertionError: p95 latency 23.4 ms">trace</failure></testcase>
<testcase name="test_publishes_messages" time="3"><failure message="AssertionError: no messages on /range">trace</failure></testcase>
</testsuite></testsuites>"""


def results_jsonl():
    lines = [
        {'custom_id': 'run-7--test_publishes_messages', 'result': {'type': 'errored', 'error': {
            'type': 'error', 'error': {'type': 'overloaded_error', 'message': 'busy'}}}},
        {'custom_id': 'run-7--test_latency_p95', 'result': {'type': 'succeeded', 'message': message(
            '{"label": "flaky_timing", "reason": "23 ms is just over the 20 ms limit."}')}},
    ]
    return '\n'.join(json.dumps(line) for line in lines)


def test_a_batch_labels_every_failure_with_haiku(tmp_path):
    report = tmp_path / 'run-7.xml'
    report.write_text(REPORT)
    import httpx2
    api = FakeAPI({
        ('POST', '/v1/messages/batches'): [ok_json(batch())],
        ('GET', '/v1/messages/batches/msgbatch_1'): [ok_json(batch()), ok_json(batch(status='ended', processing=0, succeeded=1))],
        ('GET', '/v1/messages/batches/msgbatch_1/results'): [httpx2.Response(
            200, text=results_jsonl(), headers={'content-type': 'application/binary'})],
    })
    client = api.client()
    created = classify.submit(client, [report])
    statuses = []
    classify.wait(client, created.id, on_status=statuses.append, sleep=lambda s: None)
    labelled, counts = classify.collect(client, created.id)

    sent = api.bodies('POST', '/v1/messages/batches')[0]['requests']
    assert [r['custom_id'] for r in sent] == ['run-7--test_latency_p95', 'run-7--test_publishes_messages']
    assert {r['params']['model'] for r in sent} == {'claude-haiku-5-5'}
    assert len(statuses) == 1
    assert labelled['run-7--test_latency_p95'] == ('flaky_timing', '23 ms is just over the 20 ms limit.')
    assert labelled['run-7--test_publishes_messages'] == ('api_error', 'overloaded_error')
    assert counts == {'flaky_timing': 1, 'api_error': 1}


def test_reports_without_failures_are_not_sent(tmp_path):
    report = tmp_path / 'green.xml'
    report.write_text('<testsuite name="p" tests="1"><testcase name="t" time="1"/></testsuite>')
    api = FakeAPI({})
    with pytest.raises(AnalystError, match='nothing to classify'):
        classify.submit(api.client(), [report])
    assert api.requests == []


def test_an_answer_that_is_not_json_is_marked_unparsed():
    class Block:
        type, text = 'text', 'I think it is flaky.'

    class Msg:
        content = [Block()]
    assert classify._parse_label(Msg())[0] == 'unparsed'


def test_tokens_reports_whether_the_prompt_can_be_cached(monkeypatch, capsys):
    api = FakeAPI({('POST', '/v1/messages/count_tokens'): [ok_json({'input_tokens': 1140})]})
    monkeypatch.setattr('analyst.__main__.build_client', api.client)
    assert main(['tokens']) == 0
    assert '1140 tokens; cacheable: yes' in capsys.readouterr().out
    body = api.bodies('POST', '/v1/messages/count_tokens')[0]
    assert body['system'][0]['cache_control'] == {'type': 'ephemeral'}


def test_the_real_system_prompt_is_long_enough_to_cache():
    text = triage.system_prompt()[0]['text']
    assert len(text) / 4 > 512   # about 4 characters per token


# --------------------------------------------------------------- structured outputs and the golden set

from analyst import evaluate  # noqa: E402


def test_batch_requests_ask_for_structured_output(tmp_path):
    report = tmp_path / 'run-7.xml'
    report.write_text(REPORT)
    params = classify.build_requests(classify.failures_from_reports([report]))[0]['params']
    fmt = params['output_config']['format']
    assert fmt['type'] == 'json_schema'
    assert fmt['schema']['properties']['label']['enum'] == list(classify.LABELS)
    assert fmt['schema']['additionalProperties'] is False


def test_classify_one_returns_a_validated_label():
    api = FakeAPI({MESSAGES: [ok_json(message('{"label": "environment", "reason": "Docker is not running."}'))]})
    label = classify.classify_one(api.client(), 'test_frame_id', 'Cannot connect to the Docker daemon')
    assert label.label == 'environment'
    body = api.bodies(*MESSAGES)[0]
    assert body['model'] == 'claude-haiku-5-5'
    assert body['output_config']['format']['type'] == 'json_schema'


def test_golden_set_is_balanced_and_valid():
    cases = evaluate.load_golden()
    counts = Counter(c['label'] for c in cases)
    assert set(counts) == set(classify.LABELS)
    assert min(counts.values()) >= 4
    assert len({c['id'] for c in cases}) == len(cases)


def test_scoring_counts_precision_recall_and_misses():
    cases = [{'id': 'a', 'label': 'product_bug'}, {'id': 'b', 'label': 'flaky_timing'},
             {'id': 'c', 'label': 'flaky_timing'}, {'id': 'd', 'label': 'test_bug'}]
    predictions = {'a': ('product_bug', ''), 'b': ('flaky_timing', ''),
                   'c': ('product_bug', '9.1 Hz looks like a real drop'), 'd': ('test_bug', '')}
    report = evaluate.score(cases, predictions)
    assert report.accuracy == 0.75
    assert report.per_label['product_bug'] == {'precision': 0.5, 'recall': 1.0, 'support': 1}
    assert report.per_label['flaky_timing']['recall'] == 0.5
    assert report.confusion[('flaky_timing', 'product_bug')] == 1
    assert report.misses == [('c', 'flaky_timing', 'product_bug', '9.1 Hz looks like a real drop')]
    assert 'Accuracy: 3/4 = 75%' in report.render()


def _answers_from_golden(wrong=0):
    """Fake API answers: the golden label for every case, except the first `wrong` ones."""
    responses = []
    for i, case in enumerate(evaluate.load_golden()):
        label = 'test_bug' if i < wrong and case['label'] != 'test_bug' else case['label']
        responses.append(ok_json(message(json.dumps({'label': label, 'reason': 'r'}))))
    return responses


def test_eval_command_passes_on_a_perfect_run(monkeypatch, capsys):
    api = FakeAPI({MESSAGES: _answers_from_golden()})
    monkeypatch.setattr('analyst.__main__.build_client', api.client)
    assert main(['eval']) == 0
    assert 'Accuracy: 18/18 = 100%' in capsys.readouterr().out
    assert len(api.bodies(*MESSAGES)) == 18


def test_eval_command_fails_below_the_threshold(monkeypatch, capsys):
    api = FakeAPI({MESSAGES: _answers_from_golden(wrong=5)})
    monkeypatch.setattr('analyst.__main__.build_client', api.client)
    assert main(['eval', '--min-accuracy', '0.8']) == 1
    captured = capsys.readouterr()
    assert 'Accuracy: 13/18 = 72%' in captured.out
    assert 'below the required 80%' in captured.err


# --------------------------------------------------------------- limits of the real API

def test_batch_ids_fit_the_api_for_parametrized_and_long_names():
    names = ['test_rate_tolerance_edges[10.0-True]', 'test_rate_tolerance_edges[10-0-True]',
             'test_' + 'x' * 80 + '_a', 'test_' + 'x' * 80 + '_b', 'test_frame_id']
    ids = [classify.make_custom_id('run-7', name) for name in names]
    assert all(re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', i) for i in ids)
    assert len(set(ids)) == len(ids)
    assert ids[-1] == 'run-7--test_frame_id'


def test_the_classifier_leaves_room_for_thinking():
    api = FakeAPI({MESSAGES: [ok_json(message('{"label": "test_bug", "reason": "r"}'))]})
    classify.classify_one(api.client(), 't', 'd')
    one = api.bodies(*MESSAGES)[0]
    batched = classify.build_requests([('id', 't', 'd')])[0]['params']
    for params in (one, batched):
        assert params['max_tokens'] >= 1024
        assert params['output_config']['effort'] == 'low'
        assert params['output_config']['format']['type'] == 'json_schema'


@pytest.mark.parametrize('content', [[], [{'type': 'text', 'text': '{"label": "test_b'}]])
def test_a_cut_off_answer_counts_as_a_miss_in_the_eval(content):
    cut = {**message(''), 'content': content, 'stop_reason': 'max_tokens'}
    api = FakeAPI({MESSAGES: [ok_json(cut)]})
    case = {'id': 'g', 'test': 't', 'failure': 'f', 'label': 'test_bug'}
    report = evaluate.run_eval(api.client(), [case])
    assert report.accuracy == 0
    assert report.misses[0][2] == 'unparsed'


def test_missing_credentials_are_one_line_of_advice(monkeypatch, capsys, tmp_path):
    for name in ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_PROFILE'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    assert main(['eval']) == 1
    assert 'No API credentials' in capsys.readouterr().err
