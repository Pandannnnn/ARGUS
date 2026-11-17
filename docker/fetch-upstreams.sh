#!/usr/bin/env bash
set -euo pipefail
mkdir -p "$ARGUS_DEPS"
read -r PIN_PX4 PIN_AGENT PIN_MSGS < <(python3 -c '
import json
p=json.load(open("/opt/argus-pins.json"))
print(p["px4"]["commit"],p["micro_xrce_dds_agent"]["commit"],p["px4_msgs"]["commit"])
')
fetch() {
  git init -q "$3"
  git -C "$3" remote add origin "$1"
  git -C "$3" fetch --depth 1 origin "$2"
  git -C "$3" checkout --detach FETCH_HEAD
  test "$(git -C "$3" rev-parse HEAD)" = "$2"
}
fetch https://github.com/PX4/PX4-Autopilot.git "$PIN_PX4" "$ARGUS_DEPS/PX4-Autopilot"
git -C "$ARGUS_DEPS/PX4-Autopilot" submodule update --init --recursive --depth 1
git -C "$ARGUS_DEPS/PX4-Autopilot" tag -f v1.17.0 "$PIN_PX4"
fetch https://github.com/eProsima/Micro-XRCE-DDS-Agent.git "$PIN_AGENT" "$ARGUS_DEPS/Micro-XRCE-DDS-Agent"
fetch https://github.com/PX4/px4_msgs.git "$PIN_MSGS" "$ARGUS_DEPS/ws_px4/src/px4_msgs"
