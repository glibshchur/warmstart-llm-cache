"""Pay for each reply once, keep it, and play it back for free.

Format: JSON Lines. The first line holds the settings, then one line per reply, written as it
arrives, so a run that stops halfway keeps what it paid for and can carry on from there.

A question that comes up three times is asked and recorded three times. The three calls take
different lengths of time, and that spread is part of what p95 measures.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict, deque
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from threading import Event, Lock

from warmstart.client import (
    Finish,
    ModelClient,
    ModelReply,
    ModelRequest,
    PrefixCache,
    Settings,
    SpendLimit,
    price_for,
)
from warmstart.key import versions_of
from warmstart.prompt import load_knowledge
from warmstart.replay import ModelAnswer
from warmstart.routed import for_customer, routed_request, second_request
from warmstart.traffic import Ask


class NotRecorded(LookupError):
    pass


class PrefixCacheUsed(RuntimeError):
    """The no-cache run got a discount from the provider's cache, so it isn't a baseline."""


class Recording:
    def __init__(self, path: Path, settings: Settings, *, prefix_cache: PrefixCache):
        self.path, self.settings = path, settings
        self.replies: dict[str, list[ModelReply]] = defaultdict(list)
        self._lock = Lock()
        header = {"settings": asdict(settings), "prefix_cache": prefix_cache}
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(header) + "\n")
            return
        first, *lines = path.read_text().splitlines()
        if json.loads(first) != header:
            raise ValueError(f"{path} was recorded with other settings: {first}")
        for line in map(json.loads, lines):
            fields = {k: v for k, v in line.items() if k not in ("key", "prompt")}
            fields["finish"] = Finish(fields["finish"])
            self.replies[line["key"]].append(ModelReply(**fields))

    def add(self, request: ModelRequest, reply: ModelReply) -> None:
        key = request.key(self.settings)
        with self._lock, self.path.open("a") as file:
            # The prompt is kept so a person can read the file. The system prompt is in the key.
            file.write(json.dumps({"key": key, "prompt": request.prompt, **asdict(reply)}) + "\n")
            self.replies[key].append(reply)

    @property
    def usd(self) -> float:
        price = price_for(self.settings.model)
        return sum(price.usd(r) for found in self.replies.values() for r in found)

    def missing(self, requests: Sequence[ModelRequest]) -> list[ModelRequest]:
        """The calls still to make: each request as often as it's asked, less what is here."""
        have = Counter({key: len(found) for key, found in self.replies.items()})
        todo = []
        for request in requests:
            key = request.key(self.settings)
            if have[key]:
                have[key] -= 1
            else:
                todo.append(request)
        return todo


def record(
    requests: Sequence[ModelRequest],
    client: ModelClient,
    recording: Recording,
    limit: SpendLimit,
    *,
    workers: int = 4,  # 8 at once slowed replies by about 15%, 4 by about 7% (2026-12-23)
    allow_cached: bool,
) -> None:
    """Make the missing calls, several at a time, and stop everything at the first problem."""
    price = price_for(client.settings.model)
    stop = Event()

    def call(request: ModelRequest) -> None:
        if stop.is_set():
            return
        try:
            held = price.most(request, client.settings)
            limit.hold(held)
            cost = held  # a call that fails is counted at its most, in case it was billed
            try:
                reply = client.generate(request)
                cost = price.usd(reply)
            finally:
                limit.settle(held, cost)
            recording.add(request, reply)
            if reply.cached_tokens and not allow_cached:
                raise PrefixCacheUsed(f"{reply.cached_tokens} tokens came from Gemini's cache")
        except BaseException:
            stop.set()
            raise

    with ThreadPoolExecutor(workers) as pool:
        futures = [pool.submit(call, r) for r in recording.missing(requests)]
    for future in futures:
        future.result()


def record_traffic(
    asks: Sequence[Ask], client: ModelClient, recording: Recording, limit: SpendLimit, **options
) -> None:
    """Record every call these questions need, including the ones the model asks for."""
    firsts = [routed_request(ask) for ask in asks]
    record(firsts, client, recording, limit, **options)
    seconds = []
    for ask, first in zip(asks, firsts, strict=True):
        # A repeated question has several replies. If any needs a record, all askers get one, so
        # a later replay that reuses the replies in another order still finds what it needs.
        for reply in recording.replies[first.key(recording.settings)]:
            if second := second_request(ask, first, reply.text):
                seconds.append(second)
                break
    record(seconds, client, recording, limit, **options)


class RecordedModel:
    """Plays a recording back through the replay harness. It has no way to call a model."""

    def __init__(self, recording: Recording, *, at_once: bool = False):
        self._settings, self._at_once = recording.settings, at_once
        self._price = price_for(recording.settings.model)
        self._left = {key: deque(found) for key, found in recording.replies.items()}

    def _next(self, request: ModelRequest) -> ModelReply:
        left = self._left.get(request.key(self._settings))
        if not left:
            raise NotRecorded(f"No recorded reply left for {request.prompt!r}")
        return left.popleft()

    def answer(self, ask: Ask) -> ModelAnswer:
        request = routed_request(ask, at_once=self._at_once)
        reply = self._next(request)
        usd, ms = self._price.usd(reply), reply.ms
        if second := second_request(ask, request, reply.text):
            request, reply = second, self._next(second)
            # The customer waits for both calls, and both are paid for.
            usd, ms = usd + self._price.usd(reply), ms + reply.ms
        text = for_customer(reply.text)
        return ModelAnswer(
            text,
            usd,
            ms,
            request.has_record,
            versions_of(self._settings, load_knowledge()),
            complete=reply.finish is Finish.STOP and text == reply.text,
        )
