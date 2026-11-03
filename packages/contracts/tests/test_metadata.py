from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from argus_contracts import EventMetadata
from pydantic import ValidationError


def metadata(**overrides):
    return {
        "schema_version": 1,
        "event_id": uuid4(),
        "run_id": uuid4(),
        "producer_id": "uav-1",
        "sequence": 0,
        "simulation_time_ns": 0,
        "recorded_at": datetime.now(UTC),
        **overrides,
    }


def test_simulation_zero_and_wall_clock_are_distinct():
    event = EventMetadata(**metadata())
    assert event.simulation_time_ns == 0
    assert event.recorded_at.tzinfo is not None


@pytest.mark.parametrize(
    "override",
    [
        {"sequence": -1},
        {"simulation_time_ns": -1},
        {"producer_id": ""},
        {"recorded_at": datetime(2026, 1, 1)},
        {"schema_version": 2},
        {"schema_version": None},
        {"event_id": UUID(int=0)},
        {"approved": True},
    ],
)
def test_invalid_metadata_is_rejected(override):
    with pytest.raises(ValidationError):
        EventMetadata(**metadata(**override))
