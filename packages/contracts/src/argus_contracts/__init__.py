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
from argus_contracts.observations import (
    OBSERVATION_CONTRACT_MODELS,
    BatchDisposition,
    CapturePoseRef,
    EstimatorDeclaration,
    EstimatorMeasurement,
    Observation,
    ObservationEstimate,
    PoseRevisionBatch,
    PoseSample,
    SessionEvent,
    SessionRef,
    Transform,
    UnresolvedReason,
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
"""Top-level transport contracts published in the backend OpenAPI components.

Observation contracts (``OBSERVATION_CONTRACT_MODELS``) are not published there until an
endpoint uses them; their JSON Schemas are committed in ``packages/contracts/schemas/``.
"""

__all__ = [
    "ALLOWED_TRANSITIONS",
    "CONTRACT_MODELS",
    "EXECUTOR_REPORTED_STATES",
    "OBSERVATION_CONTRACT_MODELS",
    "PERMITTED_SCOPES",
    "TERMINAL_STATES",
    "ApprovalRecord",
    "AuthorizationHash",
    "BatchDisposition",
    "CapturePoseRef",
    "CompiledRoute",
    "EstimatorDeclaration",
    "EstimatorMeasurement",
    "EventMetadata",
    "ExecutionCommand",
    "ExecutionEvent",
    "ExecutionState",
    "HealthResponse",
    "InterruptionPolicy",
    "ObservationEstimate",
    "MissionEnvelope",
    "MissionFrameId",
    "MissionProposal",
    "MissionRevision",
    "Observation",
    "OperatingLimits",
    "PoseRevisionBatch",
    "PoseSample",
    "Position",
    "Principal",
    "PrincipalKind",
    "RejectionReason",
    "RejectionResult",
    "RoutePattern",
    "Scope",
    "SessionEvent",
    "SessionRef",
    "Sha256Digest",
    "TaskClass",
    "TaskPlan",
    "Transform",
    "UavId",
    "UnresolvedReason",
    "Waypoint",
    "Zone",
    "ZoneId",
    "authorization_hash",
    "can_transition",
    "canonical_json",
    "route_hash",
]
