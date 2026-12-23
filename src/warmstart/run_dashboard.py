"""Make the page a support lead reads: ``make dashboard``. No key, no cost. Needs Redis.

It shows the recorded run with every layer on. The page is one file that opens in any browser.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from uuid import uuid4

from warmstart.baseline import MONTHLY, RECORDINGS
from warmstart.client import Settings
from warmstart.dashboard import render
from warmstart.exact import ExactCache, connect
from warmstart.fakes import NoCache
from warmstart.key import versions_of
from warmstart.prompt import load_knowledge
from warmstart.recording import RecordedModel, Recording
from warmstart.replay import Row, percentile, replay
from warmstart.routed import RoutedCache
from warmstart.run_layers import clean_up, monthly_rent
from warmstart.semantic import Embedder, Layers, SemanticCache
from warmstart.traffic import Ask, make_traffic

PAGE = Path("docs") / "dashboard.html"
BLOCK, MOST_REUSED = 100, 10


class Kept:
    """Remembers what each question was answered with, so the page can show the words."""

    def __init__(self, model: RecordedModel):
        self.model, self.texts = model, {}

    def answer(self, ask: Ask):
        found = self.model.answer(ask)
        self.texts[ask] = found.text
        return found


def a_month(rows: Sequence[Row], rent: float = 0.0) -> float:
    return sum(r.usd for r in rows) / len(rows) * MONTHLY + rent


def most_reused(rows: Sequence[Row], asks: Sequence[Ask], texts: Sequence[str]) -> list[dict]:
    """Every reply that went to somebody it was wrong for, then the ones reused most often."""
    used = Counter(r.saved_from for r in rows if r.saved_from is not None)
    wrong = Counter(r.saved_from for r in rows if r.verdict in ("wrong", "leak"))
    order = sorted(used, key=lambda n: (not wrong[n], -used[n], n))
    return [
        {
            "question": asks[n].text,
            "reply": texts[n],
            "plus": asks[n].tier == "plus",
            "times": used[n],
            "wrong": wrong[n],
            "personal": rows[n].bucket == "customer",
        }
        for n in order[: max(MOST_REUSED, sum(n in wrong for n in order))]
    ]


def collect(
    rows: Sequence[Row],
    asks: Sequence[Ask],
    texts: Sequence[str],
    without: Sequence[Row],
    only_discount: Sequence[Row],
    discounted: float,
) -> dict:
    """The figures on the page. ``discounted`` is the share of new replies billed at the
    provider's lower price."""
    hits = [r for r in rows if r.saved_from is not None]
    blocks = [rows[i : i + BLOCK] for i in range(0, len(rows), BLOCK)]
    return {
        "questions": len(rows),
        "a month": MONTHLY,
        "usd without": a_month(without),
        "usd discount only": a_month(only_discount, monthly_rent()),
        "usd now": a_month(rows, monthly_rent()),
        "reused": len(hits),
        "wrong": sum(r.verdict == "wrong" for r in rows),
        "leaks": sum(r.verdict == "leak" for r in rows),
        "discounted": discounted,
        "ms now": percentile([r.ms for r in rows], 0.5),
        "ms without": percentile([r.ms for r in without], 0.5),
        "ms saved": percentile([r.ms for r in hits], 0.5) if hits else None,
        "ms new": percentile([r.ms for r in rows if r.saved_from is None], 0.5),
        "blocks": [
            {
                "same words": sum(r.layer == "exact" for r in block),
                "same meaning": sum(r.layer == "semantic" for r in block),
            }
            for block in blocks
        ],
        "replies": most_reused(rows, asks, texts),
    }


def measure() -> dict:
    settings, redis, embed = Settings(), connect(), Embedder()
    redis.ping()
    embed("warm up")
    now, stream = versions_of(settings, load_knowledge()), make_traffic(1000)
    full = Recording(RECORDINGS / "baseline-main.jsonl", settings, prefix_cache=False)
    cheap = Recording(RECORDINGS / "prefix-main-explicit.jsonl", settings, prefix_cache="explicit")
    space, model = f"run-{uuid4().hex}", Kept(RecordedModel(cheap))
    try:
        layers = Layers(
            ExactCache(redis, lambda: now, namespace=space),
            SemanticCache(redis, lambda: now, embed, namespace=space),
        )
        rows = replay(stream, RoutedCache(layers), model)
    finally:
        clean_up(redis, space)
    replies = [reply for found in cheap.replies.values() for reply in found]
    asks = [r.ask for r in stream]
    return collect(
        rows,
        asks,
        [model.texts.get(ask, "") for ask in asks],
        replay(stream, NoCache(), RecordedModel(full)),
        replay(stream, NoCache(), RecordedModel(cheap)),
        sum(r.cached_tokens > 0 for r in replies) / len(replies),
    )


def main() -> None:
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args()
    # `make proof` checks far more replies than this run reuses.
    proof = json.loads(sorted(Path("results").glob("*-proof.json"))[-1].read_text())
    data = measure() | {"bigger test": proof}
    path = Path("results") / f"{date.today()}-dashboard.json"
    path.write_text(json.dumps(data, indent=2) + "\n")
    PAGE.write_text(render(data))
    print(f"Saved {path}\nOpen {PAGE.resolve()}")


if __name__ == "__main__":
    main()
