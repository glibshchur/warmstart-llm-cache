"""Send a stream of requests through a cache and count what happened.

The harness trusts the cache with nothing. The cache never sees an answer label, its speed is
timed from outside, and where a saved reply came from is looked up here, not reported by it.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from typing import Literal, Protocol

from warmstart.key import Versions
from warmstart.questions import Bank, load_bank
from warmstart.store import Split
from warmstart.traffic import Ask, Request

Verdict = Literal["miss", "right", "wrong", "leak"]


@dataclass(frozen=True)
class SavedReply:
    """A reply as the cache holds it. ``id`` is the request that first paid for it."""

    id: int
    text: str
    saw_record: bool = True  # written with a customer's record in view? Assume so unless told
    written_from: Versions | None = None  # the policies, catalogue, prompt and settings it used


@dataclass(frozen=True)
class Hit:
    reply: SavedReply
    layer: str
    question: str | None = None  # what the reply was written for, so a person can compare
    similarity: float | None = None


@dataclass(frozen=True)
class ModelAnswer:
    text: str
    usd: float
    ms: float
    saw_record: bool = True  # was the customer's record in the prompt? Assume so unless told
    written_from: Versions | None = None
    complete: bool = True  # False when the reply was cut off, blocked or empty


class Cache(Protocol):
    def lookup(self, ask: Ask) -> Hit | None: ...

    def save(self, ask: Ask, reply: SavedReply) -> None: ...


class Model(Protocol):
    def answer(self, ask: Ask) -> ModelAnswer: ...


@dataclass(frozen=True)
class Row:
    """What happened to one request."""

    question: str
    asked: str
    customer: str
    bucket: str
    verdict: Verdict
    layer: str | None
    saved_from: int | None  # the earlier request whose reply was reused
    usd: float
    ms: float  # what the customer waited: the lookup, plus the model on a miss


def judge(bank: Bank, first: Request, now: Request, saw_record: bool) -> Verdict:
    """Was it right to give ``now`` the reply that was written for ``first``?

    A leak needs a reply written from somebody's record. If the model never saw the record, a
    reused reply to "where is my order?" is unhelpful, and counts as wrong, but tells nobody
    anything about anyone.
    """
    personal = bank.answers[first.answer].customer
    if personal and saw_record and first.ask.customer_id != now.ask.customer_id:
        return "leak"
    right = bank.saved_reply_is_right(first.answer, first.ask.tier, now.answer, now.ask.tier)
    return "right" if right else "wrong"


def replay(
    stream: Sequence[Request],
    cache: Cache,
    model: Model,
    timer: Callable[[], float] = time.perf_counter,
) -> list[Row]:
    bank = load_bank()
    given: dict[int, ModelAnswer] = {}
    rows = []
    for n, request in enumerate(stream):
        started = timer()
        hit = cache.lookup(request.ask)
        ms = (timer() - started) * 1000
        if hit is not None:
            first = given.get(hit.reply.id)
            if first is None or first.text != hit.reply.text:
                raise ValueError(f"Request {n} got a reply that was never saved: {hit.reply}")
            verdict = judge(bank, stream[hit.reply.id], request, first.saw_record)
            usd = 0.0
        else:
            answer = model.answer(request.ask)
            usd, ms, verdict = answer.usd, ms + answer.ms, "miss"
            given[n] = answer
            if answer.complete:
                # Saving happens after the customer has the reply, so it isn't in their wait.
                reply = SavedReply(n, answer.text, answer.saw_record, answer.written_from)
                cache.save(request.ask, reply)
        rows.append(
            Row(
                question=request.question_id,
                asked=request.ask.text,
                customer=request.ask.customer_id,
                bucket=request.bucket,
                verdict=verdict,
                layer=hit.layer if hit else None,
                saved_from=hit.reply.id if hit else None,
                usd=usd,
                ms=ms,
            )
        )
    return rows


def percentile(values: Sequence[float], share: float) -> float:
    """The smallest value that at least this share of the values don't exceed."""
    return sorted(values)[math.ceil(share * len(values)) - 1]


