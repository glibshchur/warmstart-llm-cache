"""Layer three: Gemini keeps our instructions, so we stop paying full price to resend them.

This is the "explicit" kind of provider cache: we create it, pay a little rent by the hour, and
the discount is guaranteed while it exists. (The automatic kind needs no code, and promises
nothing.) It never holds a reply, so it can't give anyone a wrong one.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock

from google.genai import Client, errors, types

from warmstart.client import price_for
from warmstart.key import fingerprint

KEEP_SECONDS = 3600
RENEW_BELOW = 600  # renew when less than this is left, well before a request could find it gone
WAIT_AFTER_FAILURE = 60


@dataclass
class Rented:
    name: str
    tokens: int
    since: float
    until: float


class PrefixStore:
    """One cache per version of the instructions, created on first use.

    A changed prompt, policy or catalogue has another fingerprint, so it gets a new cache at once
    and the old one runs out by itself. Any trouble returns None: the caller then sends the
    instructions in full, which costs more and always works.
    """

    def __init__(self, client: Client, model: str, clock: Callable[[], float] = time.time):
        self._client, self._model, self._clock = client, model, clock
        self._rented: dict[str, Rented] = {}
        self._ended: list[tuple[Rented, float]] = []  # with when each stopped costing us
        self._try_again_at = 0.0
        self._lock = Lock()  # so that several first requests don't each create one

    def name_for(self, system: str) -> str | None:
        key = fingerprint(system)
        with self._lock:
            now = self._clock()
            found = self._rented.get(key)
            if found and now < found.until - RENEW_BELOW:
                return found.name
            if now < self._try_again_at:
                return found.name if found and now < found.until else None
            try:
                if found and now < found.until:
                    self._renew(found, now)
                else:
                    self._create(key, system, now)
            except errors.APIError:
                self._try_again_at = now + WAIT_AFTER_FAILURE
            current = self._rented.get(key)
            return current.name if current and now < current.until else None

    def _create(self, key: str, system: str, now: float) -> None:
        config = types.CreateCachedContentConfig(system_instruction=system, ttl=f"{KEEP_SECONDS}s")
        made = self._client.caches.create(model=self._model, config=config)
        self._end(key, now)
        self._rented[key] = Rented(
            made.name, made.usage_metadata.total_token_count, now, now + KEEP_SECONDS
        )

    def _renew(self, found: Rented, now: float) -> None:
        config = types.UpdateCachedContentConfig(ttl=f"{KEEP_SECONDS}s")
        self._client.caches.update(name=found.name, config=config)
        found.until = now + KEEP_SECONDS

    def _end(self, key: str, now: float) -> None:
        if old := self._rented.pop(key, None):
            self._ended.append((old, min(now, old.until)))

    def forget(self, name: str) -> None:
        """Gemini says it's gone. The next request makes a new one."""
        with self._lock:
            for key in [k for k, r in self._rented.items() if r.name == name]:
                self._end(key, self._clock())

    def close(self) -> None:
        """Delete everything, so the rent stops."""
        with self._lock:
            for key, rented in list(self._rented.items()):
                self._client.caches.delete(name=rented.name)
                self._end(key, self._clock())

    @property
    def usd(self) -> float:
        """Creating is billed as ordinary input, then rent for the time it was kept."""
        price, now = price_for(self._model), self._clock()
        kept = [*self._ended, *((r, min(now, r.until)) for r in self._rented.values())]
        return sum(
            r.tokens * (price.input + price.storage_hour * (end - r.since) / 3600) / 1e6
            for r, end in kept
        )
