"""Shared primitives for versioned ARGUS transport contracts.

Identities, frames and clocks are explicit so producers and consumers cannot silently
substitute one identifier, frame or time base for another.
"""

import hashlib
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, FiniteFloat, StringConstraints

SCHEMA_VERSION: Literal[1] = 1
"""The only schema version these contracts accept."""

SchemaVersion = Literal[1]

UavId = Annotated[str, StringConstraints(pattern=r"^uav-[1-9][0-9]{0,2}$")]
"""Stable UAV identity, e.g. ``uav-1``. Also the executor's producer identity."""

ZoneId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")]

AuthorizationHash = Annotated[str, StringConstraints(pattern=r"^sha256:[0-9a-f]{64}$")]

MissionFrameId = Literal["mission_enu"]
"""M1 accepts only the metric mission frame: x=east, y=north, z=up, in metres.

Its origin is the single UAV's PX4 local-position origin. Executors convert to PX4 NED.
"""


class ContractModel(BaseModel):
    """Immutable contract base: unknown fields are rejected rather than ignored."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Position(ContractModel):
    frame_id: MissionFrameId
    east_m: FiniteFloat
    north_m: FiniteFloat
    up_m: FiniteFloat


def canonical_json(model: BaseModel) -> bytes:
    """Deterministic JSON bytes: sorted keys, compact separators, UTF-8."""

    return json.dumps(
        model.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def sha256_digest(model: BaseModel) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(model)).hexdigest()
