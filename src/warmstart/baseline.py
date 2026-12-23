"""The "before" numbers: every question goes to the model and nothing is cached.

make baseline-price             what the run would cost; only counts tokens, which is free
make baseline MAX_USD=3         the paid run, which can't spend more than that
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from warmstart.client import ModelRequest, Settings, SpendLimit, price_for
from warmstart.env import load_env
from warmstart.fakes import NoCache
from warmstart.gemini import GeminiClient
from warmstart.prompt import request_for, system_prompt
from warmstart.recording import RecordedModel, Recording, record
from warmstart.replay import as_dict, replay, summarize
from warmstart.traffic import MIXES, Ask, Request, make_traffic

RECORDINGS = Path("recordings")
PROJECT_LIMIT_USD = 40.0  # across every recording, whatever a single run is allowed
MONTHLY = 400_000
PREFIX_MINIMUM = 4096  # Gemini reuses nothing from a shorter prompt (docs, 2026-12-23)
TYPICAL_REPLY = 80  # tokens, a guess until the first run


def with_everything(ask: Ask) -> ModelRequest:
    """Before there's a router, the only safe choice is to send the record every time."""
    return request_for(ask, with_record=True)


def spent_so_far(folder: Path = RECORDINGS) -> float:
    total = 0.0
    for path in folder.glob("*.jsonl"):
        header = json.loads(path.open().readline())
        settings = Settings(**header["settings"])
        total += Recording(path, settings, prefix_cache=header["prefix_cache"]).usd
    return total


def show_price(client: GeminiClient, stream: Sequence[Request]) -> None:
    requests = [with_everything(r.ask) for r in stream]
    system = client.count_tokens(system_prompt())
    sample = requests[:: max(1, len(requests) // 10)][:10]
    prompt = sum(client.count_tokens(r.prompt) for r in sample) / len(sample)
    print(f"System prompt: {system:,} tokens. Gemini's cache needs {PREFIX_MINIMUM:,}.")
    print(f"Question and customer record: about {prompt:.0f} tokens")
    for model in (client.settings.model, "gemini-3.8-flash"):
        price = price_for(model)
        fixed = len(requests) * (system + prompt + 25) * price.input / 1e6
        likely = fixed + len(requests) * TYPICAL_REPLY * price.output / 1e6
        most = fixed + len(requests) * client.settings.max_output_tokens * price.output / 1e6
        print(
            f"{model:<24} {len(requests):,} questions: about ${likely:.2f}, "
            f"at most ${most:.2f}. {MONTHLY:,} a month: ${likely / len(requests) * MONTHLY:,.0f}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", type=int, default=1000)
    parser.add_argument("--mix", choices=MIXES, default="main")
    parser.add_argument("--max-usd", type=float, help="run it, spending no more than this")
    args = parser.parse_args()
    load_env()
    settings = Settings()
    client = GeminiClient(settings, prefix_cache=False)
    stream = make_traffic(args.questions, args.mix)
    if args.max_usd is None:
        show_price(client, stream)
        return

    spent = spent_so_far()
    recording = Recording(RECORDINGS / f"baseline-{args.mix}.jsonl", settings, prefix_cache=False)
    limit = SpendLimit(min(PROJECT_LIMIT_USD, spent + args.max_usd), spent)
    requests = [with_everything(r.ask) for r in stream]
    record(requests, client, recording, limit, allow_cached=False)

    summary = summarize(replay(stream, NoCache(), RecordedModel(recording, with_everything)))
    finishes = Counter(r.finish for found in recording.replies.values() for r in found)
    result = {
        "date": str(date.today()),
        "recording": recording.path.name,
        "finishes": finishes,
        "summary": as_dict(summary),
    }
    path = Path("results") / f"{date.today()}-baseline-{args.mix}.json"
    path.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    print(f"\nThis run cost ${limit.spent - spent:.2f}. Saved to {path}")


if __name__ == "__main__":
    main()
