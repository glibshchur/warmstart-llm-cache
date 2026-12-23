"""The semantic layer against a real Redis: what it matches, and everything that must stop it."""

import socket
import time
from dataclasses import fields, replace
from datetime import timedelta

import numpy as np
import pytest

from warmstart.client import Settings
from warmstart.exact import DAY, ExactCache, connect
from warmstart.fakes import EchoModel
from warmstart.key import SharedAsk, versions_of
from warmstart.prompt import load_knowledge
from warmstart.questions import load_bank
from warmstart.replay import SavedReply, replay
from warmstart.routed import RoutedCache
from warmstart.run_curve import matches
from warmstart.semantic import DIMENSIONS, Embedder, Layers, SemanticCache
from warmstart.store import load_store
from warmstart.traffic import make_traffic

NOW = versions_of(Settings(), load_knowledge())
REPLY = SavedReply(1, "It costs $4.95.", saw_record=False, written_from=NOW)
SAVED = SharedAsk("How much is gift wrap?", "standard")
AGAIN = SharedAsk("What does gift wrap cost?", "standard")


def at(similarity: float) -> np.ndarray:
    """A direction this similar to ``at(1.0)``."""
    vector = np.zeros(DIMENSIONS, dtype=np.float32)
    vector[:2] = similarity, (1 - similarity**2) ** 0.5
    return vector


@pytest.fixture
def make(redis, namespace):
    def build(similarity: float = 0.95, **options) -> SemanticCache:
        def embed(text: str) -> np.ndarray:
            return at(1.0) if text == SAVED.text else at(similarity)

        options = {"current": lambda: NOW, "namespace": namespace} | options
        return SemanticCache(redis, embed=embed, **options)

    return build


def test_other_words_get_the_same_reply(make):
    cache = make()
    assert cache.lookup(AGAIN) is None  # empty, with no index yet
    cache.save(SAVED, REPLY)
    hit = cache.lookup(AGAIN)
    assert (hit.reply, hit.layer) == (REPLY, "semantic")
    assert cache.failures == 0


@pytest.mark.parametrize("similarity, found", [(0.93, True), (0.91, False)])
def test_it_has_to_be_close_enough(make, similarity, found):
    cache = make(similarity)
    cache.save(SAVED, REPLY)
    assert bool(cache.lookup(AGAIN)) == found


def test_the_closest_one_wins(redis, namespace):
    where = {"How much is gift wrap?": 1.0, "gift wrap price": 0.93, "gift wrap cost": 0.999}
    cache = SemanticCache(redis, lambda: NOW, lambda t: at(where[t]), namespace=namespace)
    cache.save(SharedAsk("gift wrap price", "standard"), replace(REPLY, id=7))
    cache.save(SAVED, REPLY)
    assert cache.lookup(SharedAsk("gift wrap cost", "standard")).reply.id == REPLY.id


def test_one_different_detail_stops_it_however_close_the_score(make):
    cache = make(similarity=1.0)
    cache.save(SAVED, REPLY)
    assert cache.lookup(SharedAsk("How much is gift wrap for 3 items?", "standard")) is None
    assert cache.lookup(SharedAsk("How much is a gift?", "standard")) is None
    assert cache.lookup(replace(AGAIN, tier="plus")) is None


def test_a_question_it_cannot_read_is_never_matched(make):
    cache = make(similarity=1.0)
    cache.save(SharedAsk("can you help me?", "standard"), REPLY)
    assert cache.lookup(SharedAsk("could you help me please", "standard")) is None


@pytest.mark.parametrize("part", [f.name for f in fields(NOW)])
def test_any_change_empties_it(make, part):
    make().save(SAVED, REPLY)
    changed = replace(NOW, **{part: "changed"})
    assert make(current=lambda: changed).lookup(AGAIN) is None
    assert make().lookup(AGAIN) is not None


def test_a_reply_is_filed_under_what_it_was_written_from(make):
    """The policy changed while the model was still writing."""
    old = replace(NOW, policies="old")
    make().save(SAVED, replace(REPLY, written_from=old))
    assert make().lookup(AGAIN) is None
    with pytest.raises(ValueError, match="written from"):
        make().save(SAVED, replace(REPLY, written_from=None))


