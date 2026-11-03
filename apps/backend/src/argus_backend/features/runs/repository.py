"""Run persistence operations. Callers supply the unit-of-work session."""

from datetime import datetime
from uuid import UUID

from argus_backend.features.runs.models import ClockKind, Run
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

_PRIMARY_KEY_VIOLATION = "SQLITE_CONSTRAINT_PRIMARYKEY"


class DuplicateRunError(Exception):
    def __init__(self, run_id: UUID) -> None:
        super().__init__(f"run {run_id} already exists")
        self.run_id = run_id


def add_run(
    session: Session,
    *,
    run_id: UUID,
    clock_kind: ClockKind,
    created_at: datetime,
    label: str | None = None,
) -> Run:
    """Insert a run; a reused ``run_id`` is rejected, never overwritten."""

    run = Run(run_id=run_id, clock_kind=clock_kind, label=label, created_at=created_at)
    session.add(run)
    try:
        session.flush()
    except IntegrityError as error:
        # Only a reused run_id is a duplicate; CHECK/NOT NULL failures propagate unchanged.
        if getattr(error.orig, "sqlite_errorname", None) == _PRIMARY_KEY_VIOLATION:
            raise DuplicateRunError(run_id) from error
        raise
    return run


def get_run(session: Session, run_id: UUID) -> Run | None:
    return session.get(Run, run_id)
