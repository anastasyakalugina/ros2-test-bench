# Test bench reference

## Limits

| Check | Limit | Source |
| --- | --- | --- |
| Publish rate | 10 Hz +/- 10 % (9 to 11 Hz) | `EXPECTED_RATE_HZ`, `RATE_TOLERANCE` in `test_sensor_topic.py` |
| p95 latency, header stamp to receipt | under 20 ms | `LATENCY_P95_LIMIT_MS` |
| Value range | `min_range` <= range <= `max_range` | sensor parameters |
| Degraded sensor (drop_rate 0.5) | must fail the rate check, so about 5 Hz | `test_rate_check_catches_degraded_sensor` |

## Tests and usual causes of failure

| Test | Fails when | Usual causes |
| --- | --- | --- |
| `test_publishes_messages` | no message arrives in 3 s | node crashed, wrong topic name, DDS discovery slower than the 0.5 s warm-up |
| `test_rate_within_tolerance` | rate outside 9 to 11 Hz | timer period changed, overloaded CPU in CI, messages dropped |
| `test_latency_p95` | p95 at 20 ms or more | slow executor spin, a loaded CI runner, clock differences between nodes |
| `test_values_within_sensor_limits` | a value outside the sensor limits, or no messages at all | value generator or clamping broken |
| `test_frame_id` | frame id is not `range_sensor` | renamed frame, which breaks transforms downstream |
| `test_rate_check_catches_degraded_sensor` | the degraded sensor passes the rate check, or publishes under 3 Hz | tolerance widened too far, or the expected rate taken from the sensor's own setting, so the check compares the sensor with itself |

## Reading the metrics

- `ros2_test_*` come from the Pushgateway and show the last pushed run only. The Pushgateway never forgets, so always check the age.
- `sensor_messages_published_total` is a counter: read it through `rate()`. With a 5 s scrape interval use a window of 30 s or more.
- A green run with a live rate near 5 Hz means the node is degraded now, after the run.
