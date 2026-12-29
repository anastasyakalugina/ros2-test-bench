import time

import httpx
import pytest

from mcp_server import server as bench
from mcp_server.prometheus import Prometheus


@pytest.fixture
def anyio_backend():
    return 'asyncio'


def vector(*series):
    """Prometheus vector result from (labels, value) pairs."""
    return {'status': 'success',
            'data': {'resultType': 'vector',
                     'result': [{'metric': labels, 'value': [time.time(), str(value)]} for labels, value in series]}}


class FakePrometheus:
    """Answers instant queries from a dict; records every query it got."""

    def __init__(self, answers):
        self.answers = answers
        self.queries = []

    def handler(self, request):
        query = request.url.params['query']
        self.queries.append(query)
        if query in self.answers:
            return httpx.Response(200, json=self.answers[query])
        return httpx.Response(200, json=vector())


def green_run(finished=None, failed=()):
    tests = ['test_publishes_messages', 'test_rate_within_tolerance', 'test_latency_p95',
             'test_rate_check_catches_degraded_sensor']
    return {
        'ros2_test_passed': vector(*(({'test': t}, 0 if t in failed else 1) for t in tests)),
        'ros2_test_duration_seconds': vector(*(({'test': t}, 3.5) for t in tests)),
        'ros2_test_measurement': vector(({'test': 'test_rate_within_tolerance', 'metric': 'rate_hz'}, 9.98),
                                        ({'test': 'test_latency_p95', 'metric': 'latency_p95_ms'}, 1.2),
                                        ({'test': 'test_rate_check_catches_degraded_sensor',
                                          'metric': 'degraded_rate_hz'}, 5.1)),
        'ros2_test_last_run_timestamp_seconds': vector(({}, finished or time.time() - 120)),
    }


@pytest.fixture
def fake_prometheus(monkeypatch):
    """Point the server at a fake Prometheus; set .answers in the test."""
    fake = FakePrometheus({})
    monkeypatch.setattr(bench, 'prometheus',
                        Prometheus('http://prometheus.test', transport=httpx.MockTransport(fake.handler)))
    return fake
