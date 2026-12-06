"""Process selected stereo captures into disparity, and detector regions into depth records.

A depth run folder (always under the git-ignored ``data/``) holds:

- ``run.json``: configuration and hash, calibration hash, source, git commit, versions;
- ``left/<t>.png``, ``right/<t>.png``: the exact stereo pair, lossless;
- ``disparity/<t>.npz``: the matcher's raw fixed-point disparity (``disparity_x16``);
- ``frames.jsonl``: one :class:`StereoFrameRecord` per selected capture;
- ``depth.jsonl``: one :class:`DepthRegionRecord` per detector region (``argus-depth regions``);
- ``summary.json`` and ``regions-summary.json``: counts, reasons, timing and process cost.

The stereo pass and the region pass are separate so the same disparity evidence can be
re-judged (identical-evidence replay) and so a live capture can be joined with a live
detector run afterwards by capture time.
"""

import json
import os
import resource
import shutil
import statistics
import threading
import time
import uuid
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from argus_contracts.observations import ArtifactRef, Vector3
from argus_detection.config import file_sha256
from argus_detection.pipeline import git_state
from argus_detection.records import FrameRecord
from PIL import Image

from argus_depth import disparity as disp
from argus_depth.calibration import StereoCalibration
from argus_depth.config import DepthConfig
from argus_depth.geometry import camera_to_body
from argus_depth.records import (
    DepthRegionRecord,
    DepthSample,
    DepthUnresolved,
    StereoFrameRecord,
    StereoTiming,
)
from argus_depth.sampling import select_sample


@dataclass(frozen=True)
class StereoPair:
    left: np.ndarray
    right: np.ndarray | None
    """None when no right image with the left's exact capture time arrived."""
    capture_time_ns: int
    received_wall_ns: int
    left_source: Path | None = None
    """An existing lossless PNG of exactly ``left`` (the detector's), linked instead of
    re-encoded so both runs name the identical file."""


def _stats(values: list[float]) -> dict | None:
    if not values:
        return None
    ordered = sorted(values)

    def pct(p: float) -> float:
        return ordered[min(len(ordered) - 1, round(p * (len(ordered) - 1)))]

    return {
        "n": len(ordered),
        "mean": round(statistics.fmean(ordered), 2),
        "p50": round(pct(0.50), 2),
        "p95": round(pct(0.95), 2),
        "max": round(ordered[-1], 2),
    }


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    tmp.replace(path)


def load_jsonl(path: Path, model):
    return [
        model.model_validate_json(line)
        for line in Path(path).read_text().splitlines()
        if line.strip()
    ]


