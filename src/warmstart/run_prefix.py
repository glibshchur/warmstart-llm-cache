"""Measure Gemini's own cache: ``make prefix-price``, then ``make prefix MAX_USD=...``.

Three parts, all with real calls:

1. The same questions three ways (no cache, automatic, explicit), in small blocks whose order
   rotates, so that a slow minute at Google's end is shared by all three.
2. The automatic kind again at the pace of real traffic, one question every 6.5 seconds. It
   promises nothing about how long it remembers, and a busy test would flatter it.
3. All 1,000 questions with the better kind. The rule was set before the run: automatic if it
   remembered at least 95% of the time at the real pace, because it needs no code and no rent.
   Otherwise explicit.
"""

from __future__ import annotations

import argparse
import json
import random
import time
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from warmstart.baseline import (
    MONTHLY,
    PROJECT_LIMIT_USD,
    RECORDINGS,
    TYPICAL_REPLY,
    spent_so_far,
)
from warmstart.client import ModelReply, Settings, SpendLimit, price_for
from warmstart.env import load_env
from warmstart.gemini import GeminiClient
from warmstart.prompt import load_knowledge
from warmstart.recording import Recording, record, record_traffic
from warmstart.replay import percentile
from warmstart.routed import routed_request
from warmstart.run_layers import HOURS_A_MONTH
from warmstart.traffic import make_traffic

MODES = (False, "automatic", "explicit")
NAMES = {False: "none", "automatic": "automatic", "explicit": "explicit"}
COMPARED, BLOCK, PACED = 200, 20, 50
SECONDS_APART = 30 * 24 * 3600 / MONTHLY
GOOD_ENOUGH = 0.95


def remembered(replies: Sequence[ModelReply]) -> float:
    """The share of replies that got the discount."""
    return sum(r.cached_tokens > 0 for r in replies) / len(replies)


def describe(replies: Sequence[ModelReply], model: str) -> dict:
    price = price_for(model)
    usd = sum(map(price.usd, replies))
    return {
        "replies": len(replies),
        "got the discount": remembered(replies),
        "input tokens read from the cache": sum(r.cached_tokens for r in replies)
        / sum(r.input_tokens for r in replies),
        "usd per 1,000": usd / len(replies) * 1000,
        "p50_ms": percentile([r.ms for r in replies], 0.5),
        "p95_ms": percentile([r.ms for r in replies], 0.95),
    }


def change_range(
    before: Sequence[float], after: Sequence[float], share: float, seed: int = 1
) -> tuple[float, float]:
    """The change in a percentile, as a range that holds the true one 95% of the time.

    It redraws the questions 2,000 times and sees how much the answer moves by chance.
    ``before`` and ``after`` are the same questions in the same order, so they're drawn together.
    """
    rng, found = random.Random(seed), []
    for _ in range(2000):
        picked = rng.choices(range(len(before)), k=len(before))
        old = percentile([before[i] for i in picked], share)
        found.append(percentile([after[i] for i in picked], share) / old - 1)
    return percentile(found, 0.025), percentile(found, 0.975)


def check_it_works(explicit: Recording) -> None:
    """A refused cache falls back to the full prompt without a word. Don't pay to measure that."""
    replies = [r for found in explicit.replies.values() for r in found]
    if remembered(replies) < 0.9:
        raise RuntimeError(f"Only {remembered(replies):.0%} of explicit replies used the cache")


def choose(paced: float) -> str:
    return "automatic" if paced >= GOOD_ENOUGH else "explicit"


