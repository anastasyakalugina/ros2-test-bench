"""Shared fixtures and Prometheus export of test results.

Set PUSHGATEWAY_URL (for example pushgateway:9091) and every run pushes:
  ros2_test_passed{test}                 1 if the test passed, 0 if not
  ros2_test_duration_seconds{test}       how long the test took
  ros2_test_measurement{test,metric}     values the tests measured
  ros2_test_last_run_timestamp_seconds   when the run finished
"""

import os

import pytest
import rclpy
from rclpy.executors import SingleThreadedExecutor
from rclpy.parameter import Parameter

from fake_sensor.probe import TopicProbe, spin_for
from fake_sensor.sensor_node import FakeSensor

WARMUP_S = 0.5
WINDOW_S = 3.0

_RESULTS = {}       # test name -> (passed, duration)
_MEASUREMENTS = {}  # (test name, metric) -> value


@pytest.fixture(scope='session', autouse=True)
def ros_context():
    rclpy.init()
    yield
    rclpy.shutdown()


@pytest.fixture
def run_sensor():
    """Start the sensor and a probe in one executor; return what the probe got."""
    started = []

    def _run(rate_hz=10.0, drop_rate=0.0, window_s=WINDOW_S):
        sensor = FakeSensor(parameter_overrides=[
            Parameter('rate_hz', value=float(rate_hz)),
            Parameter('drop_rate', value=float(drop_rate)),
        ])
        probe = TopicProbe()
        executor = SingleThreadedExecutor()
        executor.add_node(sensor)
        executor.add_node(probe)
        started.append((executor, sensor, probe))

        spin_for(executor, WARMUP_S)
        probe.samples.clear()
        spin_for(executor, window_s)
        return list(probe.samples)

    yield _run

    for executor, sensor, probe in started:
        executor.shutdown()
        sensor.destroy_node()
        probe.destroy_node()


@pytest.fixture
def record_metric(request):
    """Save a measured value; it is pushed to Prometheus after the run."""
    def _record(metric, value):
        _MEASUREMENTS[(request.node.name, metric)] = float(value)
    return _record


def pytest_runtest_logreport(report):
    name = report.nodeid.split('::')[-1]
    if report.when == 'call' or (report.when == 'setup' and report.failed):
        _RESULTS[name] = (report.passed, report.duration)


def pytest_sessionfinish(session, exitstatus):
    url = os.environ.get('PUSHGATEWAY_URL')
    if not url:
        return

    from prometheus_client import CollectorRegistry, Gauge, push_to_gateway

    registry = CollectorRegistry()
    passed = Gauge('ros2_test_passed', '1 if the test passed in the last run',
                   ['test'], registry=registry)
    duration = Gauge('ros2_test_duration_seconds', 'Test duration in the last run',
                     ['test'], registry=registry)
    measurement = Gauge('ros2_test_measurement', 'Values measured by the tests',
                        ['test', 'metric'], registry=registry)
    last_run = Gauge('ros2_test_last_run_timestamp_seconds', 'When the last run finished',
                     registry=registry)

    for name, (ok, seconds) in _RESULTS.items():
        passed.labels(test=name).set(1 if ok else 0)
        duration.labels(test=name).set(seconds)
    for (name, metric), value in _MEASUREMENTS.items():
        measurement.labels(test=name, metric=metric).set(value)
    last_run.set_to_current_time()

    try:
        push_to_gateway(url, job='ros2_tests', registry=registry)
        print(f'\npushed {len(_RESULTS)} test results to {url}')
    except Exception as error:  # the run itself should not fail because of monitoring
        print(f'\ncould not push metrics to {url}: {error}')
