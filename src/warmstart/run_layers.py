"""Replay the recorded baseline through the real cache layers: ``make layers``. No key, no cost.

Needs Redis. Every setup sees the same questions and the same recorded replies, prices and times.
Only the lookups are timed live, on this machine.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import date
from pathlib import Path
from uuid import uuid4

from redis import Redis

from warmstart.baseline import MONTHLY, RECORDINGS
from warmstart.client import Settings, price_for
from warmstart.exact import ExactCache, connect
from warmstart.fakes import EchoModel, NoCache
from warmstart.key import versions_of
from warmstart.prompt import load_knowledge
from warmstart.recording import RecordedModel, Recording
from warmstart.replay import Row, as_dict, percentile, replay, summarize, try_twins
from warmstart.routed import RoutedCache
from warmstart.run_fakes import HEADER, line
from warmstart.semantic import Embedder, Layers, SemanticCache
from warmstart.traffic import Ask, make_traffic

HOURS_A_MONTH = 730
PREFIX_TOKENS = 4748  # what Gemini says our cache holds


class Timed:
    """Times each lookup, so its cost shows on misses as well as hits."""

    def __init__(self, cache):
        self.cache, self.ms = cache, []

    def lookup(self, ask: Ask):
        started = time.perf_counter()
        found = self.cache.lookup(ask)
        self.ms.append((time.perf_counter() - started) * 1000)
        return found

    def save(self, ask: Ask, reply) -> None:
        self.cache.save(ask, reply)


def clean_up(redis: Redis, space: str) -> None:
    """Remove what one run put in Redis, and nothing else."""
    for index in redis.execute_command("FT._LIST"):
        if index.startswith(space):
            redis.ft(index).dropindex()
    for key in redis.scan_iter(f"{space}:*"):
        redis.delete(key)


def monthly_rent() -> float:
    """What keeping the explicit prefix cache costs."""
    return PREFIX_TOKENS * price_for(Settings().model).storage_hour * HOURS_A_MONTH / 1e6


def wrong_hits(rows: list[Row]) -> list[str]:
    return [
        f"{r.layer}: {r.asked}  <-  {rows[r.saved_from].asked}"
        for r in rows
        if r.verdict == "wrong"
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true", help="write a dated file to results/")
    args = parser.parse_args()
    settings, redis = Settings(), connect()
    redis.ping()  # fail here if it isn't running, not as 1,000 quiet misses
    now = versions_of(settings, load_knowledge())
    space = f"run-{uuid4().hex}"
    full = Recording(RECORDINGS / "baseline-main.jsonl", settings, prefix_cache=False)
    cheap = Recording(RECORDINGS / "prefix-main-explicit.jsonl", settings, prefix_cache="explicit")
    stream = make_traffic(1000)

    def exact(part: str = "main") -> RoutedCache:
        return RoutedCache(ExactCache(redis, lambda: now, namespace=f"{space}:{part}"))

    def ready() -> Embedder:
        """A new one for each run. One that has met these questions before answers from memory,
        and would hide what the embedding costs on every miss."""
        embed = Embedder()
        embed("warm up")
        return embed

    for_twins = ready()

    def layered(part: str, embed: Embedder) -> RoutedCache:
        name = f"{space}:{part}"
        first = ExactCache(redis, lambda: now, namespace=name)
        return RoutedCache(Layers(first, SemanticCache(redis, lambda: now, embed, namespace=name)))

    for warm_up in (exact("warm-up"), layered("warm-up", for_twins)):
        warm_up.lookup(stream[0].ask)  # load the word lists and the model, open the connection
    timed, timed_layers = Timed(exact()), Timed(layered("all", ready()))
    try:
        found = {
            "no cache": replay(stream, NoCache(), RecordedModel(full)),
            "exact": replay(stream, timed, RecordedModel(full)),
            "prefix": replay(stream, NoCache(), RecordedModel(cheap)),
            "exact+prefix": replay(stream, exact("both"), RecordedModel(cheap)),
            "exact+semantic": replay(stream, layered("two", ready()), RecordedModel(full)),
            "all three": replay(stream, timed_layers, RecordedModel(cheap)),
        }
        fresh = iter(range(1000))
        model = EchoModel()
        twins = {
            "no cache": try_twins(NoCache, model, "test"),
            "exact": try_twins(lambda: exact(f"twin{next(fresh)}"), model, "test"),
            "all three": try_twins(lambda: layered(f"twin{next(fresh)}", for_twins), model, "test"),
        }
        # The prefix cache holds no replies, so it can't change which question gets which.
        twins |= {"prefix": twins["no cache"], "exact+prefix": twins["exact"]}
        twins["exact+semantic"] = twins["all three"]
    finally:
        clean_up(redis, space)

    summaries = {name: summarize(rows) for name, rows in found.items()}
    print(HEADER)
    for name, summary in summaries.items():
        print(line(name, summary, summaries["no cache"], twins[name]))
    speed = {
        name: {"p50_ms": percentile(ms, 0.5), "p95_ms": percentile(ms, 0.95)}
        for name, ms in (("exact", timed.ms), ("exact and semantic", timed_layers.ms))
    }
    rent = monthly_rent()
    monthly = {
        n: s.usd / s.requests * MONTHLY + (rent if "prefix" in n or n == "all three" else 0)
        for n, s in summaries.items()
    }
    print(
        "\nThe rows with the prefix cache were recorded 40 minutes later. Compare their speed with"
    )
    print("each other only; `make prefix` compares it with no cache fairly, side by side.")
    print()
    for name, s in speed.items():
        print(f"Lookup alone, {name}: p50 {s['p50_ms']:.2f} ms, p95 {s['p95_ms']:.2f} ms")
    for name, s in summaries.items():
        print(
            f"{name}: ${s.usd:.2f}, ${monthly[name]:,.0f} a month, p50 {s.p50_ms:.0f} ms, "
            f"p95 {s.p95_ms:.0f} ms, {s.hits_by_layer} {s.hits_by_bucket}"
        )
    wrong = wrong_hits(found["all three"])
    print("\nWrong hits, all three:", *(wrong or ["none"]), sep="\n  ")
    if args.save:
        result = {
            "recordings": [full.path.name, cheap.path.name],
            "lookup": speed,
            "usd a month": monthly,
            "layers": {n: as_dict(s) for n, s in summaries.items()},
            "twins": {n: as_dict(t) for n, t in twins.items()},
            "wrong hits": wrong,
        }
        path = Path("results") / f"{date.today()}-layers.json"
        path.write_text(json.dumps(result, indent=2) + "\n")
        print(f"\nSaved to {path}")


if __name__ == "__main__":
    main()
