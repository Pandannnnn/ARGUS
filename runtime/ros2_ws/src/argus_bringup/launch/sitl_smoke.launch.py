"""Bridge the Gazebo clock and run the M1-SIM01 developer smoke route on simulation time."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, EmitEvent, RegisterEventHandler
from launch.event_handlers import OnProcessExit
from launch.events import Shutdown
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description() -> LaunchDescription:
    required = {
        "route_file": "mission_enu smoke route YAML",
        "bridge_config": "ros_gz_bridge YAML bridging the Gazebo /clock",
        "run_dir": "directory for telemetry.jsonl, events.jsonl and summary.json",
    }
    clock_bridge = Node(
        package="ros_gz_bridge",
        executable="parameter_bridge",
        name="gz_clock_bridge",
        parameters=[{"config_file": LaunchConfiguration("bridge_config")}],
        output="screen",
    )
    smoke_route = Node(
        package="argus_bringup",
        executable="sitl_smoke_route",
        name="sitl_smoke_route",
        parameters=[
            {
                "use_sim_time": True,
                "route_file": LaunchConfiguration("route_file"),
                "run_dir": LaunchConfiguration("run_dir"),
                "px4_namespace": LaunchConfiguration("px4_namespace"),
            }
        ],
        output="screen",
    )
    return LaunchDescription(
        [
            *(DeclareLaunchArgument(name, description=text) for name, text in required.items()),
            DeclareLaunchArgument(
                "px4_namespace",
                default_value="/uav_1",
                description="PX4 uXRCE-DDS namespace (PX4_UXRCE_DDS_NS)",
            ),
            clock_bridge,
            smoke_route,
            RegisterEventHandler(
                OnProcessExit(target_action=smoke_route, on_exit=[EmitEvent(event=Shutdown())])
            ),
        ]
    )
