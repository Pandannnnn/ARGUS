"""Versioned contracts shared by the ARGUS backend, dashboard and UAV runtimes.

Contracts describe data; none of them confers authority. Authority comes from backend
authentication and an operator approval bound to an exact mission revision and hash.
"""

from argus_contracts.common import (
    AuthorizationHash,
    MissionFrameId,
    Position,
    Sha256Digest,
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
    CompiledRoute,
    InterruptionPolicy,
    MissionEnvelope,
    MissionProposal,
    MissionRevision,
    OperatingLimits,
    RoutePattern,
    TaskClass,
    TaskPlan,
    Waypoint,
    Zone,
    authorization_hash,
    route_hash,
)
from argus_contracts.principals import (
    PERMITTED_SCOPES,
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
    CompiledRoute,
    ExecutionCommand,
    ExecutionEvent,
    Principal,
    RejectionResult,
)
"""Top-level transport contracts published in the backend OpenAPI components."""

__all__ = [
    "ALLOWED_TRANSITIONS",
    "CONTRACT_MODELS",
    "EXECUTOR_REPORTED_STATES",
    "PERMITTED_SCOPES",
    "TERMINAL_STATES",
    "ApprovalRecord",
    "AuthorizationHash",
    "CompiledRoute",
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
    "RoutePattern",
    "Scope",
    "Sha256Digest",
    "TaskClass",
    "TaskPlan",
    "UavId",
    "Waypoint",
    "Zone",
    "ZoneId",
    "authorization_hash",
    "can_transition",
    "canonical_json",
    "route_hash",
]
