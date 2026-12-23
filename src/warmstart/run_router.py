"""Score the router: ``make router``. No key, no cost."""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from warmstart.questions import load_bank, load_routing
from warmstart.replay import highest_likely_rate
from warmstart.router import route
from warmstart.store import Split, load_store
from warmstart.traffic import Ask


def cases(split: Split) -> dict[str, list[tuple[str, bool]]]:
    """(question, is it personal) for each set of questions."""
    bank = load_bank()
    found = defaultdict(list)
    for q in bank.questions:
        if q.split == split:
            name = "product" if q.source == "product" else "store"
            found[name].append((q.text, bank.answers[q.answer].customer))
    found["hard"] = [(q.text, q.personal) for q in load_routing() if q.split == split]
    return {name: listed for name, listed in found.items() if listed}


def score(questions: list[tuple[str, bool]], show: int = 0) -> dict:
    customer = load_store().customers[0]
    missed, blocked, reasons, spent = [], [], Counter(), 0.0
    for text, personal in questions:
        started = time.perf_counter()
        found = route(Ask(text, customer.id, customer.tier))
        spent += time.perf_counter() - started
        reasons[found.reason] += 1
        if personal and not found.personal:
            missed.append(text)
        if not personal and found.personal:
            blocked.append(f"{text}  [{found.reason}]")
    for title, texts in (("MISSED", missed), ("BLOCKED", blocked)):
        for text in texts[:show]:
            print(f"   {title}  {text}")
    personal = sum(p for _, p in questions)
    return {
        "personal": personal,
        "missed": len(missed),
        "missed_below": highest_likely_rate(len(missed), personal) if personal else None,
        "general": len(questions) - personal,
        "blocked": len(blocked),
        "reasons": dict(reasons),
        "ms_each": spent * 1000 / len(questions),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("tune", "test"), default="tune")
    parser.add_argument("--show", type=int, default=0, help="print this many mistakes of each kind")
    parser.add_argument("--save", action="store_true", help="write a dated file to results/")
    args = parser.parse_args()
    if args.split == "test" and args.show:
        parser.error("reading the test mistakes would turn it into a tuning set")
    results = {}
    print(f"{'set':<9}{'personal':>9}{'missed':>8}{'general':>9}{'blocked':>9}{'ms each':>9}")
    for name, questions in cases(args.split).items():
        s = results[name] = score(questions, args.show)
        print(
            f"{name:<9}{s['personal']:>9}{s['missed']:>8}{s['general']:>9}{s['blocked']:>9}"
            f"{s['ms_each']:>9.3f}"
        )
    print("\nmissed   personal questions sent to the shared cache; an unhelpful reply")
    print("blocked  general questions kept out of it; a lost saving")
    if args.save:
        path = Path("results") / f"{date.today()}-router-{args.split}.json"
        path.write_text(json.dumps(results, indent=2) + "\n")
        print(f"Saved to {path}")


if __name__ == "__main__":
    main()
