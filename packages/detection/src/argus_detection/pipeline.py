"""Process selected frames into records, and write a run folder.

A run folder (always under the git-ignored ``data/``) holds:

- ``run.json``: the configuration and its hash, model pins and runtime versions, source,
  condition labels, git commit, and at the end the model's runtime facts;
- ``frames/<capture_time_ns>.png``: every processed source image, lossless;
- ``detections.jsonl``: one :class:`FrameRecord` per selected image, in completion order;
- ``summary.json``: counts, missed bins, skips, latency and processing cost.
"""

import json
import os
import resource
import statistics
import subprocess
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from argus_contracts.observations import ArtifactRef
from PIL import Image

from argus_detection.config import DetectorConfig, file_sha256
from argus_detection.model import PersonModel
from argus_detection.postprocess import regions_from_raw
from argus_detection.records import (
    FrameRecord,
    SelectionRef,
    SourceRef,
    Timing,
    image_id,
)
from argus_detection.selection import Selected


@dataclass(frozen=True)
class Frame:
    rgb: np.ndarray
    capture_time_ns: int
    selection: Selected
    source: SourceRef
    received_wall_ns: int


class DropOldestQueue:
    """A bounded hand-off from the frame source to the detector worker.

    When the detector falls behind, the oldest pending frame is dropped (and reported as
    skipped), so latency stays bounded and the newest selected image is processed.
    """

    def __init__(self, max_pending: int) -> None:
        self._items: deque = deque()
        self._max = max_pending
        self._cond = threading.Condition()
        self._closed = False

    def put(self, item):
        """Enqueue ``item``; return the item dropped to make room, if any."""

        with self._cond:
            if self._closed:
                raise RuntimeError("queue is closed")
            dropped = self._items.popleft() if len(self._items) >= self._max else None
            self._items.append(item)
            self._cond.notify()
            return dropped

    def get(self):
        """Block for the next item; None once closed and drained."""

        with self._cond:
            while not self._items and not self._closed:
                self._cond.wait()
            return self._items.popleft() if self._items else None

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._cond.notify_all()


def git_state() -> dict:
    here = Path(__file__).resolve().parent
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=here, capture_output=True, text=True, check=True
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain"], cwd=here, capture_output=True, text=True, check=True
        ).stdout.strip()
        return {"commit": commit, "dirty": bool(dirty)}
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "dirty": None}


class RunWriter:
    def __init__(
        self,
        out_dir: Path,
        config: DetectorConfig,
        config_path: Path,
        manifest: dict,
    ) -> None:
        self.out_dir = Path(out_dir)
        if self.out_dir.exists() and any(self.out_dir.iterdir()):
            raise FileExistsError(f"{self.out_dir} already holds a run; choose a new folder")
        (self.out_dir / "frames").mkdir(parents=True, exist_ok=True)
        self.run_id = uuid.uuid4()
        self.config = config
        self._lock = threading.Lock()
        self.records: list[FrameRecord] = []
        self.started_wall_ns = time.time_ns()
        self._cpu_start = os.times()
        self.manifest = {
            "run_id": str(self.run_id),
            "started_at_wall_ns": self.started_wall_ns,
            "config_path": str(config_path),
            "config_sha256": config.sha256,
            "preprocessing_sha256": config.preprocessing_sha256,
            "config": config.model_dump(mode="json"),
            "git": git_state(),
            **manifest,
        }
        self._write_json("run.json", self.manifest)
        self._jsonl = open(self.out_dir / "detections.jsonl", "a", encoding="utf-8")

    def _write_json(self, name: str, data: dict) -> None:
        path = self.out_dir / name
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
        tmp.replace(path)

    def write(self, record: FrameRecord) -> None:
        with self._lock:
            self._jsonl.write(record.model_dump_json() + "\n")
            self._jsonl.flush()
            self.records.append(record)

    def close(self, source_stats: dict, model_facts: dict) -> dict:
        self._jsonl.close()
        finished = time.time_ns()
        cpu_end = os.times()
        wall_s = (finished - self.started_wall_ns) / 1e9
        cpu_s = (cpu_end.user - self._cpu_start.user) + (cpu_end.system - self._cpu_start.system)
        summary = summarize(self.records, self.config)
        summary["source"] = source_stats
        summary["process"] = {
            "wall_s": round(wall_s, 3),
            "cpu_mean_pct_of_one_core": round(100 * cpu_s / wall_s, 1) if wall_s > 0 else None,
            "max_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
        }
        self.manifest["finished_at_wall_ns"] = finished
        self.manifest["model"] = model_facts
        self._write_json("run.json", self.manifest)
        self._write_json("summary.json", summary)
        return summary


