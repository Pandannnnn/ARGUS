"""Bridge the Gazebo clock and run the ARGUS executor for one UAV on simulation time.

The executor token comes from ``ARGUS_EXECUTOR_KEY`` in the environment, never a parameter.
"""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue

ARGUMENTS = {
    "bridge_config": ("", "ros_gz_bridge YAML bridging the Gazebo /clock"),
    "with_clock_bridge": ("true", "start the /clock bridge (false if another one runs)"),
    "px4_namespace": ("/uav_1", "PX4 uXRCE-DDS namespace (PX4_UXRCE_DDS_NS)"),
    "uav_id": ("uav-1", "the registered UAV this executor flies"),
    "api_url": ("http://127.0.0.1:8000", "ARGUS backend base URL"),
    "journal_path": (
        "data/executor/executor-journal.sqlite",
        "local SQLite journal (keep it across restarts; data/ is git-ignored)",
    ),
    "run_dir": ("data/executor", "directory for executor-trace.jsonl (data/ is git-ignored)"),
    "max_speed_m_s": ("5.0", "this vehicle's hard speed limit"),
    "max_altitude_m": ("30.0", "this vehicle's hard altitude limit"),
    "min_battery_pct": ("50.0", "minimum battery to start"),
    "origin_tolerance_m": ("3.0", "maximum distance from the launch origin to start"),
    "link_timeout_s": ("10.0", "ground link counts as lost after this long without contact"),
}


def generate_launch_description() -> LaunchDescription:
    config = {name: LaunchConfiguration(name) for name in ARGUMENTS}
    numbers = (
        "max_speed_m_s",
        "max_altitude_m",
        "min_battery_pct",
        "origin_tolerance_m",
        "link_timeout_s",
    )
    clock_bridge = Node(
        package="ros_gz_bridge",
        executable="parameter_bridge",
        name="gz_clock_bridge",
        parameters=[{"config_file": config["bridge_config"]}],
        condition=IfCondition(config["with_clock_bridge"]),
        output="screen",
    )
    executor = Node(
        package="argus_executor",
        executable="executor",
        name="argus_executor",
        parameters=[
            {"use_sim_time": True}
            | {
                name: config[name]
                for name in ("px4_namespace", "uav_id", "api_url", "journal_path", "run_dir")
            }
            # Typed, so a whole number such as max_speed_m_s:=5 is not rejected as an INTEGER.
            | {name: ParameterValue(config[name], value_type=float) for name in numbers}
        ],
        output="screen",
    )
    return LaunchDescription(
        [
            *(
                DeclareLaunchArgument(name, default_value=default, description=text)
                for name, (default, text) in ARGUMENTS.items()
            ),
            clock_bridge,
            executor,
        ]
    )
