"""Where the wait comes from, and what can be done about it: ``make speed``. No key, no cost.

Needs Redis. Every time and price is a recorded one: the replies compared are the same replies.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
from datetime import date
from pathlib import Path
from uuid import uuid4

from warmstart.baseline import MONTHLY, RECORDINGS
from warmstart.client import Settings
from warmstart.exact import ExactCache, connect
from warmstart.fakes import NoCache
from warmstart.key import versions_of
from warmstart.prompt import load_knowledge
from warmstart.recording import RecordedModel, Recording
from warmstart.replay import Row, percentile, replay
from warmstart.routed import RoutedCache, record_at_once
from warmstart.router import route
from warmstart.run_layers import clean_up, monthly_rent
from warmstart.run_sharing import load
from warmstart.semantic import Embedder, Layers, SemanticCache
from warmstart.traffic import Ask, make_traffic

WAYS = {"asked again": False, "record at once": True}


def writing(recording: Recording) -> dict:
    """How much of a call is the model writing? Fits a line through reply length and time."""
    replies = [r for found in recording.replies.values() for r in found]
    tokens, ms = [r.output_tokens for r in replies], [r.ms for r in replies]
    fit = statistics.linear_regression(tokens, ms)
    typical = statistics.median(tokens)
    return {
        "tokens in a typical reply": typical,
        "ms a token": fit.slope,
        "ms writing a typical reply": fit.slope * typical,
        "ms before that": fit.intercept,
    }


def on_unseen_questions() -> dict:
    """Totals only. Of the questions the router doesn't call personal, who gets a record?"""
    found = {}
    for name in ("sealed", "mistyped, sealed"):
        for kind, own in (("personal", True), ("general", False)):
            asks = [
                Ask(text, "c01", "standard") for text, personal in load()[name] if personal == own
            ]
            missed = [ask for ask in asks if not route(ask).personal]
            found[f"{name}, {kind}"] = [sum(map(record_at_once, missed)), len(missed)]
    return found


def likely_change(before: list[Row], after: list[Row], share: float) -> list[float]:
    """The change in a percentile, as a 95% range, from drawing the same questions again."""
    rng, count, changes = random.Random(1), len(before), []
    for _ in range(1000):
        drawn = [rng.randrange(count) for _ in range(count)]
        a = percentile([before[i].ms for i in drawn], share)
        b = percentile([after[i].ms for i in drawn], share)
        changes.append(b / a - 1)
    changes.sort()
    return [changes[24], changes[974]]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true", help="write a dated file to results/")
    args = parser.parse_args()
    settings, redis = Settings(), connect()
    redis.ping()
    now, space = versions_of(settings, load_knowledge()), f"run-{uuid4().hex}"
    full = Recording(RECORDINGS / "baseline-main.jsonl", settings, prefix_cache=False)
    cheap = Recording(RECORDINGS / "prefix-main-explicit.jsonl", settings, prefix_cache="explicit")
    stream = make_traffic(1000)

    def all_layers(part: int) -> RoutedCache:
        name, embed = f"{space}:{part}", Embedder()  # a new one, so it remembers no question
        embed("warm up")
        first = ExactCache(redis, lambda: now, namespace=name)
        return RoutedCache(Layers(first, SemanticCache(redis, lambda: now, embed, namespace=name)))

    all_layers(99).lookup(stream[0].ask)
    setups = {
        "no cache": (lambda n: NoCache(), full, 0.0),
        "prefix": (lambda n: NoCache(), cheap, monthly_rent()),
        "all three": (all_layers, cheap, monthly_rent()),
    }
    rows: dict[str, dict[str, list[Row]]] = {}
    try:
        for setup, (make, recording, _) in setups.items():
            rows[setup] = {
                way: replay(stream, make(n), RecordedModel(recording, at_once=at_once))
                for n, (way, at_once) in enumerate(WAYS.items())
            }
    finally:
        clean_up(redis, space)

    result: dict = {"writing": {"no cache": writing(full), "prefix": writing(cheap)}}
    for setup, ways in rows.items():
        before = ways["asked again"]
        result[setup] = {}
        print(f"\n{setup}")
        for way, found in ways.items():
            ms = [r.ms for r in found]
            result[setup][way] = one = {
                "p50_ms": percentile(ms, 0.5),
                "p95_ms": percentile(ms, 0.95),
                "p99_ms": percentile(ms, 0.99),
                "p95 change, 95% range": likely_change(before, found, 0.95),
                "usd a month": sum(r.usd for r in found) / len(found) * MONTHLY + setups[setup][2],
            }
            low, high = one["p95 change, 95% range"]
            print(
                f"  {way:15} p50 {one['p50_ms']:4.0f}  p95 {one['p95_ms']:5.0f} "
                f"({low:+.0%} to {high:+.0%})  p99 {one['p99_ms']:5.0f}  ${one['usd a month']:.0f}"
            )

    # Which questions are the slow ones? Counted without reuse, where every question is asked.
    model = RecordedModel(cheap)
    asked_twice = {
        n
        for n, request in enumerate(stream)
        if model.answer(request.ask).saw_record and not route(request.ask).personal
    }
    before = rows["prefix"]["asked again"]
    slowest = sorted(range(len(before)), key=lambda n: -before[n].ms)[: len(before) // 20]
    caught = {n for n in asked_twice if record_at_once(stream[n].ask)}
    result["slow replies"] = {
        "asked twice": len(asked_twice),
        "of those, sent the record at once": len(caught),
        "slowest 5%": len(slowest),
        "of those, asked twice": len(asked_twice.intersection(slowest)),
        "records sent at once": sum(record_at_once(r.ask) for r in stream),
    }
    print()
    for name, value in (*result["writing"]["prefix"].items(), *result["slow replies"].items()):
        print(f"{name}: {value:.4g}")
    result["unseen questions"] = on_unseen_questions()
    print("\nGets the record at once, of those the router doesn't call personal:")
    for name, (sent, of) in result["unseen questions"].items():
        print(f"  {name}: {sent} of {of}")
    if args.save:
        path = Path("results") / f"{date.today()}-speed.json"
        path.write_text(json.dumps(result, indent=2) + "\n")
        print(f"\nSaved to {path}")


if __name__ == "__main__":
    main()
