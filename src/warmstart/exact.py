"""Layer one: the same question again gets the same reply. Kept in Redis.

Two things make a saved reply stop being used. A change to the policies, the catalogue, the
prompt or the model settings changes the key, so older replies are never found again. And every
reply is dropped a day after it was written, however often it is read, so a mistake nobody has
noticed can't be repeated for longer than that.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from datetime import timedelta

from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

from warmstart.key import SharedAsk, Versions, shared_key
from warmstart.replay import Hit, SavedReply

DAY = timedelta(days=1)
URL = "redis://127.0.0.1:6390/0"  # compose.yaml


def connect(url: str | None = None) -> Redis:
    """Gives up after a tenth of a second and never retries: asking the model is the backup."""
    return Redis.from_url(
        url or os.environ.get("WARMSTART_REDIS_URL", URL),
        decode_responses=True,
        socket_connect_timeout=0.1,
        socket_timeout=0.1,
        retry=Retry(NoBackoff(), 0),
    )


class ExactCache:
    def __init__(
        self,
        redis: Redis,
        current: Callable[[], Versions],
        *,
        keep_for: timedelta = DAY,
        namespace: str = "warmstart",
    ):
        self.redis, self.current = redis, current
        self.keep_for, self.namespace = keep_for, namespace
        self.failures = 0  # times Redis couldn't be used; the customer still got an answer

    def _name(self, ask: SharedAsk, versions: Versions) -> str:
        return f"{self.namespace}:exact:{shared_key(ask, versions)}"

    def lookup(self, ask: SharedAsk) -> Hit | None:
        versions = self.current()
        try:
            found = self.redis.get(self._name(ask, versions))
        except RedisError:
            self.failures += 1
            return None
        if found is None:
            return None
        try:
            entry = json.loads(found)
            reply = SavedReply(entry["id"], entry["text"], False, versions)
            question = entry["question"]
        except (ValueError, KeyError, TypeError):  # damaged, so treat it as not there
            self.failures += 1
            return None
        return Hit(reply, "exact", question, 1.0)

    def save(self, ask: SharedAsk, reply: SavedReply) -> None:
        if reply.written_from is None:
            raise ValueError("A reply can't be saved without knowing what it was written from")
        # Filed under what the model was told, not under what is current by now. A policy can
        # change while the model is writing.
        name = self._name(ask, reply.written_from)
        entry = json.dumps({"id": reply.id, "text": reply.text, "question": ask.text})
        try:
            self.redis.set(name, entry, ex=self.keep_for)
        except RedisError:
            self.failures += 1
