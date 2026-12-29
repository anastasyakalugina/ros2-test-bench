from setuptools import setup

package_name = 'fake_sensor'

setup(
    name=package_name,
    version='0.1.0',
    packages=[package_name],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='Anastasiia Kaluhina',
    maintainer_email='28157973+anastasyakalugina@users.noreply.github.com',
    description='Fake ROS 2 range sensor with pytest checks and Prometheus metrics',
    license='MIT',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'sensor_node = fake_sensor.sensor_node:main',
        ],
    },
)
