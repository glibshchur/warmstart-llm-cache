"""Join the router to the prompt and to the cache, so both always act on the same decision.

A reply can only leak what it was written from. So the customer's record is sent only on the
personal route, and a reply written with a record in view is never saved, whatever the route.

The router reads words; the model reads meaning. When a personal question slips past the router,
the model gets it without a record and answers NEEDS_RECORD. The question is then asked again
with the record. That costs one short extra call, and nothing is saved.

Neither is sure to catch it. So a reply is shared only if ``sharing.py`` is also sure that the
question is general.
"""

from __future__ import annotations

import re
from typing import Protocol

from warmstart.client import ModelRequest
from warmstart.key import SharedAsk
from warmstart.prompt import Knowledge, request_for
from warmstart.replay import Hit, SavedReply
from warmstart.router import route
from warmstart.sharing import asks_how_theirs_stands, may_share
from warmstart.traffic import Ask


class SharedCache(Protocol):
    """A cache that is never told who is asking."""

    def lookup(self, ask: SharedAsk) -> Hit | None: ...

    def save(self, ask: SharedAsk, reply: SavedReply) -> None: ...


def record_at_once(ask: Ask) -> bool:
    """Send the record with the first call, though the router didn't call this personal?

    A question that slips past the router is asked twice, one call after the other, and those are
    most of our slowest replies. Here the gate's own checks say the second call would come anyway,
    so it is made first. One call costs less than two. Nothing changes about what is shared: these
    questions never are.
    """
    return not route(ask).personal and not may_share(ask.text) and asks_how_theirs_stands(ask.text)


def routed_request(
    ask: Ask, knowledge: Knowledge | None = None, *, at_once: bool = False
) -> ModelRequest:
    """``at_once`` is off by default: the main results were recorded without it."""
    with_record = route(ask).personal or (at_once and record_at_once(ask))
    return request_for(ask, with_record=with_record, knowledge=knowledge)


CANT_SEE = (
    "I can't see that from here. Please check Account > Orders, or contact our support team and "
    "we'll look into it."
)


def asks_for_record(reply: str) -> bool:
    # It once wrote NEED_RECORD, so the S is optional.
    return re.search(r"NEEDS?[_ ]RECORD", reply) is not None


def for_customer(reply: str) -> str:
    """The code word is a message to us. If it comes back anyway, no customer may see it."""
    return CANT_SEE if asks_for_record(reply) or not reply.strip() else reply


def second_request(ask: Ask, first: ModelRequest, reply: str) -> ModelRequest | None:
    """The follow-up call, when the model said it needs the record it wasn't given."""
    if first.has_record or not asks_for_record(reply):
        return None
    return request_for(ask, with_record=True)


def shareable(ask: Ask) -> bool:
    """Two checks have to agree: it doesn't look personal, and we are sure it is general."""
    return not route(ask).personal and may_share(ask.text)


class RoutedCache:
    """Puts the router and the sharing gate in front of any shared cache."""

    def __init__(self, shared: SharedCache):
        self.shared = shared

    def lookup(self, ask: Ask) -> Hit | None:
        return self.shared.lookup(SharedAsk(ask.text, ask.tier)) if shareable(ask) else None

    def save(self, ask: Ask, reply: SavedReply) -> None:
        if not reply.saw_record and shareable(ask):
            self.shared.save(SharedAsk(ask.text, ask.tier), reply)
