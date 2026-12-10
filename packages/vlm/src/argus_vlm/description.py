"""The bounded structured description a VLM must return (``argus.vlm-description/v1``).

Its keys and closed vocabularies follow the approved revision (Q6, Q10): the person, what
they are on, visible landmarks, scene conditions and uncertainty, plus one short sentence.
Validation is strict: unknown keys, values outside the vocabularies, duplicates and over-long
lists or text are refused. The description is a model claim about the images, not verified
truth (ADR 0020), and the raw reply is always kept beside it.

:func:`parse_reply` applies the config's pinned parse rule:

- ``json-object-optional-fence``: the whole reply, stripped of surrounding whitespace and of at
  most one surrounding Markdown code fence, must be exactly one JSON object;
- ``key-value-lines``: one ``key: value`` line per key (lists comma-separated), for checkpoints
  that keep a line format better than JSON;
- ``person-line-then-json``: the two-step reply (v2 form). Its first line is ``person: <answer>``,
  the first word of the model's first turn (see :func:`two_step_reply`); the rest must be
  exactly one JSON object (optional fence) with the other five keys and no ``person``.

Nothing is searched for, repaired or completed, so schema validity measures the model, not
the parser.
"""

import json
from dataclasses import dataclass
from typing import Annotated, Literal, Self

from argus_contracts.common import ContractModel
from pydantic import Field, ValidationError, model_validator

SCHEMA_ID = "argus.vlm-description/v1"

Person = Literal["yes", "no", "unclear"]
Support = Literal["roof", "ground", "water", "other", "unclear", "none"]
Landmark = Literal[
    "building", "roof", "tree", "water", "awning", "road", "vehicle", "boat", "debris"
]
Condition = Literal["flooding", "dark", "shadow", "occlusion", "blur"]
Uncertainty = Literal["small", "partly_hidden", "not_person", "surface", "view"]

PERSON: tuple[str, ...] = Person.__args__
SUPPORT: tuple[str, ...] = Support.__args__
LANDMARKS: tuple[str, ...] = Landmark.__args__
CONDITIONS: tuple[str, ...] = Condition.__args__
UNCERTAINTIES: tuple[str, ...] = Uncertainty.__args__
MAX_LANDMARKS = 4
MAX_CONDITIONS = 3
MAX_UNCERTAINTIES = 3
MAX_DESCRIPTION_CHARS = 200


class Description(ContractModel):
    person: Person
    """Is there a person in the crop?"""
    support: Support
    """What the person stands or sits on; ``none`` when there is no person."""
    landmarks: Annotated[tuple[Landmark, ...], Field(max_length=MAX_LANDMARKS)]
    """Landmarks visible in the context image."""
    conditions: Annotated[tuple[Condition, ...], Field(max_length=MAX_CONDITIONS)]
    uncertain: Annotated[tuple[Uncertainty, ...], Field(max_length=MAX_UNCERTAINTIES)]
    """What makes the answer uncertain; empty when the model reports no uncertainty."""
    description: Annotated[str, Field(min_length=1, max_length=MAX_DESCRIPTION_CHARS)]

    @model_validator(mode="after")
    def _unique(self) -> Self:
        for name in ("landmarks", "conditions", "uncertain"):
            values = getattr(self, name)
            if len(set(values)) != len(values):
                raise ValueError(f"{name} must not repeat a value")
        if not self.description.strip():
            raise ValueError("description must not be blank")
        return self


@dataclass(frozen=True)
class ParsedReply:
    description: Description | None
    error: str | None
    """Why the reply is not a valid description: ``not_json``, ``not_object``,
    ``not_key_value_lines`` or ``schema: <field>: <problem>``."""

    @property
    def valid(self) -> bool:
        return self.description is not None


def _strip_fence(text: str) -> str:
    if not text.startswith("```"):
        return text
    lines = text.split("\n")
    if len(lines) < 2 or lines[-1].strip() != "```":
        return text
    opening = lines[0][3:].strip().lower()
    if opening not in ("", "json"):
        return text
    return "\n".join(lines[1:-1]).strip()


def _validate(value: dict) -> ParsedReply:
    try:
        # JSON-mode strict validation: no coercion, but JSON arrays are the tuples.
        return ParsedReply(Description.model_validate_json(json.dumps(value), strict=True), None)
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"]) or "object"
        return ParsedReply(None, f"schema: {where}: {first['msg']}"[:300])


def parse_json_object(text: str) -> ParsedReply:
    """``json-object-optional-fence``: the whole reply is one JSON object."""

    body = _strip_fence(text.strip())
    try:
        value = json.loads(body)
    except ValueError:
        return ParsedReply(None, "not_json")
    if not isinstance(value, dict):
        return ParsedReply(None, "not_object")
    return _validate(value)


LIST_KEYS = ("landmarks", "conditions", "uncertain")
KEYS = ("person", "support", *LIST_KEYS, "description")
EMPTY_LIST = ("", "[]", "none")


def parse_key_value_lines(text: str) -> ParsedReply:
    """``key-value-lines``: one ``key: value`` line per key, each key exactly once.

    List values are comma-separated; an empty value, ``[]`` or ``none`` is an empty list.
    Any other line, an unknown or repeated key, or a missing key makes the reply invalid.
    """

    value: dict = {}
    for line in text.strip().splitlines():
        if not line.strip():
            continue
        key, sep, raw = line.partition(":")
        key = key.strip()
        if not sep or key not in KEYS:
            return ParsedReply(None, "not_key_value_lines")
        if key in value:
            return ParsedReply(None, f"schema: {key}: repeated")
        raw = raw.strip()
        if key in LIST_KEYS:
            value[key] = (
                [] if raw.lower() in EMPTY_LIST else [item.strip() for item in raw.split(",")]
            )
        else:
            value[key] = raw
    missing = [key for key in KEYS if key not in value]
    if missing:
        return ParsedReply(None, f"schema: {missing[0]}: missing")
    return _validate(value)


def two_step_reply(first_turn: str, second_turn: str) -> str:
    """The reply of the two-step form: ``person: <first word of turn 1>`` and turn 2.

    The first word is lowercased and loses trailing punctuation ("Yes," is ``yes``), as a
    per-field answer does; whether it is in the vocabulary is still checked strictly.
    """

    words = first_turn.strip().split(maxsplit=1)
    person = words[0].lower().rstrip(".,!:;") if words else ""
    return f"person: {person}\n{second_turn.strip()}"


def parse_person_line_then_json(text: str) -> ParsedReply:
    """``person-line-then-json``: ``person: <answer>`` then one JSON object without ``person``."""

    head, _, body = text.partition("\n")
    key, sep, person = head.partition(":")
    if key.strip() != "person" or not sep:
        return ParsedReply(None, "schema: person: missing")
    body = _strip_fence(body.strip())
    try:
        value = json.loads(body)
    except ValueError:
        return ParsedReply(None, "not_json")
    if not isinstance(value, dict):
        return ParsedReply(None, "not_object")
    if "person" in value:
        return ParsedReply(None, "schema: person: repeated")
    return _validate({"person": person.strip(), **value})


PARSERS = {
    "json-object-optional-fence": parse_json_object,
    "key-value-lines": parse_key_value_lines,
    "person-line-then-json": parse_person_line_then_json,
}


def parse_reply(text: str, rule: str = "json-object-optional-fence") -> ParsedReply:
    """Apply the config's pinned parse rule. Nothing is searched for, repaired or completed."""

    return PARSERS[rule](text)


def json_schema() -> dict:
    return Description.model_json_schema()
