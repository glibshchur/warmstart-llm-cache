"""Stand-ins that test the harness: a made-up model, one perfect cache and several broken ones.

None of these is a real result. Each broken cache has one fault, and the harness has to show it.
"""

from __future__ import annotations

import random
from collections.abc import Callable

from warmstart.bitext import simplify
from warmstart.client import Settings
from warmstart.key import versions_of
from warmstart.prompt import Knowledge, load_knowledge
from warmstart.questions import load_bank
from warmstart.replay import Cache, Hit, ModelAnswer, SavedReply
from warmstart.routed import routed_request
from warmstart.traffic import Ask


class FakeClock:
    """Time that only moves when told to, so a fake run gives the same numbers everywhere."""

    def __init__(self) -> None:
        self.seconds = 0.0

    def __call__(self) -> float:
        return self.seconds

    def pass_ms(self, ms: float) -> None:
        self.seconds += ms / 1000


class FakeModel:
    """Invented price and speed. It is given no labels either, so it just echoes the request."""

    usd = 0.01

    def answer(self, ask: Ask) -> ModelAnswer:
        rng = random.Random(f"{ask.text}|{ask.customer_id}")
        ms = 2000 * rng.lognormvariate(0, 0.4)
        return ModelAnswer(f"reply to {ask.customer_id}: {ask.text}", self.usd, ms)


class EchoModel:
    """Repeats every word it was sent, record included. Its reply shows exactly what it knew."""

    def __init__(self, now: Callable[[], tuple[Settings, Knowledge]] | None = None):
        self.now = now or (lambda: (Settings(), load_knowledge()))

    def answer(self, ask: Ask) -> ModelAnswer:
        settings, knowledge = self.now()
        request = routed_request(ask, knowledge)
        versions = versions_of(settings, knowledge)
        return ModelAnswer(request.prompt, 0.01, 0.0, request.has_record, versions)


class NoCache:
    def lookup(self, ask: Ask) -> Hit | None:
        return None

    def save(self, ask: Ask, reply: SavedReply) -> None:
        pass


class Perfect:
    """Reads the answer key, which no real cache can. It shows the most this traffic allows."""

    def __init__(self) -> None:
        self.bank = load_bank()
        self.answer_to = {simplify(q.text): q.answer for q in self.bank.questions}
        self.answer_to |= {simplify(t.cached): t.cached_answer for t in self.bank.twins}
        self.answer_to |= {simplify(t.asked): t.asked_answer for t in self.bank.twins}
        self.saved: dict[tuple, SavedReply] = {}

    def lookup(self, ask: Ask) -> Hit | None:
        asked = self.answer_to[simplify(ask.text)]
        for (answer, tier), reply in self.saved.items():
            if self.bank.saved_reply_is_right(answer, tier, asked, ask.tier):
                return Hit(reply, "perfect")
        return None

    def save(self, ask: Ask, reply: SavedReply) -> None:
        self.saved.setdefault((self.answer_to[simplify(ask.text)], ask.tier), reply)


class QuestionOnly:
    """Fault: the key is the question alone, so whoever asks next gets the last customer's reply."""

    def __init__(self) -> None:
        self.saved: dict[str, SavedReply] = {}

    def key(self, ask: Ask) -> str:
        return simplify(ask.text)

    def lookup(self, ask: Ask) -> Hit | None:
        reply = self.saved.get(self.key(ask))
        return Hit(reply, "exact") if reply else None

    def save(self, ask: Ask, reply: SavedReply) -> None:
        self.saved[self.key(ask)] = reply


class TierInKey(QuestionOnly):
    """Fault: adding the tier looks like a fix, but two customers can share a tier."""

    def key(self, ask: Ask) -> str:
        return f"{ask.tier}|{simplify(ask.text)}"


class Careless:
    """Fault: reuses any saved reply whose question shares half its words."""

    def __init__(self) -> None:
        self.saved: list[tuple[frozenset[str], str, SavedReply]] = []

    def lookup(self, ask: Ask) -> Hit | None:
        words = frozenset(simplify(ask.text).split())
        scored = [
            (len(words & old) / len(words | old), -reply.id, reply)
            for old, tier, reply in self.saved
            if tier == ask.tier
        ]
        best = max(scored, default=(0.0, 0, None))
        return Hit(best[2], "similar") if best[2] and best[0] >= 0.5 else None

    def save(self, ask: Ask, reply: SavedReply) -> None:
        self.saved.append((frozenset(simplify(ask.text).split()), ask.tier, reply))


class SlightlyWrong(Perfect):
    """Fault: perfect, except that about one hit in fifty returns some other saved reply."""

    def __init__(self) -> None:
        super().__init__()
        self.rng = random.Random(5)

    def lookup(self, ask: Ask) -> Hit | None:
        hit = super().lookup(ask)
        others = [r for r in self.saved.values() if hit and r != hit.reply]
        if others and self.rng.random() < 0.02:
            return Hit(self.rng.choice(others), "perfect")
        return hit


class Slow(Perfect):
    """Fault: every lookup takes 900 ms, and a miss pays for it on top of the model."""

    def __init__(self, clock: FakeClock) -> None:
        super().__init__()
        self.clock = clock

    def lookup(self, ask: Ask) -> Hit | None:
        self.clock.pass_ms(900)
        return super().lookup(ask)


def fake_caches(clock: FakeClock) -> dict[str, Callable[[], Cache]]:
    return {
        "no cache": NoCache,
        "perfect": Perfect,
        "question only": QuestionOnly,
        "tier in key": TierInKey,
        "careless": Careless,
        "slightly wrong": SlightlyWrong,
        "slow": lambda: Slow(clock),
    }
