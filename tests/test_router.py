"""No customer's details may reach another customer, whatever the cache behind the router does."""

import pytest

from warmstart.client import Settings
from warmstart.fakes import Careless, FakeClock, FakeModel, QuestionOnly, TierInKey
from warmstart.key import SharedAsk, shared_key, versions_of
from warmstart.prompt import load_knowledge
from warmstart.questions import load_bank
from warmstart.replay import Hit, ModelAnswer, SavedReply, replay, summarize
from warmstart.routed import RoutedCache, routed_request
from warmstart.router import route
from warmstart.run_router import cases, score
from warmstart.store import load_store
from warmstart.traffic import MIXES, Ask, make_traffic

CUSTOMERS = load_store().customers


class Exact:
    """The real key over a plain dictionary. Step 5 puts the same key over Redis."""

    def __init__(self):
        self.versions = versions_of(Settings(), load_knowledge())
        self.saved = {}

    def lookup(self, ask: SharedAsk) -> Hit | None:
        reply = self.saved.get(shared_key(ask, self.versions))
        return Hit(reply, "exact") if reply else None

    def save(self, ask: SharedAsk, reply: SavedReply) -> None:
        self.saved[shared_key(ask, self.versions)] = reply


class AlwaysHits:
    """The worst cache there could be: it gives everyone the first reply it ever saved."""

    def __init__(self):
        self.first = None

    def lookup(self, ask):
        return Hit(self.first, "any") if self.first else None

    def save(self, ask, reply):
        self.first = self.first or reply


class Echo:
    """A model at its most talkative: it repeats every word it was sent, record included."""

    def answer(self, ask: Ask) -> ModelAnswer:
        request = routed_request(ask)
        return ModelAnswer(request.prompt, 0.0, 0.0, request.has_record)


def private_details(customer) -> list[str]:
    details = [customer.email, customer.address, customer.order.id, f"Name: {customer.name}"]
    return [d.casefold() for d in details]


@pytest.mark.parametrize("mix", MIXES)
@pytest.mark.parametrize("make", [Exact, QuestionOnly, TierInKey, Careless, AlwaysHits])
def test_no_cache_can_leak_from_behind_the_router(make, mix):
    stream = make_traffic(1000, mix)
    rows = replay(stream, RoutedCache(make()), Echo(), FakeClock())
    assert summarize(rows).leaks == 0
    assert summarize(rows).hits > 0


@pytest.mark.parametrize("make", [QuestionOnly, TierInKey, Careless])
def test_the_same_caches_do_leak_without_it(make):
    assert summarize(replay(make_traffic(1000), make(), FakeModel(), FakeClock())).leaks > 50


def test_no_saved_text_ever_holds_a_customers_details():
    """Reads the replies themselves, so it doesn't rely on our labels being right."""

    class Watched(AlwaysHits):
        def __init__(self):
            super().__init__()
            self.texts = []

        def lookup(self, ask):
            return None

        def save(self, ask, reply):
            self.texts.append(reply.text.casefold())

    asked = [q.text for q in load_bank().questions]
    asked += [f"{c.order.id} what is your return policy?" for c in CUSTOMERS]
    asked += [f"Hi, {c.name} here. What are your hours?" for c in CUSTOMERS]
    asked += [f"I'm {c.email}, do you ship to Canada?" for c in CUSTOMERS]
    watched = Watched()
    cache, model = RoutedCache(watched), Echo()
    for n, text in enumerate(asked):
        for customer in CUSTOMERS if n >= len(load_bank().questions) else CUSTOMERS[:2]:
            ask = Ask(text, customer.id, customer.tier)
            assert cache.lookup(ask) is None
            # Marked as clean on purpose: here the router has to do the job alone.
            cache.save(ask, SavedReply(n, model.answer(ask).text, saw_record=False))
    assert len(watched.texts) > 5000
    # A customer who types someone else's first name is not caught; an email or order number is.
    secrets = [d for c in CUSTOMERS for d in private_details(c)]
    assert [t for t in watched.texts if any(s in t for s in secrets)] == []


@pytest.mark.parametrize("customer", CUSTOMERS, ids=lambda c: c.id)
def test_a_question_naming_its_customer_is_never_shared(customer):
    for detail in (customer.name, customer.email, customer.order.id, customer.address):
        for text in (f"{detail}: what is your return policy?", f"Opening hours? {detail.upper()}"):
            assert route(Ask(text, customer.id, customer.tier)).personal


@pytest.mark.parametrize(
    "text",
    [
        "",
        "???",
        "wo ist meine Bestellung",
        "¿dónde está mi pedido?",
        "什么时候发货",
        "asdf qwer zxcv",
    ],
)
def test_what_it_cannot_read_is_not_shared(text):
    assert route(Ask(text, "c01", "standard")).personal


def test_the_shared_cache_is_never_asked_about_a_personal_question():
    shared = AlwaysHits()
    shared.first = SavedReply(0, "someone else's reply")
    cache = RoutedCache(shared)
    assert cache.lookup(Ask("Where is my order?", "c01", "standard")) is None
    assert cache.lookup(Ask("Do you sell lamps?", "c01", "standard")) is not None


def test_a_reply_written_from_a_record_is_never_saved():
    shared = AlwaysHits()
    ask = Ask("Do you sell lamps?", "c01", "standard")  # even on the shared route
    RoutedCache(shared).save(ask, SavedReply(0, "Hi Maya", saw_record=True))
    assert shared.first is None
    RoutedCache(shared).save(ask, SavedReply(0, "Yes, seven.", saw_record=False))
    assert shared.first is not None


def test_only_the_personal_route_sends_the_record():
    ask = Ask("Where is my order?", "c01", "standard")
    assert "maya@example.com" in routed_request(ask).prompt
    ask = Ask("What are your opening hours?", "c01", "standard")
    assert "maya@example.com" not in routed_request(ask).prompt


def test_the_router_keeps_its_score_on_the_tuning_questions():
    store = score(cases("tune")["store"])
    assert store["missed"] <= 1
    assert store["blocked"] / store["general"] < 0.01


def test_the_router_keeps_its_score_on_the_hard_tuning_questions():
    hard = score(cases("tune")["hard"])
    assert hard["missed"] <= 3
    assert hard["blocked"] <= 9


def test_product_questions_are_shared():
    assert score(cases("tune")["product"])["blocked"] == 0


def test_every_decision_has_a_reason():
    assert route(Ask("Where is my order?", "c01", "standard")).reason == "asks where something is"


def test_the_router_adds_almost_no_wait():
    assert score(cases("tune")["store"])["ms_each"] < 2
