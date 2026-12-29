#!/bin/bash
# Runs the pytest suite through colcon and keeps the JUnit report.
# Exit code is non-zero when any test fails.

# Own DDS domain: the live sensor also publishes /range on the same network,
# and without isolation the probe would count its messages too (20 Hz, not 10).
export ROS_DOMAIN_ID="${TEST_ROS_DOMAIN_ID:-42}"

cd /ws
colcon test --packages-select fake_sensor --event-handlers console_direct+ --pytest-args -v
status=0
colcon test-result --verbose || status=$?
if [ -d /results ]; then
  cp build/fake_sensor/pytest.xml /results/junit.xml 2>/dev/null || true
fi
exit $status
