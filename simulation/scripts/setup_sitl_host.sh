#!/usr/bin/env bash
# ARGUS M1-SIM01 (#8) host setup: ROS 2 Jazzy + Gazebo Harmonic + PX4 v1.17.0 toolchain.
#
# Run as your normal user in your own WSL terminal (it calls sudo itself and will prompt):
#     bash simulation/scripts/setup_sitl_host.sh
# It installs alongside the existing Gazebo Jetty and never removes it (grill Q4).
# Everything is logged to ~/argus-deps/setup-<timestamp>.log.
set -euo pipefail

if [[ $EUID -eq 0 ]]; then
  echo "Run as your normal user, not root/sudo (PX4 pip deps must go to your user site)." >&2
  exit 1
fi

DEPS="$HOME/argus-deps"
PX4="$DEPS/PX4-Autopilot"
ROS_APT_SOURCE_VERSION="1.3.0"   # pinned ros-infrastructure/ros-apt-source release
LOG="$DEPS/setup-$(date +%Y%m%dT%H%M%S).log"
exec > >(tee -a "$LOG") 2>&1

step() { printf '\n==> %s\n' "$*"; }

step "Preflight"
. /etc/os-release
[[ "$VERSION_CODENAME" == "noble" ]] || { echo "Expected Ubuntu 24.04 (noble), got $VERSION_CODENAME" >&2; exit 1; }
[[ -d "$PX4/.git" ]] || { echo "Missing $PX4 checkout (v1.17.0)" >&2; exit 1; }
git -C "$PX4" describe --tags --exact-match
free -h; df -h "$HOME" | tail -1
sudo -v

step "ROS 2 apt source $ROS_APT_SOURCE_VERSION"
sudo apt-get update -q
sudo apt-get install -y -q software-properties-common curl
sudo add-apt-repository -y universe
curl -fsSL -o /tmp/ros2-apt-source.deb \
  "https://github.com/ros-infrastructure/ros-apt-source/releases/download/${ROS_APT_SOURCE_VERSION}/ros2-apt-source_${ROS_APT_SOURCE_VERSION}.${VERSION_CODENAME}_all.deb"
sudo dpkg -i /tmp/ros2-apt-source.deb
sudo apt-get update -q

step "ROS 2 Jazzy base, dev tools, ros_gz (Harmonic) and MCAP bag storage"
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q \
  ros-jazzy-ros-base ros-dev-tools ros-jazzy-ros-gz ros-jazzy-rosbag2-storage-mcap

step "PX4 v1.17.0 toolchain (Tools/setup/ubuntu.sh --no-nuttx; installs gz-harmonic)"
bash "$PX4/Tools/setup/ubuntu.sh" --no-nuttx

step "Record installed versions"
{
  echo "# recorded $(date -Is)"
  dpkg-query -W -f='${Package} ${Version}\n' \
    ros2-apt-source ros-jazzy-ros-base ros-jazzy-ros-gz ros-jazzy-ros-gz-bridge \
    ros-jazzy-rosbag2-storage-mcap gz-harmonic gz-sim8-cli gz-jetty gz-sim10-cli 2>/dev/null || true
  echo "gz sim --versions:"; gz sim --versions || true
} | tee "$DEPS/host-versions.txt"

step "Done. Harmonic and Jetty coexist; ARGUS scripts select Harmonic explicitly."
echo "Log: $LOG"
