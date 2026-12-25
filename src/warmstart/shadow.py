"""Shadow mode: try the reuse layers on real questions without any customer getting a saved reply.

Every customer gets a fresh reply. Afterwards, in the background, the cache is asked what it
would have sent instead. Each time it finds something, both replies are written down for a person
to compare. It costs the customer no time, and nothing that goes wrong here can reach them.

Two rules keep it honest:

- A reply that would have been reused is not replaced by the fresh one. A live cache would have
  saved nothing at that point, and its reply would still run out a day after it was written.
- The lookup comes about half a second later than a live one, after the model has answered. Two
  customers who ask the same thing within that half second count as reuse here, and wouldn't be.

Only questions we would share are written down, and never who asked. Of all others only the number
is kept. The gate does let a personal question through now and then, so keep the log private and
delete it once it has been read.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import BoundedSemaphore

from warmstart.key import SharedAsk
from warmstart.replay import Hit, SavedReply
from warmstart.routed import SharedCache, shareable
from warmstart.traffic import Ask


class FileLog:
    """One line of JSON per would-be reuse. Only the user who runs the assistant can read it."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path

    def __call__(self, entry: dict) -> None:
        file = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with open(file, "a", encoding="utf-8") as lines:
            lines.write(json.dumps(entry, ensure_ascii=False) + "\n")


class Shadow:
    """Goes where the live cache would go. ``lookup`` never finds anything, on purpose."""

    def __init__(self, shared: SharedCache, log: Callable[[dict], None], *, room: int = 100):
        self.shared, self.log = shared, log
        self.answered = self.shareable = self.would_reuse = 0
        self.needed_record = 0  # would have been reused, yet the model needed a record to answer
        self.failures = 0
        self.skipped = 0  # arrived while too many were waiting, so nothing is known about them
        self._room = BoundedSemaphore(room)
        # One worker, so questions are handled in the order they were answered.
        self._worker = ThreadPoolExecutor(1, thread_name_prefix="shadow")

    def lookup(self, ask: Ask) -> Hit | None:
        return None

    def save(self, ask: Ask, reply: SavedReply) -> None:
        """Call this once the customer has the reply. It returns at once."""
        if not self._room.acquire(blocking=False):
            self.skipped += 1
            return
        try:
            self._worker.submit(self._watch, ask, reply)
        except RuntimeError:  # already closed
            self._room.release()
            self.skipped += 1

    def close(self) -> None:
        """Finish what is waiting."""
        self._worker.shutdown(wait=True)

    def _watch(self, ask: Ask, reply: SavedReply) -> None:
        try:
            self.answered += 1
            if not shareable(ask):
                return
            self.shareable += 1
            asked = SharedAsk(ask.text, ask.tier)
            hit = self.shared.lookup(asked)
            if hit is None:
                if not reply.saw_record:
                    self.shared.save(asked, reply)
                return
            self.would_reuse += 1
            self.needed_record += reply.saw_record
            self.log(
                {
                    "at": datetime.now(UTC).isoformat(timespec="seconds"),
                    "id": reply.id,
                    "saved_id": hit.reply.id,
                    "layer": hit.layer,
                    "similarity": hit.similarity,
                    "tier": ask.tier,
                    "asked": ask.text,
                    "written_for": hit.question,
                    "saved_reply": hit.reply.text,
                    # Written from somebody's record, so it isn't ours to write down.
                    "fresh_reply": None if reply.saw_record else reply.text,
                    "needed_record": reply.saw_record,
                }
            )
        except Exception:  # the customer already has an answer, so nothing here may matter to them
            self.failures += 1
        finally:
            self._room.release()
