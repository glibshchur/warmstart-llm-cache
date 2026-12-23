"""The page for a support lead says what the figures say, also when the news is bad."""

import re
from html import unescape

import pytest

from warmstart.dashboard import checks, headline, lead, render, reply_item, top_of_axis, verdict
from warmstart.replay import Row
from warmstart.run_dashboard import collect, most_reused
from warmstart.traffic import Ask

GOOD = {
    "questions": 1000,
    "a month": 400_000,
    "usd without": 600.0,
    "usd discount only": 100.0,
    "usd now": 60.0,
    "reused": 200,
    "wrong": 1,
    "leaks": 0,
    "bigger test": {
        "questions": 20_000,
        "reused": 2000,
        "wrong": 8,
        "leaks": 0,
        "wrong, could be": 0.007,
    },
    "discounted": 1.0,
    "ms now": 600.0,
    "ms without": 500.0,
    "ms saved": 0.4,
    "ms new": 650.0,
    "blocks": [{"same words": 2, "same meaning": 0}, {"same words": 20, "same meaning": 11}],
    "replies": [
        {
            "question": "Do you ship to Canada?",
            "reply": "Yes, for $19.95.",
            "plus": False,
            "times": 9,
            "wrong": 1,
            "personal": False,
        }
    ],
}


BIGGER = GOOD["bigger test"]


def text(page: str) -> str:
    body = page[page.index("<body>") :]
    return unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body)))


def test_a_good_run_reads_as_good():
    page = text(render(GOOD))
    assert "The assistant's bill falls by 83% with the discount alone" in page
    assert "All three checks pass, but only on made-up questions." in page
    assert "Needs attention" not in page
    assert "Clearly longer than the 0.50 s it took without the discount or saved replies." in page
    assert "A saved reply takes under 0.01 s." in page
    assert "$$" not in page and not re.search(r"\$[a-z{]", page)  # nothing left to fill in


@pytest.mark.parametrize(
    ("change", "name", "advice"),
    [
        ({"wrong": 2}, "Wrong replies", "Don't reuse replies"),  # exactly 1% is not under 1%
        ({"leaks": 1}, "Private details shared", "Stop reusing replies now"),
        ({"bigger test": BIGGER | {"wrong": 20}}, "Wrong replies", "Don't reuse replies"),
        ({"bigger test": BIGGER | {"leaks": 1}}, "Private details shared", "Stop reusing"),
        ({"discounted": 0.94}, "Provider discount", "Ask the team"),
    ],
)
def test_each_problem_says_what_to_do(change, name, advice):
    found = checks(GOOD | change)
    assert [c.name for c in found if not c.ok] == [name]
    assert verdict(found).startswith(advice)
    assert unescape(render(GOOD | change)).count(verdict(found)) == 1


def card(change) -> str:
    return checks(GOOD | change)[0].detail


def test_the_wrong_replies_card_reads_in_plain_words():
    assert card({}) == (
        "About 1 in 250 saved replies didn't fit the question. Our limit is 1 in 100, and we "
        "checked enough to be confident we're under it."
    )
    none = card({"bigger test": BIGGER | {"wrong": 0}})
    assert none.startswith("Every saved reply fit the question. Our limit is 1 in 100, and")
    bad = card({"wrong": 4})
    assert "About 1 in 50" in bad and "shown first in the list below" in bad
    assert "confident" not in bad


def test_a_small_test_is_not_called_safe():
    few = {"reused": 107, "wrong": 0, "wrong, could be": 0.045}
    small = GOOD | {"bigger test": BIGGER | few}
    page = text(render(small))
    assert "Good so far, not proven" in page and "we checked too few" in page
    assert verdict(checks(small)).startswith("Don't send saved replies to customers yet")
    assert "All three checks pass" not in page and "Needs attention" not in page


def test_it_never_boasts_about_a_saving_that_is_not_there():
    worse = GOOD | {"usd discount only": 700.0}
    assert headline(worse) == "The assistant's bill doesn't fall"


