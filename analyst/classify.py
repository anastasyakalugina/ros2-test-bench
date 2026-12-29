"""Label every failure in a pile of old JUnit reports, cheaply, with the Message Batches API.

Each failed test becomes one request to Haiku 5.5. A batch costs half the
normal price and usually finishes within an hour, which is fine for history
that nobody is waiting on.
"""

import hashlib
import re
import time
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from analyst.client import AnalystError
from analyst.models import model_for

# Haiku 5.5 thinks before it answers and thinking counts toward max_tokens, so a cap
# sized for the label alone would cut the JSON off. Low effort keeps the thinking short.
MAX_TOKENS = 2048
EFFORT = 'low'

LABELS = ('product_bug', 'flaky_timing', 'environment', 'test_bug')


class FailureLabel(BaseModel):
    """The only shape the classifier may answer in (structured outputs)."""

    model_config = ConfigDict(extra='forbid')
    label: Literal['product_bug', 'flaky_timing', 'environment', 'test_bug']
    reason: str


# The same schema as plain JSON, for batch requests (no Pydantic helper there)
LABEL_SCHEMA = {
    'type': 'object',
    'properties': {
        'label': {'type': 'string', 'enum': list(LABELS)},
        'reason': {'type': 'string'},
    },
    'required': ['label', 'reason'],
    'additionalProperties': False,
}

INSTRUCTIONS = (
    'You label failures of a ROS 2 sensor test suite. Give one label and one short sentence of reason. '
    'Limits: rate 10 Hz +/- 10 %, p95 latency under 20 ms, values within min_range and max_range. '
    'product_bug: the sensor really misbehaves. flaky_timing: a timing limit missed by a little, '
    'typical of a loaded machine. environment: Docker, DDS discovery, network or setup. '
    'test_bug: the test itself is wrong.')


def make_custom_id(report, test):
    """An id the Batches API accepts: letters, digits, - and _, at most 64 characters.

    Parametrized tests have brackets and dots in their names. When a name has to be
    changed or cut, a short hash keeps two similar tests apart.
    """
    full = f'{report}--{test}'
    safe = re.sub(r'[^a-zA-Z0-9_-]', '_', full)
    if safe == full and len(full) <= 64:
        return full
    return f'{safe[:55]}-{hashlib.sha256(full.encode()).hexdigest()[:8]}'


def failures_from_reports(paths):
    """Yield (custom_id, test name, failure message) for every failed test case."""
    for path in map(Path, paths):
        root = ET.parse(path).getroot()
        suites = [root] if root.tag == 'testsuite' else root.findall('testsuite')
        for suite in suites:
            for case in suite.findall('testcase'):
                problem = case.find('failure')
                if problem is None:
                    problem = case.find('error')
                if problem is None:
                    continue
                name = case.get('name')
                custom_id = make_custom_id(path.stem, name)
                detail = (problem.get('message') or '') + '\n' + (problem.text or '')[:1500]
                yield custom_id, name, detail.strip()


def build_requests(failures):
    model = model_for('classify')
    return [{
        'custom_id': custom_id,
        'params': {
            'model': model,
            'max_tokens': MAX_TOKENS,
            'system': INSTRUCTIONS,
            'messages': [{'role': 'user', 'content': prompt_for(name, detail)}],
            'output_config': {'effort': EFFORT, 'format': {'type': 'json_schema', 'schema': LABEL_SCHEMA}},
        },
    } for custom_id, name, detail in failures]


def prompt_for(name, detail):
    return f'Test: {name}\nFailure:\n{detail}'


def classify_one(client, name, detail):
    """Label one failure right away (no batch), validated against FailureLabel.

    Returns None if there is no complete answer: it was cut off or refused.
    """
    try:
        response = client.messages.parse(model=model_for('classify'), max_tokens=MAX_TOKENS, system=INSTRUCTIONS,
                                         messages=[{'role': 'user', 'content': prompt_for(name, detail)}],
                                         output_config={'effort': EFFORT}, output_format=FailureLabel)
    except ValidationError:
        return None
    return response.parsed_output if response.stop_reason == 'end_turn' else None


def submit(client, paths):
    requests = build_requests(failures_from_reports(paths))
    if not requests:
        raise AnalystError('No failed tests in these reports: nothing to classify.')
    if len({r['custom_id'] for r in requests}) != len(requests):
        raise AnalystError('Two failures got the same id; rename the report files so their names differ.')
    return client.messages.batches.create(requests=requests)


def wait(client, batch_id, poll_s=30, timeout_s=24 * 3600, on_status=print, sleep=time.sleep):
    waited = 0
    while True:
        batch = client.messages.batches.retrieve(batch_id)
        if batch.processing_status == 'ended':
            return batch
        counts = batch.request_counts
        on_status(f'{batch_id}: {counts.processing} processing, {counts.succeeded} done')
        if waited >= timeout_s:
            raise AnalystError(f'Batch {batch_id} is still running; fetch it later with --batch-id {batch_id}.')
        sleep(poll_s)
        waited += poll_s


def _parse_label(message):
    """Structured outputs guarantee the schema, but a cut-off answer can still be incomplete."""
    text = ''.join(block.text for block in message.content if block.type == 'text').strip()
    try:
        label = FailureLabel.model_validate_json(text)
    except ValueError:
        return 'unparsed', text[:200]
    return label.label, label.reason


def collect(client, batch_id):
    """Return ({custom_id: (label, reason)}, Counter of labels). Results arrive in any order."""
    labelled = {}
    for item in client.messages.batches.results(batch_id):
        outcome = item.result
        if outcome.type == 'succeeded':
            labelled[item.custom_id] = _parse_label(outcome.message)
        elif outcome.type == 'errored':
            labelled[item.custom_id] = ('api_error', outcome.error.error.type)
        else:
            labelled[item.custom_id] = (outcome.type, '')
    return labelled, Counter(label for label, _ in labelled.values())
