"""Change something halfway through the traffic and count the old replies still handed out.

``make invalidation``. Needs Redis; no key and no cost. The model here is a stand-in, because
the question is which saved replies get used, not what they say.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import replace
from datetime import date
from pathlib import Path
from uuid import uuid4

from warmstart.client import Settings
from warmstart.exact import ExactCache, connect
from warmstart.fakes import EchoModel
from warmstart.key import versions_of
from warmstart.prompt import Knowledge, load_knowledge
from warmstart.replay import replay
from warmstart.routed import RoutedCache
from warmstart.run_layers import clean_up
from warmstart.semantic import Embedder, Layers, SemanticCache
from warmstart.traffic import make_traffic

COUNT, HALFWAY, WINDOW = 1000, 500, 100


def swap(text: str, old: str, new: str) -> str:
    if old not in text:
        raise ValueError(f"Nothing to change: {old!r} isn't there")
    return text.replace(old, new, 1)


def changes(s: Settings, k: Knowledge) -> dict[str, tuple[Settings, Knowledge]]:
    return {
        "nothing": (s, k),
        "reindex, same content": (s, replace(k, catalogue="".join(list(k.catalogue)))),
        "reindex, one item sells out": (
            s,
            replace(k, catalogue=swap(k.catalogue, "; in stock", "; out of stock")),
        ),
        "a policy": (s, replace(k, policies=swap(k.policies, "within 30 days", "within 14 days"))),
        "the prompt, by one word": (s, replace(k, rules=swap(k.rules, "plain", "short"))),
        "the model's settings": (replace(s, temperature=0.2), k),
    }


def run(redis, embed, after: tuple[Settings, Knowledge], *, watching: bool) -> dict:
    before = (Settings(), load_knowledge())
    now, asked = [before], [0]

    class Halfway(RoutedCache):
        def lookup(self, ask):
            asked[0] += 1
            if asked[0] == HALFWAY + 1:
                now[0] = after
            return super().lookup(ask)

    space = f"run-{uuid4().hex}"
    current = (lambda: versions_of(*now[0])) if watching else (lambda: versions_of(*before))
    try:
        exact = ExactCache(redis, current, namespace=space)
        cache = Halfway(Layers(exact, SemanticCache(redis, current, embed, namespace=space)))
        rows = replay(make_traffic(COUNT), cache, EchoModel(lambda: now[0]))
    finally:
        clean_up(redis, space)
    old = [r for r in rows[HALFWAY:] if r.saved_from is not None and r.saved_from < HALFWAY]
    hits = [r.saved_from is not None for r in rows]
    return {
        "hits in the 100 before": sum(hits[HALFWAY - WINDOW : HALFWAY]),
        "hits in the 100 after": sum(hits[HALFWAY : HALFWAY + WINDOW]),
        "hits in the last 100": sum(hits[-WINDOW:]),
        "old replies used, exact": sum(r.layer == "exact" for r in old),
        "old replies used, semantic": sum(r.layer == "semantic" for r in old),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true", help="write a dated file to results/")
    args = parser.parse_args()
    redis, embed = connect(), Embedder()
    redis.ping()
    options = changes(Settings(), load_knowledge())
    found = {name: run(redis, embed, after, watching=True) for name, after in options.items()}
    # The control: the same policy change with a cache that doesn't look at versions.
    found["a policy, versions ignored"] = run(redis, embed, options["a policy"], watching=False)
    print(
        f"{'what changes halfway':<30}{'before':>8}{'after':>8}{'end':>8}"
        f"{'old exact':>11}{'old semantic':>14}"
    )
    for name, counts in found.items():
        before, after, end, exact, semantic = counts.values()
        print(f"{name:<30}{before:>8}{after:>8}{end:>8}{exact:>11}{semantic:>14}")
    print("\nbefore, after, end   hits in the 100 questions before the change, after it, and last")
    print(
        "old                  replies written before the change and handed out after it, by layer"
    )
    if args.save:
        path = Path("results") / f"{date.today()}-invalidation.json"
        path.write_text(json.dumps(found, indent=2) + "\n")
        print(f"\nSaved to {path}")


if __name__ == "__main__":
    main()
