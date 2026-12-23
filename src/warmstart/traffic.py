"""Turn the question bank into a stream of requests, in the order customers might send them."""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass
from functools import cache
from typing import Literal

import yaml

from warmstart.questions import load_bank
from warmstart.store import DATA, Customer, Split, Tier, load_store

Bucket = Literal["common", "customer", "tail"]
MIXES = ("main", "fewer-repeats", "more-repeats")


@dataclass(frozen=True)
class Ask:
    """All that a cache or a model is told. The answer label is deliberately not here."""

    text: str
    customer_id: str
    tier: Tier


@dataclass(frozen=True)
class Request:
    ask: Ask
    question_id: str
    answer: str  # the label, for scoring only
    bucket: Bucket


@cache
def assumptions() -> dict:
    return yaml.safe_load((DATA / "questions" / "traffic.yaml").read_text())


def skewed(count: int, skew: float) -> list[float]:
    return [1 / rank**skew for rank in range(1, count + 1)]


def make_traffic(count: int, mix: str = "main", split: Split = "test", seed: int = 1):
    """The same arguments always give the same stream, on any machine."""
    rng = random.Random(f"{mix}-{split}-{seed}")
    bank, settings = load_bank(), assumptions()
    shape = settings["mixes"][mix]

    wordings = defaultdict(list)
    for question in bank.questions:
        if question.split == split:
            wordings[question.answer].append(question)
    for listed in wordings.values():
        rng.shuffle(listed)  # which wording is the popular one is chance, not file order

    named = {bucket: settings[bucket][split] for bucket in ("common", "customer")}
    tail = sorted(wordings.keys() - set(named["common"]) - set(named["customer"]))
    deck: list[str] = []

    people: dict[Tier, list[Customer]] = defaultdict(list)
    for customer in load_store().customers:
        people[customer.tier].append(customer)

    stream = []
    buckets: tuple[Bucket, ...] = ("common", "customer", "tail")
    for bucket in rng.choices(buckets, [shape[b] for b in buckets], k=count):
        if bucket == "tail":
            if not deck:
                deck = rng.sample(tail, len(tail))
            answer = deck.pop()
        else:
            answer = rng.choices(named[bucket], skewed(len(named[bucket]), shape["skew"]))[0]
        options = wordings[answer]
        question = rng.choices(options, skewed(len(options), shape["skew"]))[0]
        tier: Tier = "plus" if rng.random() < settings["plus_share"] else "standard"
        customer = rng.choice(people[tier])
        stream.append(Request(Ask(question.text, customer.id, tier), question.id, answer, bucket))
    return stream
