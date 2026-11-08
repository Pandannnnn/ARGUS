# simulation/worlds

Gazebo worlds the SITL scripts can load instead of PX4's empty `default` world. Choose one with `PX4_GZ_WORLD=<name>`; `sitl_executor.sh` loads `simulation/worlds/<name>.sdf` when it exists.

| World | What it is |
|---|---|
| `argus_flood` | PX4 v1.17.0's default world plus a visual-only flood scene for `demo-zone-a` that matches the demo report ("Family of four stranded on a rooftop near the school; water still rising."): flood water, the school north of the zone, and the family on a rooftop under the survey route. The added models have no collision, so flight physics match the default world. The file header lists the layout. |

```bash
PX4_GZ_WORLD=argus_flood bash simulation/scripts/sitl_executor.sh console
```

Scene layout is for people watching the 3D view. ARGUS never reads it, and it is not evaluator ground truth. Evaluator-only labels must remain outside online decisions.
