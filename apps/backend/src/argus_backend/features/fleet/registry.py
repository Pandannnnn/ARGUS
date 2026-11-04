"""UAV registry operations and the one-execution-per-UAV assignment slot.

``assign_execution`` / ``release_execution`` are the operations dispatch (M1-MIS02) uses.
"""

from datetime import UTC, datetime
from uuid import UUID

from argus_backend.features.fleet.models import Uav
from argus_backend.infrastructure.database import lock_for_write
from argus_backend.infrastructure.rejections import RejectionError
from argus_contracts import RejectionReason
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session


def add_uav(session: Session, uav_id: str, *, model: str, namespace: str) -> Uav:
    """Register a UAV, or bring a retired one back into service with these details."""

    existing = session.get(Uav, uav_id)
    if existing is not None:
        if existing.retired_at is None:
            raise ValueError(f"{uav_id} is already registered")
        existing.model, existing.namespace, existing.retired_at = model, namespace, None
        session.flush()
        return existing
    uav = Uav(uav_id=uav_id, model=model, namespace=namespace, created_at=datetime.now(UTC))
    session.add(uav)
    session.flush()
    return uav


def list_uavs(session: Session, *, include_retired: bool = False) -> list[Uav]:
    query = select(Uav).order_by(Uav.uav_id)
    if not include_retired:
        query = query.where(Uav.retired_at.is_(None))
    return list(session.scalars(query))


def active_uav(session: Session, uav_id: str) -> Uav:
    uav = session.get(Uav, uav_id)
    if uav is None or uav.retired_at is not None:
        raise RejectionError(404, RejectionReason.NOT_FOUND, f"{uav_id} is not a registered UAV")
    return uav


def retire_uav(session: Session, uav_id: str) -> Uav:
    uav = session.get(Uav, uav_id)
    if uav is None:
        raise ValueError(f"{uav_id} is not registered")
    if uav.assigned_execution_id is not None:
        raise ValueError(f"{uav_id} has assigned execution {uav.assigned_execution_id}")
    if uav.retired_at is None:
        uav.retired_at = datetime.now(UTC)
        session.flush()
    return uav


def assign_execution(session: Session, uav_id: str, execution_id: UUID) -> Uav:
    """Give the UAV this execution; refused if it already has one (or the execution has a UAV)."""

    lock_for_write(session)
    active_uav(session, uav_id)
    try:
        applied = session.execute(
            update(Uav)
            .where(
                Uav.uav_id == uav_id,
                Uav.assigned_execution_id.is_(None),
                Uav.retired_at.is_(None),
            )
            .values(assigned_execution_id=execution_id, assigned_at=datetime.now(UTC))
        ).rowcount
    except IntegrityError as error:
        raise RejectionError(
            409,
            RejectionReason.INVALID_TRANSITION,
            f"execution {execution_id} is already assigned to another UAV",
        ) from error
    if applied != 1:
        raise RejectionError(
            409, RejectionReason.INVALID_TRANSITION, f"{uav_id} already has an assigned execution"
        )
    uav = session.get(Uav, uav_id)
    session.refresh(uav)
    return uav


def release_execution(session: Session, uav_id: str, execution_id: UUID) -> Uav:
    """Free the slot if (and only if) it holds this execution."""

    lock_for_write(session)
    uav = active_uav(session, uav_id)
    if uav.assigned_execution_id != execution_id:
        raise RejectionError(
            409,
            RejectionReason.INVALID_TRANSITION,
            f"{uav_id} is not assigned execution {execution_id}",
        )
    uav.assigned_execution_id = None
    uav.assigned_at = None
    session.flush()
    return uav
