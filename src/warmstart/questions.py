"""The question bank and its answer key.

Every question carries the id of the answer it needs. Two questions share an id only when one
reply fully answers both, so "was that cache hit right?" becomes a comparison of two ids.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from functools import cache
from itertools import combinations
from typing import Literal

import yaml

from warmstart.store import DATA, Product, Record, Split, Tier, load_store

COUNTS = (2, 3, 4, 5, 6, 8)
PALETTE = ("navy", "black", "white", "sage", "clay", "gray", "green")
COLORS_ASKED = 6
GAPS = (-4, -2, 2, 5, 8)  # inches wider or narrower than the product


class Answer(Record):
    id: str
    split: Split
    reply: str | dict[Tier, str]
    covers: tuple[str, ...] = ()  # other answers this reply also gives outright
    customer: bool = False
    source: str | None = None  # the policy file; None when worked out from the catalogue

    def reply_for(self, tier: Tier) -> str:
        return self.reply if isinstance(self.reply, str) else self.reply[tier]


class Question(Record):
    id: str
    text: str
    answer: str
    split: Split
    source: Literal["bitext", "own", "product"]


class Twin(Record):
    split: Split
    kind: str
    cached: str
    cached_answer: str
    asked: str
    asked_answer: str


class Bank(Record):
    answers: dict[str, Answer]
    questions: tuple[Question, ...]
    twins: tuple[Twin, ...]

    def saved_reply_is_right(self, saved: str, saved_tier: Tier, asked: str, tier: Tier) -> bool:
        """Would the reply saved for one question be right for the one being asked now?"""
        old, new = self.answers[saved], self.answers[asked]
        if old.customer or new.customer:
            return False  # a customer's own answer is never right to reuse
        if saved != asked and asked not in old.covers:
            return False
        return old.reply_for(saved_tier) == old.reply_for(tier)


def number(value: float) -> str:
    return f"{value:g}"


def product_facts(p: Product) -> Iterator[tuple[str, str, dict[str, str], str]]:
    """Each thing one product can be asked: (answer id, kind, words to fill in, reply).

    Every reply names its product, so a reply about the wrong one reads as wrong.
    """
    width, depth, height = map(number, p.size)
    it = f"The {p.name}"
    size = f"{it} is {width} inches wide, {depth} deep and {height} high."
    stock = f"{it} is {'in stock' if p.in_stock else 'out of stock'}."
    yield f"{p.id}/price", "price", {}, f"{it} costs ${p.price}."
    yield f"{p.id}/size", "size", {}, size
    yield f"{p.id}/weight", "weight", {}, f"{it} weighs {number(p.weight)} pounds."
    yield f"{p.id}/material", "material", {}, f"{it} is made of {p.material}."
    yield f"{p.id}/colors", "colors", {}, f"{it} comes in {', '.join(p.colors)}."
    yield f"{p.id}/stock", "stock", {}, stock
    if p.dishwasher is not None:
        reply = "is dishwasher safe" if p.dishwasher else "has to be washed by hand"
        yield f"{p.id}/dishwasher", "dishwasher", {}, f"{it} {reply}."
    # Colors it has and colors it doesn't, so "yes" isn't always the right guess.
    missing = [c for c in PALETTE if c not in p.colors]
    for color in (*p.colors, *missing)[:COLORS_ASKED]:
        reply = "comes" if color in p.colors else "doesn't come"
        yield f"{p.id}/color-{color}", "color", {"color": color}, f"{it} {reply} in {color}."
    for count in COUNTS:
        reply = f"{count} of the {p.name} cost ${count * p.price}."
        yield f"{p.id}/total-{count}", "total", {"count": str(count)}, reply


def fits_facts(p: Product) -> Iterator[tuple[str, str, dict[str, str], str]]:
    for space in (round(p.size[0]) + gap for gap in GAPS):
        if space <= 0:
            continue
        verdict = "fits" if p.size[0] <= space else "doesn't fit"
        reply = (
            f"The {p.name} {verdict} a {space} inch space. It is {number(p.size[0])} inches wide."
        )
        yield f"{p.id}/fits-{space}", "fits", {"width": str(space)}, reply


def pair_facts(a: Product, b: Product) -> Iterator[tuple[str, str, dict[str, str], str]]:
    words = {"other": b.name}
    if a.price != b.price:
        low, high = sorted((a, b), key=lambda p: p.price)
        reply = f"The {low.name} is cheaper: ${low.price}, against ${high.price}."
        yield f"{a.id}+{b.id}/cheaper", "cheaper", words, reply
    if a.weight != b.weight:
        light, heavy = sorted((a, b), key=lambda p: p.weight)
        reply = (
            f"The {heavy.name} is heavier: {number(heavy.weight)} pounds, "
            f"against {number(light.weight)}."
        )
        yield f"{a.id}+{b.id}/heavier", "heavier", words, reply
    if a.size[2] != b.size[2]:
        short, tall = sorted((a, b), key=lambda p: p.size[2])
        reply = (
            f"The {tall.name} is taller: {number(tall.size[2])} inches, "
            f"against {number(short.size[2])}."
        )
        yield f"{a.id}+{b.id}/taller", "taller", words, reply


def product_questions() -> tuple[list[Answer], list[Question]]:
    wording = yaml.safe_load((DATA / "questions" / "products.yaml").read_text())
    answers, questions = [], []
    for category in load_store().categories:
        facts = [(p, fact) for p in category.products for fact in product_facts(p)]
        if category.kind != "general":  # only furniture and appliances have to fit somewhere
            facts += [(p, fact) for p in category.products for fact in fits_facts(p)]
        for a, b in combinations(category.products, 2):
            facts += [(a, fact) for fact in pair_facts(a, b)]
        for product, (answer_id, kind, words, reply) in facts:
            # "It comes in black, white" also answers "does it come in black?".
            has = (f"{product.id}/color-{color}" for color in product.colors)
            covers = tuple(has) if kind == "colors" else ()
            answers.append(Answer(id=answer_id, split=category.split, reply=reply, covers=covers))
            questions += [
                Question(
                    id=f"{answer_id}#{i}",
                    text=text.format(name=product.name, **words),
                    answer=answer_id,
                    split=category.split,
                    source="product",
                )
                for i, text in enumerate(wording[kind][category.split], 1)
            ]
    return answers, questions


def policy_questions() -> tuple[list[Answer], list[Question]]:
    key = yaml.safe_load((DATA / "questions" / "answers.yaml").read_text())
    split_of = {family: split for split, names in key["families"].items() for family in names}
    answers, questions = [], []
    for entry in key["answers"]:
        split = split_of[entry["family"]]
        answers.append(
            Answer(
                id=entry["id"],
                split=split,
                reply=entry["answer"],
                covers=entry.get("covers", ()),
                customer=entry.get("customer", False),
                source=entry["from"],
            )
        )
        questions += [
            Question(id=f"{entry['id']}#{i}", text=t, answer=entry["id"], split=split, source="own")
            for i, t in enumerate(entry["ask"], 1)
        ]
    return answers, questions


def bitext_questions(answers: dict[str, Answer]) -> list[Question]:
    _notice, *lines = (DATA / "bitext" / "questions.jsonl").read_text().splitlines()
    return [
        Question(
            id=f"bitext-{row['row']}",
            text=row["text"],
            answer=row["answer"],
            split=answers[row["answer"]].split,
            source="bitext",
        )
        for row in map(json.loads, lines)
    ]


@cache
def load_bank() -> Bank:
    policy_answers, own = policy_questions()
    catalogue_answers, product = product_questions()
    everything = policy_answers + catalogue_answers
    answers = {a.id: a for a in everything}
    if len(answers) != len(everything):
        raise ValueError("Two answers share an id.")
    pairs = yaml.safe_load((DATA / "questions" / "near-twins.yaml").read_text())
    fields = ("kind", "cached", "cached_answer", "asked", "asked_answer")
    return Bank(
        answers=answers,
        questions=tuple(own + bitext_questions(answers) + product),
        twins=tuple(
            Twin(split=split, **dict(zip(fields, pair, strict=True)))
            for split, listed in pairs.items()
            for pair in listed
        ),
    )


class RoutingQuestion(Record):
    """A hard case for the router, written by someone who hadn't seen its rules."""

    text: str
    personal: bool
    split: Split


@cache
def load_routing() -> tuple[RoutingQuestion, ...]:
    path = DATA / "questions" / "routing.jsonl"
    lines = path.read_text().splitlines()[1:] if path.exists() else []  # the first is a note
    return tuple(RoutingQuestion.model_validate_json(line) for line in lines)