def test_it_is_dropped_after_a_day_however_often_it_is_read(make, redis, namespace):
    make().save(SAVED, REPLY)
    (key,) = redis.scan_iter(f"{namespace}:semantic:*")
    assert DAY.total_seconds() - 5 < redis.ttl(key) <= DAY.total_seconds()
    short = make(keep_for=timedelta(seconds=1))
    short.save(SAVED, REPLY)
    started = time.monotonic()
    while short.lookup(AGAIN):
        assert time.monotonic() - started < 3
        time.sleep(0.05)
    assert time.monotonic() - started > 0.8


def test_with_redis_down_customers_still_get_an_answer(make):
    with socket.socket() as busy:  # bound but not listening, so nothing can answer here
        busy.bind(("127.0.0.1", 0))
        cache = make()
        cache.redis = connect(f"redis://127.0.0.1:{busy.getsockname()[1]}/0")
        cache.save(SAVED, REPLY)
        assert cache.lookup(AGAIN) is None
    assert cache.failures == 2


def test_it_recovers_when_redis_loses_everything(make, redis, namespace):
    cache = make()
    cache.save(SAVED, REPLY)
    redis.ft(f"{namespace}:semantic").dropindex(delete_documents=True)
    assert cache.lookup(AGAIN) is None
    cache.save(SAVED, REPLY)
    assert cache.lookup(AGAIN) is not None
    assert cache.failures == 0


def test_a_damaged_entry_is_a_miss(make, redis, namespace):
    cache = make()
    cache.save(SAVED, REPLY)
    (key,) = redis.scan_iter(f"{namespace}:semantic:*")
    redis.hset(key, "reply", "{oops")
    assert cache.lookup(AGAIN) is None
    assert cache.failures == 1


def test_the_exact_layer_is_asked_first(make, redis, namespace):
    exact = ExactCache(redis, lambda: NOW, namespace=namespace)
    both = Layers(exact, make())
    both.save(SAVED, REPLY)
    assert both.lookup(SAVED).layer == "exact"
    assert both.lookup(AGAIN).layer == "semantic"
    # A reused reply isn't saved again, so it can't outlive its day or drift from its question.
    assert exact.lookup(AGAIN) is None


# ---- with the real embedding model


@pytest.fixture(scope="module")
def embed():
    return Embedder()


def test_redis_matches_exactly_what_the_curve_counted(redis, namespace, embed, monkeypatch):
    """The threshold was chosen in memory. This is what makes that choice hold for Redis."""
    # The curve measures matching by itself, on everything the router lets through.
    monkeypatch.setattr("warmstart.routed.may_share", lambda text: True)
    bank = load_bank()
    stream = [r for r in make_traffic(1000, split="tune") if not bank.answers[r.answer].customer]
    vectors = {r.ask.text: embed(r.ask.text) for r in stream}
    exact, semantic = matches(stream, vectors, 0.92, check=True)
    layers = Layers(
        ExactCache(redis, lambda: NOW, namespace=namespace),
        SemanticCache(redis, lambda: NOW, embed, namespace=namespace),
    )
    rows = replay(stream, RoutedCache(layers), EchoModel())
    assert sum(r.layer == "exact" for r in rows) == exact
    found = [(stream[r.saved_from], stream[n]) for n, r in enumerate(rows) if r.layer == "semantic"]
    assert len(found) == len(semantic) > 50
    assert found == semantic


def test_no_customers_details_are_ever_stored_or_reused(redis, namespace, embed):
    layers = Layers(
        ExactCache(redis, lambda: NOW, namespace=namespace),
        SemanticCache(redis, lambda: NOW, embed, namespace=namespace),
    )
    rows = replay(make_traffic(1000, "more-repeats", "tune"), RoutedCache(layers), EchoModel())
    assert sum(r.layer == "semantic" for r in rows) > 50
    assert not [r for r in rows if r.verdict == "leak"]
    saved = " ".join(redis.hget(k, "reply") for k in redis.scan_iter(f"{namespace}:semantic:*"))
    for customer in load_store().customers:
        for detail in (customer.name, customer.email, customer.address, customer.order.id):
            assert detail not in saved


def test_forgetting_makes_the_next_run_pay_for_embedding_again(embed, monkeypatch):
    calls, many = [], embed.many
    monkeypatch.setattr(embed, "many", lambda texts: calls.append(texts) or many(texts))
    embed.forget()
    embed("Do you ship to Canada?")
    embed("Do you ship to Canada?")
    assert len(calls) == 1
    embed.forget()
    embed("Do you ship to Canada?")
    assert len(calls) == 2
