"""Do personal questions stay out of the shared cache? ``make sharing``. No key, no cost.

It prints counts only. Reading the sealed questions would turn them into tuning questions.
"""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from warmstart.questions import load_routing
from warmstart.replay import highest_likely_rate
from warmstart.routed import shareable
from warmstart.router import route
from warmstart.store import load_store
from warmstart.traffic import Ask

QUESTIONS = Path("data") / "questions" / "sharing.jsonl"
TYPOS = Path("data") / "questions" / "typos.jsonl"
# The highest rate that fits the result on the mistyped set, with 95% confidence, must be below
# this. For 400 personal questions that allows 3 to get through.
PASS_MARK = 0.02


def load() -> dict[str, list[tuple[str, bool]]]:
    """(question, is it personal) for each set. A sealed question seen in tuning is left out."""
    rows = [json.loads(line) for line in QUESTIONS.read_text().splitlines()]
    found: dict[str, list[tuple[str, bool]]] = {"tune": [], "retired": [], "sealed": []}
    for row in rows:
        if "text" in row:
            found[row["split"]].append((row["text"], row["personal"]))
    seen = {text.casefold() for name in ("tune", "retired") for text, _ in found[name]}
    found["sealed, none seen before"] = [q for q in found["sealed"] if q[0].casefold() not in seen]
    found["the router's own test set"] = [
        (q.text, q.personal) for q in load_routing() if q.split == "test"
    ]
    mistyped = [json.loads(line) for line in TYPOS.read_text().splitlines()]
    found["mistyped, sealed"] = [(row["text"], row["personal"]) for row in mistyped]
    return found


def score(questions: list[tuple[str, bool]]) -> dict:
    who = load_store().customers[0]
    asks = [(Ask(text, who.id, who.tier), personal) for text, personal in questions]
    own = [a for a, personal in asks if personal]
    general = [a for a, personal in asks if not personal]
    shared = sum(map(shareable, own))
    return {
        "personal": len(own),
        "shared by the rules alone": sum(not route(a).personal for a in own),
        "shared with the gate": shared,
        "shared with the gate, below": highest_likely_rate(shared, len(own)),
        "general": len(general),
        "general, shared by the rules alone": sum(not route(a).personal for a in general),
        "general, shared with the gate": sum(map(shareable, general)),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--save", action="store_true", help="write a dated file to results/")
    args = parser.parse_args()
    found = {name: score(questions) for name, questions in load().items()}
    print(f"{'':<27}{'personal ones shared':^30}{'general ones shared':^26}")
    print(f"{'set':<27}{'rules':>9}{'+ gate':>9}{'below':>9}{'rules':>14}{'+ gate':>9}")
    for name, s in found.items():
        own, rules, gate, below, general, g_rules, g_gate = s.values()
        print(
            f"{name:<27}{f'{rules}/{own}':>9}{f'{gate}/{own}':>9}{below:>9.1%}"
            f"{f'{g_rules}/{general}':>14}{f'{g_gate}/{general}':>9}"
        )
    print("\nbelow   the highest rate that fits the result, with 95% confidence")
    mistyped = found["mistyped, sealed"]["shared with the gate, below"]
    print(f"mistyped, sealed: {'PASSED' if mistyped < PASS_MARK else 'NOT PASSED'}")
    if args.save:
        path = Path("results") / f"{date.today()}-sharing.json"
        path.write_text(json.dumps(found, indent=2) + "\n")
        print(f"Saved to {path}")


if __name__ == "__main__":
    main()
