"""Execution command and acknowledgement contracts.

The backend persists an execution ID before delivery; retries reuse it. Receipt means the
executor durably accepted the command. Start and terminal states are separate and come from
runtime state. A lost acknowledgement makes the execution ``uncertain`` until reconciled.
"""

from enum import StrEnum
from typing import Annotated, Self

from pydantic import UUID4, AwareDatetime, Field, model_validator

from argus_contracts.common import AuthorizationHash, ContractModel, SchemaVersion, UavId
from argus_contracts.metadata import EventMetadata
from argus_contracts.missions import InterruptionPolicy, TaskPlan


class ExecutionState(StrEnum):
    QUEUED = "queued"
    """Persisted by the backend; not yet acknowledged by the executor."""
    RECEIVED = "received"
    """The executor durably journaled the command (receipt acknowledgement)."""
    STARTED = "started"
    COMPLETED = "completed"
    FAILED = "failed"
    ABORTED = "aborted"
    """Terminated by an authenticated operator abort, distinct from runtime failure."""
    UNCERTAIN = "uncertain"
    """Delivery or progress cannot be confirmed; requires reconciliation, never redispatch."""


TERMINAL_STATES = frozenset(
    {ExecutionState.COMPLETED, ExecutionState.FAILED, ExecutionState.ABORTED}
)

ALLOWED_TRANSITIONS: dict[ExecutionState, frozenset[ExecutionState]] = {
    ExecutionState.QUEUED: frozenset(
        {
            ExecutionState.RECEIVED,
            ExecutionState.UNCERTAIN,
            ExecutionState.FAILED,
            ExecutionState.ABORTED,
        }
    ),
    ExecutionState.RECEIVED: frozenset(
        {
            ExecutionState.STARTED,
            ExecutionState.UNCERTAIN,
            ExecutionState.FAILED,
            ExecutionState.ABORTED,
        }
    ),
    ExecutionState.STARTED: frozenset(
        {
            ExecutionState.COMPLETED,
            ExecutionState.UNCERTAIN,
            ExecutionState.FAILED,
            ExecutionState.ABORTED,
        }
    ),
    # Reconciliation resolves uncertainty to the state the executor actually reports.
    ExecutionState.UNCERTAIN: frozenset(
        {
            ExecutionState.RECEIVED,
            ExecutionState.STARTED,
            ExecutionState.COMPLETED,
            ExecutionState.FAILED,
            ExecutionState.ABORTED,
        }
    ),
    ExecutionState.COMPLETED: frozenset(),
    ExecutionState.FAILED: frozenset(),
    ExecutionState.ABORTED: frozenset(),
}


def can_transition(current: ExecutionState, target: ExecutionState) -> bool:
    return target in ALLOWED_TRANSITIONS[current]


EXECUTOR_REPORTED_STATES = frozenset(
    {
        ExecutionState.RECEIVED,
        ExecutionState.STARTED,
        ExecutionState.COMPLETED,
        ExecutionState.FAILED,
        ExecutionState.ABORTED,
    }
)
"""``queued`` and ``uncertain`` are backend-derived; executors never report them."""


class ExecutionCommand(ContractModel):
    """A durable, expiring command carrying a complete validated plan."""

    schema_version: SchemaVersion
    execution_id: UUID4
    mission_id: UUID4
    uav_id: UavId
    authorization_revision: Annotated[int, Field(ge=1)]
    authorization_hash: AuthorizationHash
    interruption_policy: InterruptionPolicy
    """The approved envelope's choice for a lost ground link, carried so the executor can
    honour it while the backend is unreachable."""
    plan: TaskPlan
    issued_at: AwareDatetime
    expires_at: AwareDatetime
    """Wall-clock expiry checked by the executor before starting."""

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.expires_at <= self.issued_at:
            raise ValueError("expires_at must be after issued_at")
        if self.plan.mission_id != self.mission_id:
            raise ValueError("plan belongs to a different mission")
        if self.plan.uav_id != self.uav_id:
            raise ValueError("plan is assigned to a different UAV")
        if (
            self.plan.authorization_revision != self.authorization_revision
            or self.plan.authorization_hash != self.authorization_hash
        ):
            raise ValueError("plan is bound to a different authorization")
        return self


class ExecutionEvent(ContractModel):
    """Executor-reported acknowledgement or progress for one execution."""

    metadata: EventMetadata
    execution_id: UUID4
    uav_id: UavId
    state: ExecutionState
    failure_reason: Annotated[str, Field(min_length=1, max_length=500)] | None = None

    @model_validator(mode="after")
    def _grounded(self) -> Self:
        if self.state not in EXECUTOR_REPORTED_STATES:
            raise ValueError(f"executors cannot report state {self.state.value!r}")
        if self.metadata.simulation_time_ns is None:
            raise ValueError("execution events require a simulation timestamp")
        if self.metadata.producer_id != self.uav_id:
            raise ValueError("producer_id must be the reporting UAV")
        if (self.state is ExecutionState.FAILED) != (self.failure_reason is not None):
            raise ValueError("failure_reason is required for, and only for, failed events")
        return self
