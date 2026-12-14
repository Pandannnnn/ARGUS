# SLAM configurations

The catalog of SLAM configurations a run profile may select (M2-CFG01, [#96](https://github.com/Pandannnnn/ARGUS/issues/96)). A profile names a configuration by its `configuration_id` only. Its advanced files come from the entry here, pinned by repository path and SHA-256, so no profile or dashboard control can override a technical parameter ([ADR 0023](../../docs/adr/0023-run-configuration-and-mission-authority.md)). Select another directory with `ARGUS_SLAM_CONFIGS_DIR`.

A profile may also select no SLAM (`"slam": null`, #190), the default for new profiles: that choice is not a catalog entry, the catalog offers it first as "No SLAM", and such a run's sightings are recorded unplaced ([ADR 0023](../../docs/adr/0023-run-configuration-and-mission-authority.md), amended).

| Field | Meaning |
|---|---|
| `configuration_id` | Stable identity; the file is `<configuration_id>.json`. |
| `pipeline` | The pipeline. Configured runs support `orbslam3_stereo_inertial` in M2. |
| `version` | The configuration version. Changing a pinned file is a new version (and usually a new ID). |
| `upstream` | Upstream revisions the files pin, for the record. |
| `files` | `role`, repository-relative `path` and `sha256` of each pinned file. `pins` and `calibration` are required: the running adapter reports their hashes. |
| `runtime` | What the running adapter must report (#97): `declared_pipeline`, the patched `native_tree`, the `settings_sha256` the pinned generator renders from the pinned calibration, the declared `historical_corrections`, the `init_reference` topic under the UAV namespace, and the `vehicle` that carries the rig. A test recomputes these from the pinned files. |
| `admission` | `status` (`admitted`, `pending` or `withdrawn`), the `issue` and the `evidence` record. |

A profile resolves a configuration only when every pinned file exists with its pinned hash, the pipeline is supported, and the admission is `admitted` with an existing evidence record. Otherwise the profile is refused with the specific reason (`missing`, `invalid`, `unsupported` or `not_admitted`). Installing a pipeline does not admit it.

| Configuration | Admission |
|---|---|
| `orbslam3-stereo-inertial-v1` | `admitted` by #91 (ORB-SLAM3 SLAM integration): `"evidence": "docs/evidence/m2-slm01.md"`. Version 2 since #161 (20 m vision cones): the rig and calibration files were re-pinned; no SLAM input changed. |
