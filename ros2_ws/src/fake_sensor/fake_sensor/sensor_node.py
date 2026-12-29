"""A fake range sensor for ROS 2.

Publishes sensor_msgs/Range on the `range` topic at `rate_hz`.
`drop_rate` (0..1) skips that share of messages on purpose, so the tests
can prove they notice a degraded sensor.
The node also exposes Prometheus metrics on METRICS_PORT (default 8000).
"""

import math
import os
import random
import time

import rclpy
from prometheus_client import Counter, Gauge, start_http_server
from rclpy.node import Node
from sensor_msgs.msg import Range

MESSAGES = Counter(
    'sensor_messages_published_total',
    'Range messages published by the fake sensor')
DROPPED = Counter(
    'sensor_messages_dropped_total',
    'Messages skipped on purpose because of drop_rate')
CONFIGURED_RATE = Gauge(
    'sensor_configured_rate_hz',
    'Publish rate the node is configured for')

FRAME_ID = 'range_sensor'


class FakeSensor(Node):

    def __init__(self, **kwargs):
        super().__init__('fake_sensor', **kwargs)
        self.declare_parameter('rate_hz', 10.0)
        self.declare_parameter('drop_rate', 0.0)
        self.declare_parameter('min_range', 0.02)
        self.declare_parameter('max_range', 4.0)

        self.rate_hz = float(self.get_parameter('rate_hz').value)
        self.drop_rate = float(self.get_parameter('drop_rate').value)
        self.min_range = float(self.get_parameter('min_range').value)
        self.max_range = float(self.get_parameter('max_range').value)

        self._rng = random.Random(42)
        self._t0 = time.monotonic()
        self.publisher = self.create_publisher(Range, 'range', 10)
        self.timer = self.create_timer(1.0 / self.rate_hz, self._tick)
        CONFIGURED_RATE.set(self.rate_hz)
        self.get_logger().info(
            f'publishing /range at {self.rate_hz} Hz, drop_rate={self.drop_rate}')

    def _tick(self):
        if self.drop_rate > 0 and self._rng.random() < self.drop_rate:
            DROPPED.inc()
            return

        msg = Range()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = FRAME_ID
        msg.radiation_type = Range.ULTRASOUND
        msg.field_of_view = 0.26
        msg.min_range = self.min_range
        msg.max_range = self.max_range

        t = time.monotonic() - self._t0
        value = 1.0 + 0.5 * math.sin(t) + self._rng.gauss(0.0, 0.02)
        msg.range = float(min(max(value, self.min_range), self.max_range))

        self.publisher.publish(msg)
        MESSAGES.inc()


def main(args=None):
    rclpy.init(args=args)
    node = FakeSensor()
    start_http_server(int(os.environ.get('METRICS_PORT', '8000')))
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
