"""Foundation DTOs. Mission and memory contracts are separate implementation tasks."""

from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["ok"]
    mode: Literal["scaffold"]


class EventMetadata(BaseModel):
    """Identity and clock context; neither this DTO nor a label grants execution authority."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    event_id: UUID
    run_id: UUID
    producer_id: str = Field(min_length=1, max_length=128)
    sequence: int = Field(ge=0)
    simulation_time_ns: int | None = Field(default=None, ge=0)
    recorded_at: AwareDatetime
