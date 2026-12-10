"""Shared helpers for the argus_slam controlled tests: contract validation of emitted records."""

from __future__ import annotations

from argus_contracts.observations import (
    EstimatorDeclaration,
    EstimatorMeasurement,
    PoseRevisionBatch,
    PoseSample,
    SessionEvent,
)
from argus_slam.common import records as rec

MODELS = {
    rec.ESTIMATOR_DECLARATION: EstimatorDeclaration,
    rec.POSE_SAMPLE: PoseSample,
    rec.POSE_REVISION_BATCH: PoseRevisionBatch,
    rec.SESSION_EVENT: SessionEvent,
    rec.ESTIMATOR_MEASUREMENT: EstimatorMeasurement,
}

RUN_ID = "2b0c8c2e-6b55-4c2b-9d3e-0d5f9a3b8c11"


def validate(records: list[tuple[str, dict]]) -> list:
    """Every record parses as its contract model; durable sequences strictly increase."""

    models, last = [], -1
    for record_type, record in records:
        models.append(MODELS[record_type].model_validate(record))
        seq = record["metadata"]["sequence"]
        assert seq > last
        last = seq
    return models
