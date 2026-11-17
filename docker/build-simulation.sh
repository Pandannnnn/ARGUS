#!/usr/bin/env bash
# Runs only at image build. Source pins come from the same native manifest.
set -euo pipefail
JOBS="${1:-2}"
apt-get update
apt-get install -y --no-install-recommends git curl ca-certificates python3-pip python3-venv sudo \
  cmake build-essential python3-colcon-common-extensions
# Keep upstream build dependencies away from apt-owned ROS Python packages.
python3 -m venv /opt/px4-python
source /opt/px4-python/bin/activate
RUNS_IN_DOCKER=true bash "$ARGUS_DEPS/PX4-Autopilot/Tools/setup/ubuntu.sh" --no-nuttx --no-sim-tools
curl -fsSL https://packages.osrfoundation.org/gazebo.gpg -o /usr/share/keyrings/gazebo.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/gazebo.gpg] https://packages.osrfoundation.org/gazebo/ubuntu-stable noble main" > /etc/apt/sources.list.d/gazebo.list
apt-get update
# Refuse a newer Gazebo engine instead of silently moving the verified native pin.
GZ_VERSION="$(apt-cache madison libgz-sim8 | awk '$3 ~ /^8\.15\.0-/ {print $3; exit}')"
test -n "$GZ_VERSION" || { echo 'Pinned Gazebo 8.15.0 is unavailable in this architecture repository.' >&2; exit 1; }
apt-get install -y --no-install-recommends gz-harmonic \
  "libgz-sim8=$GZ_VERSION" "libgz-sim8-dev=$GZ_VERSION" \
  "libgz-sim8-plugins=$GZ_VERSION" "gz-sim8-cli=$GZ_VERSION" \
  ros-jazzy-ros-gz ros-jazzy-rosbag2-storage-mcap \
  libunwind-dev cppzmq-dev libeigen3-dev protobuf-compiler \
  libgstreamer-plugins-base1.0-dev libopencv-dev pkg-config \
  xvfb x11vnc novnc websockify openbox libgl1-mesa-dri mesa-utils x11-utils
export GZ_DISTRO=harmonic
make -C "$ARGUS_DEPS/PX4-Autopilot" -j"$JOBS" px4_sitl_default
python3 -m pip freeze > /opt/argus-deps/python-packages.txt
dpkg-query -W > /opt/argus-deps/packages.txt
rm -rf /var/lib/apt/lists/*
