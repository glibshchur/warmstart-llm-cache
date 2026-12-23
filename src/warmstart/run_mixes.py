"""How much depends on how often customers repeat themselves? ``make mixes``. No key, no cost.

Needs Redis. Hits are counted by the real layers. Replies were only recorded for the main mix, so
for the others the price and the wait are estimated: each question borrows them from a recorded
question of the same kind. On the main mix the estimate is printed next to the real figures.
"""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from statistics import mean
from uuid import uuid4

from warmstart.baseline import MONTHLY, RECORDINGS
from warmstart.client import Settings
from warmstart.exact import ExactCache, connect
from warmstart.fakes import NoCache
from warmstart.key import versions_of
from warmstart.prompt import load_knowledge
from warmstart.recording import RecordedModel, Recording
from warmstart.replay import ModelAnswer, Summary, replay, summarize
from warmstart.routed import RoutedCache
from warmstart.router import route
from warmstart.run_layers import clean_up, monthly_rent
from warmstart.semantic import Embedder, Layers, SemanticCache
from warmstart.traffic import MIXES, Ask, Request, make_traffic

SEEDS = (1, 2, 3, 4, 5)
SETUPS = ("no cache", "prefix", "exact+prefix", "all three")
A_DAY = round(MONTHLY / 30)

Kind = tuple[bool, str]  # does the router call it personal, and common, customer or tail


def kind_of(request: Request) -> Kind:
    return route(request.ask).personal, request.bucket


class Borrowed:
    """Gives each question the price and wait of a recorded question of the same kind.

    The same customer's question always borrows from the same place, whatever cache is in front,
    so two setups differ because of the caching and not because of luck. Whether the model asks
    for the record depends on the wording alone, because that decides if a reply can be saved.
    """

    def __init__(self, recorded: dict[Kind, list[ModelAnswer]], stream: Sequence[Request]):
        self._recorded = recorded
        self._kinds = {request.ask: kind_of(request) for request in stream}

    def answer(self, ask: Ask) -> ModelAnswer:
        choices = self._recorded[self._kinds[ask]]
        wording = random.Random(ask.text).choice(choices)
        alike = [
            a
            for a in choices
            if (a.saw_record, a.complete) == (wording.saw_record, wording.complete)
        ]
        real = random.Random(f"{ask.text}|{ask.customer_id}").choice(alike)
        return ModelAnswer(
            f"estimated reply to: {ask.text}",
            real.usd,
            real.ms,
            real.saw_record,
            real.written_from,
            real.complete,
        )


def recorded_by_kind(name: str, prefix_cache) -> dict[Kind, list[ModelAnswer]]:
    recording = Recording(RECORDINGS / name, Settings(), prefix_cache=prefix_cache)
    model, found = RecordedModel(recording), defaultdict(list)
    for request in make_traffic(1000):
        found[kind_of(request)].append(model.answer(request.ask))
    return dict(found)


def monthly(summary: Summary, setup: str) -> float:
    rent = 0.0 if setup == "no cache" else monthly_rent()
    return summary.usd / summary.requests * MONTHLY + rent


def describe(summaries: list[Summary], setup: str) -> dict:
    rates = [s.hit_rate for s in summaries]
    return {
        "hit rate": mean(rates),
        "hit rate, lowest and highest run": [min(rates), max(rates)],
        "hits by layer": {
            layer: sum(s.hits_by_layer.get(layer, 0) for s in summaries)
            for layer in ("exact", "semantic")
        },
        "hits": sum(s.hits for s in summaries),
        "hit rate by kind of question": {
            bucket: mean(s.hits_by_bucket[bucket] for s in summaries)
            for bucket in ("common", "customer", "tail")
        },
        "wrong": sum(s.wrong for s in summaries),
        "leaks": sum(s.leaks for s in summaries),
        "usd a month": mean(monthly(s, setup) for s in summaries),
        "p50_ms": mean(s.p50_ms for s in summaries),
        "p95_ms": mean(s.p95_ms for s in summaries),
    }


