"""The provider's cache: created once, renewed in time, replaced on a change, never in the way."""

import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from google.genai import errors
from test_gemini import StubModels, response

from warmstart import gemini
from warmstart.client import ModelRequest, Settings, price_for
from warmstart.gemini import GeminiClient
from warmstart.prefix import KEEP_SECONDS, RENEW_BELOW, WAIT_AFTER_FAILURE, PrefixStore

TOKENS = 5000


class StubCaches:
    """Google's side: it hands out names and can be told to fail."""

    def __init__(self):
        self.made, self.renewed, self.deleted, self.broken = [], [], [], False

    def _check(self):
        if self.broken:
            raise errors.APIError(503, {"error": {"message": "down", "status": "UNAVAILABLE"}})

    def create(self, *, model, config):
        self._check()
        time.sleep(0.01)  # long enough for other requests to arrive meanwhile
        self.made.append(config.system_instruction)
        usage = SimpleNamespace(total_token_count=TOKENS)
        return SimpleNamespace(name=f"cachedContents/{len(self.made)}", usage_metadata=usage)

    def update(self, *, name, config):
        self._check()
        self.renewed.append(name)

    def delete(self, *, name):
        self.deleted.append(name)


@pytest.fixture
def caches():
    return StubCaches()


@pytest.fixture
def now():
    return [1000.0]


@pytest.fixture
def store(caches, now):
    return PrefixStore(SimpleNamespace(caches=caches), Settings().model, lambda: now[0])


def test_it_is_created_once_and_reused(store, caches):
    assert {store.name_for("rules") for _ in range(50)} == {"cachedContents/1"}
    assert caches.made == ["rules"]


def test_many_first_requests_at_once_create_only_one(store, caches):
    with ThreadPoolExecutor(20) as pool:
        names = set(pool.map(store.name_for, ["rules"] * 200))
    assert len(names) == len(caches.made) == 1


def test_a_changed_prompt_gets_a_new_one_at_once(store, caches):
    old = store.name_for("rules")
    assert store.name_for("rules.") != old
    assert caches.made == ["rules", "rules."]


def test_it_is_renewed_before_it_runs_out(store, caches, now):
    name = store.name_for("rules")
    for _ in range(100):  # a question every five minutes for over eight hours
        now[0] += 300
        assert store.name_for("rules") == name
    assert len(caches.made) == 1
    assert len(caches.renewed) == pytest.approx(100 * 300 / (KEEP_SECONDS - RENEW_BELOW), abs=2)


def test_after_a_quiet_night_it_makes_a_new_one(store, caches, now):
    old = store.name_for("rules")
    now[0] += 8 * 3600
    assert store.name_for("rules") != old
    assert len(caches.made) == 2


def test_when_it_cannot_be_created_the_prompt_goes_in_full(store, caches, now):
    caches.broken = True
    assert store.name_for("rules") is None
    caches.broken = False
    assert store.name_for("rules") is None  # doesn't ask again on every question
    now[0] += WAIT_AFTER_FAILURE
    assert store.name_for("rules") is not None


def test_a_failed_renewal_uses_the_time_that_is_left_and_no_more(store, caches, now):
    name = store.name_for("rules")
    caches.broken = True
    now[0] += KEEP_SECONDS - RENEW_BELOW + 1
    assert store.name_for("rules") == name
    now[0] += RENEW_BELOW
    assert store.name_for("rules") is None


def test_the_rent_is_counted_until_it_is_deleted(store, caches, now):
    price = price_for(Settings().model)
    store.name_for("rules")
    created = TOKENS * price.input / 1e6
    assert store.usd == pytest.approx(created)
    now[0] += 1800
    store.close()
    now[0] += 9999
    assert caches.deleted == ["cachedContents/1"]
    assert store.usd == pytest.approx(created + TOKENS * price.storage_hour * 0.5 / 1e6)


def test_the_rent_stops_when_it_runs_out(store, now):
    price = price_for(Settings().model)
    store.name_for("rules")
    now[0] += 50 * 3600
    expected = TOKENS * (price.input + price.storage_hour * KEEP_SECONDS / 3600) / 1e6
    assert store.usd == pytest.approx(expected)


# ---- together with the Gemini client

REQUEST = ModelRequest("the rules", "Question: hello?")


@pytest.fixture
def make(monkeypatch, caches):
    monkeypatch.setenv("GEMINI_API_KEY", "not-a-real-key")
    monkeypatch.setattr(gemini.time, "sleep", lambda s: None)

    def build(*results, mode="explicit"):
        client = GeminiClient(Settings(), prefix_cache=mode)
        models = Recorder(*results)
        client._client = SimpleNamespace(models=models, caches=caches)
        client.prefixes = PrefixStore(client._client, client.settings.model)
        return client, models

    return build


class Recorder(StubModels):
    """Keeps what each call sent. The client reuses one config object, so copy it."""

    def generate_content(self, *, config, **sent):
        config = config.model_copy()
        return super().generate_content(config=config, **sent)


def sent(models):
    return [(s["config"].cached_content, s["config"].system_instruction) for s in models.sent]


def test_the_instructions_are_sent_by_name_and_not_again(make):
    client, models = make(response(cached=5000), response(cached=5000))
    client.generate(REQUEST)
    client.generate(REQUEST)
    assert sent(models) == [("cachedContents/1", None)] * 2


@pytest.mark.parametrize("mode", [False, "automatic"])
def test_the_other_modes_never_rent_anything(make, caches, mode):
    client, models = make(response(), mode=mode)
    client.generate(REQUEST)
    assert caches.made == []
    ((name, system),) = sent(models)
    assert name is None and system.endswith("the rules")


@pytest.mark.parametrize("code", [403, 404])
def test_if_it_has_vanished_the_customer_still_gets_a_reply(make, code):
    gone = errors.APIError(code, {"error": {"message": "not found", "status": "GONE"}})
    client, models = make(gone, response(), response(cached=5000))
    client.generate(REQUEST)
    assert sent(models) == [("cachedContents/1", None), (None, "the rules")]
    client.generate(REQUEST)  # and the next one has a new cache
    assert sent(models)[-1] == ("cachedContents/2", None)


def test_time_lost_on_a_vanished_cache_is_counted(make, monkeypatch):
    ticks = iter([0.0, 0.2, 10.0, 10.5])
    monkeypatch.setattr(gemini.time, "perf_counter", lambda: next(ticks))
    gone = errors.APIError(404, {"error": {"message": "not found", "status": "GONE"}})
    client, _ = make(gone, response())
    assert client.generate(REQUEST).ms == pytest.approx(700)


def test_a_refused_key_is_not_mistaken_for_a_vanished_cache(make):
    refused = [errors.APIError(403, {"error": {"message": "key", "status": "NO"}})] * 2
    client, models = make(*refused)
    with pytest.raises(errors.APIError):
        client.generate(REQUEST)
    assert len(models.sent) == 2


def test_when_the_cache_service_is_down_questions_are_still_answered(make, caches):
    caches.broken = True
    client, models = make(response())
    assert client.generate(REQUEST).text == "Hi."
    assert sent(models) == [(None, "the rules")]
