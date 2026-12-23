"""How often a match by meaning is right, at each similarity threshold: ``make curve``.

Free, and needs no Redis: the matching is done in memory, by the same rules. The threshold is
chosen on the tuning questions. The test questions have other topics, other products and other
wording, and are only scored.

Questions about one customer that slip past the router can be given a saved reply here, which
counts as wrong. Their own replies aren't saved, as if the model always asked for the record.
"""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

import numpy as np

from warmstart.details import details
from warmstart.key import normalize
from warmstart.questions import Bank, load_bank
from warmstart.replay import highest_likely_rate
from warmstart.router import route
from warmstart.semantic import THRESHOLD, Embedder
from warmstart.store import Split
from warmstart.traffic import Request, make_traffic

THRESHOLDS = (0.98, 0.96, 0.94, 0.92, 0.90, 0.88, 0.85, 0.80, 0.70, 0.60)
STREAMS, LENGTH = 5, 1000


def matches(
    stream: list[Request], vectors: dict[str, np.ndarray], threshold: float, *, check: bool
) -> tuple[int, list[tuple[Request, Request]]]:
    """Exact hits, and each semantic hit as (first question, question now)."""
    bank, exact, found = load_bank(), 0, []
    seen: set[tuple[str, str]] = set()
    groups: dict[tuple, list[Request]] = {}
    for now in stream:
        ask = now.ask
        if route(ask).personal:
            continue
        if (normalize(ask.text), ask.tier) in seen:
            exact += 1
            continue
        turns_on = details(ask.text)
        saved = groups.setdefault((ask.tier, turns_on if check else None), [])
        usable = saved if turns_on or not check else []
        if usable:
            scores = np.array([vectors[s.ask.text] for s in usable]) @ vectors[ask.text]
            if scores.max() >= threshold:
                found.append((usable[int(scores.argmax())], now))
                continue
        if not bank.answers[now.answer].customer:
            saved.append(now)
            seen.add((normalize(ask.text), ask.tier))
    return exact, found


def is_right(bank: Bank, first: Request, now: Request) -> bool:
    return bank.saved_reply_is_right(first.answer, first.ask.tier, now.answer, now.ask.tier)


def point(streams, vectors, threshold: float, *, check: bool) -> tuple[dict, list[str]]:
    bank, exact, hits = load_bank(), 0, []
    for stream in streams:
        more, found = matches(stream, vectors, threshold, check=check)
        exact, hits = exact + more, hits + found
    wrong = [(a, b) for a, b in hits if not is_right(bank, a, b)]
    pairs = {(a.ask.text, b.ask.text) for a, b in hits}
    bad = {(a.ask.text, b.ask.text) for a, b in wrong}
    asked = sum(map(len, streams))
    return {
        "threshold": threshold,
        "exact_hit_rate": exact / asked,
        "semantic_hit_rate": len(hits) / asked,
        "semantic_hits": len(hits),
        "wrong": len(wrong),
        "precision": 1 - len(wrong) / len(hits) if hits else None,
        "pairs": len(pairs),
        "wrong_pairs": len(bad),
        "wrong_below": highest_likely_rate(len(bad), len(pairs)) if pairs else None,
    }, sorted(f"{a}  ->  {b}" for a, b in bad)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--split", choices=("tune", "test"), default="tune")
    parser.add_argument("--show", action="store_true", help="print the wrong matches")
    parser.add_argument("--save", action="store_true", help="write a dated file to results/")
    args = parser.parse_args()
    split: Split = args.split
    if split == "test" and args.show:
        parser.error("reading the test mistakes would turn it into a tuning set")
    streams = [make_traffic(LENGTH, split=split, seed=seed) for seed in range(1, STREAMS + 1)]
    texts = sorted({r.ask.text for stream in streams for r in stream})
    vectors = dict(zip(texts, Embedder().many(texts), strict=True))
    curves = {}
    for name, check in (("similarity alone", False), ("with the details check", True)):
        print(f"\n{split}, {name}: {STREAMS} runs of {LENGTH:,} questions")
        print(f"{'threshold':>9}{'hits':>8}{'wrong':>7}{'right':>8}{'pairs':>7}{'wrong below':>13}")
        curves[name] = []
        for threshold in THRESHOLDS:
            p, wrong = point(streams, vectors, threshold, check=check)
            curves[name].append(p)
            print(
                f"{threshold:>9.2f}{p['semantic_hit_rate']:>8.1%}{p['wrong']:>7}"
                f"{p['precision'] or 0:>8.1%}{p['pairs']:>7}{p['wrong_below'] or 0:>13.1%}"
                + ("   <- used" if threshold == THRESHOLD and check else "")
            )
            if args.show and check:
                print(*(f"            {w}" for w in wrong), sep="\n")
    if args.save:
        path = Path("results") / f"{date.today()}-curve-{split}.json"
        path.write_text(json.dumps(curves, indent=2) + "\n")
        print(f"\nSaved to {path}")


if __name__ == "__main__":
    main()
