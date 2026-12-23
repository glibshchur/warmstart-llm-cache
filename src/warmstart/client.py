"""What a model call looks like, what it costs, and the limit on what a run may spend."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from enum import StrEnum
from threading import Lock
from typing import Literal, Protocol

# How a run uses the provider's own cache: not at all, whatever it does by itself, or one we make.
PrefixCache = Literal[False, "automatic", "explicit"]


class Finish(StrEnum):
    """Why the model stopped writing. Only ``STOP`` means a complete reply."""

    STOP = "stop"
    MAX_TOKENS = "max_tokens"
    BLOCKED = "blocked"
    OTHER = "other"


@dataclass(frozen=True)
class Settings:
    """Everything about a call, other than its words, that can change the reply."""

    model: str = "gemini-3.5-flash-lite"
    temperature: float = 0.0  # the same question should get the same reply
    thinking: str = "minimal"
    max_output_tokens: int = 400


@dataclass(frozen=True)
class ModelRequest:
    """``system`` is the same for every customer. ``prompt`` is what changes."""

    system: str
    prompt: str
    has_record: bool = False  # does the prompt hold this customer's own record?

    def key(self, settings: Settings) -> str:
        """A fingerprint of the call, used to find its recorded reply."""
        body = json.dumps([asdict(settings), self.system, self.prompt], sort_keys=True)
        return hashlib.sha256(body.encode()).hexdigest()[:24]


@dataclass(frozen=True)
class ModelReply:
    text: str
    finish: Finish
    input_tokens: int  # all of them, including the cached ones
    cached_tokens: int  # the part the provider read from its own prefix cache
    output_tokens: int  # includes thinking, which is billed as output
    ms: float


@dataclass(frozen=True)
class Price:
    """USD per million tokens."""

    input: float
    cached: float
    output: float
    storage_hour: float = 0.0  # rent for an explicit prefix cache, per million tokens an hour

    def usd(self, reply: ModelReply) -> float:
        return (
            (reply.input_tokens - reply.cached_tokens) * self.input
            + reply.cached_tokens * self.cached
            + reply.output_tokens * self.output
        ) / 1e6

    def most(self, request: ModelRequest, settings: Settings) -> float:
        """More than this call can cost. A token is never shorter than one byte."""
        size = len((request.system + request.prompt).encode()) + 100  # room for the marker
        return (size * self.input + settings.max_output_tokens * self.output) / 1e6


# Gemini Developer API, paid tier, checked 2026-12-23 at https://aistudio.google.com/docs/pricing.
# 3.8 Flash costs half this until 2026-12-31. The lasting price is the one a monthly saving
# should be worked out from, and it makes the spend limit stricter, not looser.
PRICES = {
    "gemini-3.5-flash-lite": Price(input=0.30, cached=0.03, output=2.50, storage_hour=1.0),
    "gemini-3.8-flash": Price(input=1.50, cached=0.15, output=7.50, storage_hour=1.0),
}


def price_for(model: str) -> Price:
    """A model with no known price can't be kept inside a limit, so it can't be used."""
    if model not in PRICES:
        raise KeyError(f"No price for {model!r}. Add it to PRICES (known: {', '.join(PRICES)})")
    return PRICES[model]


class ModelClient(Protocol):
    @property
    def settings(self) -> Settings: ...

    def generate(self, request: ModelRequest) -> ModelReply: ...


class SpendLimitReached(RuntimeError):
    pass


class SpendLimit:
    """Refuses a call that could take the total over the limit, before it is made.

    Each call first sets aside the most it could cost, then swaps that for the real price. So
    several calls in flight at once can't slip past the limit together.
    """

    def __init__(self, usd: float, spent: float = 0.0):
        self.limit, self.spent = usd, spent
        self._held = 0.0
        self._lock = Lock()

    def hold(self, usd: float) -> None:
        with self._lock:
            if self.spent + self._held + usd > self.limit:
                raise SpendLimitReached(
                    f"${self.spent:.2f} of ${self.limit:.2f} is spent, and the next call "
                    f"could cost ${usd:.4f}"
                )
            self._held += usd

    def settle(self, held: float, cost: float) -> None:
        with self._lock:
            self._held -= held
            self.spent += cost
