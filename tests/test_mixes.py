"""The estimate for unrecorded traffic, and the proof that a change empties every layer."""

import pytest

from warmstart.client import Settings
from warmstart.key import fingerprint
from warmstart.prompt import load_knowledge
from warmstart.replay import ModelAnswer, Row, summarize
from warmstart.run_invalidation import changes, run
from warmstart.run_layers import monthly_rent
from warmstart.run_mixes import Borrowed, describe, kind_of, recorded_by_kind, without_tail
from warmstart.semantic import Embedder
from warmstart.store import load_store
from warmstart.traffic import Ask, Request, make_traffic


def test_every_kind_of_question_in_every_mix_has_a_recorded_one_to_borrow_from():
    recorded = recorded_by_kind("baseline-main.jsonl", False)
    for mix in ("fewer-repeats", "more-repeats"):
        assert {kind_of(r) for r in make_traffic(1000, mix)} <= recorded.keys()


def test_it_borrows_from_the_same_kind():
    stream = make_traffic(300)
    kinds = sorted({kind_of(r) for r in stream})
    recorded = {kind: [ModelAnswer("x", float(n), 0.0)] for n, kind in enumerate(kinds)}
    model = Borrowed(recorded, stream)
    assert all(model.answer(r.ask).usd == kinds.index(kind_of(r)) for r in stream)


def test_a_wording_always_behaves_the_same_way_whoever_asks():
    """If the model asks for the record once, it does so for everyone, and nothing is saved."""
    text = "Do you ship to Canada?"
    stream = [
        Request(Ask(text, customer.id, "standard"), "q", "ships-canada", "common")
        for customer in load_store().customers
    ]
    answers = [ModelAnswer("x", 1.0, ms, bool(ms % 2)) for ms in range(40)]
    model = Borrowed({kind_of(stream[0]): answers}, stream)
    found = [model.answer(r.ask) for r in stream]
    assert len({a.saw_record for a in found}) == 1
    assert len({a.ms for a in found}) > 5  # but not everyone waits equally long
    assert [model.answer(r.ask) for r in stream] == found


def rows(*wanted):
    return [
        Row("q", "?", "c01", bucket, verdict, "exact", 0, 0.001, 1.0) for bucket, verdict in wanted
    ]


def test_hits_on_rare_questions_can_be_left_out():
    summary = summarize(rows(("common", "right"), ("common", "miss"), ("tail", "right")))
    ask = Ask("?", "c01", "standard")
    stream = [Request(ask, "q", "a", bucket) for bucket in ("common", "common", "tail")]
    assert summary.hit_rate == pytest.approx(2 / 3)
    assert without_tail(summary, stream) == pytest.approx(1 / 3)


def test_the_rent_is_in_the_monthly_cost():
    summary = summarize(rows(("common", "miss"), ("customer", "miss"), ("tail", "miss")))
    without = describe([summary], "no cache")["usd a month"]
    assert describe([summary], "prefix")["usd a month"] == pytest.approx(without + monthly_rent())
    assert monthly_rent() == pytest.approx(3.47, abs=0.01)


# ---- a change halfway through the traffic


@pytest.fixture(scope="module")
def embed():
    return Embedder()


def test_changing_one_word_of_the_prompt_empties_both_layers(redis, embed):
    options = changes(Settings(), load_knowledge())
    after = run(redis, embed, options["the prompt, by one word"], watching=True)
    assert after["old replies used, exact"] == after["old replies used, semantic"] == 0
    assert after["hits in the last 100"] > 10  # it fills up again
    careless = run(redis, embed, options["the prompt, by one word"], watching=False)
    assert careless["old replies used, exact"] > 20
    assert careless["old replies used, semantic"] > 20


@pytest.mark.parametrize(
    "change", ["a policy", "the prompt, by one word", "reindex, one item sells out"]
)
def test_the_providers_cache_is_replaced_too(change):
    """It is filed under a fingerprint of the instructions (see test_prefix.py)."""
    before = load_knowledge()
    _, after = changes(Settings(), before)[change]
    assert fingerprint(after.system) != fingerprint(before.system)
