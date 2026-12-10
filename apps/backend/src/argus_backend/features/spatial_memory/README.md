# Spatial Memory

Status: M2-OBS02 (#92) is implemented: immutable sightings, their evidence and first estimates. Later issues add pose-correction reprojection (#102), synchronization (#95), real annotation inference (#94) and person hypotheses.

This capability owns immutable observation evidence, common stereo projection, causal versioned pose-dependent revisions, fixed geometry/time/quality association and inspectable snapshots. Native covariance is diagnostic; semantic text does not move coordinates or merge identities. Preserve unavailable geometry and prior results. The same worker consumes both primary adapters through [the SLAM contract](../../../../../../docs/slam-interface.md). See [spatial memory](../../../../../../docs/spatial-memory.md) for evidence, continuity and synchronization requirements.

- `sources.py` reads three run folders:
  - `argus-detect` (#87);
  - `argus-depth` (#88);
  - a SLAM adapter's `records.jsonl` and `alignment.json` (#91/#99).

  It refuses any input under an evaluation folder or named as truth, and any alignment that is not from PX4's sensor-derived local position. Alignment versions come from the adapter's append-only `alignments.jsonl` (a legacy single `alignment.json` is version 1). An estimate records the version it used, and a later version never changes it.
- `projection.py` applies `common-stereo-projection/v1`.
  - It back-projects the depth stage's pixel and disparity.
  - It then applies the capture's own pose sample, the declared rebases, the calibrated extrinsics and the frozen alignment.
  - Otherwise the location is unresolved, with one of: `depth_unavailable`, `tracking_lost`, `session_reset`, `pose_not_yet_available` or `alignment_missing`.
- `geometry.py`: rigid transforms and a frame graph (pure, analytically tested).
- `ingest.py`: one ingest is one memory revision, written in one unit of work.
  - It writes the artifacts and the pose, link and alignment records it used.
  - It writes the `Observation` and `ObservationEstimate` contracts, and the run events `ObservationRecorded` and `MemoryRevisionPublished`.
  - Reading the same folders again adds nothing.
- `artifacts.py`: content-addressed copies under `ARGUS_DATA_DIR/observations/<run>/`, registered in `runs.artifacts`. It also verifies them and lists orphans.
- `annotations.py`: provisional crop captures and append-only `SemanticAnnotation` states (`pending`, then one final state). They never touch evidence or estimates.
- `queries.py`:
  - a list of sightings;
  - the full trace of one sighting;
  - `verify`: the contracts parse, files match their recorded size and SHA-256, and memory revisions are contiguous.
- `models.py`: the tables. The migration's triggers refuse UPDATE and DELETE on every one of them.

CLI: `argus-admin observations ingest|list|show|verify|crop|annotate` (see `docs/development.md`).
