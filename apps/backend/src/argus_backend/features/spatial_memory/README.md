# Spatial Memory

Status: M2-OBS02 (#92) is implemented: immutable sightings, their evidence and first estimates. M2-VLM02 (#94) binds the annotation worker's results after the flight. Later issues add pose-correction reprojection (#102), synchronization and live binding (#95) and person hypotheses.

This capability owns immutable observation evidence, common stereo projection, causal versioned pose-dependent revisions, fixed geometry/time/quality association and inspectable snapshots. Native covariance is diagnostic; semantic text does not move coordinates or merge identities. Preserve unavailable geometry and prior results. The same worker consumes both primary adapters through [the SLAM contract](../../../../../../docs/slam-interface.md). See [spatial memory](../../../../../../docs/spatial-memory.md) for evidence, continuity and synchronization requirements.

- `sources.py` reads three run folders:
  - `argus-detect` (#87);
  - `argus-depth` (#88);
  - a SLAM adapter's `records.jsonl` and `alignment.json` (#91/#99), or none: a run with no SLAM (#190) has no position source.

  It refuses any input under an evaluation folder or named as truth, and any alignment that is not from PX4's sensor-derived local position. Alignment versions come from the adapter's append-only `alignments.jsonl` (a legacy single `alignment.json` is version 1). An estimate records the version it used, and a later version never changes it.
- `projection.py` applies `common-stereo-projection/v1`.
  - It back-projects the depth stage's pixel and disparity.
  - It then applies the capture's own pose sample, the declared rebases, the calibrated extrinsics and the frozen alignment.
  - Otherwise the location is unresolved, with one of: `depth_unavailable`, `tracking_lost`, `session_reset`, `pose_not_yet_available` or `alignment_missing`.
  - `unplaced` (#190): a sighting of a run with no SLAM is unresolved `no_position_source`, with the depth's own reason after it; no position is invented.
- `geometry.py`: rigid transforms and a frame graph (pure, analytically tested).
- `ingest.py`: one ingest is one memory revision, written in one unit of work.
  - It writes the artifacts and the pose, link and alignment records it used.
  - It writes the `Observation` and `ObservationEstimate` contracts, and the run events `ObservationRecorded` and `MemoryRevisionPublished`.
  - Reading the same folders again adds nothing.
- `artifacts.py`: content-addressed copies under `ARGUS_DATA_DIR/observations/<run>/`, registered in `runs.artifacts`. It also verifies them and lists orphans.
- `annotations.py`: provisional crop captures and append-only `SemanticAnnotation` states (`pending`, then one final state), for sightings and, from #94, periodic frames (`frame_captures`, `frame_annotations`, migration `0014_frame_annotations`). They never touch evidence or estimates.
- `annotation_runs.py` (#94): binds an `argus-vlm annotate` run folder. A first sighting's states go to the sighting of its detector candidate, as a crop capture with the worker's own capture ID, crop window and images, so a late answer stays on the original capture. A periodic frame's states go to a frame capture only, never a sighting. Idempotent: a later bind appends only the states written since.
- `api.py` (#94): `GET /api/v1/sightings`, `/api/v1/sightings/{id}/picture` and `/api/v1/annotations`, read-only and operator only. Descriptions carry the model's label ("development model, not admitted"). `GET /api/v1/sightings?mission_id=` (#165) keeps a mission's sightings: those its UAV captured inside one of its executions' flight windows (dispatch to landing, from Missions' `flight_windows.py`). Nothing is stored about the match; every sighting stays in the run's list.
- `live_sync.py` (#95): the journal's sightings, depth, SLAM records and annotations, applied in order. A stream whose journal follows no SLAM run (#190) records its sightings unplaced at once, and decides #92's airborne gate from the executor's own PX4 local-position samples (`local_position` entries; the gate's source ends with the detector stage). They are never a capture pose.
- `slam_view.py` (#167): one UAV's SLAM over a flight window, read-only, for the mission page (`GET /api/v1/missions/{id}/slam`, one entry per flight of the mission from Missions' `flight_windows.py`, newest first). Built only from the live-synced SLAM records and alignment versions (#95) and the sightings' latest estimates; it opens no file and writes nothing.
  - Tracking state and map session at the window's end, every session current during it (aligned or not), and each reset with the sightings it left unplaced (`session_reset`, captured in its session).
  - Freshness: `live`, `stale` (flying, no SLAM record received for 10 s), `ended` or `no_data`.
  - Placement: the window's sightings placed and unplaced by reason, from the same latest estimates `GET /sightings` shows.
  - The path: each pose sample placed in the mission frame as a sighting would be (alignment version at the pose's availability, declared rebases). Poses of an unaligned session, initializing poses, poses before any alignment and gaps over 3 s are breaks, never drawn. Downsampled to at most 600 points.
- `queries.py`:
  - a list of sightings;
  - the full trace of one sighting;
  - `verify`: the contracts parse, files match their recorded size and SHA-256, and memory revisions are contiguous.
- `models.py`: the tables. The migration's triggers refuse UPDATE and DELETE on every one of them.

CLI: `argus-admin observations ingest [--annotations]|list|show|verify|crop|annotate|bind-annotations|annotations` (see `docs/development.md`).
