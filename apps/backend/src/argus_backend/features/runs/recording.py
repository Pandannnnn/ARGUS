"""Record consequential events, model exchanges and artifacts into the active run.

Other slices call these inside their own unit of work, so a state change and its event
commit or roll back together. Everything recorded is passed through ``redact`` first.
"""

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from argus_backend.features.runs.models import Artifact, ModelExchange, Run, RunEvent
from argus_backend.features.runs.redaction import redact, redact_text
from argus_backend.infrastructure.rejections import RejectionError
from argus_contracts import RejectionReason
from sqlalchemy import func, select
from sqlalchemy.orm import Session

_EVENT_TYPE = re.compile(r"^[A-Z][A-Za-z]{2,63}$")


def active_run(session: Session) -> Run | None:
    return session.scalars(select(Run).where(Run.ended_at.is_(None))).one_or_none()


def require_active_run(session: Session) -> Run:
    run = active_run(session)
    if run is None:
        raise RejectionError(
            409, RejectionReason.NO_ACTIVE_RUN, "start a run before recording mission activity"
        )
    return run


def _dumps(value: Any) -> str:
    return json.dumps(redact(value), sort_keys=True, default=str)


def record_event(
    session: Session,
    event_type: str,
    *,
    run_id: UUID | None = None,
    proposal_id: UUID | None = None,
    mission_id: UUID | None = None,
    revision: int | None = None,
    approval_id: UUID | None = None,
    execution_id: UUID | None = None,
    plan_id: UUID | None = None,
    principal_id: UUID | None = None,
    sim_time_ns: int | None = None,
    duration_wall_ms: float | None = None,
    payload: dict[str, Any] | None = None,
) -> RunEvent:
    """Append an event to ``run_id`` (default: the active run) with the next sequence."""

    if not _EVENT_TYPE.match(event_type):
        raise ValueError(f"event types are PascalCase names, got {event_type!r}")
    if sim_time_ns is not None and sim_time_ns < 0:
        raise ValueError("sim_time_ns must be non-negative")
    if duration_wall_ms is not None and duration_wall_ms < 0:
        raise ValueError("duration_wall_ms must be non-negative")
    run_id = run_id or require_active_run(session).run_id
    last = session.scalar(select(func.max(RunEvent.sequence)).where(RunEvent.run_id == run_id))
    event = RunEvent(
        event_id=uuid4(),
        run_id=run_id,
        sequence=(last or 0) + 1,
        event_type=event_type,
        proposal_id=proposal_id,
        mission_id=mission_id,
        revision=revision,
        approval_id=approval_id,
        execution_id=execution_id,
        plan_id=plan_id,
        principal_id=principal_id,
        sim_time_ns=sim_time_ns,
        recorded_at=datetime.now(UTC),
        duration_wall_ms=duration_wall_ms,
        payload_json=_dumps(payload or {}),
    )
    session.add(event)
    session.flush()
    return event


def record_model_exchange(
    session: Session,
    *,
    provider: str,
    model: str,
    request: Any,
    started_at: datetime,
    response: Any | None = None,
    error: str | None = None,
    duration_wall_ms: float | None = None,
    run_id: UUID | None = None,
) -> ModelExchange:
    """Keep the actual model request and response (or error), with credentials removed."""

    exchange = ModelExchange(
        exchange_id=uuid4(),
        run_id=run_id or require_active_run(session).run_id,
        provider=provider,
        model=model,
        request_json=_dumps(request),
        response_json=_dumps(response) if response is not None else None,
        error=redact_text(error) if error is not None else None,
        started_at=started_at,
        duration_wall_ms=duration_wall_ms,
    )
    session.add(exchange)
    session.flush()
    return exchange


def register_artifact(
    session: Session,
    path: Path,
    *,
    data_dir: Path,
    media_type: str = "application/octet-stream",
    run_id: UUID | None = None,
) -> Artifact:
    """Reference a file under ``data_dir`` by relative path, SHA-256 and size."""

    resolved = path.resolve()
    relative = resolved.relative_to(data_dir.resolve())  # ValueError if outside data_dir
    digest = hashlib.sha256()
    with resolved.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    artifact = Artifact(
        artifact_id=uuid4(),
        run_id=run_id or require_active_run(session).run_id,
        path=relative.as_posix(),
        sha256=digest.hexdigest(),
        size_bytes=resolved.stat().st_size,
        media_type=media_type,
        created_at=datetime.now(UTC),
    )
    session.add(artifact)
    session.flush()
    return artifact
