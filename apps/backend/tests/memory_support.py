"""Controlled stage folders for Spatial Memory tests: detector, stereo depth and SLAM runs.

The records follow the real formats of ``argus-detect`` (#87), ``argus-depth`` (#88) and the
SLAM adapters' ``records.jsonl``/``alignment.json`` (#91/#99), with hand-chosen geometry so
every expected mission point can be computed by hand. Images are opaque unique bytes: the
store treats them as files with checksums.
"""

import hashlib
import json
import math
import uuid
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CALIBRATION = ROOT / "simulation" / "models" / "x500_stereo" / "calibration.json"
UAV = "uav-1"
ESTIMATOR = "est-a"
CAMERA = "uav_1/left_camera_optical"
MAP = "uav_1/est_a/map_s0_b0"
FX, CX, CY, BASELINE = 320.0, 320.0, 240.0, 0.25
SESSION = "6f1c2d3e-4a5b-4c6d-8e7f-90a1b2c3d4e5"
NEW_SESSION = "0d9e8f7a-6b5c-4d3e-8f1a-2b3c4d5e6f70"
DOWN = (1.0, 0.0, 0.0, 0.0)
"""Optical frame looking straight down: x east, y south, z down (180° about map x)."""


def sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def back_project(u: float, v: float, d: float) -> tuple[float, float, float]:
    z = FX * BASELINE / d
    return ((u - CX) * z / FX, (v - CY) * z / FX, z)


def transform(parent: str, child: str, t, q) -> dict:
    return {
        "parent_frame": parent,
        "child_frame": child,
        "translation_m": {"x": t[0], "y": t[1], "z": t[2]},
        "rotation_xyzw": {"x": q[0], "y": q[1], "z": q[2], "w": q[3]},
    }


def yaw_q(yaw: float) -> tuple[float, float, float, float]:
    return (0.0, 0.0, math.sin(yaw / 2), math.cos(yaw / 2))


