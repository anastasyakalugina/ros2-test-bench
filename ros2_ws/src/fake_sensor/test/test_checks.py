"""Unit tests for the check functions themselves."""

import pytest

from fake_sensor.checks import measured_rate_hz, percentile, rate_ok


def test_rate_of_evenly_spaced_messages():
    assert measured_rate_hz([0.0, 0.1, 0.2, 0.3, 0.4]) == pytest.approx(10.0)


@pytest.mark.parametrize('times', [[], [1.0], [2.0, 2.0]])
def test_rate_is_zero_when_it_cannot_be_measured(times):
    assert measured_rate_hz(times) == 0.0


@pytest.mark.parametrize('measured, ok', [(10.0, True), (9.0, True), (11.0, True),
                                          (8.9, False), (5.0, False), (11.1, False)])
def test_rate_tolerance_edges(measured, ok):
    assert rate_ok(measured, 10.0, 0.1) is ok


def test_percentile_nearest_rank():
    values = list(range(1, 101))
    assert percentile(values, 95) == 95
    assert percentile(values, 100) == 100
    assert percentile([7], 95) == 7


def test_percentile_needs_values():
    with pytest.raises(ValueError):
        percentile([], 95)