class FrameProcessor:
    def __init__(
        self,
        config: DetectorConfig,
        model: PersonModel,
        writer: RunWriter,
        uav_id: str,
        camera_frame: str,
    ) -> None:
        self.config = config
        self.model = model
        self.writer = writer
        self.uav_id = uav_id
        self.camera_frame = camera_frame

    def _base(self, frame: Frame) -> dict:
        # The configured size: process() refuses any image that differs from it.
        width, height = self.config.input.width_px, self.config.input.height_px
        return {
            "schema_version": 1,
            "kind": "argus.detection-frame",
            "run_id": self.writer.run_id,
            "image_id": image_id(self.uav_id, self.camera_frame, frame.capture_time_ns),
            "uav_id": self.uav_id,
            "camera_frame": self.camera_frame,
            "capture_time_ns": frame.capture_time_ns,
            "source": frame.source,
            "selection": SelectionRef(
                policy=self.config.selection.policy,
                period_ns=self.config.selection.period_ns,
                bin_index=frame.selection.bin_index,
                offset_ns=frame.selection.offset_ns,
                missed_bins_before=len(frame.selection.missed_bins),
            ),
            "image_width_px": width,
            "image_height_px": height,
            "config_id": self.config.config_id,
            "config_sha256": self.config.sha256,
        }

    def skip(self, frame: Frame, reason: str) -> FrameRecord:
        record = FrameRecord(
            **self._base(frame),
            status="skipped",
            reason=reason,
            timing=Timing(received_wall_ns=frame.received_wall_ns, finished_wall_ns=time.time_ns()),
        )
        self.writer.write(record)
        return record

    def process(self, frame: Frame) -> FrameRecord:
        started = time.time_ns()
        base = self._base(frame)
        spec = self.config.input
        try:
            if frame.rgb.shape != (spec.height_px, spec.width_px, 3) or frame.rgb.dtype != np.uint8:
                raise ValueError(
                    f"expected a {spec.width_px}x{spec.height_px} rgb8 image, got "
                    f"{frame.rgb.shape} {frame.rgb.dtype}"
                )
            relative = f"frames/{frame.capture_time_ns}.png"
            path = self.writer.out_dir / relative
            write_start = time.perf_counter()
            Image.fromarray(frame.rgb).save(path, format="PNG", compress_level=1)
            digest = file_sha256(path)
            write_ms = (time.perf_counter() - write_start) * 1e3
            artifact = ArtifactRef(path=relative, sha256=digest, media_type="image/png")
            raw = self.model.predict(frame.rgb)
            post_start = time.perf_counter()
            regions, degenerate = regions_from_raw(
                raw, spec.width_px, spec.height_px, self.config, digest
            )
            post_ms = (time.perf_counter() - post_start) * 1e3
            record = FrameRecord(
                **base,
                status="processed",
                image=artifact,
                regions=regions,
                degenerate_regions=degenerate,
                timing=Timing(
                    received_wall_ns=frame.received_wall_ns,
                    started_wall_ns=started,
                    finished_wall_ns=time.time_ns(),
                    image_write_ms=write_ms,
                    preprocess_ms=raw.preprocess_ms,
                    inference_ms=raw.inference_ms,
                    postprocess_ms=post_ms,
                ),
            )
        except Exception as error:  # noqa: BLE001 - every failure is retained as a record
            record = FrameRecord(
                **base,
                status="failed",
                reason=f"{type(error).__name__}: {error}"[:500],
                timing=Timing(
                    received_wall_ns=frame.received_wall_ns,
                    started_wall_ns=started,
                    finished_wall_ns=time.time_ns(),
                ),
            )
        self.writer.write(record)
        return record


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


def summarize(records: list[FrameRecord], config: DetectorConfig) -> dict:
    by_status = {"processed": 0, "skipped": 0, "failed": 0}
    for record in records:
        by_status[record.status] += 1
    processed = [r for r in records if r.status == "processed"]
    with_candidates = [r for r in processed if any(region.candidate for region in r.regions)]
    times = sorted(r.capture_time_ns for r in records)
    sim_span_s = (times[-1] - times[0]) / 1e9 if len(times) > 1 else 0.0
    finished = sorted(r.timing.finished_wall_ns for r in processed if r.timing.finished_wall_ns)
    wall_span_s = (finished[-1] - finished[0]) / 1e9 if len(finished) > 1 else 0.0
    return {
        "config_id": config.config_id,
        "config_sha256": config.sha256,
        "selected": len(records),
        "status": by_status,
        "missed_bins": sum(r.selection.missed_bins_before for r in records),
        "selection_offset_ms": _stats([r.selection.offset_ns / 1e6 for r in records]),
        "images_with_candidates": len(with_candidates),
        "images_without_candidates": len(processed) - len(with_candidates),
        "candidates": sum(1 for r in processed for region in r.regions if region.candidate),
        "regions_retained": sum(len(r.regions) for r in processed),
        "sim_span_s": round(sim_span_s, 3),
        "selected_per_sim_s": round((len(records) - 1) / sim_span_s, 3) if sim_span_s else None,
        "processed_per_wall_s": round((len(finished) - 1) / wall_span_s, 3)
        if wall_span_s
        else None,
        **{
            f"{name}_ms": _stats(
                [v for r in processed if (v := getattr(r.timing, f"{name}_ms")) is not None]
            )
            for name in ("latency", "inference", "preprocess", "image_write")
        },
        "failures": [r.reason for r in records if r.status == "failed"][:20],
    }
