"""Managed, content-addressed copies of observation evidence under the data directory.

A file is copied to ``observations/<run>/<aa>/<sha256><suffix>`` (written to a temporary name,
fsynced, then renamed) before the database transaction that references it. A crash between
the two leaves an unreferenced file, never a reference without its file; ``verify`` reports
such orphans. The copy keeps the evidence even after a stage's run folder is deleted.
"""

import hashlib
import os
import shutil
from pathlib import Path
from uuid import UUID

from argus_backend.features.runs.models import Artifact
from argus_backend.features.runs.recording import register_artifact
from sqlalchemy import select
from sqlalchemy.orm import Session

STORE_DIR = "observations"


class ArtifactMismatch(ValueError):
    """A source file whose bytes are not what its producing stage recorded."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def managed_path(data_dir: Path, run_id: UUID, sha256_hex: str, suffix: str) -> Path:
    return data_dir / STORE_DIR / str(run_id) / sha256_hex[:2] / f"{sha256_hex}{suffix}"


def store_copy(source: Path, expected_sha256: str, data_dir: Path, run_id: UUID) -> Path:
    """Copy ``source`` into the store after checking it against the stage's recorded hash."""

    actual = _sha256(source)
    if "sha256:" + actual != expected_sha256:
        raise ArtifactMismatch(f"{source}: sha256:{actual} is not the recorded {expected_sha256}")
    target = managed_path(data_dir, run_id, actual, source.suffix)
    if target.is_file() and _sha256(target) == actual:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp")
    with source.open("rb") as src, temporary.open("wb") as dst:
        shutil.copyfileobj(src, dst, 1 << 20)
        dst.flush()
        os.fsync(dst.fileno())
    os.replace(temporary, target)
    directory = os.open(target.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    return target


def store_bytes(data: bytes, sha256_hex: str, suffix: str, data_dir: Path, run_id: UUID) -> Path:
    """Write received bytes into the store (#95), at the same managed path a copy would take.

    The caller has checked ``data`` against ``sha256_hex``. Written to a temporary name,
    fsynced, then renamed, so a reference is never to a partly written file.
    """

    target = managed_path(data_dir, run_id, sha256_hex, suffix)
    if target.is_file() and _sha256(target) == sha256_hex:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp")
    with temporary.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, target)
    directory = os.open(target.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    return target


def reference(
    session: Session, path: Path, *, data_dir: Path, run_id: UUID, media_type: str
) -> Artifact:
    """The run's artifact row for a stored file, registered once per run and path."""

    relative = path.resolve().relative_to(data_dir.resolve()).as_posix()
    existing = session.scalars(
        select(Artifact).where(Artifact.run_id == run_id, Artifact.path == relative)
    ).first()
    if existing is not None:
        return existing
    return register_artifact(session, path, data_dir=data_dir, media_type=media_type, run_id=run_id)


def check(data_dir: Path, artifact: Artifact) -> str | None:
    """None if the stored file is present with its recorded size and hash, else the problem."""

    path = data_dir / artifact.path
    if not path.is_file():
        return f"{artifact.path}: missing"
    if path.stat().st_size != artifact.size_bytes:
        return f"{artifact.path}: size {path.stat().st_size} != recorded {artifact.size_bytes}"
    if _sha256(path) != artifact.sha256:
        return f"{artifact.path}: content does not match its recorded sha256"
    return None


def orphans(data_dir: Path, run_id: UUID, referenced: set[str]) -> list[str]:
    """Stored files no artifact row references (left by an interrupted ingest)."""

    root = data_dir / STORE_DIR / str(run_id)
    if not root.is_dir():
        return []
    found = []
    for path in sorted(root.rglob("*")):
        if path.is_file():
            relative = path.relative_to(data_dir).as_posix()
            if relative not in referenced:
                found.append(relative)
    return found
