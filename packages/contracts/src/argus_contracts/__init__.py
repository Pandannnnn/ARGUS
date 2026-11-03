"""Versioned contracts shared by the ARGUS backend, dashboard and UAV runtimes.

Contracts describe data; none of them confers authority. Authority comes from backend
authentication and an operator approval bound to an exact mission revision and hash.
"""

from argus_contracts.common import (
    SCHEMA_VERSION,
    AuthorizationHash,
    MissionFrameId,
    Position,
    UavId,
    ZoneId,
    canonical_json,
)
from argus_contracts.executions import (
    ALLOWED_TRANSITIONS,
    EXECUTOR_REPORTED_STATES,
    TERMINAL_STATES,
    ExecutionCommand,
    ExecutionEvent,
    ExecutionState,
    can_transition,
)
from argus_contracts.metadata import EventMetadata, HealthResponse
from argus_contracts.missions import (
    ApprovalRecord,
    InterruptionPolicy,
    MissionEnvelope,
    MissionProposal,
    MissionRevision,
    OperatingLimits,
    TaskClass,
    TaskPlan,
    Waypoint,
    Zone,
    authorization_hash,
)
from argus_contracts.principals import (
    DEFAULT_SCOPES,
    Principal,
    PrincipalKind,
    RejectionReason,
    RejectionResult,
    Scope,
)

CONTRACT_MODELS = (
    MissionProposal,
    MissionRevision,
    ApprovalRecord,
    TaskPlan,
    ExecutionCommand,
    ExecutionEvent,
    Principal,
    RejectionResult,
)
"""Top-level transport contracts published in the backend OpenAPI components."""

__all__ = [
    "ALLOWED_TRANSITIONS",
    "CONTRACT_MODELS",
    "DEFAULT_SCOPES",
    "EXECUTOR_REPORTED_STATES",
    "SCHEMA_VERSION",
    "TERMINAL_STATES",
    "ApprovalRecord",
    "AuthorizationHash",
    "EventMetadata",
    "ExecutionCommand",
    "ExecutionEvent",
    "ExecutionState",
    "HealthResponse",
    "InterruptionPolicy",
    "MissionEnvelope",
    "MissionFrameId",
    "MissionProposal",
    "MissionRevision",
    "OperatingLimits",
    "Position",
    "Principal",
    "PrincipalKind",
    "RejectionReason",
    "RejectionResult",
    "Scope",
    "TaskClass",
    "TaskPlan",
    "UavId",
    "Waypoint",
    "Zone",
    "ZoneId",
    "authorization_hash",
    "can_transition",
    "canonical_json",
]
