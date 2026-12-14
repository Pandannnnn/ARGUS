---
status: accepted
---

# License ARGUS under MIT and its SLAM-derived parts under GPL-3.0

Owner decisions of 2026-12-12 on #178 (license the repository).

The repository is public and had no license. It contains files derived from, or linking, two GPL-3.0 estimators: the ARGUS patches to ORB-SLAM3 and VINS-Fusion, and the ARGUS ORB-SLAM3 node, which links ORB-SLAM3 (#90, #91, #99). M3-ORB01 and M2-SLM01 left their bearing on the repository's license as an open owner item.

- **ARGUS's own code is MIT**, "Copyright (c) 2026 Pandannnnn": the backend, dashboard, contracts, packages, executor, the SLAM adapters, scripts, configuration and docs. The top-level `LICENSE` holds the text.
- **The SLAM-derived parts are GPL-3.0**, with the variant of the upstream they derive from:
  - `experiments/slam/orbslam3/patches/`: GPL-3.0-or-later, as ORB-SLAM3 ("version 3, or any later version");
  - `experiments/slam/orbslam3/ros2_ws/src/argus_orbslam3_probe/`: GPL-3.0-or-later. It includes ORB-SLAM3's headers, links `libORB_SLAM3.so` and ports ORB-SLAM3's ROS stereo-inertial example;
  - `experiments/slam/vins_fusion/patches/`: GPL-3.0-only, as VINS-Fusion ("GPL v3.0", no later-version option).
- **The boundary is the folder.** Each GPL folder holds a `LICENSE` with the full GPL-3.0 text, and the top-level `NOTICE` lists the folders and why each is GPL. A file outside these folders is MIT unless its own SPDX header says otherwise. No file needs one yet.
- **Talking to an estimator over ROS 2 keeps code MIT.** The `argus_slam` adapters run as separate processes and read the estimators' topics. Configuration writers that use an estimator's setting names and default values (`argus_slam.vins_fusion.config`, `argus_orb01.settings`) copy no upstream text. Code that includes GPL headers, links a GPL library, or copies or ports GPL source is GPL-3.0 and goes into a GPL folder listed in `NOTICE`.
- **Contributions take the license of the path they change.** No third-party code is relicensed: upstream sources, weights, datasets and Fuel assets stay outside Git under their own licenses.

Tradeoff: ARGUS stays permissive, and distributing a built ORB-SLAM3 node or patched estimator carries the GPL obligations. Moving estimator code into the MIT tree, or linking a GPL library from it, needs a new decision. This records the owner's choice after the #178 audit; it is not a legal review.