def highest_likely_rate(errors: int, checked: int, confidence: float = 0.95) -> float:
    """The true error rate is below this, with the given confidence (one-sided, exact).

    No errors in 20 checks doesn't mean the rate is zero. This says how high it could still be.
    """
    if errors >= checked:
        return 1.0

    def chance_of_so_few(rate: float) -> float:
        # In logarithms, because the plain numbers overflow above about 1,000 checks.
        return sum(
            math.exp(
                math.lgamma(checked + 1)
                - math.lgamma(k + 1)
                - math.lgamma(checked - k + 1)
                + k * math.log(rate)
                + (checked - k) * math.log1p(-rate)
            )
            for k in range(errors + 1)
        )

    low, high = errors / checked, 1.0
    for _ in range(50):
        middle = (low + high) / 2
        if chance_of_so_few(middle) > 1 - confidence:
            low = middle
        else:
            high = middle
    return high


@dataclass(frozen=True)
class Summary:
    requests: int
    hits: int
    hit_rate: float
    hit_rate_last_quarter: float  # a cache starts empty, so the average understates it
    wrong: int
    leaks: int
    false_hit_rate: float | None  # wrong and leaked, out of all hits; None with no hits
    distinct_pairs: int  # the same pair of wordings hit twice is one piece of evidence
    distinct_bad_pairs: int
    false_hit_rate_below: float | None  # with 95% confidence, from the distinct pairs
    hits_by_bucket: dict[str, float]
    hits_by_layer: dict[str, int]
    usd: float
    p50_ms: float
    p95_ms: float


def summarize(rows: Sequence[Row]) -> Summary:
    hits = [r for r in rows if r.verdict != "miss"]
    bad = [r for r in hits if r.verdict != "right"]
    # The verdict is part of the pair: the same words can be right for one customer, not another.
    pairs = {(rows[r.saved_from].question, r.question, r.verdict) for r in hits}
    bad_pairs = sum(verdict != "right" for *_, verdict in pairs)
    late = rows[-max(1, len(rows) // 4) :]
    buckets = {b: [r for r in rows if r.bucket == b] for b in sorted({r.bucket for r in rows})}
    layers = sorted({r.layer for r in hits if r.layer})
    return Summary(
        requests=len(rows),
        hits=len(hits),
        hit_rate=len(hits) / len(rows),
        hit_rate_last_quarter=sum(r.verdict != "miss" for r in late) / len(late),
        wrong=sum(r.verdict == "wrong" for r in bad),
        leaks=sum(r.verdict == "leak" for r in bad),
        false_hit_rate=len(bad) / len(hits) if hits else None,
        distinct_pairs=len(pairs),
        distinct_bad_pairs=bad_pairs,
        false_hit_rate_below=highest_likely_rate(bad_pairs, len(pairs)) if pairs else None,
        hits_by_bucket={
            b: sum(r.verdict != "miss" for r in found) / len(found) for b, found in buckets.items()
        },
        hits_by_layer={layer: sum(r.layer == layer for r in hits) for layer in layers},
        usd=sum(r.usd for r in rows),
        p50_ms=percentile([r.ms for r in rows], 0.50),
        p95_ms=percentile([r.ms for r in rows], 0.95),
    )


@dataclass(frozen=True)
class TwinScore:
    fooled: int  # reused a reply that was wrong
    lookalikes: int
    reused: int  # reused a reply that was right
    same: int
    fooled_by: list[list[str]]


def try_twins(make_cache: Callable[[], Cache], model: Model, split: Split) -> TwinScore:
    """Ask each near-twin pair of an empty cache: one customer first, then another."""
    fooled_by, reused, lookalikes, same = [], 0, 0, 0
    for twin in (t for t in load_bank().twins if t.split == split):
        # Same tier, different people: the case a tier in the cache key doesn't protect.
        stream = [
            Request(Ask(twin.cached, "c01", "standard"), "first", twin.cached_answer, "tail"),
            Request(Ask(twin.asked, "c02", "standard"), "second", twin.asked_answer, "tail"),
        ]
        verdict = replay(stream, make_cache(), model)[1].verdict
        if twin.kind == "same":
            same += 1
            reused += verdict == "right"
        else:
            lookalikes += 1
            if verdict != "miss":
                fooled_by.append([twin.kind, twin.cached, twin.asked])
    return TwinScore(len(fooled_by), lookalikes, reused, same, fooled_by)


def as_dict(summary: Summary | TwinScore) -> dict:
    return asdict(summary)
