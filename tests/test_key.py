"""Change anything that could change the reply, and the key has to change too."""

from dataclasses import fields, replace

import pytest

from warmstart.client import Settings
from warmstart.key import SharedAsk, normalize, shared_key, versions_of
from warmstart.prompt import load_knowledge
from warmstart.questions import load_bank

ASK = SharedAsk("What's your return policy?", "standard")
SETTINGS, KNOWLEDGE = Settings(), load_knowledge()
KEY = shared_key(ASK, versions_of(SETTINGS, KNOWLEDGE))


def test_the_same_question_gives_the_same_key():
    assert shared_key(ASK, versions_of(Settings(), load_knowledge())) == KEY


@pytest.mark.parametrize(
    "changed",
    [
        {"model": "gemini-3.8-flash"},
        {"temperature": 0.5},
        {"thinking": "low"},
        {"max_output_tokens": 401},
    ],
    ids=lambda c: next(iter(c)),
)
def test_any_setting_changes_the_key(changed):
    assert shared_key(ASK, versions_of(replace(SETTINGS, **changed), KNOWLEDGE)) != KEY


def test_every_setting_is_covered_above():
    assert {f.name for f in fields(Settings)} == {
        "model",
        "temperature",
        "thinking",
        "max_output_tokens",
    }


@pytest.mark.parametrize(
    ("part", "version"),
    [("rules", "prompt"), ("policies", "policies"), ("catalogue", "catalogue")],
)
def test_one_changed_character_changes_the_key_and_says_which_part(part, version):
    edited = replace(KNOWLEDGE, **{part: getattr(KNOWLEDGE, part) + "."})
    old, new = versions_of(SETTINGS, KNOWLEDGE), versions_of(SETTINGS, edited)
    assert [f.name for f in fields(old) if getattr(old, f.name) != getattr(new, f.name)] == [
        version
    ]
    assert shared_key(ASK, new) != KEY


def test_the_tier_changes_the_key():
    assert shared_key(replace(ASK, tier="plus"), versions_of(SETTINGS, KNOWLEDGE)) != KEY


def test_the_shared_question_has_no_room_for_a_customer():
    assert {f.name for f in fields(SharedAsk)} == {"text", "tier"}


@pytest.mark.parametrize(
    ("one", "two"),
    [
        ("What's your return policy?", "  what’s your   RETURN policy "),
        ("Do you ship to Canada?!", "do you ship to canada"),
        ("Cafe\u0301 chairs", "Café chairs"),
    ],
)
def test_harmless_differences_share_a_key(one, two):
    assert normalize(one) == normalize(two)


@pytest.mark.parametrize(
    ("one", "two"),
    [
        ("Can I return it after 30 days?", "Can I return it after 60 days?"),
        ("Can I return opened bedding?", "Can't I return opened bedding?"),
        ("Is it 1.5 inches?", "Is it 15 inches?"),
        ("Does 5-10 fit?", "Does 510 fit?"),
        ("什么时候发货?", "可以退货吗?"),
        ("?", "!"),
    ],
)
def test_differences_that_matter_keep_separate_keys(one, two):
    assert normalize(one) != normalize(two)


def test_no_two_questions_with_different_answers_share_a_key():
    found: dict[str, set[str]] = {}
    for question in load_bank().questions:
        found.setdefault(normalize(question.text), set()).add(question.answer)
    assert [text for text, answers in found.items() if len(answers) > 1] == []