class StereoRun:
    """Writes the stereo pass of a depth run: images, disparity and frame records."""

    def __init__(
        self,
        out_dir: Path,
        config: DepthConfig,
        config_path: Path,
        calibration: StereoCalibration,
        calibration_path: Path,
        manifest: dict,
    ) -> None:
        self.out_dir = Path(out_dir)
        if self.out_dir.exists() and any(self.out_dir.iterdir()):
            raise FileExistsError(f"{self.out_dir} already holds a run; choose a new folder")
        for sub in ("left", "right", "disparity"):
            (self.out_dir / sub).mkdir(parents=True, exist_ok=True)
        self.run_id = uuid.uuid4()
        self.config = config
        self.calibration = calibration
        self.records: list[StereoFrameRecord] = []
        self._lock = threading.Lock()
        self.started_wall_ns = time.time_ns()
        self._cpu_start = os.times()
        import cv2

        self.manifest = {
            "run_id": str(self.run_id),
            "started_at_wall_ns": self.started_wall_ns,
            "config_path": str(config_path),
            "config_sha256": config.sha256,
            "config": config.model_dump(mode="json"),
            "calibration_path": str(calibration_path),
            "calibration_sha256": calibration.sha256,
            "rig_id": calibration.rig_id,
            "versions": {"opencv": cv2.__version__, "numpy": np.__version__},
            "git": git_state(),
            **manifest,
        }
        _write_json(self.out_dir / "run.json", self.manifest)
        self._jsonl = open(self.out_dir / "frames.jsonl", "a", encoding="utf-8")

    def _base(self, capture_time_ns: int) -> dict:
        return {
            "schema_version": 1,
            "kind": "argus.stereo-frame",
            "run_id": self.run_id,
            "uav_id": self.manifest["uav_id"],
            "camera_frame": self.calibration.left_frame,
            "capture_time_ns": capture_time_ns,
            "config_id": self.config.config_id,
            "config_sha256": self.config.sha256,
            "calibration_sha256": self.calibration.sha256,
        }

    def _write(self, record: StereoFrameRecord) -> StereoFrameRecord:
        with self._lock:
            self._jsonl.write(record.model_dump_json() + "\n")
            self._jsonl.flush()
            self.records.append(record)
        return record

    def skip(self, pair: StereoPair, reason: str) -> StereoFrameRecord:
        return self._write(
            StereoFrameRecord(
                **self._base(pair.capture_time_ns),
                status="skipped",
                reason=reason[:500],
                timing=StereoTiming(
                    received_wall_ns=pair.received_wall_ns, finished_wall_ns=time.time_ns()
                ),
            )
        )

    def _png(self, rgb: np.ndarray, relative: str, source: Path | None) -> ArtifactRef:
        path = self.out_dir / relative
        if source is not None:
            try:
                os.link(source, path)
            except OSError:
                shutil.copy2(source, path)
            if not np.array_equal(np.asarray(Image.open(path).convert("RGB")), rgb):
                raise ValueError(f"{source} is not the left image of this capture")
        else:
            Image.fromarray(rgb).save(path, format="PNG", compress_level=1)
        return ArtifactRef(path=relative, sha256=file_sha256(path), media_type="image/png")

    def process(self, pair: StereoPair, matcher: "disp.StereoMatcher") -> StereoFrameRecord:
        started = time.time_ns()
        base = self._base(pair.capture_time_ns)
        t = pair.capture_time_ns
        try:
            if pair.right is None:
                raise LookupError("no right image with this capture time")
            write_start = time.perf_counter()
            left = self._png(pair.left, f"left/{t}.png", pair.left_source)
            right = self._png(pair.right, f"right/{t}.png", None)
            write_ms = (time.perf_counter() - write_start) * 1e3
            match_start = time.perf_counter()
            raw = matcher.compute(pair.left, pair.right)
            matcher_ms = (time.perf_counter() - match_start) * 1e3
            write_start = time.perf_counter()
            relative = f"disparity/{t}.npz"
            (self.out_dir / relative).write_bytes(disp.encode(raw))
            write_ms += (time.perf_counter() - write_start) * 1e3
            record = StereoFrameRecord(
                **base,
                status="processed",
                left_image=left,
                right_image=right,
                disparity=ArtifactRef(
                    path=relative,
                    sha256=file_sha256(self.out_dir / relative),
                    media_type=disp.MEDIA_TYPE,
                ),
                timing=StereoTiming(
                    received_wall_ns=pair.received_wall_ns,
                    started_wall_ns=started,
                    finished_wall_ns=time.time_ns(),
                    matcher_ms=matcher_ms,
                    write_ms=write_ms,
                ),
            )
        except Exception as error:  # noqa: BLE001 - every failure is retained as a record
            record = StereoFrameRecord(
                **base,
                status="failed",
                reason=f"{type(error).__name__}: {error}"[:500],
                timing=StereoTiming(
                    received_wall_ns=pair.received_wall_ns,
                    started_wall_ns=started,
                    finished_wall_ns=time.time_ns(),
                ),
            )
        return self._write(record)

    def close(self, source_stats: dict) -> dict:
        self._jsonl.close()
        finished = time.time_ns()
        cpu_end = os.times()
        wall_s = (finished - self.started_wall_ns) / 1e9
        cpu_s = (cpu_end.user - self._cpu_start.user) + (cpu_end.system - self._cpu_start.system)
        summary = summarize_frames(self.records, self.config)
        summary["source"] = source_stats
        summary["process"] = {
            "wall_s": round(wall_s, 3),
            "cpu_mean_pct_of_one_core": round(100 * cpu_s / wall_s, 1) if wall_s > 0 else None,
            "max_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
        }
        self.manifest["finished_at_wall_ns"] = finished
        _write_json(self.out_dir / "run.json", self.manifest)
        _write_json(self.out_dir / "summary.json", summary)
        return summary


def summarize_frames(records: list[StereoFrameRecord], config: DepthConfig) -> dict:
    status = Counter(r.status for r in records)
    processed = [r for r in records if r.status == "processed"]
    times = sorted(r.capture_time_ns for r in records)
    span = (times[-1] - times[0]) / 1e9 if len(times) > 1 else 0.0
    return {
        "config_id": config.config_id,
        "config_sha256": config.sha256,
        "selected": len(records),
        "status": {k: status.get(k, 0) for k in ("processed", "skipped", "failed")},
        "sim_span_s": round(span, 3),
        "selected_per_sim_s": round((len(records) - 1) / span, 3) if span else None,
        "matcher_ms": _stats([r.timing.matcher_ms for r in processed if r.timing.matcher_ms]),
        "write_ms": _stats([r.timing.write_ms for r in processed if r.timing.write_ms]),
        "latency_ms": _stats([v for r in processed if (v := r.timing.latency_ms) is not None]),
        "reasons": dict(Counter(r.reason for r in records if r.reason)),
    }


def _point_body(sample: DepthSample, calibration: StereoCalibration) -> Vector3 | None:
    if sample.point_camera is None:
        return None
    p = sample.point_camera
    x, y, z = camera_to_body((p.x_m, p.y_m, p.z_m), calibration)
    return Vector3(x=x, y=y, z=z)