def show_price(client: GeminiClient) -> None:
    price = price_for(client.settings.model)
    system = client.count_tokens(load_knowledge().system)
    rest = 190  # the question, the note or record around it, measured in the baseline
    reply = TYPICAL_REPLY * price.output / 1e6
    full = (system + rest) * price.input / 1e6 + reply
    cheap = system * price.cached / 1e6 + rest * price.input / 1e6 + reply
    calls = 1000 * 1.05  # a few questions are asked twice, the second time with the record
    likely = COMPARED * (full + 2 * cheap) + PACED * cheap + calls * cheap
    most = COMPARED * (2 * full + cheap) + PACED * full + calls * cheap
    print(f"Instructions: {system:,} tokens")
    print(f"One question: ${full:.5f} in full, ${cheap:.5f} with the discount")
    print(f"This run: about ${likely:.2f}, or ${most:.2f} if the automatic kind never helps")
    rent = system * price.storage_hour * HOURS_A_MONTH / 1e6
    print(f"Rent for the explicit kind: ${rent:.2f} a month")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--max-usd", type=float, help="run it, spending no more than this")
    args = parser.parse_args()
    load_env()
    settings, model = Settings(), Settings().model
    if args.max_usd is None:
        show_price(GeminiClient(settings, prefix_cache=False))
        return

    spent = spent_so_far()
    limit = SpendLimit(min(PROJECT_LIMIT_USD, spent + args.max_usd), spent)
    clients = {mode: GeminiClient(settings, prefix_cache=mode) for mode in MODES}
    asks = [r.ask for r in make_traffic(1000)]
    requests = [routed_request(ask) for ask in asks[:COMPARED]]
    compared = {
        mode: Recording(RECORDINGS / f"prefix-{NAMES[mode]}.jsonl", settings, prefix_cache=mode)
        for mode in MODES
    }
    try:
        for block, end in enumerate(range(BLOCK, COMPARED + 1, BLOCK)):
            for turn in range(len(MODES)):
                mode = MODES[(block + turn) % len(MODES)]
                record(
                    requests[:end], clients[mode], compared[mode], limit, allow_cached=bool(mode)
                )
            check_it_works(compared["explicit"])
        in_order = {mode: replies_for(requests, found) for mode, found in compared.items()}
        print({NAMES[m]: f"{remembered(r):.0%}" for m, r in in_order.items()}, flush=True)

        paced = Recording(RECORDINGS / "prefix-paced.jsonl", settings, prefix_cache="automatic")
        slow = [routed_request(ask) for ask in asks[COMPARED : COMPARED + PACED]]
        for n in range(1, PACED + 1):
            if not paced.missing(slow[:n]):
                continue  # already paid for by a run that stopped early
            started = time.monotonic()
            record(slow[:n], clients["automatic"], paced, limit, allow_cached=True)
            time.sleep(max(0.0, SECONDS_APART - (time.monotonic() - started)))
        at_pace = replies_for(slow, paced)
        winner = choose(remembered(at_pace))
        print(f"At the real pace: {remembered(at_pace):.0%}. Using {winner}.", flush=True)

        path = RECORDINGS / f"prefix-main-{winner}.jsonl"
        main_run = Recording(path, settings, prefix_cache=winner)
        record_traffic(asks, clients[winner], main_run, limit, allow_cached=True)
    finally:
        clients["explicit"].prefixes.close()

    before = [r.ms for r in in_order[False]]
    result = {
        "same questions, three ways": {
            NAMES[mode]: describe(found, model) for mode, found in in_order.items()
        },
        "change in ms against none, 95% range": {
            NAMES[mode]: {
                f"p{share:.0%}".rstrip("%"): change_range(before, [r.ms for r in found], share)
                for share in (0.5, 0.95)
            }
            for mode, found in in_order.items()
            if mode
        },
        "automatic at the pace of real traffic": describe(at_pace, model),
        "used for the full run": winner,
        "full run": describe([r for f in main_run.replies.values() for r in f], model),
        "usd for creating and renting": clients["explicit"].prefixes.usd,
    }
    path = Path("results") / f"{date.today()}-prefix.json"
    path.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    print(f"\nThis run cost ${limit.spent - spent:.2f} and rent. Saved to {path}")


def replies_for(requests, recording: Recording) -> list[ModelReply]:
    """One reply per question, in the order asked."""
    left = {key: list(found) for key, found in recording.replies.items()}
    return [left[r.key(recording.settings)].pop(0) for r in requests]


if __name__ == "__main__":
    main()
