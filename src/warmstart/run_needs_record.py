"""Does the model notice when it needs a customer's record? The second check, on its own.

    make needs-record MAX_USD=0.5

Sends the unseen hard questions to the model without a record, whatever the router says, and
counts who asks for one. Prints counts only: reading these questions would spoil them.
"""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from warmstart.baseline import PROJECT_LIMIT_USD, RECORDINGS, spent_so_far
from warmstart.client import Settings, SpendLimit
from warmstart.env import load_env
from warmstart.gemini import GeminiClient
from warmstart.prompt import request_for
from warmstart.questions import load_routing
from warmstart.recording import Recording, record
from warmstart.replay import highest_likely_rate
from warmstart.routed import asks_for_record
from warmstart.router import route
from warmstart.store import load_store
from warmstart.traffic import Ask


def count(questions, asks, replies: list[str]) -> dict:
    """``replies`` were all written without a record."""
    rows = [
        (q.personal, route(ask).personal, asks_for_record(reply))
        for q, ask, reply in zip(questions, asks, replies, strict=True)
    ]
    personal = [r for r in rows if r[0]]
    general = [r for r in rows if not r[0]]
    missed_by_both = sum(not router and not model for _, router, model in personal)
    return {
        "personal": len(personal),
        "missed by the router": sum(not router for _, router, _ in personal),
        "missed by the model": sum(not model for *_, model in personal),
        "missed by both": missed_by_both,
        "missed by both, at most (95%)": highest_likely_rate(missed_by_both, len(personal)),
        "general": len(general),
        "kept out by the router": sum(router for _, router, _ in general),
        "kept out by the model": sum(model for *_, model in general),
        "kept out by either": sum(router or model for _, router, model in general),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-usd", type=float, required=True)
    args = parser.parse_args()
    load_env()
    settings, spent = Settings(), spent_so_far()
    questions = [q for q in load_routing() if q.split == "test"]
    customer = load_store().customers[0]
    asks = [Ask(q.text, customer.id, customer.tier) for q in questions]
    requests = [request_for(ask, with_record=False) for ask in asks]
    recording = Recording(RECORDINGS / "needs-record.jsonl", settings, prefix_cache=False)
    limit = SpendLimit(min(PROJECT_LIMIT_USD, spent + args.max_usd), spent)
    client = GeminiClient(settings, prefix_cache=False)
    record(requests, client, recording, limit, allow_cached=False)

    replies = [recording.replies[r.key(settings)][0].text for r in requests]
    result = count(questions, asks, replies)
    path = Path("results") / f"{date.today()}-needs-record.json"
    path.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    print(f"\nThis run cost ${limit.spent - spent:.2f}. Saved to {path}")


if __name__ == "__main__":
    main()
