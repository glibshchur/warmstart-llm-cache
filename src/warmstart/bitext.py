"""Turn Bitext's retail questions into ones labelled by the answer they need.

Run once by a person, not by the tests: ``make bitext CSV=path/to/the.csv``. The output is
committed, so nobody needs the 42 MB source file unless they want to check or change the rules.
"""

from __future__ import annotations

import csv
import difflib
import hashlib
import json
import random
import re
import sys
from collections import Counter, defaultdict
from functools import cache
from pathlib import Path

import yaml

FOLDER = Path("data/bitext")
SOURCE_SHA256 = "13a988266fed4e2b2c1ff947a89ef220ce09b5b13ac83c4a1496c0d7b81e8127"
PER_ANSWER = 150
SEED = 3

# The licence asks for this inside the changed file itself, so it is the first line.
NOTICE = (
    "Changed from Bitext's retail ecommerce dataset: a subset of its questions, with its replies "
    "removed and answer labels added. Licence: CDLA-Sharing-1.0, see LICENSE in this folder."
)

SWEARING, TYPOS = "W", "Z"  # Bitext's own tags


def simplify(text: str) -> str:
    text = text.lower().replace("’", "'").replace("'", "")
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", text).split())


class TypoFixer:
    """Maps a misspelled word to the nearest word used in the rows Bitext left clean."""

    def __init__(self, clean_texts: list[str]):
        counts = Counter(word for text in clean_texts for word in simplify(text).split())
        self.words = sorted(word for word, n in counts.items() if n >= 3)
        self.known = set(self.words)
        self.fix_word = cache(self._fix_word)

    def _fix_word(self, word: str) -> str:
        if word in self.known or len(word) < 4:
            return word
        close = difflib.get_close_matches(word, self.words, n=1, cutoff=0.8)
        return close[0] if close else word

    def __call__(self, text: str) -> str:
        return " ".join(self.fix_word(word) for word in simplify(text).split())


def label(fixed: str, rules: list[dict]) -> str | None:
    """The one answer whose rule matches, or None when no rule or several match."""
    found = {
        rule["answer"]
        for rule in rules
        if re.search(rule["if"], fixed)
        and not ("unless" in rule and re.search(rule["unless"], fixed))
    }
    return found.pop() if len(found) == 1 else None


def build(source: Path) -> tuple[list[dict], Counter]:
    if hashlib.sha256(source.read_bytes()).hexdigest() != SOURCE_SHA256:
        raise SystemExit("This is not the version of the Bitext file the rules were written for.")
    with source.open(newline="") as f:
        rows = list(csv.DictReader(f))
    rules = yaml.safe_load((FOLDER / "rules.yaml").read_text())
    fix = TypoFixer([r["instruction"] for r in rows if not {SWEARING, TYPOS} & set(r["tags"])])

    counts: Counter = Counter(rows=len(rows))
    seen: set[str] = set()
    by_answer: dict[str, list[dict]] = defaultdict(list)
    for number, row in enumerate(rows):
        text = " ".join(row["instruction"].split())
        if SWEARING in row["tags"]:
            counts["dropped: swearing"] += 1
        elif simplify(text) in seen:
            counts["dropped: duplicate"] += 1
        elif (answer := label(fix(text), rules.get(row["intent"], []))) is None:
            counts["dropped: no single answer"] += 1
        else:
            seen.add(simplify(text))
            by_answer[answer].append(
                {"row": number, "text": text, "topic": row["intent"], "answer": answer}
            )
    counts["labelled"] = sum(map(len, by_answer.values()))

    kept = []
    for answer in sorted(by_answer):
        found = by_answer[answer]
        sample = random.Random(f"{SEED}-{answer}").sample(found, min(PER_ANSWER, len(found)))
        kept += sorted(sample, key=lambda q: q["row"])
    counts["kept"] = len(kept)
    return kept, counts


def main() -> None:
    kept, counts = build(Path(sys.argv[1]))
    with (FOLDER / "questions.jsonl").open("w") as f:
        f.write(json.dumps({"notice": NOTICE}) + "\n")
        f.writelines(json.dumps(q, ensure_ascii=False) + "\n" for q in kept)
    for name, n in counts.items():
        print(f"{n:>6}  {name}")


if __name__ == "__main__":
    main()
