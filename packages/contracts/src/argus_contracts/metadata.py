"""Foundation DTOs: health status and common event identity/clock metadata."""

from typing import Literal

from pydantic import UUID4, AwareDatetime, BaseModel, ConfigDict, Field


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["ok"]
    mode: Literal["scaffold"]


class EventMetadata(BaseModel):
    """Identity and clock context; neither this DTO nor a label grants execution authority."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1]
    event_id: UUID4
    run_id: UUID4
    producer_id: str = Field(min_length=1, max_length=128)
    sequence: int = Field(ge=0)
    simulation_time_ns: int | None = Field(default=None, ge=0)
    recorded_at: AwareDatetime
