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

from warmstart.baseline import MONTHLY, RECORDINGS
from warmstart.client import Settings
from warmstart.exact import ExactCache, connect
from warmstart.fakes import EchoModel, NoCache
from warmstart.key import versions_of
from warmstart.prompt import load_knowledge
from warmstart.recording import RecordedModel, Recording
from warmstart.replay import Row, as_dict, percentile, replay, summarize, try_twins
from warmstart.routed import RoutedCache
from warmstart.run_fakes import HEADER, line
from warmstart.traffic import Ask, make_traffic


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


def wrong_hits(rows: list[Row]) -> list[str]:
    return [f"{r.asked}  (reply from request {r.saved_from})" for r in rows if r.verdict == "wrong"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true", help="write a dated file to results/")
    args = parser.parse_args()
    settings, redis = Settings(), connect()
    redis.ping()  # fail here if it isn't running, not as 1,000 quiet misses
    now = versions_of(settings, load_knowledge())
    space = f"run-{uuid4().hex}"
    recording = Recording(RECORDINGS / "baseline-main.jsonl", settings, prefix_cache=False)
    stream = make_traffic(1000)

    def exact(part: str = "main") -> RoutedCache:
        return RoutedCache(ExactCache(redis, lambda: now, namespace=f"{space}:{part}"))

    exact("warm-up").lookup(stream[0].ask)  # load the word lists and open the connection
    timed = Timed(exact())
    try:
        found = {
            "no cache": replay(stream, NoCache(), RecordedModel(recording)),
            "exact": replay(stream, timed, RecordedModel(recording)),
        }
        fresh = iter(range(1000))
        model = EchoModel()
        twins = {
            "no cache": try_twins(NoCache, model, "test"),
            "exact": try_twins(lambda: exact(f"twin{next(fresh)}"), model, "test"),
        }
    finally:
        for key in redis.scan_iter(f"{space}:*"):
            redis.delete(key)

    summaries = {name: summarize(rows) for name, rows in found.items()}
    print(HEADER)
    for name, summary in summaries.items():
        print(line(name, summary, summaries["no cache"], twins[name]))
    speed = {"p50_ms": percentile(timed.ms, 0.5), "p95_ms": percentile(timed.ms, 0.95)}
    monthly = {n: s.usd / s.requests * MONTHLY for n, s in summaries.items()}
    print(f"\nLookup alone: p50 {speed['p50_ms']:.2f} ms, p95 {speed['p95_ms']:.2f} ms")
    for name, s in summaries.items():
        print(
            f"{name}: ${s.usd:.2f}, ${monthly[name]:,.0f} a month, p50 {s.p50_ms:.0f} ms, "
            f"p95 {s.p95_ms:.0f} ms, {s.hits} hits {s.hits_by_bucket}"
        )
    wrong = wrong_hits(found["exact"])
    print("\nWrong hits:", *(wrong or ["none"]), sep="\n  ")
    if args.save:
        result = {
            "recording": recording.path.name,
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
