"""ARGUS SLAM adapters (M2-VIN01 #99; shared with M2-SLM01 #91).

``argus_slam.common`` is estimator-neutral: record building, the run-folder log, the ROS
transport, capture-pose reconstruction, startup alignment and primary-history admission. It
uses only the standard library, so the same code runs in the system Python beside rclpy and
in the uv workspace where ``argus_contracts`` validates its output.

Estimator-specific translation lives in its own subpackage (``argus_slam.vins_fusion``; #91
adds ORB-SLAM3 beside it). Spatial Memory consumes only the normalized records and never
branches on an estimator's name (docs/slam-interface.md).
"""
