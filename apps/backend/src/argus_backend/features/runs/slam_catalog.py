"""The SLAM configuration catalog a run profile selects from (``config/slam/``).

A run profile names a SLAM configuration by stable ID only. The catalog entry pins the
pipeline's advanced files (upstream pins, tuning, rig calibration) by repository path and
SHA-256, and records its admission. Resolution verifies every pinned file locally: a missing
file or a changed hash is refused, never silently substituted. Technical parameters stay in
those versioned files; a profile cannot override them (ADR 0023).

Installation is not admission: only an entry whose admission is ``admitted`` and cites
existing evidence resolves. M2 supports the ORB-SLAM3 stereo-inertial pipeline only.
"""

import hashlib
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal

from argus_backend.infrastructure.rejections import ReferenceProblem
from argus_backend.infrastructure.settings import REPOSITORY_ROOT
from argus_backend.infrastructure.settings import repository_relative as _relative
from argus_contracts import Sha256Digest
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError

ConfigurationId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")]
SUPPORTED_PIPELINES = ("orbslam3_stereo_inertial",)
"""Pipelines a run may select in this slice (M2: ORB-SLAM3 only)."""
PIPELINE_LABELS = {
    "orbslam3_stereo_inertial": "ORB-SLAM3 stereo-inertial",
    "vins_fusion_stereo_inertial": "VINS-Fusion stereo-inertial",
    "kimera_vio": "Kimera-VIO",
}
UNOFFERED_PIPELINES = {
    "vins_fusion_stereo_inertial": "not admitted: its loop fusion closed no loop in this "
    "scene, so it cannot provide the primary history (#99, docs/evidence/m2-vin01.md); "
    "selecting admitted pipelines is #111 (M3)",
    "kimera_vio": "not admitted: Kimera-VIO is conditional and has no admission (#112, M3)",
}
"""Known pipelines with no selectable catalog entry, and why (shown, never selectable)."""
RUNTIME_ROLES = ("pins", "calibration")
"""Pinned files the running adapter reports by hash (#97), so every entry must pin them."""


def _repository_path(value: str) -> str:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise ValueError("must be a relative path inside the repository")
    return value


RepositoryPath = Annotated[
    str, Field(min_length=1, max_length=300), AfterValidator(_repository_path)
]


class PinnedFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    role: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")]
    path: RepositoryPath
    """Relative to the repository root."""
    sha256: Sha256Digest


class Admission(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["admitted", "pending", "withdrawn"]
    issue: Annotated[int, Field(ge=1)] | None = None
    evidence: RepositoryPath | None = None
    """The evidence record that admits it; required when admitted."""


class SlamRuntime(BaseModel):
    """What the running adapter must report for this configuration (#97, launch verification).

    ``settings_sha256`` is the native settings file the pinned generator renders from the
    pinned calibration; ``native_tree`` the patched source tree the native node is built from.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    declared_pipeline: Annotated[str, Field(min_length=1, max_length=64)]
    """The ``pipeline`` of the adapter's estimator declaration."""
    native_tree: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    settings_sha256: Sha256Digest
    historical_corrections: Literal["native", "derived"]
    """The declared history capability; an odometry-only adapter is never admissible."""
    init_reference: Annotated[str, Field(pattern=r"^[a-z0-9_/]{1,100}$")]
    """The initialization reference topic under the UAV namespace (ADR 0026)."""
    vehicle: Annotated[str, Field(pattern=r"^[a-z0-9_]{1,64}$")]
    """The simulated vehicle that carries the calibrated sensor rig."""


class SlamConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1]
    configuration_id: ConfigurationId
    pipeline: Annotated[str, Field(pattern=r"^[a-z0-9_]{1,64}$")]
    version: Annotated[int, Field(ge=1)]
    upstream: dict[str, Annotated[str, Field(max_length=200)]] = {}
    """Upstream revisions the files pin (e.g. commit and patched tree), for the record."""
    files: Annotated[tuple[PinnedFile, ...], Field(min_length=1)]
    runtime: SlamRuntime
    admission: Admission
    note: Annotated[str, Field(max_length=500)] | None = None


def _sha256(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def resolve_slam(
    configuration_id: str,
    catalog_dir: Path,
    *,
    root: Path = REPOSITORY_ROOT,
    prefix: str = "slam",
) -> tuple[dict[str, Any] | None, list[ReferenceProblem]]:
    """The admitted configuration with every pinned file verified, or why it does not resolve."""

    where = f"{prefix}.configuration_id"
    path = catalog_dir / f"{configuration_id}.json"
    if not path.is_file():
        return None, [
            ReferenceProblem(
                where,
                "missing",
                f"no SLAM configuration {configuration_id!r} in {_relative(catalog_dir)}",
            )
        ]
    content = path.read_bytes()
    try:
        entry = SlamConfiguration.model_validate_json(content)
    except ValidationError as error:
        first = error.errors()[0]
        return None, [
            ReferenceProblem(
                where,
                "invalid",
                f"{_relative(path)}: {'.'.join(map(str, first['loc']))}: {first['msg']}",
            )
        ]
    if entry.configuration_id != configuration_id:
        return None, [
            ReferenceProblem(
                where, "invalid", f"{_relative(path)} declares {entry.configuration_id!r}"
            )
        ]
    if entry.pipeline not in SUPPORTED_PIPELINES:
        return None, [
            ReferenceProblem(
                where,
                "unsupported",
                f"pipeline {entry.pipeline} is not selectable here "
                f"(supported: {', '.join(SUPPORTED_PIPELINES)})",
            )
        ]
    problems = []
    roles = {pinned.role for pinned in entry.files}
    for role in RUNTIME_ROLES:
        if role not in roles:
            problems.append(
                ReferenceProblem(
                    f"{prefix}.files.{role}",
                    "invalid",
                    f"{configuration_id} pins no {role} file, which the running adapter reports",
                )
            )
    admission = entry.admission
    if admission.status != "admitted":
        pending = f" (#{admission.issue})" if admission.issue else ""
        problems.append(
            ReferenceProblem(
                where,
                "not_admitted",
                f"{configuration_id} admission is {admission.status}{pending}",
            )
        )
    elif admission.evidence is None or not (root / admission.evidence).is_file():
        problems.append(
            ReferenceProblem(
                where,
                "invalid",
                f"{configuration_id} is marked admitted without an existing evidence record",
            )
        )
    for pinned in entry.files:
        file_where = f"{prefix}.files.{pinned.role}"
        target = root / pinned.path
        if not target.is_file():
            problems.append(
                ReferenceProblem(file_where, "missing", f"pinned file {pinned.path} is missing")
            )
            continue
        actual = _sha256(target)
        if actual != pinned.sha256:
            problems.append(
                ReferenceProblem(
                    file_where,
                    "invalid",
                    f"{pinned.path} has {actual}, but the configuration pins {pinned.sha256}",
                )
            )
    if problems:
        return None, problems
    return {
        "configuration_id": entry.configuration_id,
        "pipeline": entry.pipeline,
        "version": entry.version,
        "upstream": dict(entry.upstream),
        "catalog_path": _relative(path),
        "catalog_sha256": "sha256:" + hashlib.sha256(content).hexdigest(),
        "files": [pinned.model_dump() for pinned in entry.files],
        "runtime": entry.runtime.model_dump(),
        "admission": admission.model_dump(),
    }, []