class StageRuns:
    """Builds the three run folders; call :meth:`write` once the captures are declared."""

    def __init__(self, root: Path) -> None:
        self.det, self.dpt, self.slam = root / "det", root / "dpt", root / "slam"
        for d in (self.det, self.dpt, self.slam):
            d.mkdir(parents=True)
        self.frames: list[dict] = []
        self.depth: list[dict] = []
        self.slam_lines: list[dict] = []
        self.slam_seq = 0
        self.det_run = str(uuid.uuid4())
        self.dpt_run = str(uuid.uuid4())
        self.slam_run = str(uuid.uuid4())
        self.calibration_sha = sha(CALIBRATION.read_bytes())
        self.candidates: list[str] = []
        self._declare()

    # -- detector and depth --------------------------------------------------------------

    def _file(self, folder: Path, relative: str, content: bytes) -> dict:
        path = folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return {"path": relative, "sha256": sha(content), "media_type": "image/png"}

    def capture(self, t_ns: int, regions: list[dict], status: str = "processed") -> None:
        """``regions``: dicts with ``box`` (x, y, w, h), ``confidence``, ``candidate`` (default
        True) and ``depth``: ``("resolved", u, v, d)``, ``("unresolved", reason)``,
        ``("missing_pair",)`` or None for no depth record at all."""

        image = None
        if status == "processed":
            image = self._file(self.det, f"frames/{t_ns}.png", f"left {t_ns}".encode())
        out_regions = []
        for rank, region in enumerate(regions):
            candidate_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{t_ns}/{rank}"))
            x, y, w, h = region["box"]
            detection = {
                "box": {"x_px": x, "y_px": y, "width_px": w, "height_px": h},
                "confidence": region["confidence"],
                "detector": "controlled-detector",
                "detector_version": "fixture-1",
                "preprocessing_sha256": sha(b"preprocessing"),
            }
            is_candidate = region.get("candidate", True)
            out_regions.append(
                {
                    "candidate_id": candidate_id,
                    "rank": rank,
                    "query_index": rank,
                    "candidate": is_candidate,
                    "detection": detection,
                    "model_box_cxcywh": [0.5, 0.5, 0.1, 0.1],
                }
            )
            if is_candidate:
                self.candidates.append(candidate_id)
            if region.get("depth") is not None:
                self._depth(t_ns, candidate_id, detection, image, region["depth"])
        self.frames.append(
            {
                "schema_version": 1,
                "kind": "argus.detection-frame",
                "run_id": self.det_run,
                "image_id": f"{UAV}/left_camera_optical/{t_ns}",
                "uav_id": UAV,
                "camera_frame": CAMERA,
                "capture_time_ns": t_ns,
                "source": {"kind": "bag", "topic": "/uav_1/stereo/left/image_raw"},
                "selection": {
                    "policy": "sensor-time-bins/v1",
                    "period_ns": 500_000_000,
                    "bin_index": t_ns // 500_000_000,
                    "offset_ns": 0,
                    "missed_bins_before": 0,
                },
                "status": status,
                "reason": None if status == "processed" else "controlled skip",
                "image": image,
                "image_width_px": 640,
                "image_height_px": 480,
                "config_id": "controlled",
                "config_sha256": sha(b"detector config"),
                "regions": out_regions,
                "degenerate_regions": 0,
                "timing": {},
            }
        )

    def _depth(self, t_ns, candidate_id, detection, left, spec) -> None:
        pair = spec[0] != "missing_pair"
        right = (
            self._file(self.dpt, f"right/{t_ns}.png", f"right {t_ns}".encode()) if pair else None
        )
        disparity = (
            self._file(self.dpt, f"disparity/{t_ns}.npz", f"disp {t_ns}".encode()) if pair else None
        )
        if disparity:
            disparity["media_type"] = "application/x-npz"
        if spec[0] == "resolved":
            _, u, v, d = spec
            x, y, z = back_project(u, v, d)
            sample = {
                "status": "resolved",
                "reason": None,
                "core_pixels": 100,
                "core_valid": 90,
                "candidate": {"u_px": u, "v_px": v, "disparity_px": d},
                "depth_m": z,
                "point_camera": {"x_m": x, "y_m": y, "z_m": z},
            }
            evidence = {
                "method_version": "supported-core-mode/v1/controlled",
                "disparity_px": d,
                "depth_m": z,
                "valid_pixel_fraction": 0.9,
            }
        else:
            reason = spec[1] if spec[0] == "unresolved" else "missing_stereo_pair"
            sample = {"status": "unresolved", "reason": reason, "core_pixels": 100, "core_valid": 0}
            evidence = {
                "method_version": "supported-core-mode/v1/controlled",
                "disparity_px": None,
                "depth_m": None,
                "valid_pixel_fraction": 0.0,
            }
        self.depth.append(
            {
                "schema_version": 1,
                "kind": "argus.depth-region",
                "run_id": self.dpt_run,
                "image_id": f"{UAV}/left_camera_optical/{t_ns}",
                "uav_id": UAV,
                "camera_frame": CAMERA,
                "capture_time_ns": t_ns,
                "candidate_id": candidate_id,
                "detection": detection,
                "left_image": left,
                "right_image": right,
                "disparity": disparity,
                "calibration_sha256": self.calibration_sha,
                "config_id": "controlled",
                "config_sha256": sha(b"depth config"),
                "sample": sample,
                "depth_evidence": evidence,
                "point_body": None,
            }
        )

    # -- SLAM ----------------------------------------------------------------------------

    def _metadata(self, t_ns: int) -> dict:
        meta = {
            "schema_version": 1,
            "event_id": str(uuid.uuid4()),
            "run_id": self.slam_run,
            "producer_id": f"{UAV}/{ESTIMATOR}",
            "sequence": self.slam_seq,
            "simulation_time_ns": t_ns,
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        return meta

    def _emit(self, record_type: str, record: dict, session: str = "") -> dict:
        self.slam_lines.append(
            {
                "schema": "argus-slam-record/v1",
                "record_type": record_type,
                "sequence": self.slam_seq,
                "uav_id": UAV,
                "estimator_instance_id": ESTIMATOR,
                "map_session_id": session,
                "simulation_time_ns": record["metadata"]["simulation_time_ns"],
                "record": record,
            }
        )
        self.slam_seq += 1
        return record

    def _session(self, session: str) -> dict:
        return {"uav_id": UAV, "estimator_instance_id": ESTIMATOR, "map_session_id": session}

    def _declare(self) -> None:
        self._emit(
            "estimator_declaration",
            {
                "metadata": self._metadata(0),
                "uav_id": UAV,
                "estimator_instance_id": ESTIMATOR,
                "pipeline": "controlled estimator",
                "upstream_ref": "fixture",
                "config_sha256": sha(b"slam config"),
                "wrapper_sha256": sha(b"wrapper"),
                "clock": "simulation",
                "capabilities": {
                    "historical_corrections": "native",
                    "keyframes": "native",
                    "loop_closure": "native",
                    "covariance": "unavailable",
                },
                "correction_batches": "complete",
            },
        )

    def event(
        self,
        t_ns: int,
        kind: str,
        tracking: str,
        session: str = SESSION,
        previous: str | None = None,
        rebase: dict | None = None,
    ) -> dict:
        return self._emit(
            "session_event",
            {
                "metadata": self._metadata(t_ns),
                "session": self._session(session),
                "kind": kind,
                "tracking": tracking,
                "native_reason": "controlled",
                "previous_session_id": previous,
                "rebase": rebase,
            },
            session,
        )

    def pose(
        self,
        t_ns: int,
        seq: int,
        t,
        q,
        *,
        session: str = SESSION,
        frame: str = MAP,
        child: str = CAMERA,
        tracking: str = "tracking",
        delay_ns: int = 20_000_000,
    ) -> dict:
        return self._emit(
            "pose_sample",
            {
                "metadata": self._metadata(t_ns + delay_ns),
                "capture_pose": self._session(session)
                | {"capture_sequence": seq, "capture_time_ns": t_ns},
                "pose": transform(frame, child, t, q),
                "tracking": tracking,
                "pose_revision": 0,
                "availability_time_ns": t_ns + delay_ns,
                "covariance": "unavailable",
            },
            session,
        )

    def batch(self, t_ns: int, revision: int, corrected: list[dict], culled=()) -> dict:
        return self._emit(
            "pose_revision_batch",
            {
                "metadata": self._metadata(t_ns),
                "session": self._session(SESSION),
                "batch_id": str(uuid.uuid4()),
                "revision": revision,
                "kind": "complete",
                "predecessor_revision": None,
                "corrected": corrected,
                "culled_anchors": list(culled),
                "correction_available_time_ns": t_ns,
                "cause": "global_optimization",
                "cause_detail": None,
            },
            SESSION,
        )

    def references(self, samples: list[tuple[int, float]]) -> None:
        """PX4 ``VehicleLocalPosition`` samples as the SLAM adapter logs them: (time, up m)."""

        with (self.slam / "init-references.jsonl").open("w") as f:
            for t_ns, up in samples:
                row = {
                    "timestamp_us": t_ns // 1000,
                    "clock_ns": t_ns,
                    "x": 0.0,
                    "y": 0.0,
                    "z": -up,
                    "heading": 0.0,
                    "xy_valid": True,
                    "z_valid": True,
                }
                f.write(json.dumps(row) + "\n")

    # -- write ---------------------------------------------------------------------------

    def write(self, alignment: dict | None) -> None:
        def jsonl(path: Path, records: list[dict]) -> None:
            path.write_text("".join(json.dumps(r) + "\n" for r in records))

        jsonl(self.det / "detections.jsonl", self.frames)
        jsonl(self.dpt / "depth.jsonl", self.depth)
        jsonl(self.slam / "records.jsonl", self.slam_lines)
        (self.det / "run.json").write_text(
            json.dumps(
                {
                    "run_id": self.det_run,
                    "config": {"config_id": "controlled"},
                    "config_sha256": sha(b"detector config"),
                }
            )
        )
        (self.dpt / "run.json").write_text(
            json.dumps(
                {
                    "run_id": self.dpt_run,
                    "config": {"config_id": "controlled"},
                    "config_sha256": sha(b"depth config"),
                    "calibration_path": str(CALIBRATION),
                    "calibration_sha256": self.calibration_sha,
                }
            )
        )
        if alignment is not None:
            (self.slam / "alignment.json").write_text(json.dumps(alignment))


def aligned(yaw: float, t, frozen_at_ns: int, frame: str = MAP, session: str = SESSION) -> dict:
    return {
        "status": "aligned",
        "frozen": True,
        "scale_fitted": False,
        "yaw_rad": yaw,
        "translation_m": list(t),
        "map_frame": frame,
        "map_session_id": session,
        "reference_source": "px4/vehicle_local_position",
        "frozen_at_ns": frozen_at_ns,
        "position_residual_rms_m": 0.1,
    }


class AnnotationRun:
    """An ``argus-vlm annotate`` run folder (#94) in the worker's line format, with opaque
    crop/context bytes. ``test_annotation_binding`` checks the format against the worker's own
    record model when the VLM package is installed."""

    def __init__(
        self, folder: Path, runs: StageRuns, label: str = "development model, not admitted"
    ) -> None:
        self.folder = folder
        self.runs = runs
        self.label = label
        (folder / "images").mkdir(parents=True)
        (folder / "run.json").write_text(
            json.dumps({"kind": "argus.vlm-annotation-run", "run_id": str(uuid.uuid4())})
        )
        self.run_id = str(uuid.uuid4())
        self.lines: list[dict] = []

    def request(self, kind: str, t_ns: int, rank: int = 0, candidate: str | None = None) -> dict:
        frame = next(f for f in self.runs.frames if f["capture_time_ns"] == t_ns)
        capture = str(uuid.uuid4())
        files = {}
        for name in ("crop", "context"):
            relative = f"images/{capture}-{name}.png"
            content = f"{name} {capture}".encode()
            (self.folder / relative).write_bytes(content)
            files[name] = {"path": relative, "sha256": sha(content), "media_type": "image/png"}
        region = frame["regions"][rank] if kind != "periodic" else None
        return {
            "annotation_id": str(uuid.uuid4()),
            "kind": kind,
            "uav_id": UAV,
            "capture_id": capture,
            "capture_time_ns": t_ns,
            "image_id": frame["image_id"],
            "camera_frame": CAMERA,
            "source_run": str(self.runs.det),
            "source_image": frame["image"],
            "candidate_id": candidate or (region["candidate_id"] if region else None),
            "detection": region["detection"] if region else None,
            "crop_box": {"x_px": 200.0, "y_px": 120.0, "width_px": 240.0, "height_px": 240.0},
            **files,
            "images_sha256": sha(b"images section"),
        }

    def after_landing(self, t_ns: int, in_flight: dict | None = None) -> dict:
        """#162: an after-landing request on its first sighting's own capture: the in-flight
        request's capture ID and images when there was one, else (deferred in flight) new."""

        if in_flight is None:
            return self.request("after_landing", t_ns)
        assert in_flight["capture_time_ns"] == t_ns
        return in_flight | {"annotation_id": str(uuid.uuid4()), "kind": "after_landing"}

    def state(self, request: dict, status: str, *, seconds: float = 4.0, **fields) -> dict:
        requested = datetime(2026, 12, 10, 6, 0, tzinfo=UTC)
        annotation = {
            "annotation_id": request["annotation_id"],
            "capture_id": request["capture_id"],
            "capture_time_ns": request["capture_time_ns"],
            "status": status,
            "model": "google/gemma-4-E2B-it",
            "model_revision": "4adf15748de9e1a0097b6274cee9c15836c41c37",
            "precision": "bnb-nf4+bfloat16",
            "prompt_sha256": sha(b"prompt"),
            "requested_at": requested.isoformat(),
            "admitted": False,
        } | fields
        timing = None
        if status != "pending":
            finished = requested.timestamp() + seconds
            annotation["finished_at"] = datetime.fromtimestamp(finished, UTC).isoformat()
            stamp = int(finished * 1e9)
            timing = {"enqueued_wall_ns": stamp - 10**9, "finished_wall_ns": stamp}
        line = {
            "schema_version": 1,
            "kind": "argus.vlm-annotation-state",
            "run_id": self.run_id,
            "settings_id": "annotation-dev-v1",
            "settings_sha256": sha(b"settings"),
            "config_id": "gemma-4-e2b-forced-v3",
            "config_sha256": sha(b"config"),
            "model_label": self.label,
            "request": request,
            "annotation": annotation,
            "schema_error": None,
            "tokens": None,
            "timing": timing,
        }
        self.lines.append(line)
        with open(self.folder / "annotations.jsonl", "a") as handle:
            handle.write(json.dumps(line) + "\n")
        return line


ANSWER = {
    "person": "yes",
    "support": "roof",
    "landmarks": ["building"],
    "conditions": ["flooding"],
    "uncertain": [],
    "description": "A person on a roof.",
}
