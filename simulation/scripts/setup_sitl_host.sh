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
PX4_TAG="v1.17.0"
ROS_APT_SOURCE_VERSION="1.3.0"   # pinned ros-infrastructure/ros-apt-source release
# SHA-256 of ros2-apt-source_1.3.0.noble_all.deb, as published on the GitHub release asset.
ROS_APT_SOURCE_SHA256="f31d84adf5054c7d60ded0e82c0f776a77ea33af53d08f40b9ad7c94cca55296"
LOG="$DEPS/setup-$(date +%Y%m%dT%H%M%S).log"
exec > >(tee -a "$LOG") 2>&1

step() { printf '\n==> %s\n' "$*"; }

step "Preflight"
. /etc/os-release
[[ "$VERSION_CODENAME" == "noble" ]] || { echo "Expected Ubuntu 24.04 (noble), got $VERSION_CODENAME" >&2; exit 1; }
[[ -d "$PX4/.git" ]] || { echo "Missing $PX4 checkout (v1.17.0)" >&2; exit 1; }
px4_tag="$(git -C "$PX4" describe --tags --exact-match 2>/dev/null || true)"
[[ "$px4_tag" == "$PX4_TAG" ]] || { echo "Expected $PX4 at $PX4_TAG, found '${px4_tag:-no exact tag}'" >&2; exit 1; }
echo "PX4-Autopilot $px4_tag"
free -h; df -h "$HOME" | tail -1
sudo -v

step "ROS 2 apt source $ROS_APT_SOURCE_VERSION"
sudo apt-get update -q
sudo apt-get install -y -q software-properties-common curl
sudo add-apt-repository -y universe
deb_dir="$(mktemp -d)"
trap 'rm -rf "$deb_dir"' EXIT
deb="$deb_dir/ros2-apt-source.deb"
curl -fsSL -o "$deb" \
  "https://github.com/ros-infrastructure/ros-apt-source/releases/download/${ROS_APT_SOURCE_VERSION}/ros2-apt-source_${ROS_APT_SOURCE_VERSION}.${VERSION_CODENAME}_all.deb"
echo "$ROS_APT_SOURCE_SHA256  $deb" | sha256sum -c -
sudo dpkg -i "$deb"
sudo apt-get update -q

step "ROS 2 Jazzy base, dev tools, ros_gz (Harmonic) and MCAP bag storage"
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q \
  ros-jazzy-ros-base ros-dev-tools ros-jazzy-ros-gz ros-jazzy-rosbag2-storage-mcap

step "PX4 v1.17.0 toolchain (Tools/setup/ubuntu.sh --no-nuttx; installs gz-harmonic)"
# Run from a scratch directory: the installer's sudo wget writes a root-owned `wget-log`
# into the current directory when output is not a terminal (as here, through tee).
INSTALL_SCRATCH="$(mktemp -d)"
(cd "$INSTALL_SCRATCH" && bash "$PX4/Tools/setup/ubuntu.sh" --no-nuttx)
sudo rm -rf "$INSTALL_SCRATCH"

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
