"""Checks of the /range topic published by the fake sensor."""

from fake_sensor.checks import measured_rate_hz, percentile, rate_ok
from fake_sensor.sensor_node import FRAME_ID

EXPECTED_RATE_HZ = 10.0
RATE_TOLERANCE = 0.1      # +/- 10 %
LATENCY_P95_LIMIT_MS = 20.0


def test_publishes_messages(run_sensor):
    samples = run_sensor()
    assert samples, 'no messages on /range'


def test_rate_within_tolerance(run_sensor, record_metric):
    samples = run_sensor(rate_hz=EXPECTED_RATE_HZ)
    rate = measured_rate_hz([received for received, _, _ in samples])
    record_metric('rate_hz', rate)
    assert rate_ok(rate, EXPECTED_RATE_HZ, RATE_TOLERANCE), (
        f'rate {rate:.2f} Hz, expected {EXPECTED_RATE_HZ} Hz +/- {RATE_TOLERANCE:.0%}')


def test_latency_p95(run_sensor, record_metric):
    samples = run_sensor()
    latencies_ms = [(received - stamp) * 1000 for received, stamp, _ in samples]
    p95 = percentile(latencies_ms, 95)
    record_metric('latency_p95_ms', p95)
    assert p95 < LATENCY_P95_LIMIT_MS, f'p95 latency {p95:.1f} ms'


def test_values_within_sensor_limits(run_sensor):
    for _, _, msg in run_sensor():
        assert msg.min_range <= msg.range <= msg.max_range, f'range {msg.range} out of limits'


def test_frame_id(run_sensor):
    frames = {msg.header.frame_id for _, _, msg in run_sensor()}
    assert frames == {FRAME_ID}


def test_rate_check_catches_degraded_sensor(run_sensor, record_metric):
    """The rate check must fail when the sensor drops half of its messages.

    This tests the test: a check that passes for a broken sensor is useless.
    """
    samples = run_sensor(rate_hz=EXPECTED_RATE_HZ, drop_rate=0.5)
    rate = measured_rate_hz([received for received, _, _ in samples])
    record_metric('degraded_rate_hz', rate)
    assert not rate_ok(rate, EXPECTED_RATE_HZ, RATE_TOLERANCE), (
        f'degraded sensor at {rate:.2f} Hz passed the rate check')
