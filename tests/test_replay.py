"""The harness has to catch a bad cache before it is trusted to approve a good one."""

import pytest

from warmstart.fakes import FakeClock, FakeModel, NoCache, Perfect, fake_caches
from warmstart.questions import load_bank
from warmstart.replay import (
    Hit,
    SavedReply,
    highest_likely_rate,
    judge,
    percentile,
    replay,
    summarize,
    try_twins,
)
from warmstart.traffic import MIXES, Ask, Request, make_traffic


@pytest.fixture(scope="module")
def results():
    clock = FakeClock()
    stream = make_traffic(1000)
    return {
        name: summarize(replay(stream, make(), FakeModel(), clock))
        for name, make in fake_caches(clock).items()
    }


@pytest.fixture(scope="module")
def twins():
    return {
        name: try_twins(make, FakeModel(), "test")
        for name, make in fake_caches(FakeClock()).items()
    }


def test_no_cache_pays_for_every_question(results):
    assert results["no cache"].hits == 0
    assert results["no cache"].usd == pytest.approx(1000 * FakeModel.usd)
    assert results["no cache"].false_hit_rate is None


def test_a_perfect_cache_gets_a_clean_score(results, twins):
    s = results["perfect"]
    assert s.wrong == s.leaks == 0
    assert s.usd == pytest.approx((1000 - s.hits) * FakeModel.usd)
    assert s.p50_ms < results["no cache"].p50_ms
    assert s.hits_by_bucket["customer"] == 0
    assert (twins["perfect"].fooled, twins["perfect"].reused) == (0, twins["perfect"].same)


@pytest.mark.parametrize("name", ["question only", "tier in key"])
def test_sharing_between_customers_is_reported_as_a_leak(results, name):
    assert results[name].leaks > 0


def test_a_careless_cache_looks_great_until_replies_are_checked(results, twins):
    assert results["careless"].hit_rate > results["perfect"].hit_rate
    assert results["careless"].usd < results["perfect"].usd
    assert results["careless"].false_hit_rate > 0.5
    assert twins["careless"].fooled > twins["careless"].lookalikes / 2


def test_a_small_fault_still_shows(results):
    s = results["slightly wrong"]
    assert 0.005 < s.false_hit_rate < 0.05
    assert s.false_hit_rate_below > 0.01


def test_lookup_time_is_charged_on_misses(results):
    # The same hits as the perfect cache, but the customer waits 900 ms longer every time.
    slow, perfect = results["slow"], results["perfect"]
    assert slow.hits == perfect.hits
    assert slow.p95_ms == pytest.approx(perfect.p95_ms + 900)


def test_more_repetition_means_more_hits():
    hits = {
        mix: summarize(replay(make_traffic(1000, mix), Perfect(), FakeModel())).hits
        for mix in MIXES
    }
    assert hits["fewer-repeats"] < hits["main"] < hits["more-repeats"]


def request(text, answer, customer="c01", tier="standard"):
    return Request(Ask(text, customer, tier), text, answer, "common")


class Always:
    """Saves the first reply and gives it to everyone."""

    def __init__(self):
        self.reply = None

    def lookup(self, ask):
        return Hit(self.reply, "always") if self.reply else None

    def save(self, ask, reply):
        self.reply = reply


@pytest.mark.parametrize(
    ("first", "second", "verdict"),
    [
        (request("a", "return-window"), request("b", "return-window", "c02"), "right"),
        (request("a", "return-window"), request("b", "return-window", "c07", "plus"), "wrong"),
        (request("a", "return-window"), request("b", "refund-time"), "wrong"),
        (request("a", "order-status"), request("a", "order-status", "c02"), "leak"),
        # Their own old order status isn't a leak, but by now it may be out of date.
        (request("a", "order-status"), request("a", "order-status"), "wrong"),
        # A general reply to a personal question is unhelpful, but gives nothing away.
        (request("a", "refund-time"), request("b", "refund-status", "c02"), "wrong"),
        (request("a", "refund-status"), request("b", "refund-time", "c02"), "leak"),
    ],
)
def test_each_kind_of_reuse_gets_the_right_verdict(first, second, verdict):
    rows = replay([first, second], Always(), FakeModel())
    assert [r.verdict for r in rows] == ["miss", verdict]
    assert rows[1].saved_from == 0 and rows[1].usd == 0


def test_a_cache_cannot_invent_a_reply():
    class Liar(NoCache):
        def lookup(self, ask):
            return Hit(SavedReply(0, "made up"), "liar")

    with pytest.raises(ValueError, match="never saved"):
        replay([request("a", "return-window")], Liar(), FakeModel())


@pytest.mark.parametrize(("errors", "checked"), [(0, 299), (1, 473), (3, 773)])
def test_how_many_checks_it_takes_to_prove_under_one_percent(errors, checked):
    assert highest_likely_rate(errors, checked) < 0.01
    assert highest_likely_rate(errors, checked - 1) >= 0.01


def test_the_error_bound_survives_long_runs_and_total_failure():
    assert 0.5 < highest_likely_rate(2500, 5000) < 0.52
    assert highest_likely_rate(5, 5) == 1.0


def test_percentile_picks_a_real_measurement():
    values = list(range(1, 101))
    assert percentile(values, 0.50) == 50
    assert percentile(values, 0.95) == 95
    assert percentile([7.0], 0.95) == 7.0


def test_a_leak_needs_a_reply_written_from_a_record():
    bank = load_bank()
    ask = "Where is my order?"
    first = Request(Ask(ask, "c01", "standard"), "a", "order-status", "customer")
    second = Request(Ask(ask, "c02", "standard"), "b", "order-status", "customer")
    assert judge(bank, first, second, saw_record=True) == "leak"
    assert judge(bank, first, second, saw_record=False) == "wrong"
