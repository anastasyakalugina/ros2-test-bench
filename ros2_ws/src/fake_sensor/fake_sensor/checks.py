"""Pure functions the tests use to judge a topic. No ROS needed."""

import math


def measured_rate_hz(times_s):
    """Average rate of messages received at the given times, in Hz."""
    if len(times_s) < 2:
        return 0.0
    span = times_s[-1] - times_s[0]
    if span <= 0:
        return 0.0
    return (len(times_s) - 1) / span


def rate_ok(measured, expected, tolerance=0.1):
    """True when the measured rate is within +/- tolerance of the expected one."""
    return abs(measured - expected) <= expected * tolerance


def percentile(values, p):
    """Nearest-rank percentile, p in 0..100."""
    if not values:
        raise ValueError('no values')
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[rank - 1]
