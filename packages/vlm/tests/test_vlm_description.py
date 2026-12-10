"""The bounded description schema and both pinned parse rules."""

import importlib.util
import json
from pathlib import Path

import pytest
from argus_vlm import description as d

ROOT = Path(__file__).resolve().parents[3]
GOOD = {
    "person": "yes",
    "support": "roof",
    "landmarks": ["building", "tree"],
    "conditions": ["flooding"],
    "uncertain": [],
    "description": "A person stands on a grey roof.",
}


def reply(**changes) -> str:
    return json.dumps(GOOD | changes)


def test_a_valid_object_parses_exactly():
    parsed = d.parse_reply(" " + reply() + "\n")
    assert parsed.valid and parsed.error is None
    assert parsed.description.landmarks == ("building", "tree")


def test_one_surrounding_code_fence_is_allowed():
    assert d.parse_reply("```json\n" + reply() + "\n```").valid
    assert d.parse_reply("```\n" + reply() + "\n```").valid
    assert not d.parse_reply("```python\n" + reply() + "\n```").valid


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("No.", "not_json"),
        ('{"person": "yes", "no" or "unclear"}', "not_json"),
        (reply() + " trailing words", "not_json"),
        ("Sure! " + reply(), "not_json"),
        ("[1, 2]", "not_object"),
        (reply(person="maybe"), "schema: person"),
        (reply(support="balcony"), "schema: support"),
        (reply(landmarks=["building", "roof", "tree", "water", "awning"]), "schema: landmarks"),
        (reply(landmarks=["tree", "tree"]), "schema"),
        (reply(conditions=["fog"]), "schema: conditions"),
        (reply(uncertain="small"), "schema: uncertain"),
        (reply(description=""), "schema: description"),
        (reply(description="   "), "schema"),
        (reply(description="x" * 201), "schema: description"),
        (reply(extra=1), "schema: extra"),
        (json.dumps({k: v for k, v in GOOD.items() if k != "support"}), "schema: support"),
        (reply(person=True), "schema: person"),
    ],
)
def test_anything_else_is_invalid_and_never_repaired(text, error):
    parsed = d.parse_reply(text)
    assert not parsed.valid
    assert parsed.error.startswith(error)


def lines(**changes) -> str:
    values = {
        "person": "yes",
        "support": "roof",
        "landmarks": "building, tree",
        "conditions": "flooding",
        "uncertain": "none",
        "description": "A person stands on a grey roof.",
    } | changes
    return "\n".join(f"{k}: {v}" for k, v in values.items())


def test_key_value_lines_parse_to_the_same_description():
    parsed = d.parse_reply(" " + lines() + "\n", "key-value-lines")
    assert parsed.valid
    assert parsed.description == d.Description.model_validate(GOOD)
    for empty in ("", "[]", "none", "None"):
        assert d.parse_reply(lines(uncertain=empty), "key-value-lines").description.uncertain == ()


@pytest.mark.parametrize(
    ("text", "error"),
    [
        (lines() + "\nnote: extra", "not_key_value_lines"),
        (lines() + "\nperson: no", "schema: person: repeated"),
        ("\n".join(lines().splitlines()[:-1]), "schema: description: missing"),
        (lines(person="maybe"), "schema: person"),
        (lines(landmarks="building, building"), "schema"),
        ("Sure, here it is:\n" + lines(), "not_key_value_lines"),
    ],
)
def test_key_value_lines_are_strict(text, error):
    parsed = d.parse_reply(text, "key-value-lines")
    assert not parsed.valid and parsed.error.startswith(error)


def test_the_review_page_offers_exactly_the_schema_vocabularies():
    spec = importlib.util.spec_from_file_location(
        "vlm_reference_review", ROOT / "experiments" / "evaluation" / "vlm_reference_review.py"
    )
    page = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(page)
    assert page.PERSON == d.PERSON
    assert page.SUPPORT == d.SUPPORT
    assert page.LANDMARKS == d.LANDMARKS
    assert page.CONDITIONS == d.CONDITIONS


