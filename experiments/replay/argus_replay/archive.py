"""Raw recording archives: seal (index + checksummed manifest), verify with explicit refusals.

Layout (always outside Git, e.g. under the git-ignored data/):

    <archive>/manifest.json         identities, provenance, allowlist, streams, file checksums
    <archive>/calibration.json      the rig calibration the recording was made with
    <archive>/bag/                  the rosbag2 MCAP recording (metadata.yaml, *.mcap)
    <archive>/index.jsonl           one line per message: capture key, stamp, hash, offsets
    <archive>/sentinel/             optional low-rate /clock + IMU bag for post-stop diagnostics
    <archive>/logs/                 recorder logs
    <archive>/record-attempt.{json,md}   the recording attempt result and its acceptance checks
    <archive>/replays/<attempt>/    replay attempt results (never part of the sealed set)
    <archive>/assessments/          earlier record-attempt results after a re-assessment
    <archive>/extensions/           reserved for later image-local cache evidence (unsealed)

Every sealed file is listed in the manifest with its SHA-256 and size. A capture key
``<recording_id>/<stream>/<seq>`` names each message for its lifetime; the source timestamp and
payload hash travel with it, so identical replays can be proven identical.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from . import cdr
from .inputs import Inputs, check_against_calibration, forbidden, sha256_file
from .mcap import ChunkRef, McapError, McapReader

MANIFEST_SCHEMA = "argus-raw-recording/v1"
UNSEALED = {"manifest.json", "record-attempt.json", "record-attempt.md"}
UNSEALED_DIRS = {"replays", "assessments", "extensions"}
EXTENSIONS = {
    "dir": "extensions",
    "reserved_for": "image-local detector/depth/VLM cache evidence (M3-CON01), keyed by capture "
    "key; never SLAM-derived poses, world coordinates or associations",
    "sealed": False,
    "entries": {},
}
"""An extension point only: later caches attach beside the raw recording without changing its
seal, so the raw replay gate never waits for them."""
REPO = Path(__file__).resolve().parents[3]
CONFIG_FILES = {
    "rig": "simulation/rigs/stereo-v1.json",
    "stereo_bridge": "simulation/configs/gz_bridge_stereo.yaml",
    "clock_bridge": "simulation/configs/gz_bridge_clock.yaml",
    "model_calibration": "simulation/models/x500_stereo/calibration.json",
}


class Refused(Exception):
    """An archive the tooling must not use, with machine-readable refusal codes."""

    def __init__(self, refusals: list[dict]) -> None:
        self.refusals = refusals
        super().__init__("; ".join(f"{r['code']}: {r['detail']}" for r in refusals))


def refusal(code: str, detail: str) -> dict:
    return {"code": code, "detail": detail}


@dataclass
class IndexEntry:
    key: str
    stream: str
    seq: int
    stamp_ns: int
    recv_ns: int
    pub_ns: int
    sha256: str
    size: int
    file: str
    offset: int
    """File offset of the payload, or its offset inside the decompressed chunk below."""
    chunk_offset: int = -1
    """For a compressed chunk: file offset and on-disk length of its records, decompressed size."""
    chunk_length: int = 0
    chunk_size: int = 0
    compression: str = ""

    def chunk(self) -> ChunkRef | None:
        if not self.compression:
            return None
        return ChunkRef(self.chunk_offset, self.chunk_length, self.chunk_size, self.compression)

    def as_json(self) -> str:
        return json.dumps(self.__dict__, separators=(",", ":"))


@dataclass
class ScanResult:
    entries: list[IndexEntry] = field(default_factory=list)
    streams: dict[str, dict] = field(default_factory=dict)
    camera_info: dict[str, list[dict]] = field(default_factory=dict)
    image_formats: dict[str, set] = field(default_factory=dict)
    frame_ids: dict[str, set] = field(default_factory=dict)
    refusals: list[dict] = field(default_factory=list)


def bag_files(archive: Path) -> list[Path]:
    return sorted((archive / "bag").glob("*.mcap"))


def scan_bag(archive: Path, recording_id: str, inputs: Inputs) -> ScanResult:
    """Read every message once: allowlist, schema, stamps, hashes and the capture index."""

    result = ScanResult()
    by_topic = inputs.by_topic()
    seqs: dict[str, int] = {}
    files = bag_files(archive)
    if not files:
        result.refusals.append(refusal("bag_missing", "no MCAP file under bag/"))
        return result
    for path in files:
        reader = McapReader(path)
        rel = str(path.relative_to(archive))
        try:
            for msg in reader.messages():
                topic = msg.channel.topic
                stream = by_topic.get(topic)
                if stream is None:
                    result.refusals.append(
                        refusal("unexpected_topic", f"{topic} is not in the input allowlist")
                    )
                    continue
                if msg.channel.schema_name != stream.type:
                    result.refusals.append(
                        refusal(
                            "unexpected_type",
                            f"{topic} is {msg.channel.schema_name}, allowlist says {stream.type}",
                        )
                    )
                    continue
                try:
                    stamp = cdr.stamp_ns(msg.data, stream.stamp)
                    if stream.role == "stereo_image":
                        info = cdr.image_info(msg.data)
                        result.image_formats.setdefault(stream.stream, set()).add(
                            (info["encoding"], info["width"], info["height"])
                        )
                        result.frame_ids.setdefault(stream.stream, set()).add(info["frame_id"])
                    elif stream.role == "calibration":
                        info = cdr.camera_info(msg.data)
                        seen = result.camera_info.setdefault(stream.stream, [])
                        compact = {k: info[k] for k in ("width", "height", "k", "d", "frame_id")}
                        if compact not in seen:
                            seen.append(compact)
                    elif stream.stamp == "header":
                        result.frame_ids.setdefault(stream.stream, set()).add(
                            cdr.header(msg.data)[1]
                        )
                except cdr.CdrError as error:
                    result.refusals.append(
                        refusal("payload_corrupt", f"{topic} message {msg.sequence}: {error}")
                    )
                    continue
                seq = seqs.get(stream.stream, 0)
                seqs[stream.stream] = seq + 1
                entry = IndexEntry(
                    key=f"{recording_id}/{stream.stream}/{seq:08d}",
                    stream=stream.stream,
                    seq=seq,
                    stamp_ns=stamp,
                    recv_ns=msg.log_time,
                    pub_ns=msg.publish_time,
                    sha256=hashlib.sha256(msg.data).hexdigest(),
                    size=len(msg.data),
                    file=rel,
                    offset=msg.data_offset,
                    **(
                        {
                            "chunk_offset": msg.chunk.offset,
                            "chunk_length": msg.chunk.length,
                            "chunk_size": msg.chunk.size,
                            "compression": msg.chunk.compression,
                        }
                        if msg.chunk
                        else {}
                    ),
                )
                result.entries.append(entry)
                s = result.streams.setdefault(
                    stream.stream,
                    {
                        "topic": stream.topic,
                        "count": 0,
                        "bytes": 0,
                        "first_stamp_ns": stamp,
                        "last_stamp_ns": stamp,
                        "first_recv_ns": msg.log_time,
                        "last_recv_ns": msg.log_time,
                    },
                )
                s["count"] += 1
                s["bytes"] += len(msg.data)
                s["first_stamp_ns"] = min(s["first_stamp_ns"], stamp)
                s["last_stamp_ns"] = max(s["last_stamp_ns"], stamp)
                s["first_recv_ns"] = min(s["first_recv_ns"], msg.log_time)
                s["last_recv_ns"] = max(s["last_recv_ns"], msg.log_time)
        except McapError as error:
            result.refusals.append(refusal("bag_corrupt", f"{rel}: {error}"))
    return result


def calibration_problems(scan: ScanResult, calibration: dict) -> list[dict]:
    """camera_info and image frames must agree with calibration.json."""

    problems = []
    cams = calibration.get("cameras", {})
    frames = calibration.get("frames", {})
    for side in ("left", "right"):
        cam = cams.get(side)
        infos = scan.camera_info.get(f"{side}_camera_info", [])
        if cam is None:
            problems.append(
                refusal("calibration_missing", f"calibration.json has no {side} camera")
            )
            continue
        for info in infos:
            k = info["k"]
            expected = (cam["fx_px"], cam["fy_px"], cam["cx_px"], cam["cy_px"])
            got = (k[0], k[4], k[2], k[5])
            if any(abs(a - b) > 0.5 for a, b in zip(got, expected, strict=True)) or (
                info["width"],
                info["height"],
            ) != (cam["width_px"], cam["height_px"]):
                problems.append(
                    refusal(
                        "calibration_mismatch",
                        f"{side} camera_info K/size {got} {info['width']}x{info['height']} "
                        f"differs from calibration.json",
                    )
                )
        frame = frames.get(side)
        for stream in (f"{side}_image",):
            ids = scan.frame_ids.get(stream, set())
            if frame and ids and ids != {frame}:
                problems.append(
                    refusal("calibration_mismatch", f"{stream} frame ids {sorted(ids)} != {frame}")
                )
    imu_ids = scan.frame_ids.get("imu", set())
    if frames.get("imu") and imu_ids and imu_ids != {frames["imu"]}:
        problems.append(
            refusal("calibration_mismatch", f"imu frame ids {sorted(imu_ids)} != {frames['imu']}")
        )
    return problems


def sealed_files(archive: Path) -> Iterator[Path]:
    for path in sorted(archive.rglob("*")):
        rel = path.relative_to(archive)
        if path.is_dir() or rel.parts[0] in UNSEALED_DIRS or str(rel) in UNSEALED:
            continue
        yield path


def git_state() -> dict:
    def run(*args: str) -> str:
        try:
            return subprocess.run(
                ["git", "-C", str(REPO), *args], capture_output=True, text=True, timeout=10
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""

    commit = run("rev-parse", "HEAD")
    dirty = bool(run("status", "--porcelain", "--untracked-files=no"))
    return {"commit": commit or None, "dirty": dirty}


def config_hashes() -> dict:
    out = {}
    for name, rel in CONFIG_FILES.items():
        path = REPO / rel
        out[name] = {"path": rel, "sha256": sha256_file(path) if path.exists() else None}
    return out


def read_env_txt(run: Path | None) -> dict:
    if run is None or not (run / "env.txt").exists():
        return {}
    out = {}
    for line in (run / "env.txt").read_text().splitlines():
        key, sep, value = line.partition("=")
        if sep:
            out[key.strip()] = value.strip()
    return out


def seal(
    archive: Path, recording: dict, inputs: Inputs, evaluator_truth_sha256: str | None = None
) -> dict:
    """Index the bag and write manifest.json. Raises Refused if the recording is unusable.

    ``evaluator_truth_sha256``: the hash of the evaluator-only true path written beside the
    archive (M2-EVL01, #100). The manifest keeps only the hash, never the sidecar or its path.
    """

    calibration_path = archive / "calibration.json"
    if not calibration_path.exists():
        raise Refused([refusal("calibration_missing", "calibration.json is missing")])
    calibration = json.loads(calibration_path.read_text())
    problems = [
        refusal("calibration_mismatch", p) for p in check_against_calibration(inputs, calibration)
    ]
    scan = scan_bag(archive, recording["recording_id"], inputs)
    refusals = problems + scan.refusals + calibration_problems(scan, calibration)
    index_path = archive / "index.jsonl"
    with index_path.open("w") as f:
        for entry in scan.entries:
            f.write(entry.as_json() + "\n")
    missing = [s.stream for s in inputs.streams if s.required and s.stream not in scan.streams]
    refusals += [refusal("missing_required_input", f"no messages on {m}") for m in missing]
    manifest = {
        "schema": MANIFEST_SCHEMA,
        **recording,
        "rig_id": calibration.get("rig_id"),
        "calibration": {
            "file": "calibration.json",
            "sha256": sha256_file(calibration_path),
            "rig_sha256": calibration.get("rig_sha256"),
            "frames": calibration.get("frames"),
        },
        "inputs": inputs.as_dict(),
        "evaluator_truth": {
            "excluded": True,
            "how": "only allowlisted topics are recorded and replayed; topics matching the "
            "forbidden patterns (simulator poses, ground truth, flight inputs) are refused",
        }
        | (
            {"sidecar_sha256": evaluator_truth_sha256} if evaluator_truth_sha256 is not None else {}
        ),
        "config_hashes": config_hashes(),
        "extensions": EXTENSIONS,
        "tool": {"argus": git_state(), "python": platform.python_version()},
        "streams": scan.streams,
        "image_formats": {k: sorted(map(list, v)) for k, v in scan.image_formats.items()},
        "frame_ids": {k: sorted(v) for k, v in scan.frame_ids.items()},
        "camera_info": scan.camera_info,
        "index": {
            "file": "index.jsonl",
            "messages": len(scan.entries),
            "sha256": sha256_file(index_path),
        },
        "files": {
            str(p.relative_to(archive)): {"sha256": sha256_file(p), "bytes": p.stat().st_size}
            for p in sealed_files(archive)
        },
        "seal_refusals": refusals,
    }
    write_json(archive / "manifest.json", manifest)
    if refusals:
        raise Refused(refusals)
    return manifest


def write_json(path: Path, doc: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(doc, indent=2, sort_keys=False) + "\n")
    os.replace(tmp, path)


def load_manifest(archive: Path) -> dict:
    path = archive / "manifest.json"
    if not path.exists():
        raise Refused([refusal("manifest_missing", f"{path} does not exist")])
    try:
        manifest = json.loads(path.read_text())
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise Refused([refusal("manifest_corrupt", str(error))]) from error
    if manifest.get("schema") != MANIFEST_SCHEMA:
        raise Refused([refusal("manifest_corrupt", f"unknown schema {manifest.get('schema')!r}")])
    return manifest


def read_index(archive: Path) -> list[IndexEntry]:
    entries = []
    with (archive / "index.jsonl").open() as f:
        for line in f:
            entries.append(IndexEntry(**json.loads(line)))
    return entries


PRUNED = "pruned.json"


def replays_compared(archive: Path, manifest: dict) -> bool:
    """A passing comparison of this recording's replays exists; it needs two completed 1x
    replays with identical identities, hashes and stamps (consumer.compare_attempts)."""

    for path in (archive / "replays").glob("*/comparison.json"):
        try:
            c = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if c.get("passed") is True and c.get("recording_id") == manifest.get("recording_id"):
            return True
    return False


def prune(archive: Path, reason: str) -> dict:
    """Delete a checked archive's bag files and keep its evidence.

    An accepted recording must first have two replays and a passing comparison (the 2026-12-05
    retention decision); a failed recording may be pruned once assessed.

    The manifest, index, calibration, attempt results, replay results and sentinel stay. Each
    deleted file is listed with its sealed size and hash, so the record still says exactly what
    was recorded. A pruned archive is refused by ``verify`` and ``replay`` (``bag_pruned``)."""

    archive = Path(archive)
    manifest = load_manifest(archive)
    attempt_path = archive / "record-attempt.json"
    if not attempt_path.exists():
        raise Refused([refusal("not_assessed", "prune only an assessed recording")])
    attempt = json.loads(attempt_path.read_text(encoding="utf-8"))
    if attempt.get("verdict") == "accepted" and not replays_compared(archive, manifest):
        raise Refused(
            [
                refusal(
                    "not_replayed",
                    "an accepted recording is pruned only after two replays and a passing "
                    "comparison (replays/*/comparison.json)",
                )
            ]
        )
    sealed = manifest.get("files", {})
    deleted = []
    for path in sorted((archive / "bag").glob("*.mcap")):
        rel = str(path.relative_to(archive))
        meta = sealed.get(rel, {})
        deleted.append(
            {
                "file": rel,
                "bytes": path.stat().st_size,
                "sealed_bytes": meta.get("bytes"),
                "sealed_sha256": meta.get("sha256"),
            }
        )
        path.unlink()
    record = {
        "pruned_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "reason": reason,
        "deleted": deleted,
        "kept": sorted(str(p.relative_to(archive)) for p in archive.rglob("*") if p.is_file()),
    }
    (archive / PRUNED).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


def verify(archive: Path) -> dict:
    """Integrity, completeness and calibration checks. Never raises for a bad archive."""

    archive = Path(archive)
    report: dict = {"archive": str(archive), "refusals": [], "checked": []}
    try:
        manifest = load_manifest(archive)
    except Refused as error:
        return report | {"ok": False, "refusals": error.refusals}
    if (archive / PRUNED).exists():
        pruned = json.loads((archive / PRUNED).read_text(encoding="utf-8"))
        files = ", ".join(d["file"] for d in pruned.get("deleted", []))
        detail = f"bag deleted {pruned.get('pruned_utc')} ({files}): {pruned.get('reason')}"
        return report | {"ok": False, "refusals": [refusal("bag_pruned", detail)]}
    refusals = report["refusals"]
    refusals += manifest.get("seal_refusals", [])
    try:
        inputs = Inputs.from_dict(manifest["inputs"])
    except (KeyError, ValueError) as error:
        refusals.append(refusal("inputs_invalid", str(error)))
        return report | {"ok": False}
    files = manifest.get("files", {})
    if "calibration.json" not in files or not (archive / "calibration.json").exists():
        refusals.append(refusal("calibration_missing", "calibration.json is missing"))
    for rel, meta in files.items():
        path = archive / rel
        if not path.exists():
            refusals.append(refusal("file_missing", rel))
        elif path.stat().st_size != meta["bytes"]:
            refusals.append(
                refusal("file_incomplete", f"{rel}: {path.stat().st_size} != {meta['bytes']} bytes")
            )
        elif sha256_file(path) != meta["sha256"]:
            refusals.append(refusal("file_hash_mismatch", rel))
    report["checked"].append(f"{len(files)} sealed files hashed")
    for path in sealed_files(archive):
        rel = str(path.relative_to(archive))
        if rel not in files:
            refusals.append(refusal("unexpected_file", rel))
    if not (archive / "bag" / "metadata.yaml").exists():
        refusals.append(
            refusal("bag_incomplete", "bag/metadata.yaml is missing: the recorder did not finish")
        )
    for s in inputs.streams:
        if (p := forbidden(s.topic, inputs.forbidden_record)) is not None:
            refusals.append(refusal("forbidden_topic", f"{s.topic} matches {p!r}"))
    for s in inputs.streams:
        if s.required and manifest.get("streams", {}).get(s.stream, {}).get("count", 0) == 0:
            refusals.append(refusal("missing_required_input", f"no messages on {s.stream}"))
    if refusals:
        return report | {"ok": False, "refusals": _dedupe(refusals)}
    # The files are intact; rescan the bag so the index provably describes it.
    scan = scan_bag(archive, manifest["recording_id"], inputs)
    refusals += scan.refusals
    if (archive / "calibration.json").exists():
        refusals += calibration_problems(
            scan, json.loads((archive / "calibration.json").read_text())
        )
    index = read_index(archive)
    if [e.__dict__ for e in index] != [e.__dict__ for e in scan.entries]:
        refusals.append(refusal("index_mismatch", "index.jsonl does not describe the bag"))
    report["checked"].append(f"{len(scan.entries)} messages rescanned against the index")
    report["recording"] = recording_status(archive)
    return report | {"ok": not refusals, "refusals": _dedupe(refusals)}


def _dedupe(refusals: list[dict]) -> list[dict]:
    out = []
    for r in refusals:
        if r not in out:
            out.append(r)
    return out


def recording_status(archive: Path) -> dict:
    """The recording attempt's verdict: only an accepted recording is a replay input."""

    path = archive / "record-attempt.json"
    if not path.exists():
        return {"verdict": "unknown", "reason": "record-attempt.json is missing"}
    try:
        attempt = json.loads(path.read_text())
    except json.JSONDecodeError:
        return {"verdict": "unknown", "reason": "record-attempt.json is unreadable"}
    return {
        "verdict": attempt.get("verdict", "unknown"),
        "reasons": attempt.get("reasons", []),
        "attempt_id": attempt.get("attempt_id"),
        "derived_fault": attempt.get("derived_fault"),
    }
