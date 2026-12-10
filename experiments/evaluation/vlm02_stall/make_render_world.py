#!/usr/bin/env python3
"""Build the #94 render-probe world: argus_flood plus a static stereo rig at 8 m (two 640x480
cameras at 20 Hz, the live rig's sensors), and a minimal server config (physics, scene
broadcaster, ogre2 sensors). No PX4 and no vehicle: only Gazebo's camera rendering load.

    make_render_world.py OUT_DIR
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
cameras = "".join(
    f"""        <sensor name="{side}_camera" type="camera">
          <pose>0 {dy} 0 0 0 0</pose>
          <always_on>1</always_on>
          <update_rate>20</update_rate>
          <topic>/probe/{side}</topic>
          <camera><horizontal_fov>1.5708</horizontal_fov>
            <image><width>640</width><height>480</height><format>R8G8B8</format></image>
            <clip><near>0.1</near><far>100</far></clip></camera>
        </sensor>
"""
    for side, dy in (("left", 0.125), ("right", -0.125))
)
rig = f"""
    <model name="probe_stereo_rig">
      <static>true</static>
      <pose>4.5 5.5 8 0 1.5707963 0</pose>
      <link name="rig">
{cameras}      </link>
    </model>
  </world>"""
world = (ROOT / "simulation/worlds/argus_flood.sdf").read_text().replace("</world>", rig, 1)
(out / "probe_world.sdf").write_text(world)
(out / "server.config").write_text(
    """<server_config><plugins>
<plugin entity_name="*" entity_type="world" filename="gz-sim-physics-system" name="gz::sim::systems::Physics"/>
<plugin entity_name="*" entity_type="world" filename="gz-sim-scene-broadcaster-system" name="gz::sim::systems::SceneBroadcaster"/>
<plugin entity_name="*" entity_type="world" filename="gz-sim-sensors-system" name="gz::sim::systems::Sensors"><render_engine>ogre2</render_engine></plugin>
</plugins></server_config>
"""
)
print(f"wrote {out}/probe_world.sdf and server.config")
