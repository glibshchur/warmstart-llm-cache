"""Layer two: a question asked in other words gets the same reply. Kept in Redis, found by meaning.

A small model on this machine turns each question into 384 numbers, so that questions about the
same thing land close together. Redis finds the closest saved one. Closeness alone is wrong far
too often here (see ``details.py``), so replies are filed in groups: the same versions, the same
tier and the same details. A search only ever looks inside one group.

Only a reply the model wrote is saved, never a reused one. So a question is always compared with
the question its reply was written for, and small differences can't add up from match to match.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

import numpy as np
from redis import Redis
from redis.commands.search.field import TagField, VectorField
from redis.commands.search.index_definition import IndexDefinition, IndexType
from redis.commands.search.query import Query
from redis.exceptions import RedisError, ResponseError

from warmstart.details import details
from warmstart.exact import DAY
from warmstart.key import SharedAsk, Versions, fingerprint
from warmstart.replay import Hit, SavedReply
from warmstart.routed import SharedCache

MODEL = "BAAI/bge-small-en-v1.5"
DIMENSIONS = 384
# Chosen on the tuning questions: no wrong reply from 0.90 up, one at 0.89. This leaves a margin.
THRESHOLD = 0.92
FOLDER = Path(__file__).parents[2] / ".models"


class Embedder:
    """Runs on this machine: no key, no price, a few milliseconds. The first use downloads 64 MB."""

    def __init__(self) -> None:
        from fastembed import TextEmbedding  # slow to import, and not every command needs it

        self._model = TextEmbedding(MODEL, cache_dir=str(FOLDER))
        # A miss is embedded for the lookup and again for the save. Do the work once.
        self._one = lru_cache(maxsize=1024)(lambda text: self.many([text])[0])

    def many(self, texts: list[str]) -> np.ndarray:
        """One row each, all of length 1, so multiplying two rows gives their similarity."""
        return np.array(list(self._model.embed(texts, batch_size=32)), dtype=np.float32)

    def forget(self) -> None:
        self._one.cache_clear()

    def __call__(self, text: str) -> np.ndarray:
        return self._one(text)


class SemanticCache:
    def __init__(
        self,
        redis: Redis,
        current: Callable[[], Versions],
        embed: Callable[[str], np.ndarray],
        *,
        threshold: float = THRESHOLD,
        keep_for: timedelta = DAY,
        namespace: str = "warmstart",
    ):
        self.redis, self.current, self.embed = redis, current, embed
        self.threshold, self.keep_for = threshold, keep_for
        self.name = f"{namespace}:semantic"
        self.failures = 0  # times Redis couldn't be used; the customer still got an answer

    def group(self, ask: SharedAsk, versions: Versions) -> str | None:
        """None when nothing in the question was understood. Then there is nothing to compare."""
        found = details(ask.text)
        return fingerprint([MODEL, asdict(versions), ask.tier, found]) if found else None

    def lookup(self, ask: SharedAsk) -> Hit | None:
        versions = self.current()
        group = self.group(ask, versions)
        if group is None:
            return None
        query = (
            Query(f"(@group:{{{group}}})=>[KNN 1 @vector $asked AS distance]")
            .return_fields("reply", "distance")
            .dialect(2)
        )
        try:
            asked = {"asked": self.embed(ask.text).tobytes()}
            found = self.redis.ft(self.name).search(query, asked).docs
            if not found or (similarity := 1 - float(found[0].distance)) < self.threshold:
                return None
            entry = json.loads(found[0].reply)
            reply = SavedReply(entry["id"], entry["text"], False, versions)
            return Hit(reply, "semantic", entry["question"], similarity)
        except ResponseError as error:
            if not no_index(error):
                self.failures += 1
            return None  # nothing has been saved yet, or Redis restarted empty
        except (RedisError, AttributeError, ValueError, KeyError, TypeError):
            self.failures += 1
            return None

    def save(self, ask: SharedAsk, reply: SavedReply) -> None:
        if reply.written_from is None:
            raise ValueError("A reply can't be saved without knowing what it was written from")
        group = self.group(ask, reply.written_from)
        if group is None:
            return
        entry = json.dumps({"id": reply.id, "text": reply.text, "question": ask.text})
        fields = {"group": group, "reply": entry, "vector": self.embed(ask.text).tobytes()}
        key = f"{self.name}:{fingerprint([group, ask.text])}"
        try:
            self._make_index()
            with self.redis.pipeline() as both:  # never one without the other: no expiry, no save
                both.hset(key, mapping=fields)
                both.expire(key, self.keep_for)
                both.execute()
        except RedisError:
            self.failures += 1

    def _make_index(self) -> None:
        index = self.redis.ft(self.name)
        try:
            index.info()
            return
        except ResponseError as error:
            if not no_index(error):
                raise
        shape = {"TYPE": "FLOAT32", "DIM": DIMENSIONS, "DISTANCE_METRIC": "COSINE"}
        try:
            # FLAT compares with every reply in the group. Groups are small, and it never misses.
            index.create_index(
                [TagField("group"), VectorField("vector", "FLAT", shape)],
                definition=IndexDefinition(prefix=[f"{self.name}:"], index_type=IndexType.HASH),
            )
        except ResponseError as error:
            if "already exists" not in str(error).lower():  # another worker was first
                raise


def no_index(error: ResponseError) -> bool:
    text = str(error).lower()
    return "no such index" in text or "unknown index" in text or "not found" in text


class Layers:
    """Ask each cache in turn, cheapest first."""

    def __init__(self, *caches: SharedCache):
        self.caches = caches

    def lookup(self, ask: SharedAsk) -> Hit | None:
        return next((hit for cache in self.caches if (hit := cache.lookup(ask))), None)

    def save(self, ask: SharedAsk, reply: SavedReply) -> None:
        for cache in self.caches:
            cache.save(ask, reply)