def without_tail(summary: Summary, stream: Sequence[Request]) -> float:
    """The hit rate counting every rare question as a miss."""
    asked = Counter(request.bucket for request in stream)
    rates = summary.hits_by_bucket
    return sum(rates[b] * n for b, n in asked.items() if b != "tail") / len(stream)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--save", action="store_true", help="write a dated file to results/")
    args = parser.parse_args()
    redis, embed = connect(), Embedder()
    redis.ping()
    embed("warm up")
    now = versions_of(Settings(), load_knowledge())
    full = recorded_by_kind("baseline-main.jsonl", False)
    cheap = recorded_by_kind("prefix-main-explicit.jsonl", "explicit")
    space = f"run-{uuid4().hex}"

    def cache_for(setup: str):
        if setup in ("no cache", "prefix"):
            return NoCache()
        name = f"{space}:{uuid4().hex}"
        exact = ExactCache(redis, lambda: now, namespace=name)
        if setup == "exact+prefix":
            return RoutedCache(exact)
        embed.forget()  # or an earlier run would hide what embedding costs
        return RoutedCache(Layers(exact, SemanticCache(redis, lambda: now, embed, namespace=name)))

    def run(stream: list[Request], setup: str) -> Summary:
        model = Borrowed(full if setup == "no cache" else cheap, stream)
        return summarize(replay(stream, cache_for(setup), model))

    found: dict = {"mixes": {}}
    try:
        print(
            f"{'mix':<15}{'setup':<14}{'hits':>7}{'lowest-highest':>16}{'a month':>9}"
            f"{'p50':>7}{'p95':>7}{'wrong':>7}{'leaks':>7}"
        )
        for mix in MIXES:
            streams = [make_traffic(1000, mix, seed=seed) for seed in SEEDS]
            found["mixes"][mix] = {}
            for setup in SETUPS:
                d = describe([run(stream, setup) for stream in streams], setup)
                found["mixes"][mix][setup] = d
                low, high = d["hit rate, lowest and highest run"]
                print(
                    f"{mix:<15}{setup:<14}{d['hit rate']:>7.1%}{f'{low:.1%}-{high:.1%}':>16}"
                    f"{d['usd a month']:>9,.0f}{d['p50_ms']:>7.0f}{d['p95_ms']:>7.0f}"
                    f"{d['wrong']:>7}{d['leaks']:>7}",
                    flush=True,
                )
        long = make_traffic(A_DAY)
        day = run(long, "all three")
        found["a full day of the main mix"] = describe([day], "all three") | {
            "hit rate if rare questions never repeated": without_tail(day, long)
        }
        # The same 1,000 questions as `make layers`, estimated. That file has the real figures.
        found["estimate for the recorded questions"] = {
            setup: describe([run(make_traffic(1000), setup)], setup) for setup in SETUPS
        }
    finally:
        clean_up(redis, space)
    kinds = ", ".join(f"{b} {rate:.0%}" for b, rate in day.hits_by_bucket.items())
    print(f"\nA full day, {A_DAY:,} questions: {day.hit_rate:.1%} hits ({kinds})")
    print("Our bank is small, so its rare questions come round about ten times a day. Without")
    print(f"those hits: {without_tail(day, long):.1%}")
    print("\nThe estimate checked on the recorded questions:")
    real = json.loads(sorted(Path("results").glob("*-layers.json"))[-1].read_text())
    for setup, d in found["estimate for the recorded questions"].items():
        r = real["layers"][setup]
        print(
            f"  {setup:<14}hits {d['hit rate']:.1%} (real {r['hit_rate']:.1%})"
            f"  a month ${d['usd a month']:,.0f} (${real['usd a month'][setup]:,.0f})"
            f"  p50 {d['p50_ms']:.0f} ({r['p50_ms']:.0f})"
            f"  p95 {d['p95_ms']:.0f} ({r['p95_ms']:.0f})"
        )
    if args.save:
        path = Path("results") / f"{date.today()}-mixes.json"
        path.write_text(json.dumps(found, indent=2) + "\n")
        print(f"\nSaved to {path}")


if __name__ == "__main__":
    main()
