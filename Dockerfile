FROM ros:jazzy-ros-base

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      python3-pytest \
      python3-prometheus-client \
      python3-colcon-common-extensions \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /ws
COPY ros2_ws/src ./src
RUN . /opt/ros/jazzy/setup.sh && colcon build --symlink-install

COPY docker/entrypoint.sh /entrypoint.sh
COPY docker/run_tests.sh /run_tests.sh
RUN chmod +x /entrypoint.sh /run_tests.sh

ENTRYPOINT ["/entrypoint.sh"]
CMD ["ros2", "run", "fake_sensor", "sensor_node"]
