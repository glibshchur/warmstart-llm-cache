"""Paid replies are kept, never paid for twice, and a run can't overspend."""

from collections import Counter
from dataclasses import replace
from threading import Lock

import pytest

from warmstart.baseline import spent_so_far
from warmstart.client import Finish, ModelReply, Settings, SpendLimit, SpendLimitReached, price_for
from warmstart.fakes import NoCache
from warmstart.recording import (
    NotRecorded,
    PrefixCacheUsed,
    RecordedModel,
    Recording,
    record,
    record_traffic,
)
from warmstart.replay import Hit, SavedReply, replay, summarize
from warmstart.routed import RoutedCache, routed_request
from warmstart.router import Route
from warmstart.traffic import Ask, make_traffic


class ScriptedClient:
    """Stands in for the real model: no key, no network. It bills made-up token counts."""

    def __init__(self, cached: int = 0, fail_on: int | None = None):
        self.settings, self.cached, self.fail_on = Settings(), cached, fail_on
        self.calls = 0
        self.asked = Counter()
        self._lock = Lock()

    def generate(self, request):
        with self._lock:
            self.calls += 1
            n = self.calls
            self.asked[request.prompt] += 1
        if n == self.fail_on:
            raise ConnectionError("dropped")
        return ModelReply(f"reply {n}", Finish.STOP, 5000, self.cached, 100, 1000.0 + n)


COST = price_for(Settings().model).usd(ModelReply("", Finish.STOP, 5000, 0, 100, 0))


@pytest.fixture
def stream():
    return make_traffic(300)


@pytest.fixture
def requests(stream):
    return [routed_request(r.ask) for r in stream]


def open_recording(tmp_path, settings=None):
    settings = settings or Settings()
    return Recording(tmp_path / "run.jsonl", settings, prefix_cache=False)


def test_a_recorded_run_plays_back_through_the_harness(tmp_path, stream, requests):
    client = ScriptedClient()
    recording = open_recording(tmp_path)
    record(requests, client, recording, SpendLimit(10), allow_cached=False)
    assert client.calls == len(stream)

    # Read back from the file, as a later run would.
    model = RecordedModel(open_recording(tmp_path))
    summary = summarize(replay(stream, NoCache(), model))
    assert summary.hits == 0
    assert summary.usd == pytest.approx(300 * COST)
    assert summary.p50_ms == pytest.approx(1150, abs=1)
    assert summary.p95_ms == pytest.approx(1285, abs=1)


def test_a_repeated_question_is_paid_for_each_time(tmp_path, requests):
    client = ScriptedClient()
    assert len(set(requests)) < len(requests)
    record(requests, client, open_recording(tmp_path), SpendLimit(10), allow_cached=False)
    assert client.asked == Counter(r.prompt for r in requests)


def test_a_run_that_breaks_keeps_its_replies_and_carries_on(tmp_path, requests):
    first = ScriptedClient(fail_on=100)
    with pytest.raises(ConnectionError):
        record(requests, first, open_recording(tmp_path), SpendLimit(10), allow_cached=False)
    kept = sum(map(len, open_recording(tmp_path).replies.values()))
    assert 99 <= kept < 120  # calls already in flight are allowed to finish

    second = ScriptedClient()
    record(requests, second, open_recording(tmp_path), SpendLimit(10), allow_cached=False)
    assert kept + second.calls == len(requests)
    assert open_recording(tmp_path).missing(requests) == []


def test_the_run_stops_before_the_limit(tmp_path, requests):
    client, recording, limit = ScriptedClient(), open_recording(tmp_path), SpendLimit(0.10)
    with pytest.raises(SpendLimitReached):
        record(requests, client, recording, limit, allow_cached=False)
    assert 0 < client.calls < len(requests)
    assert recording.usd <= 0.10
    assert limit.spent == pytest.approx(recording.usd)


def test_a_baseline_that_used_the_providers_cache_is_refused(tmp_path, requests):
    client = ScriptedClient(cached=4096)
    with pytest.raises(PrefixCacheUsed):
        record(requests, client, open_recording(tmp_path), SpendLimit(10), allow_cached=False)
    assert client.calls < 20


def test_cached_tokens_are_fine_when_that_is_the_point(tmp_path, requests):
    client, recording = ScriptedClient(cached=4096), open_recording(tmp_path)
    record(requests, client, recording, SpendLimit(10), allow_cached=True)
    assert recording.usd < 0.6 * len(requests) * COST


def test_other_settings_cannot_be_mixed_into_a_recording(tmp_path):
    open_recording(tmp_path)
    with pytest.raises(ValueError, match="other settings"):
        open_recording(tmp_path, Settings(thinking="low"))


def test_playing_back_an_unknown_question_never_calls_a_model(tmp_path, stream):
    model = RecordedModel(open_recording(tmp_path))
    with pytest.raises(NotRecorded):
        model.answer(stream[0].ask)


def test_earlier_runs_count_towards_the_project_limit(tmp_path, requests):
    record(
        requests[:50],
        ScriptedClient(),
        open_recording(tmp_path),
        SpendLimit(10),
        allow_cached=False,
    )
    assert spent_so_far(tmp_path) == pytest.approx(50 * COST)


class AsksForTheRecord(ScriptedClient):
    """Says it needs the record whenever a refund comes up without one, as the rules tell it to."""

    def generate(self, request):
        reply = super().generate(request)
        needs = "refund" in request.prompt and not request.has_record
        return replace(reply, text="NEEDS_RECORD" if needs else f"for {request.prompt}")


def test_a_question_the_router_misses_is_asked_again_with_the_record(tmp_path):
    text = "Is my kettle refund lost in space or what, folks"
    asks = [Ask(text, c, "standard") for c in ("c01", "c02")]
    # Pretend the router missed it, whatever its rules say today.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("warmstart.routed.route", lambda ask: Route(False, "missed"))
        client, recording = AsksForTheRecord(), open_recording(tmp_path)
        record_traffic(asks, client, recording, SpendLimit(10), allow_cached=False)
        assert client.calls == 4

        model, cache = RecordedModel(recording), RoutedCache(NeverForgets())
        for n, (ask, email) in enumerate(zip(asks, ["maya@", "tomas@"], strict=True)):
            assert cache.lookup(ask) is None
            answer = model.answer(ask)
            assert email in answer.text and answer.saw_record
            assert answer.usd == pytest.approx(2 * COST)
            assert answer.ms > 2000  # the customer waited for both calls
            cache.save(ask, SavedReply(n, answer.text, answer.saw_record))
        assert cache.shared.saved == []


class NeverForgets:
    def __init__(self):
        self.saved = []

    def lookup(self, ask):
        return Hit(self.saved[-1], "any") if self.saved else None

    def save(self, ask, reply):
        self.saved.append(reply)


def test_no_customer_ever_sees_the_code_word(tmp_path):
    class Stubborn(ScriptedClient):
        def generate(self, request):
            return replace(super().generate(request), text="NEEDS_RECORD")

    asks = [Ask("Where is my order?", "c01", "standard"), Ask("Price of a mug?", "c01", "standard")]
    recording = open_recording(tmp_path)
    record_traffic(asks, Stubborn(), recording, SpendLimit(10), allow_cached=False)
    model = RecordedModel(recording)
    for ask in asks:
        assert "NEEDS_RECORD" not in model.answer(ask).text
