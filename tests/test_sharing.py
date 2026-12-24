"""Only a question we are sure is general may be shared. When unsure, the answer is no."""

import re

import pytest

from warmstart.questions import load_bank
from warmstart.replay import SavedReply
from warmstart.routed import RoutedCache, shareable
from warmstart.run_sharing import load
from warmstart.sharing import may_share, understood
from warmstart.store import load_store
from warmstart.traffic import Ask


@pytest.mark.parametrize(
    "text",
    [
        "How do I return something?",
        "can i pay by card",
        "do you have a store in Austin?",
        "how much is express shipping",
        "I want to cancel my order, how do I do it?",
        "how do i change the address on it",
        "i forgot my password",
        "opening hours",
    ],
)
def test_a_rule_or_a_way_to_do_something_may_be_shared(text):
    assert may_share(text)


@pytest.mark.parametrize(
    "text",
    [
        "is my refund done",
        "is mine one of the late ones",
        "do i already have an account",
        "has the refund been sent",
        "was my claim accepted",
        "order update pls",
        "kettle still a no show",
        "is there a return open on my account",
        "you have sent it or no?",
        "do you have my return",
        "my parcel",
        "",
    ],
)
def test_how_something_stands_is_never_shared(text):
    assert not may_share(text)


def test_a_word_it_cannot_read_is_a_reason_to_say_no():
    """ "I need to fid my shipment" was once taken for a general question and reused."""
    assert may_share("how do I return my order")
    assert not may_share("how do I retrzn my order")
    assert not may_share("I need to fid my shipment, where could I do it?")


@pytest.mark.parametrize(
    "text",
    [
        "I got to find m package, where to do it?",
        "can I see where m order is?",
        "can I see where order is?",
        "wheres any package",
        "when was pan delivered",
        "how much is left on gift card",
        "is acount deleted",
        "is plus canceled now",
        "is mine one of the late ones",
        "whats by tracking number",
    ],
)
def test_my_can_be_mistyped_or_left_out(text):
    assert not may_share(text)


def test_a_slip_is_not_a_known_word():
    """The first three came with the router's list: from "8 p.m." and from common typos."""
    assert not any(map(understood, ["m", "ym", "acount", "roder", "mu", ""]))
    assert all(map(understood, ["my", "x", "up", "account", "order", "warranty", "much"]))


def test_no_slip_in_my_lets_a_personal_tuning_question_through():
    bank, customer = load_bank(), load_store().customers[0]
    texts = {t for name in ("tune", "retired") for t, personal in load()[name] if personal}
    texts |= {
        q.text for q in bank.questions if q.split == "tune" and bank.answers[q.answer].customer
    }
    slips = ("m", "y", "ym", "ny", "mt", "mmy", "me", "by", "any", "may", "mu", "")
    checked = 0
    for text in texts:
        for slip in slips:
            mistyped = re.sub(r"\bmy\b", slip, text, flags=re.IGNORECASE)
            if mistyped != text:
                checked += 1
                assert not shareable(Ask(mistyped, customer.id, customer.tier)), mistyped
    assert checked > 1000


def test_being_able_to_is_not_the_same_as_having():
    assert may_share("do i have to pay for a return")
    assert not may_share("do i have a return")
    assert may_share("can you update my address")
    assert not may_share("any update on my address")


def test_no_personal_tuning_question_gets_through():
    bank = load_bank()
    customer = load_store().customers[0]
    tune = [q for q in bank.questions if q.split == "tune"]
    asks = {q: Ask(q.text, customer.id, customer.tier) for q in tune}
    assert not [q.text for q in tune if bank.answers[q.answer].customer and shareable(asks[q])]
    general = [q for q in tune if not bank.answers[q.answer].customer]
    assert sum(shareable(asks[q]) for q in general) > len(general) / 2


class Remembers:
    """A cache that says yes to everything, so only the wrapper can refuse."""

    def __init__(self):
        self.looked, self.saved = [], []

    def lookup(self, ask):
        self.looked.append(ask.text)

    def save(self, ask, reply):
        self.saved.append(ask.text)


def test_a_held_back_question_neither_reads_nor_writes_the_cache():
    inside = Remembers()
    cache = RoutedCache(inside)
    reply = SavedReply(1, "some reply", saw_record=False)
    for text in ("I need to fid my shipment, where could I do it?", "do you gift wrap"):
        ask = Ask(text, load_store().customers[0].id, "standard")
        cache.lookup(ask)
        cache.save(ask, reply)
    assert inside.looked == inside.saved
    assert "I need to fid my shipment, where could I do it?" not in inside.saved


def test_the_older_guards_still_work_by_themselves(monkeypatch):
    """The gate now stops most of what these two stop, which would hide it if they broke."""
    monkeypatch.setattr("warmstart.routed.may_share", lambda text: True)
    inside = Remembers()
    cache = RoutedCache(inside)
    who = load_store().customers[0]
    cache.save(Ask("where is my order", who.id, who.tier), SavedReply(1, "r", saw_record=False))
    cache.lookup(Ask("where is my order", who.id, who.tier))
    cache.save(Ask("do you gift wrap", who.id, who.tier), SavedReply(2, "r", saw_record=True))
    assert not inside.saved and not inside.looked
