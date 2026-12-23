"""The exact-match layer against a real Redis: what it keeps, for how long, and what empties it."""

import socket
import time
from dataclasses import replace
from datetime import timedelta

import pytest

from warmstart.client import Settings
from warmstart.exact import DAY, ExactCache, connect
from warmstart.fakes import EchoModel
from warmstart.key import SharedAsk, versions_of
from warmstart.prompt import load_knowledge
from warmstart.replay import ModelAnswer, SavedReply, replay, summarize
from warmstart.routed import RoutedCache
from warmstart.traffic import Ask, make_traffic

ASK = SharedAsk("What's your return policy?", "standard")
NOW = versions_of(Settings(), load_knowledge())
REPLY = SavedReply(1, "Within 30 days.", saw_record=False, written_from=NOW)


@pytest.fixture
def cache(redis, namespace):
    return ExactCache(redis, lambda: NOW, namespace=namespace)


def test_the_same_question_gets_the_saved_reply(cache):
    assert cache.lookup(ASK) is None
    cache.save(ASK, REPLY)
    assert cache.lookup(SharedAsk("what's your RETURN policy", "standard")).reply == REPLY
    assert cache.lookup(ASK).layer == "exact"
    assert cache.failures == 0


def test_another_question_or_tier_does_not(cache):
    cache.save(ASK, REPLY)
    assert cache.lookup(SharedAsk("What's your refund policy?", "standard")) is None
    assert cache.lookup(SharedAsk(ASK.text, "plus")) is None


# ---- expiry


def test_a_reply_is_kept_for_a_day(cache, redis, namespace):
    cache.save(ASK, REPLY)
    (key,) = redis.scan_iter(f"{namespace}:*")
    assert DAY.total_seconds() - 5 < redis.ttl(key) <= DAY.total_seconds()


def test_an_expired_reply_is_gone_even_if_it_was_being_read(redis, namespace):
    cache = ExactCache(redis, lambda: NOW, keep_for=timedelta(seconds=1), namespace=namespace)
    cache.save(ASK, REPLY)
    saved = time.monotonic()
    reads = 0
    while cache.lookup(ASK):  # reading must not make it live longer
        reads += 1
        assert time.monotonic() - saved < 3
        time.sleep(0.05)
    assert reads > 5
    assert time.monotonic() - saved > 0.8


# ---- invalidation

EDITS = {
    "policy change": lambda s, k: (
        s,
        replace(k, policies=k.policies.replace("30 days", "14 days")),
    ),
    "catalogue reindex": lambda s, k: (s, replace(k, catalogue=k.catalogue.replace("$48", "$52"))),
    "prompt change": lambda s, k: (s, replace(k, rules=k.rules + "\n- Be brief.")),
    "model setting": lambda s, k: (replace(s, temperature=0.2), k),
    "another model": lambda s, k: (replace(s, model="gemini-3.8-flash"), k),
}


@pytest.mark.parametrize("edit", EDITS.values(), ids=EDITS.keys())
def test_a_change_stops_every_older_reply(redis, namespace, edit):
    before = (Settings(), load_knowledge())
    after = edit(*before)
    assert after != before  # an edit that found nothing to replace would prove nothing
    now = [before]

    class ChangesHalfway(ExactCache):
        asked = 0

        def lookup(self, ask):
            self.asked += 1
            if self.asked == 201:
                now[0] = after
            return super().lookup(ask)

    cache = ChangesHalfway(redis, lambda: versions_of(*now[0]), namespace=namespace)
    # Only general questions, so that every one of them reaches the shared cache.
    stream = [r for r in make_traffic(1200, "more-repeats") if r.bucket == "common"][:400]
    shared = Unrouted(cache)
    rows = replay(stream, shared, EchoModel(lambda: now[0]))
    old, new = rows[:200], rows[200:]
    assert sum(r.verdict != "miss" for r in old) > 20
    assert sum(r.verdict != "miss" for r in new) > 20  # it fills up again
    assert [r.saved_from for r in new if r.saved_from is not None and r.saved_from < 200] == []


class Unrouted:
    def __init__(self, shared):
        self.shared = shared

    def lookup(self, ask):
        return self.shared.lookup(SharedAsk(ask.text, ask.tier))

    def save(self, ask, reply):
        self.shared.save(SharedAsk(ask.text, ask.tier), reply)


def test_a_reindex_that_changes_nothing_keeps_every_reply(redis, namespace):
    rebuilt = replace(load_knowledge(), catalogue="".join(list(load_knowledge().catalogue)))
    cache = ExactCache(redis, lambda: versions_of(Settings(), rebuilt), namespace=namespace)
    cache.save(ASK, REPLY)
    assert cache.lookup(ASK) is not None


def test_a_policy_that_changes_while_the_model_is_writing(redis, namespace):
    now = [NOW]
    cache = ExactCache(redis, lambda: now[0], namespace=namespace)
    assert cache.lookup(ASK) is None
    now[0] = replace(NOW, policies="new")  # the change lands before the reply is finished
    cache.save(ASK, REPLY)
    assert cache.lookup(ASK) is None


def test_a_reply_of_unknown_origin_is_refused(cache):
    with pytest.raises(ValueError, match="written from"):
        cache.save(ASK, replace(REPLY, written_from=None))


# ---- when things go wrong


def test_with_redis_down_every_question_still_gets_an_answer():
    cache = ExactCache(connect("redis://127.0.0.1:1/0"), lambda: NOW)
    rows = replay(make_traffic(50), RoutedCache(cache), EchoModel())
    assert summarize(rows).hits == 0 and len(rows) == 50
    assert cache.failures > 50  # lookups and saves


def test_a_redis_that_never_replies_costs_a_tenth_of_a_second():
    with socket.create_server(("127.0.0.1", 0)) as silent:
        url = f"redis://127.0.0.1:{silent.getsockname()[1]}/0"
        cache = ExactCache(connect(url), lambda: NOW)
        started = time.monotonic()
        assert cache.lookup(ASK) is None
        assert time.monotonic() - started < 0.5
        assert cache.failures == 1


@pytest.mark.parametrize("damage", ["not json", "{}", "[]", "null", '{"id": 1}'])
def test_a_damaged_entry_is_a_miss(cache, redis, namespace, damage):
    cache.save(ASK, REPLY)
    (key,) = redis.scan_iter(f"{namespace}:*")
    redis.set(key, damage)
    assert cache.lookup(ASK) is None
    assert cache.failures == 1


def test_an_unfinished_reply_is_never_saved(cache):
    class CutOff:
        def answer(self, ask):
            return ModelAnswer("You can return it within", 0.01, 0.0, False, NOW, complete=False)

    ask = Ask("Do you sell lamps?", "c01", "standard")
    stream = [replace(make_traffic(1)[0], ask=ask)] * 3
    assert summarize(replay(stream, RoutedCache(cache), CutOff())).hits == 0


def test_behind_the_router_it_never_leaks(cache):
    rows = replay(make_traffic(1000, "more-repeats"), RoutedCache(cache), EchoModel())
    assert summarize(rows).leaks == 0
    assert summarize(rows).hits > 200