def test_the_headline_claims_only_the_discount():
    said = headline(GOOD | {"usd now": 60.0, "usd discount only": 150.0})
    assert said == "The assistant's bill falls by 75% with the discount alone"


def test_the_saving_is_credited_to_what_caused_it():
    said = lead(GOOD)
    assert "provider brings it to $100. Reusing saved replies as well would bring it to $60" in said
    assert "answered 20% of the questions" in said


def test_it_says_whether_any_reply_in_the_list_is_wrong():
    fine = GOOD["replies"][0] | {"wrong": 0}
    assert "wrong question come first" in text(render(GOOD))
    assert "None of them went to the wrong question" in text(render(GOOD | {"replies": [fine]}))


def test_two_problems_give_two_instructions():
    both = verdict(checks(GOOD | {"wrong": 9, "discounted": 0.1}))
    assert "Don't reuse replies" in both and "Ask the team" in both
    assert "safe to keep" not in both


@pytest.mark.parametrize(
    ("wrong", "times", "said"),
    [(1, 1, "Reused once, and wrong"), (3, 3, "Wrong all 3 times"), (1, 9, "Wrong 1 of the 9")],
)
def test_how_often_a_reply_was_wrong(wrong, times, said):
    assert said in reply_item(GOOD["replies"][0] | {"wrong": wrong, "times": times})


def test_nothing_reused_is_not_an_error():
    empty = GOOD | {
        "reused": 0,
        "wrong": 0,
        "replies": [],
        "ms saved": None,
    }
    assert "answered 0% of the questions" in text(render(empty))


def test_text_from_customers_and_the_model_cannot_become_html():
    nasty = GOOD["replies"][0] | {"question": "<script>a()</script>", "reply": "<img src=x>"}
    assert "<script" not in reply_item(nasty) and "<img" not in reply_item(nasty)


def test_the_axis_always_fits_the_tallest_column():
    assert top_of_axis([{"same words": 2, "same meaning": 0}]) == 20
    assert top_of_axis([{"same words": 30, "same meaning": 10}]) == 40
    assert top_of_axis([{"same words": 30, "same meaning": 11}]) == 60


def row(verdict, saved_from, bucket="common", layer=None, usd=0.0, ms=1.0):
    return Row("q", "?", "c01", bucket, verdict, layer, saved_from, usd, ms)


def test_wrong_replies_are_listed_however_rarely_they_were_used():
    rows = [row("miss", None) for _ in range(12)]
    rows += [row("right", n) for n in range(11) for _ in range(3)] + [row("wrong", 11)]
    asks = [Ask(f"question {n}", "c01", "standard") for n in range(len(rows))]
    found = most_reused(rows, asks, [f"reply {n}" for n in range(len(rows))])
    assert len(found) == 10
    assert found[0]["question"] == "question 11" and found[0]["reply"] == "reply 11"
    assert (found[0]["wrong"], found[0]["times"], found[1]["times"]) == (1, 1, 3)


def test_the_figures_come_from_the_right_run():
    rows = [
        row("miss", None, usd=0.001, ms=900.0),
        row("right", 0, layer="exact"),
        row("leak", 0, layer="semantic"),
    ]
    without = [row("miss", None, usd=0.002, ms=500.0)] * 3
    discount = [row("miss", None, usd=0.0005)] * 3
    asks = [Ask("?", "c01", "plus")] * 3
    d = collect(rows, asks, ["reply"] * 3, without, discount, 0.5)
    assert d["usd without"] == pytest.approx(800)
    assert d["usd discount only"] == pytest.approx(200 + 3.47, abs=0.01)
    assert d["usd now"] == pytest.approx(0.001 / 3 * 400_000 + 3.47, abs=0.01)
    assert (d["ms saved"], d["ms new"]) == (1.0, 900.0)
    assert (d["reused"], d["wrong"], d["leaks"], d["ms without"]) == (2, 0, 1, 500.0)
    assert d["blocks"] == [{"same words": 1, "same meaning": 1}]
    assert d["replies"][0]["wrong"] == 1 and d["replies"][0]["plus"]
