"""What two questions must have in common to share a reply. Tuning questions only."""

import pytest

from warmstart.details import FILLER, SAME, details
from warmstart.questions import load_bank


def test_no_word_is_in_two_lists():
    words = [w for listed in SAME.values() for w in listed.split()]
    assert len(words) == len(set(words))
    assert not FILLER & set(words)


@pytest.mark.parametrize(
    "a, b",
    [(t.cached, t.asked) for t in load_bank().twins if t.split == "tune" and t.kind != "same"],
)
def test_near_twins_differ(a, b):
    assert details(a) != details(b)


DIFFERENT = [
    ("How do I open an account?", "How do I close an account?"),
    ("Can I send back a damaged mug?", "Can I send back an undamaged mug?"),
    ("Which is taller, the Dune rug or the Moss small rug?", "Which is heavier, the Dune rug or "
     "the Moss small rug?"),
    ("How much are 2 Robin 4-slice toasters?", "How much are 4 Robin 2-slice toasters?"),
    ("How much are 2 mugs and 2 throws?", "How much are 2 mugs and a throw?"),
    ("Do you ship from Denver?", "Do you ship to Denver?"),
    ("Do you have Plus?", "Do I have Plus?"),
    ("Is there a zorbel?", "Is there a quandle?"),
]  # fmt: skip


@pytest.mark.parametrize("a, b", DIFFERENT)
def test_one_small_word_is_enough(a, b):
    assert details(a) != details(b)


ALIKE = [
    ("How much is the Dune rug?", "What does the Dune rug cost?"),
    ("Which is cheaper, the Dune rug or the Moss small rug?", "Which is cheaper, the Moss small "
     "rug or the Dune rug?"),
    ("I need to cancel my order", "i need to cancell my order pls"),
    ("How much are two Dune rugs?", "How much are 2 Dune rugs?"),
]  # fmt: skip


@pytest.mark.parametrize("a, b", ALIKE)
def test_other_words_for_the_same_thing_match(a, b):
    assert details(a) == details(b)


def test_only_filler_leaves_nothing():
    assert details("hi, can you help me please?") == ()
    assert details("???") == ()
