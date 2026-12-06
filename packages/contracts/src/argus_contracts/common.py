"""Shared primitives for versioned ARGUS transport contracts.

Identities, frames and clocks are explicit so producers and consumers cannot silently
substitute one identifier, frame or time base for another.
"""

import hashlib
import json
import math
from decimal import Decimal
from typing import Annotated, Any, ClassVar, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    FiniteFloat,
    SerializerFunctionWrapHandler,
    StringConstraints,
    model_serializer,
)

SchemaVersion = Literal[1]
"""The only schema version these contracts accept."""

UavId = Annotated[str, StringConstraints(pattern=r"^uav-[1-9][0-9]{0,2}$")]
"""Stable UAV identity, e.g. ``uav-1``. Also the executor's producer identity."""

ZoneId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")]

Sha256Digest = Annotated[str, StringConstraints(pattern=r"^sha256:[0-9a-f]{64}$")]

AuthorizationHash = Sha256Digest

MissionFrameId = Literal["mission_enu"]
"""M1 accepts only the metric mission frame: x=east, y=north, z=up, in metres.

Its origin is the single UAV's PX4 local-position origin. Executors convert to PX4 NED.
"""


class ContractModel(BaseModel):
    """Immutable contract base: unknown fields are rejected rather than ignored."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class AddedFieldsModel(ContractModel):
    """A contract that gained optional fields after content was already hashed.

    Each field named in ``_omitted_when_none`` is left out of the serialization while it is
    None, so content that predates the field keeps its canonical JSON and therefore its hash.
    """

    _omitted_when_none: ClassVar[frozenset[str]] = frozenset()

    @model_serializer(mode="wrap")
    def _omit_absent_fields(self, handler: SerializerFunctionWrapHandler):
        data = handler(self)
        for name in self._omitted_when_none:
            if name in data and data[name] is None:
                del data[name]
        return data


class Position(ContractModel):
    frame_id: MissionFrameId
    east_m: FiniteFloat
    north_m: FiniteFloat
    up_m: FiniteFloat


def unique_sorted[T: str](values: tuple[T, ...]) -> tuple[T, ...]:
    """Canonical form of a set-valued field: duplicates rejected, members sorted."""

    if len(set(values)) != len(values):
        raise ValueError("values must be unique")
    return tuple(sorted(values))


def _ecmascript_number(value: float) -> str:
    """ECMAScript Number::toString, as RFC 8785 (JCS) requires for JSON numbers."""

    if not math.isfinite(value):
        raise ValueError("canonical JSON has no representation for NaN or infinity")
    if value == 0:
        return "0"
    sign = "-" if value < 0 else ""
    # repr() yields the shortest round-tripping digits, which is what ECMAScript selects.
    _, digit_tuple, exponent = Decimal(repr(abs(value))).normalize().as_tuple()
    digits = "".join(map(str, digit_tuple))
    k = len(digits)
    n = k + int(exponent)  # value = 0.digits × 10^n
    if k <= n <= 21:
        text = digits + "0" * (n - k)
    elif 0 < n <= 21:
        text = f"{digits[:n]}.{digits[n:]}"
    elif -6 < n <= 0:
        text = "0." + "0" * -n + digits
    else:
        mantissa = digits if k == 1 else f"{digits[0]}.{digits[1:]}"
        text = f"{mantissa}e{'+' if n > 0 else '-'}{abs(n - 1)}"
    return sign + text


def _canonical(value: Any) -> str:
    if value is None or isinstance(value, bool | str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return _ecmascript_number(value)
    if isinstance(value, list | tuple):
        return "[" + ",".join(_canonical(item) for item in value) + "]"
    if isinstance(value, dict):
        keys = sorted(value, key=lambda key: key.encode("utf-16-be"))
        return "{" + ",".join(f"{_canonical(key)}:{_canonical(value[key])}" for key in keys) + "}"
    raise TypeError(f"no canonical JSON form for {type(value).__name__}")


def canonical_json(model: BaseModel) -> bytes:
    """RFC 8785 (JCS) bytes: UTF-16-ordered keys, no whitespace, ECMAScript numbers, UTF-8.

    Any JCS implementation (for example in TypeScript or C++) reproduces these bytes, so
    every consumer can recompute an authorization hash.
    """

    return _canonical(model.model_dump(mode="json")).encode("utf-8")


def sha256_digest(model: BaseModel) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(model)).hexdigest()
