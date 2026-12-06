"""The explicit input allowlist: what a recording may hold and what a replay may publish."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_INPUTS = HERE.parent / "inputs-v1.json"
STAMP_KINDS = ("header", "clock", "px4_timestamp_us")


class InputError(ValueError):
    """The allowlist would record or replay something it must not."""


@dataclass(frozen=True)
class Stream:
    stream: str
    topic: str
    type: str
    role: str
    stamp: str
    required: bool
    replay_topic: str

    def as_dict(self) -> dict:
        return {
            "stream": self.stream,
            "topic": self.topic,
            "type": self.type,
            "role": self.role,
            "stamp": self.stamp,
            "required": self.required,
            "replay_topic": self.replay_topic,
        }

    @classmethod
    def from_dict(cls, d: dict) -> Stream:
        return cls(
            stream=d["stream"],
            topic=d["topic"],
            type=d["type"],
            role=d["role"],
            stamp=d["stamp"],
            required=bool(d["required"]),
            replay_topic=d.get("replay_topic") or d["topic"],
        )


@dataclass(frozen=True)
class Inputs:
    id: str
    sha256: str
    streams: tuple[Stream, ...]
    forbidden_record: tuple[str, ...]
    forbidden_replay: tuple[str, ...]

    def by_topic(self) -> dict[str, Stream]:
        return {s.topic: s for s in self.streams}

    def topics(self) -> list[str]:
        return [s.topic for s in self.streams]

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "sha256": self.sha256,
            "streams": [s.as_dict() for s in self.streams],
            "forbidden_record_patterns": list(self.forbidden_record),
            "forbidden_replay_patterns": list(self.forbidden_replay),
        }

    @classmethod
    def from_dict(cls, d: dict) -> Inputs:
        inputs = cls(
            id=d["id"],
            sha256=d["sha256"],
            streams=tuple(Stream.from_dict(s) for s in d["streams"]),
            forbidden_record=tuple(d["forbidden_record_patterns"]),
            forbidden_replay=tuple(d["forbidden_replay_patterns"]),
        )
        validate(inputs)
        return inputs


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return "sha256:" + h.hexdigest()


def load(path: Path = DEFAULT_INPUTS, with_init_refs: bool = False) -> Inputs:
    doc = json.loads(Path(path).read_text())
    if doc.get("schema") != "argus-raw-inputs/v1":
        raise InputError(f"{path}: unknown allowlist schema {doc.get('schema')!r}")
    streams = list(doc["streams"])
    if with_init_refs:
        streams += doc.get("initialization_references", [])
    inputs = Inputs(
        id=doc["id"],
        sha256=sha256_file(path),
        streams=tuple(Stream.from_dict(s) for s in streams),
        forbidden_record=tuple(doc["forbidden_record_patterns"]),
        forbidden_replay=tuple(doc["forbidden_replay_patterns"]),
    )
    validate(inputs)
    return inputs


def forbidden(topic: str, patterns: tuple[str, ...]) -> str | None:
    lowered = topic.lower()
    return next((p for p in patterns if p.lower() in lowered), None)


def validate(inputs: Inputs) -> None:
    """Refuse an allowlist that names flight inputs, simulator truth or a /fmu/ replay topic."""

    seen_topics: set[str] = set()
    seen_names: set[str] = set()
    for s in inputs.streams:
        if s.stamp not in STAMP_KINDS:
            raise InputError(f"{s.stream}: unknown stamp kind {s.stamp!r}")
        if s.topic in seen_topics or s.stream in seen_names:
            raise InputError(f"{s.stream}: duplicate stream or topic")
        seen_topics.add(s.topic)
        seen_names.add(s.stream)
        if (p := forbidden(s.topic, inputs.forbidden_record)) is not None:
            raise InputError(f"{s.topic} matches forbidden pattern {p!r}")
        if (p := forbidden(s.replay_topic, inputs.forbidden_replay)) is not None:
            raise InputError(f"replay topic {s.replay_topic} matches forbidden pattern {p!r}")
        if (p := forbidden(s.replay_topic, inputs.forbidden_record)) is not None:
            raise InputError(f"replay topic {s.replay_topic} matches forbidden pattern {p!r}")
    roles = {s.role for s in inputs.streams if s.required}
    for role in ("stereo_image", "calibration", "imu", "clock"):
        if role not in roles:
            raise InputError(f"the allowlist has no required {role} stream")


def check_against_calibration(inputs: Inputs, calibration: dict) -> list[str]:
    """Stereo/IMU topics must be exactly the rig calibration's topics. Returns problems."""

    topics = calibration.get("topics", {})
    by_topic = inputs.by_topic()
    problems = []
    for key, topic in topics.items():
        if topic not in by_topic:
            problems.append(f"calibration topic {key} {topic} is not in the allowlist")
    calibrated = set(topics.values())
    for s in inputs.streams:
        if s.role in ("stereo_image", "calibration", "imu") and s.topic not in calibrated:
            problems.append(f"allowlisted {s.topic} is not a calibration.json topic")
    return problems
