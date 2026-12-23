from collections import Counter

import pytest

from warmstart.questions import load_bank
from warmstart.traffic import MIXES, assumptions, make_traffic

BANK = load_bank()


def test_the_same_seed_gives_the_same_stream():
    assert make_traffic(200) == make_traffic(200)
    assert make_traffic(200, seed=1) != make_traffic(200, seed=2)


@pytest.mark.parametrize("split", ["tune", "test"])
def test_a_stream_uses_only_its_own_split(split):
    assert {BANK.answers[r.answer].split for r in make_traffic(1000, split=split)} == {split}


@pytest.mark.parametrize("mix", MIXES)
def test_shares_match_the_assumptions(mix):
    counts = Counter(r.bucket for r in make_traffic(5000, mix))
    for bucket in ("common", "customer", "tail"):
        assert counts[bucket] / 5000 == pytest.approx(assumptions()["mixes"][mix][bucket], abs=0.03)


def test_only_the_customer_bucket_needs_customer_records():
    for r in make_traffic(1000):
        assert BANK.answers[r.answer].customer == (r.bucket == "customer")


def test_the_long_tail_hardly_repeats():
    # If the bank ran out of tail questions, "fewer repeats" would quietly stop being true.
    for mix in MIXES:
        tail = [r.answer for r in make_traffic(1000, mix) if r.bucket == "tail"]
        assert len(set(tail)) >= 0.9 * len(tail)


def test_a_request_shows_the_cache_no_label():
    ask = make_traffic(1)[0].ask
    assert set(vars(ask)) == {"text", "customer_id", "tier"}
