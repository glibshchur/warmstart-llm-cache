"""Run every fake cache and print one table: ``make replay``. No key, no cost, a few seconds."""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from warmstart.fakes import FakeClock, FakeModel, fake_caches
from warmstart.replay import Summary, TwinScore, as_dict, replay, summarize, try_twins
from warmstart.traffic import MIXES, make_traffic


def share(value: float | None) -> str:
    return "-" if value is None else f"{value:.1%}"


def change(now: float, before: float) -> str:
    return f"{now / before - 1:+.0%}"


HEADER = (
    f"{'cache':<15}{'hits':>7}{'cost':>7}{'p50':>7}{'p95':>7}"
    f"{'wrong':>7}{'leaks':>7}{'false':>8}{'below':>8}{'fooled':>8}{'reused':>8}"
)


def line(name: str, s: Summary, before: Summary, twins: TwinScore) -> str:
    return (
        f"{name:<15}{share(s.hit_rate):>7}{change(s.usd, before.usd):>7}"
        f"{change(s.p50_ms, before.p50_ms):>7}{change(s.p95_ms, before.p95_ms):>7}"
        f"{s.wrong:>7}{s.leaks:>7}{share(s.false_hit_rate):>8}{share(s.false_hit_rate_below):>8}"
        f"{f'{twins.fooled}/{twins.lookalikes}':>8}{f'{twins.reused}/{twins.same}':>8}"
    )


def run(count: int, seed: int) -> dict:
    clock, model = FakeClock(), FakeModel()
    caches = fake_caches(clock)
    twins = {name: try_twins(make, model, "test") for name, make in caches.items()}
    mixes = {}
    for mix in MIXES:
        stream = make_traffic(count, mix, "test", seed)
        found = {
            name: summarize(replay(stream, make(), model, clock)) for name, make in caches.items()
        }
        mixes[mix] = found
        print(f"\n{mix}: {count} questions, invented prices and speeds\n{HEADER}")
        for name, summary in found.items():
            print(line(name, summary, found["no cache"], twins[name]))
    print(
        "\nfalse   share of hits that gave a wrong or leaked reply"
        "\nbelow   the true rate is under this, with 95% confidence"
        "\nfooled  lookalike questions that got the other one's reply"
        "\nreused  differently worded questions that rightly shared a reply"
    )
    return {
        "note": "Fake caches and a fake model. This tests the harness; it is not a result.",
        "questions": count,
        "split": "test",
        "seed": seed,
        "twins": {name: as_dict(score) for name, score in twins.items()},
        "mixes": {m: {n: as_dict(s) for n, s in found.items()} for m, found in mixes.items()},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--save", action="store_true", help="write a dated file to results/")
    args = parser.parse_args()
    results = run(args.questions, args.seed)
    if args.save:
        path = Path("results") / f"{date.today()}-fake-caches.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(results, indent=2) + "\n")
        print(f"\nSaved to {path}")


if __name__ == "__main__":
    main()
