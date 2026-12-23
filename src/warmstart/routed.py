"""Join the router to the prompt and to the cache, so both always act on the same decision.

A reply can only leak what it was written from. So the customer's record is sent only on the
personal route, and a reply written with a record in view is never saved, whatever the route.

The router reads words; the model reads meaning. When a personal question slips past the router,
the model gets it without a record and answers NEEDS_RECORD. The question is then asked again
with the record. That costs one short extra call, and nothing is saved.
"""

from __future__ import annotations

from typing import Protocol

from warmstart.client import ModelRequest
from warmstart.key import SharedAsk
from warmstart.prompt import NEEDS_RECORD, request_for
from warmstart.replay import Hit, SavedReply
from warmstart.router import route
from warmstart.traffic import Ask


class SharedCache(Protocol):
    """A cache that is never told who is asking."""

    def lookup(self, ask: SharedAsk) -> Hit | None: ...

    def save(self, ask: SharedAsk, reply: SavedReply) -> None: ...


def routed_request(ask: Ask) -> ModelRequest:
    return request_for(ask, with_record=route(ask).personal)


def second_request(ask: Ask, first: ModelRequest, reply: str) -> ModelRequest | None:
    """The follow-up call, when the model said it needs the record it wasn't given."""
    if first.has_record or NEEDS_RECORD not in reply:
        return None
    return request_for(ask, with_record=True)


class RoutedCache:
    """Puts the router in front of any shared cache."""

    def __init__(self, shared: SharedCache):
        self.shared = shared

    def lookup(self, ask: Ask) -> Hit | None:
        if route(ask).personal:
            return None
        return self.shared.lookup(SharedAsk(ask.text, ask.tier))

    def save(self, ask: Ask, reply: SavedReply) -> None:
        if not reply.saw_record and not route(ask).personal:
            self.shared.save(SharedAsk(ask.text, ask.tier), reply)
