"""Claim and inspection records for EVD-CON (#182); no verification engine.

Unknown evidence is valid data. Structural consistency never establishes world truth.
All nanosecond times share the explicit clock_id; wall receipt is separate.
"""

from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, StrictInt, StringConstraints, model_validator

from argus_contracts.common import ContractModel, SchemaVersion, Sha256Digest, UavId
from argus_contracts.observations import CapturePoseRef

EvidenceId = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}$")]
Text = Annotated[str, StringConstraints(min_length=1)]
Natural = Annotated[StrictInt, Field(ge=0)]
Revision = Annotated[StrictInt, Field(ge=1)]
RelationLabel = Literal["supports", "contradicts", "insufficient"]
ClaimState = Literal["supported", "contradicted", "disputed", "unresolved"]
EvidenceUse = Literal["presence", "absence", "minimum_count", "exact_count"]


class EvidenceTime(ContractModel):
    """Uncertain event interval on an identified clock, or explicitly unknown."""

    clock_id: EvidenceId
    start_ns: Natural | None
    end_ns: Natural | None
    unknown_reason: Text | None

    @model_validator(mode="after")
    def _interval(self) -> Self:
        if (self.start_ns is None) != (self.end_ns is None):
            raise ValueError("time interval needs both bounds or neither")
        if self.start_ns is None:
            if self.unknown_reason is None:
                raise ValueError("unknown time needs a reason")
        elif self.unknown_reason is not None or self.end_ns < self.start_ns:
            raise ValueError("known time needs ordered bounds and no unknown reason")
        return self


class SiteInterpretation(ContractModel):
    status: Literal["matched", "ambiguous", "unresolved"]
    site_id: EvidenceId | None
    candidate_site_ids: tuple[EvidenceId, ...]
    reason: Text | None

    @model_validator(mode="after")
    def _match(self) -> Self:
        if len(set(self.candidate_site_ids)) != len(self.candidate_site_ids):
            raise ValueError("candidate sites must be unique")
        if self.status == "matched":
            if self.site_id is None or self.candidate_site_ids:
                raise ValueError("matched site needs one site_id and no candidates")
        elif self.site_id is not None or self.reason is None:
            raise ValueError("unmatched site needs a reason and no resolved site_id")
        if self.status == "ambiguous" and len(self.candidate_site_ids) < 2:
            raise ValueError("ambiguous site needs at least two candidates")
        return self


class EvidenceLineage(ContractModel):
    origin_id: EvidenceId
    derived_from_ids: tuple[EvidenceId, ...]
    independence: Literal["independent", "dependent", "unknown"]
    reason: Text

    @model_validator(mode="after")
    def _derivation(self) -> Self:
        if len(set(self.derived_from_ids)) != len(self.derived_from_ids):
            raise ValueError("derivation references must be unique")
        if self.origin_id in self.derived_from_ids:
            raise ValueError("lineage cannot derive from itself")
        if self.derived_from_ids and self.independence == "independent":
            raise ValueError("derived evidence cannot assert independence from its parents")
        return self


class ClaimPredicate(ContractModel):
    kind: EvidenceUse
    count: Natural | None

    @model_validator(mode="after")
    def _count(self) -> Self:
        if self.kind in {"presence", "absence"} and self.count is not None:
            raise ValueError("presence/absence has no numeric count")
        if self.kind in {"minimum_count", "exact_count"} and self.count is None:
            raise ValueError("count claim requires count")
        if self.kind == "minimum_count" and self.count == 0:
            raise ValueError("minimum_count must be positive")
        return self


class AtomicClaim(ContractModel):
    schema_version: SchemaVersion = 1
    claim_id: EvidenceId
    report_id: EvidenceId
    source_id: EvidenceId
    source_item_id: EvidenceId
    original_text: Text
    span_start: Natural
    span_end: Natural
    extraction_version: Text
    site: SiteInterpretation
    predicate: ClaimPredicate
    event_time: EvidenceTime
    available_at_ns: Natural
    received_at: AwareDatetime
    lineage: EvidenceLineage
    synthetic: bool

    @model_validator(mode="after")
    def _span(self) -> Self:
        if not 0 <= self.span_start < self.span_end <= len(self.original_text):
            raise ValueError("claim span must select original report text")
        return self


class CaptureEvidence(ContractModel):
    capture_id: EvidenceId
    artifact_ref: Text
    sha256: Sha256Digest | None
    capture_time_ns: Natural
    capture_pose: CapturePoseRef | None
    calibration_ref: Text | None
    unavailable_reason: Text | None

    @model_validator(mode="after")
    def _pose(self) -> Self:
        if self.capture_pose and self.capture_pose.capture_time_ns != self.capture_time_ns:
            raise ValueError("pose reference must match capture time")
        if (
            self.capture_pose is None or self.calibration_ref is None
        ) and not self.unavailable_reason:
            raise ValueError("unavailable pose/calibration needs a reason")
        return self


