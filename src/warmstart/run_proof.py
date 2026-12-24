"""Are fewer than 1 in 100 reused replies wrong? ``make proof``. No key, no cost. Needs Redis.

One run of 1,000 questions reuses too few replies to tell. This replays 20 new runs. The size and
the pass mark were committed before the first result, so neither could be picked to fit it.

It is harsher than the real setup. The model normally says when it needs a customer's record, and
such replies are never saved. Here it never says so, and only the rules and the gate stand guard.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from uuid import uuid4

from warmstart.client import Settings
from warmstart.exact import ExactCache, connect
from warmstart.key import Versions, versions_of
from warmstart.prompt import load_knowledge
from warmstart.replay import ModelAnswer, Row, highest_likely_rate, replay
from warmstart.routed import RoutedCache, shareable
from warmstart.router import route
from warmstart.run_layers import clean_up
from warmstart.semantic import Embedder, Layers, SemanticCache
from warmstart.traffic import Ask, Request, make_traffic

SEEDS = range(1020, 1040)  # not used before; 1000 to 1019 are what showed the hole for typos
QUESTIONS = 1000
PASS_MARK = 0.01  # the highest rate that fits the result, with 95% confidence, must be below this


class NeverAsks:
    """A model that answers everything, even when it should ask for the customer's record."""

    def __init__(self, now: Versions):
        self.now = now

    def answer(self, ask: Ask) -> ModelAnswer:
        text = f"reply to {ask.customer_id}: {ask.text}"
        return ModelAnswer(text, 0.0, 0.0, route(ask).personal, self.now)


def tally(runs: Sequence[tuple[Sequence[Request], Sequence[Row]]]) -> dict:
    """The same question reused twice proves no more than once, so each case counts once."""
    hits, cases, personal = [], {}, {}
    for stream, rows in runs:
        for request, row in zip(stream, rows, strict=True):
            if request.bucket == "customer":
                personal[request.question_id] = request.ask
            if row.saved_from is None:
                continue
            hits.append(row)
            first = rows[row.saved_from]
            bad = row.verdict != "right"
            case = cases.setdefault((first.question, row.question, bad), [first.asked, row.asked])
            assert case == [first.asked, row.asked]
    bad = [texts for (*_, wrong), texts in cases.items() if wrong]
    return {
        "questions": sum(len(stream) for stream, _ in runs),
        "reused": len(hits),
        "reused by layer": {
            layer: sum(r.layer == layer for r in hits) for layer in ("exact", "semantic")
        },
        "wrong": sum(r.verdict != "right" for r in hits),
        "leaks": sum(r.verdict == "leak" for r in hits),
        "cases": len(cases),
        "wrong cases": len(bad),
        "wrong, could be": highest_likely_rate(len(bad), len(cases)) if cases else None,
        "different personal questions asked": len(personal),
        "of them, let into the cache": sum(map(shareable, personal.values())),
        "the wrong ones": bad,
    }


def passed(found: dict) -> bool:
    could_be = found["wrong, could be"]
    return could_be is not None and could_be < PASS_MARK and not found["leaks"]


def measure() -> dict:
    redis, embed = connect(), Embedder()
    redis.ping()
    now, space, runs = versions_of(Settings(), load_knowledge()), f"run-{uuid4().hex}", []
    try:
        for seed in SEEDS:
            stream, name = make_traffic(QUESTIONS, seed=seed), f"{space}:{seed}"
            layers = Layers(
                ExactCache(redis, lambda: now, namespace=name),
                SemanticCache(redis, lambda: now, embed, namespace=name),
            )
            runs.append((stream, replay(stream, RoutedCache(layers), NeverAsks(now))))
    finally:
        clean_up(redis, space)
    return tally(runs)


def main() -> None:
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args()
    found = measure()
    path = Path("results") / f"{date.today()}-proof.json"
    path.write_text(json.dumps(found, indent=2, ensure_ascii=False) + "\n")
    for name, value in found.items():
        print(f"{name:<36}{value}")
    print(f"\n{'PASSED' if passed(found) else 'NOT PASSED'}. Saved to {path}")


if __name__ == "__main__":
    main()
