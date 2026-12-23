import random
from types import SimpleNamespace

import pytest

from warmstart.client import Finish, ModelReply, Settings
from warmstart.run_prefix import (
    SECONDS_APART,
    change_range,
    check_it_works,
    choose,
    describe,
    remembered,
)


def reply(cached, ms=100.0):
    return ModelReply("Hi.", Finish.STOP, 5000, cached, 20, ms)


def test_the_discount_shows_in_the_share_and_the_cost():
    replies = [reply(0), reply(4700), reply(4700), reply(4700)]
    assert remembered(replies) == 0.75
    found = describe(replies, Settings().model)
    full, cheap = 5000 * 0.30 + 20 * 2.5, 300 * 0.30 + 4700 * 0.03 + 20 * 2.5
    assert found["usd per 1,000"] == pytest.approx((full + 3 * cheap) / 4 / 1000)


def test_the_automatic_kind_has_to_earn_its_place():
    assert choose(0.95) == "automatic"
    assert choose(0.94) == "explicit"


def test_a_real_speedup_is_told_apart_from_luck():
    rng = random.Random(1)
    before = [rng.lognormvariate(6.4, 0.3) for _ in range(200)]
    same = [rng.lognormvariate(6.4, 0.3) for _ in range(200)]
    low, high = change_range(before, same, 0.5)
    assert low < 0 < high
    low, high = change_range(before, [ms * 0.7 for ms in same], 0.5)
    assert high < 0


def test_the_pace_is_that_of_400_000_questions_a_month():
    assert SECONDS_APART == pytest.approx(6.48)


def test_the_run_stops_if_the_explicit_cache_is_quietly_refused():
    check_it_works(SimpleNamespace(replies={"a": [reply(4700)] * 19, "b": [reply(0)]}))
    with pytest.raises(RuntimeError, match="0% of explicit"):
        check_it_works(SimpleNamespace(replies={"a": [reply(0)] * 20}))
