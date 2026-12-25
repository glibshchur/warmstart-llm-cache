"""One call instead of two, for questions that only the customer's record can answer."""

import pytest

from warmstart.baseline import RECORDINGS
from warmstart.client import Finish, ModelReply, Settings, price_for
from warmstart.fakes import NoCache
from warmstart.recording import RecordedModel, Recording
from warmstart.replay import summarize
from warmstart.routed import record_at_once, routed_request, second_request, shareable
from warmstart.router import route
from warmstart.run_speed import WAYS, on_unseen_questions, replay
from warmstart.traffic import Ask, make_traffic


def ask(text):
    return Ask(text, "c01", "standard")


SLIPPED = ask("I want to find my package, could I get some help?")


def test_it_is_for_questions_the_router_missed():
    assert not route(SLIPPED).personal
    assert record_at_once(SLIPPED)
    assert not record_at_once(ask("Where is my order?"))  # the router sends the record itself


@pytest.mark.parametrize(
    "text",
    [
        "How much is gift wrap?",
        "Can I buy the Skye throw now or is it sold out?",  # how something stands, but not theirs
        "I got it over 60 days ago, can I return it?",  # a record made this reply worse
    ],
)
def test_a_general_question_keeps_its_plain_call(text):
    assert not record_at_once(ask(text))


def test_the_call_is_the_one_the_model_would_have_asked_for():
    first = routed_request(SLIPPED)
    assert routed_request(SLIPPED, at_once=True) == second_request(SLIPPED, first, "NEEDS_RECORD")


def test_it_never_adds_a_shared_reply():
    asks = [r.ask for r in make_traffic(1000, split="tune") if record_at_once(r.ask)]
    assert asks and not any(map(shareable, asks))


def test_the_customer_waits_for_one_call_and_we_pay_for_one(tmp_path):
    recording = Recording(tmp_path / "run.jsonl", Settings(), prefix_cache=False)
    first = routed_request(SLIPPED)
    second = second_request(SLIPPED, first, "NEEDS_RECORD")
    a = ModelReply("NEEDS_RECORD", Finish.STOP, 5000, 0, 5, 500.0)
    b = ModelReply("It arrives on Friday.", Finish.STOP, 5000, 0, 20, 700.0)
    recording.add(first, a)
    recording.add(second, b)
    twice = RecordedModel(recording).answer(SLIPPED)
    once = RecordedModel(recording, at_once=True).answer(SLIPPED)
    assert (twice.ms, once.ms, once.text) == (1200.0, 700.0, twice.text)
    assert once.usd == pytest.approx(price_for(Settings().model).usd(b))
    assert once.saw_record  # so it can never be saved for anyone else


def test_on_the_recorded_run_it_is_faster_and_never_dearer():
    path = RECORDINGS / "prefix-main-explicit.jsonl"
    recording = Recording(path, Settings(), prefix_cache="explicit")
    twice, once = (
        summarize(replay(make_traffic(1000), NoCache(), RecordedModel(recording, at_once=on)))
        for on in WAYS.values()
    )
    assert once.p95_ms < twice.p95_ms
    assert once.usd <= twice.usd


def test_the_unseen_questions_are_only_counted():
    assert all(isinstance(n, int) for pair in on_unseen_questions().values() for n in pair)
