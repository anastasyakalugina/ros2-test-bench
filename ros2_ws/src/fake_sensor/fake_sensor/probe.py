"""A subscriber node that records every message it gets, for tests."""

import time

from rclpy.node import Node
from sensor_msgs.msg import Range


class TopicProbe(Node):

    def __init__(self, topic='range'):
        super().__init__('topic_probe')
        # (receive time in s, header stamp in s, message)
        self.samples = []
        self.create_subscription(Range, topic, self._on_msg, 10)

    def _on_msg(self, msg):
        received = self.get_clock().now().nanoseconds / 1e9
        stamp = msg.header.stamp.sec + msg.header.stamp.nanosec / 1e9
        self.samples.append((received, stamp, msg))


def spin_for(executor, seconds):
    """Spin the executor for a fixed wall-clock time."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        executor.spin_once(timeout_sec=0.005)