def judge_frame(
    run_dir: Path,
    stereo: StereoFrameRecord | None,
    detections: FrameRecord,
    detection_run: Path,
    config: DepthConfig,
    calibration: StereoCalibration,
    run_id: uuid.UUID,
    all_regions: bool = False,
) -> list[DepthRegionRecord]:
    """Depth records for one detector frame's regions, from that capture's stored disparity.

    Without a processed stereo capture of the identical left image, every region is
    ``missing_stereo_pair``.
    """

    regions = [r for r in detections.regions if all_regions or r.candidate]
    if not regions:
        return []
    disparity = None
    if stereo is not None and stereo.status == "processed":
        if stereo.left_image.sha256 != detections.image.sha256 and not np.array_equal(
            np.asarray(Image.open(run_dir / stereo.left_image.path).convert("RGB")),
            np.asarray(Image.open(detection_run / detections.image.path).convert("RGB")),
        ):
            raise ValueError(
                f"capture {detections.capture_time_ns}: the stereo run's left image differs "
                "from the detector's"
            )
        data = (run_dir / stereo.disparity.path).read_bytes()
        if file_sha256(run_dir / stereo.disparity.path) != stereo.disparity.sha256:
            raise ValueError(f"{stereo.disparity.path}: checksum differs from its record")
        disparity = disp.to_float(disp.decode(data), config.sgbm.min_disparity)
    out = []
    for region in regions:
        if disparity is None:
            sample = DepthSample(status="unresolved", reason=DepthUnresolved.MISSING_STEREO_PAIR)
        else:
            sample = select_sample(disparity, region.detection.box, calibration, config.sampling)
        out.append(
            DepthRegionRecord(
                schema_version=1,
                kind="argus.depth-region",
                run_id=run_id,
                image_id=detections.image_id,
                uav_id=detections.uav_id,
                camera_frame=detections.camera_frame,
                capture_time_ns=detections.capture_time_ns,
                candidate_id=region.candidate_id,
                detection=region.detection,
                left_image=detections.image,
                right_image=stereo.right_image if disparity is not None else None,
                disparity=stereo.disparity if disparity is not None else None,
                calibration_sha256=calibration.sha256,
                config_id=config.config_id,
                config_sha256=config.sha256,
                sample=sample,
                depth_evidence=sample.evidence(config.method_version),
                point_body=_point_body(sample, calibration),
            )
        )
    return out


def judge_run(
    run_dir: Path,
    detection_run: Path,
    config: DepthConfig,
    calibration: StereoCalibration,
    all_regions: bool = False,
) -> dict:
    """The region pass: write ``depth.jsonl`` and ``regions-summary.json`` into a stereo run."""

    run_dir, detection_run = Path(run_dir), Path(detection_run)
    manifest = json.loads((run_dir / "run.json").read_text())
    if manifest["config_sha256"] != config.sha256:
        raise ValueError("the stereo run was made under another depth configuration")
    if manifest["calibration_sha256"] != calibration.sha256:
        raise ValueError("the stereo run was made with another calibration")
    out_path = run_dir / "depth.jsonl"
    if out_path.exists():
        raise FileExistsError(f"{out_path} exists; judge a fresh stereo run")
    detector_run = json.loads((detection_run / "run.json").read_text())
    period = detector_run["config"]["selection"]["period_ns"]
    if period != config.selection.period_ns:
        raise ValueError("the detector and depth selection periods differ")
    stereo = {r.capture_time_ns: r for r in load_jsonl(run_dir / "frames.jsonl", StereoFrameRecord)}
    detections = load_jsonl(detection_run / "detections.jsonl", FrameRecord)
    run_id = uuid.UUID(manifest["run_id"])
    records: list[DepthRegionRecord] = []
    started = time.perf_counter()
    with open(out_path, "w", encoding="utf-8") as handle:
        for frame in sorted(detections, key=lambda r: r.capture_time_ns):
            if frame.status != "processed":
                continue
            for record in judge_frame(
                run_dir,
                stereo.get(frame.capture_time_ns),
                frame,
                detection_run,
                config,
                calibration,
                run_id,
                all_regions,
            ):
                handle.write(record.model_dump_json() + "\n")
                records.append(record)
    summary = summarize_regions(records)
    summary["detection_run"] = str(detection_run)
    summary["detection_config_sha256"] = detector_run["config_sha256"]
    summary["regions_pass_s"] = round(time.perf_counter() - started, 3)
    _write_json(run_dir / "regions-summary.json", summary)
    return summary


def summarize_regions(records: list[DepthRegionRecord]) -> dict:
    status = Counter(r.sample.status for r in records)
    reasons = Counter(r.sample.reason.value for r in records if r.sample.reason)
    depths = [r.sample.depth_m for r in records if r.sample.depth_m is not None]
    return {
        "regions": len(records),
        "resolved": status.get("resolved", 0),
        "unresolved": status.get("unresolved", 0),
        "unresolved_reasons": dict(sorted(reasons.items())),
        "resolved_depth_m": _stats(depths),
    }