def test_every_prompt_names_every_value_it_allows():
    for path in (ROOT / "config" / "vlm" / "prompts").glob("*.txt"):
        text = path.read_text()
        for value in d.PERSON + d.SUPPORT + d.LANDMARKS + d.CONDITIONS + d.UNCERTAINTIES:
            assert value in text, (path.name, value)
        for key in d.KEYS:
            assert key in text, (path.name, key)


def test_per_field_answers_keep_the_first_line_and_stay_strict():
    from argus_vlm.model import field_answer

    assert field_answer("person", " Yes.\nMore text") == "yes"
    assert field_answer("landmarks", "Building, Tree") == "building, tree"
    assert field_answer("description", " A person on a roof. ") == "A person on a roof."
    assert field_answer("support", "") == ""
    assert field_answer("support", "none of the above") == "none of the above"
    joined = "\n".join(
        f"{k}: {field_answer(k, v)}"
        for k, v in [
            ("person", "Yes."),
            ("support", "Roof"),
            ("landmarks", "building"),
            ("conditions", "none"),
            ("uncertain", "none"),
            ("description", "A person."),
        ]
    )
    assert d.parse_reply(joined, "key-value-lines").valid


def test_the_two_step_reply_takes_person_from_turn_one_and_stays_strict():
    rest = (
        '{"support": "roof", "landmarks": ["tree"], "conditions": [], "uncertain": [], '
        '"description": "A person on a roof."}'
    )
    reply = d.two_step_reply("Yes, there is a person in Image 1.", "```json\n" + rest + "\n```")
    assert reply.startswith("person: yes\n")
    parsed = d.parse_reply(reply, "person-line-then-json")
    assert parsed.valid and parsed.description.person == "yes"
    assert d.parse_reply(d.two_step_reply("No.", rest), "person-line-then-json").valid
    for first, second, error in (
        ("Let me look.", rest, "schema: person"),
        ("", rest, "schema: person"),
        ("Yes", rest + ",", "not_json"),
        ("Yes", '{"person": "yes", ' + rest[1:], "schema: person: repeated"),
        ("Yes", "[]", "not_object"),
        ("Yes", rest.replace('"tree"', '"tree", "tree"'), "schema: object"),
    ):
        parsed = d.parse_reply(d.two_step_reply(first, second), "person-line-then-json")
        assert not parsed.valid and parsed.error.startswith(error), (first, parsed.error)
    assert not d.parse_reply(rest, "person-line-then-json").valid


def test_forced_answers_are_always_in_the_vocabulary_and_within_the_limits():
    from argus_vlm.model import forced_choice, forced_list

    assert forced_choice({"yes": -2.0, "no": -0.1, "unclear": -3.0}, d.PERSON) == "no"
    assert forced_choice({"yes": -1.0, "no": -1.0, "unclear": -1.0}, d.PERSON) == "yes"
    margins = {"building": 2.0, "roof": 0.5, "tree": -0.3, "water": 3.1, "road": 0.0, "boat": 1.0}
    assert forced_list(margins, 4) == ["water", "building", "boat", "roof"]
    assert forced_list(margins, 2) == ["water", "building"]
    assert forced_list({"blur": -1.0}, 3) == []
    record = {
        "person": forced_choice({p: float(i) for i, p in enumerate(d.PERSON)}, d.PERSON),
        "support": forced_choice({s: 0.0 for s in d.SUPPORT}, d.SUPPORT),
        "landmarks": forced_list({lm: 1.0 for lm in d.LANDMARKS}, d.MAX_LANDMARKS),
        "conditions": forced_list({c: 1.0 for c in d.CONDITIONS}, d.MAX_CONDITIONS),
        "uncertain": forced_list({u: 1.0 for u in d.UNCERTAINTIES}, d.MAX_UNCERTAINTIES),
        "description": "A person on a roof.",
    }
    assert d.parse_reply(json.dumps(record)).valid
