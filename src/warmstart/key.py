"""The name a saved reply is filed under. Anything that could change the reply is part of it.

There is no field for the customer, on purpose. Questions about one customer never reach the
shared cache, so ``SharedAsk`` has nowhere to put a customer id.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from dataclasses import asdict, dataclass
from functools import cache

from warmstart.client import Settings
from warmstart.prompt import Knowledge, request_for
from warmstart.store import Tier
from warmstart.traffic import Ask


def fingerprint(value: object) -> str:
    body = json.dumps(value, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(body.encode()).hexdigest()[:16]


@dataclass(frozen=True)
class SharedAsk:
    """A question as the shared cache sees it."""

    text: str
    tier: Tier


@dataclass(frozen=True)
class Versions:
    """Fingerprints of the content itself, so nobody has to remember to raise a number.

    Take these once, when the question arrives, and use them for both the lookup and the save.
    If a policy changes while the model is writing, its reply is then filed under the old policy
    and never served under the new one.
    """

    settings: str  # the model, temperature, thinking level and length limit
    prompt: str  # the rules, and how the question is laid out below them
    policies: str
    catalogue: str


@cache  # the same knowledge is fingerprinted once, not on every question
def versions_of(settings: Settings, knowledge: Knowledge) -> Versions:
    layout = [
        request_for(Ask("?", "c01", tier), with_record=False, knowledge=knowledge).prompt
        for tier in ("standard", "plus")
    ]
    return Versions(
        settings=fingerprint(asdict(settings)),
        prompt=fingerprint([knowledge.rules, layout]),
        policies=fingerprint(knowledge.policies),
        catalogue=fingerprint(knowledge.catalogue),
    )


def normalize(text: str) -> str:
    """Drop only differences that can't change the meaning: case, spacing and the final mark.

    Digits, signs, inner punctuation and other alphabets stay as they are. Two questions that
    need different replies must never end up the same here, because nothing later would notice.
    """
    text = unicodedata.normalize("NFC", text).replace("’", "'").casefold()
    text = " ".join(text.split())
    return text.rstrip("?!. ") or text


def shared_key(ask: SharedAsk, versions: Versions) -> str:
    return fingerprint([asdict(versions), ask.tier, normalize(ask.text)])
