"""The evaluator-only true path of a recording, sealed beside it, never inside it (M2-EVL01, #100).

``record --with-truth`` calls :func:`write` once the capture has stopped. It reads the PX4 flight
logs of the recorded SITL run and writes, outside the archive::

    <data>/evaluation/truth/<recording>/true-path.jsonl      the simulator's true path
    <data>/evaluation/truth/<recording>/px4-reference.jsonl  PX4's own estimate ("reference")
    <data>/evaluation/truth/<recording>/true-path.json       what, from where, frames, hashes

The archive manifest keeps only the SHA-256 of ``true-path.json`` (which lists the hashes of the
two data files), so a scorer can prove which recording a sidecar belongs to without the archive
carrying any truth. The files are made read-only.

**Where the true path comes from.** PX4 v1.17's Gazebo bridge subscribes to the world's pose
topic only to republish the vehicle model's pose for logging: ``vehicle_local_position_groundtruth``
(position, world axes in NED) and ``vehicle_attitude_groundtruth`` (FRD body in NED), stamped
with PX4's clock, which lockstep sets from Gazebo's simulation clock. The logger records both
in SITL (~50 Hz). Reading them from the flight log adds no subscriber and no load during the
flight. They never reach ROS, DDS or the recording.

**Isolation.** This is the only module of the replay package that names simulator truth or the
sidecar. Only the recorder calls it; replay, verify, the SLAM adapters and every runtime package
never read the sidecar, and only the #100 scorer does (static guard tests). PX4's estimate is
stored as a labelled reference, not truth.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import time
from datetime import UTC, datetime
from pathlib import Path

from .ulog import ULogError, read_ulog

SCHEMA = "argus-true-path/v1"
MANIFEST = "true-path.json"
PATH_FILE = "true-path.jsonl"
REFERENCE_FILE = "px4-reference.jsonl"
TRUTH_POSITION = "vehicle_local_position_groundtruth"
TRUTH_ATTITUDE = "vehicle_attitude_groundtruth"
PX4_POSITION = "vehicle_local_position"
PX4_ATTITUDE = "vehicle_attitude"
TOPICS = (TRUTH_POSITION, TRUTH_ATTITUDE, PX4_POSITION, PX4_ATTITUDE)
ATTITUDE_PAIRING_US = 20_000
"""An attitude sample is joined to a position sample at most 20 ms away (PX4 estimate only;
the true pose's position and attitude share one stamp)."""
STABLE_S = 2.0
STABLE_WAIT_S = 30.0


class TruthError(Exception):
    """The true path could not be written; the recording keeps the reason."""


def default_root(archive: Path) -> Path:
    """``<data>/replay/<name>`` → ``<data>/evaluation/truth``; anything else needs an explicit root."""

    archive = Path(archive).resolve()
    if archive.parent.name != "replay":
        raise TruthError(f"{archive}: not under a replay/ folder; give the sidecar root explicitly")
    return archive.parent.parent / "evaluation" / "truth"


def sidecar_dir(archive: Path, root: Path | None = None) -> Path:
    return Path(root or default_root(archive)).resolve() / Path(archive).name


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return "sha256:" + h.hexdigest()


def _wait_stable(paths: list[Path], stable_s: float, wait_s: float) -> None:
    """PX4 closes its flight log at disarm; wait until no log grows for ``stable_s``."""

    deadline = time.monotonic() + wait_s
    last = None
    since = time.monotonic()
    while time.monotonic() < deadline:
        sizes = [p.stat().st_size if p.exists() else -1 for p in paths]
        if sizes != last:
            last, since = sizes, time.monotonic()
        elif time.monotonic() - since >= stable_s:
            return
        time.sleep(0.2)


def _q(sample: dict) -> list[float] | None:
    q = sample.get("q")
    if not q or len(q) != 4 or not any(q):
        return None
    return [float(c) for c in q]  # w, x, y, z as PX4 logs it


def _nearest(times: list[int], items: list[dict], t: int, within: int) -> dict | None:
    import bisect

    i = bisect.bisect_left(times, t)
    best = None
    for j in (i - 1, i):
        if 0 <= j < len(items) and abs(times[j] - t) <= within:
            if best is None or abs(times[j] - t) < abs(times[best] - t):
                best = j
    return None if best is None else items[best]


def extract(ulogs: list[Path]) -> dict:
    """The true path, PX4's estimate and their geodetic references from the flight logs."""

    truth_pos: dict[int, dict] = {}
    truth_att: dict[int, dict] = {}
    est_pos: dict[int, dict] = {}
    est_att: dict[int, dict] = {}
    sources = []
    for path in ulogs:
        try:
            log = read_ulog(path, TOPICS)
        except (ULogError, OSError, ValueError) as error:
            sources.append({"ulog": path.name, "error": str(error)})
            continue
        counts = {t: len(log.data.get(t, [])) for t in TOPICS}
        sources.append(
            {"ulog": path.name, "sha256": _sha256(path), "bytes": path.stat().st_size} | counts
        )
        for s in log.data.get(TRUTH_POSITION, []):
            truth_pos[int(s["timestamp"])] = s
        for s in log.data.get(TRUTH_ATTITUDE, []):
            truth_att[int(s["timestamp"])] = s
        for s in log.data.get(PX4_POSITION, []):
            est_pos[int(s["timestamp"])] = s
        for s in log.data.get(PX4_ATTITUDE, []):
            est_att[int(s["timestamp"])] = s
    if not truth_pos:
        raise TruthError(
            f"no {TRUTH_POSITION} samples in {len(ulogs)} flight log(s): "
            + ", ".join(p.name for p in ulogs)
        )
    path_lines = []
    for t in sorted(truth_pos):
        s = truth_pos[t]
        att = truth_att.get(t)
        path_lines.append(
            {
                "t_us": t,
                "ned_m": [float(s["x"]), float(s["y"]), float(s["z"])],
                "q_ned_frd_wxyz": _q(att) if att else None,
            }
        )
    att_times = sorted(est_att)
    att_items = [est_att[t] for t in att_times]
    ref_lines = []
    for t in sorted(est_pos):
        s = est_pos[t]
        att = _nearest(att_times, att_items, t, ATTITUDE_PAIRING_US)
        ref_lines.append(
            {
                "t_us": t,
                "ned_m": [float(s["x"]), float(s["y"]), float(s["z"])],
                "heading_rad": float(s["heading"]),
                "xy_valid": bool(s["xy_valid"]),
                "z_valid": bool(s["z_valid"]),
                "xy_reset_counter": int(s.get("xy_reset_counter", 0)),
                "z_reset_counter": int(s.get("z_reset_counter", 0)),
                "q_ned_frd_wxyz": _q(att) if att else None,
            }
        )
    return {
        "path": path_lines,
        "reference": ref_lines,
        "truth_geodetic": _truth_reference(truth_pos),
        "px4_local_origin": _px4_origin(est_pos),
        "sources": sources,
    }


def _truth_reference(samples: dict[int, dict]) -> dict | None:
    """The simulator's geodetic reference: the vehicle's first NavSat fix and where it was then.

    The true positions are world coordinates; ``ref_*`` is the geodetic position the bridge
    initialized from the vehicle's first NavSat message, at ``ref_timestamp``.
    """

    ordered = [samples[t] for t in sorted(samples)]
    refd = [s for s in ordered if s.get("ref_timestamp") and _finite(s.get("ref_lat"))]
    if not refd:
        return None
    s = refd[0]
    ref_t = int(s["ref_timestamp"])
    at = min(ordered, key=lambda x: abs(int(x["timestamp"]) - ref_t))
    return {
        "lat_deg": float(s["ref_lat"]),
        "lon_deg": float(s["ref_lon"]),
        "alt_m": float(s["ref_alt"]),
        "ref_timestamp_us": ref_t,
        "vehicle_ned_m_at_reference": [float(at["x"]), float(at["y"]), float(at["z"])],
        "vehicle_sample_age_us": abs(int(at["timestamp"]) - ref_t),
    }


def _px4_origin(samples: dict[int, dict]) -> dict | None:
    """PX4's local-position origin, which defines the mission frame, and whether it moved."""

    origins = []
    for t in sorted(samples):
        s = samples[t]
        if not (s.get("xy_global") and _finite(s.get("ref_lat"))):
            continue
        key = (float(s["ref_lat"]), float(s["ref_lon"]), float(s["ref_alt"]))
        if not origins or origins[-1]["key"] != key:
            origins.append({"key": key, "from_us": t, "ref_timestamp_us": int(s["ref_timestamp"])})
    if not origins:
        return None
    first = origins[0]
    return {
        "lat_deg": first["key"][0],
        "lon_deg": first["key"][1],
        "alt_m": first["key"][2],
        "ref_timestamp_us": first["ref_timestamp_us"],
        "changes": [
            {
                "from_us": o["from_us"],
                "lat_deg": o["key"][0],
                "lon_deg": o["key"][1],
                "alt_m": o["key"][2],
            }
            for o in origins[1:]
        ],
    }


def _finite(v) -> bool:
    try:
        return v is not None and float(v) == float(v) and abs(float(v)) != float("inf")
    except (TypeError, ValueError):
        return False


def write(
    archive: Path,
    recording_id: str,
    ulogs: list[Path],
    root: Path | None = None,
    stable_s: float = STABLE_S,
    wait_s: float = STABLE_WAIT_S,
) -> dict:
    """Write and seal the sidecar; returns its summary with ``sha256`` (of ``true-path.json``).

    The summary goes into the recording attempt, so it names no path: the archive keeps only
    the hash.
    """

    archive = Path(archive).resolve()
    out = sidecar_dir(archive, root)
    if archive == out or archive in out.parents:
        raise TruthError(f"{out} lies inside the archive; the true path never does")
    if out.exists():
        raise TruthError(f"{out} exists; a sidecar is never overwritten")
    if not ulogs:
        raise TruthError("no PX4 flight log was written during the capture")
    _wait_stable(ulogs, stable_s, wait_s)
    data = extract(ulogs)
    out.mkdir(parents=True)
    files = {}
    for name, lines in ((PATH_FILE, data["path"]), (REFERENCE_FILE, data["reference"])):
        p = out / name
        with p.open("w") as f:
            for line in lines:
                f.write(json.dumps(line, separators=(",", ":")) + "\n")
        files[name] = {"sha256": _sha256(p), "bytes": p.stat().st_size, "lines": len(lines)}
    times = [s["t_us"] for s in data["path"]]
    manifest = {
        "schema": SCHEMA,
        "evaluator_only": True,
        "note": "M2-EVL01 (#100): the simulator's true path of this recording, for the #100 "
        "scorer only. Never a replay, SLAM, alignment or runtime input.",
        "recording_id": recording_id,
        "archive": archive.name,
        "written_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "clock": "PX4 time in microseconds; in SITL lockstep PX4's clock is set from Gazebo's "
        "simulation clock, so t_us * 1000 is simulation time in ns (the recording's stamps)",
        "true_path": {
            "file": PATH_FILE,
            "source": f"{TRUTH_POSITION} + {TRUTH_ATTITUDE} in the PX4 flight log: the Gazebo pose "
            "of the vehicle model (base_link) as PX4 v1.17's gz bridge republishes it",
            "frames": "ned_m: world axes in NED (east = gz x, north = gz y), origin the Gazebo "
            "world origin; q_ned_frd_wxyz: FRD body in NED, (w, x, y, z)",
            "samples": len(data["path"]),
            "with_attitude": sum(s["q_ned_frd_wxyz"] is not None for s in data["path"]),
            "span_us": [times[0], times[-1]],
        },
        "px4_reference": {
            "file": REFERENCE_FILE,
            "label": "reference: PX4's own EKF estimate (GNSS-aided), not truth",
            "source": f"{PX4_POSITION} + {PX4_ATTITUDE} in the PX4 flight log",
            "frames": "ned_m: PX4's local frame (the mission frame, in NED); heading and q: FRD "
            "body in NED",
            "samples": len(data["reference"]),
        },
        "truth_geodetic": data["truth_geodetic"],
        "px4_local_origin": data["px4_local_origin"],
        "sources": data["sources"],
        "files": files,
    }
    mpath = out / MANIFEST
    mpath.write_text(json.dumps(manifest, indent=2) + "\n")
    for p in out.iterdir():
        os.chmod(p, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    return {
        "status": "written",
        "sha256": _sha256(mpath),
        "samples": len(data["path"]),
        "reference_samples": len(data["reference"]),
        "sources": [s.get("ulog") for s in data["sources"]],
    }