class SiteInspection(ContractModel):
    schema_version: SchemaVersion = 1
    inspection_id: EvidenceId
    run_id: EvidenceId
    uav_id: UavId
    site: SiteInterpretation
    event_time: EvidenceTime
    available_at_ns: Natural
    received_at: AwareDatetime
    captures: tuple[CaptureEvidence, ...]
    observation_ids: tuple[EvidenceId, ...]
    viewed_area_refs: tuple[Text, ...]
    coverage: Literal["none", "partial", "full", "unknown"]
    visibility: Literal["clear", "occluded", "unknown"]
    sensor_status: Literal["ok", "failed", "unknown"]
    processing_status: Literal["completed", "failed", "pending"]
    model_ref: Text | None
    qualification: Literal["qualified", "not_qualified", "unknown"]
    visible_count: Natural | None
    count_scope: Literal["minimum", "total", "unknown"]
    uncertainty_reasons: tuple[Text, ...]
    lineage: EvidenceLineage
    synthetic: bool

    @model_validator(mode="after")
    def _inspection(self) -> Self:
        ids = [c.capture_id for c in self.captures]
        if len(ids) != len(set(ids)) or len(set(self.observation_ids)) != len(self.observation_ids):
            raise ValueError("inspection evidence references must be unique")
        if any(c.capture_time_ns > self.available_at_ns for c in self.captures):
            raise ValueError("inspection cannot be available before its capture")
        if any(c.capture_pose and c.capture_pose.uav_id != self.uav_id for c in self.captures):
            raise ValueError("capture pose must belong to inspection UAV")
        if self.processing_status != "completed" or self.sensor_status == "failed":
            if self.visible_count is not None or self.count_scope != "unknown":
                raise ValueError("failed/pending inspection cannot supply a count")
            if not self.uncertainty_reasons:
                raise ValueError("failed/pending inspection needs an uncertainty reason")
        if (self.visible_count is None) != (self.count_scope == "unknown"):
            raise ValueError("unknown count needs unknown scope; known count needs a scope")
        if self.visible_count is not None and not self.captures:
            raise ValueError("known count needs capture evidence")
        if (
            self.visible_count is not None
            and self.model_ref is None
            and not self.uncertainty_reasons
        ):
            raise ValueError("missing model provenance needs an uncertainty reason")
        if self.qualification == "qualified" and self.model_ref is None:
            raise ValueError("qualified processing needs model provenance")
        if self.coverage in {"partial", "full"} and not self.viewed_area_refs:
            raise ValueError("claimed coverage needs viewed-area references")
        return self


class ComparabilityCheck(ContractModel):
    name: EvidenceId
    status: Literal["passed", "failed", "unresolved"]
    required: bool
    reason: Text


class EvidenceRelation(ContractModel):
    schema_version: SchemaVersion = 1
    relation_id: EvidenceId
    version: Revision
    predecessor_version: Revision | None
    claim_id: EvidenceId
    evidence_ids: Annotated[tuple[EvidenceId, ...], Field(min_length=1)]
    label: RelationLabel
    checks: tuple[ComparabilityCheck, ...]
    permitted_uses: tuple[EvidenceUse, ...]
    uncertainty_reasons: tuple[Text, ...]
    justification: Text
    assessed_at_ns: Natural
    clock_id: EvidenceId

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        _version(self.version, self.predecessor_version)
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("evidence references must be unique")
        if len({c.name for c in self.checks}) != len(self.checks):
            raise ValueError("comparability check names must be unique")
        if self.label != "insufficient" and (
            not self.permitted_uses or any(c.required and c.status != "passed" for c in self.checks)
        ):
            raise ValueError("decisive relation needs permitted use and passed required checks")
        return self


def _version(version: int, predecessor: int | None) -> None:
    if version == 1 and predecessor is not None:
        raise ValueError("first version has no predecessor")
    if version > 1 and (predecessor is None or predecessor >= version):
        raise ValueError("later version needs a lower predecessor")


class RelationVersionRef(ContractModel):
    relation_id: EvidenceId
    version: Revision


class ClaimAssessment(ContractModel):
    schema_version: SchemaVersion = 1
    assessment_id: EvidenceId
    claim_id: EvidenceId
    version: Revision
    predecessor_version: Revision | None
    state: ClaimState
    supporting: tuple[RelationVersionRef, ...]
    contradicting: tuple[RelationVersionRef, ...]
    insufficient: tuple[RelationVersionRef, ...]
    uncertainty_reasons: tuple[Text, ...]
    evidence_cutoff_ns: Natural
    available_at_ns: Natural
    clock_id: EvidenceId

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        _version(self.version, self.predecessor_version)
        if self.available_at_ns < self.evidence_cutoff_ns:
            raise ValueError("assessment cannot be available before its evidence cutoff")
        refs = self.supporting + self.contradicting + self.insufficient
        keys = [(r.relation_id, r.version) for r in refs]
        if len(keys) != len(set(keys)):
            raise ValueError("relation version may appear only once in an assessment")
        expected = (
            "disputed"
            if self.supporting and self.contradicting
            else "supported"
            if self.supporting
            else "contradicted"
            if self.contradicting
            else "unresolved"
        )
        if self.state != expected:
            raise ValueError("assessment state must match its relation groups")
        return self


EVIDENCE_CONTRACT_MODELS = (AtomicClaim, SiteInspection, EvidenceRelation, ClaimAssessment)
